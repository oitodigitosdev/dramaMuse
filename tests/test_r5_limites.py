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


def test_sete_requests_gemini_e_retry_contabilizados(monkeypatch, tmp_path):
    from dramamuse import tts, tts_gemini
    from dramamuse.custo import execucao, contagens
    import base64
    import requests
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    chamadas = []
    class Resposta:
        def raise_for_status(self):
            pass
        def json(self):
            return {"steps": [{"type": "model_output", "content": [
                {"type": "audio", "data": base64.b64encode(b"fixture").decode()}]}]}
    def post(*args, **kwargs):
        chamadas.append(1)
        if len(chamadas) == 2:
            raise requests.Timeout("timeout fixture")
        return Resposta()
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(tts, "duracao_audio", lambda *a: 1)
    monkeypatch.setattr(tts, "cortar_silencio_inicial", lambda *a: False)
    monkeypatch.setattr(tts, "_concatenar", lambda *a: "narracao.mp3")
    monkeypatch.setattr(tts.time, "sleep", lambda *a: None)
    with execucao(tmp_path / "episode", limite=8):
        tts._sintetizar_gemini(["scene"] * 7, str(tmp_path), None)
        assert len(chamadas) == 8
        assert contagens() == {"tts_gemini": 8}


def test_orcamento_nao_dispara_fallback(monkeypatch, tmp_path):
    from dramamuse import tts
    from dramamuse.custo import execucao, OrcamentoEsgotado, reservar
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    monkeypatch.setattr(tts, "_sintetizar_gemini", lambda *a: reservar("tts_gemini"))
    chamadas = []
    monkeypatch.setattr(tts, "_sintetizar_edge", lambda *a, **k: chamadas.append(1))
    with execucao(tmp_path / "episode", limite=1):
        reservar("llm")
        with pytest.raises(OrcamentoEsgotado):
            tts._sintetizar_en(["scene"], str(tmp_path), "voz")
    assert chamadas == []


def test_origem_tempos_declara_estimativas():
    from dramamuse import tts
    palavra = [{"word": "hello", "start_ms": 0, "end_ms": 100}]
    assert tts._montar_sentencas(palavra, [], "hello", 1)[0]["origem_tempos"] == "provider_word_boundary"
    assert tts._montar_sentencas([], [], "hello", 1)[0]["origem_tempos"] == "estimated_duration_distribution"
    frase = [{"text": "hello", "offset": 0, "duration": 1000000}]
    assert tts._montar_sentencas([], frase, "hello", 1)[0]["origem_tempos"] == "estimated_sentence_distribution"


def test_llm_transporte_oculta_url_e_header(monkeypatch):
    import requests
    import traceback
    segredo = "fixture-r5-secret"
    monkeypatch.setenv("META_API_KEY", segredo)
    def post(*args, **kwargs):
        raise requests.ConnectionError("URL ?key=" + segredo + " header Authorization: Bearer " + segredo)
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(requests.ConnectionError) as erro:
        llm._chamar_llm("https://fixture.invalid", "fixture", segredo, [])
    assert segredo not in str(erro.value)
    assert segredo not in "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
