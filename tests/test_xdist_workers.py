"""Comportamento do hook que limita workers do pytest-xdist nos testes slow."""
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]


def _carregar_conftest():
    spec = importlib.util.spec_from_file_location(
        "conftest_raiz", RAIZ / "conftest.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


conftest = _carregar_conftest()


def _config(markexpr):
    return SimpleNamespace(option=SimpleNamespace(markexpr=markexpr))


def _afinidade(monkeypatch, nucleos):
    monkeypatch.setattr(
        os, "sched_getaffinity", lambda pid: set(range(nucleos)), raising=False)


def test_slow_usa_quatro_workers(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_SLOW_WORKERS", raising=False)
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config("slow")) == 4


def test_not_slow_devolve_none(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_SLOW_WORKERS", raising=False)
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config("not slow")) is None


def test_markexpr_vazio_devolve_none(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_SLOW_WORKERS", raising=False)
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config("")) is None


def test_env_define_limite(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_SLOW_WORKERS", "2")
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config("slow")) == 2


def test_limite_respeita_cpus_disponiveis(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_SLOW_WORKERS", raising=False)
    _afinidade(monkeypatch, 2)
    assert conftest.pytest_xdist_auto_num_workers(_config("slow")) == 2


@pytest.mark.parametrize("expr", ["slow", "slow and not x"])
def test_expressoes_que_selecionam_slow_limitam_workers(monkeypatch, expr):
    monkeypatch.delenv("DRAMAMUSE_SLOW_WORKERS", raising=False)
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config(expr)) == 4


@pytest.mark.parametrize(
    "expr",
    [
        "not slow",
        "not slow and y",
        "y and not slow",
        "(not slow)",
        "myslow",
        "not x",
        "",
        "   ",
        "slow and (",
    ],
)
def test_expressoes_sem_slow_ou_invalidas_devolvem_none(monkeypatch, expr):
    monkeypatch.delenv("DRAMAMUSE_SLOW_WORKERS", raising=False)
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config(expr)) is None


@pytest.mark.parametrize("valor", ["0", "-1", "abc"])
def test_env_invalido_usa_padrao_quatro(monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_SLOW_WORKERS", valor)
    _afinidade(monkeypatch, 28)
    assert conftest.pytest_xdist_auto_num_workers(_config("slow")) == 4


def test_hook_conftest_raiz_registrado_no_pytest(pytestconfig):
    impls = (
        pytestconfig.pluginmanager.hook.pytest_xdist_auto_num_workers.get_hookimpls()
    )
    caminhos = [
        Path(impl.function.__code__.co_filename).resolve()
        for impl in impls
    ]
    assert (RAIZ / "conftest.py").resolve() in caminhos
