"""Observed MP4 samples, separate from unmeasured editorial judgments."""
from __future__ import annotations

import csv
import io
import math
import os
import re
import shutil
import subprocess
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageStat

from .contrato import Checagem

if TYPE_CHECKING:
    from .verificar import EstadoChecagem


# Faixa vertical onde a legenda queimada mora: MARGIN_V 420 (subs.py) deixa o
# texto em ~0.68..0.78 e o legado 160 em ~0.81..0.92, entao a mesma faixa mede
# episodio velho e novo. Fica em sincronia com verificar.FAIXA_LEGENDA.
FAIXA_LEGENDA = (0.64, 0.97)


@dataclass(frozen=True)
class PoliticaAV:
    versao: str = "av-amostras-v1"
    texto_obrigatorio: bool = True
    movimento_obrigatorio: bool = False
    alinhamento_obrigatorio: bool = False
    semantica_obrigatoria: bool = False
    revisao_integral_obrigatoria: bool = False
    altura_glifo_min_relativa: float = 0.02
    mudanca_pixel_min: float = 1.0

    def __post_init__(self):
        if not 0 < self.altura_glifo_min_relativa < 1 or not 0 < self.mudanca_pixel_min < 255:
            raise ValueError("limites de observacao invalidos")


def politica(manifesto: dict, tomadas_obrigatorias: bool = False) -> PoliticaAV:
    config = manifesto.get("politica_av", {})
    if not isinstance(config, dict):
        raise ValueError("politica_av deve ser um objeto")
    allowed = set(PoliticaAV.__dataclass_fields__) - {"versao"}
    if set(config) - allowed:
        raise ValueError("campo desconhecido em politica_av")
    for name, value in config.items():
        if name.endswith("_obrigatorio") or name.endswith("_obrigatoria"):
            if not isinstance(value, bool):
                raise ValueError("obrigacao audiovisual deve ser booleana")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("limite audiovisual deve ser numero finito")
    values = {"movimento_obrigatorio": tomadas_obrigatorias, **config}
    if config.get("texto_obrigatorio") is False or (tomadas_obrigatorias and config.get("movimento_obrigatorio") is False):
        raise ValueError("politica nao pode remover obrigacoes do perfil")
    return PoliticaAV(**values)


def _tokens(texto: str) -> list[str]:
    normal = unicodedata.normalize("NFKD", texto.casefold())
    normal = "".join(c for c in normal if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", normal)


def _quadro(mp4: str, tempo: float) -> Image.Image:
    resultado = subprocess.run(
        ["ffmpeg", "-v", "error", "-threads", "1", "-ss", f"{tempo:.4f}",
         "-i", mp4, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True, check=True, timeout=30)
    with Image.open(io.BytesIO(resultado.stdout)) as imagem:
        return imagem.convert("RGB")


def _ocr(imagem: Image.Image) -> list[dict]:
    executavel = shutil.which(os.getenv("DRAMAMUSE_TESSERACT", "tesseract"))
    if not executavel:
        raise FileNotFoundError("tesseract indisponivel")
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")
    resultado = subprocess.run(
        [executavel, "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
        input=buffer.getvalue(), capture_output=True, check=True, timeout=30)
    linhas = csv.DictReader(io.StringIO(resultado.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [dict(texto=l["text"], altura=int(l["height"]),
                 linha=(l["block_num"], l["par_num"], l["line_num"]))
            for l in linhas if l.get("level") == "5" and _tokens(l.get("text", ""))]


def _mascara_legenda(imagem: Image.Image, limiar: int = 190, tolerancia_croma: int = 16,
                     com_enfase: bool = True) -> Image.Image:
    """Keep only subtitle-coloured pixels (white, yellow and the crimson emphasis).

    Busy backgrounds make tesseract miss burned subtitles that are plainly visible
    (E14: 7/41 false negatives). The mask removes the background, so text that was
    not rendered in subtitle colours still cannot be found. Pixels are also
    required to have |R-G| <= tolerancia_croma: real subtitles are yellow
    (R=G=255) or white, while warm glows (E15: lamp light behind the "al" of
    "already", ~R 240-255, G 190-230) pass R>190 and G>190 and would otherwise
    glue a phantom glyph onto the word. The third emphasis colour
    (&H003333FF& = 255,51,51) is crimson: R high, G and B both low and close
    to each other, so lamp glow (G > 85) and dark background still fail."""
    vermelho, verde, azul = imagem.split()
    r = vermelho.point(lambda v: 255 if v > limiar else 0)
    verde_alto = verde.point(lambda v: 255 if v > limiar else 0)
    croma_rg = ImageChops.difference(vermelho, verde).point(lambda v: 255 if v <= tolerancia_croma else 0)
    legenda = ImageChops.multiply(ImageChops.multiply(r, verde_alto), croma_rg)
    if not com_enfase:
        return ImageChops.invert(legenda).convert("RGB")
    verde_baixo = verde.point(lambda v: 255 if v <= 85 else 0)
    azul_baixo = azul.point(lambda v: 255 if v <= 85 else 0)
    croma_gb = ImageChops.difference(verde, azul).point(lambda v: 255 if v <= tolerancia_croma else 0)
    enfase = ImageChops.multiply(ImageChops.multiply(verde_baixo, azul_baixo), croma_gb)
    texto = ImageChops.lighter(legenda, ImageChops.multiply(r, enfase))
    return ImageChops.invert(texto).convert("RGB")


def _mascara_bloco_central(mascara: Image.Image, vao: int = 40) -> Image.Image:
    """Zera a tinta fora do bloco de legenda que contem o centro do quadro.

    A legenda e centrada (Alignment=2), mas um objeto claro e acromatico na
    mesma faixa entra na mascara: no E21 a lanterna a direita de "wears" era
    lida como "4" e colava na legenda. O bloco central preserva o texto e
    descarta o objeto; sem bloco cobrindo o centro, a mascara volta intacta.
    """
    largura, altura = mascara.size
    tinta = mascara.convert("L").point(lambda v: 255 if v < 128 else 0)
    colunas = tinta.resize((largura, 1), Image.BOX).point(lambda v: 255 if v > 0 else 0)
    faixas: list[tuple[int, int]] = []
    for x in range(largura):
        tem_tinta = colunas.getpixel((x, 0)) > 0
        if tem_tinta and faixas and x - faixas[-1][1] <= vao:
            faixas[-1] = (faixas[-1][0], x)
        elif tem_tinta:
            faixas.append((x, x))
    centro = largura // 2
    bloco = next((f for f in faixas if f[0] <= centro <= f[1]), None)
    if bloco is None:
        return mascara
    dentro = Image.new("L", (largura, altura), 0)
    dentro.paste(255, (bloco[0], 0, bloco[1] + 1, altura))
    return Image.composite(mascara, Image.new("RGB", mascara.size, "white"), dentro)


def _texto(mp4: str, tempo: float, esperado: str, gancho: bool,
           politica: PoliticaAV) -> dict:
    quadro = _quadro(mp4, tempo)
    largura, altura = quadro.size
    topo = 0 if gancho else int(altura * FAIXA_LEGENDA[0])
    base = int(altura * 0.55) if gancho else int(altura * FAIXA_LEGENDA[1])
    recorte = quadro.crop((0, topo, largura, base))
    bruto = _medir_texto(_ocr(recorte), tempo, esperado, gancho, altura, politica)
    # Gancho e texto grande da capa no topo, nao legenda karaoke: o passe bruto
    # basta; as mascaras de cor de legenda so fazem sentido para legenda.
    if gancho or (bruto["texto_presente"] and bruto["legibilidade_geometrica"]):
        return {**bruto, "ocr": "bruto"}
    # Luz de cena na cor da enfase (LED carmim) cola um glifo na palavra.
    # A mascara amarela/branca ja tem a legenda; a enfase so entra se ela falhar.
    # Em BT.709 (ARGS_COR_BT709), o amarelo do karaoke decodifica como ~(255,237,0)
    # (|R-G| ~18-20); o segundo passe (210, 24) cobre esses quadros sem mexer nos demais.
    mascarado = bruto
    for limiar, tol in ((190, 16), (210, 24)):
        for com_enfase, rotulo in ((False, "mascara_sem_enfase"), (True, "mascara_legenda")):
            mascarado = _medir_texto(
                _ocr(_mascara_legenda(recorte, limiar=limiar, tolerancia_croma=tol,
                                      com_enfase=com_enfase)),
                tempo, esperado, gancho, altura, politica)
            if mascarado["texto_presente"] and mascarado["legibilidade_geometrica"]:
                return {**mascarado, "ocr": rotulo, "texto_ocr_bruto": bruto["texto_ocr"]}
    # Ultimo passe: o objeto claro e acromatico pode ficar na mesma faixa do
    # texto (E21), entao a mascara boa ainda falha. O bloco central descarta o
    # que esta fora da legenda antes do OCR.
    mascarado = _medir_texto(
        _ocr(_mascara_bloco_central(
            _mascara_legenda(recorte, limiar=210, tolerancia_croma=24))),
        tempo, esperado, gancho, altura, politica)
    if mascarado["texto_presente"] and mascarado["legibilidade_geometrica"]:
        return {**mascarado, "ocr": "mascara_bloco_central", "texto_ocr_bruto": bruto["texto_ocr"]}
    return {**bruto, "ocr": "bruto", "texto_ocr_mascara": mascarado["texto_ocr"]}


def _medir_texto(palavras: list[dict], tempo: float, esperado: str, gancho: bool,
                 altura: int, politica: PoliticaAV) -> dict:
    visto = [t for palavra in palavras for t in _tokens(palavra["texto"])]
    alvo = _tokens(esperado)
    inicio = next((i for i in range(len(visto) - len(alvo) + 1)
                   if visto[i:i + len(alvo)] == alvo), None) if alvo else None
    presente = inicio is not None
    # OCR words can contain punctuation, so match glyphs through their token spans.
    indices = []
    pos = 0
    for i, palavra in enumerate(palavras):
        fim = pos + len(_tokens(palavra["texto"]))
        if presente and pos < inicio + len(alvo) and fim > inicio:
            indices.append(i)
        pos = fim
    observadas = [palavras[i] for i in indices]
    altura_min = min((p["altura"] for p in observadas), default=0)
    linhas = len({p["linha"] for p in observadas})
    legivel = presente and altura_min / altura >= politica.altura_glifo_min_relativa
    if not gancho:
        legivel = legivel and linhas <= 2
    return {"tempo_s": tempo, "esperado": esperado,
            "texto_ocr": " ".join(p["texto"] for p in palavras),
            "texto_presente": presente, "altura_glifo_min_px": altura_min,
            "altura_quadro_px": altura, "linhas": linhas, "legibilidade_geometrica": legivel}


def _instantes(ini: float, fim: float, gancho: bool) -> list[float]:
    # Frame 0 hides the hook's first glyph. The cue midpoint lands on the karaoke fill.
    if gancho:
        return [0.0, 0.2]
    meio = (ini + fim) / 2
    if fim - ini < 0.35:
        return [meio]
    return [meio, ini + (fim - ini) * 0.25, ini + (fim - ini) * 0.75]


def medir(pasta: str, roteiro: dict, manifesto: dict,
          eventos: list[tuple[float, float, str]],
          politica: PoliticaAV = PoliticaAV()) -> tuple[list[Checagem], dict]:
    mp4 = os.path.join(pasta, "short.mp4")
    checagens: list[Checagem] = []
    detalhes = {"politica": politica.versao, "parametros_politica": asdict(politica), "metodo_texto": "tesseract-MP4-amostras",
                "amostras_texto": [], "amostras_movimento": [],
                "limites": ["OCR em amostras, nao revisao audiovisual integral",
                             "altura de glifo nao mede compreensao nem contraste integral",
                             "mudanca de pixels nao comprova movimento estetico ou semantica",
                             "nao mede palavras faladas nem alinhamento audio-legenda"]}
    pedidos = [(_instantes(ini, fim, False), texto, False)
               for ini, fim, texto in eventos if math.isfinite(ini) and math.isfinite(fim) and fim > ini >= 0]
    # O texto do gancho fica so na capa/frame 0; a OCR mede as legendas faladas.
    amostras = detalhes["amostras_texto"]
    erros = []

    def _processar_pedido(pedido):
        instantes, texto, eh_gancho = pedido
        escolhida = None
        erro_total = None
        for tempo in instantes:
            try:
                amostra = _texto(mp4, tempo, texto, eh_gancho, politica)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError) as erro:
                erro_total = type(erro).__name__
                continue
            if amostra["texto_presente"] and amostra["legibilidade_geometrica"]:
                escolhida = amostra
                break
            if escolhida is None:
                escolhida = amostra
        if escolhida is None:
            return None, erro_total or "sem leitura"
        return escolhida, None

    resultados_texto = []
    if pedidos:
        with ThreadPoolExecutor(max_workers=4) as executor:
            resultados_texto = list(executor.map(_processar_pedido, pedidos))
    for (escolhida, erro), (_tempos_pedido, _texto_pedido, eh_gancho) in zip(resultados_texto, pedidos):
        if escolhida is None:
            erros.append(erro)
            continue
        escolhida["tipo"] = "gancho" if eh_gancho else "legenda"
        amostras.append(escolhida)
    if erros or not pedidos:
        estado: EstadoChecagem = "NOT_MEASURED"
        valor = f"{len(amostras)}/{len(pedidos)} amostras; erros=" + (",".join(erros) or "sem eventos")
        for nome in ("texto_no_mp4", "legibilidade_amostrada"):
            checagens.append(Checagem(nome, False, valor, "todas as amostras medidas",
                                      estado=estado, obrigatoria=politica.texto_obrigatorio))
    else:
        presentes = sum(a["texto_presente"] for a in amostras)
        legiveis = sum(a["legibilidade_geometrica"] for a in amostras)
        checagens += [
            Checagem("texto_no_mp4", presentes == len(pedidos),
                     f"{presentes}/{len(pedidos)} textos exatos em amostras",
                     "texto esperado presente em cada amostra", obrigatoria=politica.texto_obrigatorio),
            Checagem("legibilidade_amostrada", legiveis == len(pedidos),
                     f"{legiveis}/{len(pedidos)} amostras com glifos e linhas conformes",
                     f"glifos >= {politica.altura_glifo_min_relativa:g} da altura; legenda <=2 linhas",
                     obrigatoria=politica.texto_obrigatorio)]
    tomadas = manifesto.get("tomadas") or []
    erros_mov = []

    def _medir_tomada(inicio_tomada: float, tomada: dict):
        duracao = float(tomada["duracao_s"])
        if not math.isfinite(duracao) or duracao <= 0:
            raise ValueError("duracao invalida")
        tempos = [inicio_tomada + duracao * frac for frac in (0.2, 0.5, 0.8)]
        quadros = []
        for tempo in tempos:
            imagem = _quadro(mp4, tempo).convert("L")
            w, h = imagem.size
            quadros.append(imagem.crop((int(w * .1), int(h * .35),
                                        int(w * .9), int(h * .55))).resize((160, 96)))
        mudancas = [ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
                    for a, b in zip(quadros, quadros[1:])]
        return {"inicio_s": inicio_tomada, "tempos_s": tempos,
                "mudanca_pixel_media": mudancas,
                "movimento_observado": all(m >= politica.mudanca_pixel_min for m in mudancas)}, duracao

    # Inicios "otimistas" (como se todas as tomadas fossem validas) para rodar
    # as tomadas em paralelo; na reconciliacao abaixo uma falha anterior e
    # corrigida rodando a tomada seguinte no inicio real.
    inicios_previstos = []
    inicio_previsto = 0.0
    for tomada in tomadas:
        inicios_previstos.append(inicio_previsto)
        try:
            duracao_prevista = float(tomada["duracao_s"])
        except (ValueError, KeyError, TypeError):
            continue
        if math.isfinite(duracao_prevista) and duracao_prevista > 0:
            inicio_previsto += duracao_prevista

    def _trabalho_tomada(item):
        inicio_tomada, tomada = item
        try:
            amostra_tomada, duracao_tomada = _medir_tomada(inicio_tomada, tomada)
            return amostra_tomada, duracao_tomada, None
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as erro:
            return None, None, type(erro).__name__

    resultados_mov = []
    if tomadas:
        with ThreadPoolExecutor(max_workers=4) as executor:
            resultados_mov = list(executor.map(
                _trabalho_tomada, zip(inicios_previstos, tomadas)))
    inicio = 0.0
    for tomada, inicio_previsto_t, (amostra_tomada, duracao_tomada, erro_tomada) in zip(
            tomadas, inicios_previstos, resultados_mov):
        if abs(inicio_previsto_t - inicio) <= 1e-12:
            if amostra_tomada is None:
                erros_mov.append(erro_tomada)
            else:
                detalhes["amostras_movimento"].append(amostra_tomada)
                inicio += duracao_tomada
            continue
        try:
            amostra_tomada, duracao_tomada = _medir_tomada(inicio, tomada)
            detalhes["amostras_movimento"].append(amostra_tomada)
            inicio += duracao_tomada
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as erro:
            erros_mov.append(type(erro).__name__)
    medidas = detalhes["amostras_movimento"]
    if erros_mov or not tomadas:
        checagens.append(Checagem("movimento_no_mp4", False,
            f"{len(medidas)}/{len(tomadas)} tomadas; erros=" + (",".join(erros_mov) or "sem tomadas"),
            "mudanca de pixels no interior de cada tomada", estado="NOT_MEASURED",
            obrigatoria=politica.movimento_obrigatorio))
    else:
        movem = sum(m["movimento_observado"] for m in medidas)
        checagens.append(Checagem("movimento_no_mp4", movem == len(tomadas),
            f"{movem}/{len(tomadas)} tomadas com mudanca de pixels >= {politica.mudanca_pixel_min:g}",
            "mudanca medida em ambas as comparacoes interiores", obrigatoria=politica.movimento_obrigatorio))
    narracao = roteiro.get("narracao")
    sentencas = narracao.get("sentencas") or [] if isinstance(narracao, dict) else []
    origens = sorted({str(s.get("origem_tempos", "unknown")) for s in sentencas})
    detalhes["origens_tempos"] = origens or ["unknown"]
    detalhes["alinhamento"] = "timings do provedor ou estimativas nao medem alinhamento no MP4"
    for nome, obrigatoria in (
            ("alinhamento_audio_legenda", politica.alinhamento_obrigatorio),
            ("relacao_imagem_fala", politica.semantica_obrigatoria),
            ("revisao_audiovisual_integral", politica.revisao_integral_obrigatoria)):
        checagens.append(Checagem(nome, False, "nenhum avaliador medido e calibrado disponivel",
                                  "evidencia automatica vinculada ao MP4 e politica",
                                  estado="NOT_MEASURED", obrigatoria=obrigatoria))
    return checagens, detalhes
