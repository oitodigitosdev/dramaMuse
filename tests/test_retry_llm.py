"""Retentativa HTTP do roteiro: so falha transitoria, com backoff e sem consumir
reescrita de qualidade (contrato falha na primeira resposta)."""
import json

import pytest
import requests

from dramamuse import llm


def _roteiro(cenas=6, palavras=18):
    return json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O motorista olhou o banco"},
        "cenas": [{"fala": " ".join(["noite"] * palavras),
                   "prompt_imagem": "a 40-year-old man"} for _ in range(cenas)],
    })


def _http_erro(status):
    resposta = requests.Response()
    resposta.status_code = status
    return requests.HTTPError(f"HTTP {status}", response=resposta)


def _preparar(monkeypatch, respostas):
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    dormidas = []
    chamadas = []
    monkeypatch.setattr(llm, "_dormir", lambda s: dormidas.append(s))

    def falso(base, model, chave, mensagens, **k):
        chamadas.append(mensagens)
        item = respostas[len(chamadas) - 1]
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(llm, "_chamar_llm", falso)
    return chamadas, dormidas


def test_http_503_duas_falhas_e_um_sucesso(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [_http_erro(503), _http_erro(503), _roteiro()])

    dados = llm.gerar_roteiro("tema", dry_run=False)

    assert len(chamadas) == 3
    assert dormidas == [1, 2]
    assert len(dados["cenas"]) == 6


def test_http_400_nao_retenta_nem_dorme(monkeypatch):
    chamadas, dormidas = _preparar(monkeypatch, [_http_erro(400)])

    with pytest.raises(requests.HTTPError):
        llm.gerar_roteiro("tema", dry_run=False)

    assert len(chamadas) == 1
    assert dormidas == []


def test_timeout_retenta(monkeypatch):
    chamadas, dormidas = _preparar(
        monkeypatch, [requests.Timeout("lento"), _roteiro()])

    dados = llm.gerar_roteiro("tema", dry_run=False)

    assert len(chamadas) == 2
    assert dormidas == [1]
    assert len(dados["cenas"]) == 6


def test_contrato_invalido_uma_chamada_sem_retry(monkeypatch):
    chamadas, dormidas = _preparar(monkeypatch, [_roteiro(cenas=4)])

    with pytest.raises(RuntimeError, match=r"cenas: 4 \(esperado 5 a 7\)"):
        llm.gerar_roteiro("tema", dry_run=False)

    assert len(chamadas) == 1
    assert dormidas == []
