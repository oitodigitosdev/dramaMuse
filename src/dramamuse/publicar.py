"""Publica episodios no Buffer (GraphQL): video + metadados por plataforma.

Exige BUFFER_API_KEY (https://publish.buffer.com/settings/api) e, para subir o
mp4, CLOUDINARY_CLOUD_NAME/CLOUDINARY_API_KEY/CLOUDINARY_API_SECRET — o Buffer
nao tem upload: ele so baixa a midia de uma URL publica e estavel no momento
da publicacao (guia "Hosting Media").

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
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict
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
    `thumbnailOffset` (quadro do proprio video), e so no Instagram/TikTok. Com cartela
    final (`capa.json`), o offset aponta para a capa; sem ela, THUMBNAIL_OFFSET_MS.
    YouTube: sem campo de capa para Shorts no Buffer."""
    if servico == "youtube":
        return {"video": {"url": url,
                          "metadata": {"title": str(meta.get("titulo_post", ""))[:100]}}}
    return {"video": {"url": url,
                      "metadata": {"thumbnailOffset": thumbnail_ms or THUMBNAIL_OFFSET_MS}}}


def montar_input(servico: str, canal_id: str, meta: dict, video_url: str,
                 agendar: str | None = None, rascunho: bool = False,
                 thumbnail_ms: int | None = None) -> dict:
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
    ... on PostActionSuccess { post { id text dueAt } }
    ... on MutationError { message }
  }
}
"""


def criar_post(token: str, entrada: dict) -> dict:
    dados = _graphql(token, MUTACAO_CRIAR_POST, {"input": entrada})["createPost"]
    if "message" in dados:
        raise RuntimeError(redigir(f"Buffer: {dados['message']}"))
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
    from .contrato import perfil

    nome = os.environ.get("DRAMAMUSE_PERFIL")
    if not nome:
        raise RuntimeError("DRAMAMUSE_PERFIL ausente; publicar exige o perfil explicito")
    contrato = perfil(nome)
    with open(os.path.join(pasta, "verificacao.json"), encoding="utf-8") as f:
        verificado = json.load(f).get("perfil", "pt_40s")
    if verificado != contrato.nome:
        raise RuntimeError(f"{pasta}: verificado como {verificado}, perfil ativo {contrato.nome}")
    servicos = tuple(dict.fromkeys(servicos or contrato.servicos))
    fora = [s for s in servicos if s not in contrato.servicos]
    if fora:
        raise RuntimeError(f"servicos fora do perfil {contrato.nome}: {', '.join(fora)}")
    return servicos


def _ler_publicacao(pasta: str) -> dict:
    caminho = os.path.join(pasta, "publicacao.json")
    if not os.path.exists(caminho):
        return {}
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def publicar_episodio(pasta: str, servicos: tuple[str, ...] | list[str] | None = None,
                      agendar: str | None = None, rascunho: bool = False,
                      video_url: str | None = None) -> list[dict]:
    from . import artifacts
    if video_url is not None:
        raise RuntimeError("external video URL cannot prove approved immutable media identity")
    if rascunho and agendar:
        raise RuntimeError("draft cannot carry a publication schedule")
    with artifacts.slot(pasta):
        bundle, receipt = artifacts.verified(pasta)
        servicos = _perfil_da_publicacao(pasta, servicos)
        schedule = agendar or (None if rascunho else proximo_horario_padrao())
        if schedule:
            try:
                parsed = datetime.fromisoformat(schedule.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    raise ValueError("timezone required")
            except (TypeError, ValueError):
                raise RuntimeError("schedule must be ISO8601 with timezone") from None
        with open(bundle / "roteiro.json", encoding="utf-8") as f:
            meta = dict(json.load(f).get("metadados", {}))
        meta["credito"] = credito_do_episodio(str(bundle))
        title, description, tags = meta.get("titulo_post"), meta.get("descricao"), meta.get("hashtags", [])
        if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 100 or
                not isinstance(description, str) or not description.strip() or
                not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)):
            raise RuntimeError("invalid approved publication metadata")
        token = os.environ.get("BUFFER_API_KEY")
        ids = {service: os.environ.get(f"BUFFER_CHANNEL_{service.upper()}") for service in servicos}
        if not token or not all(ids.values()):
            raise RuntimeError("explicit Buffer token and exact destination IDs required")
        marker = os.path.join(pasta, "publicacao-tentativa.json")
        if os.path.exists(marker) or _ler_publicacao(pasta):
            raise RuntimeError("existing publication requires journal reconciliation; refusing blind retry")
        from .capa import offset_da_capa
        offset = offset_da_capa(str(bundle), receipt["short_sha256"])
        templates = {service: montar_input(service, ids[service], meta, "verified-media",
                      agendar=schedule, rascunho=rascunho, thumbnail_ms=offset) for service in servicos}
        canonical = json.dumps(templates, sort_keys=True, ensure_ascii=False)
        canais = canais_do_perfil(token, servicos)
        if any(canais[service]["id"] != ids[service] for service in servicos):
            raise RuntimeError("resolved destination differs from prepared intention")
        intention = {"organization": canais[servicos[0]]["organizationId"], "schema": 2, "bundle_id": receipt["bundle_id"],
                     "receipt_sha256": artifacts.sha(os.path.join(pasta, "verificacao.json")),
                     "destinations": ids, "schedule": schedule, "draft": rascunho,
                     "templates": json.loads(canonical), "state": "prepared"}
        artifacts.atomic_json(marker, intention)
        hosted = _host_verified(str(bundle / "short.mp4"), receipt["short_sha256"])
        if not isinstance(hosted, HostedMedia) or hosted.video_sha256 != receipt["short_sha256"]:
            raise RuntimeError("hosting adapter did not bind immutable approved media")
        intention["hosted"] = asdict(hosted)
        posts = {}
        for service in servicos:
            wire = json.loads(canonical)[service]
            wire["assets"][0]["video"]["url"] = hosted.url
            intention.update(state="attempting", service=service, wire=wire,
                             wire_sha256=artifacts.digest(wire), posts=posts)
            artifacts.atomic_json(marker, intention)
            try:
                post = criar_post(token, wire)
            except BaseException:
                intention["state"] = "uncertain"
                artifacts.atomic_json(marker, intention)
                raise
            posts[service] = {"id": post["id"], "canal": ids[service], "dueAt": post.get("dueAt")}
            intention.update(state="confirmed", posts=posts)
            artifacts.atomic_json(marker, intention)
            artifacts.atomic_json(os.path.join(pasta, "publicacao.json"),
                                  {"short_sha256": receipt["short_sha256"], "posts": posts,
                                   "bundle_id": receipt["bundle_id"]})
        return [{"servico": service, **posts[service]} for service in servicos]


@dataclass(frozen=True)
class HostedMedia:
    video_sha256: str
    resource_version: str
    url: str

    def __post_init__(self):
        if len(self.video_sha256) != 64 or not self.resource_version or not self.url.startswith("https://"):
            raise ValueError("invalid immutable hosting binding")


def _host_verified(caminho: str, expected_sha: str) -> HostedMedia:
    raise RuntimeError("Cloudinary versioned URL is not an immutable resource guarantee; "
                       "configure an immutable byte-preserving hosting adapter before Buffer creation")
