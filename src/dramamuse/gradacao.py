"""Gradacao de cor da xilogravura: preto/off-white com acento vermelho, sempre.

A imagem paga do Runware chega colorida (camisa azul, verde, roxo) e quebra a
paleta do canal. Aqui a cor e corrigida nos pixels, depois da geracao e antes do
render, sem tocar no arquivo pago (os recibos SHA-256 de `recuperacao.json`
dependem dele) e sem depender do prompt do modelo.

Regras, deterministas e so com Pillow:

- matiz na faixa do vermelho/carmim (`MATIZ_VERMELHO`, cruzando 0) com saturacao
  suficiente: a cor e preservada, com rampa suave no matiz e na saturacao
  (`MATIZ_RAMPA_GRAUS`/`SAT_RAMPA`), sem borda dura;
- qualquer outro matiz vira a escala da xilogravura: a luminancia da imagem e
  mapeada linearmente entre `PRETO_ESCALA` e `capa.CREME` (creme quente nos claros,
  quase preto nos escuros), entao a ordem dos tons e preservada.

Tudo roda em LUTs e operacoes de canal do proprio Pillow (sem numpy, sem laco
por pixel), o que mantem o custo baixo por imagem.

    >>> from dramamuse import gradacao
    >>> gradacao.aplicar(Image.open("imagem-01.png")).save("gradeada.png")

`GRADACAO_ATIVA = False` desliga a etapa (volta a cor crua do provedor).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterable

from PIL import Image, ImageChops

# O creme e a cor da capa e dos textos do canal: a imagem graduada pousa nele.
from .capa import CREME

GRADACAO_ATIVA = True

# Ponta escura da escala (~#0d0b0a). Neutra de proposito: com 3 de diferenca
# entre canais a saturacao do resultado passa de 0,08 nos tons mais escuros (a
# saturacao e relativa e o valor e pequeno); o calor da paleta vem do creme.
PRETO_ESCALA = (13, 13, 13)

# Faixa de matiz preservada, em graus (cruzando o 0): vermelho e carmim.
MATIZ_VERMELHO = (340.0, 20.0)
# Largura da transicao fora da faixa: matiz a 10 graus dela ja e neutro.
MATIZ_RAMPA_GRAUS = 10.0
# Saturacao (0-1): abaixo de SAT_RAMPA[0] o pixel ja e cinza; acima de
# SAT_RAMPA[1] a cor e do canal (o vermelho saturado sai inteiro).
SAT_RAMPA = (0.25, 0.45)


def _suave(t: float) -> float:
    """Smoothstep: rampa com derivada zero nas pontas (sem degrau visivel)."""
    t = min(1.0, max(0.0, t))
    return t * t * (3.0 - 2.0 * t)


def _lut_matiz() -> bytes:
    """Peso (0-255) da preservacao de cor por matiz do canal H do HSV do Pillow."""
    inicio, fim = MATIZ_VERMELHO
    valores = bytearray(256)
    for i in range(256):
        graus = i * 360.0 / 255.0
        if graus >= inicio or graus <= fim:
            distancia = 0.0
        else:
            distancia = min(graus - fim, inicio - graus)
        valores[i] = round(255 * (1.0 - _suave(distancia / MATIZ_RAMPA_GRAUS)))
    return bytes(valores)


def _lut_saturacao() -> bytes:
    """Peso (0-255) da preservacao de cor por saturacao do canal S do HSV."""
    baixo, alto = SAT_RAMPA
    valores = bytearray(256)
    for i in range(256):
        valores[i] = round(255 * _suave((i / 255.0 - baixo) / (alto - baixo)))
    return bytes(valores)


def _lut_escala(canal: int) -> bytes:
    """Luminancia (0-255) -> canal `canal` entre PRETO_ESCALA e CREME, linear."""
    valores = bytearray(256)
    for i in range(256):
        t = i / 255.0
        valores[i] = round(PRETO_ESCALA[canal]
                           + (CREME[canal] - PRETO_ESCALA[canal]) * t)
    return bytes(valores)


_LUT_MATIZ = _lut_matiz()
_LUT_SATURACAO = _lut_saturacao()
_LUT_ESCALA = tuple(_lut_escala(c) for c in range(3))
_LUT_INVERSO = bytes(255 - v for v in range(256))


def aplicar(imagem: Image.Image) -> Image.Image:
    """Devolve a imagem graduada (RGB novo); a original nao e alterada."""
    rgb = imagem.convert("RGB")
    matiz, saturacao, _valor = rgb.convert("HSV").split()
    mascara = ImageChops.multiply(matiz.point(_LUT_MATIZ),
                                  saturacao.point(_LUT_SATURACAO))
    luminancia = rgb.convert("L")
    neutro = Image.merge("RGB", tuple(luminancia.point(lut) for lut in _LUT_ESCALA))
    peso = Image.merge("RGB", (mascara, mascara, mascara))
    sem_cor = mascara.point(_LUT_INVERSO)
    inverso = Image.merge("RGB", (sem_cor, sem_cor, sem_cor))
    return ImageChops.add(ImageChops.multiply(neutro, inverso),
                          ImageChops.multiply(rgb, peso))


def graduadas(caminhos: Iterable[str]) -> tuple[dict[str, str], str]:
    """Copia graduada de cada caminho num diretorio temporario.

    Devolve `({origem: copia}, diretorio)`; sem `GRADACAO_ATIVA` devolve
    `({}, "")`. Imagem ausente ou ilegivel fica fora do mapa, e o render
    reclama dela como sempre. Chame `limpar(diretorio)` no fim.
    """
    if not GRADACAO_ATIVA:
        return {}, ""
    from . import estilo_xilogravura
    if estilo_xilogravura.estilo_ativo_nome() != "xilogravura":
        return {}, ""
    mapa: dict[str, str] = {}
    pasta = tempfile.mkdtemp(prefix="dramamuse-gradacao-")
    try:
        for origem in dict.fromkeys(str(c) for c in caminhos):
            nome = os.path.splitext(os.path.basename(origem))[0] or "imagem"
            destino = os.path.join(pasta, f"{len(mapa):02d}-{nome}.png")
            try:
                with Image.open(origem) as im:
                    # PNG lossless sem filtro: o ffmpeg le igual e a gravacao nao
                    # pesa no tempo do render (compress_level 6 custa ~300 ms).
                    aplicar(im).save(destino, format="PNG", compress_level=0)
            except (OSError, ValueError):
                continue
            mapa[origem] = destino
    except BaseException:
        limpar(pasta)
        raise
    if not mapa:
        limpar(pasta)
        return {}, ""
    return mapa, pasta


def limpar(pasta: str) -> None:
    """Apaga o diretorio temporario de `graduadas`; vazio/None nao faz nada."""
    if pasta:
        shutil.rmtree(pasta, ignore_errors=True)
