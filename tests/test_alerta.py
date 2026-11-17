"""Alerta local: JSON em alertas/, sem rede, sem publicacao e sem segredo."""
import json
import os
import sys

import pytest

from dramamuse import alerta, cli, llm

SEGREDO = "sentinela-fake-nao-pode-vazar-123456"


def test_gravar_alerta_local_sem_segredo(tmp_path, monkeypatch):
    monkeypatch.setenv("META_API_KEY", SEGREDO)

    destino = alerta.gravar(str(tmp_path), "s01e16", "recusa",
                            f"falhou com {SEGREDO} na mensagem")

    assert os.path.basename(destino).endswith("-recusa.json")
    texto = open(destino, encoding="utf-8").read()
    assert SEGREDO not in texto
    dado = json.loads(texto)
    assert dado["id"] == "s01e16"
    assert dado["tipo"] == "recusa"
    assert dado["publicado"] is False
    assert set(dado) == {"id", "tipo", "mensagem", "publicado"}
    assert not (tmp_path / "publicacao.json").exists()


def test_tipo_desconhecido_recusa(tmp_path):
    with pytest.raises(ValueError, match="tipo de alerta desconhecido"):
        alerta.gravar(str(tmp_path), "s01e16", "outro", "x")


def test_cli_recusa_grava_alerta_e_nao_publica(tmp_path, monkeypatch):
    monkeypatch.setenv("META_API_KEY", SEGREDO)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(tmp_path / SEGREDO))
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    from dramamuse.temporada import Recusa
    def recusar(*a, **k):
        raise Recusa(f"fixture de recusa com {SEGREDO}")
    monkeypatch.setattr(cli, "rodar_lote", recusar)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--out", str(out), "--limite", "1"])

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert str(erro.value).startswith("FALHA recusa:")
    alertas = list((out / "alertas").glob("*-recusa.json"))
    assert len(alertas) == 1
    texto = alertas[0].read_text(encoding="utf-8")
    assert SEGREDO not in texto
    assert not list(out.rglob("publicacao*.json"))


def test_cli_verificar_reprovado_grava_alerta_na_pasta(tmp_path, monkeypatch):
    from dramamuse import verificar
    pasta = tmp_path / "ep"
    pasta.mkdir()
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(verificar, "verificar", lambda p: {
        "ok": False, "prova": "",
        "checagens": [{"nome": "duracao", "ok": False,
                       "valor": "33.0s", "esperado": "38 a 42s"}]})
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--verificar", str(pasta)])

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert erro.value.code == 1
    alertas = list((pasta / "alertas").glob("*-verificacao.json"))
    assert len(alertas) == 1
    assert json.loads(alertas[0].read_text(encoding="utf-8"))["id"] == "ep"
    assert not list(pasta.rglob("publicacao*.json"))


def test_contrato_grava_alerta_quando_env_aponta_o_diretorio(tmp_path, monkeypatch):
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setenv("META_API_KEY", SEGREDO)
    monkeypatch.setenv("DRAMAMUSE_ALERTA", str(tmp_path))

    def normalizar_ruim(dados, tema):
        raise ValueError(f"contrato quebrado com {SEGREDO}")

    monkeypatch.setattr(llm, "_normalizar", normalizar_ruim)
    monkeypatch.setattr(llm, "_chamar_llm",
                        lambda *a, **k: json.dumps({"titulo": "t", "cenas": []}))

    with pytest.raises(RuntimeError, match="contrato quebrado"):
        llm.gerar_roteiro("s01e16 season outline", dry_run=False)

    alertas = list((tmp_path / "alertas").glob("*-contrato.json"))
    assert len(alertas) == 1
    texto = alertas[0].read_text(encoding="utf-8")
    assert SEGREDO not in texto
    assert json.loads(texto)["id"] == "s01e16"
    assert not (tmp_path / "publicacao.json").exists()


def test_contrato_sem_env_nao_suja_o_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.delenv("DRAMAMUSE_ALERTA", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(llm, "_chamar_llm",
                        lambda *a, **k: json.dumps({"titulo": "t", "cenas": []}))

    with pytest.raises(RuntimeError):
        llm.gerar_roteiro("s01e16 season outline", dry_run=False)

    assert not (tmp_path / "alertas").exists()
