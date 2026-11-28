"""Propriedades do contrato de duracao.

Duracao e meta orientativa: o perfil EN flexivel nunca reprova uma historia
aprovada so pelo tempo. O modelado nao tem meta, mas nao passa do teto de 3 min
do YouTube Shorts (179 s).
"""
from __future__ import annotations

import math

import pytest
from hypothesis import given, strategies as st

from dramamuse import contrato

EN_FOLCLORE = contrato.EN_FOLCLORE
# O perfil modelado nasceu depois do conserto da duracao flexivel: no commit
# anterior ele nao existe, e o teste de import estatico esconderia o bug.
EN_MODELADO = getattr(contrato, "EN_MODELADO", None)


@given(segundos=st.floats(min_value=0.1, max_value=600.0, allow_nan=False))
def test_meta_flexivel_nunca_reprova_so_por_tempo(segundos):
    checagem = EN_FOLCLORE.checar_duracao(segundos)
    assert checagem.ok
    assert checagem.estado == "PASS"


@given(segundos=st.floats(min_value=0.001, max_value=600.0, allow_nan=False))
def test_modelado_respeita_o_teto_de_tres_minutos(segundos):
    assert EN_MODELADO is not None, "perfil modelado ainda nao existia antes do conserto"
    checagem = EN_MODELADO.checar_duracao(segundos)
    assert checagem.ok == (segundos <= 179.0)


@given(segundos=st.one_of(
    st.floats(max_value=0.0, allow_nan=False, allow_infinity=True),
    st.just(math.nan),
    st.just(math.inf),
    st.none(),
    st.text(max_size=8),
))
def test_duracao_invalida_nunca_aprova(segundos):
    assert EN_MODELADO is not None, "perfil modelado ainda nao existia antes do conserto"
    for perfil in (EN_FOLCLORE, EN_MODELADO):
        if isinstance(segundos, (int, float)):
            assert not perfil.checar_duracao(segundos).ok
        else:
            with pytest.raises(TypeError):
                perfil.checar_duracao(segundos)
