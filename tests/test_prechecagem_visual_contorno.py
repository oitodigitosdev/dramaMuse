"""Regressao offline da banda do titulo: textura escura x contorno claro.

Cobre os dois achados da amostra real: a textura escura de fundo (still 1)
nao deve virar falso positivo, e um contorno claro vertical que atravessa a
banda e continua abaixo dela (stills 2-4) deve ser invasao. A banda precisa
alcancar a linha vermelha em ~18% do quadro, sem mudar o recorte do palco.
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw

from dramamuse import prechecagem_visual as pc

LARGURA, ALTURA = 1080, 1920


def _base(cor: tuple[int, int, int] = (0, 0, 0)) -> Image.Image:
    return Image.new("RGB", (LARGURA, ALTURA), cor)


def _textura_escura(caminho: Path) -> Path:
    """Fundo escuro com variacao de baixa intensidade (textura do still 1)."""
    im = _base((30, 26, 22))
    rng = random.Random(7)
    desenho = ImageDraw.Draw(im)
    for y in range(0, ALTURA, 6):
        ruido = rng.randint(-25, 25)
        cor = tuple(max(0, min(255, canal + ruido)) for canal in (30, 26, 22))
        desenho.rectangle((0, y, LARGURA, y + 5), fill=cor)
    desenho.rectangle((300, 200, 780, 300), fill=(242, 234, 216))  # titulo
    desenho.rectangle((280, 340, 800, 355), fill=(201, 42, 42))   # linha ~18%
    im.save(caminho, format="PNG")
    return caminho


def _contorno_claro(caminho: Path) -> Path:
    """Adesivo com moldura clara que cruza a banda e continua abaixo dela."""
    im = _base()
    desenho = ImageDraw.Draw(im)
    # Fica ao lado do titulo para nao fundir com as letras; continua abaixo
    # da borda inferior da banda.
    desenho.rectangle((850, 0, 880, 900), fill=(240, 240, 240))
    desenho.rectangle((300, 200, 780, 300), fill=(242, 234, 216))
    desenho.rectangle((280, 340, 800, 355), fill=(201, 42, 42))
    im.save(caminho, format="PNG")
    return caminho


def _titulo_abaixo_dos_15(caminho: Path) -> Path:
    """Titulo e linha vermelha inteiramente abaixo dos 15% de recorte do palco."""
    im = _base()
    desenho = ImageDraw.Draw(im)
    desenho.rectangle((300, 310, 780, 340), fill=(242, 234, 216))
    desenho.rectangle((280, 345, 800, 355), fill=(201, 42, 42))  # ~18%
    im.save(caminho, format="PNG")
    return caminho


def _alertas_titulo(medicoes: dict) -> list[dict]:
    return [
        alerta for alerta in medicoes["alertas"]
        if alerta["tipo"] == "risco_titulos_cobertos"
    ]


def test_textura_escura_de_fundo_nao_e_invasao(tmp_path):
    caminho = _textura_escura(tmp_path / "frame_1.png")
    dados = pc.metricas_do_still(caminho)
    assert dados["contorno_claro"] is False
    assert dados["fracao_estranhos"] < pc.LIMIAR_ESTRANHO_TITULO
    assert dados["situacao_titulo"] == "livre"
    assert dados["risco_titulo"] is False


def test_contorno_claro_vertical_que_cruza_a_banda_e_invasao(tmp_path):
    caminho = _contorno_claro(tmp_path / "frame_2.png")
    dados = pc.metricas_do_still(caminho)
    assert dados["contorno_claro"] is True
    assert dados["situacao_titulo"] == "invadido"
    assert dados["risco_titulo"] is True


def test_contorno_claro_alerta_o_conjunto(tmp_path):
    stills = [
        _contorno_claro(tmp_path / "frame_2.png"),
        _contorno_claro(tmp_path / "frame_3.png"),
    ]
    medicoes = pc.analisar_stills(stills)
    riscos = _alertas_titulo(medicoes)
    assert len(riscos) == 1
    assert riscos[0]["stills_com_risco"] == 2
    assert riscos[0]["stills_com_contorno"] == 2
    assert riscos[0]["arquivos"] == ["frame_2.png", "frame_3.png"]


def test_banda_do_titulo_alcanca_a_linha_vermelha_em_18(tmp_path):
    caminho = _titulo_abaixo_dos_15(tmp_path / "frame_1.png")
    dados = pc.metricas_do_still(caminho)
    # O recorte do palco continua nos 15%; so a banda do titulo cresce.
    assert pc._medir.CARD_RECORTE_TOPO == 0.15
    assert pc.BANDA_TITULO_FRACAO > pc._medir.CARD_RECORTE_TOPO
    assert dados["fracao_claros"] >= pc.LIMIAR_CLAROS_TITULO
    assert dados["fracao_vermelhos"] >= pc.LIMIAR_VERMELHOS_TITULO
    assert dados["situacao_titulo"] == "livre"


def test_diferenca_escura_forte_ainda_conta_como_invasao(tmp_path):
    im = _base()
    desenho = ImageDraw.Draw(im)
    # Mesmo recorte escuro dos testes antigos: cobre a banda, mas o fundo do
    # palco continua preto para a cor de borda nao absorver o recorte.
    desenho.rectangle(
        (0, 0, LARGURA, round(ALTURA * pc._medir.CARD_RECORTE_TOPO)),
        fill=(50, 45, 40),
    )
    im.save(tmp_path / "frame_1.png", format="PNG")
    dados = pc.metricas_do_still(tmp_path / "frame_1.png")
    assert dados["fracao_estranhos"] >= pc.LIMIAR_ESTRANHO_TITULO
    assert dados["situacao_titulo"] == "invadido"
