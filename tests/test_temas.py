import os
import sys

import pytest


# --- CLI: geracao diaria e formas legadas -----------------------------------

ABASTECER_REMOVIDO = (
    "forma legada removida: --abastecer-temas nao existe mais; a fila temas.txt "
    "acabou e o app so gera o proximo capitulo (en_folclore, um video por dia)."
)
FILA_REMOVIDA = (
    "forma legada removida: a fila temas.txt acabou e o app so gera o proximo "
    "capitulo (en_folclore, um video por dia)."
)


def test_cli_geracao_sem_perfil_usa_en_folclore(monkeypatch):
    from dramamuse import cli
    # o CLI escreve no ambiente do processo: restaura no fim para nao vazar ao proximo teste
    anterior = os.environ.pop("DRAMAMUSE_PERFIL", None)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    chamadas = []
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: chamadas.append(
                            (a, k, os.environ.get("DRAMAMUSE_ALERTA"))) or [])
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--out", "out", "--dry-run"])
    try:
        cli.main()
        assert os.environ["DRAMAMUSE_PERFIL"] == "en_folclore"
        assert "DRAMAMUSE_ALERTA" not in os.environ  # nao vaza para o proximo teste
    finally:
        if anterior is None:
            os.environ.pop("DRAMAMUSE_PERFIL", None)
        else:
            os.environ["DRAMAMUSE_PERFIL"] = anterior
    assert len(chamadas) == 1 and chamadas[0][1]["dry_run"] is True
    assert chamadas[0][2] == "out"


def test_cli_geracao_com_pt_40s_e_forma_legada(monkeypatch):
    from dramamuse import cli
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: pytest.fail("forma legada nao pode gerar"))
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--out", "out"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert "forma legada removida" in str(erro.value)
    assert "--tema" in str(erro.value)


def test_cli_abastecer_temas_sai_antes_de_chamar_a_api(monkeypatch):
    from dramamuse import cli
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--abastecer-temas", "5"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert "forma legada removida" in str(erro.value)
    assert "avulso independente" in str(erro.value)


def test_cli_publicar_e_verificar_nao_mudam_o_perfil(monkeypatch):
    from dramamuse import cli, verificar
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ALERTA", raising=False)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(cli, "_publicar_ja_verificado", lambda args: None)
    monkeypatch.setattr(verificar, "verificar",
                        lambda pasta: {"ok": True, "checagens": [], "prova": ""})

    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--publicar", "--episodio", "x"])
    cli.main()
    assert "DRAMAMUSE_PERFIL" not in os.environ

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--verificar", "x"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 0
    assert "DRAMAMUSE_PERFIL" not in os.environ
