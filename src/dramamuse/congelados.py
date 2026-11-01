"""Fonte unica dos episodios congelados: E11-E16 estao no ar.

Fabrica, seletor da temporada e auto agendamento importam daqui; nenhum deles
mantem a propria lista. E16 entra explicito: a faixa fecha em 16 (inclusive).
"""
from __future__ import annotations

import re

PRIMEIRO = 11
ULTIMO = 16
CONGELADOS = frozenset(f"s01e{n:02d}" for n in range(PRIMEIRO, ULTIMO + 1))
_NUMERO = re.compile(r"^(?:s01)?e?(\d{1,3})(?:\.md)?$", re.IGNORECASE)


def _id(ep) -> str | None:
    if isinstance(ep, str):
        texto = ep.strip()
        m = _NUMERO.search(texto)
        return f"s01e{int(m.group(1)):02d}" if m else None
    if isinstance(ep, bool):
        return None
    if isinstance(ep, int):
        return f"s01e{ep:02d}"
    ident = getattr(ep, "id", None)
    if ident is not None:
        return _id(str(ident))
    numero = getattr(ep, "numero", None)
    return f"s01e{int(numero):02d}" if numero is not None else None


def eh_congelado(ep) -> bool:
    """True para E11..E16 (id, numero ou Episodio); fora da faixa, False."""
    return _id(ep) in CONGELADOS
