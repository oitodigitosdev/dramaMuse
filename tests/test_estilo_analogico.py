"""Testes do estilo visual opcional `DRAMAMUSE_ESTILO=analogico`."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from dramamuse import estilo_xilogravura, gradacao


def test_estilo_padrao_continua_xilogravura(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_ESTILO", raising=False)
    assert estilo_xilogravura.estilo_ativo_nome() == "xilogravura"
    assert estilo_xilogravura.estilo_ativo() == estilo_xilogravura.ESTILO
    p = estilo_xilogravura.prompt_final("A tall shadow in the doorway.")
    assert p.endswith(f". Style: {estilo_xilogravura.ESTILO}")
    assert estilo_xilogravura.prompt_final(p) == p


def test_estilo_analogico_via_env_e_parametro(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_ESTILO", "analogico")
    assert estilo_xilogravura.estilo_ativo_nome() == "analogico"
    p = estilo_xilogravura.prompt_final("A tall shadow in the doorway.")
    assert p.endswith(f". Style: {estilo_xilogravura.ESTILO_ANALOGICO}")
    assert estilo_xilogravura.prompt_final(p) == p

    # Parametro explicito sobrepoe o ambiente
    p_xilo = estilo_xilogravura.prompt_final("A doorway", estilo="xilogravura")
    assert estilo_xilogravura.ESTILO in p_xilo


def test_estilo_invalido_recusa_com_erro_claro(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_ESTILO", "3d_cartoon")
    with pytest.raises(ValueError, match="DRAMAMUSE_ESTILO invalido"):
        estilo_xilogravura.estilo_ativo_nome()


def test_gradacao_pula_quando_estilo_nao_e_xilogravura(tmp_path: Path, monkeypatch):
    img = tmp_path / "cena.png"
    Image.new("RGB", (64, 64), (30, 80, 140)).save(img)

    monkeypatch.setenv("DRAMAMUSE_ESTILO", "analogico")
    mapa, pasta = gradacao.graduadas([str(img)])
    assert mapa == {}
    assert pasta == ""

    monkeypatch.setenv("DRAMAMUSE_ESTILO", "xilogravura")
    mapa_x, pasta_x = gradacao.graduadas([str(img)])
    try:
        assert str(img) in mapa_x
        assert pasta_x != ""
    finally:
        gradacao.limpar(pasta_x)
