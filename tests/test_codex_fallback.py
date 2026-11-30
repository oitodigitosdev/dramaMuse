"""Fallback GPT-6.2-Sol pelo backend Codex do ChatGPT, sem rede e sem renovar token."""
import base64
import json

import pytest
import requests

from dramamuse import llm

BASE_CODEX = "https://chatgpt.com/backend-api/codex"


def _jwt(payload: dict) -> str:
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


def _auth(tmp_path, exp=9999999999, conta="conta-fixture"):
    token = _jwt({"exp": exp,
                  "https://api.openai.com/auth": {"chatgpt_account_id": conta}})
    caminho = tmp_path / "codex-auth.json"
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": conta,
        "refresh_token": "refresh-fixture"}}), encoding="utf-8")
    return caminho, token


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    for nome in ("GEMINI_API_KEY", "DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL",
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(llm, "_dormir", lambda _s: None)


def _sse(texto: str) -> bytes:
    evento = {"type": "response.completed", "response": {"output": [
        {"type": "message", "content": [{"type": "output_text", "text": texto}]},
    ]}}
    return b"\n".join([
        b"event: response.created",
        b'data: {"type":"response.created","response":{"output":[]}}',
        b"",
        b"event: response.completed",
        b"data: " + json.dumps(evento).encode(),
        b"",
    ])


def _resposta(status=200, corpo=b"", payload=None):
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = corpo
    resposta._content_consumed = True
    if payload is not None:
        resposta.json = lambda: payload
    return resposta


def test_cadeia_com_gemini_e_codex_na_ordem(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    caminho, token = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)

    cadeia = llm._cadeia_llm()

    assert [(c.nome, c.model, c.effort, c.chave) for c in cadeia] == [
        ("gemini", "gemini-4-hydrogen", "medium", "gemini-fixture"),
        ("openai-codex", "gpt-6.2-sol", "medium", token),
    ]
    assert cadeia[1].base == BASE_CODEX


@pytest.mark.parametrize("falha_gemini", [
    [(402, b'{"error": "Payment Required"}')],
    [(500, b'{"error": "interno"}')] * 3,
])
def test_gemini_falhando_cai_no_codex_e_le_o_response_completed(
        monkeypatch, tmp_path, falha_gemini):
    caminho, _ = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    erros = list(falha_gemini)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        if "generativelanguage.googleapis.com" in url:
            status, corpo = erros.pop(0)
            return _resposta(status, corpo)
        return _resposta(200, _sse("roteiro do response.completed"))

    monkeypatch.setattr(requests, "post", post)

    texto = llm.completar([{"role": "user", "content": "escreva"}])

    assert texto == "roteiro do response.completed"
    assert chamadas[0] == llm.GEMINI_BASE + "/models/gemini-4-hydrogen:generateContent"
    assert chamadas[-1] == BASE_CODEX + "/responses"


def test_corpo_e_headers_do_codex(monkeypatch, tmp_path):
    _, token = _auth(tmp_path)
    enviados = {}

    def post(url, **kwargs):
        enviados.update(url=url, **kwargs)
        return _resposta(200, _sse("texto do codex"))

    monkeypatch.setattr(requests, "post", post)
    mensagens = [
        {"role": "system", "content": "regras"},
        {"role": "system", "content": "mais regras"},
        {"role": "user", "content": "escreva"},
        {"role": "assistant", "content": "roteiro anterior"},
        {"role": "user", "content": "corrija"},
    ]

    texto = llm._chamar_llm(BASE_CODEX, llm.CODEX_MODEL, token, mensagens,
                            effort="medium", provedor=llm.PROVEDOR_CODEX)

    assert texto == "texto do codex"
    assert enviados["url"] == BASE_CODEX + "/responses"
    headers = enviados["headers"]
    assert headers["Authorization"] == f"Bearer {token}"
    assert headers["chatgpt-account-id"] == "conta-fixture"
    assert headers["OpenAI-Beta"] == "responses=experimental"
    assert headers["originator"] == "codex_cli_rs"
    assert headers["Accept"] == "text/event-stream"
    assert headers["Content-Type"] == "application/json"
    corpo = enviados["json"]
    assert corpo["model"] == "gpt-6.2-sol"
    assert corpo["instructions"] == "regras\n\nmais regras"
    assert corpo["reasoning"] == {"effort": "medium"}
    assert corpo["stream"] is True
    assert corpo["store"] is False
    assert corpo["input"] == [
        {"role": "user", "content": [{"type": "input_text", "text": "escreva"}]},
        {"role": "assistant",
         "content": [{"type": "output_text", "text": "roteiro anterior"}]},
        {"role": "user", "content": [{"type": "input_text", "text": "corrija"}]},
    ]
    assert enviados["timeout"] == llm.TIMEOUT_LLM_S
    assert enviados["stream"] is True


def test_token_expirado_nao_chama_a_rede(monkeypatch, tmp_path):
    caminho, _ = _auth(tmp_path, exp=1)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        pytest.fail("token expirado nao pode chamar a rede")

    monkeypatch.setattr(requests, "post", post)

    with pytest.raises(RuntimeError, match="token do Codex expirado; quem renova e o Codex CLI"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert chamadas == []


def test_401_do_codex_vira_token_expirado(monkeypatch, tmp_path):
    caminho, _ = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        return _resposta(401, b'{"error": "unauthorized"}')

    monkeypatch.setattr(requests, "post", post)

    with pytest.raises(RuntimeError, match="token do Codex expirado; quem renova e o Codex CLI"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert chamadas == [BASE_CODEX + "/responses"]


def test_conta_do_arquivo_cobre_jwt_sem_account_id(monkeypatch, tmp_path):
    _, token = _auth(tmp_path, conta="")
    caminho = tmp_path / "codex-auth.json"
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": "conta-do-arquivo"}}), encoding="utf-8")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    enviados = {}

    def post(url, **kwargs):
        enviados.update(url=url, **kwargs)
        return _resposta(200, _sse("texto do codex"))

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "texto do codex"
    assert enviados["headers"]["chatgpt-account-id"] == "conta-do-arquivo"
    assert enviados["headers"]["Authorization"] == f"Bearer {token}"


def test_account_id_do_jwt_tem_prioridade_sobre_o_arquivo(monkeypatch, tmp_path):
    caminho, token = _auth(tmp_path, conta="conta-jwt")
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": "conta-do-arquivo"}}), encoding="utf-8")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    enviados = {}

    def post(url, **kwargs):
        enviados.update(url=url, **kwargs)
        return _resposta(200, _sse("texto do codex"))

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "texto do codex"
    assert enviados["headers"]["chatgpt-account-id"] == "conta-jwt"
    assert enviados["headers"]["Authorization"] == f"Bearer {token}"


def test_nao_renova_token_nem_altera_o_arquivo(monkeypatch, tmp_path):
    caminho, _ = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    antes = caminho.read_bytes()
    mtime = caminho.stat().st_mtime_ns
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        return _resposta(200, _sse("ok"))

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "ok"

    assert chamadas == [BASE_CODEX + "/responses"]
    assert not any("auth.openai.com" in url for url in chamadas)
    assert caminho.read_bytes() == antes
    assert caminho.stat().st_mtime_ns == mtime


@pytest.mark.parametrize("erro_transporte", [
    requests.ConnectionError("falha DNS"),
    requests.exceptions.SSLError("handshake reset"),
    requests.exceptions.ChunkedEncodingError("stream interrompido"),
])
def test_gemini_erro_de_transporte_esgota_retries_e_cai_no_codex(
        monkeypatch, tmp_path, erro_transporte):
    caminho, _ = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        if "generativelanguage.googleapis.com" in url:
            raise erro_transporte
        return _resposta(200, _sse("roteiro via codex"))

    monkeypatch.setattr(requests, "post", post)

    texto = llm.completar([{"role": "user", "content": "escreva"}])

    assert texto == "roteiro via codex"
    assert chamadas == [
        llm.GEMINI_BASE + "/models/gemini-4-hydrogen:generateContent",
        llm.GEMINI_BASE + "/models/gemini-4-hydrogen:generateContent",
        llm.GEMINI_BASE + "/models/gemini-4-hydrogen:generateContent",
        BASE_CODEX + "/responses",
    ]


def test_gemini_connection_error_uma_vez_recupera_sem_chamar_codex(monkeypatch, tmp_path):
    caminho, _ = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        if len(chamadas) == 1:
            raise requests.ConnectionError("connection reset by peer")
        return _resposta(200, payload={
            "candidates": [{"content": {"parts": [{"text": "roteiro do gemini"}]}}],
        })

    monkeypatch.setattr(requests, "post", post)

    texto = llm.completar([{"role": "user", "content": "escreva"}])

    assert texto == "roteiro do gemini"
    assert chamadas == [
        llm.GEMINI_BASE + "/models/gemini-4-hydrogen:generateContent",
        llm.GEMINI_BASE + "/models/gemini-4-hydrogen:generateContent",
    ]


@pytest.mark.parametrize("erro", [
    requests.exceptions.InvalidURL("url invalida"),
    ValueError("valor invalido"),
    json.JSONDecodeError("json invalido", "{", 0),
    requests.HTTPError("400", response=_resposta(400)),
    requests.HTTPError("404", response=_resposta(404)),
])
def test_transitorio_recusa_erros_permanentes(erro):
    assert llm._transitorio(erro) is False
