"""Publica episodios no Buffer (GraphQL): video + metadados por plataforma.

Exige BUFFER_API_KEY (https://publish.buffer.com/settings/api) e, para subir o
mp4, CLOUDINARY_CLOUD_NAME/CLOUDINARY_API_KEY/CLOUDINARY_API_SECRET — o Buffer
nao tem upload: ele so baixa a midia de uma URL publica e estavel no momento
da publicacao (guia "Hosting Media").
"""
from __future__ import annotations

import hashlib
import json
import os
import time

import requests

API_BUFFER = "https://api.buffer.com"
SERVICOS_PADRAO = ("youtube", "instagram", "tiktok")
CATEGORIA_PADRAO = "24"  # Entertainment (YouTube)
THUMBNAIL_OFFSET_MS = 1500


def _graphql(token: str, query: str, variaveis: dict | None = None) -> dict:
    r = requests.post(API_BUFFER,
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json"},
                      json={"query": query, "variables": variaveis or {}},
                      timeout=60)
    r.raise_for_status()
    dados = r.json()
    if dados.get("errors"):
        raise RuntimeError(f"Buffer GraphQL: {dados['errors']}")
    return dados.get("data") or {}


def organizacao(token: str) -> str:
    env = os.environ.get("BUFFER_ORG")
    if env:
        return env
    orgs = _graphql(token, "query { account { organizations { id } } }")["account"]["organizations"]
    if not orgs:
        raise RuntimeError("nenhuma organizacao na conta do Buffer")
    return orgs[0]["id"]


def listar_canais(token: str) -> dict[str, str]:
    """service -> channel id, ex.: {"youtube": "6ab...", "instagram": "6ab..."}."""
    org = organizacao(token)
    dados = _graphql(
        token,
        "query ($org: OrganizationId!) { channels(input: { organizationId: $org })"
        " { id service } }",
        {"org": org},
    )
    return {c["service"]: c["id"] for c in dados["channels"]}


def texto_do_post(meta: dict) -> str:
    tags = " ".join(meta.get("hashtags", []))
    return f"{meta.get('descricao', '').strip()}\n\n{tags}".strip()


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


def _asset_video(servico: str, url: str, meta: dict) -> dict:
    if servico == "youtube":
        return {"video": {"url": url,
                          "metadata": {"title": str(meta.get("titulo_post", ""))[:100]}}}
    return {"video": {"url": url, "metadata": {"thumbnailOffset": THUMBNAIL_OFFSET_MS}}}


def montar_input(servico: str, canal_id: str, meta: dict, video_url: str,
                 agendar: str | None = None, rascunho: bool = False) -> dict:
    entrada = {
        "text": texto_do_post(meta),
        "channelId": canal_id,
        "assets": [_asset_video(servico, video_url, meta)],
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
        raise RuntimeError(f"Buffer: {dados['message']}")
    if "post" not in dados:
        raise RuntimeError(f"Buffer: resposta inesperada: {dados}")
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
        r = requests.post(f"https://api.cloudinary.com/v1_1/{cloud}/video/upload",
                          files={"file": f},
                          data={"api_key": chave, "timestamp": ts,
                                "signature": assinatura},
                          timeout=600)
    r.raise_for_status()
    return r.json()["secure_url"]


def exigir_verificacao(pasta: str) -> None:
    """So publica o short.mp4 exato que passou no `--verificar`."""
    from .verificar import sha256_arquivo

    caminho = os.path.join(pasta, "verificacao.json")
    if not os.path.exists(caminho):
        raise RuntimeError(f"{pasta}: sem verificacao.json; rode dramamuse --verificar {pasta}")
    with open(caminho, encoding="utf-8") as f:
        rel = json.load(f)
    if not rel.get("ok"):
        motivos = [f"{c['nome']}: {c['valor']}" for c in rel.get("checagens", []) if not c["ok"]]
        raise RuntimeError(f"{pasta}: reprovado na verificacao ({'; '.join(motivos)})")
    if rel.get("short_sha256") != sha256_arquivo(os.path.join(pasta, "short.mp4")):
        raise RuntimeError(f"{pasta}: short.mp4 mudou depois da verificacao; verifique de novo")


def publicar_episodio(pasta: str, servicos: tuple[str, ...] | list[str] = SERVICOS_PADRAO,
                      agendar: str | None = None, rascunho: bool = False,
                      video_url: str | None = None) -> list[dict]:
    exigir_verificacao(pasta)
    token = os.environ.get("BUFFER_API_KEY")
    if not token:
        raise RuntimeError("BUFFER_API_KEY ausente no ambiente/.env")
    canais = listar_canais(token)
    alvos = []
    for servico in servicos:
        if canais.get(servico):
            alvos.append(servico)
        else:
            print(f"Aviso: canal {servico} nao conectado no Buffer — pulando.")
    if not alvos:
        return []
    with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
        meta = json.load(f).get("metadados", {})
    url = video_url or subir_video(os.path.join(pasta, "short.mp4"))
    publicados = []
    for servico in alvos:
        post = criar_post(token, montar_input(servico, canais[servico], meta, url,
                                              agendar=agendar, rascunho=rascunho))
        print(f"Buffer[{servico}] post {post['id']} dueAt={post.get('dueAt')} "
              f"rascunho={rascunho}")
        publicados.append({"servico": servico, **post})
    return publicados
