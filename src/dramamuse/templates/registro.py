"""Registro de templates de video e a escolha do template de cada episodio.

O template e o desenho visual do short: `dossie` (T1, o render Remotion/ffmpeg
que ja existe) e `animado` (T2, piloto de recortes animados, ainda sem
adaptador no pipeline). O id escolhido vai para `template.json` na pasta do
episodio (retomada mantem) e para o campo `template` do `manifesto.json`.

Ordem da escolha (`escolher`): retomada > fixo (`DRAMAMUSE_TEMPLATE`) >
rotacao (`DRAMAMUSE_TEMPLATES_ROTACAO`) > padrao `dossie`. A rotacao so
considera templates com status "ativo" e prefere o que tem menos escolhas
recentes: so contam os episodios cujo `template.json` registra
`origem == "rotacao"` nos ultimos 14 dias.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
import time

ARQUIVO = "template.json"
PADRAO = "dossie"
JANELA_DIAS = 14
STATUS_VALIDOS = ("piloto", "ativo", "aposentado")


@dataclass(frozen=True)
class Template:
    id: str
    nome: str
    status: str


# Ordem do registro: e a ordem dos ativos e o desempate da rotacao.
REGISTRO = (
    Template("dossie", "T1 Dossiê", "ativo"),
    Template("animado", "T2 Animado", "piloto"),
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


def _gravar(pasta_episodio: str, template_id: str, origem: str) -> None:
    """Grava `template.json` de forma atomica (tmp + os.replace)."""
    os.makedirs(pasta_episodio, exist_ok=True)
    destino = os.path.join(pasta_episodio, ARQUIVO)
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"template": template_id, "origem": origem}, f,
                  ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, destino)


def _contar_episodios(out_dir: str, template_id: str, ignorar: str) -> int:
    """Escolhas recentes deste template pela propria rotacao em `out_dir`.

    Só conta `<pasta>/template.json` com `origem == "rotacao"` e mtime dentro da
    janela. Episodios com origem "padrao"/"fixo", ou anteriores ao registro
    (sem `template.json`), nao entram: a rotacao enxerga so as vezes em que ela
    mesma decidiu, entao ligar a rotacao ja alterna desde o primeiro dia.
    """
    limite = time.time() - JANELA_DIAS * 86400
    try:
        entradas = list(os.scandir(out_dir))
    except OSError:
        return 0
    total = 0
    for entrada in entradas:
        if entrada.name.startswith(".") or not entrada.is_dir():
            continue
        if os.path.abspath(entrada.path) == ignorar:
            continue
        caminho = os.path.join(entrada.path, ARQUIVO)
        try:
            if os.path.getmtime(caminho) < limite:
                continue
            with open(caminho, encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(dados, dict):
            continue
        if dados.get("origem") != "rotacao":
            continue
        if dados.get("template") == template_id:
            total += 1
    return total


def escolher(out_dir: str, pasta_episodio: str) -> str:
    """Decide o template do episodio e registra em `<pasta_episodio>/template.json`.

    `out_dir` e o diretorio dos episodios (pai de `pasta_episodio`); so serve
    para contar quantas vezes a rotacao recente escolheu cada template.
    """
    retomada = _ler_retomada(pasta_episodio)
    if retomada is not None:
        return retomada

    fixo = (os.environ.get("DRAMAMUSE_TEMPLATE") or "").strip()
    if fixo:
        template = obter(fixo)
        if template.status != "ativo":
            raise ValueError(f"template {template.id} não está ativo "
                             f"(status {template.status}); "
                             f"DRAMAMUSE_TEMPLATE exige um template ativo")
        _gravar(pasta_episodio, template.id, "fixo")
        return template.id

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
        if not candidatos:
            candidatos = [PADRAO]
        ignorar = os.path.abspath(pasta_episodio)
        # `min` devolve o primeiro da lista no empate: a ordem da variavel decide.
        escolhido = min(candidatos,
                        key=lambda tid: _contar_episodios(out_dir, tid, ignorar))
        _gravar(pasta_episodio, escolhido, "rotacao")
        return escolhido

    _gravar(pasta_episodio, PADRAO, "padrao")
    return PADRAO
