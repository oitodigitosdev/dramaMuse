"""Modelo da publicação: nenhuma mutação remota sem recibo vigente.

Duas checagens limitadas, dirigindo o código real de `publicar.py` e o
`Journal` real sobre uma pasta de episódio de verdade (recibo gerado por
`artifacts.snapshot`, como o `--verificar` grava):

- V1 (exaustiva): para cada posição de adulteração do episódio (vídeo,
  roteiro, manifesto, recibo, tentativa, bundle) × cada entrada de publicação
  (`publicar_episodio` agendado/rascunho e `agendar_rascunho` sobre rascunho já
  confirmado), nenhum `createPost`/`editPost` chega ao Buffer quando
  `artifacts.verified` falha naquele instante. O sha256 do `short.mp4` amarrado
  ao recibo é o que o `--verificar` aprovou.
- V2 (exaustiva): para cada estado de journal/remoto alcançável pelos caminhos
  reais (confirmado agendado/passado/sem horário/no ar/remoto `sent`/`sending`,
  incerto de criação, incerto de retirada, retirado) × desfecho do `deletePost`
  (ok/recusa/erro), a retirada nunca apaga post `sent`/`sending`, post que o
  journal diz `no_ar`, post com horário passado ou destino sem horário
  verificável, e não deixa o destino `retirado` nesses casos. Depois de
  `retirado`, nenhuma entrada (`publicar_episodio`, `agendar_rascunho`,
  `retirar_publicacao`) cria, edita ou apaga de novo; `deletePost` que apagou
  de fato exige journal `retirado` (senão a retirada some e o episódio volta a
  ser publicável).

O Buffer falso é o mesmo de `modelo_publicacao.py` (`BufferNaoDeterministico`),
para o modelo não inventar um provedor mais permissivo que o dos outros testes.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from dramamuse import artifacts, publicar
from dramamuse.journal_publicacao import Journal
from tests.formal.modelo_publicacao import (
    BufferNaoDeterministico,
    EstadoBuffer,
    _QuedaProcesso,
    _instalar_ambiente_modelo,
    _preparar_pasta_verificada,
)

S1 = "2099-01-01T21:00:00-03:00"
S_PASSADO = "2020-01-01T21:00:00-03:00"


class Violacao(AssertionError):
    def __init__(self, invariante: str, detalhe: str, passos: tuple[str, ...]):
        self.invariante = invariante
        self.detalhe = detalhe
        trace = "\n".join(f"  {i}. {p}" for i, p in enumerate(passos, 1))
        self.contraexemplo = f"{invariante}: {detalhe}\npassos:\n{trace}"
        super().__init__(self.contraexemplo)


class BufferEspiao(BufferNaoDeterministico):
    """Registra cada mutação remota e confere o recibo no instante da chamada."""

    def __init__(self, estado: EstadoBuffer, pasta: str) -> None:
        super().__init__(estado)
        self.pasta = pasta
        self.criacoes: list[dict] = []
        self.edicoes: list[dict] = []
        self.apagadas: list[dict] = []
        self.violacoes: list[Violacao] = []
        self.passos: list[str] = []

    def _recibo_confere(self) -> bool:
        """Oráculo independente de `artifacts.verified` (não usa `_conferir_vinculo`).

        A publicação só pode sair quando o recibo aprovado ainda descreve os bytes
        que estão na pasta: mesmo inventário e o sha256 do `short.mp4`.
        """
        try:
            recibo = json.loads((Path(self.pasta) / "verificacao.json").read_text())
            return (recibo.get("state") == "approved" and recibo.get("ok") is True
                    and recibo.get("short_sha256") == artifacts.sha(Path(self.pasta) / "short.mp4")
                    and recibo.get("inventory") == artifacts.inventory(Path(self.pasta)))
        except (OSError, ValueError, RuntimeError, KeyError):
            return False

    def _conferir_recibo(self) -> None:
        if not self._recibo_confere():
            self.violacoes.append(Violacao(
                "V1",
                f"{self.passos[-1] if self.passos else '?'}: createPost/editPost com o "
                "inventário ou o sha256 do short.mp4 diferente do recibo aprovado",
                tuple(self.passos)))

    def _conferir_forma(self, wire: dict[str, Any]) -> None:
        if "id" in wire:  # editPost
            ok = bool(wire.get("dueAt")) and wire.get("saveToDraft") is False
            rotulo = "edit"
        else:
            ok = bool(wire.get("dueAt")) != bool(wire.get("saveToDraft"))
            rotulo = "create"
        if not ok:
            self.violacoes.append(Violacao(
                "V4",
                f"{rotulo} sem horário explícito XOR rascunho: dueAt="
                f"{wire.get('dueAt')!r} saveToDraft={wire.get('saveToDraft')!r}",
                tuple(self.passos)))

    def criar_post(self, token: str, wire: dict[str, Any]) -> dict[str, Any]:
        self._conferir_recibo()
        self._conferir_forma(wire)
        service = next(iter(wire["metadata"]))
        post = super().criar_post(token, wire)
        self.criacoes.append({"servico": service, "wire": json.loads(json.dumps(wire))})
        return post

    def editar_post(self, token: str, wire: dict[str, Any]) -> dict[str, Any]:
        self._conferir_recibo()
        self._conferir_forma(wire)
        post = super().editar_post(token, wire)
        self.edicoes.append({"wire": json.loads(json.dumps(wire))})
        return post

    def graphql(self, token: str, query: str, variaveis: dict[str, Any] | None = None) -> dict[str, Any]:
        if "deletePost" not in query:
            return super().graphql(token, query, variaveis)
        post_id = (variaveis or {})["input"]["id"]
        alvo = next((p for ps in self._posts.values() for p in ps if p.post_id == post_id), None)
        status = alvo.status if alvo is not None else None
        due = alvo.due_at if alvo is not None else None
        resposta = super().graphql(token, query, variaveis)
        apagou = isinstance(resposta.get("deletePost"), dict) and \
            resposta["deletePost"].get("id") == post_id
        self.apagadas.append({"post_id": post_id, "status_antes": status,
                              "due_antes": due, "apagou": apagou})
        return resposta


def _pasta_aprovada(pasta: Path) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    _preparar_pasta_verificada(pasta)


# --- V1: posições de adulteração -------------------------------------------
def _reverificar(pasta: Path) -> None:
    """Re-verificação legítima: tentativa nova, mesmo inventário e mesmo vídeo."""
    import hashlib

    attempt = artifacts.invalidate(pasta, "in_progress")
    _bundle, identity = artifacts.snapshot(pasta)
    artifacts.atomic_json(pasta / "verificacao.json", {
        **identity,
        "schema": 2,
        "attempt": attempt,
        "policy": artifacts.POLICY,
        "state": "approved",
        "ok": True,
        "perfil": "en_folclore",
        "short_sha256": hashlib.sha256((pasta / "short.mp4").read_bytes()).hexdigest(),
    })


def _adulterar_short(pasta: Path) -> None:
    (pasta / "short.mp4").write_bytes(b"outro render")


def _adulterar_roteiro(pasta: Path) -> None:
    dado = json.loads((pasta / "roteiro.json").read_text())
    dado["metadados"]["titulo_post"] = "outro titulo"
    (pasta / "roteiro.json").write_text(json.dumps(dado))


def _adulterar_manifesto(pasta: Path) -> None:
    dado = json.loads((pasta / "manifesto.json").read_text())
    dado["perfil"] = "pt_40s"
    (pasta / "manifesto.json").write_text(json.dumps(dado))


def _apagar_recibo(pasta: Path) -> None:
    (pasta / "verificacao.json").unlink()


def _recibo_sem_ok(pasta: Path) -> None:
    dado = json.loads((pasta / "verificacao.json").read_text())
    dado["ok"] = False
    artifacts.atomic_json(pasta / "verificacao.json", dado)


def _trocar_attempt(pasta: Path) -> None:
    artifacts.atomic_json(pasta / ".verificacao-attempt.json", {"attempt": "outra-tentativa"})


def _apagar_bundle(pasta: Path) -> None:
    recibo = json.loads((pasta / "verificacao.json").read_text())
    shutil.rmtree(pasta.parent / ".bundles" / recibo["bundle"])


def _adulterar_bundle(pasta: Path) -> None:
    recibo = json.loads((pasta / "verificacao.json").read_text())
    bundle = pasta.parent / ".bundles" / recibo["bundle"]
    with open(bundle / "short.mp4", "ab") as f:
        f.write(b"x")


def _adulterar_sha_do_recibo(pasta: Path) -> None:
    dado = json.loads((pasta / "verificacao.json").read_text())
    dado["short_sha256"] = "0" * 64
    artifacts.atomic_json(pasta / "verificacao.json", dado)


ADULTERACOES = {
    "intacta": lambda pasta: None,
    "short_mp4": _adulterar_short,
    "roteiro": _adulterar_roteiro,
    "manifesto": _adulterar_manifesto,
    "recibo_apagado": _apagar_recibo,
    "recibo_sem_ok": _recibo_sem_ok,
    "tentativa_trocada": _trocar_attempt,
    "bundle_apagado": _apagar_bundle,
    "bundle_alterado": _adulterar_bundle,
    "sha_do_recibo": _adulterar_sha_do_recibo,
    "reverificado": _reverificar,
}

ENTRADAS = (
    "agendado",
    "rascunho",
    "agendar_rascunho",
)


def _rodar_entrada(pasta: Path, entrada: str, passo: str,
                   *, posts_iniciais: dict[str, list] | None = None
                   ) -> tuple[BufferEspiao, BaseException | None]:
    buf = BufferEspiao(EstadoBuffer.vazio(("youtube",)), str(pasta))
    if posts_iniciais is not None:
        buf._posts = {s: list(ps) for s, ps in posts_iniciais.items()}
    buf.passos.append(passo)
    erro: BaseException | None = None
    with _instalar_ambiente_modelo(pasta, buf):
        try:
            if entrada == "agendado":
                publicar.publicar_episodio(str(pasta), servicos=["youtube"], agendar=S1)
            elif entrada == "rascunho":
                publicar.publicar_episodio(str(pasta), servicos=["youtube"], rascunho=True)
            elif entrada == "agendar_rascunho":
                publicar.agendar_rascunho(str(pasta), ["youtube"], S1)
            else:
                raise AssertionError(f"entrada desconhecida: {entrada}")
        except (_QuedaProcesso, RuntimeError, OSError, ValueError) as exc:
            erro = exc
    return buf, erro


def checar_adulteracoes(raiz: Path) -> dict[str, tuple[BufferEspiao, BaseException | None]]:
    resultados: dict[str, tuple[BufferEspiao, BaseException | None]] = {}
    for nome_adulteracao, adulterar in ADULTERACOES.items():
        for entrada in ENTRADAS:
            pasta = raiz / f"{nome_adulteracao}-{entrada}" / "ep"
            _pasta_aprovada(pasta)
            posts_iniciais: dict[str, list] | None = None
            if entrada == "agendar_rascunho":
                buf_rascunho = _confirmar(pasta, agendar=None, rascunho=True)
                posts_iniciais = buf_rascunho._posts
            adulterar(pasta)
            buf, erro = _rodar_entrada(
                pasta, entrada, f"{nome_adulteracao}/{entrada}",
                posts_iniciais=posts_iniciais,
            )
            resultados[f"{nome_adulteracao}/{entrada}"] = (buf, erro)
            for violacao in buf.violacoes:
                raise violacao
    return resultados


# --- V2: estados de retirada -----------------------------------------------
def _confirmar(pasta: Path, *, agendar: str | None = S1, rascunho: bool = False,
               editorial: str = "agendado") -> BufferEspiao:
    buf = BufferEspiao(EstadoBuffer.vazio(("youtube",)), str(pasta))
    with _instalar_ambiente_modelo(pasta, buf):
        if agendar:
            # Historico: cria com o relogio uma hora antes do alvo, sem olhar o
            # relogio real; assim o horario fica futuro na criacao e passado depois.
            alvo = datetime.fromisoformat(agendar.replace("Z", "+00:00"))
            with patch.object(publicar, "_agora",
                              lambda: alvo - timedelta(hours=1)):
                publicar.publicar_episodio(str(pasta), servicos=["youtube"],
                                           agendar=agendar, rascunho=rascunho)
        else:
            publicar.publicar_episodio(str(pasta), servicos=["youtube"],
                                       agendar=agendar, rascunho=rascunho)
    if editorial != "agendado":
        j = Journal(str(pasta))
        post = j.operation["destinos"]["youtube"]["estado"]["post"]
        post["estado_editorial"] = editorial
        j.save()
    return buf


def _sem_horario(pasta: Path) -> None:
    j = Journal(str(pasta))
    op = j.operation
    op["intencao"]["schedule"] = None
    op["intencao_sha256"] = artifacts.digest(op["intencao"])
    op["destinos"]["youtube"]["estado"]["post"]["dueAt"] = None
    j.save()


def _incerto_de_criacao(pasta: Path) -> None:
    buf = BufferEspiao(EstadoBuffer.vazio(("youtube",)), str(pasta))
    buf.plano_create["youtube"] = "erro_rede_com_post"
    with _instalar_ambiente_modelo(pasta, buf):
        try:
            publicar.publicar_episodio(str(pasta), servicos=["youtube"], agendar=S1)
        except RuntimeError:
            pass


def _incerto_de_retirada(pasta: Path) -> None:
    _confirmar(pasta)
    buf, _servicos = _buffer_do_journal(pasta)
    buf.plano_retirar["youtube"] = "erro"
    with _instalar_ambiente_modelo(pasta, buf):
        try:
            publicar.retirar_publicacao(str(pasta), "retirada do modelo")
        except RuntimeError:
            pass


def _retirado(pasta: Path) -> None:
    _confirmar(pasta)
    buf, _servicos = _buffer_do_journal(pasta)
    with _instalar_ambiente_modelo(pasta, buf):
        publicar.retirar_publicacao(str(pasta), "retirada do modelo")


# (preparar, status remoto quando difere do journal)
ESTADOS_RETIRADA = {
    "confirmado_agendado": (lambda pasta: _confirmar(pasta), None),
    "confirmado_passado": (lambda pasta: _confirmar(pasta, agendar=S_PASSADO), None),
    "confirmado_sem_horario": (lambda pasta: (_confirmar(pasta), _sem_horario(pasta)), None),
    "confirmado_no_ar_no_journal": (lambda pasta: _confirmar(pasta, editorial="no_ar"), None),
    "confirmado_remoto_sent": (lambda pasta: _confirmar(pasta), "sent"),
    "confirmado_remoto_sending": (lambda pasta: _confirmar(pasta), "sending"),
    "incerto_de_criacao": (_incerto_de_criacao, None),
    "incerto_de_retirada": (_incerto_de_retirada, None),
    "retirado": (_retirado, None),
}

PLANOS_RETIRADA = ("ok", "recusado", "erro")


def _buffer_do_journal(pasta: Path, status_remoto: str | None = None
                       ) -> tuple[BufferEspiao, list[str]]:
    """Reconstrói o remoto a partir do journal (mesmo id/canal/horário)."""
    from tests.formal.modelo_publicacao import PostBuffer

    buf = BufferEspiao(EstadoBuffer.vazio(("youtube",)), str(pasta))
    j = Journal(str(pasta))
    if not j.data:
        return buf, []
    servicos = list(j.operation["destinos"])
    for service in servicos:
        dest = j.operation["destinos"][service]
        estado = dest["estado"]
        post = estado.get("post") or {}
        post_id = post.get("id") or estado.get("post_id")
        if not post_id:
            continue
        due = post.get("dueAt") or dest.get("agendamento", {}).get("dueAt")
        status = status_remoto or "scheduled"
        buf._posts[service] = [PostBuffer(str(post_id), service, status, due,
                                          str(j.operation["intencao"]["templates"][service]["text"]),
                                          status, due, True)]
    return buf, servicos


def _retirada(pasta: Path, plano: str, status_remoto: str | None = None) -> BufferEspiao:
    buf, servicos = _buffer_do_journal(pasta, status_remoto)
    for service in servicos:
        buf.plano_retirar[service] = plano
    with _instalar_ambiente_modelo(pasta, buf):
        try:
            publicar.retirar_publicacao(str(pasta), "retirada do modelo")
        except (RuntimeError, OSError, ValueError):
            pass
    return buf


def _mutacoes(buf: BufferEspiao) -> int:
    return len(buf.criacoes) + len(buf.edicoes) + sum(1 for a in buf.apagadas if a["apagou"])


def checar_retiradas(raiz: Path) -> dict[str, BufferEspiao]:
    vistos: dict[str, BufferEspiao] = {}
    for nome_estado, (preparar, status_remoto) in ESTADOS_RETIRADA.items():
        for plano in PLANOS_RETIRADA:
            chave = f"{nome_estado}/{plano}"
            pasta = raiz / "retirada" / f"{nome_estado}-{plano}" / "ep"
            pasta.mkdir(parents=True, exist_ok=True)
            _pasta_aprovada(pasta)
            preparar(pasta)
            j = Journal(str(pasta))
            if not j.data:
                raise AssertionError(f"{chave}: estado sem journal")
            dest = j.operation["destinos"]["youtube"]["estado"]
            remoto = _buffer_do_journal(pasta, status_remoto)[0]
            remoto_antes = remoto._posts.get("youtube")
            buf = _retirada(pasta, plano, status_remoto)
            for violacao in buf.violacoes:
                raise violacao
            j_depois = Journal(str(pasta))
            dest_depois = j_depois.operation["destinos"]["youtube"]["estado"]
            remoto_original = remoto_antes[0] if remoto_antes else None
            # V2: nada apagado quando o remoto está enviado, o journal diz
            # `no_ar`, o horário passou ou não há horário verificável.
            sent = remoto_original is not None and remoto_original.status in {"sent", "sending"}
            no_ar = nome_estado == "confirmado_no_ar_no_journal"
            passado = remoto_original is not None and remoto_original.due_at == S_PASSADO
            sem_horario = (nome_estado == "confirmado_sem_horario")
            apagou = any(a["apagou"] for a in buf.apagadas)
            if sent or no_ar or passado or sem_horario:
                if apagou:
                    raise Violacao(
                        "V2",
                        f"{chave}: deletePost apagou post sent={sent} no_ar={no_ar} "
                        f"passado={passado} sem_horario={sem_horario}",
                        (chave,))
                if dest_depois["tipo"] == "retirado":
                    raise Violacao(
                        "V2", f"{chave}: destino virou retirado sem poder apagar", (chave,))
            # V3: retirado é terminal. Uma retirada que apagou no remoto sem
            # gravar `retirado` também perde a terminalidade (o episódio volta
            # a ser publicável com o post antigo apagado).
            if apagou and dest_depois["tipo"] != "retirado":
                raise Violacao(
                    "V3",
                    f"{chave}: deletePost apagou o post mas o journal ficou "
                    f"{dest_depois['tipo']!r}, não 'retirado'",
                    (chave,))
            if dest_depois["tipo"] == "retirado" or dest["tipo"] == "retirado":
                depois = BufferEspiao(EstadoBuffer.vazio(("youtube",)), str(pasta))
                depois._posts = {s: list(ps) for s, ps in buf._posts.items()}
                with _instalar_ambiente_modelo(pasta, depois):
                    for entrada in ({"agendar": S1}, {"rascunho": True}):
                        try:
                            publicar.publicar_episodio(str(pasta), servicos=["youtube"], **entrada)
                        except (RuntimeError, OSError, ValueError):
                            pass
                    try:
                        publicar.agendar_rascunho(str(pasta), ["youtube"], S1)
                    except (RuntimeError, OSError, ValueError):
                        pass
                    else:
                        raise Violacao(
                            "V3",
                            f"{chave}: agendar_rascunho não recusou episódio retirado",
                            (chave,))
                    try:
                        publicar.retirar_publicacao(str(pasta), "repetida")
                    except (RuntimeError, OSError, ValueError):
                        pass
                if _mutacoes(depois):
                    raise Violacao(
                        "V3",
                        f"{chave}: episódio retirado voltou a mutar o remoto: "
                        f"criacoes={len(depois.criacoes)} edicoes={len(depois.edicoes)} "
                        f"apagadas={[a for a in depois.apagadas if a['apagou']]}",
                        (chave,))
            vistos[chave] = buf
    return vistos
