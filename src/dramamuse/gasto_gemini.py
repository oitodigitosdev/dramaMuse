"""Uso de tokens de cada resposta HTTP 2xx do Gemini, uma linha JSON por chamada.

O roteiro, a cultura do viral e a descricao das imagens passam por
`llm._chamar_gemini`; cada resposta medida (mesmo com conteudo invalido) vira uma linha em
`$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl` (sem a variavel, `out/` do cwd) com
horario UTC, modelo, effort e os contadores de `usageMetadata`. Sem chave,
prompt ou texto. Falha de serializacao ou de escrita vira aviso no stderr:
medir o gasto nunca derruba a geracao.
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
    """Acrescenta a linha em modo append; medir o gasto nunca levanta.

    Falha de serializacao, encode ou escrita vira aviso redigido no stderr. A
    linha e gravada em laco porque `os.write` pode aceitar menos bytes que o
    pedido.
    """
    alvo = caminho()
    try:
        linha = json.dumps(registro(modelo, effort, usage), ensure_ascii=False) + "\n"
        dados = linha.encode("utf-8")
    except Exception as erro:
        _avisar(alvo, erro)
        return
    try:
        alvo.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(alvo, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            while dados:
                escritos = os.write(fd, dados)
                if not escritos:
                    raise OSError("os.write nao gravou nenhum byte")
                dados = dados[escritos:]
        finally:
            os.close(fd)
    except Exception as erro:
        _avisar(alvo, erro)


def _avisar(alvo: Path, erro: Exception) -> None:
    from .utils import redigir

    print(redigir(f"gasto-gemini: aviso, sem registro em {alvo} "
                  f"({type(erro).__name__})"), file=sys.stderr, flush=True)
