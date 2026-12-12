"""Regressões do CI offline rápido e do isolamento da suíte.

Dois contratos que já quebraram na prática:

- o job `rapido` precisa baixar só o commit corrente (`fetch-depth: 1`) sem
  perder a verificação dos testes que leem histórico: `test_regras_repo.py` e
  `tests/formal` rodam explicitamente no job `estatica`, que mantém o clone
  completo;
- a suíte não pode ler a biblioteca de assets real da máquina: `tests/conftest.py`
  aponta `DRAMAMUSE_BIBLIOTECA` para uma raiz temporária inexistente e o teste
  que precisa de assets escolhe a pasta com monkeypatch.

Tudo offline: só lê o workflow e o módulo `dramamuse.biblioteca`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from dramamuse import biblioteca

RAIZ = Path(__file__).resolve().parents[1]
WORKFLOW = RAIZ / ".github" / "workflows" / "offline.yml"

_JOB = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")


def _texto_do_workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _job(texto: str, nome: str) -> str:
    linhas = texto.splitlines()
    alvo = f"  {nome}:"
    try:
        inicio = linhas.index(alvo)
    except ValueError:
        pytest.fail(f"job {nome!r} ausente de {WORKFLOW.name}")
    corpo: list[str] = []
    for linha in linhas[inicio + 1:]:
        if _JOB.match(linha):
            break
        corpo.append(linha)
    assert corpo, f"job {nome!r} vazio"
    return "\n".join(corpo)


# --------------------------------------------------------------------------
# workflow: shards rápidos com fetch-depth 1 e histórico no job estático
# --------------------------------------------------------------------------
def test_shard_rapido_baixa_so_o_commit_corrente():
    rapido = _job(_texto_do_workflow(), "rapido")
    assert "fetch-depth: 1" in rapido, (
        "o job rapido não precisa de histórico; fetch-depth 0 baixa o repo "
        "inteiro em cada uma das 4 partes")
    assert "fetch-depth: 0" not in rapido


def test_job_estatico_mantem_o_historico_completo():
    estatica = _job(_texto_do_workflow(), "estatica")
    assert "fetch-depth: 0" in estatica, (
        "o job estatica prova os testes de histórico; ele precisa do clone "
        "completo")


def test_estatica_roda_os_testes_dependentes_de_historico():
    estatica = _job(_texto_do_workflow(), "estatica")
    assert "tests/test_regras_repo.py" in estatica, (
        "test_regras_repo lê commits antigos (git show) e sumiria com o skip "
        "do checkout raso")
    assert "tests/formal" in estatica, (
        "tests/formal compara o shell antigo (git show) e sumiria com o skip "
        "do checkout raso")
    assert "-n auto" in estatica, "a execução explícita dos testes usa -n auto"
    assert "pytest" in estatica


def test_rapido_continua_rodando_todos_os_testes_nao_lentos():
    rapido = _job(_texto_do_workflow(), "rapido")
    assert '-m "not slow"' in rapido
    assert "--shard=${{ matrix.parte }}" in rapido
    assert rapido.count("--shard=${{ matrix.parte }}") == 1
    texto = _texto_do_workflow()
    assert 'parte: ["1/4", "2/4", "3/4", "4/4"]' in texto, "as 4 partes do job rápido"
    assert 'parte: ["1/6", "2/6", "3/6", "4/6", "5/6", "6/6"]' in texto, (
        "as 6 partes dos lentos")


def test_portao_offline_nao_afrouxou():
    offline = _job(_texto_do_workflow(), "offline")
    assert "needs: [escolhe, estatica, rapido, slow]" in offline
    for resultado in ("ESCOLHE", "ESTATICA", "RAPIDO", "SLOW"):
        assert f"{resultado}:" in offline
    assert "continue-on-error" not in _texto_do_workflow()


def test_job_slow_continua_condicionado_ao_escolhe():
    slow = _job(_texto_do_workflow(), "slow")
    assert "needs: escolhe" in slow
    assert "needs.escolhe.outputs.precisa_slow == 'sim'" in slow


# --------------------------------------------------------------------------
# conftest: biblioteca fora da máquina por padrão, monkeypatch explícito vale
# --------------------------------------------------------------------------
def test_suite_nao_le_a_biblioteca_real_do_host():
    valor = os.environ.get(biblioteca.ENV_RAIZ)
    assert valor, "tests/conftest.py deve definir DRAMAMUSE_BIBLIOTECA por padrão"
    raiz = Path(valor)
    assert str(raiz) != biblioteca.RAIZ_PADRAO, (
        "a suíte não pode apontar para a biblioteca real do host")
    assert not raiz.exists(), "a raiz padrão da suíte não deve existir no disco"
    assert biblioteca.raiz() == raiz
    assert biblioteca.disponivel() is False
    assert biblioteca.carregar() == {}, (
        "sem env explícita a suíte não enxerga catálogo nenhum")


def test_monkeypatch_explicito_aponta_para_assets_do_teste(tmp_path, monkeypatch):
    macia = tmp_path / "biblioteca-de-teste"
    macia.mkdir()
    (macia / biblioteca.CATALOGO).write_text(
        '{"id": "latido_teste", "tipo": "sfx", "tags": ["dog"]}\n',
        encoding="utf-8")
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(macia))
    assert biblioteca.raiz() == macia
    assert biblioteca.disponivel() is True
    assert biblioteca.obter("latido_teste")["tipo"] == "sfx"
    assert [e["id"] for e in biblioteca.listar("sfx")] == ["latido_teste"]
