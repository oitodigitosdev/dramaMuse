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
    canais = {c["id"]: c for c in listar_canais(token, organizacao(token))}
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
    """Credito da trilha com a atribuicao completa (CC-BY exige autor e licenca):
    o sidecar <faixa>.credito.txt da trilha do manifesto (DRAMAMUSE_DADOS/musica),
    senao o bloco 🎵 do post.md ate a linha em branco, senao a 1a linha do
    manifesto (o que o --verificar exige no post.md)."""
    manifesto = {}
    try:
        with open(os.path.join(pasta, "manifesto.json"), encoding="utf-8") as f:
            manifesto = json.load(f) or {}
    except (OSError, ValueError):
        pass
    trilha = manifesto.get("trilha")
    if trilha:
        from . import musica

        dados = os.environ.get("DRAMAMUSE_DADOS") or "."
        bloco = _linhas_credito(musica.credito(os.path.join(dados, "musica", str(trilha))))
        if bloco:
            return f"🎵 {bloco}"
    try:
        with open(os.path.join(pasta, "post.md"), encoding="utf-8") as f:
            bloco, dentro = [], False
            for linha in f:
                texto = linha.strip()
                if not dentro:
                    if not texto.startswith("🎵"):
                        continue
                    dentro = True
                if not texto:
                    break
                bloco.append(texto)
        if bloco:
            return "\n".join(bloco)
    except OSError:
        pass
    cred = _linhas_credito(manifesto.get("credito"))
    return f"🎵 {cred.splitlines()[0]}" if cred else None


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
    """Cria um post por servico do perfil. Tenta todos; se algum falhar, grava os
    que entraram e levanta RuntimeError com os que faltaram."""
    from .verificar import sha256_arquivo

    exigir_verificacao(pasta)
    servicos = _perfil_da_publicacao(pasta, servicos)
    if agendar is None and not rascunho:
        agendar = proximo_horario_padrao()
        print(f"Agendando no horario padrao: {agendar} (18:00 Sao Paulo, todas as redes)")
    token = os.environ.get("BUFFER_API_KEY")
    if not token:
        raise RuntimeError("BUFFER_API_KEY ausente no ambiente/.env")
    canais = canais_do_perfil(token, servicos)
    sha = sha256_arquivo(os.path.join(pasta, "short.mp4"))
    feitos = _ler_publicacao(pasta)
    posts = feitos.get("posts", {}) if feitos.get("short_sha256") == sha else {}
    divergentes = [s for s in servicos if s in posts and posts[s].get("canal") != canais[s]["id"]]
    if divergentes:
        raise RuntimeError(redigir("publicacao anterior em outro canal do Buffer: " + "; ".join(
            f"{s}: {posts[s].get('canal')} -> {canais[s]['id']}" for s in divergentes)))
    for servico in servicos:
        if servico in posts:
            print(f"Buffer[{servico}] ja publicado: post {posts[servico]['id']}")
    with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
        meta = json.load(f).get("metadados", {})
    credito = credito_do_episodio(pasta)
    if credito:
        meta = {**meta, "credito": credito}
    pendentes = [s for s in servicos if s not in posts]
    from .capa import offset_da_capa
    capa_ms = offset_da_capa(pasta, sha)
    if capa_ms and pendentes:
        print(f"Capa: cartela final em {capa_ms} ms (thumbnailOffset no Instagram/TikTok)")
    url = video_url or (subir_video(os.path.join(pasta, "short.mp4")) if pendentes else None)
    falhas = []
    for servico in pendentes:
        canal = canais[servico]
        try:
            post = criar_post(token, montar_input(servico, canal["id"], meta, url,
                                                  agendar=agendar, rascunho=rascunho,
                                                  thumbnail_ms=capa_ms))
        except Exception as e:
            falhas.append(redigir(f"{servico}: {e}"))
            print(redigir(f"FALHA Buffer[{servico}] canal {canal.get('name')} ({canal['id']}): {e}"))
            continue
        posts[servico] = {"id": post["id"], "canal": canal["id"], "dueAt": post.get("dueAt")}
        print(f"Buffer[{servico}] canal {canal.get('name')} ({canal['id']}) post {post['id']} "
              f"dueAt={post.get('dueAt')} rascunho={rascunho}")
        with open(os.path.join(pasta, "publicacao.json"), "w", encoding="utf-8") as f:
            json.dump({"short_sha256": sha, "posts": posts}, f, ensure_ascii=False, indent=2)
    if falhas:
        raise RuntimeError(redigir(f"{pasta}: publicacao incompleta ({'; '.join(falhas)})"))
    return [{"servico": s, **posts[s]} for s in servicos]
