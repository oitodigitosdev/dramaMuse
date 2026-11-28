"""Propriedades da fala modelada: sem chamada do criador, transcricao intacta.

A fala do episodio e a historia do viral. A chamada do criador para o publico
("comment your country", "follow me", "part 2", "link in bio") sai inteira, em
qualquer caixa e pontuacao; as frases sem chamada saem intactas e na ordem.
"""
from __future__ import annotations

import re

import pytest
from hypothesis import given, strategies as st

from dramamuse import modelado

# Copia local do gate do canal: o teste precisa rodar tambem no commit anterior
# ao conserto, quando `CHAMADA_DO_CRIADOR` ainda nao existia no modulo.
CHAMADA = re.compile(
    r"\b(?:comment\s+(?:your|below|down|if|what|which|the)\b"
    r"|let me know\b"
    r"|follow\s+(?:me|for|us|the account)\b"
    r"|subscribe\b"
    r"|like and (?:share|follow|subscribe)\b"
    r"|hit the like\b"
    r"|part\s+(?:2|two|\d+)\b"
    r"|next part\b"
    r"|next video\b"
    r"|link\s+in\s+bio\b"
    r"|(?:which|what) country are you from\b"
    r"|tag\s+(?:a friend|someone)\b"
    r"|share this\b"
    r"|turn on (?:your )?notifications\b)",
    re.I)

HISTORIA = [
    "The door opened by itself.",
    "A cold hand touched her shoulder.",
    "The river carried a name she knew.",
    "Something knocked under the floor.",
    "The candle burned blue.",
    "Footsteps stopped behind him.",
    "The mirror showed an empty room.",
    "A dog howled at the empty street.",
]
CHAMADAS = [
    "Comment your country name.",
    "Follow me for part 2.",
    "Let me know what you think.",
    "Link in bio.",
    "Subscribe and share this.",
    "Which country are you from?",
    "Turn on notifications.",
]


def _frases(textos: list[str]) -> list[dict]:
    return [{"inicio_s": 3.0 * i, "fim_s": 3.0 * i + 3.0, "texto": texto}
            for i, texto in enumerate(textos)]


def _montar(mp, textos: list[str]) -> dict:
    frases = _frases(textos)
    referencia = {"id": "propriedade", "url": "https://exemplo.invalid/video",
                  "autor": "criador", "views": 1000, "descricao": "",
                  "duracao_s": frases[-1]["fim_s"]}
    storyboard = {"narrador_em_camera": False, "tomadas": [{
        "inicio_s": 0.0, "fim_s": frases[-1]["fim_s"], "tipo": "ilustracao",
        "assunto": "a door", "enquadramento": "wide", "texto_tela": "",
        "prompt_imagem": "a door in the dark in woodcut"}]}
    mp.setattr(modelado, "frases_da_referencia",
               lambda ref, _f=frases: [dict(frase) for frase in _f])
    mp.setattr(modelado, "storyboard_da_referencia", lambda ref, _s=storyboard: _s)
    return modelado.montar_roteiro(referencia, [])


@given(historia=st.lists(st.sampled_from(HISTORIA), min_size=2, max_size=5),
       chamadas=st.lists(st.sampled_from(CHAMADAS), min_size=1, max_size=3),
       posicao=st.integers(0, 10))
def test_fala_nunca_mantem_chamada_do_criador(historia, chamadas, posicao):
    """Qualquer sentenca com chamada sai inteira e nenhuma sobra na fala."""
    textos = historia[:posicao % (len(historia) + 1)] \
        + chamadas + historia[posicao % (len(historia) + 1):]
    with pytest.MonkeyPatch.context() as mp:
        roteiro = _montar(mp, textos)
    fala = " ".join(cena["fala"] for cena in roteiro["cenas"])
    assert CHAMADA.search(fala) is None
    for texto in historia:
        assert texto in fala


@given(historia=st.lists(st.sampled_from(HISTORIA), min_size=2, max_size=6))
def test_frases_sem_chamada_saem_intactas_e_na_ordem(historia):
    """Sem CTA na entrada, a fala e exatamente a transcricao, na ordem original."""
    with pytest.MonkeyPatch.context() as mp:
        roteiro = _montar(mp, historia)
    fala = " ".join(cena["fala"] for cena in roteiro["cenas"])
    assert fala == " ".join(historia)
