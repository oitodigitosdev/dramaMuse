"""Uso de tokens de cada resposta valida do Gemini, uma linha JSON por chamada.

O roteiro, a cultura do viral e a descricao das imagens passam por
`llm._chamar_gemini`; cada resposta valida vira uma linha em
`$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl` (sem a variavel, `out/` do cwd) com
horario UTC, modelo, effort e os contadores de `usageMetadata`. Sem chave,
prompt ou texto. Falha de escrita vira aviso no stderr: medir o gasto nunca
derruba a geracao.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

NOME_ARQUIVO = "gasto-gemini.jsonl"
CONTADORES = ("promptTokenCount", "cachedContentTokenCount",
              "candidatesTokenCount", "thoughtsTokenCount", "totalTokenCount")


def caminho() -> Path:
    """`DRAMAMUSE_DADOS/out/gasto-gemini.jsonl`, ou `out/` relativo ao cwd."""
    raiz = os.environ.get("DRAMAMUSE_DADOS", "").strip() or "."
    return Path(raiz) / "out" / NOME_ARQUIVO


def contadores(usage) -> dict[str, int]:
    """Contadores do `usageMetadata`; ausente, nulo ou nao inteiro vale 0."""
    usage = usage if isinstance(usage, dict) else {}

    def inteiro(nome: str) -> int:
        valor = usage.get(nome)
        return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0

    return {nome: inteiro(nome) for nome in CONTADORES}


def registro(modelo: str, effort: str, usage) -> dict:
    """Linha do jsonl: horario UTC ISO, modelo, effort e o uso medido."""
    return {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "modelo": modelo,
        "effort": effort,
        **contadores(usage),
    }


def registrar(modelo: str, effort: str, usage) -> None:
    """Acrescenta a linha com um unico `write` em modo append; nunca levanta."""
    alvo = caminho()
    linha = (json.dumps(registro(modelo, effort, usage), ensure_ascii=False) + "\n")
    try:
        alvo.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(alvo, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, linha.encode("utf-8"))
        finally:
            os.close(fd)
    except OSError as erro:
        from .utils import redigir

        print(redigir(f"gasto-gemini: aviso, sem registro em {alvo} "
                      f"({type(erro).__name__})"), file=sys.stderr, flush=True)
