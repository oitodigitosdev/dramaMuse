"""CLI: --dry-run nao pode executar acoes com efeito nem acoes conflitantes."""
from __future__ import annotations

import sys

import pytest

from dramamuse import cli

ACOES_SEM_DRY_RUN = [
    ("--liberar", ["--episodio", "EP"]),
    ("--recusar", ["--episodio", "EP"]),
    ("--retirar", ["--episodio", "EP", "--motivo", "teste"]),
    ("--coletar-virais", []),
    ("--publicar", ["--episodio", "EP"]),
]

ACOES_CONFLITANTES = [
    ["--publicar", "--liberar", "--episodio", "EP"],
    ["--retirar", "--recusar", "--episodio", "EP", "--motivo", "teste"],
    ["--coletar-virais", "--verificar", "EP"],
    ["--limpar-antigos", "--amostra-frame0", "EP"],
    ["--conferir-molde", "EP", "--tema", "uma premissa"],
    ["--publicar", "--episodio", "EP", "--tema", "uma premissa"],
]


def _episodio(tmp_path):
    ep = tmp_path / "ep"
    ep.mkdir()
    (ep / "short.mp4").write_bytes(b"fixture")
    return ep


def _argv(tmp_path, itens):
    return ["dramamuse", *[str(tmp_path / "ep") if item == "EP" else item
                           for item in itens]]


def _patches_sem_efeito(monkeypatch, chamadas):
    def explodir(*args, **kwargs):
        chamadas.append((args, kwargs))
        raise AssertionError("acao com efeito chamada antes da recusa")

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("dramamuse.auto_agendar.liberar", explodir)
    monkeypatch.setattr("dramamuse.auto_agendar.recusar", explodir)
    monkeypatch.setattr("dramamuse.publicar.retirar_publicacao", explodir)
    monkeypatch.setattr("dramamuse.publicar.publicar_episodio", explodir)
    monkeypatch.setattr("dramamuse.referencias.coletar", explodir)
    monkeypatch.setattr("dramamuse.pipeline.rodar_tema", explodir)
    monkeypatch.setattr("dramamuse.pipeline.rodar_lote", explodir)
    monkeypatch.setattr("dramamuse.limpeza.limpar_antigos", explodir)
    monkeypatch.setattr(cli, "_amostra_frame0", explodir)


@pytest.mark.parametrize("acao,extra", ACOES_SEM_DRY_RUN)
def test_dry_run_recusa_acao_com_efeito_antes_de_qualquer_mudanca(
        tmp_path, monkeypatch, acao, extra):
    ep = _episodio(tmp_path)
    antes = {p.name: p.read_bytes() for p in ep.iterdir()}
    chamadas: list = []
    _patches_sem_efeito(monkeypatch, chamadas)
    monkeypatch.setattr(sys, "argv", _argv(tmp_path, ["--dry-run", acao, *extra]))

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert erro.value.code not in (0, None)
    assert acao in str(erro.value)
    assert "dry-run" in str(erro.value)
    assert chamadas == []
    depois = {p.name: p.read_bytes() for p in ep.iterdir()}
    assert depois == antes


@pytest.mark.parametrize("itens", ACOES_CONFLITANTES)
def test_acoes_principais_conflitantes_recusam_sem_efeito(
        tmp_path, monkeypatch, itens):
    _episodio(tmp_path)
    chamadas: list = []
    _patches_sem_efeito(monkeypatch, chamadas)
    monkeypatch.setattr(sys, "argv", _argv(tmp_path, itens))

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert erro.value.code not in (0, None)
    assert "--" in str(erro.value)
    assert chamadas == []


def test_combinacoes_validas_chegam_a_acao_certa(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    ep = _episodio(tmp_path)
    chamadas: list[str] = []
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)

    def marcar(nome):
        return lambda *args, **kwargs: chamadas.append(nome)

    monkeypatch.setattr("dramamuse.referencias.coletar",
                        lambda **kwargs: chamadas.append("coletar") or {"pulada": True})
    monkeypatch.setattr("dramamuse.limpeza.limpar_antigos", marcar("limpar"))
    monkeypatch.setattr("dramamuse.limpeza.formatar_resumo", lambda resumo: "ok")

    def verificar_falso(pasta):
        chamadas.append("verificar")
        return {"ok": True, "checagens": [], "prova": ""}

    monkeypatch.setattr("dramamuse.verificar.verificar", verificar_falso)
    monkeypatch.setattr(cli, "_amostra_frame0", marcar("amostra"))
    monkeypatch.setattr("dramamuse.pipeline.rodar_tema", marcar("rodar_tema"))
    monkeypatch.setattr(cli, "_publicar_ja_verificado", marcar("publicar"))

    casos = [
        (["--coletar-virais", "--limite", "3"], "coletar"),
        (["--limpar-antigos", "--dry-run", "--out", str(tmp_path / "out")], "limpar"),
        (["--verificar", str(ep)], "verificar"),
        (["--amostra-frame0", str(ep)], "amostra"),
        (["--tema", "uma premissa", "--dry-run"], "rodar_tema"),
        (["--publicar", "--episodio", str(ep), "--canais", "youtube"], "publicar"),
    ]
    for itens, esperado in casos:
        chamadas.clear()
        monkeypatch.setattr(sys, "argv", ["dramamuse", *itens])
        try:
            cli.main()
        except SystemExit as erro:
            # --verificar sai com 0 quando aprova; as demais acoes nao saem.
            assert itens[0] == "--verificar" and erro.code == 0, (itens, erro.code)
        assert chamadas == [esperado], (itens, chamadas)
