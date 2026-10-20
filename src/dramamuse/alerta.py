"""Alerta local da geracao: um JSON por falha, sem rede e sem publicacao.

Recusa da temporada, contrato do roteiro, `--verificar` reprovado e retentativa
transitoria esgotada viram `alertas/{iso}-{tipo}.json` no diretorio indicado.
Nada aqui abre socket, chama Buffer/Cloudinary ou publica: o alerta e para o
Jarvis ver depois, e a mensagem passa por `utils.redigir` antes de ir ao disco.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from .utils import redigir

TIPOS = ("recusa", "contrato", "verificacao", "transiente_esgotado")


def _iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")


def gravar(diretorio: str, episodio_id: str, tipo: str, mensagem: str) -> str:
    """Grava o alerta e devolve o caminho. Tipo fora da lista e ValueError."""
    if tipo not in TIPOS:
        raise ValueError(f"tipo de alerta desconhecido: {tipo!r} (aceita {', '.join(TIPOS)})")
    pasta = os.path.join(diretorio, "alertas")
    os.makedirs(pasta, exist_ok=True)
    destino = os.path.join(pasta, f"{_iso()}-{tipo}.json")
    n = 2
    while os.path.exists(destino):
        destino = os.path.join(pasta, f"{_iso()}-{tipo}-{n}.json")
        n += 1
    dado = {
        "id": str(episodio_id),
        "tipo": tipo,
        "mensagem": redigir(str(mensagem)),
        "publicado": False,
    }
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dado, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, destino)
    return destino
