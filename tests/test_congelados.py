"""Congelados E11-E16: uma fonte so para o agendador.

E11-E16 estao no ar: nenhum deles e agendado de novo. E16 fica explicito na
faixa.
"""
import json

import pytest

from dramamuse import auto_agendar
from dramamuse.congelados import CONGELADOS, eh_congelado


class _Episodio:
    """Recorte duck-typed do antigo Episodio da temporada (id e numero)."""

    id = "s01e16"
    numero = 16

    def __init__(self, numero: int) -> None:
        self.id = f"s01e{numero:02d}"
        self.numero = numero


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
    assert eh_congelado(_Episodio(16))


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
