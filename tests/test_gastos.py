"""Testes offline do registro central de gastos (sem rede, API, render ou node)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from dramamuse import gastos, pipeline, remotion_m4, verificar


def _linhas(pasta: Path) -> list[str]:
    return (pasta / "gastos.jsonl").read_text(encoding="utf-8").splitlines()


def _recibos(pasta: Path) -> list[dict]:
    return [json.loads(linha) for linha in _linhas(pasta)]


def test_sem_contexto_nao_grava(tmp_path):
    assert gastos.registrar("imagens", "runware") is None
    assert not (tmp_path / "gastos.jsonl").exists()


def test_contexto_recusa_outro_episodio(tmp_path):
    with gastos.contexto(tmp_path / "a", episodio="a"):
        with pytest.raises(RuntimeError, match="Outro episodio"):
            with gastos.contexto(tmp_path / "b", episodio="b"):
                pass


def test_recibo_tem_campos_fixos_e_nao_grava_url(tmp_path):
    with gastos.contexto(tmp_path, episodio="s01e05"):
        recibo = gastos.registrar(
            "imagens", "runware", modelo="runware:400@2", duracao_s=1.5,
            unidades={"imagens": 1}, custo_real_usd=0.031,
            motivo="falha em https://api.exemplo.test/segredo",
        )
    assert recibo is not None
    assert set(recibo) == {
        "schema", "id", "ts", "episodio", "etapa", "tentativa", "provedor",
        "modelo", "duracao_s", "unidades", "custo_real_usd",
        "custo_estimado_usd", "custo_desconhecido", "status",
        "finish_reason", "motivo",
    }
    assert recibo["id"] == gastos.id_estavel("s01e05", "imagens", 1, None)
    # Texto livre nao entra no recibo: so categorias conhecidas.
    assert recibo["motivo"] is None
    texto = "\n".join(_linhas(tmp_path))
    assert "https://" not in texto
    assert "api.exemplo.test" not in texto
    assert "prompt" not in texto.lower()


def test_falha_sem_custo_marca_desconhecido(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        gastos.registrar("tts", "gemini", status="falha")
    totais = gastos.agregar(tmp_path)
    assert totais["tentativas"] == 1
    assert totais["desconhecido"] == 1
    assert totais["real_usd"] == totais["estimado_usd"] == 0.0


def test_id_estavel_e_dedupe_na_agregacao_e_retomada(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        gastos.registrar("geracao", "minimax", tentativa=1, chave="a",
                         custo_estimado_usd=0.01)
        # Mesma tentativa com custo atualizado: a ultima linha vence.
        gastos.registrar("geracao", "minimax", tentativa=1, chave="a",
                         custo_estimado_usd=0.02)
        # Linha identica em retomada nao cresce o arquivo.
        gastos.registrar("geracao", "minimax", tentativa=1, chave="a",
                         custo_estimado_usd=0.02)
    assert len(_linhas(tmp_path)) == 2
    totais = gastos.agregar(tmp_path)
    assert totais["tentativas"] == 1
    assert totais["estimado_usd"] == 0.02
    assert totais["por_etapa"]["geracao"]["tentativas"] == 1
    assert totais["por_provedor"]["minimax"]["estimado_usd"] == 0.02


def test_id_muda_por_tentativa_e_chave():
    assert gastos.id_estavel("ep", "x", 1, "a") != gastos.id_estavel("ep", "x", 2, "a")
    assert gastos.id_estavel("ep", "x", 1, "a") != gastos.id_estavel("ep", "x", 1, "b")
    assert gastos.id_estavel("ep", "x", 1, "a") == gastos.id_estavel("ep", "x", 1, "a")


def test_agregar_soma_unidades_e_por_provedor(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        gastos.registrar_m4(
            "geracao", {"model": "MiniMax-M4", "prompt_tokens": 10,
                        "completion_tokens": 20, "estimated_cost_usd": 0.02},
        )
        gastos.registrar("imagens", "runware", unidades={"imagens": 2},
                         custo_real_usd=0.05)
    totais = gastos.agregar(tmp_path)
    assert totais["tentativas"] == 2
    assert totais["real_usd"] == 0.05
    assert totais["estimado_usd"] == 0.02
    assert totais["unidades"] == {
        "prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
        "imagens": 2,
    }
    assert totais["por_provedor"]["runware"]["real_usd"] == 0.05
    assert totais["por_provedor"]["minimax"]["estimado_usd"] == 0.02


def test_chamar_m4_api_grava_recibo_antes_do_parser(tmp_path, monkeypatch):
    resposta = SimpleNamespace(json=lambda: {
        "model": "MiniMax-M4",
        "choices": [{"message": {"content": "<think>cortado"},
                     "finish_reason": "length"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20},
    })
    monkeypatch.setattr(remotion_m4, "executar_http", lambda *a, **k: resposta)
    monkeypatch.setattr(remotion_m4, "verificar_http", lambda r: None)
    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("plano_visual", tentativa=1):
            bruto, uso = remotion_m4._chamar_m4_api([], "chave-fixture")
    assert bruto == "<think>cortado"
    recibo = _recibos(tmp_path)[0]
    assert recibo["etapa"] == "plano_visual"
    assert recibo["tentativa"] == 1
    assert recibo["status"] == "truncado"
    assert recibo["finish_reason"] == "length"
    assert recibo["unidades"] == {
        "prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
    }
    assert recibo["custo_estimado_usd"] == uso["estimated_cost_usd"]
    assert recibo["custo_desconhecido"] is False


def test_chamar_m4_api_falha_vira_recibo_sem_url_nem_segredo(tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAX_API_KEY", "segredo123")

    def quebra(*args, **kwargs):
        raise RuntimeError("erro em https://api.exemplo.test/x Bearer segredo123")

    monkeypatch.setattr(remotion_m4, "executar_http", quebra)
    with gastos.contexto(tmp_path, episodio="ep"):
        with gastos.rotulo("geracao", tentativa=1):
            with pytest.raises(RuntimeError):
                remotion_m4._chamar_m4_api([], "segredo123")
    recibo = _recibos(tmp_path)[0]
    assert recibo["status"] == "falha"
    assert recibo["custo_desconhecido"] is True
    texto = "\n".join(_linhas(tmp_path))
    assert "https://" not in texto
    assert "api.exemplo.test" not in texto
    assert "segredo123" not in texto


def test_fallback_preserva_uso_e_totais_sem_duplicar(tmp_path, monkeypatch):
    with gastos.contexto(tmp_path, episodio="ep"):
        uso = {"model": "MiniMax-M4", "prompt_tokens": 10,
               "completion_tokens": 20, "estimated_cost_usd": 0.02,
               "finish_reason": "stop"}
        recibo = gastos.registrar_m4("geracao", uso, tentativa=1)
        assert recibo is not None
        # O mesmo recibo reprocessado (mesmo id/conteudo) nao cresce o arquivo.
        gastos.registrar_m4("geracao", uso, tentativa=1, recibo_id=recibo["id"])
    assert len(_linhas(tmp_path)) == 1
    rend = {
        "mp4": "short.mp4",
        "renderer": "remotion_m4",
        "m4_usage": [{"etapa": "geracao", "estimated_cost_usd": 0.02}],
        "custo_m4_usd": 0.02,
    }
    monkeypatch.setattr(verificar, "motivo_fallback_remotion", lambda pasta: "reprovado")
    fallback = pipeline._fallback_por_reprovacao(
        str(tmp_path), rend, lambda: {"mp4": "short.mp4", "renderer": "ffmpeg"},
    )
    assert fallback["renderer"] == "ffmpeg"
    assert fallback["m4_usage"] == rend["m4_usage"]
    assert fallback["custo_m4_usd"] == 0.02
    pipeline._gravar_render(
        str(tmp_path), fallback, {"perfil": "pt"}, None, vincular_arquivo=False,
    )
    manifesto = json.loads((tmp_path / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["renderer"] == "ffmpeg"
    assert manifesto["m4_usage"] == rend["m4_usage"]
    assert manifesto["custo_m4_usd"] == 0.02
    assert manifesto["gastos"]["tentativas"] == 1
    assert manifesto["gastos"]["estimado_usd"] == 0.02
