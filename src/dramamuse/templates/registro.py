"""Registro de templates de video e a escolha do template de cada episodio.

O template e o desenho visual do short: `dossie` (T1, o render Remotion/ffmpeg
que ja existe), `animado` (T2, recortes animados; o adaptador do pipeline fica
em `pipeline._render_animado`), `ficha` (T3), `atlas` (T4) e `roleta` (T5).
Os cinco estao "ativo" e entram na rotacao. O id escolhido vai para
`template.json` na pasta do episodio (retomada mantem) e para o campo `template`
do `manifesto.json`.

Ordem da escolha (`escolher`): retomada > fixo (`DRAMAMUSE_TEMPLATE`) >
rotacao (`DRAMAMUSE_TEMPLATES_ROTACAO`) > padrao `dossie`. A rotacao so
considera templates com status "ativo" e prefere o que tem menos escolhas
no turno, com desempate pela contagem global e pela ordem configurada.
So contam pastas canonicas com `origem == "rotacao"` nos ultimos 14 dias.

A compatibilidade de roteiro e validada por `roteiros.registro`: T3 ficha, T4
atlas e T5 roleta so aceitam o roteiro `sobreviva` (com as variantes exigidas
pelo formato). O pipeline precisa de um adaptador para cada id novo antes de
entrar em `TEMPLATES_TRATADOS`.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import json
import os
import re
import time

ARQUIVO = "template.json"
PADRAO = "dossie"
RENDERERS_KIT = {
    "animado": "remotion_t2",
    "ficha": "remotion_t3",
    "atlas": "remotion_t4",
    "roleta": "remotion_t5",
}
JANELA_DIAS = 14
STATUS_VALIDOS = ("piloto", "ativo", "aposentado")
ENV_PILOTO = "DRAMAMUSE_TEMPLATES_PILOTO"

# Pasta canonica e o nome que `slugify` devolve igual. O regex reconhece o
# resultado de `slugify` sem rodar NFKD/encode/regex por pasta (milhares delas
# nao rotacao): minusculas ascii, digitos e hifens simples, ate 50 caracteres.
_NOME_CANONICO = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_LIMITE_SLUG = 50


def _canonico(nome: str) -> bool:
    """Equivale a `nome == slugify(nome)`, sem normalizar o nome inteiro."""
    return len(nome) <= _LIMITE_SLUG and _NOME_CANONICO.match(nome) is not None


def _aceita_piloto() -> bool:
    """`DRAMAMUSE_TEMPLATES_PILOTO=1` libera template "piloto" no `fixo`.

    Serve para gerar amostras pelo pipeline (um episodio com
    `DRAMAMUSE_TEMPLATE=<template piloto>`) sem ativar o template na rotacao:
    `ativos()` e a rotacao continuam so com status "ativo".
    """
    return os.environ.get(ENV_PILOTO) == "1"


@dataclass(frozen=True)
class Template:
    id: str
    nome: str
    status: str


# Ordem do registro: e a ordem dos ativos.
REGISTRO = (
    Template("dossie", "T1 Dossiê", "ativo"),
    Template("animado", "T2 Animado", "ativo"),
    Template("ficha", "T3 Ficha", "ativo"),
    Template("atlas", "T4 Atlas", "ativo"),
    Template("roleta", "T5 Roleta", "ativo"),
)


def obter(id: str) -> Template:
    """Template pelo id; ValueError com a lista do registro quando nao existe."""
    for template in REGISTRO:
        if template.id == id:
            return template
    conhecidos = ", ".join(template.id for template in REGISTRO)
    raise ValueError(f"template desconhecido: {id!r}; use um de: {conhecidos}")


def ativos() -> list[str]:
    """Ids com status "ativo", na ordem do registro."""
    return [template.id for template in REGISTRO if template.status == "ativo"]


def _ler_retomada(pasta_episodio: str) -> str | None:
    """Id gravado em `template.json` (se valido); a retomada mantem o template."""
    try:
        with open(os.path.join(pasta_episodio, ARQUIVO), encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict):
        return None
    escolhido = dados.get("template")
    if not isinstance(escolhido, str):
        return None
    try:
        return obter(escolhido).id
    except ValueError:
        return None


def _gravar(pasta_episodio: str, dados: dict, *, arquivo: str = ARQUIVO) -> None:
    """Grava o JSON da escolha de forma atomica (tmp + os.replace).

    `arquivo` permite reusar a mesma gravacao para o registro de roteiro
    (`roteiro_template.json`), que guarda mais campos alem de template/origem.
    """
    os.makedirs(pasta_episodio, exist_ok=True)
    destino = os.path.join(pasta_episodio, arquivo)
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, destino)


def _turno(slug: str) -> str | None:
    _, separador, sufixo = slug.lower().rpartition("-")
    return sufixo if separador and sufixo in ("manha", "noite") else None


@lru_cache(maxsize=65536)
def _escolha_do_arquivo(
    caminho: str, chave: str, _ino: int, _mtime_ns: int, _ctime_ns: int, _tamanho: int,
) -> str | None:
    """Template gravado no JSON, so quando `origem == "rotacao"`.

    O cache chaveia o stat completo do arquivo (inode, mtime, ctime, tamanho):
    qualquer gravacao, inclusive atomica (tmp + replace troca o inode), gera
    chave nova, entao a leitura continua sendo a do arquivo atual. Numa mesma
    execucao `escolher` roda varias vezes e cada gravacao so afeta o proprio
    episodio, o que evita reparsear milhares de JSONs historicamente iguais.
    """
    with open(caminho, "rb") as f:
        dados = json.loads(f.read().decode("utf-8"))
    if not isinstance(dados, dict) or dados.get("origem") != "rotacao":
        return None
    template = dados.get(chave)
    return template if isinstance(template, str) else None


def _contar_episodios(
    out_dir: str, slug: str, candidatos: list[str], *,
    arquivo: str = ARQUIVO, chave: str = "template",
) -> tuple[Counter[str], Counter[str]]:
    """Conta escolhas da rotacao no turno do episodio e no total.

    `arquivo`/`chave` permitem contar o registro de roteiro
    (`roteiro_template.json`, chave "template") com a mesma logica.
    """
    turno = _turno(slug)
    por_turno: Counter[str] = Counter()
    total: Counter[str] = Counter()
    limite = time.time() - JANELA_DIAS * 86400
    try:
        entradas = os.scandir(out_dir)
    except OSError:
        return por_turno, total
    with entradas:
        for entrada in entradas:
            if (entrada.name == slug or not _canonico(entrada.name)
                    or not entrada.is_dir(follow_symlinks=False)):
                continue
            caminho = os.path.join(entrada.path, arquivo)
            try:
                st = os.stat(caminho)
            except OSError:
                continue
            if st.st_mtime < limite:
                continue
            try:
                template = _escolha_do_arquivo(
                    caminho, chave, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
            except (OSError, ValueError):
                continue
            if template in candidatos:
                total[template] += 1
                if _turno(entrada.name) == turno:
                    por_turno[template] += 1
    return por_turno, total


def escolher(out_dir: str, pasta_episodio: str, *, persistir: bool = True) -> str:
    template, origem = planejar(out_dir, pasta_episodio)
    if persistir and origem is not None:
        _gravar(pasta_episodio, {"template": template, "origem": origem})
    return template


def planejar(out_dir: str, pasta_episodio: str) -> tuple[str, str | None]:
    """Escolhe sem gravar. Na retomada a origem já está registrada."""
    retomada = _ler_retomada(pasta_episodio)
    if retomada is not None:
        return retomada, None

    fixo = (os.environ.get("DRAMAMUSE_TEMPLATE") or "").strip()
    if fixo:
        template = obter(fixo)
        if template.status != "ativo" and not (
                template.status == "piloto" and _aceita_piloto()):
            raise ValueError(f"template {template.id} não está ativo "
                             f"(status {template.status}); "
                             f"DRAMAMUSE_TEMPLATE exige um template ativo")
        return (template.id, "fixo")

    rotacao = (os.environ.get("DRAMAMUSE_TEMPLATES_ROTACAO") or "").strip()
    if rotacao:
        candidatos: list[str] = []
        for bruto in rotacao.split(","):
            nome = bruto.strip()
            if not nome:
                continue
            template = obter(nome)
            if template.status != "ativo":
                print(f"Aviso: template {template.id} não está ativo "
                      f"(status {template.status}); ignorado na rotação")
                continue
            if template.id not in candidatos:
                candidatos.append(template.id)
        if len(candidatos) < 2:
            escolhido = candidatos[0] if candidatos else PADRAO
            return (escolhido, "rotacao_unica" if candidatos else "padrao")
        nome = os.path.basename(os.path.normpath(pasta_episodio))
        slug = nome[1:].split(".staging-", 1)[0] if nome.startswith(".") else nome
        por_turno, total = _contar_episodios(out_dir, slug, candidatos)
        # Em empate nas duas contagens, min preserva a ordem da variavel.
        escolhido = min(candidatos, key=lambda tid: (por_turno[tid], total[tid]))
        return (escolhido, "rotacao")

    return (PADRAO, "padrao")
