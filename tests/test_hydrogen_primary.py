"""Hydrogen escreve primeiro; credenciais e respostas não se misturam."""
import json

import pytest
import requests

from dramamuse import llm


BASE = "https://generativelanguage.googleapis.com/v1beta"
MODEL = "gemini-4-hydrogen"


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    for name in ("GEMINI_API_KEY", "XAI_API_KEY", "COMMANDCODE_API_KEY",
                 "COMMAND_CODE_API_KEY", "OPENCODE_GO_API_KEY",
                 "DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL",
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_chave_xai_do_arquivo", lambda: "")
    monkeypatch.setattr(llm, "_chave_do_arquivo", lambda: "")
    monkeypatch.setattr(llm, "_dormir", lambda _: None)


def response(payload, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    return result


def test_hydrogen_e_o_primario_quando_as_credenciais_coexistem(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "Bearer gemini-fixture")
    monkeypatch.setenv("XAI_API_KEY", "xai-fixture")
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "oc-fixture")
    cfg = llm._config_llm()
    assert (cfg.nome, cfg.model, cfg.base, cfg.chave, cfg.effort) == (
        "gemini", MODEL, BASE, "gemini-fixture", "high")
    assert llm.tem_chave_roteiro()


def test_apenas_gemini_basta_para_roteiro(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    assert llm.tem_chave_roteiro()
    assert [c.model for c in llm._cadeia_llm()] == [MODEL]


def test_sem_chave_gemini_conserva_o_fallback(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-fixture")
    assert llm._config_llm().model == "grok-4.7"


def test_override_google_usa_somente_a_chave_google(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("COMMANDCODE_API_KEY", "cc-fixture")
    monkeypatch.setenv("DRAMAMUSE_LLM_BASE", BASE)
    cfg = llm._config_llm()
    assert cfg.chave == "gemini-fixture"
    assert cfg.model == MODEL


def test_base_de_outro_provedor_nao_recebe_chave_google(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("DRAMAMUSE_LLM_BASE", "https://fixture.invalid/v1")
    assert llm._config_llm().chave == ""


@pytest.mark.parametrize("effort,thinking", [
    ("off", "LOW"), ("low", "LOW"), ("high", "HIGH"), ("max", "XHIGH"),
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
        monkeypatch, capsys, status, payload, expected_calls):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("XAI_API_KEY", "xai-fixture")
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        if "generativelanguage.googleapis.com" in url:
            return response(payload, status)
        return response({"choices": [{"message": {"content": "fallback escrito"}}]})

    monkeypatch.setattr(requests, "post", post)
    assert llm.completar([{"role": "user", "content": "oi"}]) == "fallback escrito"
    assert sum("generativelanguage.googleapis.com" in url for url, _ in calls) == expected_calls
    assert calls[-1][1]["headers"]["Authorization"] == "Bearer xai-fixture"
    log = capsys.readouterr().err
    assert "LLM fallback gemini -> xai" in log
    assert "gemini-fixture" not in log


def test_erro_de_payload_google_nao_e_escondido_por_fallback(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("XAI_API_KEY", "xai-fixture")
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
        "thinkingLevel": "HIGH"}


def test_preflight_aceita_gemini_sem_assinaturas_alternativas(monkeypatch):
    from dramamuse import custo

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    custo.preflight()
