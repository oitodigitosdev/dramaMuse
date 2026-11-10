"""Estilo visual travado da serie (OIT-140): xilogravura sombria, escolha do
Marcos em 09/11/2026. Nao usa RUNWARE_MODEL do ambiente nem fallback."""
from __future__ import annotations

ESTILO = ("dark woodcut print, linocut engraving, high contrast black and off-white "
          "with deep red accent, carved line texture")
MODELO = "runware:400@2"
SEED_BASE = 4242
LARGURA = 768
ALTURA = 1344
# Klein 9B em 768x1344 custa US$ 0,00078 por imagem: teto checado antes da chamada.
CUSTO_ESTIMADO_USD = 0.0008


def prompt_final(descricao: str) -> str:
    """`<descricao>. Style: <ESTILO>`, sem ponto duplicado e idempotente."""
    texto = " ".join(str(descricao or "").split())
    if not texto:
        return ""
    if ESTILO in texto:
        return texto
    return f"{texto.rstrip('.')}. Style: {ESTILO}"


def seed_para(versao: int) -> int:
    """v1 usa 4242; nova versao do mesmo asset muda a seed de forma deterministica."""
    return SEED_BASE + int(versao) - 1
