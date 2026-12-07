from __future__ import annotations

import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import NoReturn

from . import artifacts, auto_agendar, publicar
from .journal_publicacao import Resumo

if sys.version_info >= (3, 11):
    from typing import assert_never
else:  # pragma: no cover - producao e CI rodam 3.11
    def assert_never(valor: object) -> NoReturn:
        raise AssertionError(f"valor sem decisao: {valor!r}")


class Acao(str, Enum):
    GERAR = "GERAR"
    REVERIFICAR = "REVERIFICAR"
    AGENDAR = "AGENDAR"
    NADA = "NADA"
    FALHA = "FALHA"


@dataclass(frozen=True)
class Decisao:
    acao: Acao
    motivo: str


def por_resumo(resumo: Resumo) -> Decisao:
    match resumo:
        case "preparado":
            return Decisao(Acao.AGENDAR, "PREPARADO: retoma o journal preparado")
        case "agendado":
            return Decisao(Acao.NADA, "JA_AGENDADO: nada a fazer")
        case "no_ar":
            return Decisao(Acao.NADA, "JA_AGENDADO: nada a fazer")
        case "retirado":
            return Decisao(Acao.NADA, "JA_RETIRADO: nada a fazer")
        case "incerto" | "parcial" | "rascunho" | "aceito":
            return Decisao(Acao.FALHA, "FALHA: histórico de publicação; não regero")
        case _:
            assert_never(resumo)


def decidir(pasta: Path) -> Decisao:
    try:
        estado = publicar.estado_publicacao(str(pasta))
    except (RuntimeError, ValueError, OSError) as erro:
        causa = " ".join(str(erro).split()) or type(erro).__name__
        return Decisao(Acao.FALHA, "FALHA: "
                       f"{pasta.name}/publicacao.json {causa}; "
                       "confira o arquivo à mão; o job não gera nem agenda "
                       "enquanto ele estiver assim")
    if estado is not None:
        return por_resumo(estado)
    if (pasta / auto_agendar.ARQUIVO_RECUSA).exists():
        return Decisao(Acao.NADA, "RECUSADO_MARCOS: nada a fazer")
    try:
        pronto = artifacts.verified(str(pasta)) is not None
    except RuntimeError:
        pronto = False
    if pronto:
        return Decisao(Acao.AGENDAR, "JA_GERADO: nada a gerar")
    if (pasta / "short.mp4").is_file():
        return Decisao(Acao.REVERIFICAR, "REVERIFICAR: short.mp4 sem recibo vigente")
    return Decisao(Acao.GERAR, "GERAR: episodio ainda nao existe")


def main(argv: list[str]) -> int:
    ident = argv[0]
    decisao = decidir(Path("out") / ident)
    print(f"{decisao.acao.value} {ident}\t{decisao.motivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
