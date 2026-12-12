"""Regressao offline da atribuicao de `n_imagens` no Remotion M4.

Sem rede, API, node ou render: apenas o ledger de assets, a contagem por
provedor e o reuso do arquivo bruto ja presente na pasta do episodio.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from dramamuse import remotion_m4

from test_remotion_m4 import _imagem_sujeito, _plano_valido


def test_contagem_carrega_atribuicao_sem_quebrar_o_int():
    contagem = remotion_m4._ContagemImagens(
        8, runware=6, minimax=0, reuso=2,
    )
    assert contagem == 8
    assert isinstance(contagem, int)
    assert (contagem.runware, contagem.minimax, contagem.reuso) == (6, 0, 2)


def test_detalhar_separa_runware_minimax_tentativas_e_reuso():
    detalhe = remotion_m4._detalhar_imagens(
        remotion_m4._ContagemImagens(7, runware=5, minimax=1, reuso=3),
    )
    assert detalhe == {
        "n_imagens_minimax": 1,
        "n_imagens_runware": 5,
        "n_imagens_asset_tentativas": 7,
        "n_imagens_asset_reuso": 3,
    }


def test_contagem_opaca_usa_provedor_efetivo(monkeypatch):
    # Runware configurado e com chave: a contagem legada e Runware.
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-runware")
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    detalhe = remotion_m4._detalhar_imagens(2)
    assert detalhe["n_imagens_runware"] == 2
    assert detalhe["n_imagens_minimax"] == 0

    # Sem chave Runware o caminho real cai no MiniMax (chave de fixture).
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    detalhe = remotion_m4._detalhar_imagens(2)
    assert detalhe["n_imagens_runware"] == 0
    assert detalhe["n_imagens_minimax"] == 2


def test_preparar_atribui_runware_e_conta_reuso(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-runware")
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    # Estes testes medem a contagem/custo dos assets gerados, sem BiRefNet.
    monkeypatch.setenv("DRAMAMUSE_RECORTE_FUNDO", "local")

    gerados: list[str] = []

    def runware(prompt, destino, aspect, custo=None):
        gerados.append(Path(destino).name)
        if Path(destino).name.startswith("fundo-"):
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
        else:
            _imagem_sujeito(destino, 64)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", runware)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("MiniMax nao pode ser chamado com Runware disponivel")
        ),
    )

    pasta = tmp_path / "episodio"
    pasta.mkdir()
    # Dois brutos ja pagos numa execucao anterior: nao geram nem contam tentativa.
    _imagem_sujeito(pasta / "recorte-sujeito_0.png", 64)
    Image.new("RGB", (64, 64), (20, 10, 8)).save(pasta / "fundo-rua.png")

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, _plano_valido(), tmp_path / "public", capa=None,
    )

    assert len(manifest) == 7  # 5 recortes + 2 fundos (capa ausente)
    assert int(n_imagens) == 5  # 4 recortes + 1 fundo ainda gerados
    assert n_imagens.runware == 5
    assert n_imagens.minimax == 0
    assert n_imagens.reuso == 2
    assert "recorte-sujeito_0.png" not in gerados
    assert "fundo-rua.png" not in gerados

    detalhe = remotion_m4._detalhar_imagens(n_imagens)
    assert detalhe["n_imagens_runware"] == 5
    assert detalhe["n_imagens_minimax"] == 0
    assert detalhe["n_imagens_asset_tentativas"] == 5
    assert detalhe["n_imagens_asset_reuso"] == 2


def test_bruto_regenerado_por_borda_nao_conta_como_reuso(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-runware")
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    # Estes testes medem a contagem/custo dos assets gerados, sem BiRefNet.
    monkeypatch.setenv("DRAMAMUSE_RECORTE_FUNDO", "local")

    gerados: list[str] = []

    def runware(prompt, destino, aspect, custo=None):
        gerados.append(Path(destino).name)
        if Path(destino).name.startswith("fundo-"):
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
        else:
            _imagem_sujeito(destino, 64)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", runware)

    pasta = tmp_path / "episodio"
    pasta.mkdir()
    # Bruto pago numa execucao anterior, mas com borda escura: sera gerado de
    # novo e nao pode contar como reuso. O fundo valido continua sendo reuso.
    Image.new("RGB", (64, 64), (10, 10, 10)).save(pasta / "recorte-sujeito_0.png")
    Image.new("RGB", (64, 64), (20, 10, 8)).save(pasta / "fundo-rua.png")

    _, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, _plano_valido(), tmp_path / "public", capa=None,
    )

    assert "recorte-sujeito_0.png" in gerados
    assert "fundo-rua.png" not in gerados
    assert n_imagens.reuso == 1
    assert n_imagens.runware == 6
    assert int(n_imagens) == 6
