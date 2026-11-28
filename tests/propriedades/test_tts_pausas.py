"""Propriedade da compressao das pausas da fala.

Toda pausa interna maior que o limite perde so o excedente: sobram exatamente
`max_pausa_s` de silencio (metade de cada lado), para nao cortar consoante. As
bordas (abertura e fim) e as pausas curtas ficam intactas.
"""
from __future__ import annotations

import subprocess

from hypothesis import given, settings, strategies as st

from dramamuse import tts


def _plano(pausas: list[float]) -> tuple[list[tuple[float, float]], float]:
    """Silencios internos validos, com borda inicial e final, e a duracao total."""
    internos: list[tuple[float, float]] = []
    cursor = 0.0
    for pausa in pausas:
        inicio = cursor + 0.1
        fim = inicio + pausa
        internos.append((inicio, fim))
        cursor = fim + 0.3
    duracao = cursor + 0.5
    return [(0.0, 0.2), *internos, (duracao - 0.1, duracao)], duracao


@settings(max_examples=60)
@given(pausas=st.lists(st.floats(min_value=0.05, max_value=3.0),
                       min_size=2, max_size=4),
       max_pausa=st.sampled_from([0.1, 0.25, 0.3]))
def test_pausa_longa_perde_so_o_excedente(monkeypatch, tmp_path, pausas, max_pausa):
    silencios, duracao = _plano(pausas)
    caminho = tmp_path / "fala.wav"
    caminho.write_bytes(b"audio")

    def falso_run(comando, **kwargs):
        if comando and str(comando[-1]).endswith(".wav"):
            with open(comando[-1], "wb") as arquivo:
                arquivo.write(b"cortado")
        return subprocess.CompletedProcess(comando, 0, "", "")

    monkeypatch.setattr(tts, "_silencios", lambda caminho, **kwargs: silencios)
    monkeypatch.setattr(tts, "duracao_s", lambda caminho: duracao)
    monkeypatch.setattr(tts, "_formato_audio", lambda caminho: "wav")
    monkeypatch.setattr(tts.subprocess, "run", falso_run)

    removidos = tts.comprimir_pausas(str(caminho), max_pausa)
    metade = max_pausa / 2
    internos = silencios[1:-1]
    longos = [(inicio, fim) for inicio, fim in internos
              if inicio > 0.05 and duracao - fim > 0.08 and fim - inicio > max_pausa
              and round(fim - metade, 3) - round(inicio + metade, 3) > 0.001]
    esperados = [(round(inicio + metade, 3), round(fim - metade, 3))
                 for inicio, fim in longos]
    assert removidos == esperados
    for (inicio, fim), (recorte_ini, recorte_fim) in zip(longos, removidos, strict=True):
        sobra = (recorte_ini - inicio) + (fim - recorte_fim)
        assert abs(sobra - max_pausa) <= 0.002
