"""Verificador de estados explícito (BFS limitada) para publicação e agendamento.

Modelo 1: dirige a classe real `Journal` e as funções reais de `publicar.py`
(`publicar_episodio`, `reconciliar_publicacao`, `retirar_publicacao`) e
`auto_agendar` sobre uma pasta temporária com Buffer falso não determinístico.

Modelo 2: explora todos os entrelaçamentos de dois processos de `auto_agendar`
com passos atômicos mapeados para o código real; a presença da trava vem da
inspeção real de `auto_agendar.agendar` e `_trava_agenda`.
"""
from __future__ import annotations

import ast
import collections
import contextlib
from dataclasses import dataclass, field
from datetime import datetime
import fcntl
import hashlib
import inspect
import json
import os
from pathlib import Path
import tempfile
import textwrap
import threading
from typing import Any

from dramamuse import artifacts, auto_agendar, publicar
from dramamuse.journal_publicacao import Journal, _validate

S1 = "2099-01-01T21:00:00-03:00"
S2 = "2099-01-02T08:30:00-03:00"
AGORA_MODELO = datetime(2099, 1, 1, 10, 0, tzinfo=publicar.FUSO_PADRAO)

META_FIXTURE = {
    "titulo_post": "The lantern on the river road",
    "descricao": "A short folklore tale for offline verification.",
    "hashtags": ["#horror", "#folklore"],
}


class _QuedaProcesso(BaseException):
    """Simula queda abrupta (SIGKILL/SystemExit) no meio de uma mutação."""


@dataclass(frozen=True)
class PostBuffer:
    post_id: str
    service: str
    status: str
    due_at: str | None
    text: str
    expected_status: str
    expected_due: str | None
    ativo: bool = True


@dataclass(frozen=True)
class EstadoBuffer:
    posts: tuple[tuple[str, tuple[PostBuffer, ...]], ...]
    criacoes_aceitas: tuple[tuple[str, int], ...]
    proximo_seq: int

    @classmethod
    def vazio(cls, servicos: tuple[str, ...]) -> EstadoBuffer:
        return cls(
            posts=tuple((s, ()) for s in servicos),
            criacoes_aceitas=tuple((s, 0) for s in servicos),
            proximo_seq=1,
        )

    def posts_de(self, service: str) -> tuple[PostBuffer, ...]:
        return dict(self.posts).get(service, ())

    def ativos_de(self, service: str) -> tuple[PostBuffer, ...]:
        return tuple(p for p in self.posts_de(service) if p.ativo)

    def criacoes_de(self, service: str) -> int:
        return dict(self.criacoes_aceitas).get(service, 0)


class BufferNaoDeterministico:
    """Buffer falso mutável restaurado a partir de um `EstadoBuffer` a cada passo."""

    def __init__(self, estado: EstadoBuffer) -> None:
        self._posts: dict[str, list[PostBuffer]] = {
            s: list(ps) for s, ps in estado.posts
        }
        self._criacoes: dict[str, int] = dict(estado.criacoes_aceitas)
        self._seq = estado.proximo_seq
        self.plano_host: str = "ok"
        self.plano_create: dict[str, str] = {}
        self.plano_edit: dict[str, str] = {}
        self.plano_reconciliar: dict[str, str] = {}
        self.plano_retirar: dict[str, str] = {}
        self.crash_after_create_service: str | None = None

    def snapshot(self) -> EstadoBuffer:
        return EstadoBuffer(
            posts=tuple((s, tuple(self._posts.get(s, ()))) for s in sorted(self._posts)),
            criacoes_aceitas=tuple((s, self._criacoes.get(s, 0)) for s in sorted(self._criacoes)),
            proximo_seq=self._seq,
        )

    def host_verified(self, path: str, sha: str) -> publicar.HostedMedia:
        if self.plano_host == "falha":
            raise RuntimeError("host indisponivel (modelo)")
        return publicar.HostedMedia(sha, "v-modelo", "https://offline.invalid/video.mp4")

    def criar_post(self, token: str, wire: dict[str, Any]) -> dict[str, Any]:
        service = next(iter(wire["metadata"]))
        modo = self.plano_create.get(service, "ok")
        if modo == "crash_antes":
            raise _QuedaProcesso("queda antes do createPost remoto")
        if modo == "recusado":
            raise publicar.BufferRecusou(f"Buffer: {service} recusou sem criar")
        if modo == "erro_rede_sem_post":
            raise TimeoutError("timeout antes de criar post")

        post_id = f"p-{service}-{self._seq}"
        self._seq += 1
        status = "draft" if wire.get("saveToDraft") else "scheduled"
        due_at = wire.get("dueAt")
        text = wire["text"]

        if modo == "erro_rede_com_post":
            self._posts.setdefault(service, []).append(
                PostBuffer(post_id, service, status, due_at, text, status, due_at, True)
            )
            self._criacoes[service] = self._criacoes.get(service, 0) + 1
            raise TimeoutError("post criado mas resposta perdida")

        if modo == "status_inesperado":
            self._posts.setdefault(service, []).append(
                PostBuffer(post_id, service, "error", None, text, status, due_at, True)
            )
            self._criacoes[service] = self._criacoes.get(service, 0) + 1
            return {
                "id": post_id,
                "text": text,
                "channelId": wire["channelId"],
                "status": "error",
                "dueAt": None,
            }

        self._posts.setdefault(service, []).append(
            PostBuffer(post_id, service, status, due_at, text, status, due_at, True)
        )
        self._criacoes[service] = self._criacoes.get(service, 0) + 1
        if modo == "crash_depois":
            self.crash_after_create_service = service
        return {
            "id": post_id,
            "text": text,
            "channelId": wire["channelId"],
            "status": status,
            "dueAt": due_at,
        }

    def consultar_post(self, token: str, post_id: str) -> dict[str, Any]:
        alvo: PostBuffer | None = None
        for ps in self._posts.values():
            for p in ps:
                if p.post_id == post_id:
                    alvo = p
                    break
        if alvo is None or not alvo.ativo:
            raise publicar.BufferPostNaoEncontrado(f"post {post_id} nao encontrado")
        modo = self.plano_reconciliar.get(alvo.service, "ok")
        if modo == "erro":
            raise TimeoutError("consulta remota falhou")
        if modo == "divergente":
            return {
                "id": alvo.post_id,
                "channelId": {"youtube": "yt1", "instagram": "ig1", "tiktok": "tt1"}[alvo.service],
                "channelService": alvo.service,
                "status": "error",
                "dueAt": alvo.due_at,
                "text": alvo.text,
                "assets": [{"source": "https://offline.invalid/video.mp4", "type": "video"}],
            }
        # Cooperativo: se havia status inesperado/em edicao, estabiliza no estado esperado.
        return {
            "id": alvo.post_id,
            "channelId": {"youtube": "yt1", "instagram": "ig1", "tiktok": "tt1"}[alvo.service],
            "channelService": alvo.service,
            "status": alvo.expected_status,
            "dueAt": alvo.expected_due,
            "text": alvo.text,
            "assets": [{"source": "https://offline.invalid/video.mp4", "type": "video"}],
        }

    def editar_post(self, token: str, wire: dict[str, Any]) -> dict[str, Any]:
        post_id = wire["id"]
        service = None
        for s, ps in self._posts.items():
            for i, p in enumerate(ps):
                if p.post_id == post_id and p.ativo:
                    service = s
                    modo = self.plano_edit.get(s, "ok")
                    if modo == "crash_antes":
                        raise _QuedaProcesso("queda antes do editPost remoto")
                    if modo == "crash_depois":
                        ps[i] = PostBuffer(
                            p.post_id, s, "scheduled", wire["dueAt"], p.text, "scheduled", wire["dueAt"], True
                        )
                        raise _QuedaProcesso("queda apos editPost remoto antes de confirmar")
                    if modo == "erro_rede":
                        # Post pode ja ter sido atualizado antes do timeout.
                        ps[i] = PostBuffer(
                            p.post_id, s, "scheduled", wire["dueAt"], p.text, "scheduled", wire["dueAt"], True
                        )
                        raise TimeoutError("timeout em editPost")
                    ps[i] = PostBuffer(
                        p.post_id, s, "scheduled", wire["dueAt"], p.text, "scheduled", wire["dueAt"], True
                    )
                    return {
                        "id": p.post_id,
                        "channelId": {"youtube": "yt1", "instagram": "ig1", "tiktok": "tt1"}[s],
                        "status": "scheduled",
                        "dueAt": wire["dueAt"],
                    }
        raise RuntimeError(f"post {post_id} ausente para editPost ({service})")

    def graphql(self, token: str, query: str, variaveis: dict[str, Any] | None = None) -> dict[str, Any]:
        if "deletePost" in query:
            post_id = (variaveis or {})["input"]["id"]
            for s, ps in self._posts.items():
                for i, p in enumerate(ps):
                    if p.post_id == post_id and p.ativo:
                        modo = self.plano_retirar.get(s, "ok")
                        if modo == "erro":
                            raise TimeoutError("falha de rede em deletePost")
                        if modo == "recusado":
                            return {"deletePost": {"message": "delete recusado pelo Buffer"}}
                        ps[i] = PostBuffer(
                            p.post_id,
                            s,
                            p.status,
                            p.due_at,
                            p.text,
                            p.expected_status,
                            p.expected_due,
                            ativo=False,
                        )
                        return {"deletePost": {"id": post_id}}
            return {"deletePost": {"message": "post nao encontrado"}}
        raise AssertionError(f"query inesperada no modelo: {query}")


@dataclass(frozen=True)
class NoModelo1:
    journal_json: str | None
    buffer: EstadoBuffer
    draft: bool
    schedule: str | None
    perda_sem_id: frozenset[str]
    profundidade: int
    rastro: tuple[str, ...] = ()


@dataclass
class Violacao:
    invariante: str
    descricao: str
    contraexemplo: tuple[str, ...]


@dataclass
class ResultadoModelo1:
    estados_explorados: int
    transicoes_executadas: int
    violacoes: dict[str, Violacao] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.violacoes


def _preparar_pasta_verificada(pasta: Path, ep_id: str = "s01e21") -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": ep_id}), encoding="utf-8")
    (pasta / "short.mp4").write_bytes(b"video-modelo")
    (pasta / "roteiro.json").write_text(json.dumps({"metadados": META_FIXTURE}), encoding="utf-8")
    (pasta / "manifesto.json").write_text(
        json.dumps({"perfil": "en_folclore", "trilha": None,
                    "renderer": "remotion_m4"}), encoding="utf-8"
    )
    artifacts.record_render_rights(pasta, None)
    attempt = artifacts.invalidate(pasta, "in_progress")
    _bundle, identity = artifacts.snapshot(pasta)
    artifacts.atomic_json(
        pasta / "verificacao.json",
        {
            **identity,
            "schema": 2,
            "attempt": attempt,
            "policy": artifacts.POLICY,
            "state": "approved",
            "ok": True,
            "perfil": "en_folclore",
            "short_sha256": hashlib.sha256(b"video-modelo").hexdigest(),
            "checagens": [{"nome": "duracao", "ok": True, "valor": "60s", "esperado": "60s"}],
        },
    )


def _chave_canonica(
    journal_json: str | None,
    buffer: EstadoBuffer,
    servicos: tuple[str, ...],
    perda_sem_id: frozenset[str],
    draft: bool,
) -> tuple[Any, ...]:
    if journal_json is None:
        return ("SEM_JOURNAL", draft, buffer.posts, buffer.criacoes_aceitas)
    dado = json.loads(journal_json)
    op = dado["operacoes"][0]
    intencao = op["intencao"]
    destinos_key = []
    for s in servicos:
        dest = op["destinos"][s]
        est = dest["estado"]
        tipo = est["tipo"]
        post = est.get("post") or {}
        tentativas = dest.get("tentativas") or []
        ultima_acao = tentativas[-1].get("acao") if tentativas else None
        post_id_conhecido = bool(post.get("id") or est.get("post_id"))
        destinos_key.append(
            (
                s,
                tipo,
                post_id_conhecido,
                post.get("estado_editorial"),
                bool(post.get("dueAt")),
                ultima_acao,
                "agendamento" in dest,
            )
        )
    buf_key = tuple(
        (
            s,
            tuple((p.status, p.due_at is not None, p.ativo) for p in buffer.posts_de(s)),
            buffer.criacoes_de(s),
        )
        for s in servicos
    )
    return (
        "COM_JOURNAL",
        dado.get("resumo"),
        bool(intencao.get("draft")),
        intencao.get("schedule") is not None,
        "hosted" in op,
        tuple(destinos_key),
        buf_key,
        tuple(sorted(perda_sem_id)),
    )


def _carregar_disco(journal_path: Path) -> str | None:
    if not journal_path.is_file():
        return None
    return journal_path.read_text(encoding="utf-8")


def _checar_invariantes_estado(
    no: NoModelo1,
    servicos: tuple[str, ...],
    out_dir: Path,
    ep_dir: Path,
    violacoes: dict[str, Violacao],
) -> None:
    # I1: nunca dois posts reais no Buffer para o mesmo destino.
    for s in servicos:
        criacoes = no.buffer.criacoes_de(s)
        ativos = no.buffer.ativos_de(s)
        if criacoes > 1 or len(ativos) > 1:
            violacoes.setdefault(
                "I1",
                Violacao(
                    "I1",
                    f"Buffer recebeu {criacoes} criacoes ({len(ativos)} ativos) em {s}",
                    no.rastro,
                ),
            )

    if no.journal_json is None:
        return

    raw = json.loads(no.journal_json)
    # I3: todo journal gravado e valido (_validate) e relido igual apos queda (se nao tentando).
    try:
        _validate(raw)
    except Exception as exc:
        violacoes.setdefault(
            "I3",
            Violacao("I3", f"journal invalido em _validate: {exc}", no.rastro),
        )
        return

    op = raw["operacoes"][0]
    destinos = op["destinos"]
    intencao = op["intencao"]
    tem_tentando = any(d["estado"]["tipo"] == "tentando" for d in destinos.values())
    if not tem_tentando:
        reloaded = Journal(str(ep_dir))
        if reloaded.data != raw:
            violacoes.setdefault(
                "I3",
                Violacao("I3", "reload alterou journal sem destino tentando", no.rastro),
            )

    # I2: resumo confirmado/AGENDADO so se cada destino tem post observado.
    resumo = raw.get("resumo")
    resumos_confirmados = {"agendado", "rascunho", "no_ar", "aceito"}
    if resumo in resumos_confirmados:
        for s, dest in destinos.items():
            est = dest["estado"]
            if est["tipo"] != "confirmado":
                violacoes.setdefault(
                    "I2",
                    Violacao(
                        "I2",
                        f"resumo={resumo!r} com destino {s} em {est['tipo']!r}",
                        no.rastro,
                    ),
                )
    for s, dest in destinos.items():
        est = dest["estado"]
        if est["tipo"] == "confirmado":
            post_journal = est.get("post") or {}
            post_id = post_journal.get("id")
            ativos = no.buffer.ativos_de(s)
            if not any(p.post_id == post_id for p in ativos):
                violacoes.setdefault(
                    "I2",
                    Violacao(
                        "I2",
                        f"destino {s} confirmado (post_id={post_id}) sem post ativo no Buffer",
                        no.rastro,
                    ),
                )
            editorial = post_journal.get("estado_editorial")
            # Status/horario observados: o fallback "aceito" e o que a forma antiga gravava.
            if editorial not in {"rascunho", "agendado", "no_ar"}:
                violacoes.setdefault(
                    "I2",
                    Violacao(
                        "I2",
                        f"destino {s} confirmado sem status observado "
                        f"(estado_editorial={editorial!r})",
                        no.rastro,
                    ),
                )
                continue
            if editorial == "rascunho" and post_journal.get("dueAt"):
                violacoes.setdefault(
                    "I2",
                    Violacao(
                        "I2",
                        f"destino {s} confirmado como rascunho com dueAt "
                        f"{post_journal.get('dueAt')!r}",
                        no.rastro,
                    ),
                )
            elif editorial == "agendado":
                esperado = (dest.get("agendamento") or {}).get("dueAt") or intencao.get("schedule")
                if not publicar._same_schedule(post_journal.get("dueAt"), esperado):
                    violacoes.setdefault(
                        "I2",
                        Violacao(
                            "I2",
                            f"destino {s} confirmado com dueAt "
                            f"{post_journal.get('dueAt')!r} != intencao {esperado!r}",
                            no.rastro,
                        ),
                    )

    # I5: retirado nao volta a contar em auto_agendar.horarios_ocupados nem vira confirmado sem prepare.
    retirados = [s for s, d in destinos.items() if d["estado"]["tipo"] == "retirado"]
    if retirados:
        if all(d["estado"]["tipo"] == "retirado" for d in destinos.values()):
            ocupados = auto_agendar.horarios_ocupados(str(out_dir))
            if ocupados:
                violacoes.setdefault(
                    "I5",
                    Violacao(
                        "I5",
                        f"episodio totalmente retirado ainda ocupa horario em auto_agendar: {ocupados}",
                        no.rastro,
                    ),
                )
        else:
            # Mesmo parcial, todo horario que _agendas_do_journal afirma precisa pertencer
            # a um destino ainda ativo (outro destino pode compartilhar o mesmo slot).
            agendas = auto_agendar._agendas_do_journal(raw)
            legitimos: set[object] = set()
            for s, d in destinos.items():
                if d["estado"]["tipo"] == "retirado":
                    continue
                post = d["estado"].get("post") or {}
                legitimos.add(post.get("dueAt"))
                agendamento = d.get("agendamento")
                if isinstance(agendamento, dict):
                    legitimos.add(agendamento.get("dueAt"))
                registro = (raw.get("posts") or {}).get(s)
                if isinstance(registro, dict):
                    legitimos.add(registro.get("dueAt"))
            legitimos.add(op["intencao"].get("schedule"))
            for valor in agendas:
                if valor not in legitimos:
                    violacoes.setdefault(
                        "I5",
                        Violacao(
                            "I5",
                            f"destino retirado vazou horario {valor!r} em _agendas_do_journal",
                            no.rastro,
                        ),
                    )


def _instalar_ambiente_modelo(ep_dir: Path, buf: BufferNaoDeterministico) -> contextlib.ExitStack:
    stack = contextlib.ExitStack()
    # Garante isolamento de env vars e nenhuma chamada HTTP real.
    env_orig = {
        k: os.environ.get(k)
        for k in (
            "DRAMAMUSE_PERFIL",
            "BUFFER_API_KEY",
            "BUFFER_CHANNEL_YOUTUBE",
            "BUFFER_CHANNEL_INSTAGRAM",
            "BUFFER_CHANNEL_TIKTOK",
            "BUFFER_ORG",
            "DRAMAMUSE_AUTO_AGENDAR",
            "DRAMAMUSE_LIBERACOES_MIN",
        )
    }

    def _restaurar_env() -> None:
        for k, v in env_orig.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    os.environ["DRAMAMUSE_PERFIL"] = "en_folclore"
    os.environ["BUFFER_API_KEY"] = "offline-token"
    os.environ["BUFFER_CHANNEL_YOUTUBE"] = "yt1"
    os.environ["BUFFER_CHANNEL_INSTAGRAM"] = "ig1"
    os.environ["BUFFER_CHANNEL_TIKTOK"] = "tt1"
    os.environ.pop("BUFFER_ORG", None)
    os.environ["DRAMAMUSE_AUTO_AGENDAR"] = "1"
    os.environ["DRAMAMUSE_LIBERACOES_MIN"] = "0"
    stack.callback(_restaurar_env)

    sessions_mod = __import__("requests.sessions", fromlist=["Session"])
    orig_request = sessions_mod.Session.request
    stack.callback(setattr, sessions_mod.Session, "request", orig_request)
    sessions_mod.Session.request = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("rede real proibida no modelo formal")
    )

    def _canais_falso(token: str, svcs: Any, exigir_conectado: bool = True) -> dict[str, dict[str, Any]]:
        return {
            s: {"id": {"youtube": "yt1", "instagram": "ig1", "tiktok": "tt1"}[s], "organizationId": "org1"}
            for s in svcs
        }

    attrs = [
        (publicar, "_canais_da_conta", _canais_falso),
        (publicar, "canais_do_perfil", lambda token, svcs: _canais_falso(token, svcs)),
        (publicar, "_host_verified", buf.host_verified),
        (publicar, "criar_post", buf.criar_post),
        (publicar, "consultar_post", buf.consultar_post),
        (publicar, "editar_post", buf.editar_post),
        (publicar, "_graphql", buf.graphql),
        (auto_agendar, "_verificar_episodio", lambda pasta: {"ok": True, "motivos": []}),
    ]
    for mod, nome, fn in attrs:
        orig = getattr(mod, nome)
        stack.callback(setattr, mod, nome, orig)
        setattr(mod, nome, fn)

    orig_atomic = artifacts.atomic_json

    def atomic_com_crash(path: Any, value: Any) -> None:
        if buf.crash_after_create_service is not None and Path(path).name == "publicacao.json":
            op = (value or {}).get("operacoes", [{}])[0]
            dest = (op.get("destinos") or {}).get(buf.crash_after_create_service, {})
            if (dest.get("estado") or {}).get("tipo") == "confirmado":
                raise _QuedaProcesso("queda apos aceite remoto antes de salvar confirmado")
        orig_atomic(path, value)

    stack.callback(setattr, artifacts, "atomic_json", orig_atomic)
    artifacts.atomic_json = atomic_com_crash
    return stack


def _recuperar_cooperativo(
    no: NoModelo1,
    servicos: tuple[str, ...],
    out_dir: Path,
    ep_dir: Path,
) -> tuple[bool, str]:
    """Tenta levar o estado ate todos os destinos confirmado ou retirado com Buffer cooperativo."""
    journal_path = ep_dir / "publicacao.json"
    if no.journal_json is None:
        journal_path.unlink(missing_ok=True)
    else:
        journal_path.write_text(no.journal_json, encoding="utf-8")

    buf = BufferNaoDeterministico(no.buffer)
    with _instalar_ambiente_modelo(ep_dir, buf):
        for _ in range(len(servicos) * 3 + 2):
            if not journal_path.is_file():
                try:
                    publicar.publicar_episodio(
                        str(ep_dir), list(servicos), agendar=no.schedule or S1, rascunho=no.draft
                    )
                except Exception as exc:
                    return False, f"falha ao iniciar publicacao cooperativa: {exc}"
                continue

            j = Journal(str(ep_dir))
            destinos = j.operation["destinos"]
            if all(d["estado"]["tipo"] in {"confirmado", "retirado"} for d in destinos.values()):
                return True, "ok"

            incertos = [s for s, d in destinos.items() if d["estado"]["tipo"] == "incerto"]
            if incertos:
                incertos_retirada = [s for s in incertos if publicar._incerto_de_retirada(destinos[s])]
                if incertos_retirada and all(
                    d["estado"]["tipo"] in {"confirmado", "retirado"}
                    or publicar._incerto_de_retirada(d)
                    for d in destinos.values()
                ):
                    try:
                        publicar.retirar_publicacao(str(ep_dir), "retirada cooperativa")
                    except Exception as exc:
                        return False, f"retirar_publicacao (retomada) falhou: {exc}"
                    continue
                incertos_edicao = [
                    s for s in incertos if publicar._incerto_de_edicao_agendamento(destinos[s])
                ]
                if incertos_edicao and all(
                    d["estado"]["tipo"] == "confirmado"
                    or publicar._incerto_de_edicao_agendamento(d)
                    for d in destinos.values()
                ):
                    due_at = (destinos[incertos_edicao[0]].get("agendamento") or {}).get("dueAt")
                    try:
                        publicar.agendar_rascunho(str(ep_dir), list(servicos), due_at)
                    except Exception as exc:
                        return False, f"agendar_rascunho (retomada) falhou: {exc}"
                    continue
                for s in incertos:
                    try:
                        publicar.reconciliar_publicacao(str(ep_dir), s)
                    except Exception as exc:
                        return False, f"reconciliar_publicacao({s}) falhou: {exc}"
                continue

            preparados = [s for s, d in destinos.items() if d["estado"]["tipo"] == "preparado"]
            if preparados:
                intencao = j.operation["intencao"]
                if j.data and j.data.get("resumo") == "preparado":
                    try:
                        auto_agendar.agendar(
                            str(ep_dir), agora=AGORA_MODELO, canais=list(servicos), out=str(out_dir)
                        )
                        continue
                    except Exception as exc:
                        return False, f"auto_agendar.agendar falhou em preparado: {exc}"
                try:
                    publicar.publicar_episodio(
                        str(ep_dir),
                        preparados,
                        agendar=intencao.get("schedule"),
                        rascunho=bool(intencao.get("draft")),
                    )
                except Exception as exc:
                    return False, f"publicar_episodio({preparados}) falhou: {exc}"
                continue

            return False, f"estado nao recuperavel: {[d['estado']['tipo'] for d in destinos.values()]}"
    return False, "excedeu passos cooperativos"


def verificar_modelo_journal(
    *,
    servicos: tuple[str, ...] = ("youtube",),
    max_profundidade: int = 6,
    base_dir: Path | None = None,
    parar_no_primeiro: bool = False,
) -> ResultadoModelo1:
    """Explora em BFS sequencias ate `max_profundidade` dirigindo `Journal` + `publicar.py` reais."""
    with contextlib.ExitStack() as tmp_stack:
        if base_dir is None:
            tmp_root = Path(tmp_stack.enter_context(tempfile.TemporaryDirectory()))
        else:
            tmp_root = base_dir
        out_dir = tmp_root / "out"
        ep_dir = out_dir / "s01e21-gerado"
        _preparar_pasta_verificada(ep_dir)
        journal_path = ep_dir / "publicacao.json"

        inicial = NoModelo1(
            journal_json=None,
            buffer=EstadoBuffer.vazio(servicos),
            draft=False,
            schedule=S1,
            perda_sem_id=frozenset(),
            profundidade=0,
            rastro=(),
        )

        fila: collections.deque[NoModelo1] = collections.deque([inicial])
        visitados: dict[tuple[Any, ...], NoModelo1] = {
            _chave_canonica(None, inicial.buffer, servicos, frozenset(), False): inicial
        }
        arestas_coop: dict[tuple[Any, ...], list[tuple[Any, ...]]] = collections.defaultdict(list)
        nos_por_chave: dict[tuple[Any, ...], NoModelo1] = dict(visitados)
        violacoes: dict[str, Violacao] = {}
        transicoes_executadas = 0

        def _registrar_filho(
            pai_chave: tuple[Any, ...],
            filho: NoModelo1,
            cooperativo: bool,
        ) -> None:
            chave = _chave_canonica(
                filho.journal_json,
                filho.buffer,
                servicos,
                filho.perda_sem_id,
                filho.draft,
            )
            if cooperativo:
                arestas_coop[pai_chave].append(chave)
            if chave not in visitados:
                visitados[chave] = filho
                nos_por_chave[chave] = filho
                _checar_invariantes_estado(filho, servicos, out_dir, ep_dir, violacoes)
                if filho.profundidade < max_profundidade:
                    fila.append(filho)

        def _executar(
            pai: NoModelo1,
            pai_chave: tuple[Any, ...],
            rotulo: str,
            cooperativo: bool,
            fn: Any,
            *,
            perda_extra: frozenset[str] = frozenset(),
            draft_override: bool | None = None,
            schedule_override: str | None = None,
        ) -> NoModelo1:
            nonlocal transicoes_executadas
            transicoes_executadas += 1
            if pai.journal_json is None:
                journal_path.unlink(missing_ok=True)
            else:
                journal_path.write_text(pai.journal_json, encoding="utf-8")
            buf = BufferNaoDeterministico(pai.buffer)
            with _instalar_ambiente_modelo(ep_dir, buf):
                try:
                    fn(buf)
                except (_QuedaProcesso, RuntimeError, TimeoutError, OSError, ValueError):
                    pass
            novo_json = _carregar_disco(journal_path)
            novo_buf = buf.snapshot()
            draft_val = pai.draft if draft_override is None else draft_override
            sched_val = pai.schedule if schedule_override is None else schedule_override
            if novo_json is not None:
                dado = json.loads(novo_json)
                intencao = dado["operacoes"][0]["intencao"]
                draft_val = bool(intencao.get("draft"))
                sched_val = intencao.get("schedule")
            filho = NoModelo1(
                journal_json=novo_json,
                buffer=novo_buf,
                draft=draft_val,
                schedule=sched_val,
                perda_sem_id=pai.perda_sem_id | perda_extra,
                profundidade=pai.profundidade + 1,
                rastro=(*pai.rastro, rotulo),
            )
            _registrar_filho(pai_chave, filho, cooperativo=cooperativo)
            return filho

        while fila:
            if parar_no_primeiro and violacoes:
                break
            atual = fila.popleft()
            atual_chave = _chave_canonica(
                atual.journal_json,
                atual.buffer,
                servicos,
                atual.perda_sem_id,
                atual.draft,
            )

            # 1. Inicio sem journal: agendar=S1 e rascunho=True
            if atual.journal_json is None:
                for eh_draft, sched, tag in ((False, S1, "agendar=S1"), (True, None, "rascunho=True")):
                    # Falha do host apos journal.prepare (publicar.py:452 -> 457)
                    def _host_fail(buf: BufferNaoDeterministico, d: bool = eh_draft, sc: str | None = sched) -> None:
                        buf.plano_host = "falha"
                        publicar.publicar_episodio(str(ep_dir), list(servicos), agendar=sc, rascunho=d)

                    _executar(
                        atual,
                        atual_chave,
                        f"publicar_episodio({tag}) [host_fail -> preparado]",
                        cooperativo=False,
                        fn=_host_fail,
                        draft_override=eh_draft,
                        schedule_override=sched,
                    )

                    # Todos ok
                    def _create_all_ok(buf: BufferNaoDeterministico, d: bool = eh_draft, sc: str | None = sched) -> None:
                        publicar.publicar_episodio(str(ep_dir), list(servicos), agendar=sc, rascunho=d)

                    _executar(
                        atual,
                        atual_chave,
                        f"publicar_episodio({tag}) [create:ok]",
                        cooperativo=True,
                        fn=_create_all_ok,
                        draft_override=eh_draft,
                        schedule_override=sched,
                    )

                    # Falhas no primeiro destino (e no segundo se 2 destinos)
                    falhas = [
                        ("recusado", False, "MutationError/recusado"),
                        ("erro_rede_sem_post", True, "TimeoutError(sem_post)"),
                        ("erro_rede_com_post", True, "TimeoutError(com_post)"),
                        ("status_inesperado", False, "status=error"),
                        ("crash_antes", True, "crash_antes_create"),
                        ("crash_depois", True, "crash_depois_create"),
                    ]
                    for modo, eh_perda, desc in falhas:
                        s0 = servicos[0]

                        def _fail_s0(
                            buf: BufferNaoDeterministico,
                            d: bool = eh_draft,
                            sc: str | None = sched,
                            srv: str = s0,
                            m: str = modo,
                        ) -> None:
                            buf.plano_create[srv] = m
                            publicar.publicar_episodio(str(ep_dir), list(servicos), agendar=sc, rascunho=d)

                        _executar(
                            atual,
                            atual_chave,
                            f"publicar_episodio({tag}) [{s0}:{desc}]",
                            cooperativo=False,
                            fn=_fail_s0,
                            perda_extra=frozenset({s0}) if eh_perda else frozenset(),
                            draft_override=eh_draft,
                            schedule_override=sched,
                        )
                        if len(servicos) == 2:
                            s1 = servicos[1]

                            def _fail_s1(
                                buf: BufferNaoDeterministico,
                                d: bool = eh_draft,
                                sc: str | None = sched,
                                srv: str = s1,
                                m: str = modo,
                            ) -> None:
                                buf.plano_create[srv] = m
                                publicar.publicar_episodio(
                                    str(ep_dir), list(servicos), agendar=sc, rascunho=d
                                )

                            _executar(
                                atual,
                                atual_chave,
                                f"publicar_episodio({tag}) [{s0}:ok,{s1}:{desc}]",
                                cooperativo=False,
                                fn=_fail_s1,
                                perda_extra=frozenset({s1}) if eh_perda else frozenset(),
                                draft_override=eh_draft,
                                schedule_override=sched,
                            )
                continue

            raw = json.loads(atual.journal_json)
            op = raw["operacoes"][0]
            destinos = op["destinos"]
            estados_tipo = {s: d["estado"]["tipo"] for s, d in destinos.items()}
            tem_tentando = any(t == "tentando" for t in estados_tipo.values())

            # 2. Queda / reload (Journal.__init__ -> tentando --reload--> incerto)
            if tem_tentando:
                def _reload(buf: BufferNaoDeterministico) -> None:
                    Journal(str(ep_dir))

                _executar(
                    atual,
                    atual_chave,
                    "Journal(pasta) [reload tentando->incerto]",
                    cooperativo=True,
                    fn=_reload,
                )
                continue

            # 3. Retomar preparado via publicar_episodio e auto_agendar
            preparados = [s for s, t in estados_tipo.items() if t == "preparado"]
            if preparados:
                # Resumo preparado pode retomar pelo auto_agendar e re-preparar horario.
                if raw.get("resumo") == "preparado":
                    def _retomar_auto(buf: BufferNaoDeterministico) -> None:
                        auto_agendar.agendar(
                            str(ep_dir), agora=AGORA_MODELO, canais=list(servicos), out=str(out_dir)
                        )

                    _executar(
                        atual,
                        atual_chave,
                        "auto_agendar.agendar(preparado -> ok)",
                        cooperativo=True,
                        fn=_retomar_auto,
                    )

                    if not atual.draft and atual.schedule == S1:
                        def _muda_horario(buf: BufferNaoDeterministico) -> None:
                            publicar.publicar_episodio(
                                str(ep_dir), list(servicos), agendar=S2, rascunho=False
                            )

                        _executar(
                            atual,
                            atual_chave,
                            "publicar_episodio(agendar=S2) [re-prepare -> ok]",
                            cooperativo=True,
                            fn=_muda_horario,
                        )

                # Retomar pendentes com publicar_episodio
                if not any(t == "incerto" for t in estados_tipo.values()):
                    def _resume_ok(
                        buf: BufferNaoDeterministico,
                        sch: str | None = atual.schedule,
                        dr: bool = atual.draft,
                    ) -> None:
                        publicar.publicar_episodio(
                            str(ep_dir),
                            list(servicos),
                            agendar=sch,
                            rascunho=dr,
                        )

                    _executar(
                        atual,
                        atual_chave,
                        "publicar_episodio(retomar) [create:ok]",
                        cooperativo=True,
                        fn=_resume_ok,
                    )

                    p0 = preparados[0]
                    for modo, eh_perda, desc in (
                        ("recusado", False, "MutationError/recusado"),
                        ("erro_rede_sem_post", True, "TimeoutError(sem_post)"),
                        ("status_inesperado", False, "status=error"),
                        ("crash_antes", True, "crash_antes_create"),
                    ):
                        def _resume_fail(
                            buf: BufferNaoDeterministico,
                            srv: str = p0,
                            m: str = modo,
                            sch: str | None = atual.schedule,
                            dr: bool = atual.draft,
                        ) -> None:
                            buf.plano_create[srv] = m
                            publicar.publicar_episodio(
                                str(ep_dir),
                                list(servicos),
                                agendar=sch,
                                rascunho=dr,
                            )

                        _executar(
                            atual,
                            atual_chave,
                            f"publicar_episodio(retomar) [{p0}:{desc}]",
                            cooperativo=False,
                            fn=_resume_fail,
                            perda_extra=frozenset({p0}) if eh_perda else frozenset(),
                        )
                elif len(servicos) == 2:
                    # Destino preparado independente mesmo com irmao incerto
                    for s_prep in preparados:
                        def _sub_ok(
                            buf: BufferNaoDeterministico,
                            s: str = s_prep,
                            sch: str | None = atual.schedule,
                            dr: bool = atual.draft,
                        ) -> None:
                            publicar.publicar_episodio(
                                str(ep_dir), [s], agendar=sch, rascunho=dr
                            )

                        _executar(
                            atual,
                            atual_chave,
                            f"publicar_episodio([{s_prep}]) [subset:ok]",
                            cooperativo=True,
                            fn=_sub_ok,
                        )

            # 4. Reconciliacao de destinos incertos (reconciliar_publicacao)
            for s, t in estados_tipo.items():
                if t == "incerto":
                    def _rec_ok(buf: BufferNaoDeterministico, srv: str = s) -> None:
                        publicar.reconciliar_publicacao(str(ep_dir), srv)

                    _executar(
                        atual,
                        atual_chave,
                        f"reconciliar_publicacao({s}) [ok]",
                        cooperativo=(s not in atual.perda_sem_id),
                        fn=_rec_ok,
                    )

                    def _rec_err(buf: BufferNaoDeterministico, srv: str = s) -> None:
                        buf.plano_reconciliar[srv] = "erro"
                        publicar.reconciliar_publicacao(str(ep_dir), srv)

                    _executar(
                        atual,
                        atual_chave,
                        f"reconciliar_publicacao({s}) [erro]",
                        cooperativo=False,
                        fn=_rec_err,
                    )

            # 5. Edicao de rascunho -> agendar (e retomada de edit incerto com mesma intencao)
            if atual.draft and all(
                t == "confirmado" or publicar._incerto_de_edicao_agendamento(destinos[s], S1)
                for s, t in estados_tipo.items()
            ):
                pendentes_edicao = [
                    s
                    for s in servicos
                    if (
                        (destinos[s]["estado"].get("post") or {}).get("estado_editorial") == "rascunho"
                        or publicar._incerto_de_edicao_agendamento(destinos[s], S1)
                    )
                ]
                if pendentes_edicao:
                    def _edit_ok(buf: BufferNaoDeterministico) -> None:
                        publicar.publicar_episodio(str(ep_dir), list(servicos), agendar=S1)

                    _executar(
                        atual,
                        atual_chave,
                        "publicar_episodio(agendar=S1) [edit:ok]",
                        cooperativo=True,
                        fn=_edit_ok,
                    )
                    for s_ed in pendentes_edicao:
                        for modo, desc in (
                            ("erro_rede", "TimeoutError(edit)"),
                            ("crash_depois", "crash_depois_edit"),
                            ("crash_antes", "crash_antes_edit"),
                        ):
                            def _edit_fail(
                                buf: BufferNaoDeterministico, srv: str = s_ed, m: str = modo
                            ) -> None:
                                buf.plano_edit[srv] = m
                                publicar.publicar_episodio(str(ep_dir), list(servicos), agendar=S1)

                            _executar(
                                atual,
                                atual_chave,
                                f"publicar_episodio(agendar=S1) [{s_ed}:{desc}]",
                                cooperativo=False,
                                fn=_edit_fail,
                            )

            # 6. Retirar (retirar_publicacao) — inicio a partir de confirmado e retomada de incerto de retirada
            pode_retirar = all(
                estados_tipo[s] in {"confirmado", "retirado"}
                or publicar._incerto_de_retirada(destinos[s])
                for s in servicos
            ) and any(
                estados_tipo[s] == "confirmado" or publicar._incerto_de_retirada(destinos[s])
                for s in servicos
            )
            if pode_retirar:
                erro_retirada: list[Exception] = []

                def _retire_ok(buf: BufferNaoDeterministico, err_box: list[Exception] = erro_retirada) -> None:
                    try:
                        publicar.retirar_publicacao(str(ep_dir), "retirada modelo")
                    except Exception as exc:
                        err_box.append(exc)
                        raise

                filho_ret = _executar(
                    atual,
                    atual_chave,
                    "retirar_publicacao [ok]",
                    cooperativo=True,
                    fn=_retire_ok,
                )
                # Retirada cooperativa bem-sucedida deve marcar retirado, remover do Buffer e liberar horario.
                falha_pos: str | None = None
                if erro_retirada:
                    falha_pos = f"retirar_publicacao cooperativa falhou: {erro_retirada[0]}"
                elif filho_ret.journal_json is None:
                    falha_pos = "retirar_publicacao cooperativa deixou journal ausente"
                else:
                    dado_ret = json.loads(filho_ret.journal_json)
                    dests_ret = dado_ret["operacoes"][0]["destinos"]
                    nao_retirados = [
                        s for s in servicos if dests_ret[s]["estado"]["tipo"] != "retirado"
                    ]
                    ainda_ativos = [s for s in servicos if filho_ret.buffer.ativos_de(s)]
                    ocupados_ret = auto_agendar.horarios_ocupados(str(out_dir))
                    if nao_retirados:
                        falha_pos = (
                            f"retirar_publicacao cooperativa nao marcou retirado em {nao_retirados}"
                        )
                    elif ainda_ativos:
                        falha_pos = (
                            f"retirar_publicacao cooperativa deixou post ativo no Buffer em {ainda_ativos}"
                        )
                    elif ocupados_ret:
                        falha_pos = (
                            f"retirar_publicacao cooperativa nao liberou horario em auto_agendar: {ocupados_ret}"
                        )
                if falha_pos is not None:
                    violacoes.setdefault(
                        "I5",
                        Violacao("I5", falha_pos, filho_ret.rastro),
                    )

                alvos_ret = [
                    s
                    for s in servicos
                    if estados_tipo[s] == "confirmado" or publicar._incerto_de_retirada(destinos[s])
                ]
                c0 = alvos_ret[0]

                for modo_ret, desc_ret in (
                    ("erro", "erro_deletePost"),
                    ("recusado", "delete_refused"),
                ):
                    def _retire_fail(
                        buf: BufferNaoDeterministico,
                        srv: str = c0,
                        m: str = modo_ret,
                    ) -> None:
                        buf.plano_retirar[srv] = m
                        publicar.retirar_publicacao(str(ep_dir), "retirada modelo")

                    _executar(
                        atual,
                        atual_chave,
                        f"retirar_publicacao [{c0}:{desc_ret}]",
                        cooperativo=False,
                        fn=_retire_fail,
                    )
                if len(alvos_ret) > 1:
                    c_ultimo = alvos_ret[-1]

                    def _retire_err_ultimo(
                        buf: BufferNaoDeterministico, srv: str = c_ultimo
                    ) -> None:
                        buf.plano_retirar[srv] = "erro"
                        publicar.retirar_publicacao(str(ep_dir), "retirada modelo")

                    _executar(
                        atual,
                        atual_chave,
                        f"retirar_publicacao [{c_ultimo}:erro_deletePost apos retirar os anteriores]",
                        cooperativo=False,
                        fn=_retire_err_ultimo,
                    )

            # 7. Sondas de guardas de TRANSICOES (para provar que mutacoes ilegais sao bloqueadas)
            for s, t in estados_tipo.items():
                if t in {"preparado", "retirado"}:
                    def _probe_confirmed(buf: BufferNaoDeterministico, srv: str = s) -> None:
                        j = Journal(str(ep_dir))
                        j.confirmed(
                            srv,
                            {
                                "id": f"forjado-{srv}",
                                "canal": {"youtube": "yt1", "instagram": "ig1", "tiktok": "tt1"}[srv],
                                "status": "scheduled",
                                "dueAt": S1,
                                "estado_editorial": "agendado",
                            },
                        )

                    filho_probe = _executar(
                        atual,
                        atual_chave,
                        f"Journal.confirmed({s}, forjado) [sonda de guarda em {t}]",
                        cooperativo=False,
                        fn=_probe_confirmed,
                    )
                    # Se mudou de retirado para confirmado sem prepare, I5 falhou diretamente.
                    if t == "retirado" and filho_probe.journal_json:
                        novo_t = json.loads(filho_probe.journal_json)["operacoes"][0]["destinos"][s]["estado"]["tipo"]
                        if novo_t == "confirmado":
                            violacoes.setdefault(
                                "I5",
                                Violacao(
                                    "I5",
                                    f"destino {s} saiu de 'retirado' para 'confirmado' sem novo prepare",
                                    filho_probe.rastro,
                                ),
                            )

                if t in {"confirmado", "incerto", "retirado"}:
                    def _probe_create(buf: BufferNaoDeterministico, srv: str = s) -> None:
                        j = Journal(str(ep_dir))
                        j.attempting(srv, {"channelId": "yt1", "text": "dup"}, action="create")
                        buf.criar_post("offline-token", {"channelId": "yt1", "text": "dup", "metadata": {srv: {}}})

                    _executar(
                        atual,
                        atual_chave,
                        f"Journal.attempting({s}, create) + criar_post [sonda em {t}]",
                        cooperativo=False,
                        fn=_probe_create,
                    )

            if not tem_tentando and any(t in {"confirmado", "incerto", "retirado"} for t in estados_tipo.values()):
                def _probe_rebind(buf: BufferNaoDeterministico) -> None:
                    j = Journal(str(ep_dir))
                    nova = {**j.operation["intencao"], "receipt_sha256": "f" * 64}
                    j.rebind(nova, "sonda de guarda")

                filho_rebind = _executar(
                    atual,
                    atual_chave,
                    f"Journal.rebind [sonda de guarda em {sorted(set(estados_tipo.values()))}]",
                    cooperativo=False,
                    fn=_probe_rebind,
                )
                if filho_rebind.journal_json:
                    novos_tipos = {
                        s: d["estado"]["tipo"]
                        for s, d in json.loads(filho_rebind.journal_json)["operacoes"][0]["destinos"].items()
                    }
                    violados = [
                        s for s, t_ant in estados_tipo.items()
                        if t_ant in {"confirmado", "incerto", "retirado"} and novos_tipos.get(s) == "preparado"
                    ]
                    if violados:
                        inv = "I5" if any(estados_tipo[s] == "retirado" for s in violados) else "I1"
                        violacoes.setdefault(
                            inv,
                            Violacao(
                                inv,
                                f"Journal.rebind aceitou voltar {violados} de {estados_tipo} para 'preparado'",
                                filho_rebind.rastro,
                            ),
                        )

        # Verificacao de I4 (alcancabilidade com Buffer cooperativo) sobre TODO o grafo alcancavel.
        if not (parar_no_primeiro and "I4" in violacoes):
            alcancaveis_terminais: set[tuple[Any, ...]] = set()
            reverso: dict[tuple[Any, ...], list[tuple[Any, ...]]] = collections.defaultdict(list)
            for u, vs in arestas_coop.items():
                for v in vs:
                    reverso[v].append(u)

            q_term: collections.deque[tuple[Any, ...]] = collections.deque()
            for chave, no in nos_por_chave.items():
                if no.journal_json is not None:
                    dests = json.loads(no.journal_json)["operacoes"][0]["destinos"]
                    if all(d["estado"]["tipo"] in {"confirmado", "retirado"} for d in dests.values()):
                        alcancaveis_terminais.add(chave)
                        q_term.append(chave)

            while q_term:
                v = q_term.popleft()
                for u in reverso.get(v, ()):
                    if u not in alcancaveis_terminais:
                        alcancaveis_terminais.add(u)
                        q_term.append(u)

            for chave, no in nos_por_chave.items():
                if no.perda_sem_id:
                    # Create sem ID observavel exige reconciliacao humana causal.
                    continue
                if chave in alcancaveis_terminais:
                    continue
                ok_rec, motivo = _recuperar_cooperativo(no, servicos, out_dir, ep_dir)
                if not ok_rec:
                    violacoes.setdefault(
                        "I4",
                        Violacao(
                            "I4",
                            f"estado sem caminho cooperativo ate confirmado/retirado ({motivo})",
                            no.rastro,
                        ),
                    )
                    if parar_no_primeiro:
                        break

    return ResultadoModelo1(
        estados_explorados=len(visitados),
        transicoes_executadas=transicoes_executadas,
        violacoes=violacoes,
    )


# --- Modelo 2: Agendadores concorrentes -------------------------------------


def _nomes_na_expressao(expr: ast.AST) -> set[str]:
    nomes: set[str] = set()
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Name):
            nomes.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            nomes.add(sub.attr)
    return nomes


def _linha_de(obj: Any, *, modulo: Any = None, nome: str | None = None) -> int:
    if modulo is not None and nome is not None:
        try:
            caminho = inspect.getsourcefile(modulo)
            if caminho:
                arvore = ast.parse(Path(caminho).read_text(encoding="utf-8"))
                for no in ast.walk(arvore):
                    if isinstance(no, ast.FunctionDef) and no.name == nome:
                        return no.lineno
        except OSError:
            pass
    try:
        return inspect.getsourcelines(obj)[1]
    except (OSError, TypeError):
        return 0


def _trava_out_ocupada(out_dir: Path) -> bool:
    """Informa se `<out>/.agenda.lock` está travado por um `flock` ativo."""
    lock_path = out_dir / ".agenda.lock"
    if not lock_path.exists():
        return False
    fd = os.open(str(lock_path), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def provar_trava_agendar_real() -> tuple[bool, str]:
    """Exercita duas chamadas reais concorrentes de `auto_agendar.agendar` no mesmo `out`.

    Sincroniza as duas threads logo antes da trava (`_verificar_episodio`) e
    tenta sincroniza-las no inicio da publicacao falsa (antes de `Journal.prepare`):
    - com trava compartilhada em `out`, a 2a thread espera no flock e a barreira da
      publicacao expira sem deadlock; a 1a grava o slot 1 e a 2a escolhe o slot 2;
    - sem trava ou com trava por episodio (`_trava_agenda(pasta)`), `<out>/.agenda.lock`
      nao esta travado, a barreira espera com folga maior (5 s) e as duas entram juntas
      na publicacao falsa com o mesmo horario escolhido, fazendo a checagem falhar.
    """
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "out"
        ep_dirs = [out_dir / "s01e21-gerado", out_dir / "s01e22-gerado"]
        for idx, ep in enumerate(ep_dirs, start=21):
            _preparar_pasta_verificada(ep, ep_id=f"s01e{idx}")

        barreira_entrada = threading.Barrier(2, timeout=10.0)
        barreira_pub = threading.Barrier(2)
        resultados: list[dict[str, Any] | None] = [None, None]
        erros: list[BaseException | None] = [None, None]

        def _verificar_sincronizado(pasta: str) -> dict[str, Any]:
            barreira_entrada.wait()
            return {"ok": True, "motivos": []}

        def _pub_falsa(pasta: str, servicos: Any = None, agendar: str | None = None) -> list[dict[str, Any]]:
            timeout_pub = 0.15 if _trava_out_ocupada(out_dir) else 5.0
            try:
                barreira_pub.wait(timeout=timeout_pub)
            except threading.BrokenBarrierError:
                pass
            assert agendar is not None
            Journal(pasta).prepare(
                {
                    "organization": "org1",
                    "bundle_id": f"b-{Path(pasta).name}",
                    "short_sha256": hashlib.sha256(b"video-modelo").hexdigest(),
                    "perfil": "en_folclore",
                    "receipt_sha256": "b" * 64,
                    "destinations": {"youtube": "yt1"},
                    "schedule": agendar,
                    "draft": False,
                    "templates": {"youtube": {"channelId": "yt1", "text": "x"}},
                }
            )
            return [{"servico": "youtube", "estado_editorial": "agendado", "dueAt": agendar}]

        env_orig = os.environ.get("DRAMAMUSE_AUTO_AGENDAR")
        min_orig = os.environ.get("DRAMAMUSE_LIBERACOES_MIN")
        orig_verif = auto_agendar._verificar_episodio
        try:
            os.environ["DRAMAMUSE_AUTO_AGENDAR"] = "1"
            # O modelo mede a trava, nao a espera pelo Marcos: sem teto remotion.
            os.environ["DRAMAMUSE_LIBERACOES_MIN"] = "0"
            auto_agendar._verificar_episodio = _verificar_sincronizado

            def _worker(idx: int) -> None:
                try:
                    resultados[idx] = auto_agendar.agendar(
                        str(ep_dirs[idx]),
                        agora=AGORA_MODELO,
                        canais=["youtube"],
                        publicar_fn=_pub_falsa,
                        out=str(out_dir),
                    )
                except BaseException as exc:
                    erros[idx] = exc

            threads = [threading.Thread(target=_worker, args=(i,)) for i in (0, 1)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10.0)
        finally:
            auto_agendar._verificar_episodio = orig_verif
            if env_orig is None:
                os.environ.pop("DRAMAMUSE_AUTO_AGENDAR", None)
            else:
                os.environ["DRAMAMUSE_AUTO_AGENDAR"] = env_orig
            if min_orig is None:
                os.environ.pop("DRAMAMUSE_LIBERACOES_MIN", None)
            else:
                os.environ["DRAMAMUSE_LIBERACOES_MIN"] = min_orig

        for idx, exc in enumerate(erros):
            if exc is not None:
                return False, f"chamada concorrente {idx} de auto_agendar.agendar falhou: {exc}"
        if resultados[0] is None or resultados[1] is None:
            return False, "chamada concorrente de auto_agendar.agendar nao terminou"
        h0 = resultados[0].get("agendar")
        h1 = resultados[1].get("agendar")
        if h0 and h1:
            if h0 == h1:
                return (
                    False,
                    f"duas chamadas concorrentes de auto_agendar.agendar escolheram o mesmo horario ({h0})",
                )
            return (
                True,
                f"_trava_agenda compartilhada em out ativa (agendar concorrente: {h0} != {h1})",
            )
        if not h0 and not h1:
            return False, f"chamadas concorrentes nao retornaram horario ({h0!r}, {h1!r})"
        bloqueado = [r for r in resultados
                     if r.get("ok") is False
                     and r.get("motivo") == auto_agendar.MOTIVO_DIA_OCUPADO]
        if len(bloqueado) == 1:
            return (
                True,
                f"_trava_agenda compartilhada em out ativa (segundo bloqueado no dia: "
                f"{h0 or h1})",
            )
        return False, f"chamadas concorrentes nao retornaram horario ({h0!r}, {h1!r})"


def detectar_trava_agendar() -> tuple[bool, str]:
    """Verifica no código real se `auto_agendar.agendar` serializa dois agendadores no mesmo `out`."""
    try:
        fonte = textwrap.dedent(inspect.getsource(auto_agendar.agendar))
    except (OSError, TypeError):
        fonte = ""

    if fonte:
        arvore = ast.parse(fonte)
        func = next(
            (n for n in ast.walk(arvore) if isinstance(n, ast.FunctionDef) and n.name == "agendar"),
            None,
        )
        if func is None:
            return False, "auto_agendar.agendar ausente na AST"

        protege_escolha_e_prepare = False
        for no in ast.walk(func):
            if not isinstance(no, ast.With):
                continue
            usa_trava = any(
                isinstance(item.context_expr, ast.Call)
                and "_trava_agenda" in _nomes_na_expressao(item.context_expr.func)
                for item in no.items
            )
            if not usa_trava:
                continue
            chamados: set[str] = set()
            for sub in ast.walk(no):
                if isinstance(sub, ast.Call):
                    chamados |= _nomes_na_expressao(sub.func)
            if "_quando_agendar" in chamados and (
                "publicar_episodio" in chamados or "publicar_fn" in chamados
            ):
                protege_escolha_e_prepare = True
                break

        if not protege_escolha_e_prepare:
            return False, "auto_agendar.agendar nao envolve _quando_agendar + publicar em _trava_agenda"

    return provar_trava_agendar_real()


@dataclass(frozen=True)
class EstadoModelo2:
    pcs: tuple[int, int]
    dono_trava: int | None
    leituras: tuple[tuple[str, ...] | None, tuple[str, ...] | None]
    escolhas: tuple[str | None, str | None]
    intencoes_gravadas: tuple[str | None, str | None]


@dataclass
class ResultadoModelo2:
    trava_ativa: bool
    motivo_trava: str
    estados_explorados: int
    violacao: Violacao | None = None

    @property
    def ok(self) -> bool:
        return self.violacao is None


def verificar_modelo_concorrencia() -> ResultadoModelo2:
    """Explora todos os entrelaçamentos de 2 processos de `auto_agendar`."""
    trava_ativa, motivo_trava = detectar_trava_agendar()

    l_agendar = _linha_de(auto_agendar.agendar, modulo=auto_agendar, nome="agendar")
    l_trava = _linha_de(auto_agendar._trava_agenda, modulo=auto_agendar, nome="_trava_agenda")
    l_ocupados = _linha_de(auto_agendar.horarios_ocupados, modulo=auto_agendar, nome="horarios_ocupados")
    l_quando = _linha_de(auto_agendar._quando_agendar, modulo=auto_agendar, nome="_quando_agendar")
    l_proximo = _linha_de(auto_agendar.proximo_horario, modulo=auto_agendar, nome="proximo_horario")
    l_prepare = _linha_de(Journal.prepare)
    l_pub = _linha_de(publicar.publicar_episodio)

    passos_ref = {
        0: f"auto_agendar._trava_agenda (auto_agendar.py:{l_trava}, chamada em agendar:{l_agendar}) [pegar_trava]",
        1: f"auto_agendar.horarios_ocupados (auto_agendar.py:{l_ocupados}, via _quando_agendar:{l_quando}) [ler_ocupados]",
        2: f"auto_agendar.proximo_horario (auto_agendar.py:{l_proximo}, via _quando_agendar:{l_quando}) [escolher_slot]",
        3: f"Journal.prepare (journal_publicacao.py:{l_prepare}, via publicar_episodio:{l_pub}) [gravar_intencao]",
        4: f"auto_agendar._trava_agenda (auto_agendar.py:{l_trava}) [soltar_trava]",
    }

    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "out"
        ep_dirs = [out_dir / "s01e21-gerado", out_dir / "s01e22-gerado"]
        for idx, ep in enumerate(ep_dirs, start=21):
            ep.mkdir(parents=True)
            (ep / "temporada.json").write_text(json.dumps({"id": f"s01e{idx}"}), encoding="utf-8")

        def _materializar_journals(intencoes: tuple[str | None, str | None]) -> None:
            for i, sched in enumerate(intencoes):
                p = ep_dirs[i] / "publicacao.json"
                if sched is None:
                    p.unlink(missing_ok=True)
                else:
                    Journal(str(ep_dirs[i])).prepare(
                        {
                            "organization": "org1",
                            "bundle_id": f"b-{i}",
                            "short_sha256": "sha-modelo",
                            "perfil": "en_folclore",
                            "receipt_sha256": "rsha",
                            "destinations": {"youtube": "yt1"},
                            "schedule": sched,
                            "draft": False,
                            "templates": {"youtube": {"channelId": "yt1", "text": "x"}},
                        }
                    )

        inicial = EstadoModelo2(
            pcs=(0, 0),
            dono_trava=None,
            leituras=(None, None),
            escolhas=(None, None),
            intencoes_gravadas=(None, None),
        )
        fila: collections.deque[tuple[EstadoModelo2, tuple[str, ...]]] = collections.deque([(inicial, ())])
        visitados: set[EstadoModelo2] = {inicial}

        while fila:
            estado, rastro = fila.popleft()
            i0, i1 = estado.intencoes_gravadas
            if i0 is not None and i1 is not None and i0 == i1:
                return ResultadoModelo2(
                    trava_ativa=trava_ativa,
                    motivo_trava=motivo_trava,
                    estados_explorados=len(visitados),
                    violacao=Violacao(
                        "M2_COLISAO_SLOT",
                        f"dois episodios gravaram a mesma intencao de horario ({i0}); {motivo_trava}",
                        rastro,
                    ),
                )

            for proc in (0, 1):
                pc = estado.pcs[proc]
                if pc >= 5:
                    continue

                novo_estado: EstadoModelo2 | None = None
                nota = ""

                if pc == 0:  # pegar trava
                    if trava_ativa and estado.dono_trava is not None:
                        continue
                    pcs = list(estado.pcs)
                    pcs[proc] = 1
                    novo_estado = EstadoModelo2(
                        pcs=(pcs[0], pcs[1]),
                        dono_trava=proc if trava_ativa else None,
                        leituras=estado.leituras,
                        escolhas=estado.escolhas,
                        intencoes_gravadas=estado.intencoes_gravadas,
                    )
                    nota = "adquirida" if trava_ativa else "SEM TRAVA (no-op)"

                elif pc == 1:  # ler horarios_ocupados no disco real
                    _materializar_journals(estado.intencoes_gravadas)
                    ocupados = auto_agendar.horarios_ocupados(
                        str(out_dir), ignorar=str(ep_dirs[proc])
                    )
                    lido = tuple(sorted(dt.isoformat() for dt in ocupados))
                    pcs = list(estado.pcs)
                    pcs[proc] = 2
                    leituras = list(estado.leituras)
                    leituras[proc] = lido
                    novo_estado = EstadoModelo2(
                        pcs=(pcs[0], pcs[1]),
                        dono_trava=estado.dono_trava,
                        leituras=(leituras[0], leituras[1]),
                        escolhas=estado.escolhas,
                        intencoes_gravadas=estado.intencoes_gravadas,
                    )
                    nota = f"ocupados={list(lido)}"

                elif pc == 2:  # escolher slot com a leitura congelada
                    lido = estado.leituras[proc] or ()
                    ocupados_dict = {datetime.fromisoformat(s): ["outro"] for s in lido}
                    escolhido = auto_agendar.proximo_horario(
                        out=str(out_dir), agora=AGORA_MODELO, ocupados=ocupados_dict
                    )
                    pcs = list(estado.pcs)
                    pcs[proc] = 3
                    escolhas = list(estado.escolhas)
                    escolhas[proc] = escolhido
                    novo_estado = EstadoModelo2(
                        pcs=(pcs[0], pcs[1]),
                        dono_trava=estado.dono_trava,
                        leituras=estado.leituras,
                        escolhas=(escolhas[0], escolhas[1]),
                        intencoes_gravadas=estado.intencoes_gravadas,
                    )
                    nota = f"slot={escolhido}"

                elif pc == 3:  # gravar intencao via prepare
                    escolhido = estado.escolhas[proc]
                    assert escolhido is not None
                    pcs = list(estado.pcs)
                    pcs[proc] = 4
                    intencoes = list(estado.intencoes_gravadas)
                    intencoes[proc] = escolhido
                    _materializar_journals((intencoes[0], intencoes[1]))
                    novo_estado = EstadoModelo2(
                        pcs=(pcs[0], pcs[1]),
                        dono_trava=estado.dono_trava,
                        leituras=estado.leituras,
                        escolhas=estado.escolhas,
                        intencoes_gravadas=(intencoes[0], intencoes[1]),
                    )
                    nota = f"intencao={escolhido}"

                elif pc == 4:  # soltar trava
                    pcs = list(estado.pcs)
                    pcs[proc] = 5
                    novo_estado = EstadoModelo2(
                        pcs=(pcs[0], pcs[1]),
                        dono_trava=None if estado.dono_trava == proc else estado.dono_trava,
                        leituras=estado.leituras,
                        escolhas=estado.escolhas,
                        intencoes_gravadas=estado.intencoes_gravadas,
                    )
                    nota = "liberada" if trava_ativa else "sem trava"

                if novo_estado is not None and novo_estado not in visitados:
                    visitados.add(novo_estado)
                    passo = f"P{proc + 1}(s01e2{proc + 1}): {passos_ref[pc]} -> {nota}"
                    fila.append((novo_estado, (*rastro, passo)))

    return ResultadoModelo2(
        trava_ativa=trava_ativa,
        motivo_trava=motivo_trava,
        estados_explorados=len(visitados),
        violacao=None,
    )
