"""Propriedades da capa e do titulo reserva do modelado.

Regra do canal: capa e titulo reserva sempre em frase inteira e dentro da largura
da capa; nunca param numa palavra funcional nem quebram abreviacao ou aspas.
"""
from __future__ import annotations

from hypothesis import given, strategies as st

from dramamuse import capa as capa_mod
from dramamuse import modelado

ABREVIACOES = ("mr", "mrs", "ms", "dr", "sr", "jr", "st", "prof", "vs", "etc")
CONTEUDO = [
    "opened", "the", "door", "and", "never", "came", "back", "night",
    "shadow", "river", "cold", "hand", "bones", "church", "forest",
]
LONGAS = [
    "Extraordinarily", "Unbelievable", "Midnight", "Whispering",
    "Shadow", "Forgotten", "Beneath", "Screaming", "Darkness",
]


def _aspas_balanceadas(texto: str) -> bool:
    if texto.count('"') % 2 != 0:
        return False
    pares_curvos = (("“", "”"), ("‘", "’"))
    return all(texto.count(abre) == texto.count(fecha) for abre, fecha in pares_curvos)


@given(abreviacao=st.sampled_from(ABREVIACOES),
       palavras=st.lists(st.sampled_from(CONTEUDO), min_size=3, max_size=25))
def test_titulo_da_fala_nao_para_no_meio_da_frase(abreviacao, palavras):
    """Fala que comeca em abreviacao nao vira titulo de uma palavra so ("Mr.")."""
    fala = f"{abreviacao.capitalize()}. {' '.join(palavras)}."
    titulo = modelado._titulo_da_fala(fala)
    assert titulo
    assert modelado._ultima_palavra(titulo) != abreviacao


@given(partes=st.lists(st.sampled_from(LONGAS), min_size=2, max_size=9),
       com_aspas=st.booleans())
def test_capa_sempre_cabe_na_largura_e_fecha_frase(partes, com_aspas):
    """Capa sempre ocupa a faixa da capa (40 caracteres) e nao deixa aspa orfa."""
    corpo = " ".join(partes)
    fala = f'She said "{corpo}" and left.' if com_aspas else f"{corpo}."
    frase = modelado.texto_da_capa(None, fala, "")
    assert frase
    assert len(frase) <= modelado.CAPA_MAX_CARACTERES
    assert _aspas_balanceadas(frase)
    if frase != capa_mod.SERIE_PADRAO:
        assert modelado._ultima_palavra(frase) not in modelado.PALAVRAS_QUE_NAO_FECHAM
    capa_mod.layout_titulo(frase)  # ValueError = capa fora da faixa medida
