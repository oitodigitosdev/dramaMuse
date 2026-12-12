"""Limpeza de midia pesada de episodios antigos ja publicados.

So apaga o que nao tem como voltar a ser usado: `short.mp4`,
`remotion_episode.tsx` e imagens/audios avulsos de episodios com journal
`no_ar`/`retirado` mais velhos que `--dias`. JSONs, legendas, posts e recibos
ficam intactos; episodio congelado, em publicacao ou sem journal legivel nunca
e tocado. Bundles de verificacao orfaos em `.bundles/` tambem saem.

Um arquivo `NAO-APAGAR.md` (arquivo, diretorio ou link, mesmo quebrado) protege
o que estiver na mesma pasta: na raiz de `out` nada e limpo, no episodio ele fica
intacto, em `.bundles/` nenhum bundle sai e dentro de um bundle (inclusive em
subpasta) o bundle inteiro e preservado. A inspecao usa `lstat`/`scandir` sem
seguir links, e qualquer erro de inspecao preserva o candidato.

Roda pela CLI (`dramamuse --limpar-antigos`) ou direto:
`python -m dramamuse.limpeza out --dias 30 --dry-run`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

from . import congelados, journal_publicacao

DIAS_PADRAO = 30
ESTADOS_ELEGIVEIS = frozenset({"no_ar", "retirado"})
ARQUIVOS_REMOVIVEIS = frozenset({"short.mp4", "remotion_episode.tsx"})
EXTENSOES_REMOVIVEIS = frozenset({".png", ".jpg", ".wav", ".mp3"})
MARCADOR = "NAO-APAGAR.md"

_NUMERO_DO_EPISODIO = re.compile(
    r"(?:^|[-_])(?:s\d{2})?e(\d{1,3})(?:$|[-_])", re.IGNORECASE)


def _para_utc(momento: datetime) -> datetime:
    if momento.tzinfo is None:
        return momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def _existe_sem_seguir(caminho: Path) -> bool:
    """True se o nome existe, mesmo symlink quebrado ou diretorio.

    Usa `lstat` e nunca segue links. Erro de inspecao preserva (True).
    """
    try:
        os.lstat(caminho)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _tem_marcador(pasta: Path) -> bool:
    return _existe_sem_seguir(Path(pasta) / MARCADOR)


def _componentes_sem_symlink(caminho: Path) -> bool:
    """True se nenhum componente do caminho, inclusive a raiz, e symlink.

    Componente inexistente ou erro de inspecao devolve False (nao opera).
    Caminho vazio (`Path(".")`) e o diretorio atual: aceita.
    """
    caminho = Path(caminho)
    partes = caminho.parts
    if not partes:
        return True
    atual = Path(partes[0]) if caminho.is_absolute() else Path()
    for parte in (partes[1:] if caminho.is_absolute() else partes):
        atual = atual / parte
        try:
            info = os.lstat(atual)
        except OSError:
            return False
        if stat.S_ISLNK(info.st_mode):
            return False
    return True


def _listar(pasta: Path) -> list[os.DirEntry[str]] | None:
    """Lista sem seguir links; None quando nao da para inspecionar."""
    try:
        with os.scandir(pasta) as it:
            return list(it)
    except OSError:
        return None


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
    try:
        info = os.lstat(caminho)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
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
        return datetime.fromtimestamp(caminho.lstat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _mtime_utc(caminho: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(caminho.lstat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _inspecionar_bundle(bundle: Path) -> tuple[bool, int]:
    """(marcador em qualquer subpasta, bytes), numa unica varredura.

    Nunca segue links. Erro de inspecao preserva o candidato inteiro
    (`(True, 0)`); marcador pode ser arquivo, diretorio ou link quebrado.
    """
    total = 0
    try:
        info = os.lstat(bundle)
    except OSError:
        return True, total
    if stat.S_ISLNK(info.st_mode):
        return True, total
    if not stat.S_ISDIR(info.st_mode):
        return False, info.st_size
    pilha = [bundle]
    while pilha:
        atual = pilha.pop()
        entradas = _listar(atual)
        if entradas is None:
            return True, total
        for entrada in entradas:
            if entrada.name == MARCADOR:
                return True, total
            if entrada.is_symlink():
                continue
            try:
                if entrada.is_dir(follow_symlinks=False):
                    pilha.append(Path(entrada.path))
                    continue
                if entrada.is_file(follow_symlinks=False):
                    total += entrada.stat(follow_symlinks=False).st_size
            except OSError:
                return True, total
    return False, total


def _arquivos_removiveis(pasta: Path) -> list[tuple[Path, int]]:
    """Arquivos regulares do episodio que a limpeza pode apagar, com tamanho."""
    removiveis: list[tuple[Path, int]] = []
    entradas = _listar(pasta)
    if entradas is None:
        return removiveis
    for entrada in entradas:
        if entrada.is_symlink():
            continue
        try:
            if not entrada.is_file(follow_symlinks=False):
                continue
        except OSError:
            continue
        nome = entrada.name
        if (nome.lower() not in ARQUIVOS_REMOVIVEIS
                and Path(nome).suffix.lower() not in EXTENSOES_REMOVIVEIS):
            continue
        try:
            removiveis.append((Path(entrada.path),
                               entrada.stat(follow_symlinks=False).st_size))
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
    entradas = _listar(raiz)
    if entradas is None:
        return None
    for entrada in entradas:
        if entrada.name.startswith(".") or entrada.is_symlink():
            continue
        try:
            if not entrada.is_dir(follow_symlinks=False):
                continue
        except OSError:
            return None
        pasta = Path(entrada.path)
        for arq in ("verificacao.json", "publicacao.json"):
            caminho = pasta / arq
            try:
                info = os.lstat(caminho)
            except FileNotFoundError:
                continue
            except OSError:
                return None
            if not stat.S_ISREG(info.st_mode):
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
    try:
        info = os.lstat(pasta)
    except OSError:
        return
    if not stat.S_ISDIR(info.st_mode):
        return
    if _tem_marcador(pasta):
        return
    refs = _bundles_referenciados(raiz)
    if refs is None:
        return
    nomes, prefixos = refs
    entradas = _listar(pasta)
    if entradas is None:
        return
    for entrada in sorted(entradas, key=lambda e: e.name):
        try:
            if entrada.is_symlink():
                continue
            nome = entrada.name
            if nome in nomes:
                continue
            if any(nome == bid or nome.startswith(f"{bid}-") for bid in prefixos):
                continue
            caminho = Path(entrada.path)
            mtime = _mtime_utc(caminho)
            if mtime is None or not mtime < limite:
                continue
            protegido, tamanho = _inspecionar_bundle(caminho)
            if protegido:
                continue
            if not dry_run:
                if entrada.is_dir(follow_symlinks=False):
                    shutil.rmtree(caminho)
                else:
                    caminho.unlink()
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
    if not _componentes_sem_symlink(raiz):
        return resumo
    try:
        info_raiz = os.lstat(raiz)
    except OSError:
        return resumo
    if not stat.S_ISDIR(info_raiz.st_mode):
        return resumo
    if _tem_marcador(raiz):
        return resumo
    limite = _para_utc(agora or datetime.now(timezone.utc)) - timedelta(days=dias)

    entradas = _listar(raiz)
    if entradas is None:
        return resumo

    for entrada in sorted(entradas, key=lambda e: e.name):
        try:
            nome = entrada.name
            if entrada.is_symlink() or nome.startswith("."):
                continue
            if not entrada.is_dir(follow_symlinks=False) or _eh_congelado(nome):
                continue
            pasta = Path(entrada.path)
            if _tem_marcador(pasta):
                continue
            if _existe_sem_seguir(pasta / "publicacao-tentativa.json"):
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
        except OSError:
            continue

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
