"""Publica episodios no Buffer (GraphQL): video + metadados por plataforma.

Exige BUFFER_API_KEY (https://publish.buffer.com/settings/api) e, para subir o
mp4, o host de DRAMAMUSE_HOST: `cloudinary` (padrao; CLOUDINARY_CLOUD_NAME/
CLOUDINARY_API_KEY/CLOUDINARY_API_SECRET) ou `s3` (DRAMAMUSE_S3_* mais o extra
s3) — o Buffer nao tem upload: ele so baixa a midia de uma URL publica e
estavel no momento da publicacao (guia "Hosting Media").

Canais so por ID: DRAMAMUSE_PERFIL explicito, BUFFER_CHANNEL_<SERVICO> para
cada servico do perfil e BUFFER_ORG quando a conta tem mais de uma org. Tudo e
conferido contra o Buffer antes de subir o video; qualquer divergencia e erro.
Os posts criados ficam em `publicacao.json` (por sha256 do short.mp4), para uma
nova tentativa nao duplicar o que ja entrou.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, asdict
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from .utils import executar_http, redigir, verificar_http

API_BUFFER = "https://api.buffer.com"
CATEGORIA_PADRAO = "24"  # Entertainment (YouTube)
THUMBNAIL_OFFSET_MS = 1500
# Horario padrao de publicacao: 18:00 de Sao Paulo em todas as redes (Jarvis, 2026-10-08).
# Vale quando --publicar vem sem --agendar (e sem --rascunho): todas as plataformas no mesmo horario.
FUSO_PADRAO = ZoneInfo("America/Sao_Paulo")
HORARIO_PADRAO = (18, 0)
MARGEM_PADRAO = timedelta(minutes=30)  # o Buffer precisa baixar o video antes do horario


class BufferRecusou(RuntimeError):
    """O Buffer recusou o createPost (MutationError): nenhum post foi criado."""


def proximo_horario_padrao(agora: datetime | None = None) -> str:
    """Proximo 18:00 de Sao Paulo com pelo menos 30 min de folga (hoje ou amanha), em ISO 8601."""
    agora = (agora or datetime.now(FUSO_PADRAO)).astimezone(FUSO_PADRAO)
    alvo = agora.replace(hour=HORARIO_PADRAO[0], minute=HORARIO_PADRAO[1], second=0, microsecond=0)
    if alvo - agora < MARGEM_PADRAO:
        alvo += timedelta(days=1)
    return alvo.isoformat()


def _graphql(token: str, query: str, variaveis: dict | None = None) -> dict:
    r = executar_http(requests.post, API_BUFFER,
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json"},
                      json={"query": query, "variables": variaveis or {}},
                      timeout=60)
    verificar_http(r)
    dados = r.json()
    if dados.get("errors"):
        raise RuntimeError(redigir(f"Buffer GraphQL: {dados['errors']}"))
    return dados.get("data") or {}


def organizacao(token: str) -> str:
    orgs = [o["id"] for o in
            _graphql(token, "query { account { organizations { id } } }")["account"]["organizations"]]
    env = os.environ.get("BUFFER_ORG")
    if env:
        if env not in orgs:
            raise RuntimeError(redigir(f"BUFFER_ORG {env} nao esta entre as orgs da conta: {', '.join(orgs)}"))
        return env
    if len(orgs) != 1:
        raise RuntimeError(redigir(f"{len(orgs)} orgs na conta do Buffer; defina BUFFER_ORG "
                                   f"({', '.join(orgs) or 'nenhuma'})"))
    return orgs[0]


def listar_canais(token: str, org: str) -> list[dict]:
    """[{id, service, name, isDisconnected, isLocked}] da org."""
    return _graphql(
        token,
        "query ($org: OrganizationId!) { channels(input: { organizationId: $org })"
        " { id service name isDisconnected isLocked } }",
        {"org": org},
    )["channels"]


def canais_do_perfil(token: str, servicos: tuple[str, ...] | list[str]) -> dict[str, dict]:
    """servico -> canal do Buffer, so pelo ID em BUFFER_CHANNEL_<SERVICO>.
    Nunca escolhe canal pelo tipo; junta todos os problemas num erro so."""
    orgs = _graphql(token, "query { account { organizations { id } } }")["account"]["organizations"]
    configured = os.environ.get("BUFFER_ORG")
    exact_ids = {os.environ.get(f"BUFFER_CHANNEL_{service.upper()}") for service in servicos}
    candidates = []
    for org in orgs:
        if configured and org["id"] != configured:
            continue
        channels = {c["id"]: {**c, "organizationId": org["id"]} for c in listar_canais(token, org["id"])}
        if exact_ids <= channels.keys():
            candidates.append(channels)
    if len(candidates) != 1:
        raise RuntimeError("configured exact channel IDs must belong to one unique organization")
    canais = candidates[0]
    alvos, erros = {}, []
    for servico in servicos:
        var = f"BUFFER_CHANNEL_{servico.upper()}"
        canal = canais.get(os.environ.get(var, ""))
        if not os.environ.get(var):
            erros.append(f"{var} ausente")
        elif canal is None:
            erros.append(f"{var}={os.environ[var]} nao esta na org do Buffer")
        elif canal["service"] != servico:
            erros.append(f"{var}={canal['id']} e um canal {canal['service']}, nao {servico}")
        elif canal.get("isDisconnected") or canal.get("isLocked"):
            erros.append(f"{var}={canal['id']} ({canal.get('name')}) desconectado ou bloqueado")
        else:
            alvos[servico] = canal
    if erros:
        raise RuntimeError(redigir("canais do Buffer: " + "; ".join(erros)))
    return alvos


def texto_do_post(meta: dict) -> str:
    """Legenda: descricao, linha de credito da trilha (CC-BY exige atribuicao) e hashtags."""
    tags = " ".join(meta.get("hashtags", []))
    credito = str(meta.get("credito") or "").strip()
    if credito and not credito.startswith("🎵"):
        credito = f"🎵 {credito}"
    partes = [meta.get("descricao", "").strip(), credito, tags]
    return "\n\n".join(p for p in partes if p)


def _linhas_credito(texto: str | None) -> str:
    """Linhas nao vazias do credito, na ordem e sem espacos nas pontas."""
    return "\n".join(linha.strip() for linha in (texto or "").splitlines() if linha.strip())


def credito_do_episodio(pasta: str) -> str | None:
    from .artifacts import rights
    with open(os.path.join(pasta, "manifesto.json"), encoding="utf-8") as f:
        return rights(pasta, json.load(f))


def metadata_para(servico: str, meta: dict) -> dict:
    titulo = str(meta.get("titulo_post", ""))[:100]
    if servico == "youtube":
        return {"title": titulo, "categoryId": CATEGORIA_PADRAO,
                "madeForKids": False, "isAiGenerated": True,
                "notifySubscribers": True, "privacy": "public",
                "license": "youtube"}
    if servico == "instagram":
        return {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}
    if servico == "tiktok":
        return {"isAiGenerated": True, "title": titulo}
    raise ValueError(f"servico sem mapeamento de metadados: {servico}")


def _asset_video(servico: str, url: str, meta: dict, thumbnail_ms: int | None = None) -> dict:
    """Capa: o Buffer recusa imagem de capa em video (`thumbnailUrl`); so aceita
    `thumbnailOffset` (quadro do proprio video), e so no Instagram/TikTok. Com a
    capa queimada no frame 0 (`capa.json`), o offset e 0; sem `capa.json`,
    THUMBNAIL_OFFSET_MS. YouTube: sem campo de capa para Shorts no Buffer."""
    if servico == "youtube":
        return {"video": {"url": url,
                          "metadata": {"title": str(meta.get("titulo_post", ""))[:100]}}}
    offset = THUMBNAIL_OFFSET_MS if thumbnail_ms is None else thumbnail_ms
    return {"video": {"url": url, "metadata": {"thumbnailOffset": offset}}}


def montar_input(servico: str, canal_id: str, meta: dict, video_url: str,
                 agendar: str | None = None, rascunho: bool = False,
                 thumbnail_ms: int | None = None) -> dict:
    if not agendar and not rascunho:
        raise ValueError(
            "non-draft post without an explicit dueAt: mode would be addToQueue and each "
            "network would publish at its own queue time; pass agendar= or rascunho=True"
        )
    entrada = {
        "text": texto_do_post(meta),
        "channelId": canal_id,
        "assets": [_asset_video(servico, video_url, meta, thumbnail_ms)],
        "metadata": {servico: metadata_para(servico, meta)},
        "mode": "customScheduled" if agendar else "addToQueue",
        "schedulingType": "automatic",
        "needsApproval": False,
        "aiAssisted": True,
        "source": "dramamuse",
    }
    if agendar:
        entrada["dueAt"] = agendar
    if rascunho:
        entrada["saveToDraft"] = True
    return entrada


MUTACAO_CRIAR_POST = """
mutation CriarPost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id text dueAt channelId status } }
    ... on MutationError { message }
  }
}
"""


def criar_post(token: str, entrada: dict) -> dict:
    dados = _graphql(token, MUTACAO_CRIAR_POST, {"input": entrada})["createPost"]
    if "message" in dados:
        raise BufferRecusou(redigir(f"Buffer: {dados['message']}"))
    if "post" not in dados:
        raise RuntimeError(redigir(f"Buffer: resposta inesperada: {dados}"))
    return dados["post"]


def subir_video(caminho: str) -> str:
    """Envia o mp4 ao Cloudinary e devolve a URL publica estavel."""
    faltando = [v for v in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY",
                            "CLOUDINARY_API_SECRET") if not os.environ.get(v)]
    if faltando:
        raise RuntimeError(f"credenciais do Cloudinary ausentes: {', '.join(faltando)}")
    cloud = os.environ["CLOUDINARY_CLOUD_NAME"]
    chave = os.environ["CLOUDINARY_API_KEY"]
    segredo = os.environ["CLOUDINARY_API_SECRET"]
    ts = int(time.time())
    assinatura = hashlib.sha1(f"timestamp={ts}{segredo}".encode()).hexdigest()
    with open(caminho, "rb") as f:
        r = executar_http(requests.post, f"https://api.cloudinary.com/v1_1/{cloud}/video/upload",
                          files={"file": f},
                          data={"api_key": chave, "timestamp": ts,
                                "signature": assinatura},
                          timeout=600)
    verificar_http(r)
    return r.json()["secure_url"]


def exigir_verificacao(pasta: str) -> None:
    from .artifacts import verified
    verified(pasta)


def _perfil_da_publicacao(pasta: str, servicos: tuple[str, ...] | list[str] | None):
    """Perfil explicito, igual ao da verificacao; servicos so dentro do perfil."""
    from .contrato import canal_do_contrato, perfil

    nome = os.environ.get("DRAMAMUSE_PERFIL")
    if not nome:
        raise RuntimeError("DRAMAMUSE_PERFIL ausente; publicar exige o perfil explicito")
    contrato = perfil(nome)
    with open(os.path.join(pasta, "verificacao.json"), encoding="utf-8") as f:
        verificado = json.load(f).get("perfil", "pt_40s")
    if canal_do_contrato(verificado) != contrato.nome:
        raise RuntimeError(f"{pasta}: verificado como {verificado}, perfil ativo {contrato.nome}")
    servicos = tuple(dict.fromkeys(servicos or contrato.servicos))
    fora = [s for s in servicos if s not in contrato.servicos]
    if fora:
        raise RuntimeError(f"servicos fora do perfil {contrato.nome}: {', '.join(fora)}")
    return servicos


def _ler_publicacao(pasta: str) -> dict:
    from .journal_publicacao import Journal
    return Journal(pasta).data or {}


def exigir_sem_publicacao_pendente(pasta: str) -> None:
    from .journal_publicacao import Journal
    if Journal(pasta).pending():
        raise RuntimeError("publicacao incerto ou pendente exige reconciliacao antes de alterar episodio")


def estado_publicacao(pasta: str) -> str | None:
    from . import artifacts
    from .journal_publicacao import Journal
    with artifacts.slot(pasta):
        journal = Journal(pasta)
        if journal.legacy or journal.legacy_marker is not None:
            return "incerto"
        return journal.data.get("resumo") if journal.data else None


def _valid_schedule(schedule):
    if schedule:
        try:
            parsed = datetime.fromisoformat(schedule.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError()
        except (TypeError, ValueError):
            raise RuntimeError("schedule must be ISO8601 with timezone") from None


def _same_schedule(a, b):
    try:
        _valid_schedule(a)
        _valid_schedule(b)
        return bool(a and b and datetime.fromisoformat(a.replace("Z", "+00:00")) ==
                    datetime.fromisoformat(b.replace("Z", "+00:00")))
    except (TypeError, ValueError, RuntimeError):
        return False


def _matches_observed_content(observed, operation, service):
    return (observed.get("text") == operation["intencao"]["templates"][service]["text"] and
            observed.get("assets") == [{"source": operation["hosted"]["url"], "type": "video"}])


def _post_result(post, channel):
    if not isinstance(post, dict) or not isinstance(post.get("id"), str) or not post["id"]:
        raise RuntimeError("provider response does not prove post identity")
    if post.get("channelId", channel) != channel:
        raise RuntimeError("provider returned different exact destination")
    editorial = {"draft": "rascunho", "scheduled": "agendado", "sent": "no_ar"}.get(post.get("status"), "aceito")
    return {"id": post["id"], "canal": channel, "dueAt": post.get("dueAt"),
            "estado_editorial": editorial}


def _destination_binding(pasta, journal, services):
    """Token e canais do ambiente batem com os destinos do journal (sem olhar o recibo)."""
    _perfil_da_publicacao(pasta, services)
    token = os.environ.get("BUFFER_API_KEY")
    ids = {s: os.environ.get("BUFFER_CHANNEL_" + s.upper()) for s in services}
    if not token or not all(ids.values()):
        raise RuntimeError("explicit Buffer token and exact destination IDs required")
    intention = journal.operation["intencao"]
    if (any(intention["destinations"].get(s) != ids[s] for s in services) or
            (os.environ.get("BUFFER_ORG") and os.environ["BUFFER_ORG"] != intention["organization"])):
        raise RuntimeError("destino de publicacao mudou; historico preservado")
    return token, ids


def _validate_active_binding(pasta, journal, services, receipt):
    from . import artifacts
    _perfil_da_publicacao(pasta, services)
    token = os.environ.get("BUFFER_API_KEY")
    ids = {s: os.environ.get("BUFFER_CHANNEL_" + s.upper()) for s in services}
    if not token or not all(ids.values()):
        raise RuntimeError("explicit Buffer token and exact destination IDs required")
    if journal.data:
        intention = journal.operation["intencao"]
        if intention.get("legacy"):
            raise RuntimeError("publicacao incerto: legacy exige prova causal")
        if (intention["bundle_id"] != receipt["bundle_id"] or
                intention["receipt_sha256"] != artifacts.sha(os.path.join(pasta, "verificacao.json")) or
                intention["short_sha256"] != receipt["short_sha256"] or
                intention["perfil"] != receipt["perfil"] or
                any(intention["destinations"].get(s) != ids[s] for s in services) or
                (os.environ.get("BUFFER_ORG") and os.environ["BUFFER_ORG"] != intention["organization"])):
            raise RuntimeError("intencao de publicacao mudou; historico preservado")
    return token, ids


def _historical_observation_token(proof):
    from .contrato import canal_do_contrato, perfil
    active_profile = os.environ.get("DRAMAMUSE_PERFIL")
    if (not active_profile or active_profile != canal_do_contrato(proof.profile) or
            proof.service not in perfil(active_profile).servicos):
        raise RuntimeError("perfil ativo diverge da intencao historica")
    token = os.environ.get("BUFFER_API_KEY")
    channel = os.environ.get("BUFFER_CHANNEL_" + proof.service.upper())
    configured_org = os.environ.get("BUFFER_ORG")
    if (not token or channel != proof.channel or
            (configured_org and configured_org != proof.organization)):
        raise RuntimeError("contexto ativo diverge da intencao historica")
    channels = canais_do_perfil(token, [proof.service])
    active = channels[proof.service]
    if active["id"] != proof.channel or active["organizationId"] != proof.organization:
        raise RuntimeError("organizacao remota diverge da intencao historica")
    return token


def _observed_intention(post, channel, wire):
    result = _post_result(post, channel)
    status = post.get("status")
    if status == "draft":
        matches = bool(wire.get("saveToDraft"))
    elif status in {"scheduled", "sent"}:
        matches = not wire.get("saveToDraft") and (
            not wire.get("dueAt") or _same_schedule(post.get("dueAt"), wire["dueAt"]))
    else:
        matches = False
    if not matches:
        raise RuntimeError("observacao remota diverge da intencao congelada")
    return result


def _montar_intencao(pasta, bundle, receipt, servicos, ids, token, agendar, rascunho):
    from . import artifacts
    schedule = agendar or (None if rascunho else proximo_horario_padrao())
    _valid_schedule(schedule)
    with open(bundle / "roteiro.json", encoding="utf-8") as f:
        meta = dict(json.load(f).get("metadados", {}))
    meta["credito"] = credito_do_episodio(str(bundle))
    title, description, tags = meta.get("titulo_post"), meta.get("descricao"), meta.get("hashtags", [])
    if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 100 or
            not isinstance(description, str) or not description.strip() or
            not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)):
        raise RuntimeError("invalid approved publication metadata")
    from .capa import offset_da_capa
    offset = offset_da_capa(str(bundle), receipt["short_sha256"])
    templates = {service: montar_input(service, ids[service], meta, "verified-media",
                  agendar=schedule, rascunho=rascunho, thumbnail_ms=offset) for service in servicos}
    canais = canais_do_perfil(token, servicos)
    orgs = {canais[s]["organizationId"] for s in servicos}
    if len(orgs) != 1 or any(canais[s]["id"] != ids[s] for s in servicos):
        raise RuntimeError("resolved destination differs from prepared intention")
    return {"organization": orgs.pop(), "bundle_id": receipt["bundle_id"],
            "short_sha256": receipt["short_sha256"], "perfil": receipt["perfil"],
            "receipt_sha256": artifacts.sha(os.path.join(pasta, "verificacao.json")),
            "destinations": ids, "schedule": schedule, "draft": rascunho,
            "templates": templates}


def publicar_episodio(pasta: str, servicos: tuple[str, ...] | list[str] | None = None,
                      agendar: str | None = None, rascunho: bool = False,
                      video_url: str | None = None) -> list[dict]:
    from . import artifacts
    from .journal_publicacao import Journal
    if video_url is not None:
        raise RuntimeError("external video URL cannot prove approved immutable media identity")
    if rascunho and agendar:
        raise RuntimeError("draft cannot carry a publication schedule")
    with artifacts.slot(pasta):
        journal = Journal(pasta)
        bundle, receipt = artifacts.verified(pasta)
        servicos = _perfil_da_publicacao(pasta, servicos)
        journal.migrate(servicos, receipt["short_sha256"])
        token, ids = _validate_active_binding(pasta, journal, servicos, receipt)
        if journal.data:
            intention = journal.operation["intencao"]
            preparado = journal.data.get("resumo") == "preparado"
            muda_horario = bool(agendar and not _same_schedule(intention["schedule"], agendar))
            if preparado and muda_horario:
                # Nada saiu: a intencao congelada pode ser trocada sem editar post remoto.
                hosted = journal.operation.get("hosted")
                intention = _montar_intencao(pasta, bundle, receipt, servicos, ids, token,
                                             agendar, rascunho)
                journal.prepare(intention)
                if hosted and hosted.get("video_sha256") == receipt["short_sha256"]:
                    journal.operation["hosted"] = hosted
                    journal.operation["hosted_sha256"] = artifacts.digest(hosted)
                    journal.save()
            elif intention["draft"] != rascunho or muda_horario:
                if intention["draft"] and not rascunho and agendar:
                    return _agendar_rascunho_locked(pasta, journal, servicos, agendar)
                raise RuntimeError("intencao mudou; horario explicito necessario para editar rascunho")
            if any(journal.operation["destinos"][s]["estado"]["tipo"] == "incerto" for s in servicos):
                raise RuntimeError("publicacao incerto exige reconciliacao causal; retry bloqueado")
        else:
            intention = _montar_intencao(pasta, bundle, receipt, servicos, ids, token,
                                         agendar, rascunho)
            journal.prepare(intention)
        pending = [s for s in servicos if journal.operation["destinos"][s]["estado"]["tipo"] != "confirmado"]
        if pending:
            if "hosted" not in journal.operation:
                hosted = _host_verified(str(bundle / "short.mp4"), receipt["short_sha256"])
                if not isinstance(hosted, HostedMedia) or hosted.video_sha256 != receipt["short_sha256"]:
                    raise RuntimeError("hosting adapter did not bind immutable approved media")
                journal.operation["hosted"] = asdict(hosted)
                journal.operation["hosted_sha256"] = artifacts.digest(asdict(hosted))
                journal.save()
            hosted = journal.operation["hosted"]
            for service in pending:
                wire = json.loads(json.dumps(intention["templates"][service]))
                wire["assets"][0]["video"]["url"] = hosted["url"]
                journal.attempting(service, wire)
                response = None
                try:
                    response = criar_post(token, wire)
                    post = _observed_intention(response, ids[service], wire)
                except BufferRecusou as erro:
                    motivo = redigir(str(erro))[:300]
                    journal.refused(service, motivo)
                    raise RuntimeError(f"publicacao incompleta: Buffer recusou ({motivo}); "
                                       "retomada permitida") from None
                except Exception as erro:
                    identity = response.get("id") if isinstance(response, dict) else None
                    motivo = redigir(str(erro))[:300]
                    journal.uncertain(service, f"resultado remoto desconhecido: {motivo}",
                                      post_id=identity if isinstance(identity, str) and identity else None)
                    raise RuntimeError(f"publicacao incompleta: resultado incerto ({motivo}); "
                                       "nenhuma repeticao automatica") from None
                journal.confirmed(service, post)
        return [{"servico": service, **journal.operation["destinos"][service]["estado"]["post"]}
                for service in servicos]


QUERY_POST = """query Post($input: PostInput!) {
  post(input: $input) { id channelId channelService status dueAt text assets { source type } }
}"""
MUTACAO_EDITAR_POST = """mutation EditarPost($input: EditPostInput!) {
  editPost(input: $input) {
    ... on PostActionSuccess { post { id channelId status dueAt } }
    ... on MutationError { message }
  }
}"""


def consultar_post(token, post_id):
    return _graphql(token, QUERY_POST, {"input": {"id": post_id}})["post"]


def editar_post(token, entrada):
    result = _graphql(token, MUTACAO_EDITAR_POST, {"input": entrada})["editPost"]
    if "post" not in result:
        raise RuntimeError(redigir(f"Buffer editPost: {result.get('message', 'resposta inesperada')}"))
    return result["post"]


MUTACAO_RETIRAR_POST = """mutation RetirarPost($input: DeletePostInput!) {
  deletePost(input: $input) {
    ... on DeletePostSuccess { id }
    ... on VoidMutationError { message }
  }
}"""


def _horarios_agendados(operation):
    """dueAt dos posts confirmados; sem eles, o schedule congelado da intencao."""
    horarios = []
    for dest in operation["destinos"].values():
        estado = dest["estado"]
        if estado["tipo"] != "confirmado":
            continue
        due = (estado.get("post") or {}).get("dueAt")
        if isinstance(due, str) and due.strip():
            horarios.append(due)
    if not horarios:
        schedule = operation["intencao"].get("schedule")
        if isinstance(schedule, str) and schedule.strip():
            horarios.append(schedule)
    return horarios


def _recusar_retirada_depois_do_horario(operation):
    """Passou do horario, o episodio pode estar no ar: nao apaga nada."""
    agora = datetime.now(timezone.utc)
    for valor in _horarios_agendados(operation):
        try:
            quando = datetime.fromisoformat(valor.replace("Z", "+00:00"))
            if quando.tzinfo is None:
                raise ValueError()
        except (AttributeError, ValueError):
            raise RuntimeError(f"horario agendado ilegivel ({valor}); retirada bloqueada") from None
        if quando <= agora:
            raise RuntimeError(f"horario agendado {valor} ja passou; o episodio pode estar "
                               "no ar e nada foi apagado")


def retirar_publicacao(pasta: str, motivo: str) -> list[dict]:
    """Tira do Buffer os posts agendados e grava `retirado` no journal.

    Idempotente: destino ja retirado e pulado. Destino incerto/preparado exige
    reconciliacao; horario que ja passou nao e apagado (pode estar no ar).
    DeletePostSuccess confirma por ID; falha de rede vira `incerto` e sobe.
    """
    from . import artifacts
    from .journal_publicacao import Journal
    motivo = (motivo or "").strip()
    if not motivo:
        raise RuntimeError("retirar exige motivo (--motivo)")
    with artifacts.slot(pasta):
        journal = Journal(pasta)
        if not journal.data or journal.legacy or journal.legacy_marker is not None:
            raise RuntimeError("journal de publicacao ausente ou legado; reconciliacao necessaria")
        destinos = journal.operation["destinos"]
        for service, dest in destinos.items():
            tipo = dest["estado"]["tipo"]
            if tipo in {"incerto", "tentando", "preparado"}:
                raise RuntimeError(f"publicacao {tipo} em {service}: reconciliacao "
                                   "necessaria antes de retirar")
        pendentes = [service for service, dest in destinos.items()
                     if dest["estado"]["tipo"] == "confirmado"]
        if not pendentes:
            return []
        _recusar_retirada_depois_do_horario(journal.operation)
        # Retirar apaga pelo ID gravado: nao exige o recibo vigente (a politica do
        # verificador pode ter mudado justamente pelo defeito que motiva a retirada).
        token, _ = _destination_binding(pasta, journal, pendentes)
        retirados = []
        for service in pendentes:
            post_id = destinos[service]["estado"]["post"]["id"]
            try:
                resposta = _graphql(token, MUTACAO_RETIRAR_POST,
                                    {"input": {"id": post_id}})["deletePost"]
            except Exception as erro:
                motivo_erro = redigir(str(erro))[:300]
                journal.uncertain(service, "deletePost sem conclusao", post_id=post_id)
                raise RuntimeError(f"retirada incompleta: deletePost sem conclusao "
                                   f"({motivo_erro}); estado incerto preservado") from None
            if not isinstance(resposta, dict):
                journal.uncertain(service, "deletePost sem conclusao", post_id=post_id)
                raise RuntimeError("retirada incompleta: resposta inesperada do deletePost; "
                                   "estado incerto preservado")
            if "message" in resposta:
                raise RuntimeError(redigir(f"Buffer deletePost: {resposta['message']}"))
            if resposta.get("id") != post_id:
                journal.uncertain(service, "deletePost sem conclusao", post_id=post_id)
                raise RuntimeError("retirada incompleta: deletePost nao confirmou o mesmo "
                                   "post; estado incerto preservado")
            journal.retired(service, post_id, motivo)
            retirados.append({"servico": service, "post_id": post_id})
        return retirados


def reconciliar_publicacao(pasta, servico, evidencia=None):
    """Observe known IDs. Caller-supplied searches never prove causal noncreation."""
    from . import artifacts
    from .journal_publicacao import Journal
    if evidencia is not None:
        raise RuntimeError("evidencia causal deve vir do adaptador remoto, nunca de busca fornecida pelo chamador")
    with artifacts.slot(pasta):
        journal = Journal(pasta)
        if not journal.data or journal.legacy or servico not in journal.operation["destinos"]:
            raise RuntimeError("journal sem destino reconciliavel")
        proof = journal.observation(servico)
        token = _historical_observation_token(proof)
        try:
            observed = consultar_post(token, proof.post_id)
            if (observed.get("id") != proof.post_id or observed.get("channelId") != proof.channel or
                    observed.get("channelService") != proof.service or observed.get("text") != proof.text or
                    observed.get("assets") != [{"source": proof.media_url, "type": "video"}]):
                raise RuntimeError("observacao nao corresponde ao destino causal")
            result = _observed_intention(observed, proof.channel, proof.wire)
        except Exception:
            journal.uncertain(servico, "consulta remota sem conclusao")
            raise RuntimeError("incerto: observacao remota nao conclusiva; ID preservado") from None
        journal.confirmed(servico, result)
        return result


def agendar_rascunho(pasta, servicos, agendar):
    """Explicit transition edits each existing draft ID, never creates another post."""
    from . import artifacts
    from .journal_publicacao import Journal
    with artifacts.slot(pasta):
        return _agendar_rascunho_locked(pasta, Journal(pasta), servicos, agendar)


def _agendar_rascunho_locked(pasta, journal, servicos, agendar):
    from . import artifacts
    _valid_schedule(agendar)
    if not agendar:
        raise RuntimeError("agendar exige horario explicito")
    _, receipt = artifacts.verified(pasta)
    if not journal.data or journal.legacy:
        raise RuntimeError("journal de rascunho necessario")
    op = journal.operation
    intention = op["intencao"]
    token, _ = _validate_active_binding(pasta, journal, servicos, receipt)
    if not intention["draft"]:
        raise RuntimeError("intencao de rascunho diverge do artefato aprovado")
    for service in servicos:
        if (service not in op["destinos"] or
                os.environ.get("BUFFER_CHANNEL_" + service.upper()) != op["destinos"][service]["canal"]):
            raise RuntimeError("intencao nao contem destino exato ativo")
        dest = op["destinos"][service]
        state = dest["estado"]
        transition = dest.get("agendamento")
        if transition and not _same_schedule(transition["dueAt"], agendar):
            raise RuntimeError("intencao de agendamento mudou")
        if state["tipo"] != "confirmado":
            raise RuntimeError("incerto exige reconciliacao antes de editar")
        post_id = state["post"]["id"]
        observed = consultar_post(token, post_id)
        if (observed.get("id") != post_id or observed.get("channelId") != dest["canal"] or
                observed.get("channelService") != service or not _matches_observed_content(observed, op, service)):
            raise RuntimeError("intencao: destino remoto divergente")
        if transition and observed.get("status") == "scheduled" and _same_schedule(observed.get("dueAt"), agendar):
            journal.confirmed(service, _post_result(observed, dest["canal"]))
            continue
        if observed.get("status") != "draft":
            raise RuntimeError("intencao: post existente nao e rascunho")
        wire = {"id": post_id, "mode": "customScheduled", "dueAt": agendar,
                "saveToDraft": False, "schedulingType": "automatic"}
        dest["agendamento"] = {"dueAt": agendar, "post_id": post_id,
                               "wire_sha256": artifacts.digest(wire)}
        journal.attempting(service, wire, action="edit", post_id=post_id)
        try:
            response = editar_post(token, wire)
            if response.get("id") != post_id:
                raise RuntimeError("edit response did not confirm exact scheduled ID")
            result = _observed_intention(response, dest["canal"], wire)
        except Exception:
            journal.uncertain(service, "edicao de agendamento sem conclusao")
            raise RuntimeError("publicacao incompleta: edicao incerto; ID preservado") from None
        journal.confirmed(service, result)
    return [{"servico": s, **op["destinos"][s]["estado"]["post"]} for s in servicos]

@dataclass(frozen=True)
class HostedMedia:
    video_sha256: str
    resource_version: str
    url: str

    def __post_init__(self):
        if len(self.video_sha256) != 64 or not self.resource_version or not self.url.startswith("https://"):
            raise ValueError("invalid immutable hosting binding")


def _host_verified(caminho: str, expected_sha: str) -> HostedMedia:
    host = os.environ.get("DRAMAMUSE_HOST", "cloudinary")
    if host == "cloudinary":
        from . import host_cloudinary
        hosted = host_cloudinary.hospedar(Path(caminho), expected_sha=expected_sha,
                                          config=host_cloudinary.configurar_do_ambiente())
    elif host == "s3":
        from . import host_s3
        hosted = host_s3.hospedar(Path(caminho), expected_sha=expected_sha,
                                  config=host_s3.configurar_do_ambiente())
    else:
        raise RuntimeError("DRAMAMUSE_HOST desconhecido; use 'cloudinary' ou 's3'")
    return HostedMedia(hosted.video_sha256, hosted.resource_version, hosted.url)


def parse_binding(data) -> HostedMedia:
    """Le um binding persistido de midia hospedada: S3 antigo ou Cloudinary.

    Formato desconhecido falha fechado; nenhum post e autorizado sem um
    binding reconhecido."""
    from . import host_cloudinary, host_s3
    try:
        if not isinstance(data, dict) or set(data) != {"video_sha256", "resource_version", "url"}:
            raise ValueError()
        schema = json.loads(data["resource_version"])
        if not isinstance(schema, dict):
            raise ValueError()
        if "cloudinary_version" in schema:
            hosted = host_cloudinary.parse_binding(data)
        elif "s3_version" in schema:
            hosted = host_s3.parse_binding(data)
        else:
            raise ValueError()
        return HostedMedia(hosted.video_sha256, hosted.resource_version, hosted.url)
    except (ValueError, TypeError, KeyError):
        raise RuntimeError("binding de hospedagem persistido desconhecido; nenhuma mutacao autorizada") from None
