#!/usr/bin/env python3
"""Decide se os testes lentos de render (`pytest -m slow`) precisam rodar.

Le no stdin os arquivos alterados (um por linha, caminhos relativos ao repo) e
imprime `sim` ou `nao` no stdout; o motivo vai para o stderr (o workflow o mostra
no log). O conjunto de dependencias e calculado do repositorio na hora, sem lista
a mao:

- os arquivos de teste marcados com `pytest.mark.slow`, mais `tests/conftest.py`;
- os modulos de `src/dramamuse/` que eles importam de forma transitiva dentro do
  pacote (analise com `ast`, imports absolutos e relativos);
- sempre `pyproject.toml`, `uv.lock`, `musica/`, `.github/workflows/offline.yml`
  e `src/dramamuse/remotion_kit/` quando o kit e importado.

Lado seguro: arquivo apagado ou desconhecido dentro de `src/` conta como `sim`.
Qualquer falha na analise tambem responde `sim`.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SRC = RAIZ / "src"
TESTS = RAIZ / "tests"
PACOTE = "dramamuse"

SEMPRE = (
    "pyproject.toml",
    "uv.lock",
    ".github/workflows/offline.yml",
)
PREFIXOS_SEMPRE = ("musica/",)
PREFIXO_KIT = "src/dramamuse/remotion_kit/"
NOME_KIT = "dramamuse.remotion_kit"


def arquivos_py(base: Path) -> list[Path]:
    if not base.is_dir():
        return []
    return sorted(
        p for p in base.rglob("*.py") if "__pycache__" not in p.parts
    )


def nome_modulo(caminho: Path, base: Path) -> str:
    partes = list(caminho.relative_to(base).with_suffix("").parts)
    if partes and partes[-1] == "__init__":
        partes = partes[:-1]
    return ".".join(partes)


def nomes_importados(caminho: Path, nome: str) -> set[str]:
    """Nomes de modulos importados pelo arquivo, com import relativo resolvido."""
    pacote = nome if caminho.name == "__init__.py" else nome.rpartition(".")[0]
    try:
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return set()
    nomes: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alvo in no.names:
                partes = alvo.name.split(".")
                for i in range(1, len(partes) + 1):
                    nomes.add(".".join(partes[:i]))
        elif isinstance(no, ast.ImportFrom):
            partes = pacote.split(".") if pacote else []
            if no.level:
                saltos = no.level - 1
                if saltos > len(partes):
                    partes = []
                else:
                    partes = partes[: len(partes) - saltos]
            if no.module:
                partes = partes + no.module.split(".")
            for i in range(1, len(partes) + 1):
                nomes.add(".".join(partes[:i]))
            for alias in no.names:
                if alias.name != "*":
                    nomes.add(".".join(partes + [alias.name]))
    return nomes


def arquivo_lento(caminho: Path) -> bool:
    """Arquivo de teste com algum teste marcado `slow`."""
    try:
        texto = caminho.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(re.search(r"mark\.slow\b", texto)) or bool(
        re.search(r"pytestmark\s*=\s*.*\bslow\b", texto)
    )


def calcular() -> tuple[set[str], bool]:
    """Dependencias dos testes lentos (caminhos posix) e se o kit e importado."""
    mapa: dict[str, Path] = {}
    nome_por_caminho: dict[Path, str] = {}
    for base in (SRC, TESTS):
        for caminho in arquivos_py(base):
            nome = nome_modulo(caminho, base)
            if not nome:
                continue
            mapa.setdefault(nome, caminho)
            nome_por_caminho[caminho] = nome

    raizes = [caminho for caminho in arquivos_py(TESTS) if arquivo_lento(caminho)]
    conftest = TESTS / "conftest.py"
    if conftest.is_file():
        raizes.append(conftest)

    vistos: set[Path] = set()
    importados: set[str] = set()
    fila = list(raizes)
    while fila:
        caminho = fila.pop()
        if caminho in vistos:
            continue
        vistos.add(caminho)
        for importado in nomes_importados(caminho, nome_por_caminho[caminho]):
            if not importado.startswith(PACOTE):
                continue
            importados.add(importado)
            alvo = mapa.get(importado)
            if alvo is not None and alvo not in vistos:
                fila.append(alvo)

    deps = {
        caminho.relative_to(RAIZ).as_posix()
        for caminho in vistos
    }
    usa_kit = any(
        nome == NOME_KIT or nome.startswith(NOME_KIT + ".") for nome in importados
    )
    return deps, usa_kit


def decidir(alterados: list[str], deps: set[str], usa_kit: bool) -> tuple[bool, str]:
    for bruto in alterados:
        caminho = bruto.strip().replace("\\", "/")
        while caminho.startswith("./"):
            caminho = caminho[2:]
        if not caminho:
            continue
        if caminho in SEMPRE:
            return True, f"tocou {caminho}"
        if any(caminho.startswith(p) for p in PREFIXOS_SEMPRE):
            return True, f"tocou {caminho}"
        if usa_kit and caminho.startswith(PREFIXO_KIT):
            return True, f"tocou {caminho}"
        if caminho in deps:
            return True, f"tocou {caminho}"
        if caminho.startswith("src/"):
            if not (RAIZ / caminho).is_file():
                return True, f"{caminho} apagado ou desconhecido"
            if not caminho.endswith(".py"):
                return True, f"{caminho} nao e modulo conhecido"
    return False, "nenhum arquivo dos testes lentos mudou"


def main() -> int:
    try:
        alterados = sys.stdin.read().splitlines()
        deps, usa_kit = calcular()
        sim, motivo = decidir(alterados, deps, usa_kit)
    except Exception as exc:  # noqa: BLE001 - qualquer erro roda os lentos
        sim, motivo = True, f"erro na analise ({type(exc).__name__}); roda por seguranca"
    print("sim" if sim else "nao")
    print(motivo, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
