"""Trilha de fundo: pasta local `musica/` com rotacao deterministica por episodio.

Nota honesta: o Pixabay nao expoe API publica de musica (a API oficial cobre
so imagens e videos), entao nenhuma chave automatiza isso. O fluxo suportado e
baixar faixas gratis em pixabay.com/music (Content License, sem atribuicao)
para a pasta `musica/`. Sem arquivos la, o episodio sai so com narracao.
"""
from __future__ import annotations

import hashlib
import os

EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
PREFERIDAS = ("dark", "horror", "terror", "ambient", "suspense", "sombria", "misterio", "ghost", "night", "bump", "crypt", "haunt", "eerie", "noite", "fear", "dread")


def escolher(pasta: str = "musica", slug: str = "") -> str | None:
    if not os.path.isdir(pasta):
        return None
    faixas = sorted(f for f in os.listdir(pasta) if f.lower().endswith(EXTS))
    if not faixas:
        return None
    temas = [f for f in faixas if any(p in f.lower() for p in PREFERIDAS)]
    pool = temas or faixas
    i = int(hashlib.md5(slug.encode()).hexdigest(), 16) % len(pool)
    return os.path.join(pasta, pool[i])


def credito(faixa: str | None) -> str | None:
    """Le o sidecar <faixa>.credito.txt, se existir (ex: exigencia CC-BY)."""
    if not faixa:
        return None
    lado = os.path.splitext(faixa)[0] + ".credito.txt"
    if os.path.exists(lado):
        with open(lado, encoding="utf-8") as f:
            return f.read().strip()
    return None
