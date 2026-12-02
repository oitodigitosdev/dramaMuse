"""Propriedades do karaoke da legenda.

A pausa entre palavras vira `\\k` sem letra: a cor de uma palavra nunca avanca
pelo silencio seguinte, e a soma dos tempos do evento casa com o fim da ultima
palavra. O `\\k` (e nao `\\kf`) acende a palavra inteira de uma vez.
"""
from __future__ import annotations

import re

from hypothesis import given, settings, strategies as st

from dramamuse import subs

PALAVRAS = ["open", "that", "door", "shadow", "river", "cold", "hand", "night"]


def _tags_k(linha: str) -> list[tuple[str, int]]:
    """(texto depois da tag, k em centesimos) de cada tag do Dialogue."""
    campos = linha.split(",", 4)
    corpo = campos[4][5:] if campos[4].startswith(r"{\q2}") else campos[4]
    saida: list[tuple[str, int]] = []
    for tags, texto in re.findall(r"\{([^{}]*)\}([^{}]*)", corpo):
        marca = re.search(r"\\k(\d+)", tags)
        if marca:
            saida.append((texto, int(marca.group(1))))
    return saida


def _evento(medidas: list[tuple[int, int]]) -> tuple[dict, list[dict]]:
    palavras: list[dict] = []
    cursor = 0
    for indice, (duracao_ms, pausa_ms) in enumerate(medidas):
        inicio = cursor + pausa_ms
        palavras.append({"word": PALAVRAS[indice % len(PALAVRAS)], "start_ms": inicio,
                         "end_ms": inicio + duracao_ms})
        cursor = inicio + duracao_ms
    evento = {"inicio": 0.0, "fim": cursor / 1000.0, "linhas": [palavras]}
    return evento, palavras


@settings(max_examples=80)
@given(medidas=st.lists(st.tuples(st.integers(1, 200), st.integers(1, 800)),
                        min_size=2, max_size=8))
def test_k_da_palavra_nunca_avanca_pela_pausa(medidas):
    """O `\\k` de cada palavra cobre so a fala dela; pausa real vira `\\k` vazio."""
    evento, palavras = _evento(medidas)
    tags = _tags_k(subs._ass_evento(evento))
    faladas = [(indice, texto, duracao)
               for indice, (texto, duracao) in enumerate(tags) if texto.strip()]
    assert len(faladas) == len(palavras)
    for texto, duracao in tags:
        if not texto.strip():
            assert duracao >= 1
    for (indice, texto, duracao), palavra, (_, pausa_ms) in zip(
            faladas, palavras, medidas, strict=True):
        assert texto.strip() == palavra["word"]
        assert duracao <= max(1, (palavra["end_ms"] - palavra["start_ms"]) // 10)
        if pausa_ms >= 30:
            assert indice > 0
            texto_pausa, duracao_pausa = tags[indice - 1]
            assert not texto_pausa.strip()
            assert duracao_pausa >= 1
            assert abs(duracao_pausa - round(pausa_ms / 10)) <= 2


@given(medidas=st.lists(st.tuples(st.integers(40, 200), st.integers(10, 400)),
                        min_size=2, max_size=8))
def test_soma_do_karaoke_casa_com_o_fim_da_ultima_palavra(medidas):
    evento, palavras = _evento(medidas)
    total = sum(duracao for _, duracao in _tags_k(subs._ass_evento(evento)))
    assert abs(total - (palavras[-1]["end_ms"] + 5) // 10) <= 1


@given(medidas=st.lists(st.tuples(st.integers(40, 200), st.integers(10, 400)),
                        min_size=2, max_size=8))
def test_pop_comeca_e_termina_dentro_da_fala_de_cada_palavra(medidas):
    """O pop da palavra falada comeca no `\\k` dela, fica na fala e nao invade a proxima."""
    evento, palavras = _evento(medidas)
    janelas = subs._janelas_pop(evento)
    assert [indice for indice, _, _ in janelas] == list(range(len(palavras)))
    fim_cue_cs = round(evento["fim"] * 100)
    for pos, (indice, inicio_cs, fim_cs) in enumerate(janelas):
        palavra = palavras[indice]
        fim_palavra_cs = inicio_cs + max(1, (palavra["end_ms"] - palavra["start_ms"]) // 10)
        assert inicio_cs == (palavra["start_ms"] + 5) // 10
        assert fim_cs > inicio_cs
        assert fim_cs <= fim_palavra_cs
        assert fim_cs <= fim_cue_cs
        if pos + 1 < len(janelas):
            assert fim_cs <= janelas[pos + 1][1]
        assert (fim_cs - inicio_cs) * 10 <= subs.POP_TOTAL_MS
