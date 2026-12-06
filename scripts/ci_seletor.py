#!/usr/bin/env python3
"""Escolhe os runners da CI offline: rápido, partes slow e minutos hospedados.

Roda no runner da VPS (job `escolhe`). A lógica de decisão é pura e testável
sem rede; a leitura da API do GitHub fica nas funções `contar_filas` e
`ler_minutos_hospedados`, que recebem um `get` injetável.

Imprime no `GITHUB_OUTPUT`:
- `rapido`: JSON do `runs-on` do job de estática + regressões rápidas;
- `matriz`: JSON `{"include":[{"parte":"I/N","runner":<runs-on>}...]}`.
"""
from __future__ import annotations

import json
import math
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

STATUS_ATIVOS = ("in_progress", "queued", "waiting", "pending")
ROTULO_INSTABOX = "instabox-medium"
ROTULO_PC = "pc"
ROTULO_HOSPEDADO = "ubuntu-24.04"
PC_HOST = ("100.90.133.1", 8765)
MAX_RUNS = 50
TIMEOUT_S = 10
PRAZO_TOTAL_S = 30
MARGEM_TIMEOUT_MINUTOS = 60
MAX_PARTES_PADRAO = 4
HOSPEDADO_MAX_PADRAO = 4
HOSPEDADO_MINUTOS_PADRAO = 1500
FALLBACK = "instabox-medium"


# --- lógica pura -----------------------------------------------------------


def arredondar_minutos(segundos: float) -> int:
    """O GitHub cobra por minuto iniciado."""
    return max(0, math.ceil(float(segundos) / 60.0))


def minutos_do_job(job: dict) -> int:
    """Duração cobrada do job (0 quando faltam os carimbos de tempo)."""
    try:
        inicio = datetime.fromisoformat(str(job["started_at"]).replace("Z", "+00:00"))
        fim = datetime.fromisoformat(str(job["completed_at"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return 0
    return arredondar_minutos((fim - inicio).total_seconds())


Runner = str | list[str]


def decidir(
    instabox_livre: bool,
    pc_livre: bool,
    hospedado_vagas: int,
    max_partes: int,
) -> tuple[Runner, list[Runner]]:
    """(runs-on do rápido, runners de cada parte slow) segundo o pool livre.

    O rápido ocupa uma vaga própria na ordem Instabox, PC, hospedado. As partes
    slow nunca usam o PC: usam o Instabox (se livre e fora do rápido) e os
    runners hospedados restantes. Se não sobrar vaga para o slow, há 1 parte no
    mesmo runner do rápido; quando esse runner é o PC, a parte vai para o
    Instabox (o PC é alvo ruim para os renders lentos).
    """
    vagas: list[Runner] = []
    if instabox_livre:
        vagas.append(ROTULO_INSTABOX)
    if pc_livre:
        vagas.append([ROTULO_PC])
    hospedado = max(0, int(hospedado_vagas))
    vagas.extend([ROTULO_HOSPEDADO] * hospedado)
    if not vagas:
        return FALLBACK, [FALLBACK]
    rapido = vagas[0]
    restantes: list[Runner] = []
    if instabox_livre and rapido != ROTULO_INSTABOX:
        restantes.append(ROTULO_INSTABOX)
    restantes.extend(
        [ROTULO_HOSPEDADO] * (hospedado - (1 if rapido == ROTULO_HOSPEDADO else 0))
    )
    if not restantes:
        parte: Runner = FALLBACK if rapido == [ROTULO_PC] else rapido
        return rapido, [parte]
    partes = min(len(restantes), max(1, int(max_partes)))
    return rapido, restantes[:partes]


def montar_matriz(runners: list[Runner]) -> dict:
    total = len(runners)
    return {"include": [
        {"parte": f"{i + 1}/{total}", "runner": runner}
        for i, runner in enumerate(runners)
    ]}


# --- leitura da API --------------------------------------------------------


def _get_json(url: str, headers: dict[str, str], prazo: float, timeout: int = TIMEOUT_S):
    restante = prazo - time.monotonic()
    if restante <= 0:
        raise TimeoutError("prazo total do seletor esgotado")
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=min(timeout, restante)) as resp:
        return json.load(resp)


def _cabecalhos(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def ids_mais_antigos(get, api: str, repo: str, headers: dict, atual: int, prazo: float) -> list[int]:
    url_base = f"{api}/repos/{repo}/actions/workflows/offline.yml/runs"
    ids: set[int] = set()
    for status in STATUS_ATIVOS:
        data = get(f"{url_base}?status={status}&per_page=50", headers, prazo)
        runs = data.get("workflow_runs") if isinstance(data, dict) else None
        if not isinstance(runs, list):
            raise ValueError(f"resposta inesperada da API para status={status}")
        for run in runs:
            if not isinstance(run, dict) or "id" not in run:
                raise ValueError(f"item sem id para status={status}")
            rid = int(run["id"])
            if rid < atual:
                ids.add(rid)
    return sorted(ids)[:MAX_RUNS]


def contar_filas(get, api: str, repo: str, headers: dict, atual: int, prazo: float) -> tuple[int, int]:
    """Jobs ativos por rótulo, em todos os jobs do workflow (não só `offline`)."""
    instabox = pc = 0
    for rid in ids_mais_antigos(get, api, repo, headers, atual, prazo):
        data = get(
            f"{api}/repos/{repo}/actions/runs/{rid}/jobs?filter=latest&per_page=50",
            headers,
            prazo,
        )
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise ValueError(f"resposta inesperada da API para run {rid}")
        for job in jobs:
            if not isinstance(job, dict):
                raise ValueError(f"item de job inesperado na run {rid}")
            if job.get("status") not in STATUS_ATIVOS:
                continue
            labels = job.get("labels")
            if not isinstance(labels, list):
                raise ValueError(f"job sem labels na run {rid}")
            labels = [str(label) for label in labels]
            if ROTULO_INSTABOX in labels:
                instabox += 1
            if ROTULO_PC in labels:
                pc += 1
    return instabox, pc


def _carregar_cache(caminho: Path) -> dict[str, int]:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {
        str(k): int(v)
        for k, v in dados.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }


def _salvar_cache(caminho: Path, cache: dict[str, int]) -> None:
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = caminho.with_suffix(caminho.suffix + ".tmp")
        temporario.write_text(json.dumps(cache, sort_keys=True), encoding="utf-8")
        temporario.replace(caminho)
    except OSError:
        pass


def caminho_cache(agora: datetime, base: Path | None = None) -> Path:
    raiz = base or Path(os.environ.get("CI_CACHE_DIR", "~/.cache/dramamuse-ci")).expanduser()
    return raiz / f"hospedado-{agora:%Y-%m}.json"


def ler_minutos_hospedados(
    get,
    api: str,
    repo: str,
    headers: dict,
    agora: datetime,
    prazo: float,
    cache: Path,
) -> tuple[int, bool]:
    """(minutos hospedados no mês, leitura parcial por prazo)."""
    soma = _carregar_cache(cache)
    total = sum(soma.values())
    parcial = False
    inicio = datetime(agora.year, agora.month, 1, tzinfo=timezone.utc)
    pagina = 1
    try:
        while True:
            url = (
                f"{api}/repos/{repo}/actions/workflows/offline.yml/runs"
                f"?status=completed&per_page=100&page={pagina}"
                f"&created=>={inicio:%Y-%m-%d}"
            )
            data = get(url, headers, prazo)
            runs = data.get("workflow_runs") if isinstance(data, dict) else None
            if not isinstance(runs, list):
                raise ValueError("resposta inesperada da API para runs concluídas")
            for run in runs:
                if not isinstance(run, dict) or "id" not in run:
                    raise ValueError("run concluída sem id")
                rid = str(int(run["id"]))
                if rid in soma:
                    continue
                jobs_data = get(
                    f"{api}/repos/{repo}/actions/runs/{rid}/jobs?filter=latest&per_page=100",
                    headers,
                    prazo,
                )
                jobs = jobs_data.get("jobs") if isinstance(jobs_data, dict) else None
                if not isinstance(jobs, list):
                    raise ValueError(f"resposta inesperada da API para run {rid}")
                minutos = 0
                for job in jobs:
                    if not isinstance(job, dict) or job.get("status") != "completed":
                        continue
                    labels = job.get("labels")
                    if not isinstance(labels, list):
                        raise ValueError(f"job sem labels na run {rid}")
                    if ROTULO_HOSPEDADO not in [str(label) for label in labels]:
                        continue
                    minutos += minutos_do_job(job)
                soma[rid] = minutos
                total += minutos
                _salvar_cache(cache, soma)
            if len(runs) < 100:
                break
            pagina += 1
    except TimeoutError:
        parcial = True
    _salvar_cache(cache, soma)
    if parcial:
        total += MARGEM_TIMEOUT_MINUTOS
    return total, parcial


# --- execução --------------------------------------------------------------


def _inteiro_env(nome: str, padrao: int) -> int:
    try:
        return int(os.environ.get(nome) or padrao)
    except ValueError:
        return padrao


def pc_ligado(host=PC_HOST) -> bool:
    try:
        with socket.create_connection(host, timeout=3):
            return True
    except OSError:
        return False


def escrever_saidas(rapido: Runner, runners: list[Runner]) -> None:
    linhas = {
        "rapido": json.dumps(rapido),
        "matriz": json.dumps(montar_matriz(runners), separators=(",", ":")),
    }
    destino = os.environ.get("GITHUB_OUTPUT")
    if not destino:
        for chave, valor in linhas.items():
            print(f"{chave}={valor}")
        return
    with open(destino, "a", encoding="utf-8") as out:
        for chave, valor in linhas.items():
            out.write(f"{chave}={valor}\n")


def main(argv: list[str] | None = None) -> int:
    instabox = pc = 0
    minutos = 0
    teto = _inteiro_env("CI_HOSPEDADO_MINUTOS_MES", HOSPEDADO_MINUTOS_PADRAO)
    vagas_hospedado = 0
    max_hospedado = _inteiro_env("CI_HOSPEDADO_MAX_PARALELO", HOSPEDADO_MAX_PADRAO)
    max_partes = _inteiro_env("CI_SLOW_PARTES", MAX_PARTES_PADRAO)
    pc_on = False
    parcial = False
    erro = None
    agora = datetime.now(timezone.utc)
    rapido: Runner = FALLBACK
    runners: list[Runner] = [FALLBACK]
    try:
        atual = int(os.environ["GITHUB_RUN_ID"])
        api = os.environ["GITHUB_API_URL"].rstrip("/")
        repo = os.environ["GITHUB_REPOSITORY"]
        headers = _cabecalhos(os.environ["GITHUB_TOKEN"])
        prazo = time.monotonic() + PRAZO_TOTAL_S
        instabox, pc = contar_filas(_get_json, api, repo, headers, atual, prazo)
        pc_on = pc_ligado()
        minutos, parcial = ler_minutos_hospedados(
            _get_json, api, repo, headers, agora, prazo, caminho_cache(agora))
        vagas_hospedado = max(0, max_hospedado) if minutos < teto else 0
        rapido, runners = decidir(instabox == 0, pc_on and pc == 0, vagas_hospedado, max_partes)
    except urllib.error.HTTPError as exc:
        erro = f"HTTPError {exc.code}"
    except Exception as exc:  # noqa: BLE001 - qualquer falha usa o fallback de hoje
        erro = type(exc).__name__
    if erro:
        rapido, runners = FALLBACK, [FALLBACK]
        print(f"falha ao escolher runners ({erro}); fallback para {FALLBACK}", file=sys.stderr)
    print(
        f"fila instabox={instabox}; fila pc={pc}; pc ligado={'sim' if pc_on else 'nao'}; "
        f"hospedado minutos mes={minutos}{' (parcial)' if parcial else ''} teto={teto}; "
        f"vagas hospedado={vagas_hospedado}/{max_hospedado}; "
        f"partes={len(runners)} (limite {max_partes}); rapido={rapido}; runners={runners}"
    )
    escrever_saidas(rapido, runners)
    return 0


if __name__ == "__main__":
    sys.exit(main())
