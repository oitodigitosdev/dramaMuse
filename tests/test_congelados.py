"""Congelados E11-E16: uma fonte so para fabrica, seletor e agendador.

E11-E16 estao no ar: nenhum deles e escrito, escolhido para gerar ou agendado de
novo. E16 fica explicito na faixa (o bug era a fabrica parar no E15).
"""
import json

import pytest

from dramamuse import auto_agendar, auto_proximo, fabrica, temporada
from dramamuse.congelados import CONGELADOS, eh_congelado
from dramamuse.temporada import Episodio, Recusa, pode_gerar


def test_congelados_sao_e11_a_e16():
    assert CONGELADOS == frozenset(f"s01e{n:02d}" for n in range(11, 17))


@pytest.mark.parametrize("episodio", [f"s01e{n:02d}" for n in range(11, 17)])
def test_eh_congelado_na_faixa(episodio):
    assert eh_congelado(episodio) is True


@pytest.mark.parametrize("episodio", ["s01e10", "s01e17"])
def test_eh_congelado_fora_da_faixa(episodio):
    assert eh_congelado(episodio) is False


def test_e16_esta_explicito():
    assert "s01e16" in CONGELADOS
    assert eh_congelado("s01e16")
    assert eh_congelado(16)
    assert eh_congelado(Episodio(1, 16, "s01e16", "proximo", "proximo", "",
                                 "s01e16.md"))


def test_fabrica_recusa_e16():
    motivo = fabrica._motivo_recusa("s01e16")
    assert motivo is not None
    assert "congelado" in motivo


def test_fabrica_pula_e16_no_lote(tmp_path):
    rel = fabrica.escrever_lote(de=16, ate=16, dry_run=True,
                                semente_anterior=fabrica.SEMENTE_E16,
                                diretorio_alertas=str(tmp_path))
    assert not rel["ok"]
    episodio = rel["episodios"][0]
    assert episodio["id"] == "s01e16"
    assert "congelado" in episodio["pulado"]
    assert episodio["roteiro"] is None


def test_seletor_recusa_e16():
    episodio = Episodio(1, 16, "s01e16", "proximo", temporada.PROXIMO, "",
                        "s01e16.md")
    with pytest.raises(Recusa, match="congelado"):
        pode_gerar(episodio)


def test_seletor_nao_escolhe_e16(tmp_path, monkeypatch):
    e16 = Episodio(1, 16, "s01e16", "nao-produzido", temporada.NAO_PRODUZIDO,
                   "", "s01e16.md")
    e17 = Episodio(1, 17, "s01e17", "nao-produzido", temporada.NAO_PRODUZIDO,
                   "", "s01e17.md")
    monkeypatch.setattr(auto_proximo.temporada, "ler_temporada",
                        lambda pasta: [e16, e17])
    monkeypatch.setattr(auto_proximo, "produzidos", lambda out: {})
    monkeypatch.setattr(auto_proximo, "_recibos", lambda out: [])
    monkeypatch.setattr(auto_proximo, "pastas_roteiros", lambda: [])
    monkeypatch.setattr(
        auto_proximo, "_roteiro_do_candidato",
        lambda episodio, pastas: ({"id": episodio.id}, episodio.caminho, "teste"))
    candidato = auto_proximo.escolher(str(tmp_path), out=str(tmp_path / "out"))
    assert candidato is not None and candidato.id == "s01e17"


def test_agendador_recusa_e16(tmp_path, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL, "1")
    pasta = tmp_path / "s01e16-gerado"
    pasta.mkdir()
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e16"}),
                                         encoding="utf-8")
    chamou = []

    def publicar_falso(*args, **kwargs):
        chamou.append(args)
        return []

    with pytest.raises(auto_agendar.RecusaAgenda, match="congelados"):
        auto_agendar.agendar(str(pasta), publicar_fn=publicar_falso)
    assert chamou == []
