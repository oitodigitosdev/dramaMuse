"""Legenda do post (metadados.descricao) sem texto de prompt de imagem.

O pedido ao LLM manda prefixar toda `descricao` de imagem com o estilo fixo
("cinematic dark horror, photorealistic, night, fog, 9:16 vertical"). A legenda
do post tambem se chama `descricao` (em `metadados`) e o LLM ja aplicou o prefixo
nela (S01E15, 17/10/2026): o prompt foi ao ar no YouTube, Instagram e TikTok.

`limpar_descricao` tira esse prefixo do comeco da legenda antes de gravar o
roteiro e o post.md. `termos_de_prompt` acha o que sobrar; o `--verificar`
reprova o episodio quando a legenda que vai ao ar ainda tem termo de prompt.
"""
from __future__ import annotations

import re

# termos de prompt de imagem que nao aparecem numa legenda escrita para gente
_TERMOS = (
    r"photo-?realistic", r"cinematic", r"9\s*:\s*16", r"16\s*:\s*9", r"\bvertical\s+format\b",
    r"\b(?:4|8|16)k\b", r"ultra[- ]?detailed", r"hyper[- ]?realistic", r"depth of field",
    r"\bwell exposed\b", r"\bno text\b", r"\bbokeh\b", r"\bshallow focus\b",
    r"\bclose-?up\b", r"\bwide shot\b", r"\bmacro\b", r"\blow angle\b", r"\bhigh angle\b",
    r"\baspect ratio\b", r"\brender(?:ed|ing)?\b", r"\bunreal engine\b", r"\boctane\b",
    r"\bartstation\b", r"\btrending on\b", r"\bnegative prompt\b", r"\bprompt\b",
)
_TERMOS_RE = re.compile("|".join(f"(?:{t})" for t in _TERMOS), re.I)

# palavras que so formam o prefixo de estilo ("cinematic dark horror, ..., 9:16 vertical")
_PALAVRAS_ESTILO = {
    "cinematic", "dark", "horror", "photorealistic", "photo-realistic", "night", "fog",
    "foggy", "vertical", "9:16", "moody", "realistic", "hyperrealistic", "4k", "8k",
    "film", "grain", "still", "lighting", "low-key", "atmospheric",
}
# prefixo = itens separados por virgula, so de palavras de estilo, ate um separador
_PREFIXO_RE = re.compile(r"^\s*((?:[\w:\-]+(?:\s+[\w:\-]+)*\s*,\s*)*[\w:\-]+(?:\s+[\w:\-]+)*)"
                         r"\s*(?:[—–]|-{1,2}|:|\.(?=\s)|,)\s*")


def termos_de_prompt(texto: str) -> list[str]:
    """Termos de prompt de imagem achados no texto (minusculos, sem repetir, na ordem)."""
    achados: list[str] = []
    for m in _TERMOS_RE.finditer(texto or ""):
        termo = re.sub(r"\s+", " ", m.group(0).lower())
        if termo not in achados:
            achados.append(termo)
    return achados


def _so_estilo(trecho: str) -> bool:
    palavras = [p for p in re.split(r"[\s,]+", trecho.lower()) if p]
    return bool(palavras) and all(p in _PALAVRAS_ESTILO for p in palavras) and bool(
        termos_de_prompt(trecho))


def limpar_descricao(texto: str) -> str:
    """Tira do comeco da legenda o prefixo de estilo de imagem, se houver.

    So remove o prefixo quando ele e feito apenas de palavras de estilo e tem
    pelo menos um termo de prompt; o resto do texto fica como veio (a primeira
    letra vira maiuscula). Texto sem prefixo volta igual.
    """
    if not isinstance(texto, str):
        return texto
    m = _PREFIXO_RE.match(texto)
    if not m or not _so_estilo(m.group(1)):
        return texto
    resto = texto[m.end():].lstrip()
    if not resto:
        return texto
    return resto[0].upper() + resto[1:]


def limpar_metadados(meta: dict) -> dict:
    """Aplica `limpar_descricao` em metadados['descricao'] (no lugar) e devolve meta."""
    if isinstance(meta, dict) and isinstance(meta.get("descricao"), str):
        meta["descricao"] = limpar_descricao(meta["descricao"])
    return meta
