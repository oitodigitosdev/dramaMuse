"""Temporada no segundo cerebro: a unica fonte do proximo episodio EN.

A pasta (padrao no clone da VPS) diz o que esta feito, em andamento ou proximo.
Sem ela, ou sem um unico arquivo `proximo` cujo anterior nao seja lacuna, o app
nao inventa episodio e nao gera.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass

CAMINHO_PADRAO = (
    "/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01"
)

FEITO = "feito"
EM_ANDAMENTO = "em_andamento"
PROXIMO = "proximo"
NAO_PRODUZIDO = "nao_produzido"
NO_AR = "no_ar"

_ARQ = re.compile(r"^s(\d+)e(\d+)\.md$", re.IGNORECASE)
_STATUS = re.compile(r"^Status:\s*(.+)$", re.MULTILINE)


class Recusa(RuntimeError):
    """A temporada nao autoriza gerar. Nao e falha de rede nem de roteiro."""


def pasta_temporada() -> str:
    return os.environ.get("DRAMAMUSE_TEMPORADA", CAMINHO_PADRAO)


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


_NO_AR_NEGADO = re.compile(
    r"\b(?:nao esta|nao estar|nao ficou|nao fica|sem estar) no ar\b"
)


def _episodio_no_ar(s: str) -> bool:
    """A linha diz que o episodio ja esta no ar, nao que ainda nao esta.

    Comeca com `no ar` ou diz `esta`/`ja`/`continua`/`segue no ar`.
    `nao esta no ar` nao conta.
    """
    sem = _NO_AR_NEGADO.sub(" ", s)
    if re.match(r"\s*no ar\b", sem):
        return True
    return re.search(r"\b(?:esta|ja|continua|segue) no ar\b", sem) is not None


def classificar_status(status: str) -> str:
    """Le a linha Status. `no ar` e terminal: ja publicado, nao e proximo.

    `proximo` ganha de `nao produzido` no mesmo texto (o rascunho do S01E12
    diz os dois). Avaliacao e fila sao em andamento, nao episodio novo e
    nao feito. Status sem classe continua ilegivel.
    """
    s = _sem_acento(status)
    if _episodio_no_ar(s):
        return NO_AR
    if re.search(r"\bproximo\b", s):
        return PROXIMO
    if "nao-produzido" in s or re.search(r"\bnao produzido\b", s):
        return NAO_PRODUZIDO
    if re.search(r"\bfeito\b", s) or "concluido" in s:
        return FEITO
    if any(marca in s for marca in ("em andamento", "na fila", "avaliacao")):
        return EM_ANDAMENTO
    if "publicado" in s and "nao publicado" not in s:
        return EM_ANDAMENTO
    raise Recusa(
        f"status ilegivel ({status!r}): sem classe clara o app nao inventa episodio"
    )


@dataclass(frozen=True)
class Episodio:
    temporada: int
    numero: int
    id: str
    status_linha: str
    classe: str
    texto: str
    caminho: str


def ler_temporada(pasta: str | None = None) -> list[Episodio]:
    pasta = pasta or pasta_temporada()
    if not os.path.isdir(pasta):
        raise Recusa(
            f"pasta da temporada ausente ({pasta}). "
            "Sem o segundo cerebro o app nao inventa episodio."
        )
    achados: list[Episodio] = []
    for nome in sorted(os.listdir(pasta)):
        m = _ARQ.match(nome)
        if not m:
            continue
        caminho = os.path.join(pasta, nome)
        texto = open(caminho, encoding="utf-8").read()
        st = _STATUS.search(texto)
        if not st:
            raise Recusa(
                f"{nome} sem linha Status: o app nao inventa o estado do episodio"
            )
        status = st.group(1).strip()
        temp, num = int(m.group(1)), int(m.group(2))
        achados.append(Episodio(
            temporada=temp, numero=num, id=f"s{temp:02d}e{num:02d}",
            status_linha=status, classe=classificar_status(status),
            texto=texto, caminho=caminho,
        ))
    if not achados:
        raise Recusa(
            f"nenhum sNNeNN.md em {pasta}: o app nao inventa episodio"
        )
    nums = [e.numero for e in achados]
    if len(nums) != len(set(nums)):
        raise Recusa(f"numero de episodio repetido em {pasta}")
    return sorted(achados, key=lambda e: e.numero)


def escolher(episodios: list[Episodio]) -> Episodio:
    """Unico geravel: status proximo e anterior feito ou em andamento.

    Anterior nao-produzido e lacuna: nao gera e nao pula para um numero maior.
    Se dois arquivos disserem proximo, fica so o mais cedo. Em andamento
    (avaliacao, na fila) nunca e gerado de novo. `no ar` tambem nao:
    ja foi publicado. Como anterior, conta como feito.
    """
    por = {e.numero: e for e in episodios}
    candidatos: list[Episodio] = []
    bloqueados: list[str] = []
    for e in episodios:
        if e.classe != PROXIMO:
            continue
        prev = por.get(e.numero - 1)
        if prev is None or prev.classe == NAO_PRODUZIDO:
            quem = "nao existe" if prev is None else f"{prev.id} esta nao-produzido"
            bloqueados.append(f"{e.id} (anterior {quem})")
            continue
        if prev.classe not in (FEITO, EM_ANDAMENTO, NO_AR):
            bloqueados.append(
                f"{e.id} (anterior {prev.id} esta {prev.classe}, ainda nao feito)"
            )
            continue
        candidatos.append(e)
    if not candidatos:
        detalhe = "; ".join(bloqueados) or "nenhum arquivo com status proximo"
        raise Recusa(
            "nenhum episodio geravel. So gero status proximo cujo anterior nao e "
            f"lacuna nao-produzido. Recuso pular: {detalhe}"
        )
    return candidatos[0]


def pode_gerar(episodio: Episodio) -> None:
    """Ultimo portao antes de qualquer geracao. Nunca o S01E11 e nunca lacuna."""
    if episodio.classe == NO_AR:
        raise Recusa(
            f"{episodio.id} ja esta no ar; nao gero e nao publico"
        )
    if episodio.id == "s01e11" or episodio.classe == EM_ANDAMENTO:
        raise Recusa(
            f"{episodio.id} esta em andamento; nao gero de novo e nao publico outra copia"
        )
    if episodio.classe == NAO_PRODUZIDO:
        raise Recusa(f"{episodio.id} e nao-produzido; nao gero lacuna")
    if episodio.classe != PROXIMO:
        raise Recusa(f"{episodio.id} nao e proximo ({episodio.classe})")


def _anterior(episodios: list[Episodio], episodio: Episodio) -> Episodio:
    for e in episodios:
        if e.numero == episodio.numero - 1:
            return e
    raise Recusa(f"{episodio.id} sem episodio anterior")


def contexto(episodios: list[Episodio], episodio: Episodio) -> str:
    anterior = _anterior(episodios, episodio)
    mapa = ", ".join(f"{e.id}={e.classe}" for e in episodios)
    return (
        f"Write only {episodio.id}. Status: proximo. "
        "Do not write a second episode in this run.\n"
        f"Status map: {mapa}\n"
        f"{anterior.id} is {anterior.classe}: continuity facts, not a new script. "
        "Do not republish it and do not open its ending.\n"
        "CONTINUITY FACTS (previous episode file):\n"
        f"{anterior.texto.strip()}\n\n"
        "DRAFT OUTLINE (this episode file, not a finished script):\n"
        f"{episodio.texto.strip()}\n"
    )


@dataclass(frozen=True)
class Preparo:
    pasta: str
    episodios: tuple[Episodio, ...]
    episodio: Episodio
    anterior: Episodio
    contexto: str
    tema: str

    def recibo(self) -> dict:
        return {
            "pasta": self.pasta,
            "id": self.episodio.id,
            "classe": self.episodio.classe,
            "anterior": self.anterior.id,
            "anterior_classe": self.anterior.classe,
            "publicado": False,
            "mapa": [{"id": e.id, "classe": e.classe} for e in self.episodios],
        }


def preparar_geracao(pasta: str | None = None) -> Preparo:
    pasta = pasta or pasta_temporada()
    episodios = ler_temporada(pasta)
    episodio = escolher(episodios)
    pode_gerar(episodio)
    anterior = _anterior(episodios, episodio)
    tema = f"{episodio.id} season outline"
    return Preparo(
        pasta=pasta, episodios=tuple(episodios), episodio=episodio,
        anterior=anterior, contexto=contexto(episodios, episodio), tema=tema,
    )


def relatorio(pasta: str | None = None) -> dict:
    """Leitura para o check: o que cada arquivo e, e se da para gerar um so."""
    pasta = pasta or pasta_temporada()
    try:
        episodios = ler_temporada(pasta)
    except Recusa as e:
        return {
            "ok": False, "pasta": pasta, "pode_gerar": False, "id": None,
            "classe": None, "publicou": False, "gerou": False, "terminou": False,
            "erro": str(e), "mapa": [],
        }
    mapa = [{"id": e.id, "classe": e.classe} for e in episodios]
    try:
        episodio = escolher(episodios)
        pode_gerar(episodio)
    except Recusa as e:
        return {
            "ok": False, "pasta": pasta, "pode_gerar": False, "id": None,
            "classe": None, "publicou": False, "gerou": False, "terminou": False,
            "erro": str(e), "mapa": mapa,
        }
    return {
        "ok": True, "pasta": pasta, "pode_gerar": True, "id": episodio.id,
        "classe": episodio.classe, "publicou": False, "gerou": False,
        "terminou": False, "erro": None, "mapa": mapa,
        "anterior": _anterior(episodios, episodio).id,
    }


def avaliar_saida(out_dir: str, esperado_id: str) -> dict:
    """Depois da geracao: terminou, foi o proximo certo, e nao publicou."""
    import json
    recibo_path = os.path.join(out_dir, "temporada.json")
    if not os.path.isdir(out_dir) or not os.path.exists(recibo_path):
        return {
            "terminou": False, "id": None, "id_certo": False, "publicou": False,
            "erro": f"geracao nao terminou: sem temporada.json em {out_dir}",
        }
    with open(recibo_path, encoding="utf-8") as f:
        recibo = json.load(f)
    gerado = recibo.get("id")
    publicou = bool(recibo.get("publicado"))
    certo = gerado == esperado_id
    erro = None
    if not certo:
        erro = f"episodio gerado {gerado} nao e o proximo {esperado_id}"
    elif publicou:
        erro = f"{gerado} foi marcado como publicado; este job nao publica"
    elif not os.path.exists(os.path.join(out_dir, "roteiro.json")):
        erro = f"{gerado} sem roteiro.json: geracao nao terminou"
    return {
        "terminou": erro is None, "id": gerado, "id_certo": certo,
        "publicou": publicou, "erro": erro,
    }


def linha_diario(rel: dict) -> str:
    from datetime import datetime
    try:
        from zoneinfo import ZoneInfo
        agora = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%H:%M BRT")
    except Exception:
        agora = "BRT"
    ep = rel.get("id") or "nenhum"
    erro = rel.get("erro") or "sem erro"
    publicou = "sim" if rel.get("publicou") else "nao"
    return (
        f"- {agora} · [grok] · check S01: leu {rel.get('pasta')}; "
        f"episodio {ep} ({rel.get('classe')}); "
        f"pode_gerar={rel.get('pode_gerar')}; terminou={rel.get('terminou')}; "
        f"publicou={publicou}; erro: {erro}.\n"
    )


def anexar_diario(caminho: str, rel: dict) -> None:
    os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
    with open(caminho, "a", encoding="utf-8") as f:
        f.write(linha_diario(rel))
