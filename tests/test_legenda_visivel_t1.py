"""T1: `_checar_legenda_visivel` otimizada (crop + split/point/multiply/histogram).

Cobre as fronteiras de cada canal dos dois predicados legados, a contagem
mista no minimo (399/400), as bordas da faixa e a equivalencia deterministica
contra a implementacao legada pixel a pixel.
"""
from __future__ import annotations

import random

from PIL import Image

from dramamuse.verificar import (
    FAIXA_LEGENDA,
    MIN_PIXELS_LEGENDA,
    _checar_legenda_visivel,
)

AMARELO = (255, 255, 0)
CARMIN = (255, 0, 0)


def _legado(quadro: Image.Image) -> bool:
    w, h = quadro.size
    px = quadro.crop((0, int(h * FAIXA_LEGENDA[0]), w, int(h * FAIXA_LEGENDA[1]))).tobytes()
    visiveis = sum(
        1
        for i in range(0, len(px), 3)
        if (px[i] > 180 and px[i + 1] > 160 and px[i + 2] < 90)
        or (px[i] > 160 and px[i + 1] < 90 and px[i + 2] < 90)
    )
    return visiveis >= MIN_PIXELS_LEGENDA


def _imagem_cheia(cor: tuple[int, int, int], *, largura: int = 500, altura: int = 20) -> Image.Image:
    return Image.new("RGB", (largura, altura), cor)


def _imagem_com_linha(cor, linha: int, *, largura: int = 500, altura: int = 20, contagem: int = 400):
    quadro = Image.new("RGB", (largura, altura), (0, 0, 0))
    for x in range(min(contagem, largura)):
        quadro.putpixel((x, linha), cor)
    return quadro


def _y_inicio(altura: int) -> int:
    return int(altura * FAIXA_LEGENDA[0])


def _y_fim(altura: int) -> int:
    return int(altura * FAIXA_LEGENDA[1])


# --- fronteiras de todos os canais -----------------------------------------


def test_fronteira_canal_r():
    # Amarelo: r>180. Carmim: r>160 (o #B32626 = 179,38,38 do polimento).
    assert _checar_legenda_visivel(_imagem_cheia((180, 255, 0))) is False
    assert _checar_legenda_visivel(_imagem_cheia((181, 255, 0))) is True
    assert _checar_legenda_visivel(_imagem_cheia((160, 0, 0))) is False
    assert _checar_legenda_visivel(_imagem_cheia((161, 0, 0))) is True
    assert _checar_legenda_visivel(_imagem_cheia((179, 38, 38))) is True


def test_fronteira_canal_g_amarelo():
    assert _checar_legenda_visivel(_imagem_cheia((255, 160, 0))) is False
    assert _checar_legenda_visivel(_imagem_cheia((255, 161, 0))) is True


def test_fronteira_canal_g_carmim():
    assert _checar_legenda_visivel(_imagem_cheia((255, 89, 0))) is True
    assert _checar_legenda_visivel(_imagem_cheia((255, 90, 0))) is False


def test_fronteira_canal_b_amarelo():
    assert _checar_legenda_visivel(_imagem_cheia((255, 255, 89))) is True
    assert _checar_legenda_visivel(_imagem_cheia((255, 255, 90))) is False


def test_fronteira_canal_b_carmim():
    assert _checar_legenda_visivel(_imagem_cheia((255, 0, 89))) is True
    assert _checar_legenda_visivel(_imagem_cheia((255, 0, 90))) is False


# --- minimo e contagem mista ------------------------------------------------


def test_contagem_mista_399_reprova_400_aprova():
    inicio = _y_inicio(20)
    quadro = Image.new("RGB", (500, 20), (0, 0, 0))
    # 399 pixels qualificados: amarelo e carmim alternados.
    for i in range(399):
        quadro.putpixel((i, inicio), AMARELO if i % 2 == 0 else CARMIN)
    assert MIN_PIXELS_LEGENDA == 400
    assert _checar_legenda_visivel(quadro) is False
    quadro.putpixel((399, inicio), CARMIN)
    assert _checar_legenda_visivel(quadro) is True


def test_contagem_soma_as_duas_cores():
    inicio = _y_inicio(20)
    quadro = Image.new("RGB", (500, 20), (0, 0, 0))
    for i in range(200):
        quadro.putpixel((i, inicio), AMARELO)
    for i in range(200, 400):
        quadro.putpixel((i, inicio), CARMIN)
    assert _checar_legenda_visivel(quadro) is True
    # Uma cor sozinha com 399 nao passa.
    quadro = Image.new("RGB", (500, 20), (0, 0, 0))
    for i in range(399):
        quadro.putpixel((i, inicio), AMARELO)
    assert _checar_legenda_visivel(quadro) is False


# --- bordas da faixa --------------------------------------------------------


def test_borda_superior_da_faixa():
    inicio = _y_inicio(20)
    assert _checar_legenda_visivel(_imagem_com_linha(AMARELO, inicio)) is True
    assert _checar_legenda_visivel(_imagem_com_linha(AMARELO, inicio - 1)) is False


def test_borda_inferior_da_faixa():
    fim = _y_fim(20)
    assert _checar_legenda_visivel(_imagem_com_linha(AMARELO, fim - 1)) is True
    assert _checar_legenda_visivel(_imagem_com_linha(AMARELO, fim)) is False


# --- equivalencia deterministica contra o legado ---------------------------


def _quadro_aleatorio(rng: random.Random, largura: int, altura: int) -> Image.Image:
    dados = bytes(rng.randrange(256) for _ in range(largura * altura * 3))
    return Image.frombytes("RGB", (largura, altura), dados)


def test_equivalencia_deterministica_contra_legado():
    rng = random.Random(20261211)
    for _ in range(80):
        largura = rng.randrange(1, 60)
        altura = rng.randrange(3, 25)
        quadro = _quadro_aleatorio(rng, largura, altura)
        assert _checar_legenda_visivel(quadro) is _legado(quadro)


def test_equivalencia_com_valores_nos_limiares():
    limiares = (0, 89, 90, 160, 161, 170, 179, 180, 181, 255)
    rng = random.Random(7)
    for _ in range(40):
        largura = rng.randrange(500, 520)
        altura = rng.randrange(3, 15)
        quadro = Image.new("RGB", (largura, altura), (0, 0, 0))
        for y in range(altura):
            for x in range(largura):
                quadro.putpixel((x, y), (rng.choice(limiares), rng.choice(limiares), rng.choice(limiares)))
        assert _checar_legenda_visivel(quadro) is _legado(quadro)
