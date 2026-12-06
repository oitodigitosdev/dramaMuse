"""Comportamento do hook que limita workers do pytest-xdist nos testes slow."""
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace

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
