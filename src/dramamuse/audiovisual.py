"""Amostras do MP4 que o verificar mede de fato.

Texto e legibilidade nao sao lidos. O OCR saiu por decisao do usuario.
Movimento continua sendo mudanca de pixels no miolo de cada tomada.
"""
from __future__ import annotations

import io
import math
import os
import subprocess
from dataclasses import asdict, dataclass

from PIL import Image, ImageChops, ImageStat

from .contrato import Checagem
from .render import MOVIMENTO_ESTATICO


MOTIVO_OCR_REMOVIDO = "OCR removido por decisão do usuário"
CAMPOS_OCR_REMOVIDOS = frozenset({"texto_obrigatorio", "altura_glifo_min_relativa"})


@dataclass(frozen=True)
class PoliticaAV:
    versao: str = "av-sem-ocr-v1"
    movimento_obrigatorio: bool = False
    alinhamento_obrigatorio: bool = False
    semantica_obrigatoria: bool = False
    revisao_integral_obrigatoria: bool = False
    mudanca_pixel_min: float = 1.0

    def __post_init__(self):
        if not 0 < self.mudanca_pixel_min < 255:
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
    de mudanca de pixels; as demais continuam medidas uma a uma.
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
    erros_mov = []
    for tomada in tomadas:
        try:
            duracao = float(tomada["duracao_s"])
            if not math.isfinite(duracao) or duracao <= 0:
                raise ValueError("duracao invalida")
            tempos = [inicio + duracao * frac for frac in (0.2, 0.5, 0.8)]
            quadros = []
            for tempo in tempos:
                imagem = _quadro(mp4, tempo).convert("L")
                w, h = imagem.size
                quadros.append(imagem.crop((int(w * .1), int(h * .35),
                                            int(w * .9), int(h * .55))).resize((160, 96)))
            mudancas = [ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
                        for a, b in zip(quadros, quadros[1:])]
            amostras_movimento.append({"inicio_s": inicio,
                "tempos_s": tempos, "mudanca_pixel_media": mudancas,
                "estatico": tomada.get("movimento") == MOVIMENTO_ESTATICO,
                "movimento_observado": all(m >= politica.mudanca_pixel_min for m in mudancas)})
            inicio += duracao
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as erro:
            erros_mov.append(type(erro).__name__)
    medidas = amostras_movimento
    if erros_mov or not tomadas:
        checagens.append(Checagem("movimento_no_mp4", False,
            f"{len(medidas)}/{len(tomadas)} tomadas; erros=" + (",".join(erros_mov) or "sem tomadas"),
            "mudanca de pixels no interior de cada tomada", estado="NOT_MEASURED",
            obrigatoria=politica.movimento_obrigatorio))
    else:
        # Cartela e parada por desenho: a ausencia de mudanca ali nao reprova.
        moveis = [m for m in medidas if not m["estatico"]]
        movem = sum(m["movimento_observado"] for m in moveis)
        checagens.append(Checagem("movimento_no_mp4", bool(moveis) and movem == len(moveis),
            f"{movem}/{len(moveis)} tomadas moveis com mudanca de pixels >= "
            f"{politica.mudanca_pixel_min:g}",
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
