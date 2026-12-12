"""Registro central de gastos por episodio (JSONL append-only, seguro).

Cada chamada paga que passa por uma etapa do pipeline pode deixar um recibo em
`<pasta do episodio>/gastos.jsonl`, uma linha JSON por POST. O recibo tem
`id` unico por POST, `etapa`, `provedor`, `duracao_s`, `unidades`,
`custo_real_usd`, `custo_estimado_usd`, `custo_desconhecido`, `status`,
`finish_reason` e um `motivo` categorizado. Nunca entram prompt, resposta, URL,
chave, token, caminho nem texto de erro: os campos sao fixos e `motivo` so
aceita categorias conhecidas (`MOTIVOS_VALIDOS`).

A agregacao deduplica pelo `id` (a ultima linha de cada id vence) e a escrita
nao relê o JSONL: uma linha ja gravada nao e repetida.

Interface para as etapas:

    from . import gastos

    with gastos.contexto(pasta, episodio="s01e05"):
        gastos.registrar(
            "imagens", "runware",
            duracao_s=12.3,
            unidades={"imagens": 1},
            custo_real_usd=0.031,
        )
        gastos.registrar_m4("geracao", uso)

    totais = gastos.agregar(pasta)   # tambem aceita `totais(pasta)`

`registrar_*` nunca derruba a geracao: falha de serializacao/escrita vira aviso
no stderr. Sem contexto ativo a chamada e um no-op. Para M4, `rotulo(etapa,
tentativa)` marca a tentativa enquanto `_chamar_m4_api` roda; assim a resposta
(e a falha/truncamento) e gravada antes do parser e do fallback.

Cada POST M4 real ganha um `id` novo (inclusive retomada e nova execucao na
mesma etapa), porque cada chamada e um gasto differente. A atualizacao de
status feita depois do parser reaproveita o mesmo `id` da chamada
(`ultimo_id()`), entao a agregacao continua contando aquele POST uma vez so.
Reprocessar uma linha ja gravada (mesmo `id` e mesmo conteudo) e deduplicado
sem reler o JSONL a cada escrita: as impressoes do arquivo sao carregadas uma
unica vez por contexto.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import math
import os
import re
import sys
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

NOME_ARQUIVO = "gastos.jsonl"
SCHEMA = 1
STATUS_VALIDOS = ("ok", "falha", "truncado")
_FIM_TRUNCADO = frozenset({"length", "max_tokens", "truncated", "incomplete"})
# `motivo` e uma categoria fechada: nunca guardamos texto livre (erro, tsc,
# prompt, resposta, tema ou caminho) no recibo.
MOTIVOS_VALIDOS = frozenset({
    "erro_api", "plano_invalido", "tsx_invalido", "tsc_falhou", "resposta_vazia",
    "truncado", "correcao",
})
_CONTEXTO: contextvars.ContextVar["Contexto | None"] = contextvars.ContextVar(
    "gastos_contexto", default=None,
)
_ROTULO: contextvars.ContextVar[tuple[str, int, str | None]] = contextvars.ContextVar(
    "gastos_rotulo", default=("m4", 1, None),
)
_ULTIMO_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "gastos_ultimo_id", default=None,
)


@dataclass
class Contexto:
    pasta: Path
    episodio: str
    vistos: set[tuple[str, str]] | None = None


@contextlib.contextmanager
def contexto(pasta: str | Path, episodio: str | None = None) -> Iterator[Contexto]:
    """Abre o contexto de gastos do episodio para as etapas.

    Aninhar o mesmo episodio reaproveita o contexto; pasta de outro episodio
    levanta `RuntimeError` para um gasto nunca cair no ledger errado.
    """
    dono = Contexto(Path(pasta), _nome_episodio(episodio or Path(pasta).name))
    atual = _CONTEXTO.get()
    if atual is not None:
        if atual.pasta.resolve() != dono.pasta.resolve():
            raise RuntimeError("Outro episodio nao pode reutilizar o contexto de gastos")
        yield atual
        return
    _ULTIMO_ID.set(None)
    token = _CONTEXTO.set(dono)
    try:
        yield dono
    finally:
        _CONTEXTO.reset(token)
        _ULTIMO_ID.set(None)


def contexto_atual() -> Contexto | None:
    return _CONTEXTO.get()


@contextlib.contextmanager
def rotulo(etapa: str, tentativa: int = 1, chave: str | None = None) -> Iterator[None]:
    """Marca a etapa/tentativa corrente para o registro automatico do M4."""
    token = _ROTULO.set((str(etapa), _tentativa(tentativa), chave))
    try:
        yield
    finally:
        _ROTULO.reset(token)


def rotulo_atual() -> tuple[str, int, str | None]:
    return _ROTULO.get()


def ultimo_id() -> str | None:
    """Id do ultimo recibo gravado no contexto; o parser usa para atualizar o mesmo POST."""
    return _ULTIMO_ID.get()


def novo_id() -> str:
    """Id unico de um POST real (cada chamada paga conta separado)."""
    return uuid.uuid4().hex[:20]


def caminho(pasta: str | Path) -> Path:
    return Path(pasta) / NOME_ARQUIVO


def id_estavel(
    episodio: str, etapa: str, tentativa: int = 1, chave: str | None = None,
) -> str:
    """Id deterministico da tentativa; o mesmo episodio/etapa/tentativa coincide."""
    base = json.dumps(
        [_nome_episodio(episodio), str(etapa), _tentativa(tentativa), chave],
        ensure_ascii=False, separators=(",", ":"),
    )
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:20]


def registrar(
    etapa: str,
    provedor: str,
    *,
    modelo: str | None = None,
    tentativa: int = 1,
    chave: str | None = None,
    recibo_id: str | None = None,
    duracao_s: float | int | None = None,
    unidades: Mapping[str, Any] | None = None,
    custo_real_usd: float | int | None = None,
    custo_estimado_usd: float | int | None = None,
    custo_desconhecido: bool | None = None,
    status: str = "ok",
    finish_reason: str | None = None,
    motivo: str | None = None,
) -> dict[str, Any] | None:
    """Acrescenta um recibo da tentativa; sem contexto ativo nao grava nada.

    `recibo_id` explicito serve para atualizar um POST ja gravado; sem ele o id
    e deterministico (episodio/etapa/tentativa/chave) para o registro generico.
    """
    ctx = _CONTEXTO.get()
    if ctx is None:
        return None
    real = _numero(custo_real_usd)
    estimado = _numero(custo_estimado_usd)
    desconhecido = (
        bool(custo_desconhecido) if custo_desconhecido is not None
        else real is None and estimado is None
    )
    fim = _texto(finish_reason, 80)
    situacao = _status(status, fim)
    identificador = _texto(recibo_id, 80) or id_estavel(
        ctx.episodio, etapa, tentativa, chave,
    )
    recibo = {
        "schema": SCHEMA,
        "id": identificador,
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "episodio": ctx.episodio,
        "etapa": _texto(etapa, 80) or "desconhecida",
        "tentativa": _tentativa(tentativa),
        "provedor": _texto(provedor, 80) or "desconhecido",
        "modelo": _texto(modelo, 120),
        "duracao_s": _numero(duracao_s),
        "unidades": _unidades(unidades),
        "custo_real_usd": real,
        "custo_estimado_usd": estimado,
        "custo_desconhecido": desconhecido,
        "status": situacao,
        "finish_reason": fim,
        "motivo": _categoria_motivo(motivo),
    }
    _ULTIMO_ID.set(identificador)
    _gravar(ctx, recibo)
    return recibo


def registrar_m4(
    etapa: str,
    uso: Mapping[str, Any] | None,
    *,
    tentativa: int = 1,
    chave: str | None = None,
    recibo_id: str | None = None,
    status: str | None = None,
    motivo: str | None = None,
) -> dict[str, Any] | None:
    """Recibo do uso devolvido por `_chamar_m4_api` (tokens, duracao, custo).

    Cada POST real recebe um `id` novo por padrao; o parser que atualiza o
    status passa o `recibo_id` da chamada (`ultimo_id()`), mantendo um unico
    recibo agregado por POST.
    """
    uso = uso if isinstance(uso, Mapping) else {}
    fim = uso.get("finish_reason")
    if status is None:
        status = "truncado" if _fim_truncado(fim) else "ok"
    unidades: dict[str, Any] = {}
    for nome in ("prompt_tokens", "completion_tokens"):
        valor = _inteiro(uso.get(nome))
        if valor is not None:
            unidades[nome] = valor
    total = _inteiro(uso.get("total_tokens"))
    if total is None and unidades:
        total = sum(unidades.values())
    if total is not None:
        unidades["total_tokens"] = total
    return registrar(
        etapa, "minimax",
        modelo=uso.get("model") if isinstance(uso.get("model"), str) else None,
        tentativa=tentativa,
        chave=chave,
        recibo_id=_texto(recibo_id, 80) or novo_id(),
        duracao_s=uso.get("elapsed_sec"),
        unidades=unidades,
        custo_estimado_usd=uso.get("estimated_cost_usd"),
        status=status,
        finish_reason=fim if isinstance(fim, str) else None,
        motivo=motivo,
    )


def registrar_m4_falha(
    etapa: str,
    erro: BaseException | str,
    *,
    tentativa: int = 1,
    chave: str | None = None,
    recibo_id: str | None = None,
    duracao_s: float | int | None = None,
    motivo: str = "erro_api",
) -> dict[str, Any] | None:
    """Recibo de falha da chamada M4 (custo desconhecido, motivo categorizado).

    O texto do erro nunca e gravado: `motivo` e uma categoria fixa.
    """
    return registrar(
        etapa, "minimax", tentativa=tentativa, chave=chave,
        recibo_id=_texto(recibo_id, 80) or novo_id(),
        duracao_s=duracao_s, status="falha", motivo=motivo,
        custo_desconhecido=True,
    )


def recibos(pasta: str | Path) -> list[dict[str, Any]]:
    """Recibos validos deduplicados pelo `id` (a ultima linha de cada id vence)."""
    unicos: dict[str, dict[str, Any]] = {}
    for item in _ler(pasta):
        unicos[item["id"]] = item
    return list(unicos.values())


def existe(pasta: str | Path) -> bool:
    return bool(_ler(pasta))


def agregar(pasta: str | Path) -> dict[str, Any]:
    """Totais do episodio deduplicados por `id`, sem somar a mesma tentativa 2x."""
    total: dict[str, Any] = {
        "tentativas": 0,
        "real_usd": 0.0,
        "estimado_usd": 0.0,
        "desconhecido": 0,
        "unidades": {},
        "por_etapa": {},
        "por_provedor": {},
    }
    for recibo in recibos(pasta):
        real = _numero(recibo.get("custo_real_usd"))
        estimado = _numero(recibo.get("custo_estimado_usd"))
        desconhecido = bool(recibo.get("custo_desconhecido")) or (
            real is None and estimado is None
        )
        total["tentativas"] += 1
        if real is not None:
            total["real_usd"] += real
        if estimado is not None:
            total["estimado_usd"] += estimado
        if desconhecido:
            total["desconhecido"] += 1
        for grupo, campo in (("por_etapa", "etapa"), ("por_provedor", "provedor")):
            nome = str(recibo.get(campo) or "desconhecido")
            parcial = total[grupo].setdefault(nome, _parcial())
            _acumular(parcial, real, estimado, desconhecido)
        for nome, valor in (recibo.get("unidades") or {}).items():
            numero = _numero(valor)
            if numero is not None:
                total["unidades"][nome] = total["unidades"].get(nome, 0) + numero
    for grupo in ("por_etapa", "por_provedor"):
        for parcial in total[grupo].values():
            parcial["real_usd"] = round(parcial["real_usd"], 5)
            parcial["estimado_usd"] = round(parcial["estimado_usd"], 5)
    total["real_usd"] = round(total["real_usd"], 5)
    total["estimado_usd"] = round(total["estimado_usd"], 5)
    return total


def totais(pasta: str | Path) -> dict[str, Any]:
    return agregar(pasta)


def _parcial() -> dict[str, Any]:
    return {
        "tentativas": 0,
        "real_usd": 0.0,
        "estimado_usd": 0.0,
        "desconhecido": 0,
    }


def _acumular(
    parcial: dict[str, Any],
    real: float | None,
    estimado: float | None,
    desconhecido: bool,
) -> None:
    parcial["tentativas"] += 1
    if real is not None:
        parcial["real_usd"] += real
    if estimado is not None:
        parcial["estimado_usd"] += estimado
    if desconhecido:
        parcial["desconhecido"] += 1


def _ler(pasta: str | Path) -> list[dict[str, Any]]:
    alvo = caminho(pasta)
    if not alvo.is_file():
        return []
    itens: list[dict[str, Any]] = []
    try:
        with alvo.open(encoding="utf-8") as arquivo:
            for linha in arquivo:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    item = json.loads(linha)
                except (ValueError, TypeError):
                    continue
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    itens.append(item)
    except OSError:
        return []
    return itens


def _gravar(ctx: Contexto, recibo: dict[str, Any]) -> None:
    """Append atomico por linha; medir o gasto nunca derruba a geracao.

    As impressoes do arquivo sao carregadas uma vez por contexto, entao cada
    escrita e O(1) em vez de reler o JSONL inteiro (evita custo quadratico).
    """
    alvo = caminho(ctx.pasta)
    try:
        linha = json.dumps(recibo, ensure_ascii=False, separators=(",", ":")) + "\n"
        dados = linha.encode("utf-8")
    except Exception as erro:  # noqa: BLE001 - registro nao pode quebrar a etapa
        _avisar(alvo, erro)
        return
    try:
        vistos = ctx.vistos
        if vistos is None:
            vistos = ctx.vistos = _impressoes(ctx.pasta)
        marca = (str(recibo.get("id")), _impressao(recibo))
        if marca in vistos:
            return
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
        vistos.add(marca)
    except Exception as erro:  # noqa: BLE001 - registro nao pode quebrar a etapa
        _avisar(alvo, erro)


def _impressao(recibo: Mapping[str, Any]) -> str:
    """Conteudo do recibo sem `ts`: reprocessar a mesma linha nao cresce o arquivo."""
    limpo = {campo: valor for campo, valor in recibo.items() if campo != "ts"}
    return json.dumps(limpo, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _impressoes(pasta: str | Path) -> set[tuple[str, str]]:
    return {
        (str(item.get("id")), _impressao(item))
        for item in _ler(pasta)
    }


def _avisar(alvo: Path, erro: Exception) -> None:
    try:
        from .utils import redigir

        print(redigir(f"gastos: aviso, sem registro em {alvo} "
                      f"({type(erro).__name__})"), file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 - falha de log nunca derruba a geracao
        pass


def _nome_episodio(valor: str) -> str:
    nome = os.path.basename(str(valor or "").strip()) or "episodio"
    return re.sub(r"[^A-Za-z0-9._-]+", "-", nome)[:120].strip("-") or "episodio"


def _texto(valor: Any, limite: int) -> str | None:
    if valor is None:
        return None
    texto = " ".join(str(valor).split())
    return texto[:limite] or None


def _categoria_motivo(valor: Any) -> str | None:
    """So categorias conhecidas entram no recibo; texto livre (erro/tsc/prompt) fica fora."""
    if valor is None:
        return None
    texto = str(valor).strip().lower()
    return texto if texto in MOTIVOS_VALIDOS else None


def _numero(valor: Any) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    if not math.isfinite(numero) or numero < 0:
        return None
    return numero


def _inteiro(valor: Any) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int):
        return None
    return valor if valor >= 0 else None


def _tentativa(valor: Any) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        return 1
    return valor


def _status(valor: str, finish_reason: str | None) -> str:
    # Truncamento do provedor vence ate uma atualizacao do parser: o POST foi
    # pago e cortado, mesmo que o parser depois reclame da resposta.
    if _fim_truncado(finish_reason):
        return "truncado"
    normal = str(valor or "").strip().lower()
    if normal not in STATUS_VALIDOS:
        return "falha"
    return normal


def _fim_truncado(valor: Any) -> bool:
    return str(valor or "").strip().lower() in _FIM_TRUNCADO


def _unidades(valores: Mapping[str, Any] | None) -> dict[str, int | float]:
    if not isinstance(valores, Mapping):
        return {}
    saida: dict[str, int | float] = {}
    for nome, valor in valores.items():
        chave = _texto(nome, 40)
        numero = _numero(valor)
        if chave and numero is not None:
            saida[chave] = int(numero) if numero.is_integer() else numero
    return saida
