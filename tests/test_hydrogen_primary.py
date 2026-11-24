"""Hydrogen escreve primeiro; credenciais e respostas não se misturam."""
import base64
import json

import pytest
import requests

from dramamuse import llm


BASE = "https://generativelanguage.googleapis.com/v1beta"
MODEL = "gemini-4-hydrogen"
CODEX_BASE = "https://chatgpt.com/backend-api/codex"


def _jwt(payload: dict) -> str:
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


def _auth(tmp_path):
    token = _jwt({"exp": 9999999999,
                  "https://api.openai.com/auth": {"chatgpt_account_id": "conta-fixture"}})
    caminho = tmp_path / "codex-auth.json"
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": "conta-fixture",
        "refresh_token": "refresh-fixture"}}), encoding="utf-8")
    return caminho, token


@pytest.fixture(autouse=True)
def ambiente(monkeypatch, tmp_path):
    for name in ("GEMINI_API_KEY", "DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL",
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    # `DRAMAMUSE_DADOS` vem da fixture autouse de conftest (tmp_path): o uso do
    # Gemini vai para `$DRAMAMUSE_DADOS/out` e o teste nao escreve no repo.
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")
    monkeypatch.setattr(llm, "_dormir", lambda _: None)


def response(payload, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    result._content_consumed = True
    return result


def response_sse(texto, status=200):
    resultado = response({}, status)
    evento = {"type": "response.completed", "response": {"output": [
        {"type": "message", "content": [{"type": "output_text", "text": texto}]}]}}
    resultado._content = b"\n".join([
        b"event: response.completed",
        b"data: " + json.dumps(evento).encode(),
        b"",
    ])
    return resultado


def test_hydrogen_e_o_primario_quando_as_credenciais_coexistem(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "Bearer gemini-fixture")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", _auth(tmp_path)[0])
    cfg = llm._config_llm()
    assert (cfg.nome, cfg.model, cfg.base, cfg.chave, cfg.effort) == (
        "gemini", MODEL, BASE, "gemini-fixture", "medium")
    assert llm.tem_chave_roteiro()


def test_apenas_gemini_basta_para_roteiro(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    assert llm.tem_chave_roteiro()
    assert [c.model for c in llm._cadeia_llm()] == [MODEL]


def test_sem_chave_gemini_conserva_o_fallback(monkeypatch, tmp_path):
    caminho, token = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    cfg = llm._config_llm()
    assert (cfg.nome, cfg.model, cfg.base, cfg.chave, cfg.effort) == (
        "openai-codex", "gpt-6.2-sol", CODEX_BASE, token, "medium")


def test_override_google_usa_somente_a_chave_google(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", _auth(tmp_path)[0])
    monkeypatch.setenv("DRAMAMUSE_LLM_BASE", BASE)
    cfg = llm._config_llm()
    assert cfg.chave == "gemini-fixture"
    assert cfg.model == MODEL


def test_base_de_outro_provedor_nao_recebe_chave_google(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("DRAMAMUSE_LLM_BASE", "https://fixture.invalid/v1")
    assert llm._config_llm().chave == ""


@pytest.mark.parametrize("effort,thinking", [
    ("off", "LOW"), ("low", "LOW"), ("medium", "MEDIUM"), ("high", "HIGH"),
    ("max", "XHIGH"),
])
def test_envia_api_nativa_json_e_contexto_das_correcoes(monkeypatch, effort, thinking):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return response({"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "pensamento privado", "thought": True},
            {"text": '{"titulo":'}, {"text": '"Pronto"}'},
        ]}}]})

    monkeypatch.setattr(requests, "post", post)
    messages = [{"role": "system", "content": "regras do template"},
                {"role": "user", "content": "escreva"},
                {"role": "assistant", "content": '{"rascunho":true}'},
                {"role": "user", "content": "corrija a regra da voz"}]
    text = llm._chamar_llm(BASE, MODEL, "gemini-fixture", messages,
                           effort=effort, max_tokens=32000)
    assert text == '{"titulo":"Pronto"}'
    url, sent = calls[0]
    assert url == BASE + "/models/" + MODEL + ":generateContent"
    assert sent["headers"]["x-goog-api-key"] == "gemini-fixture"
    assert "Authorization" not in sent["headers"]
    assert sent["json"] == {
        "systemInstruction": {"parts": [{"text": "regras do template"}]},
        "contents": [
            {"role": "user", "parts": [{"text": "escreva"}]},
            {"role": "model", "parts": [{"text": '{"rascunho":true}'}]},
            {"role": "user", "parts": [{"text": "corrija a regra da voz"}]},
        ],
        "generationConfig": {"responseMimeType": "application/json",
                             "maxOutputTokens": 32000,
                             "thinkingConfig": {"thinkingLevel": thinking}},
    }


@pytest.mark.parametrize("payload", [
    {"candidates": []},
    {"promptFeedback": {"blockReason": "SAFETY"}},
    {"candidates": [{"content": None, "finishReason": "SAFETY"}]},
    {"candidates": [{"content": {"parts": [{"thought": True, "text": "private"}]}}]},
])
def test_resposta_sem_fala_nao_vira_roteiro(monkeypatch, payload):
    monkeypatch.setattr(requests, "post", lambda *a, **k: response(payload))
    with pytest.raises(RuntimeError, match="Gemini sem conteudo"):
        llm._chamar_llm(BASE, MODEL, "gemini-fixture", [{"role": "user", "content": "oi"}])


@pytest.mark.parametrize("status,payload,expected_calls", [
    (429, {"error": {"status": "RESOURCE_EXHAUSTED"}}, 3),
    (503, {"error": {"status": "UNAVAILABLE"}}, 3),
    (400, {"error": {"details": [{"reason": "API_KEY_INVALID"}]}}, 1),
])
def test_quota_e_chave_invalida_usam_fallback_sem_vazar_credencial(
        monkeypatch, tmp_path, capsys, status, payload, expected_calls):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    caminho, token = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        if "generativelanguage.googleapis.com" in url:
            return response(payload, status)
        return response_sse("fallback escrito")

    monkeypatch.setattr(requests, "post", post)
    assert llm.completar([{"role": "user", "content": "oi"}]) == "fallback escrito"
    assert sum("generativelanguage.googleapis.com" in url for url, _ in calls) == expected_calls
    assert calls[-1][0] == CODEX_BASE + "/responses"
    assert calls[-1][1]["headers"]["Authorization"] == f"Bearer {token}"
    log = capsys.readouterr().err
    assert "LLM fallback gemini -> openai-codex" in log
    assert "gemini-fixture" not in log
    assert token not in log


def test_erro_de_payload_google_nao_e_escondido_por_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", _auth(tmp_path)[0])
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        return response({"error": {"message": "Invalid thinkingLevel"}}, 400)

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(requests.HTTPError):
        llm.completar([{"role": "user", "content": "oi"}])
    assert calls == [BASE + "/models/" + MODEL + ":generateContent"]


def test_gerar_roteiro_en_passa_pelo_hydrogen_e_normaliza_o_json(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    model_script = llm._modelo_local_en("s01e21")
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return response({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(model_script)}]}}]})

    monkeypatch.setattr(requests, "post", post)
    script = llm.gerar_roteiro("s01e21", continuidade="standalone test context")
    assert script["narracao"] == " ".join(c["fala"] for c in script["cenas"])
    assert script["metadados"]["titulo_post"]
    assert len(calls) == 1
    assert calls[0][0] == BASE + "/models/" + MODEL + ":generateContent"
    assert calls[0][1]["json"]["generationConfig"]["thinkingConfig"] == {
        "thinkingLevel": "MEDIUM"}


def test_preflight_aceita_gemini_sem_assinaturas_alternativas(monkeypatch):
    from dramamuse import custo

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    custo.preflight()


def test_preflight_sem_credencial_de_roteiro_cita_o_login_do_codex_cli(
        monkeypatch, tmp_path):
    from dramamuse import custo

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")

    with pytest.raises(RuntimeError) as erro:
        custo.preflight()

    mensagem = str(erro.value)
    assert "~/.codex/auth.json" in mensagem
    assert "Hermes" not in mensagem
