#!/usr/bin/env python3
"""Decide se os testes lentos de render (`pytest -m slow`) precisam rodar.

Le no stdin os arquivos alterados (um por linha, caminhos relativos ao repo) ou
calcula o diff do merge ref do PR com `--pr` (`HEAD^1` vs `HEAD`, sem fetch) e
imprime `sim` ou `nao` no stdout; o motivo vai para o stderr (o workflow o mostra
no log). O conjunto de dependencias e calculado do repositorio na hora, sem lista
a mao:

- os arquivos de teste marcados com `pytest.mark.slow`, mais os `conftest.py`
  no caminho deles e eventuais modulos auxiliares de `tests/` que importem;
- os modulos de `src/dramamuse/` que eles importam de forma transitiva dentro do
  pacote (analise com `ast`, imports absolutos, relativos e `importlib`);
- sempre `conftest.py`, `pyproject.toml`, `uv.lock`, `musica/`, `.github/workflows/offline.yml`,
  `scripts/shard_slow.py`, `scripts/ci_instala_ffmpeg.sh` e `tests/duracoes_slow.json`
  (a divisão em partes muda quais renders lentos rodam e o script de instalação
  muda o ambiente de mídia deles), e `src/dramamuse/remotion_kit/` quando o kit e usado.

Lado seguro: arquivo apagado ou desconhecido dentro de `src/` conta como `sim`.
Qualquer falha na analise tambem responde `sim`.
"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SRC = RAIZ / "src"
TESTS = RAIZ / "tests"
PACOTE = "dramamuse"

SEMPRE = (
    "conftest.py",
    "pyproject.toml",
    "uv.lock",
    ".github/workflows/offline.yml",
    "scripts/shard_slow.py",
    "tests/duracoes_slow.json",
    # Muda quais bibliotecas de mídia o runner tem (encoders, libass, fontes).
    "scripts/ci_instala_ffmpeg.sh",
)
PREFIXOS_SEMPRE = ("musica/",)
PREFIXO_KIT = "src/dramamuse/remotion_kit/"
NOME_KIT = "dramamuse.remotion_kit"
MODULOS_KIT = (
    "src/dramamuse/remotion_m4.py",
    "src/dramamuse/remotion_executor.py",
)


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


def _adicionar_nome(nomes: set[str], modulo: str, pacote: str) -> None:
    if modulo.startswith("."):
        pontos = len(modulo) - len(modulo.lstrip("."))
        resto = modulo[pontos:]
        partes = pacote.split(".") if pacote else []
        saltos = pontos - 1
        if saltos > len(partes):
            partes = []
        else:
            partes = partes[: len(partes) - saltos]
        if resto:
            partes = partes + resto.split(".")
    else:
        partes = modulo.split(".")
    for i in range(1, len(partes) + 1):
        if partes[i - 1]:
            nomes.add(".".join(partes[:i]))


def _pacote_do_import_module(no: ast.Call, pacote_padrao: str) -> str:
    if len(no.args) >= 2:
        segundo = no.args[1]
        if isinstance(segundo, ast.Constant) and isinstance(segundo.value, str):
            return segundo.value
    for kw in no.keywords:
        if kw.arg == "package" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
            return kw.value.value
    return pacote_padrao


def nomes_importados(caminho: Path, nome: str) -> set[str]:
    """Nomes de modulos importados pelo arquivo, com import relativo e importlib resolvidos."""
    pacote = nome if caminho.name == "__init__.py" else nome.rpartition(".")[0]
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    nomes: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alvo in no.names:
                _adicionar_nome(nomes, alvo.name, pacote)
        elif isinstance(no, ast.ImportFrom):
            if no.level:
                partes = pacote.split(".") if pacote else []
                saltos = no.level - 1
                if saltos > len(partes):
                    partes = []
                else:
                    partes = partes[: len(partes) - saltos]
            else:
                partes = []
            if no.module:
                partes = partes + no.module.split(".")
            for i in range(1, len(partes) + 1):
                nomes.add(".".join(partes[:i]))
            for alias in no.names:
                if alias.name != "*":
                    nomes.add(".".join(partes + [alias.name]))
        elif isinstance(no, ast.Call) and no.args:
            primeiro = no.args[0]
            if isinstance(primeiro, ast.Constant) and isinstance(primeiro.value, str):
                eh_import = (
                    isinstance(no.func, ast.Name)
                    and no.func.id in ("__import__", "import_module")
                ) or (
                    isinstance(no.func, ast.Attribute)
                    and no.func.attr == "import_module"
                )
                if eh_import:
                    pacote_alvo = _pacote_do_import_module(no, pacote)
                    _adicionar_nome(nomes, primeiro.value, pacote_alvo)
    return nomes


def _marca_slow(no: ast.AST) -> bool:
    """`mark.slow`, `pytest.mark.slow` ou qualquer expressao que os contenha."""
    for filho in ast.walk(no):
        if not (isinstance(filho, ast.Attribute) and filho.attr == "slow"):
            continue
        valor = filho.value
        if isinstance(valor, ast.Name) and valor.id == "mark":
            return True
        if isinstance(valor, ast.Attribute) and valor.attr == "mark":
            return True
    return False


def arquivo_lento(caminho: Path) -> bool:
    """Arquivo de teste com decorador `slow` real ou `pytestmark` marcado slow.

    Analisa a AST: ocorrencias de `mark.slow` dentro de strings (documentacao,
    fixtures de teste) nao contam. Erro de sintaxe conta como lento (lado seguro).
    """
    try:
        arvore = ast.parse(caminho.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return True
    for no in ast.walk(arvore):
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(_marca_slow(decorador) for decorador in no.decorator_list):
                return True
        elif isinstance(no, (ast.Assign, ast.AnnAssign)):
            alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
            if any(isinstance(alvo, ast.Name) and alvo.id == "pytestmark"
                   for alvo in alvos) and no.value is not None and _marca_slow(no.value):
                return True
    return False


def _conftests_no_caminho(arquivo: Path, tests: Path) -> list[Path]:
    achados: list[Path] = []
    atual = arquivo.parent
    while True:
        candidato = atual / "conftest.py"
        if candidato.is_file():
            achados.append(candidato)
        if atual == tests or atual.parent == atual:
            break
        atual = atual.parent
    return achados


def calcular(raiz: Path | None = None) -> tuple[set[str], bool]:
    """Dependencias dos testes lentos (caminhos posix) e se o kit e usado."""
    base = RAIZ if raiz is None else raiz
    src = base / "src"
    tests = base / "tests"
    mapa_src: dict[str, Path] = {}
    mapa_tests: dict[str, Path] = {}
    nome_por_caminho: dict[Path, str] = {}

    for caminho in arquivos_py(src):
        nome = nome_modulo(caminho, src)
        if not nome:
            continue
        mapa_src.setdefault(nome, caminho)
        nome_por_caminho[caminho] = nome

    for caminho in arquivos_py(tests):
        nome = nome_modulo(caminho, tests)
        if not nome:
            continue
        mapa_tests.setdefault(nome, caminho)
        mapa_tests.setdefault(f"tests.{nome}", caminho)
        nome_por_caminho[caminho] = f"tests.{nome}"

    raizes = [caminho for caminho in arquivos_py(tests) if arquivo_lento(caminho)]
    conftest_repo = base / "conftest.py"
    if conftest_repo.is_file():
        nome_por_caminho[conftest_repo] = "conftest"
        raizes.append(conftest_repo)
    conftest_raiz = tests / "conftest.py"
    if conftest_raiz.is_file():
        raizes.append(conftest_raiz)
    for caminho in list(raizes):
        if caminho.is_relative_to(tests):
            raizes.extend(_conftests_no_caminho(caminho, tests))

    vistos: set[Path] = set()
    importados: set[str] = set()
    fila = list(raizes)
    while fila:
        caminho = fila.pop()
        if caminho in vistos:
            continue
        vistos.add(caminho)
        for importado in nomes_importados(caminho, nome_por_caminho[caminho]):
            if importado == PACOTE or importado.startswith(PACOTE + "."):
                importados.add(importado)
                alvo = mapa_src.get(importado)
                if alvo is not None and alvo not in vistos:
                    fila.append(alvo)
            elif caminho.is_relative_to(tests):
                alvo = mapa_tests.get(importado)
                if alvo is not None and alvo not in vistos:
                    fila.append(alvo)

    deps = {
        caminho.relative_to(base).as_posix()
        for caminho in vistos
    }
    usa_kit = any(m in deps for m in MODULOS_KIT) or any(
        nome == NOME_KIT or nome.startswith(NOME_KIT + ".") for nome in importados
    )
    return deps, usa_kit


def decidir(
    alterados: list[str],
    deps: set[str],
    usa_kit: bool,
    raiz: Path | None = None,
) -> tuple[bool, str]:
    base = RAIZ if raiz is None else raiz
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
            if not (base / caminho).is_file():
                return True, f"{caminho} apagado ou desconhecido"
            if not caminho.endswith(".py"):
                return True, f"{caminho} nao e modulo conhecido"
    return False, "nenhum arquivo dos testes lentos mudou"


def alterados_pr(raiz: Path | None = None) -> list[str]:
    """Arquivos alterados no merge ref do PR (`HEAD^1` vs `HEAD`), sem fetch."""
    base = RAIZ if raiz is None else raiz
    merge = subprocess.run(
        ["git", "-C", str(base), "rev-parse", "--verify", "--quiet", "HEAD^2"],
        capture_output=True,
        text=True,
    )
    if merge.returncode != 0:
        raise RuntimeError("HEAD nao e merge commit de PR (HEAD^2 ausente)")
    diff = subprocess.run(
        ["git", "-C", str(base), "diff", "--name-only", "-z", "HEAD^1", "HEAD"],
        capture_output=True,
        text=True,
    )
    if diff.returncode != 0:
        raise RuntimeError(f"git diff HEAD^1 HEAD falhou: {diff.stderr.strip()}")
    return [p for p in diff.stdout.split("\0") if p]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if args == ["--pr"]:
            alterados = alterados_pr()
        elif not args:
            alterados = sys.stdin.read().splitlines()
        else:
            raise ValueError(f"argumentos desconhecidos: {args}")
        deps, usa_kit = calcular()
        sim, motivo = decidir(alterados, deps, usa_kit)
    except Exception as exc:  # noqa: BLE001 - qualquer erro roda os lentos
        sim, motivo = True, f"erro na analise ({type(exc).__name__}); roda por seguranca"
    print("sim" if sim else "nao")
    print(motivo, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
