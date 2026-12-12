"""Regressao offline: usageMetadata e medido antes do parser, sem duplicar.

Resposta com conteudo invalido (finish SAFETY, texto vazio, JSON quebrado)
continua gastando tokens; o registro nao pode derrubar a geracao nem vazar
payload, prompt, video ou chave.
"""
import json

import pytest
import requests

from dramamuse import gasto_gemini, llm, referencias

MODEL = "gemini-4-hydrogen"
USAGE = {"promptTokenCount": 10, "candidatesTokenCount": 0,
         "totalTokenCount": 10}


@pytest.fixture(autouse=True)
def ambiente(monkeypatch, tmp_path):
    for nome in ("GEMINI_API_KEY", "DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL",
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS",
                 "DRAMAMUSE_STORYBOARD_MODEL"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")


def _resposta(payload):
    resultado = requests.Response()
    resultado.status_code = 200
    resultado._content = json.dumps(payload).encode()
    resultado._content_consumed = True
    return resultado


def _linhas():
    arquivo = gasto_gemini.caminho()
    return arquivo.read_text(encoding="utf-8").splitlines() if arquivo.exists() else []


def _chamar(monkeypatch, payload):
    monkeypatch.setattr(requests, "post", lambda *a, **k: _resposta(payload))
    return llm._chamar_gemini(llm.GEMINI_BASE, MODEL, "chave-segredo",
                              [{"role": "user", "content": "prompt-segredo"}],
                              "medium", 32000)


def test_llm_conteudo_vazio_grava_usage_uma_vez_e_nao_vaza_payload(monkeypatch):
    payload = {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}],
               "usageMetadata": USAGE}
    with pytest.raises(RuntimeError, match="Gemini sem conteudo"):
        _chamar(monkeypatch, payload)
    linhas = _linhas()
    assert len(linhas) == 1  # uma por chamada, nunca duas
    assert json.loads(linhas[0])["totalTokenCount"] == 10
    for proibido in ("chave-segredo", "prompt-segredo", "SAFETY"):
        assert proibido not in linhas[0]


def test_llm_conteudo_valido_continua_uma_linha(monkeypatch):
    payload = {"candidates": [{"finishReason": "STOP",
                               "content": {"parts": [{"text": "ok"}]}}],
               "usageMetadata": USAGE}
    assert _chamar(monkeypatch, payload) == "ok"
    assert len(_linhas()) == 1


def test_llm_erro_no_registro_nao_derruba_geracao(monkeypatch, capsys):
    payload = {"candidates": [{"finishReason": "STOP",
                               "content": {"parts": [{"text": "ok"}]}}],
               "usageMetadata": USAGE}

    def falhar(*_a, **_k):
        raise OSError("disco cheio")

    monkeypatch.setattr(gasto_gemini, "registrar", falhar)
    assert _chamar(monkeypatch, payload) == "ok"
    assert "gasto-gemini: aviso" in capsys.readouterr().err


class _RespostaGemini:
    status_code = 200

    def __init__(self, corpo):
        self._corpo = corpo

    def raise_for_status(self):
        return None

    def json(self):
        return self._corpo


@pytest.fixture
def video(tmp_path):
    caminho = tmp_path / "video.mp4"
    caminho.write_bytes(b"mp4-segredo")
    return str(caminho)


def test_storyboard_json_invalido_grava_usage_antes_do_parser(monkeypatch, video):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setenv("DRAMAMUSE_STORYBOARD_MODEL", "modelo-storyboard")
    corpo = {"candidates": [{"content": {"parts": [{"text": "nao e json"}]}}],
             "usageMetadata": {"promptTokenCount": 4200,
                               "candidatesTokenCount": 7,
                               "totalTokenCount": 4207}}

    def postar(*_a, **_k):
        return _RespostaGemini(corpo)

    with pytest.raises(ValueError):
        referencias.pedir_storyboard(video, 12.5, [], postar=postar)
    linhas = _linhas()
    assert len(linhas) == 1
    linha = json.loads(linhas[0])
    assert (linha["modelo"], linha["effort"], linha["totalTokenCount"]) == (
        "modelo-storyboard", "storyboard", 4207)
    assert "nao e json" not in linhas[0] and "fixture-offline" not in linhas[0]


def test_storyboard_sem_texto_tambem_mede_usage(monkeypatch, video):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")

    def postar(*_a, **_k):
        return _RespostaGemini({"candidates": [],
                                "usageMetadata": {"totalTokenCount": 3}})

    with pytest.raises(RuntimeError, match="Gemini sem texto"):
        referencias.pedir_storyboard(video, 12.5, [], postar=postar)
    linhas = _linhas()
    assert len(linhas) == 1
    assert json.loads(linhas[0])["totalTokenCount"] == 3


def test_storyboard_erro_no_registro_nao_derruba_coleta(monkeypatch, video, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    esperado = {"tomadas": [], "estilo": "x", "narrador_em_camera": False}

    def postar(*_a, **_k):
        return _RespostaGemini({
            "candidates": [{"content": {"parts": [
                {"text": json.dumps(esperado)}]}}],
            "usageMetadata": USAGE})

    def falhar(*_a, **_k):
        raise OSError("disco cheio")

    monkeypatch.setattr(gasto_gemini, "registrar", falhar)
    # `normalizar_storyboard` e do coletor; aqui basta o parser entregar o objeto.
    assert referencias.pedir_storyboard(video, 12.5, [], postar=postar) == esperado
    assert "gasto-gemini: aviso" in capsys.readouterr().err
