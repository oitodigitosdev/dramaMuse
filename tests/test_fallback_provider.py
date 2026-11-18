"""Troca de provider do roteiro em `completar`: 401/402, 400/403 de credito e 5xx
esgotado caem do Hydrogen no Codex; erro tecnico nao troca. Transporte falso
(`requests.post`), sem rede.

Cada item de `respostas` e o texto devolvido pelo provider (sucesso) ou uma tupla
(status, corpo) de erro HTTP, na ordem das chamadas.
"""
import base64
import json

import pytest
import requests

from dramamuse import llm

GEMINI = llm.GEMINI_BASE
CODEX = llm.CODEX_BASE


def _jwt(payload: dict) -> str:
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


TOKEN = _jwt({"exp": 9999999999,
              "https://api.openai.com/auth": {"chatgpt_account_id": "conta-fake"}})


def _cfg(base, nome, chave="chave-fake", effort="high"):
    return llm.ConfigLLM(base=base, model="modelo-fake", chave=chave,
                         effort=effort, max_tokens=64, nome=nome)


def _resposta(status=200, corpo=b"", payload=None):
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = corpo
    resposta._content_consumed = True
    if payload is not None:
        resposta.json = lambda: payload
    return resposta


def _sse(texto: str) -> bytes:
    evento = {"type": "response.completed", "response": {"output": [
        {"type": "message", "content": [{"type": "output_text", "text": texto}]}]}}
    return b"\n".join([b"event: response.completed",
                       b"data: " + json.dumps(evento).encode(), b""])


def _preparar(monkeypatch, respostas):
    """Dois providers na cadeia e transporte falso; devolve as URLs chamadas."""
    monkeypatch.setattr(llm, "_cadeia_llm", lambda: [
        _cfg(GEMINI, llm.PROVEDOR_GEMINI, "gemini-fake", "high"),
        _cfg(CODEX, llm.PROVEDOR_CODEX, TOKEN, "medium"),
    ])
    dormidas = []
    monkeypatch.setattr(llm, "_dormir", lambda s: dormidas.append(s))
    chamadas = []

    def transporte(url, **kwargs):
        chamadas.append(url)
        item = respostas[len(chamadas) - 1]
        if isinstance(item, str):
            if url.endswith(":generateContent"):
                return _resposta(payload={"candidates": [{"content": {
                    "parts": [{"text": item}]}}]})
            return _resposta(corpo=_sse(item))
        status, corpo = item
        return _resposta(status, corpo.encode() if isinstance(corpo, str) else corpo)

    monkeypatch.setattr(requests, "post", transporte)
    return chamadas, dormidas


def _mensagens():
    return [{"role": "user", "content": "escreva o roteiro"}]


def _url_gemini() -> str:
    return f"{GEMINI}/models/modelo-fake:generateContent"


def _url_codex() -> str:
    return f"{CODEX}/responses"


def test_402_troca_de_provider_na_hora(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [(402, '{"error": "Payment Required"}'), "roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [_url_gemini(), _url_codex()]
    assert dormidas == []


def test_500_tres_vezes_esgota_e_troca_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [(500, '{"error": "interno"}')] * 3 + ["roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [_url_gemini()] * 3 + [_url_codex()]
    assert dormidas == [1, 2]


def test_400_tecnico_estoura_sem_trocar_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [(400, '{"error": "Invalid thinkingLevel"}')])

    with pytest.raises(requests.HTTPError):
        llm.completar(_mensagens())

    assert chamadas == [_url_gemini()]
    assert dormidas == []


def test_400_de_credito_troca_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch,
        [(400, '{"error": {"message": "Insufficient credits for this plan"}}'),
         "roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [_url_gemini(), _url_codex()]
    assert dormidas == []


def test_403_de_plano_troca_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch,
        [(403, '{"error": {"code": "MODEL_NOT_IN_PLAN"}}'), "roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [_url_gemini(), _url_codex()]
    assert dormidas == []


def test_403_sem_marcador_estoura_sem_trocar_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(monkeypatch, [(403, '{"error": "forbidden"}')])

    with pytest.raises(requests.HTTPError):
        llm.completar(_mensagens())

    assert chamadas == [_url_gemini()]
    assert dormidas == []
