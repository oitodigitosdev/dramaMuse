"""Troca de provider do roteiro em `completar`: 401/402, 400/403 de credito e 5xx
esgotado caem no proximo provider; erro tecnico nao troca. Transporte falso
(`requests.post`), sem rede.

Cada item de `respostas` e o texto devolvido pelo provider (sucesso) ou uma tupla
(status, corpo) de erro HTTP, na ordem das chamadas.
"""
import json

import pytest
import requests

from dramamuse import llm

OC_GO = "https://opencode-go.invalid/v1"
COMMAND_CODE = "https://commandcode.invalid/v1"


def _cfg(base, nome):
    return llm.ConfigLLM(base=base, model="modelo-fake", chave="chave-fake",
                         effort="off", max_tokens=64, nome=nome)


def _preparar(monkeypatch, respostas):
    """Dois providers na cadeia e transporte falso; devolve as URLs chamadas."""
    monkeypatch.setattr(llm, "_cadeia_llm", lambda: [
        _cfg(OC_GO, llm.PROVEDOR_OC_GO),
        _cfg(COMMAND_CODE, llm.PROVEDOR_COMMANDCODE),
    ])
    dormidas = []
    monkeypatch.setattr(llm, "_dormir", lambda s: dormidas.append(s))
    chamadas = []

    def transporte(url, **kwargs):
        chamadas.append(url)
        item = respostas[len(chamadas) - 1]
        resposta = requests.Response()
        resposta.url = url
        resposta.encoding = "utf-8"
        if isinstance(item, str):
            resposta.status_code = 200
            resposta._content = json.dumps(
                {"choices": [{"message": {"content": item}}]}).encode()
        else:
            status, corpo = item
            resposta.status_code = status
            resposta._content = corpo.encode("utf-8")
        return resposta

    monkeypatch.setattr(requests, "post", transporte)
    return chamadas, dormidas


def _mensagens():
    return [{"role": "user", "content": "escreva o roteiro"}]


def test_402_troca_de_provider_na_hora(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [(402, '{"error": "Payment Required"}'), "roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [f"{OC_GO}/chat/completions", f"{COMMAND_CODE}/chat/completions"]
    assert dormidas == []


def test_500_tres_vezes_esgota_e_troca_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [(500, '{"error": "interno"}')] * 3 + ["roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [f"{OC_GO}/chat/completions"] * 3 + [f"{COMMAND_CODE}/chat/completions"]
    assert dormidas == [1, 2]


def test_400_tecnico_estoura_sem_trocar_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [(400, '{"error": "MissingSessionID"}')])

    with pytest.raises(requests.HTTPError):
        llm.completar(_mensagens())

    assert chamadas == [f"{OC_GO}/chat/completions"]
    assert dormidas == []


def test_400_de_credito_troca_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch,
        [(400, '{"error": {"message": "Insufficient credits for this plan"}}'),
         "roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [f"{OC_GO}/chat/completions", f"{COMMAND_CODE}/chat/completions"]
    assert dormidas == []


def test_403_de_plano_troca_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch,
        [(403, '{"error": {"code": "MODEL_NOT_IN_PLAN"}}'), "roteiro do fallback"])

    texto = llm.completar(_mensagens())

    assert texto == "roteiro do fallback"
    assert chamadas == [f"{OC_GO}/chat/completions", f"{COMMAND_CODE}/chat/completions"]
    assert dormidas == []


def test_403_sem_marcador_estoura_sem_trocar_de_provider(monkeypatch):
    chamadas, dormidas = _preparar(monkeypatch, [(403, '{"error": "forbidden"}')])

    with pytest.raises(requests.HTTPError):
        llm.completar(_mensagens())

    assert chamadas == [f"{OC_GO}/chat/completions"]
    assert dormidas == []
