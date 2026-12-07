"""Limpeza de midia pesada de episodios antigos ja publicados.

So apaga o que nao tem como voltar a ser usado: `short.mp4`,
`remotion_episode.tsx` e imagens/audios avulsos de episodios com journal
`no_ar`/`retirado` mais velhos que `--dias`. JSONs, legendas, posts e recibos
ficam intactos; episodio congelado, em publicacao ou sem journal legivel nunca
e tocado. Bundles de verificacao orfaos em `.bundles/` tambem saem.

Roda pela CLI (`dramamuse --limpar-antigos`) ou direto:
`python -m dramamuse.limpeza out --dias 30 --dry-run`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

from . import congelados, journal_publicacao

DIAS_PADRAO = 30
ESTADOS_ELEGIVEIS = frozenset({"no_ar", "retirado"})
ARQUIVOS_REMOVIVEIS = frozenset({"short.mp4", "remotion_episode.tsx"})
EXTENSOES_REMOVIVEIS = frozenset({".png", ".jpg", ".wav", ".mp3"})

_NUMERO_DO_EPISODIO = re.compile(
    r"(?:^|[-_])(?:s\d{2})?e(\d{1,3})(?:$|[-_])", re.IGNORECASE)


def _para_utc(momento: datetime) -> datetime:
    if momento.tzinfo is None:
        return momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def _eh_congelado(nome: str) -> bool:
    """E11-E16 ou E20 nunca saem, nem por numero no nome da pasta."""
    if congelados.eh_congelado(nome):
        return True
    achado = _NUMERO_DO_EPISODIO.search(nome)
    if achado is None:
        return False
    numero = int(achado.group(1))
    return numero == 20 or congelados.eh_congelado(numero)


def _ler_publicacao(caminho: Path) -> dict[str, Any] | None:
    """Journal legivel e confiavel, ou None para nunca tocar no episodio."""
    if caminho.is_symlink():
        return None
    try:
        dado = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(dado, dict):
        return None
    if "schema_version" in dado:
        if dado.get("schema_version") != 2:
            return None
        resumo = dado.get("resumo")
        operacoes = dado.get("operacoes")
        if not isinstance(resumo, str) or resumo not in ESTADOS_ELEGIVEIS:
            return None
        if (not isinstance(operacoes, list) or len(operacoes) != 1
                or not isinstance(operacoes[0], dict)):
            return None
        try:
            calculado = journal_publicacao._summary(operacoes[0])
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        if calculado != resumo:
            return None
        return dado
    if "schema" in dado:
        return None
    resumo = dado.get("resumo")
    if resumo is None:
        resumo = dado.get("estado")
    if not isinstance(resumo, str) or resumo not in ESTADOS_ELEGIVEIS:
        return None
    return dado


def _data_referencia(dado: dict[str, Any], caminho: Path) -> datetime | None:
    """`atualizado_em` quando valido; senao o mtime do journal, em UTC."""
    valor = dado.get("atualizado_em")
    if isinstance(valor, str):
        texto = valor.strip()
        if texto.endswith("Z"):
            texto = texto[:-1] + "+00:00"
        try:
            quando = datetime.fromisoformat(texto)
        except ValueError:
            quando = None
        if quando is not None:
            return _para_utc(quando)
    try:
        return datetime.fromtimestamp(caminho.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _mtime_utc(caminho: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(caminho.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _tamanho_arvore(caminho: Path) -> int:
    if caminho.is_symlink():
        return 0
    if caminho.is_file():
        try:
            return caminho.stat().st_size
        except OSError:
            return 0
    total = 0
    for atual, diretorios, arquivos in os.walk(caminho, followlinks=False):
        diretorios[:] = [d for d in diretorios
                         if not Path(atual, d).is_symlink()]
        for nome in arquivos:
            arquivo = Path(atual, nome)
            if arquivo.is_symlink():
                continue
            try:
                total += arquivo.stat().st_size
            except OSError:
                pass
    return total


def _arquivos_removiveis(pasta: Path) -> list[tuple[Path, int]]:
    """Arquivos regulares do episodio que a limpeza pode apagar, com tamanho."""
    removiveis: list[tuple[Path, int]] = []
    try:
        entradas = list(pasta.iterdir())
    except OSError:
        return removiveis
    for entrada in entradas:
        if entrada.is_symlink() or not entrada.is_file():
            continue
        if (entrada.name.lower() not in ARQUIVOS_REMOVIVEIS
                and entrada.suffix.lower() not in EXTENSOES_REMOVIVEIS):
            continue
        try:
            removiveis.append((entrada, entrada.stat().st_size))
        except OSError:
            continue
    return removiveis


def _bundles_referenciados(raiz: Path) -> tuple[set[str], set[str]] | None:
    """Nomes e prefixos `bundle_id` citados por verificacao/publicacao visiveis.

    Falha fechado (`None`) se nao for possivel ler a raiz ou qualquer
    `verificacao.json` / `publicacao.json` de episodio visivel.
    """
    nomes: set[str] = set()
    prefixos: set[str] = set()
    try:
        entradas = list(raiz.iterdir())
    except OSError:
        return None
    for entrada in entradas:
        if (entrada.name.startswith(".") or entrada.is_symlink()
                or not entrada.is_dir()):
            continue
        for arq in ("verificacao.json", "publicacao.json"):
            caminho = entrada / arq
            if caminho.is_symlink():
                return None
            if not caminho.exists():
                continue
            if not caminho.is_file():
                return None
            try:
                dado = json.loads(caminho.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError):
                return None
            if not isinstance(dado, dict):
                return None
            recibo = dado.get("recibo")
            blocos: list[dict[str, Any]] = [dado]
            if isinstance(recibo, dict):
                blocos.append(recibo)
            for chave in blocos:
                nome = chave.get("bundle")
                if isinstance(nome, str) and nome and Path(nome).name == nome:
                    nomes.add(nome)
                bid = chave.get("bundle_id")
                if isinstance(bid, str) and bid and Path(bid).name == bid:
                    prefixos.add(bid)
    return nomes, prefixos


def _limpar_bundles(raiz: Path, limite: datetime, dry_run: bool,
                    resumo: dict[str, Any]) -> None:
    pasta = raiz / ".bundles"
    if pasta.is_symlink() or not pasta.is_dir():
        return
    refs = _bundles_referenciados(raiz)
    if refs is None:
        return
    nomes, prefixos = refs
    try:
        entradas = sorted(pasta.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    for entrada in entradas:
        if entrada.is_symlink() or entrada.name in nomes:
            continue
        if any(entrada.name == bid or entrada.name.startswith(f"{bid}-") for bid in prefixos):
            continue
        mtime = _mtime_utc(entrada)
        if mtime is None or not mtime < limite:
            continue
        tamanho = _tamanho_arvore(entrada)
        if not dry_run:
            try:
                if entrada.is_dir():
                    shutil.rmtree(entrada)
                else:
                    entrada.unlink()
            except OSError:
                continue
        resumo["bytes_liberados"] += tamanho
        resumo["bundles_removidos"] += 1


def limpar_antigos(out: str | os.PathLike[str], *, dias: int = DIAS_PADRAO,
                   dry_run: bool = False,
                   agora: datetime | None = None) -> dict[str, Any]:
    """Remove midia pesada de episodios publicados ha mais de `dias` dias.

    Nunca grava arquivo e nunca apaga JSON, legenda, post ou recibo. Um episodio
    so entra quando o journal autoriza (`no_ar`/`retirado`) e a data de
    referencia esta estritamente antes do limite; congelados e episodios com
    `publicacao-tentativa.json` ficam de fora.
    """
    if isinstance(dias, bool) or not isinstance(dias, int) or dias < 1:
        raise ValueError("dias deve ser um inteiro maior ou igual a 1")
    raiz = Path(out)
    resumo: dict[str, Any] = {
        "episodios": 0,
        "arquivos": 0,
        "bytes_liberados": 0,
        "bundles_removidos": 0,
        "dry_run": bool(dry_run),
    }
    if not raiz.is_dir():
        return resumo
    limite = _para_utc(agora or datetime.now(timezone.utc)) - timedelta(days=dias)

    try:
        entradas = sorted(raiz.iterdir(), key=lambda p: p.name)
    except OSError:
        return resumo

    for pasta in entradas:
        if (pasta.name.startswith(".") or pasta.is_symlink()
                or not pasta.is_dir() or _eh_congelado(pasta.name)):
            continue
        marcador = pasta / "publicacao-tentativa.json"
        if marcador.is_symlink() or marcador.exists():
            continue
        journal = pasta / "publicacao.json"
        dado = _ler_publicacao(journal)
        if dado is None:
            continue
        data_ref = _data_referencia(dado, journal)
        if data_ref is None or not data_ref < limite:
            continue
        removiveis = _arquivos_removiveis(pasta)
        if not removiveis:
            continue
        resumo["episodios"] += 1
        for arquivo, tamanho in removiveis:
            if not dry_run:
                try:
                    arquivo.unlink()
                except OSError:
                    continue
            resumo["arquivos"] += 1
            resumo["bytes_liberados"] += tamanho

    _limpar_bundles(raiz, limite, bool(dry_run), resumo)
    return resumo


def formatar_resumo(resumo: dict[str, Any]) -> str:
    episodios = int(resumo.get("episodios", 0))
    arquivos = int(resumo.get("arquivos", 0))
    bundles = int(resumo.get("bundles_removidos", 0))
    megas = int(resumo.get("bytes_liberados", 0)) / (1024 * 1024)
    modo = "SIMULACAO" if resumo.get("dry_run") else "LIMPEZA"
    return (f"{modo}: episodios={episodios}, arquivos={arquivos}, "
            f"bundles_removidos={bundles}, {megas:.1f} MB liberados")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dramamuse.limpeza",
        description="Remove midia pesada de episodios antigos ja publicados.")
    parser.add_argument("out", nargs="?", default="out")
    parser.add_argument("--dias", type=int, default=DIAS_PADRAO)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        resumo = limpar_antigos(args.out, dias=args.dias, dry_run=args.dry_run)
    except ValueError as erro:
        print(f"FALHA limpar-antigos: {erro}", file=sys.stderr)
        return 1
    print(formatar_resumo(resumo))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
