"""Propriedades do alinhamento de palavras medido pelo Whisper.

Cada palavra recebe uma duracao minima de 40 ms (o ASS nao pode dividir um
intervalo de 0 centesimos) e os tempos ficam monotonicos, dentro do audio.
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from dramamuse import alinhamento

PALAVRAS = ["the", "door", "opened", "slowly", "and", "light", "died", "river"]
LIMITE_MS = 4000
MIN_MS = 40  # piso ASS documentado; o commit anterior ao conserto ainda nao tem a constante


def _medir(palavras: list[str], tempos: list[tuple[int, int]]):
    whisper = [{"norm": palavra, "start_ms": inicio, "end_ms": fim}
               for palavra, (inicio, fim) in zip(palavras, tempos, strict=True)]
    resultado = alinhamento._casar_e_interpolar(palavras, whisper, LIMITE_MS, None)
    return resultado[0] if isinstance(resultado, tuple) else resultado


@settings(max_examples=60)
@given(palavras=st.lists(st.sampled_from(PALAVRAS), min_size=2, max_size=8),
       tempos=st.lists(st.tuples(st.integers(0, LIMITE_MS),
                                 st.integers(0, LIMITE_MS)),
                       min_size=8, max_size=8))
def test_palavra_tem_duracao_minima_e_tempos_monotonicos(palavras, tempos):
    marcas = _medir(palavras, tempos[:len(palavras)])
    assert marcas is not None
    anterior = 0
    for marca in marcas:
        assert marca["start_ms"] >= anterior
        assert marca["end_ms"] - marca["start_ms"] >= MIN_MS
        assert marca["end_ms"] <= LIMITE_MS
        anterior = marca["end_ms"]
