"""Regressao offline da pre-checagem de titulo (sem ffmpeg, sem API).

Cobre o achado que a heuristica antiga perdeu: recorte escuro invadindo a
banda do titulo nao gera brilho alto, mas quebra a assinatura clara/vermelha.
Os fixtures usam palco preto, entao `ocupacao_baixa` e um achado legitimo e os
testes olham so os alertas de titulo.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from dramamuse import prechecagem_visual as pc

LARGURA, ALTURA = 1080, 1920
FIM_BANDA = round(ALTURA * pc._medir.CARD_RECORTE_TOPO)


def _base(cor: tuple[int, int, int] = (0, 0, 0)) -> Image.Image:
    return Image.new("RGB", (LARGURA, ALTURA), cor)


def _titulo_livre(caminho: Path) -> Path:
    im = _base()
    d = ImageDraw.Draw(im)
    d.rectangle((300, 60, 780, 160), fill=(242, 234, 216))  # texto osso
    d.rectangle((280, 200, 800, 214), fill=(201, 42, 42))   # linha vermelha
    im.save(caminho, format="PNG")
    return caminho


def _sem_titulo(caminho: Path) -> Path:
    _base().save(caminho, format="PNG")
    return caminho


def _titulo_com_recorte_escuro(caminho: Path, x0: int = 560) -> Path:
    im = _base()
    d = ImageDraw.Draw(im)
    d.rectangle((300, 60, 560, 160), fill=(242, 234, 216))
    d.rectangle((x0, 0, LARGURA, FIM_BANDA), fill=(50, 45, 40))
    im.save(caminho, format="PNG")
    return caminho


def _recorte_escuro_sem_titulo(caminho: Path) -> Path:
    im = _base()
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, LARGURA, FIM_BANDA), fill=(48, 44, 40))
    im.save(caminho, format="PNG")
    return caminho


def _alertas_titulo(medicoes: dict) -> list[dict]:
    """Só os alertas de layout do titulo; `ocupacao_baixa` e outro achado."""
    return [
        alerta for alerta in medicoes["alertas"]
        if alerta["tipo"] == "risco_titulos_cobertos"
    ]


def test_titulo_livre_nao_alerta_e_marca_livre(tmp_path):
    stills = [_titulo_livre(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    # O palco dos fixtures e vazio (fundo preto), entao `ocupacao_baixa` e um
    # achado legitimo; o que este teste separa e o layout do titulo.
    assert _alertas_titulo(medicoes) == []
    assert medicoes["stills_sem_sinal"] == 0
    assert all(s["situacao_titulo"] == "livre" for s in medicoes["stills"])
    assert all(s["risco_titulo"] is False for s in medicoes["stills"])
    texto = pc.texto_achados(medicoes)
    assert "frame_0.png=" in texto
    assert "livre" in texto
    assert "risco_titulos_cobertos" not in texto


def test_recorte_escuro_parcial_na_banda_alerta_por_quadro(tmp_path):
    stills = [
        _titulo_com_recorte_escuro(tmp_path / "frame_1.png"),
        _sem_titulo(tmp_path / "frame_2.png"),
        _sem_titulo(tmp_path / "frame_3.png"),
        _sem_titulo(tmp_path / "frame_4.png"),
    ]
    medicoes = pc.analisar_stills(stills)
    riscos = _alertas_titulo(medicoes)
    assert len(riscos) == 1
    assert riscos[0]["stills_com_risco"] == 1
    assert riscos[0]["arquivos"] == ["frame_1.png"]
    assert medicoes["stills"][0]["situacao_titulo"] == "invadido"
    assert medicoes["stills"][0]["fracao_estranhos"] >= pc.LIMIAR_ESTRANHO_TITULO


def test_recorte_escuro_cobrindo_titulo_inteiro_alerta(tmp_path):
    stills = [_recorte_escuro_sem_titulo(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    tipos = [a["tipo"] for a in medicoes["alertas"]]
    assert "risco_titulos_cobertos" in tipos
    assert all(s["situacao_titulo"] == "invadido" for s in medicoes["stills"])


def test_titulo_ausente_nao_alerta_e_nao_declara_limpo(tmp_path):
    stills = [_sem_titulo(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    assert _alertas_titulo(medicoes) == []
    assert medicoes["stills_sem_sinal"] == 4
    assert all(s["situacao_titulo"] == "sem_sinal" for s in medicoes["stills"])
    texto = pc.texto_achados(medicoes)
    assert "risco_titulos_cobertos" not in texto
    assert " as clean" not in texto


def test_ruido_espurio_e_objeto_pequeno_nao_alertam(tmp_path):
    caminho = _titulo_livre(tmp_path / "frame_1.png")
    with Image.open(caminho) as im:
        desenho = ImageDraw.Draw(im)
        # Ruido de baixo contraste (abaixo de DISTANCIA_ESTRANHO) e um objeto
        # pequeno que fica longe do limiar de invasao.
        desenho.rectangle((0, 220, 40, 260), fill=(10, 9, 8))
        desenho.rectangle((900, 80, 980, 160), fill=(60, 60, 60))
        im.save(caminho, format="PNG")
    medicoes = pc.analisar_stills([caminho])
    assert _alertas_titulo(medicoes) == []
    assert medicoes["stills"][0]["situacao_titulo"] == "livre"
    assert medicoes["stills"][0]["fracao_estranhos"] < pc.LIMIAR_ESTRANHO_TITULO
