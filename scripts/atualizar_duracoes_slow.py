#!/usr/bin/env python3
"""Reescreve `tests/duracoes_slow.json` a partir de um junit xml da CI.

Uso: `python3 scripts/atualizar_duracoes_slow.py junit-slow-1.xml [mais xml...]`
ou `--destino tests/duracoes_slow.json` para escolher o arquivo. Cada testcase
vira `{"tests/arquivo.py::teste": segundos}`; tempos repetidos (parametrização
ou shards repetidos) são somados. Nodeid medido nos junit recebe o tempo medido;
nodeid que já estava no json e não foi medido nesta execução recebe a mediana
dos medidos, para não misturar a semente estimada com os tempos reais. Sem junit,
o json existente é mantido.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DESTINO_PADRAO = RAIZ / "tests" / "duracoes_slow.json"


def _nodeid(testcase: ET.Element) -> str | None:
    nome = testcase.get("name")
    if not nome:
        return None
    arquivo = testcase.get("file")
    if not arquivo:
        classe = testcase.get("classname") or ""
        partes = [p for p in classe.split(".") if p]
        if partes and partes[-1].startswith("test_"):
            arquivo = "/".join(partes) + ".py"
        elif partes:
            arquivo = "/".join(partes) + ".py"
    if not arquivo:
        return None
    arquivo = arquivo.replace("\\", "/")
    if arquivo.startswith("./"):
        arquivo = arquivo[2:]
    return f"{arquivo}::{nome}"


def ler_junit(caminho: Path) -> dict[str, float]:
    """Soma o `time` de cada testcase por nodeid."""
    try:
        raiz = ET.parse(caminho).getroot()
    except (OSError, ET.ParseError):
        return {}
    duracoes: dict[str, float] = {}
    for testcase in raiz.iter("testcase"):
        nodeid = _nodeid(testcase)
        if nodeid is None:
            continue
        try:
            segundos = float(testcase.get("time") or 0)
        except ValueError:
            segundos = 0.0
        if segundos <= 0:
            continue
        duracoes[nodeid] = duracoes.get(nodeid, 0.0) + segundos
    return duracoes


def atualizar(
    junits: list[Path],
    destino: Path = DESTINO_PADRAO,
    existentes: dict[str, float] | None = None,
) -> dict[str, float]:
    duracoes = dict(existentes or {})
    if destino.is_file() and existentes is None:
        try:
            dados = json.loads(destino.read_text(encoding="utf-8"))
            if isinstance(dados, dict):
                duracoes.update({str(k): float(v) for k, v in dados.items()
                                 if isinstance(v, (int, float))})
        except (OSError, ValueError):
            pass
    medidos: dict[str, float] = {}
    for junit in junits:
        medidos.update(ler_junit(junit))
    if medidos:
        # Medido nestes junit manda; quem está no json mas não foi medido agora
        # recebe a mediana dos medidos (não mantém a semente estimada antiga).
        mediana = statistics.median(medidos.values())
        duracoes = {
            nodeid: medidos.get(nodeid, mediana)
            for nodeid in set(duracoes) | set(medidos)
        }
    return dict(sorted(duracoes.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("junit", nargs="*", type=Path, help="arquivos junit xml")
    parser.add_argument("--destino", type=Path, default=DESTINO_PADRAO)
    args = parser.parse_args(argv)
    if not args.junit:
        print("nenhum junit informado; nada a fazer", file=sys.stderr)
        return 1
    duracoes = atualizar(args.junit, args.destino)
    args.destino.write_text(
        json.dumps(duracoes, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"{len(duracoes)} nodeids em {args.destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
