"""Estilo visual do canal: xilogravura sombria por padrao (OIT-140), com opcao
de experimento `DRAMAMUSE_ESTILO=analogico` (terror analogico / foto noturna)."""
from __future__ import annotations

import os

ESTILO = ("dark woodcut print, linocut engraving, high contrast black and off-white "
          "with deep red accent, carved line texture")
ESTILO_ANALOGICO = ("analog horror found footage, grainy 1990s nocturnal flash "
                    "photograph, high contrast deep shadows, harsh flashlight beam, "
                    "eerie desaturated film grain, no text")
ESTILOS = {
    "xilogravura": ESTILO,
    "analogico": ESTILO_ANALOGICO,
}
MODELO = "runware:400@2"
SEED_BASE = 4242
LARGURA = 768
ALTURA = 1344
# Klein 9B em 768x1344 custa US$ 0,00078 por imagem: teto checado antes da chamada.
CUSTO_ESTIMADO_USD = 0.0008


def estilo_ativo_nome() -> str:
    """Nome do estilo visual ativo (`xilogravura` por padrao, ou `analogico`)."""
    nome = os.getenv("DRAMAMUSE_ESTILO", "xilogravura").strip().lower() or "xilogravura"
    if nome not in ESTILOS:
        opcoes = ", ".join(sorted(ESTILOS))
        raise ValueError(f"DRAMAMUSE_ESTILO invalido: {nome!r} (use: {opcoes})")
    return nome


def estilo_ativo() -> str:
    """Texto de estilo visual injetado nos prompts de imagem."""
    return ESTILOS[estilo_ativo_nome()]


def prompt_final(descricao: str, *, estilo: str | None = None) -> str:
    """`<descricao>. Style: <estilo>`, sem ponto duplicado e idempotente."""
    texto = " ".join(str(descricao or "").split())
    if not texto:
        return ""
    if estilo is None:
        sufixo = estilo_ativo()
    else:
        if estilo not in ESTILOS:
            opcoes = ", ".join(sorted(ESTILOS))
            raise ValueError(f"estilo invalido: {estilo!r} (use: {opcoes})")
        sufixo = ESTILOS[estilo]
    if sufixo in texto:
        return texto
    return f"{texto.rstrip('.')}. Style: {sufixo}"


def seed_para(versao: int) -> int:
    """v1 usa 4242; nova versao do mesmo asset muda a seed de forma deterministica."""
    return SEED_BASE + int(versao) - 1
