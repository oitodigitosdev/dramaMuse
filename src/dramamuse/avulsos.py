"""Identidade do vídeo independente; nenhuma leitura de temporada."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .utils import slugify


def tema_do_dia() -> str:
    return "avulso-" + datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()


def marcar(roteiro: dict, tema: str) -> dict:
    roteiro["avulso"] = True
    roteiro["id"] = slugify(tema)
    for campo in ("abre_do_anterior", "fio_que_avanca", "gancho_proximo", "continuidade", "temporada", "episodio", "fonte_continuidade"):
        roteiro.pop(campo, None)
    return roteiro
