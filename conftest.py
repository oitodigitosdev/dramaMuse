"""Hook do pytest-xdist carregado no startup (por isso fica na raiz do repo).

Limita workers quando a expressao de marcadores seleciona os testes `slow`
(render pesado): evitar um worker/ffmpeg por nucleo e esgotar a RAM.
"""
import os
import re

from _pytest.mark.expression import Expression

_LIMITE_PADRAO = 4
_PALAVRA_SLOW = re.compile(r"\bslow\b")


def _cpus_disponiveis():
    """CPUs realmente usaveis: afinidade quando existir, senao cpu_count."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:
        return max(1, os.cpu_count() or 1)


def _limite_slow():
    """N de DRAMAMUSE_SLOW_WORKERS (inteiro >=1); padrao 4 se ausente/invalido."""
    bruto = os.environ.get("DRAMAMUSE_SLOW_WORKERS", "")
    if not bruto.strip():
        return _LIMITE_PADRAO
    try:
        valor = int(bruto)
    except ValueError:
        return _LIMITE_PADRAO
    return valor if valor >= 1 else _LIMITE_PADRAO


def _seleciona_slow(expr):
    """True so quando a expressao menciona `slow` e aceita um teste `slow`."""
    if not expr or not _PALAVRA_SLOW.search(expr):
        return False
    try:
        return bool(Expression.compile(expr).evaluate(lambda nome: nome == "slow"))
    except Exception:
        return False


def pytest_xdist_auto_num_workers(config):
    """Devolve o numero de workers para `-n auto` ou None (padrao do xdist)."""
    expr = (getattr(config.option, "markexpr", "") or "").strip()
    if not _seleciona_slow(expr):
        return None
    return min(_limite_slow(), _cpus_disponiveis())
