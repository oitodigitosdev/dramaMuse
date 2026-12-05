#!/usr/bin/env python3
"""Commits de um PR seguem o formato do repo: `tipo(escopo): mensagem` ou `[ferramenta] mensagem`.

Uso: python3 scripts/checar_commits.py origin/staging..HEAD   (merge e revert ficam isentos)
Em PR é a CI que confere; o AGENTS.md não precisa repetir a regra.
"""
from __future__ import annotations

import re
import subprocess
import sys

FORMATOS = (
    re.compile(r"^(feat|fix|docs|test|refactor|chore|perf|ci)(\([^)]+\))?: \S"),
    re.compile(r"^\[[a-z0-9-]+\] \S"),
    re.compile(r"^(Merge|Revert) "),
)


def sem_formato(faixa: str) -> list[str]:
    saida = subprocess.run(["git", "log", "--no-merges", "--format=%h %s", faixa],
                           capture_output=True, text=True, check=True).stdout.splitlines()
    return [linha for linha in saida
            if not any(f.match(linha.split(" ", 1)[1]) for f in FORMATOS)]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ruins = sem_formato(argv[0] if argv else "HEAD~1..HEAD")
    for linha in ruins:
        print("fora do formato (tipo(escopo): msg ou [ferramenta] msg):", linha)
    return 1 if ruins else 0


if __name__ == "__main__":
    sys.exit(main())
