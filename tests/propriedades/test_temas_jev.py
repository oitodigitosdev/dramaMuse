"""Propriedade da escala do gancho do Jev.

O gancho so aprova `type=score` na escala declarada 0-9, com nota dentro dela.
`noul`, `null` e escala 0-100 nunca aprovam (o canal ja reprovou gancho com nota
que parecia alta so porque a escala era outra).
"""
from __future__ import annotations

import pytest
from hypothesis import given, settings, strategies as st

from dramamuse import temas


def _respostas(gancho: dict) -> dict:
    return {"qualidade": {"type": "score", "score": 9}, "gancho": gancho}


@settings(max_examples=60)
@given(tipo=st.sampled_from(["score", "noul", "SCORE", "", "score "]),
       topo=st.one_of(st.none(), st.sampled_from([4, 9, 10, 100])),
       nota=st.one_of(st.none(), st.integers(-2, 12)))
def test_gancho_fora_da_escala_0_9_nunca_aprova(tipo, topo, nota):
    gancho: dict = {"type": tipo, "score": nota}
    if topo is not None:
        gancho["legend"] = {str(indice): "criterio" for indice in range(topo + 1)}
    roteiro = {"cenas": [{"fala": "A shadow moved behind the door."}]}
    valido = (tipo.lower() == "score" and (topo is None or topo == 9)
              and nota is not None and 0 <= nota <= 9)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TYPESAFE_API_KEY", "fixture")
        mp.setenv("DRAMAMUSE_PERFIL", "en_folclore")
        mp.setattr(temas, "consultar_jev",
                   lambda *args, **kwargs: _respostas(gancho))
        if valido:
            assert temas.julgar_roteiro(roteiro)[0] >= 0
        else:
            with pytest.raises(RuntimeError, match="resposta Jev invalida"):
                temas.julgar_roteiro(roteiro)


@settings(max_examples=60)
@given(tipo=st.sampled_from(["score", "noul", "SCORE", "", "score "]),
       topo=st.one_of(st.none(), st.sampled_from([4, 9, 10, 100])),
       nota=st.one_of(st.none(), st.integers(-2, 12)))
def test_qualidade_fora_da_escala_0_9_nunca_aprova(tipo, topo, nota):
    qualidade: dict = {"type": tipo, "score": nota}
    if topo is not None:
        qualidade["legend"] = {str(indice): "criterio" for indice in range(topo + 1)}
    roteiro = {"cenas": [{"fala": "A shadow moved behind the door."}]}
    valido = (tipo.lower() == "score" and (topo is None or topo == 9)
              and nota is not None and 0 <= nota <= 9)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TYPESAFE_API_KEY", "fixture")
        mp.setenv("DRAMAMUSE_PERFIL", "en_folclore")
        mp.setattr(temas, "consultar_jev",
                   lambda *args, **kwargs: {"qualidade": qualidade,
                                            "gancho": {"type": "score", "score": 9}})
        if valido:
            assert temas.julgar_roteiro(roteiro)[0] >= 0
        else:
            with pytest.raises(RuntimeError, match="resposta Jev invalida"):
                temas.julgar_roteiro(roteiro)
