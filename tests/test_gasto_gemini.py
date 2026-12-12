"""Uso do Gemini: uma linha por resposta valida e falha de escrita nao derruba."""
import base64
import json
import os

import pytest
import requests

from dramamuse import gasto_gemini, llm

MODEL = "gemini-4-hydrogen"
CODEX_BASE = "https://chatgpt.com/backend-api/codex"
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
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")
    monkeypatch.setattr(llm, "_dormir", lambda _: None)


def _resposta(payload, status=200):
    resultado = requests.Response()
    resultado.status_code = status
    resultado._content = json.dumps(payload).encode()
    resultado._content_consumed = True
    return resultado


def _gemini_ok(texto="roteiro pronto", usage=USAGE):
    corpo = {"candidates": [{"finishReason": "STOP",
                             "content": {"parts": [{"text": texto}]}}]}
    if usage is not None:
        corpo["usageMetadata"] = usage
    return corpo


def _sse(texto):
    evento = {"type": "response.completed", "response": {"output": [
        {"type": "message", "content": [{"type": "output_text", "text": texto}]},
    ]}}
    resultado = _resposta({})
    resultado._content = b"\n".join([
        b"event: response.completed",
        b"data: " + json.dumps(evento).encode(),
        b"",
    ])
    return resultado


def _chamar(monkeypatch, modelo=MODEL, usage=USAGE, texto="roteiro pronto"):
    monkeypatch.setattr(requests, "post",
                        lambda *a, **k: _resposta(_gemini_ok(texto, usage)))
    return llm._chamar_gemini(llm.GEMINI_BASE, modelo, "chave-fixture",
                              [{"role": "user", "content": "oi"}],
                              "medium", 32000)


def _linhas():
    arquivo = gasto_gemini.caminho()
    if not arquivo.exists():
        return []
    return arquivo.read_text(encoding="utf-8").splitlines()


def test_resposta_valida_grava_uma_linha_com_modelo_effort_e_numeros(monkeypatch):
    assert _chamar(monkeypatch) == "roteiro pronto"
    linhas = _linhas()
    assert len(linhas) == 1
    linha = json.loads(linhas[0])
    assert (linha["modelo"], linha["effort"]) == (MODEL, "medium")
    for nome, valor in USAGE.items():
        assert linha[nome] == valor
    assert set(linha) == {"ts", "modelo", "effort", *USAGE}
    assert linha["ts"].endswith("Z")
    assert "chave-fixture" not in linhas[0]
    assert "roteiro pronto" not in linhas[0]


def test_duas_chamadas_seguidas_geram_duas_linhas(monkeypatch):
    """Acrescenta sempre: O_TRUNC perderia a primeira linha."""
    _chamar(monkeypatch, texto="primeiro")
    _chamar(monkeypatch, texto="segundo")
    linhas = _linhas()
    assert len(linhas) == 2
    assert [json.loads(linha)["totalTokenCount"] for linha in linhas] == [
        2121, 2121]


def test_http_de_erro_sem_texto_e_fallback_codex_nao_gravam_linha(
        monkeypatch, tmp_path):
    def post_erro(url, **kwargs):
        return _resposta({"error": {"message": "indisponivel"}}, 503)

    monkeypatch.setattr(requests, "post", post_erro)
    with pytest.raises(requests.HTTPError):
        llm._chamar_gemini(llm.GEMINI_BASE, MODEL, "chave-fixture",
                           [{"role": "user", "content": "oi"}], "medium", 32000)
    assert _linhas() == []

    monkeypatch.setattr(requests, "post", lambda *a, **k: _resposta(
        {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}],
         "usageMetadata": USAGE}))
    with pytest.raises(RuntimeError, match="Gemini sem conteudo"):
        llm._chamar_gemini(llm.GEMINI_BASE, MODEL, "chave-fixture",
                           [{"role": "user", "content": "oi"}], "medium", 32000)
    # Conteudo invalido (SAFETY) ainda gastou tokens: uma linha, sem payload.
    linhas_safety = _linhas()
    assert len(linhas_safety) == 1
    assert json.loads(linhas_safety[0])["totalTokenCount"] == 2121

    # Fallback Codex: o uso nao tem usageMetadata do Gemini e nao vira linha.
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": _token_codex(), "account_id": "conta-fixture"}}),
        encoding="utf-8")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", auth)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")

    def post_cadeia(url, **kwargs):
        if "generativelanguage.googleapis.com" in url:
            return _resposta({"error": "Payment Required"}, 402)
        return _sse("texto do codex")

    monkeypatch.setattr(requests, "post", post_cadeia)
    assert llm.completar([{"role": "user", "content": "oi"}]) == "texto do codex"
    assert len(_linhas()) == 1


def _token_codex() -> str:
    payload = {"exp": 9999999999,
               "https://api.openai.com/auth": {"chatgpt_account_id": "conta-fixture"}}
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


def test_usage_ausente_vira_zeros(monkeypatch):
    _chamar(monkeypatch, usage=None)
    linhas = _linhas()
    assert len(linhas) == 1
    linha = json.loads(linhas[0])
    assert all(linha[nome] == 0 for nome in gasto_gemini.CONTADORES)


def test_usage_parcial_bool_e_nao_inteiro_valem_zero(monkeypatch):
    parcial = {"promptTokenCount": 12, "cachedContentTokenCount": True,
               "candidatesTokenCount": "789", "thoughtsTokenCount": 4.7,
               "totalTokenCount": 800}
    _chamar(monkeypatch, usage=parcial)
    linha = json.loads(_linhas()[0])
    assert linha["promptTokenCount"] == 12
    assert linha["cachedContentTokenCount"] == 0
    assert linha["candidatesTokenCount"] == 0
    assert linha["thoughtsTokenCount"] == 0
    assert linha["totalTokenCount"] == 800


def test_sem_dramamuse_dados_grava_no_out_do_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv("DRAMAMUSE_DADOS", raising=False)
    monkeypatch.chdir(tmp_path)

    _chamar(monkeypatch)

    assert gasto_gemini.caminho().resolve() == (
        tmp_path / "out" / "gasto-gemini.jsonl").resolve()
    assert len(_linhas()) == 1


def test_modelo_com_surrogate_nao_derruba_a_chamada(monkeypatch, capsys):
    assert _chamar(monkeypatch, modelo="gemini-\udcff") == "roteiro pronto"
    assert "gasto-gemini: aviso" in capsys.readouterr().err
    assert _linhas() == []


def test_escrita_curta_do_os_write_grava_a_linha_inteira(monkeypatch):
    real = os.write

    def curto(fd, dados):
        return real(fd, dados[:7])

    monkeypatch.setattr(gasto_gemini.os, "write", curto)
    gasto_gemini.registrar(MODEL, "medium", USAGE)

    linhas = _linhas()
    assert len(linhas) == 1
    assert json.loads(linhas[0])["totalTokenCount"] == 2121


def test_destino_impossivel_de_escrever_devolve_o_texto_e_avisa(
        monkeypatch, tmp_path, capsys):
    arquivo = tmp_path / "arquivo-no-lugar-da-pasta"
    arquivo.write_text("nao e pasta", encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(arquivo))

    assert _chamar(monkeypatch) == "roteiro pronto"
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
    linhas = _linhas()
    assert len(linhas) == 1
    assert json.loads(linhas[0])["effort"] == "high"
