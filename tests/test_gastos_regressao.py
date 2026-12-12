"""Regressoes offline do ledger de gastos (sem rede, API, render ou node).

Cobrem os achados da revisao: id novo por POST M4 mesmo em retomada, status do
parser no mesmo id, truncamento preservado, dedupe da mesma linha, usage
ausente/invalido como desconhecido, choices malformado ainda medido, sigilo do
recibo e escrita sem reler o JSONL.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from dramamuse import gastos, remotion_m4


def _linhas(pasta: Path) -> list[str]:
    return (pasta / "gastos.jsonl").read_text(encoding="utf-8").splitlines()


def _resposta(conteudo: str = "ok", finish: str = "stop",
              usage: dict | None = None, choices: object | None = None):
    dados: dict = {"model": "MiniMax-M4"}
    if choices is None:
        dados["choices"] = [{"message": {"content": conteudo}, "finish_reason": finish}]
    else:
        dados["choices"] = choices
    if usage is not None:
        dados["usage"] = usage
    return SimpleNamespace(json=lambda: dados)


def _responder_fixo(resposta):
    def responder(*args, **kwargs):
        return resposta
    return responder


def test_dois_posts_iguais_contam_dois_mesmo_em_retomada(tmp_path, monkeypatch):
    resposta = _resposta(usage={"prompt_tokens": 10, "completion_tokens": 20})
    monkeypatch.setattr(remotion_m4, "executar_http", _responder_fixo(resposta))
    monkeypatch.setattr(remotion_m4, "verificar_http", lambda r: None)

    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("geracao", tentativa=1):
            remotion_m4._chamar_m4_api([], "k")
    # Retomada: novo contexto, mesmo ep/etapa/tentativa, mas outro POST pago.
    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("geracao", tentativa=1):
            remotion_m4._chamar_m4_api([], "k")

    recibos = gastos.recibos(tmp_path)
    assert len(recibos) == 2
    assert len({r["id"] for r in recibos}) == 2
    totais = gastos.agregar(tmp_path)
    assert totais["tentativas"] == 2
    assert totais["estimado_usd"] == pytest.approx(
        2 * (10 * 0.80 + 20 * 3.10) / 1_000_000
    )


def test_parser_atualiza_mesmo_id_e_mantem_truncado(tmp_path, monkeypatch):
    resposta = _resposta(
        conteudo="<think>cortado", finish="length",
        usage={"prompt_tokens": 10, "completion_tokens": 20},
    )
    monkeypatch.setattr(remotion_m4, "executar_http", _responder_fixo(resposta))
    monkeypatch.setattr(remotion_m4, "verificar_http", lambda r: None)

    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("plano_visual", tentativa=1):
            _, uso = remotion_m4._chamar_m4_api([], "k")
        recibo_id = gastos.ultimo_id()
        # Parser falhou depois do truncamento: mesmo id, status segue truncado.
        gastos.registrar_m4(
            "plano_visual", uso, tentativa=1, recibo_id=recibo_id,
            status="falha", motivo="plano_invalido",
        )

    recibos = gastos.recibos(tmp_path)
    assert len(recibos) == 1
    assert recibos[0]["id"] == recibo_id
    assert recibos[0]["status"] == "truncado"
    assert recibos[0]["finish_reason"] == "length"
    assert recibos[0]["motivo"] == "plano_invalido"


def test_mesma_linha_reprocessada_deduplica(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        recibo = gastos.registrar(
            "imagens", "runware", chave="a", custo_real_usd=0.01,
        )
        assert recibo is not None
        gastos.registrar(
            "imagens", "runware", chave="b", recibo_id=recibo["id"],
            custo_real_usd=0.01,
        )
    # Outra retomada reaproveita o id: carrega o arquivo uma vez e nao duplica.
    with gastos.contexto(tmp_path, episodio="ep"):
        gastos.registrar(
            "imagens", "runware", chave="c", recibo_id=recibo["id"],
            custo_real_usd=0.01,
        )
    assert len(_linhas(tmp_path)) == 1
    assert gastos.agregar(tmp_path)["tentativas"] == 1


def test_usage_ausente_ou_invalido_fica_desconhecido(tmp_path, monkeypatch):
    resposta = _resposta()  # sem usage
    monkeypatch.setattr(remotion_m4, "executar_http", _responder_fixo(resposta))
    monkeypatch.setattr(remotion_m4, "verificar_http", lambda r: None)

    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("geracao", tentativa=1):
            _, uso = remotion_m4._chamar_m4_api([], "k")

    assert uso["estimated_cost_usd"] is None
    recibo = gastos.recibos(tmp_path)[0]
    assert recibo["custo_estimado_usd"] is None
    assert recibo["custo_desconhecido"] is True
    assert recibo["unidades"] == {}


def test_choices_malformado_ainda_registra_recibo(tmp_path, monkeypatch):
    resposta = _resposta(choices=[42], usage={"prompt_tokens": 10, "completion_tokens": 20})
    monkeypatch.setattr(remotion_m4, "executar_http", _responder_fixo(resposta))
    monkeypatch.setattr(remotion_m4, "verificar_http", lambda r: None)

    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("geracao", tentativa=1):
            conteudo, uso = remotion_m4._chamar_m4_api([], "k")

    assert conteudo == ""
    assert uso["finish_reason"] is None
    recibos = gastos.recibos(tmp_path)
    assert len(recibos) == 1
    assert recibos[0]["unidades"]["total_tokens"] == 30


def test_recibo_nao_guarda_texto_livre_nem_caminho(tmp_path, monkeypatch):
    def quebra(*args, **kwargs):
        raise RuntimeError(
            "https://api.exemplo.test/x Bearer segredo123 "
            "tema-secreto /tmp/caminho/segredo prompt resposta"
        )

    monkeypatch.setattr(remotion_m4, "executar_http", quebra)
    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("geracao", tentativa=1):
            with pytest.raises(RuntimeError):
                remotion_m4._chamar_m4_api([], "segredo123")

    recibo = gastos.recibos(tmp_path)[0]
    assert recibo["motivo"] == "erro_api"
    texto = "\n".join(_linhas(tmp_path))
    for proibido in (
        "https://", "api.exemplo.test", "segredo123",
        "tema-secreto", "/tmp/caminho", "resposta",
    ):
        assert proibido not in texto


def test_motivo_de_parser_com_texto_livre_nao_vaza(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        gastos.registrar_m4(
            "geracao", {"finish_reason": "stop", "estimated_cost_usd": 0.01},
            tentativa=1, status="falha",
            motivo="TypeScript failed tsc --noEmit:\n/segredo/caminho.tsx",
        )
    recibo = gastos.recibos(tmp_path)[0]
    assert recibo["motivo"] is None
    assert "tsc" not in "\n".join(_linhas(tmp_path))
    assert "segredo" not in "\n".join(_linhas(tmp_path))


def test_escrita_nao_rele_o_jsonl_a_cada_registro(tmp_path, monkeypatch):
    leituras: list[int] = []
    original = gastos._ler

    def contar(pasta):
        leituras.append(1)
        return original(pasta)

    monkeypatch.setattr(gastos, "_ler", contar)
    with gastos.contexto(tmp_path, episodio="ep"):
        for indice in range(8):
            gastos.registrar(
                "etapa", "provedor", chave=str(indice), custo_real_usd=0.01,
            )
    # Uma leitura para montar as impressoes; nenhuma por escrita.
    assert len(leituras) <= 1
