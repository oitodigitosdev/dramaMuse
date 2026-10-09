import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dramamuse import llm


def test_cena_numerica_rejeitada():
    with pytest.raises(ValueError, match="cena"):
        llm._normalizar({"cenas": [42]}, "tema")


def test_fala_numerica_rejeitada():
    with pytest.raises(ValueError, match="fala"):
        llm._normalizar({"cenas": [{"fala": 123, "prompt_imagem": "night"}]}, "tema")


def test_otimizacao_nao_remove_validacao():
    script = "from dramamuse.llm import _normalizar; _normalizar({'cenas': []}, 't')"
    r = subprocess.run([sys.executable, "-O", "-c", script], capture_output=True, text=True)
    assert r.returncode == 1
    assert "LLM fora do contrato" in r.stderr


def test_preflight_sem_minimax_antes_de_api(monkeypatch, tmp_path):
    from dramamuse import pipeline
    monkeypatch.setenv("META_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    chamadas = []
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: chamadas.append("llm"))
    with pytest.raises(RuntimeError, match="MINIMAX_API_KEY"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert chamadas == []


def test_conta_reservas_falhas_e_restart(tmp_path):
    from dramamuse.custo import execucao, reservar, contagens, OrcamentoEsgotado
    destino = tmp_path / "episode"
    with pytest.raises(RuntimeError, match="partial"):
        with execucao(destino, limite=8):
            for _ in range(7):
                reservar("tts_gemini")
            assert contagens() == {"tts_gemini": 7}
            raise RuntimeError("partial")
    with execucao(destino, limite=8):
        reservar("tts_gemini")
        with pytest.raises(OrcamentoEsgotado):
            reservar("tts_gemini")
        assert contagens() == {"tts_gemini": 8}


def test_render_timeout_mata_processo_e_limpa(monkeypatch, tmp_path):
    from dramamuse import render
    bindir = tmp_path / "bin"
    bindir.mkdir()
    ffmpeg = bindir / "ffmpeg"
    ffmpeg.write_text("#!/bin/sh\nexec sleep 30\n")
    ffmpeg.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("DRAMAMUSE_RENDER_TIMEOUT_S", "0.1")
    saida = tmp_path / "short.mp4"
    with pytest.raises(TimeoutError, match="render"):
        render.montar(["image.png"], "audio.mp3", "subs.ass", str(saida), [1])
    assert not list(tmp_path.glob("short.mp4*"))
