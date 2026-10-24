"""Paleta visual fixa da temporada nos prompts de imagem (OIT-80).

A paleta e da temporada, nao da cena: o mesmo trio de cores e a mesma textura
entram em todo prompt de imagem do `en_folclore`, para 30 episodios parecerem o
mesmo filme. O texto canonico mora em `temporada.PALETA_TEMPORADA_PADRAO` e pode
ser trocado pela linha `Paleta fixa:` / `Visual palette:` da pasta da temporada
(`temporada.extrair_paleta`).

`aplicar_paleta_prompt` e idempotente: prompt que ja cita a paleta (ou o ambar
`#D9822B`) nao ganha sufixo de novo. `prompt_com_paleta` so aplica no perfil
`en_folclore`; `pt_40s` (e qualquer outro) sai byte-identico, porque a paleta e
uma decisao desta serie, nao do contrato.
"""
from __future__ import annotations

import unicodedata

from .temporada import PALETA_TEMPORADA_PADRAO

PERFIL_COM_PALETA = "en_folclore"
# A cor principal identifica a paleta: se ela ja esta no prompt, nao duplico.
MARCA_PALETA = "#d9822b"


def _sem_acento(texto: object) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in base if not unicodedata.combining(c)).casefold()


def aplicar_paleta_prompt(prompt: str, paleta: str | None = None) -> str:
    """Anexa a paleta da temporada ao prompt, sem repetir o que ja esta la.

    Devolve o prompt com espacos normalizados e a paleta no fim, separada por
    ponto. Prompt vazio continua vazio (nao inventa imagem).
    """
    texto = " ".join(str(prompt or "").split())
    if not texto:
        return ""
    cores = " ".join(str(paleta or PALETA_TEMPORADA_PADRAO).split())
    if not cores:
        return texto
    normal = _sem_acento(texto)
    if MARCA_PALETA in normal or _sem_acento(cores) in normal:
        return texto
    ponto = "" if texto.endswith((".", "!", "?")) else "."
    return f"{texto}{ponto} {cores}"


def prompt_com_paleta(prompt: str, perfil: str | None = None,
                      paleta: str | None = None) -> str:
    """Aplica a paleta so no `en_folclore`; outros perfis ficam intactos."""
    if str(perfil or "") != PERFIL_COM_PALETA:
        return str(prompt or "")
    return aplicar_paleta_prompt(prompt, paleta)
