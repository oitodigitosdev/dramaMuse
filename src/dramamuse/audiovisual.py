"""Amostras do MP4 que o verificar mede de fato.

Texto e legibilidade nao sao lidos. O OCR saiu por decisao do usuario.
Movimento continua sendo mudanca de pixels no miolo de cada tomada.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from .capa import CAPA_INICIO_S
from .contrato import Checagem
from .render import FPS, MOVIMENTO_ESTATICO


MOTIVO_OCR_REMOVIDO = "OCR removido por decisão do usuário"
CAMPOS_OCR_REMOVIDOS = frozenset({"texto_obrigatorio", "altura_glifo_min_relativa"})
_RE_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ORIGEM_WHISPER = "whisper_word_alignment"
_FRACAO_WHISPER_MIN = 0.6
# Medido com o render real (ffmpeg/libx264, 1080x1920): cartela parada fica em
# 0,000-0,004 de mudanca media (inclusive com o fade de 0,18 s da virada numa
# tomada de 1 s), enquanto o menor movimento real (hold_drift) fica em ~2,1.
# 0,25 tem folga de mais de 50x para o ruido do codigo e ~8x para o movimento.
MUDANCA_PIXEL_ESTATICO_MAX = 0.25

# A capa queimada no frame 0 cobre os primeiros `capa.CAPA_INICIO_S` s do MP4.
# Amostra dentro dela mede a troca capa -> tomada, nao a tomada: a janela de
# cada tomada comeca depois da capa mais um quadro de folga. Tomada com menos
# de `MOVIMENTO_VISIVEL_MIN_S` visivel fica sem medida (fora da conta), em vez
# de inventar movimento ou parada a partir do trecho coberto.
FOLGA_APOS_CAPA_S = 1.0 / FPS
MOVIMENTO_VISIVEL_MIN_S = 0.3


@dataclass(frozen=True)
class PoliticaAV:
    versao: str = "av-sem-ocr-v2"
    movimento_obrigatorio: bool = False
    alinhamento_obrigatorio: bool = False
    semantica_obrigatoria: bool = False
    revisao_integral_obrigatoria: bool = False
    mudanca_pixel_min: float = 1.0
    mudanca_pixel_estatico_max: float = MUDANCA_PIXEL_ESTATICO_MAX

    def __post_init__(self):
        if not 0 < self.mudanca_pixel_min < 255:
            raise ValueError("limites de observacao invalidos")
        if not 0 <= self.mudanca_pixel_estatico_max < 255:
            raise ValueError("limites de observacao invalidos")


def politica(manifesto: dict, tomadas_obrigatorias: bool = False) -> PoliticaAV:
    config = manifesto.get("politica_av", {})
    if not isinstance(config, dict):
        raise ValueError("politica_av deve ser um objeto")
    if CAMPOS_OCR_REMOVIDOS & set(config):
        raise ValueError("campo de OCR removido em politica_av")
    allowed = set(PoliticaAV.__dataclass_fields__) - {"versao"}
    if set(config) - allowed:
        raise ValueError("campo desconhecido em politica_av")
    for name, value in config.items():
        if name.endswith("_obrigatorio") or name.endswith("_obrigatoria"):
            if not isinstance(value, bool):
                raise ValueError("obrigacao audiovisual deve ser booleana")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("limite audiovisual deve ser numero finito")
    if tomadas_obrigatorias and config.get("movimento_obrigatorio") is False:
        raise ValueError("politica nao pode remover obrigacoes do perfil")
    values = {"movimento_obrigatorio": tomadas_obrigatorias, **config}
    return PoliticaAV(**values)


def _quadro(mp4: str, tempo: float) -> Image.Image:
    resultado = subprocess.run(
        ["ffmpeg", "-v", "error", "-threads", "1", "-ss", f"{tempo:.4f}",
         "-i", mp4, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True, check=True, timeout=30)
    with Image.open(io.BytesIO(resultado.stdout)) as imagem:
        return imagem.convert("RGB")


# Regiao do miolo da tomada onde o movimento e medido (mesmas fracoes do
# recorte historico) e tamanho da miniatura que alimenta a diferenca.
_RECORTE_X0, _RECORTE_X1 = 0.1, 0.9
_RECORTE_Y0, _RECORTE_Y1 = 0.35, 0.55
_MINIATURA = (160, 96)
# O lote abre no maximo esta quantidade de ffmpeg ao mesmo tempo. Buscas
# paralelas por `-ss` (as mesmas do caminho antigo) so mudam a vazao; o quadro
# escolhido para cada tempo continua sendo o mesmo.
MAX_LOTE_PARALELO = max(1, min(6, os.cpu_count() or 1))


def _miniatura(imagem: Image.Image) -> Image.Image:
    """Reproduz o calculo historico: cinza, recorte do miolo e resize."""
    cinza = imagem.convert("L")
    w, h = cinza.size
    return cinza.crop((int(w * _RECORTE_X0), int(h * _RECORTE_Y0),
                       int(w * _RECORTE_X1), int(h * _RECORTE_Y1))).resize(_MINIATURA)


def _dimensoes(mp4: str) -> tuple[int, int]:
    resultado = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "default=nw=1", mp4],
        capture_output=True, check=True, timeout=30)
    valores = {}
    for linha in resultado.stdout.decode("utf-8", "replace").splitlines():
        chave, _, valor = linha.partition("=")
        if chave in ("width", "height"):
            valores[chave] = int(valor)
    w, h = valores["width"], valores["height"]
    if w <= 0 or h <= 0:
        raise ValueError("dimensoes invalidas")
    return w, h


def _miniaturas_lote(mp4: str, tempos: list[float]) -> list[Image.Image]:
    """Extrai as miniaturas em um lote de buscas paralelas limitadas.

    Usa a mesma busca por `-ss` do caminho antigo, mas pede ao ffmpeg so o
    recorte do miolo em RGB24 sem compressao (PPM) e nao o PNG do quadro
    inteiro. O recorte sai depois de `format=rgb24`, entao os pixels RGB sao
    os mesmos do PNG e a miniatura e identica a de `_miniatura(_quadro(...))`.
    """
    w, h = _dimensoes(mp4)
    x0, y0 = int(w * _RECORTE_X0), int(h * _RECORTE_Y0)
    x1, y1 = int(w * _RECORTE_X1), int(h * _RECORTE_Y1)
    largura, altura = x1 - x0, y1 - y0
    if largura <= 0 or altura <= 0:
        raise ValueError("recorte invalido")
    filtro = f"format=rgb24,crop={largura}:{altura}:{x0}:{y0}"

    def extrair(tempo: float) -> Image.Image:
        resultado = subprocess.run(
            ["ffmpeg", "-v", "error", "-threads", "1", "-ss", f"{tempo:.4f}",
             "-i", mp4, "-frames:v", "1", "-vf", filtro,
             "-f", "image2pipe", "-vcodec", "ppm", "-"],
            capture_output=True, check=True, timeout=30)
        with Image.open(io.BytesIO(resultado.stdout)) as imagem:
            if imagem.size != (largura, altura):
                raise ValueError("dimensoes inesperadas no recorte")
            return imagem.convert("L").resize(_MINIATURA)

    trabalhadores = min(MAX_LOTE_PARALELO, len(tempos))
    with ThreadPoolExecutor(max_workers=trabalhadores) as executor:
        return list(executor.map(extrair, tempos))


def _tempos_visiveis(tomadas: list) -> list[float]:
    """Tempos que a medicao vai amostrar, na mesma ordem do laco principal.

    Serve so para adiantar a extracao. Na duvida (tomada invalida) a tomada
    nao entra, exatamente como o laco principal a descarta.
    """
    tempos: list[float] = []
    inicio = 0.0
    for tomada in tomadas:
        try:
            duracao = float(tomada["duracao_s"])
            if not math.isfinite(duracao) or duracao <= 0:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        comeco = max(inicio, CAPA_INICIO_S + FOLGA_APOS_CAPA_S)
        visivel = inicio + duracao - comeco
        if visivel >= MOVIMENTO_VISIVEL_MIN_S:
            tempos.extend(comeco + visivel * frac for frac in (0.2, 0.5, 0.8))
        inicio += duracao
    return tempos


def _sha256_arquivo_local(caminho: Path) -> str | None:
    if not caminho.is_file() or caminho.is_symlink():
        return None
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _carregar_recibo_alinhamento_valido(pasta: str, roteiro: dict) -> list[dict] | None:
    """Valida `alinhamento.json` contra `roteiro['cenas']` e os sha256 em disco."""
    pasta_path = Path(pasta)
    recibo_path = pasta_path / "alinhamento.json"
    if not recibo_path.is_file() or recibo_path.is_symlink():
        return None
    try:
        dados = json.loads(recibo_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(dados, dict) or dados.get("schema") != 1:
        return None
    cenas_roteiro = roteiro.get("cenas")
    if not isinstance(cenas_roteiro, list) or not cenas_roteiro:
        return None
    num_cenas = dados.get("num_cenas")
    if isinstance(num_cenas, bool) or not isinstance(num_cenas, int) or num_cenas != len(cenas_roteiro):
        return None
    cenas = dados.get("cenas")
    if not isinstance(cenas, list) or len(cenas) != num_cenas:
        return None

    legendas = dados.get("legendas")
    if not isinstance(legendas, dict):
        return None
    for nome_leg in ("legendas.srt", "legendas.ass"):
        esperado = legendas.get(nome_leg)
        if not isinstance(esperado, str) or not _RE_SHA256.fullmatch(esperado):
            return None
        if _sha256_arquivo_local(pasta_path / nome_leg) != esperado:
            return None

    for idx, item in enumerate(cenas, 1):
        if not isinstance(item, dict) or item.get("cena") != idx:
            return None
        origem = item.get("origem_tempos")
        if not isinstance(origem, str) or not origem:
            return None
        if "fracao_casamento" not in item:
            return None
        frac = item["fracao_casamento"]
        if frac is not None:
            if (isinstance(frac, bool) or not isinstance(frac, (int, float))
                    or not math.isfinite(float(frac)) or not 0.0 <= float(frac) <= 1.0):
                return None
            if origem == _ORIGEM_WHISPER and float(frac) < _FRACAO_WHISPER_MIN:
                return None
        arquivo_audio = item.get("arquivo_audio")
        sha_audio = item.get("sha256_audio")
        if not isinstance(arquivo_audio, str) or not re.fullmatch(rf"fala-0*{idx}\.(wav|mp3)", arquivo_audio):
            return None
        if not isinstance(sha_audio, str) or not _RE_SHA256.fullmatch(sha_audio):
            return None
        if _sha256_arquivo_local(pasta_path / arquivo_audio) != sha_audio:
            return None

    return cenas


def _validar_recibo_alinhamento(pasta: str, roteiro: dict) -> tuple[bool, list[str], int]:
    """Valida `alinhamento.json` e retorna se todas as cenas usaram Whisper."""
    cenas = _carregar_recibo_alinhamento_valido(pasta, roteiro)
    if not cenas:
        return False, ["unknown"], 0
    origens = [item["origem_tempos"] for item in cenas]
    origens_unicas = sorted(set(origens))
    todas_whisper = all(o == _ORIGEM_WHISPER for o in origens)
    return todas_whisper, origens_unicas, len(cenas)


def ultima_cena_alinhada_whisper(pasta: str, roteiro: dict) -> bool:
    """True quando `alinhamento.json` e integro e a ultima cena tem Whisper valido."""
    cenas = _carregar_recibo_alinhamento_valido(pasta, roteiro)
    if not cenas:
        return False
    ultima = cenas[-1]
    frac = ultima.get("fracao_casamento")
    return (
        ultima.get("origem_tempos") == _ORIGEM_WHISPER
        and frac is not None
        and not isinstance(frac, bool)
        and isinstance(frac, (int, float))
        and math.isfinite(float(frac))
        and float(frac) >= _FRACAO_WHISPER_MIN
    )


def _checagens_texto_removido() -> list[Checagem]:
    return [Checagem(nome, False, MOTIVO_OCR_REMOVIDO,
                     "glifos no MP4; leitura removida",
                     estado="NOT_MEASURED", obrigatoria=False)
            for nome in ("texto_no_mp4", "legibilidade_amostrada")]


def medir(pasta: str, roteiro: dict, manifesto: dict,
          eventos: list[tuple[float, float, str]],
          politica: PoliticaAV = PoliticaAV()) -> tuple[list[Checagem], dict]:
    """Mede movimento no MP4. Nao le o texto dos `eventos`.

    Tomada `estatico` (cartela) fica parada por desenho e nao entra na exigencia
    de mudanca de pixels; as demais continuam medidas uma a uma. A estatica nao
    fica sem medida: `cartela_parada_no_mp4` reprova se os pixels se mexerem
    acima do teto da politica (regressao que volta a aplicar camera/zoompan).

    A capa queimada no frame 0 cobre os primeiros `capa.CAPA_INICIO_S` s; as
    amostras de cada tomada so valem depois dela mais um quadro. Tomada sem
    trecho visivel suficiente aparece em `amostras_movimento` com `medida`
    False e fica fora da conta; as tomadas medidas do mesmo tipo continuam
    cobradas. So quando nenhuma tomada do tipo foi medida a checagem vira
    NOT_MEASURED, nunca um PASS inventado.
    """
    del eventos
    mp4 = os.path.join(pasta, "short.mp4")
    checagens: list[Checagem] = _checagens_texto_removido()
    amostras_movimento: list[dict] = []
    detalhes = {"politica": politica.versao, "parametros_politica": asdict(politica),
                "metodo_texto": "nao-lido", "motivo_texto": MOTIVO_OCR_REMOVIDO,
                "amostras_texto": [], "amostras_movimento": amostras_movimento,
                "limites": ["OCR removido por decisão do usuário; texto e legibilidade nao sao lidos no MP4",
                             "mudanca de pixels nao comprova movimento estetico ou semantica",
                             "nao mede palavras faladas nem alinhamento audio-legenda"]}
    inicio = 0.0
    tomadas = manifesto.get("tomadas") or []
    estaticas_declaradas = sum(
        1 for t in tomadas if isinstance(t, dict)
        and t.get("movimento") == MOVIMENTO_ESTATICO)
    erros_mov = []
    # Extrai as miniaturas adiantado, em lote limitado, para cortar o custo de
    # abrir um ffmpeg e decodificar um PNG inteiro por amostra. Qualquer
    # incerteza (falha, dimensao estranha, midia ausente) desliga o lote e cai
    # no caminho antigo, quadro a quadro, sem mudar a semantica.
    miniaturas: dict[float, Image.Image] = {}
    try:
        tempos_lote = _tempos_visiveis(tomadas)
        if tempos_lote:
            miniaturas = dict(zip(tempos_lote, _miniaturas_lote(mp4, tempos_lote), strict=False))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, RuntimeError):
        miniaturas = {}
    for tomada in tomadas:
        try:
            duracao = float(tomada["duracao_s"])
            if not math.isfinite(duracao) or duracao <= 0:
                raise ValueError("duracao invalida")
            estatico = tomada.get("movimento") == MOVIMENTO_ESTATICO
            # Fora do trecho coberto pela capa e depois de um quadro de folga:
            # amostrar dentro dela mediria a troca capa -> tomada.
            comeco = max(inicio, CAPA_INICIO_S + FOLGA_APOS_CAPA_S)
            visivel = inicio + duracao - comeco
            if visivel < MOVIMENTO_VISIVEL_MIN_S:
                amostras_movimento.append({"inicio_s": inicio,
                    "inicio_amostrado_s": comeco, "medida": False,
                    "motivo_nao_medida": "capa queimada no frame 0 cobre a tomada",
                    "tempos_s": [], "mudanca_pixel_media": [],
                    "estatico": estatico, "movimento_observado": None,
                    "parada_observada": None})
            else:
                tempos = [comeco + visivel * frac for frac in (0.2, 0.5, 0.8)]
                quadros = []
                for tempo in tempos:
                    miniatura = miniaturas.get(tempo)
                    if miniatura is None:
                        miniatura = _miniatura(_quadro(mp4, tempo))
                    quadros.append(miniatura)
                mudancas = [ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
                            for a, b in zip(quadros, quadros[1:])]
                amostras_movimento.append({"inicio_s": inicio,
                    "inicio_amostrado_s": comeco, "medida": True,
                    "tempos_s": tempos, "mudanca_pixel_media": mudancas,
                    "estatico": estatico,
                    "movimento_observado": all(m >= politica.mudanca_pixel_min for m in mudancas),
                    "parada_observada": (all(m <= politica.mudanca_pixel_estatico_max
                                             for m in mudancas) if estatico else None)})
            inicio += duracao
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as erro:
            erros_mov.append(type(erro).__name__)
    medidas = [m for m in amostras_movimento if m["medida"]]
    moveis = [m for m in medidas if not m["estatico"]]
    moveis_declarados = sum(1 for m in amostras_movimento if not m["estatico"])
    moveis_ocultos = moveis_declarados - len(moveis)
    if erros_mov or not tomadas:
        checagens.append(Checagem("movimento_no_mp4", False,
            f"{len(medidas)}/{len(tomadas)} tomadas; erros=" + (",".join(erros_mov) or "sem tomadas"),
            "mudanca de pixels no interior de cada tomada", estado="NOT_MEASURED",
            obrigatoria=politica.movimento_obrigatorio))
    elif not moveis and moveis_declarados and moveis_ocultos == moveis_declarados:
        # Nenhuma tomada movel ficou fora da capa: nao ha o que medir. Coberta
        # pela capa nao e erro de medicao, entao avisa sem reprovar.
        checagens.append(Checagem("movimento_no_mp4", False,
            f"0/{moveis_declarados} tomadas moveis medidas; {moveis_ocultos} sob a capa",
            "mudanca de pixels no interior de cada tomada", estado="NOT_MEASURED",
            obrigatoria=False))
    else:
        # Cartela e parada por desenho: a ausencia de mudanca ali nao reprova.
        # As moveis sob a capa ficam fora da conta, mas as medidas continuam
        # cobradas uma a uma (a obrigacao da politica vale para elas).
        movem = sum(m["movimento_observado"] for m in moveis)
        detalhe = (f"{movem}/{len(moveis)} tomadas moveis com mudanca de pixels >= "
                   f"{politica.mudanca_pixel_min:g}")
        if moveis_ocultos:
            detalhe += f"; {moveis_ocultos} sob a capa"
        checagens.append(Checagem("movimento_no_mp4", bool(moveis) and movem == len(moveis),
            detalhe, "mudanca medida em ambas as comparacoes interiores",
            obrigatoria=politica.movimento_obrigatorio))
    # A marca `estatico` nao basta: a cartela tem de ficar parada nos pixels.
    estaticas = [m for m in medidas if m["estatico"]]
    estaticas_ocultas = estaticas_declaradas - len(estaticas)
    esperado_parada = (f"mudanca de pixels <= {politica.mudanca_pixel_estatico_max:g} "
                       "em toda tomada estatica")
    if not estaticas_declaradas:
        checagens.append(Checagem("cartela_parada_no_mp4", True, "sem tomada estatica",
                                  esperado_parada, estado="NOT_MEASURED",
                                  obrigatoria=False))
    elif erros_mov:
        # Com a linha do tempo interrompida por um erro nao se afirma que a
        # cartela ficou parada.
        checagens.append(Checagem("cartela_parada_no_mp4", False,
            f"{len(estaticas)}/{estaticas_declaradas} tomadas estaticas medidas; erros="
            + (",".join(erros_mov) or "sem amostra"),
            esperado_parada, estado="NOT_MEASURED",
            obrigatoria=politica.movimento_obrigatorio))
    elif not estaticas and estaticas_ocultas == estaticas_declaradas:
        # Nenhuma estatica ficou fora da capa: nao ha o que medir. Coberta pela
        # capa nao e erro de medicao, entao avisa sem reprovar.
        checagens.append(Checagem("cartela_parada_no_mp4", False,
            f"0/{estaticas_declaradas} tomadas estaticas medidas; "
            f"{estaticas_ocultas} sob a capa",
            esperado_parada, estado="NOT_MEASURED", obrigatoria=False))
    else:
        # As estaticas sob a capa ficam fora da conta, mas as medidas continuam
        # cobradas: uma cartela que se move no meio do video reprova.
        paradas = sum(m["parada_observada"] for m in estaticas)
        pior = max(max(m["mudanca_pixel_media"]) for m in estaticas)
        detalhe = (f"{paradas}/{len(estaticas)} tomadas estaticas paradas "
                   f"(maior mudanca {pior:.2f})")
        if estaticas_ocultas:
            detalhe += f"; {estaticas_ocultas} sob a capa"
        checagens.append(Checagem("cartela_parada_no_mp4", paradas == len(estaticas),
            detalhe, esperado_parada,
            obrigatoria=politica.movimento_obrigatorio))
    todas_whisper, origens, num_cenas = _validar_recibo_alinhamento(pasta, roteiro)
    detalhes["origens_tempos"] = origens or ["unknown"]
    if todas_whisper:
        detalhes["alinhamento"] = "tempos medidos por whisper_word_alignment"
        detalhes["limites"] = [
            "OCR removido por decisão do usuário; texto e legibilidade nao sao lidos no MP4",
            "mudanca de pixels nao comprova movimento estetico ou semantica",
            "alinhamento medido na fonte (fala-NN + legendas), nao por OCR nos quadros do MP4",
        ]
        checagens.append(Checagem(
            "alinhamento_audio_legenda",
            True,
            f"origem_tempos: whisper_word_alignment ({num_cenas} cenas)",
            "whisper_word_alignment em todas as cenas com recibo alinhamento.json valido",
            estado="PASS",
            obrigatoria=politica.alinhamento_obrigatorio,
        ))
    else:
        detalhes["alinhamento"] = "timings do provedor ou estimativas nao medem alinhamento no MP4"
        checagens.append(Checagem(
            "alinhamento_audio_legenda",
            False,
            "nenhum avaliador medido e calibrado disponivel",
            "evidencia automatica vinculada ao MP4 e politica",
            estado="NOT_MEASURED",
            obrigatoria=politica.alinhamento_obrigatorio,
        ))
    for nome, obrigatoria in (
            ("relacao_imagem_fala", politica.semantica_obrigatoria),
            ("revisao_audiovisual_integral", politica.revisao_integral_obrigatoria)):
        checagens.append(Checagem(nome, False, "nenhum avaliador medido e calibrado disponivel",
                                  "evidencia automatica vinculada ao MP4 e politica",
                                  estado="NOT_MEASURED", obrigatoria=obrigatoria))
    return checagens, detalhes
