"""Uso do Gemini: uma linha por resposta valida e falha de escrita nao derruba."""
import json

import pytest
import requests

from dramamuse import gasto_gemini, llm

MODEL = "gemini-4-hydrogen"
USAGE = {
    "promptTokenCount": 1234,
    "cachedContentTokenCount": 56,
    "candidatesTokenCount": 789,
    "thoughtsTokenCount": 42,
    "totalTokenCount": 2121,
}


@pytest.fixture(autouse=True)
def ambiente(monkeypatch, tmp_path):
    for nome in ("GEMINI_API_KEY", "DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL",
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS",
                 "DRAMAMUSE_DADOS"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path / "dados"))
    monkeypatch.setattr(llm, "HERMES_AUTH_PATH", tmp_path / "sem-auth.json")
    monkeypatch.setattr(llm, "_dormir", lambda _: None)


def _resposta(payload, status=200):
    resultado = requests.Response()
    resultado.status_code = status
    resultado._content = json.dumps(payload).encode()
    resultado._content_consumed = True
    return resultado


def _gemini_ok(texto="roteiro pronto"):
    return {"candidates": [{"finishReason": "STOP",
                            "content": {"parts": [{"text": texto}]}}],
            "usageMetadata": USAGE}


def test_resposta_valida_grava_uma_linha_com_modelo_effort_e_numeros(
        monkeypatch, tmp_path):
    monkeypatch.setattr(requests, "post", lambda *a, **k: _resposta(_gemini_ok()))

    texto = llm._chamar_gemini(llm.GEMINI_BASE, MODEL, "chave-fixture",
                               [{"role": "user", "content": "oi"}],
                               "medium", 32000)

    assert texto == "roteiro pronto"
    arquivo = tmp_path / "dados" / "out" / "gasto-gemini.jsonl"
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 1
    linha = json.loads(linhas[0])
    assert (linha["modelo"], linha["effort"]) == (MODEL, "medium")
    for nome, valor in USAGE.items():
        assert linha[nome] == valor
    assert set(linha) == {"ts", "modelo", "effort", *USAGE}
    assert linha["ts"].endswith("Z")
    assert "chave-fixture" not in linhas[0]
    assert "roteiro pronto" not in linhas[0]


def test_destino_impossivel_de_escrever_devolve_o_texto_e_avisa(
        monkeypatch, tmp_path, capsys):
    arquivo = tmp_path / "arquivo-no-lugar-da-pasta"
    arquivo.write_text("nao e pasta", encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(arquivo))
    monkeypatch.setattr(requests, "post", lambda *a, **k: _resposta(_gemini_ok()))

    texto = llm._chamar_gemini(llm.GEMINI_BASE, MODEL, "chave-fixture",
                               [{"role": "user", "content": "oi"}],
                               "medium", 32000)

    assert texto == "roteiro pronto"
    assert "gasto-gemini: aviso" in capsys.readouterr().err


def test_effort_do_ambiente_vai_ao_corpo_e_ao_registro(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", "high")
    corpos = []

    def post(url, **kwargs):
        corpos.append(kwargs["json"])
        return _resposta(_gemini_ok())

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "roteiro pronto"
    assert corpos[0]["generationConfig"]["thinkingConfig"] == {
        "thinkingLevel": "HIGH"}
    linhas = gasto_gemini.caminho().read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 1
    assert json.loads(linhas[0])["effort"] == "high"
