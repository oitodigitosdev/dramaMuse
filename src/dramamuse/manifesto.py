"""Dono unico de `manifesto.json` (OIT-37).

Todo modulo que grava no manifesto passa por aqui. Escrever o arquivo direto
com uma copia em memoria apagou `cartela_final_s` no S01E16; `atualizar` rele
do disco e troca o arquivo de forma atomica, entao um campo gravado por outra
etapa nunca some. `tests/test_regras_repo.py` recusa qualquer gravacao de
`manifesto.json` fora de `manifesto._gravar`.
"""
from __future__ import annotations

import json
import os

NOME = "manifesto.json"


def caminho(pasta: str) -> str:
    return os.path.join(pasta, NOME)


def ler(pasta: str) -> dict:
    p = caminho(pasta)
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


ler_manifesto = ler


def _gravar(pasta: str, manifesto: dict) -> None:
    # `caminho(pasta)` esconderia o nome do artefato do lint de dono unico.
    p = os.path.join(pasta, NOME)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifesto, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def criar(pasta: str, manifesto: dict) -> dict:
    """Primeira gravacao do episodio: o render recomeca o manifesto do zero."""
    _gravar(pasta, manifesto)
    return manifesto


def atualizar(pasta: str, **campos) -> dict:
    """Rele do disco, aplica `campos` e grava. Unico jeito de mudar o manifesto
    depois do render."""
    atual = ler(pasta)
    atual.update(campos)
    _gravar(pasta, atual)
    return atual
