"""Propriedade da compressao das pausas da fala.

Toda pausa interna maior que o limite perde so o excedente: sobram `max_pausa_s`
de silencio, para nao cortar consoante. As bordas (abertura e fim) e as pausas
curtas ficam intactas, e a duracao final equivale a original menos o removido.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from dramamuse import tts

_ATRIM = re.compile(r"atrim=start=([0-9.]+):end=([0-9.]+)")


def _plano(pausas: list[float]) -> tuple[list[tuple[float, float]], float]:
    """Silencios internos validos, com borda inicial e final sem sobreposicao."""
    internos: list[tuple[float, float]] = []
    cursor = 0.5  # comeca depois da borda inicial (0.0, 0.2)
    for pausa in pausas:
        inicio = cursor + 0.1
        fim = inicio + pausa
        internos.append((inicio, fim))
        cursor = fim + 0.3
    duracao = cursor + 0.5
    return [(0.0, 0.2), *internos, (duracao - 0.1, duracao)], duracao


def _sobrepoe(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


@settings(max_examples=60)
@given(pausas=st.lists(st.floats(min_value=0.05, max_value=3.0),
                       min_size=2, max_size=4),
       max_pausa=st.sampled_from([0.1, 0.25, 0.3]))
def test_pausa_longa_perde_so_o_excedente(pausas, max_pausa):
    silencios, duracao = _plano(pausas)
    borda_ini, *internos, borda_fim = silencios
    grafos: list[str] = []

    def falso_run(comando, **kwargs):
        if "-filter_complex" in comando:
            idx = comando.index("-filter_complex")
            grafos.append(comando[idx + 1])
        if comando and str(comando[-1]).endswith(".wav"):
            with open(comando[-1], "wb") as arquivo:
                arquivo.write(b"cortado")
        return subprocess.CompletedProcess(comando, 0, "", "")

    with tempfile.TemporaryDirectory() as pasta, pytest.MonkeyPatch.context() as mp:
        caminho = Path(pasta) / "fala.wav"
        caminho.write_bytes(b"audio")
        mp.setattr(tts, "_silencios", lambda caminho, **kwargs: silencios)
        mp.setattr(tts, "duracao_s", lambda caminho: duracao)
        mp.setattr(tts, "_formato_audio", lambda caminho: "wav")
        mp.setattr(tts.subprocess, "run", falso_run)
        removidos = tts.comprimir_pausas(str(caminho), max_pausa)

    # Intervalos validos, ordenados, disjuntos e fora das bordas.
    anterior_fim = 0.0
    for r_ini, r_fim in removidos:
        assert 0.0 < r_ini < r_fim < duracao
        assert r_ini >= anterior_fim
        assert not _sobrepoe((r_ini, r_fim), borda_ini)
        assert not _sobrepoe((r_ini, r_fim), borda_fim)
        anterior_fim = r_fim

    # Cada pausa interna: curta intacta; longa sobra ~= max_pausa.
    for ini, fim in internos:
        recortes = [(r_ini, r_fim) for r_ini, r_fim in removidos
                    if _sobrepoe((r_ini, r_fim), (ini, fim))]
        if fim - ini <= max_pausa:
            assert recortes == []
        elif fim - ini > max_pausa + 0.005:
            assert len(recortes) == 1
            r_ini, r_fim = recortes[0]
            assert ini < r_ini < r_fim < fim
            sobra = (r_ini - ini) + (fim - r_fim)
            assert abs(sobra - max_pausa) <= 0.002

    # Todo trecho removido pertence a uma pausa interna maior que o limite.
    for r_ini, r_fim in removidos:
        assert any(ini <= r_ini and r_fim <= fim and fim - ini > max_pausa
                   for ini, fim in internos)

    # Duracao final mantida = duracao original - soma removida.
    total_removido = sum(r_fim - r_ini for r_ini, r_fim in removidos)
    if removidos:
        assert len(grafos) == 1
        segmentos = [(float(a), float(b)) for a, b in _ATRIM.findall(grafos[0])]
        duracao_final = sum(b - a for a, b in segmentos)
    else:
        assert grafos == []
        duracao_final = duracao
    assert abs(duracao_final - (duracao - total_removido)) <= 0.005
