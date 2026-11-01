"""Trava do molde dos concorrentes: sem transcricao de video baixado, nao vale.

O molde medido (`estrutura-concorrentes.md`, no segundo cerebro) so pode ser
aceito quando cada short da tabela aponta para a transcricao do video baixado.
O molde v1 foi feito por titulo, sem o texto falado, e por isso recusado: sem a
transcricao, duracoes, palavras e cortes sao achismo.

Este modulo so LE o molde e as transcricoes; nunca escreve no cerebro. Quem
gera o molde chama `exigir` (ou a CLI `--conferir-molde`) antes de publicar a
tabela. Os links sao resolvidos relativos ao molde; `raiz` permite apontar a
pasta das transcricoes quando o molde e copiado para outro lugar.
"""
from __future__ import annotations

import os
import re
import tempfile

PADRAO = "estrutura-concorrentes.md"
MIN_PALAVRAS = 20
_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_TIMESTAMP = re.compile(r"\*\*\[\d+(?:[.,]\d+)?\s*s?\]\*\*")
_PALAVRA = re.compile(r"[A-Za-zÀ-ÿ0-9']+")


class MoldeInvalido(ValueError):
    """O molde nao comprova que saiu de video baixado e transcrito."""


def _celulas(linha: str) -> list[str]:
    return [celula.strip() for celula in linha.strip().strip("|").split("|")]


def _separador(celulas: list[str]) -> bool:
    return bool(celulas) and all(set(celula) <= set("-: ") for celula in celulas)


def _chave(celula: str) -> str:
    return celula.replace("*", "").replace("`", "").strip().casefold()


def _ident(celula: str) -> str:
    """Id visivel da 1a celula (o texto do link, nao a linha toda)."""
    achado = re.match(r"\[([^\]]+)\]", celula.strip())
    return (achado.group(1) if achado else celula).strip()


def _alvo_da_transcricao(celulas: list[str]) -> str | None:
    """Primeiro link .md da linha (o id do video costuma ser a 1a celula)."""
    for celula in celulas:
        for alvo in _LINK.findall(celula):
            if alvo.split("?", 1)[0].casefold().endswith(".md"):
                return alvo
    return None


def _caminho_do_alvo(alvo: str, molde: str, raiz: str | None) -> str:
    if os.path.isabs(alvo):
        return alvo
    if raiz:
        return os.path.join(raiz, os.path.basename(alvo))
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(molde)), alvo))


def _transcricao_valida(caminho: str) -> tuple[bool, str]:
    """(ok, motivo) da transcricao: existe, tem texto e tem marca de tempo."""
    if not os.path.isfile(caminho):
        return False, "transcricao nao existe"
    try:
        with open(caminho, encoding="utf-8") as f:
            texto = f.read()
    except (OSError, UnicodeDecodeError) as exc:
        return False, f"transcricao ilegivel ({type(exc).__name__})"
    if not _TIMESTAMP.search(texto):
        return False, "transcricao sem marcas de tempo do video baixado"
    if len(_PALAVRA.findall(texto)) < MIN_PALAVRAS:
        return False, f"transcricao vazia (menos de {MIN_PALAVRAS} palavras)"
    return True, ""


def conferir(caminho: str, raiz: str | None = None) -> list[str]:
    """Problemas do molde; lista vazia so com transcricao de video baixado.

    Cada linha da tabela por video precisa de um link `.md` para a transcricao
    baixada. Sem nenhuma transcricao valida o molde e recusado (foi montado por
    titulo, nao pelo texto falado).
    """
    problemas: list[str] = []
    try:
        with open(caminho, encoding="utf-8") as f:
            linhas = f.read().splitlines()
    except OSError as exc:
        return [f"molde ilegivel: {type(exc).__name__}: {exc}"]

    cabecalho: list[str] | None = None
    videos = 0
    validas = 0
    for indice, linha in enumerate(linhas):
        if not linha.strip().startswith("|"):
            if cabecalho is not None and videos:
                break
            continue
        celulas = _celulas(linha)
        nomes = [_chave(celula) for celula in celulas]
        if cabecalho is None:
            if "id" in nomes and any(n in nomes for n in ("canal", "views")):
                cabecalho = nomes
            continue
        if _separador(celulas):
            continue
        videos += 1
        ident = _ident(celulas[0]) or f"linha {indice + 1}"
        alvo = _alvo_da_transcricao(celulas)
        if not alvo:
            problemas.append(f"{ident}: sem link de transcricao do video baixado")
            continue
        destino = _caminho_do_alvo(alvo, caminho, raiz)
        ok, motivo = _transcricao_valida(destino)
        if not ok:
            problemas.append(f"{ident}: {motivo} ({destino})")
        else:
            validas += 1

    if cabecalho is None:
        problemas.append(f"{os.path.basename(caminho)}: tabela por video sem "
                         "cabecalho id/canal")
    elif not videos:
        problemas.append(f"{os.path.basename(caminho)}: tabela por video vazia")
    if not validas:
        problemas.append("molde sem transcricao de video baixado: nenhuma linha "
                         "aponta para transcricao valida")
    return problemas


def exigir(caminho: str, raiz: str | None = None) -> None:
    """Como `conferir`, mas levanta `MoldeInvalido` (porta do gerador de molde)."""
    problemas = conferir(caminho, raiz=raiz)
    if problemas:
        raise MoldeInvalido("; ".join(problemas))


def gerar(conteudo: str, destino: str, raiz: str | None = None) -> None:
    """Grava o molde somente depois de validar todas as transcricoes.

    O rascunho fica na mesma pasta para resolver os links relativos como no
    destino. Uma recusa preserva o molde anterior; nenhum video e baixado aqui.
    """
    pasta = os.path.dirname(os.path.abspath(destino))
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=pasta,
                                         suffix=".md", delete=False) as arquivo:
            temporario = arquivo.name
            arquivo.write(conteudo)
        exigir(temporario, raiz=raiz)
        os.replace(temporario, destino)
    finally:
        if temporario and os.path.exists(temporario):
            os.unlink(temporario)
