"""Trilha de fundo: pasta local `musica/` com casamento por humor do roteiro.

Notas honestas:
- O Pixabay nao expoe API publica de musica; o fluxo e baixar faixas gratis em
  pixabay.com/music (Content License) ou CC-BY para `musica/` — no CC-BY, o
  sidecar `<faixa>.credito.txt` alimenta o credito do post.md.
- Cada faixa pode ter sidecar `<faixa>.humor.txt` com um dos HUMORES; sem
  sidecar ela e neutra e serve para qualquer episodio. O humor do roteiro e
  aproveitado do JSON quando reconhecido; a faixa vem da rotacao
  deterministica por slug dentro do pool do humor.
"""
from __future__ import annotations

import hashlib
import os

EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
PREFERIDAS = ("dark", "horror", "terror", "ambient", "suspense", "sombria", "misterio", "ghost", "night", "bump", "crypt", "haunt", "eerie", "noite", "fear", "dread")
HUMORES = ("relato_sobrenatural", "caso_estranho", "terror_psicologico", "noturno_neutro")
NEUTROS = (None, "noturno_neutro")
# Formato de credito CC-BY da biblioteca `musica/` (validado por tests/test_regras_repo.py).
CRED_PADRAO = ("Kevin MacLeod (incompetech.com)\n"
               "Licensed under Creative Commons: By Attribution 4.0 License")


def humor_da_faixa(faixa: str) -> str | None:
    """Le o sidecar <faixa>.humor.txt; None quando neutro ou rotulo desconhecido."""
    lado = os.path.splitext(faixa)[0] + ".humor.txt"
    if not os.path.exists(lado):
        return None
    with open(lado, encoding="utf-8") as f:
        rotulo = f.readline().strip()
    return rotulo if rotulo in HUMORES else None


def escolher(pasta: str = "musica", slug: str = "", humor: str | None = None) -> str | None:
    if not os.path.isdir(pasta):
        return None
    faixas = sorted(f for f in os.listdir(pasta) if f.lower().endswith(EXTS))
    if not faixas:
        return None
    if humor:
        def _h(nome: str) -> str | None:
            return humor_da_faixa(os.path.join(pasta, nome))

        casam = [f for f in faixas if _h(f) == humor]
        neutras = [f for f in faixas if _h(f) in NEUTROS]
        pool = casam or neutras or faixas
    else:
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


def credito_para_uso(faixa: str | None) -> str | None:
    """Credito do sidecar validado para uso na geracao, antes de TTS/imagem.

    A regra e a mesma do `artifacts.validar_credito_texto` (autor, fonte e licenca);
    aqui ela roda cedo para a recusa da trilha nao chegar depois do gasto. Trilha
    escolhida sem sidecar e sem evidencia valida levanta: nunca gasta antes disso."""
    if not faixa:
        return None
    nome = os.path.basename(faixa)
    if not os.path.isfile(faixa) or not os.access(faixa, os.R_OK):
        raise RuntimeError(f"trilha {nome}: arquivo ausente ou ilegivel")
    texto = credito(faixa)
    if texto is None:
        raise RuntimeError(f"trilha {nome}: sem credito.txt (evidencia obrigatoria)")
    from .artifacts import validar_credito_texto
    try:
        return validar_credito_texto(texto)
    except RuntimeError as exc:
        raise RuntimeError(f"trilha {nome}: credito incompleto ({exc})") from exc

