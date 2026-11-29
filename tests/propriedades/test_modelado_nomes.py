"""Propriedades da troca de nomes do roteiro modelado.

A regra do canal: cada pessoa/criatura tem UM nome na fala, so nomes mudam (o
resto da transcricao fica identico), `para` em caixa alta vira Title Case e nome
de `base_de_nomes()`/`TRATAMENTOS` nunca vira variante de uma palavra.
"""
from __future__ import annotations

import re

import pytest
from hypothesis import given, strategies as st

from dramamuse import modelado

CONTEUDO = [
    "found a door",
    "heard a knock",
    "waited by the river",
    "saw the shadow",
    "closed the window",
    "followed the sound",
    "lit a candle",
    "counted the stars",
]
NOME_A = "Lalo"
NOME_B = "Lallo"
PROTEGIDOS = sorted({
    nome.capitalize()
    for cultura in modelado.base_de_nomes().values()
    for nomes in cultura.values()
    for nome in nomes
    if nome.isalpha() and len(nome) >= 6
} | {
    tratamento.capitalize()
    for tratamento in modelado.TRATAMENTOS
    if tratamento.isalpha() and len(tratamento) >= 6
})


def _frases(frases: list[str]) -> list[dict]:
    return [{"inicio_s": 3.0 * i, "fim_s": 3.0 * i + 3.0, "texto": texto}
            for i, texto in enumerate(frases)]


def _referencia(frases: list[dict]) -> dict:
    return {
        "id": "propriedade",
        "url": "https://exemplo.invalid/video",
        "autor": "criador",
        "views": 1000,
        "descricao": "",
        "duracao_s": frases[-1]["fim_s"],
    }


def _storyboard(frases: list[dict]) -> dict:
    return {
        "narrador_em_camera": False,
        "tomadas": [{
            "inicio_s": 0.0,
            "fim_s": frases[-1]["fim_s"],
            "tipo": "ilustracao",
            "assunto": "a door",
            "enquadramento": "wide",
            "texto_tela": "",
            "prompt_imagem": "a door in the dark in woodcut",
        }],
    }


def _montar(mp, textos: list[str], trocas: list[dict]) -> dict:
    frases = _frases(textos)
    storyboard = _storyboard(frases)
    mp.setattr(modelado, "frases_da_referencia",
               lambda ref, _f=frases: [dict(frase) for frase in _f])
    mp.setattr(modelado, "storyboard_da_referencia",
               lambda ref, _s=storyboard: _s)
    return modelado.montar_roteiro(_referencia(frases), trocas)


@given(frases=st.lists(st.sampled_from(CONTEUDO), min_size=2, max_size=6),
       caixa_alta=st.booleans())
def test_montar_roteiro_deixa_um_nome_so_por_personagem(frases, caixa_alta):
    """Toda grafia da legenda vira o mesmo nome final; `para` em caixa vira Title Case."""
    para = "ANDRES" if caixa_alta else "Andres"
    textos = [f"{NOME_A if indice % 2 == 0 else NOME_B} {frase}."
              for indice, frase in enumerate(frases)]
    with pytest.MonkeyPatch.context() as mp:
        roteiro = _montar(mp, textos, [{"de": NOME_A, "para": para}])
    fala = " ".join(cena["fala"] for cena in roteiro["cenas"])
    assert not re.search(r"\bLal[lo]o\b", fala)
    assert "ANDRES" not in fala
    assert fala.count("Andres") == len(textos)
    assert all(troca["para"] != "ANDRES" for troca in roteiro["trocas_de_nome"])


@given(protegido=st.sampled_from(PROTEGIDOS))
def test_nome_da_base_nunca_vira_variante_de_uma_palavra(protegido):
    """Nome da base ou tratamento nunca vira variante de uma palavra, mesmo parecido."""
    de = f"{protegido}x"
    texto = f"{protegido} met {de} by the river."
    efetivas = modelado.trocas_efetivas([{"de": de, "para": "Alguem"}], texto)
    assert {"de": protegido, "para": "Alguem"} not in efetivas
    assert modelado.aplicar_trocas(texto, efetivas) == f"{protegido} met Alguem by the river."


@given(nome=st.sampled_from(["Lalo", "Zorblax", "Quenlivar", "Brenmoor"]),
       antes=st.sampled_from(["the river", "a door", "she waited", "cold wind"]),
       depois=st.sampled_from(["and left", "at night", "in silence", "before dawn"]))
def test_aplicar_trocas_muda_so_o_nome(nome, antes, depois):
    """Palavra inteira: troca com pontuacao colada, nao toca substring nem o resto."""
    texto = f"{antes} {nome}, {nome}'s coat and {nome}nde {depois}."
    fala = modelado.aplicar_trocas(texto, [{"de": nome, "para": "Alguem"}])
    assert fala == f"{antes} Alguem, Alguem's coat and {nome}nde {depois}."
    assert modelado.aplicar_trocas(texto, []) == texto
