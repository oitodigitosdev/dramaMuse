"""Propriedades do karaoke da legenda.

A pausa entre palavras vira `\\kf` sem letra: o preenchimento de uma palavra
nunca avanca pelo silencio seguinte, e a soma dos tempos do evento casa com o
fim da ultima palavra.
"""
from __future__ import annotations

import re

from hypothesis import given, settings, strategies as st

from dramamuse import subs

PALAVRAS = ["open", "that", "door", "shadow", "river", "cold", "hand", "night"]


def _tags_kf(linha: str) -> list[tuple[str, int]]:
    """(texto depois da tag, kf em centesimos) de cada tag do Dialogue."""
    campos = linha.split(",", 4)
    corpo = campos[4][5:] if campos[4].startswith(r"{\q2}") else campos[4]
    saida: list[tuple[str, int]] = []
    for tags, texto in re.findall(r"\{([^{}]*)\}([^{}]*)", corpo):
        marca = re.search(r"\\kf(\d+)", tags)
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
def test_kf_da_palavra_nunca_avanca_pela_pausa(medidas):
    """O `\\kf` de cada palavra cobre so a fala dela; pausa real vira `\\kf` vazio."""
    evento, palavras = _evento(medidas)
    tags = _tags_kf(subs._ass_evento(evento))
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
    total = sum(duracao for _, duracao in _tags_kf(subs._ass_evento(evento)))
    assert abs(total - (palavras[-1]["end_ms"] + 5) // 10) <= 1
