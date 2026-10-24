"""Os tres juizes do roteiro e a reescrita guiada, num lugar so.

Codigo compartilhado entre dois consumidores que fazem a mesma pergunta ("este
roteiro do episodio passa?"):

- `scripts/julgar_temporada.py`, que julga o lote E16-E30 de uma vez e escreve a
  tabela para o Jarvis revisar;
- `dramamuse.auto_proximo`, que no job escolhe um episodio nao-produzido e so o
  marca `proximo` quando ele passa.

Nada aqui publica, gera imagem, fala TTS ou escreve em pasta lida: julgar e
reescrever. O render e passo separado do pipeline.

Um PASS exige os tres juizes: determinista (`juizes.julgar_episodio`), ligacao
com o capitulo anterior (`juizes.julgar_ligacao`) e o juiz LLM
(`juizes_llm.julgar_episodio`). Falha de chamada do LLM nao derruba o processo:
vira `erro` com o tipo da excecao (nunca o corpo, que pode carregar chave).
"""
from __future__ import annotations

import copy
import json
import os
import re
from typing import Callable

from . import fabrica, fabrica_roteiros, juizes, juizes_llm

# O mesmo teto de problemas que vai para o prompt de reescrita.
MAX_PROBLEMAS_NO_PROMPT = 20
# Assinatura de `completar` (o `llm.completar` real ou o falso dos testes).
Completar = Callable[[list[dict]], str]


def id_de(numero: int) -> str:
    return f"s01e{int(numero):02d}"


# --- leitura (nunca escreve nas pastas lidas) ---------------------------------

def ler_texto(caminho: str) -> str | None:
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def json_do_arquivo(caminho: str) -> dict | None:
    """Roteiro JSON do arquivo, com cenas faladas; qualquer outra coisa e None."""
    texto = ler_texto(caminho)
    if texto is None:
        return None
    try:
        dado = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(dado, dict):
        return None
    cenas = dado.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        return None
    if not all(isinstance(c, dict) and str(c.get("fala") or "").strip()
               for c in cenas):
        return None
    return dado


def arquivo_do_episodio(n: int, pastas: list[str]) -> tuple[dict | None, str | None, str | None]:
    """(roteiro, caminho, tipo) do primeiro arquivo que render; JSON antes do md."""
    nome_json = f"{id_de(n)}.json"
    for pasta in pastas:
        for relativo in (nome_json, os.path.join("roteiros", nome_json)):
            caminho = os.path.join(pasta, relativo)
            if not os.path.isfile(caminho):
                continue
            dado = json_do_arquivo(caminho)
            if dado is not None:
                return dado, caminho, "JSON"
    nome_md = f"{id_de(n)}.md"
    for pasta in pastas:
        caminho = os.path.join(pasta, nome_md)
        if not os.path.isfile(caminho):
            continue
        texto = ler_texto(caminho)
        if texto is None:
            continue
        dado = fabrica.roteiro_dos_gates(texto)
        if dado is not None:
            return dado, caminho, "secao Roteiro dos gates"
    return None, None, None


def completar_escolhas(roteiro: dict, n: int, ficha: dict) -> bool:
    """Completa `escolhas_criativas` da fabrica so se o texto for o mesmo.

    Artefatos anteriores a esta leva nao declaram as escolhas; quando o roteiro
    carregado e literalmente o autorado (falas e campos do episodio iguais), o
    dict da fabrica descreve aquele texto e pode ser usado. Nenhuma fala muda.
    """
    atual = roteiro.get("escolhas_criativas")
    if isinstance(atual, dict) and atual:
        return False
    try:
        autorado = fabrica_roteiros.roteiro(n, ficha)
    except (KeyError, TypeError, ValueError):
        return False
    campos = ("id", "episodio", "titulo", "criatura", "estrutura", "local",
              "reviravolta", "loop_fim_inicio", "abre_do_anterior",
              "fio_que_avanca", "gancho_proximo")
    if juizes._narracao(autorado) != juizes._narracao(roteiro):
        return False
    if any(autorado.get(c) != roteiro.get(c) for c in campos):
        return False
    escolhas = autorado.get("escolhas_criativas")
    if not isinstance(escolhas, dict) or not escolhas:
        return False
    roteiro["escolhas_criativas"] = copy.deepcopy(escolhas)
    return True


def ultimas_frases(texto: str, quantas: int = 2) -> str:
    """Ultimas `quantas` frases do texto (o gancho falado do fim do episodio)."""
    frases = [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(texto or ""))
              if s.strip()]
    return " ".join(frases[-quantas:]) if frases else ""


# --- juizes -------------------------------------------------------------------

def erro(exc: BaseException) -> dict:
    """Resultado de juiz que estourou: so o tipo, nunca o corpo (pode ter chave)."""
    nome = type(exc).__name__
    return {"ok": False, "notas": [], "problemas": [f"erro de chamada: {nome}"],
            "erro": nome}


def combinar(*juizos: dict) -> dict:
    notas: list[dict] = []
    problemas: list[str] = []
    for juizo in juizos:
        notas.extend(juizo.get("notas") or [])
        problemas.extend(juizo.get("problemas") or [])
    return {"ok": all(bool(j.get("ok")) for j in juizos),
            "notas": notas, "problemas": problemas}


def julgar(roteiro: dict, anterior_texto: str, anterior_roteiro: dict | None,
           seguinte: dict | None, aceitos: list[dict], ficha: dict,
           numero: int, *, completar: Completar | None = None,
           ) -> tuple[dict, dict, dict]:
    """Os tres juizes do episodio; excecao vira resultado com o tipo do erro."""
    try:
        det = juizes.julgar_episodio(roteiro, anterior_texto, ficha)
    except Exception as exc:  # deterministico nao deve estourar; nao derruba o lote
        det = erro(exc)
    try:
        ligacao = juizes.julgar_ligacao(anterior_roteiro, roteiro)
    except Exception as exc:
        ligacao = erro(exc)
    if numero == 16 and isinstance(seguinte, dict):
        # E15 -> E16 (backward) e E16 -> E17 (forward): o E16 fecha o elo dos dois.
        try:
            ligacao = combinar(ligacao, juizes.julgar_ligacao(roteiro, seguinte))
        except Exception as exc:
            ligacao = combinar(ligacao, erro(exc))
    anterior_llm = (anterior_roteiro if numero > 16
                    and isinstance(anterior_roteiro, dict) else anterior_texto)
    try:
        llm = juizes_llm.julgar_episodio(
            roteiro, anterior=anterior_llm, seguinte=seguinte,
            anteriores=list(aceitos[-5:]) or None, completar=completar)
    except Exception as exc:
        llm = erro(exc)
    return det, ligacao, llm


def passa(det: dict, ligacao: dict, llm: dict) -> bool:
    return bool(det.get("ok") and ligacao.get("ok") and llm.get("ok"))


def problemas_para_prompt(det: dict, ligacao: dict, llm: dict) -> list[str]:
    vistos: list[str] = []
    for juizo in (det, ligacao, llm):
        for problema in juizo.get("problemas") or []:
            texto = str(problema)
            if texto not in vistos:
                vistos.append(texto)
    return vistos[:MAX_PROBLEMAS_NO_PROMPT]


def reescrever(roteiro: dict, problemas: list[str], *,
               completar: Completar | None = None) -> tuple[dict, str | None]:
    """Reescrita guiada; devolve (roteiro, tipo do erro ou None)."""
    try:
        novo = juizes_llm.reescrever_guiado(roteiro, problemas, completar=completar)
    except Exception as exc:
        return roteiro, type(exc).__name__
    if not isinstance(novo, dict) or not novo.get("cenas"):
        return roteiro, "resposta vazia"
    for campo in ("id", "episodio"):
        if roteiro.get(campo) is not None and novo.get(campo) != roteiro.get(campo):
            novo[campo] = roteiro[campo]  # metadado do episodio nao muda na reescrita
    return novo, None


def aprovar(roteiro: dict, *, anterior_texto: str,
            anterior_roteiro: dict | None, seguinte: dict | None,
            aceitos: list[dict], ficha: dict, numero: int,
            max_reescritas: int = 0, completar: Completar | None = None,
            aviso: Callable[[int, int], None] | None = None) -> dict:
    """Julga e, se reprovar, reescreve ate `max_reescritas` vezes.

    Devolve o roteiro final (o original quando nada passou), os tres juizos, a
    contagem de reescritas e o tipo do erro de chamada, se houve. Erro de LLM
    para o loop na hora: repetir a chamada que estourou nao melhora o texto.
    """
    det, ligacao, llm = julgar(roteiro, anterior_texto, anterior_roteiro,
                               seguinte, aceitos, ficha, numero,
                               completar=completar)
    regens = 0
    falha = llm.get("erro")
    limite = max(0, int(max_reescritas))
    while not passa(det, ligacao, llm) and regens < limite:
        if llm.get("erro"):
            break  # erro de chamada: registra o tipo e para
        problemas = problemas_para_prompt(det, ligacao, llm)
        regens += 1
        if aviso is not None:
            aviso(regens, limite)
        roteiro, falha = reescrever(roteiro, problemas, completar=completar)
        if falha:
            break
        det, ligacao, llm = julgar(roteiro, anterior_texto, anterior_roteiro,
                                   seguinte, aceitos, ficha, numero,
                                   completar=completar)
        falha = llm.get("erro")
    return {"roteiro": roteiro, "det": det, "ligacao": ligacao, "llm": llm,
            "regens": regens, "pass": passa(det, ligacao, llm), "erro": falha}
