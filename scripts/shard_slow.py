"""Divisão determinística e balanceada dos testes entre partes da CI.

Vale para qualquer conjunto coletado: as regressões rápidas (`-m "not slow"`) e
os renders lentos (`-m slow`) usam o mesmo `--shard=I/N`. A lista de nodeids é
ordenada e distribuída por LPT guloso (maior duração primeiro, sempre na parte
menos carregada) usando as durações medidas em `tests/duracoes_slow.json`.
Nodeid ausente pesa a mediana do arquivo (todo teste rápido fica com o mesmo
peso, logo a divisão é uniforme); arquivo ausente pesa 1 segundo por teste. A
união das partes é exatamente o conjunto de entrada, sem repetição.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

TOTAL_PADRAO = 1


def parse_shard(valor: str) -> tuple[int, int]:
    """`I/N` (I começa em 1) -> (I, N). Qualquer inválido levanta ValueError."""
    texto = str(valor).strip()
    if texto.count("/") != 1:
        raise ValueError(f"--shard deve ser I/N, recebi {valor!r}")
    esquerda, direita = texto.split("/")
    try:
        parte = int(esquerda)
        total = int(direita)
    except ValueError as exc:
        raise ValueError(f"--shard deve ser I/N com inteiros, recebi {valor!r}") from exc
    if total < 1 or not 1 <= parte <= total:
        raise ValueError(f"--shard fora do intervalo (1 <= I <= N), recebi {valor!r}")
    return parte, total


def carregar_duracoes(caminho: Path | str) -> dict[str, float]:
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    duracoes: dict[str, float] = {}
    for nodeid, segundos in dados.items():
        if isinstance(segundos, (int, float)) and not isinstance(segundos, bool) and segundos > 0:
            duracoes[str(nodeid)] = float(segundos)
    return duracoes


def distribuir(
    nodeids: list[str],
    total: int,
    duracoes: dict[str, float] | None = None,
) -> list[list[str]]:
    """Divide `nodeids` em `total` partes por LPT; retorna as partes ordenadas."""
    if total < 1:
        raise ValueError("o número de partes precisa ser >= 1")
    pesos = dict(duracoes or {})
    padrao = statistics.median(pesos.values()) if pesos else 1.0
    itens = sorted(set(nodeids))
    ordenados = sorted(itens, key=lambda nid: (-pesos.get(nid, padrao), nid))
    partes: list[list[str]] = [[] for _ in range(total)]
    cargas = [0.0] * total
    for nodeid in ordenados:
        alvo = min(range(total), key=lambda i: (cargas[i], i))
        partes[alvo].append(nodeid)
        cargas[alvo] += pesos.get(nodeid, padrao)
    return [sorted(parte) for parte in partes]


def selecionar(
    nodeids: list[str],
    parte: int,
    total: int,
    duracoes: dict[str, float] | None = None,
) -> set[str]:
    """Nodeids da parte `parte` (1-based)."""
    if not 1 <= parte <= total:
        raise ValueError(f"parte {parte} fora de 1..{total}")
    return set(distribuir(nodeids, total, duracoes)[parte - 1])
