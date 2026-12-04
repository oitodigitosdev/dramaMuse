"""Testes da cadeia de EQ/compressor de voz (`DRAMAMUSE_VOZ_EQ=1`)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from dramamuse import render


def test_voz_eq_desligada_por_padrao(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_VOZ_EQ", raising=False)
    assert render.voz_eq_ativa() is False
    assert render.FILTRO_VOZ_EQ not in render.filtro_audio(30.0)

    monkeypatch.setenv("DRAMAMUSE_VOZ_EQ", "1")
    assert render.voz_eq_ativa() is True
    assert render.FILTRO_VOZ_EQ in render.filtro_audio(30.0)


def test_filtro_audio_parametro_explicito_sobrepoe_env(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_VOZ_EQ", raising=False)
    com_eq = render.filtro_audio(30.0, voz_eq=True)
    sem_eq = render.filtro_audio(30.0, voz_eq=False)
    assert f"[1:a]{render.FILTRO_VOZ_EQ},aformat=fltp:44100:stereo,asplit=2[voz][sc];" in com_eq
    assert "[1:a]aformat=fltp:44100:stereo,asplit=2[voz][sc];" in sem_eq


def test_filtro_voz_eq_executa_no_ffmpeg_real(tmp_path: Path):
    entrada = tmp_path / "voz.wav"
    bgm = tmp_path / "bgm.wav"
    saida = tmp_path / "mix.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "sine=f=180:d=2.0", str(entrada)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "sine=f=440:d=2.5,volume=0.2", str(bgm)],
        check=True,
    )
    # Aplica filtro_audio completo (com voz_eq=True) em entradas reais
    grafo = render.filtro_audio(2.0, voz_eq=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-i", str(entrada),
            "-i", str(bgm),
            "-filter_complex", grafo,
            "-map", "[a]", "-t", "2.0", str(saida),
        ],
        check=True,
    )
    assert saida.is_file() and os.path.getsize(saida) > 1000
