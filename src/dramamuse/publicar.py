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
import re
import time
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

import requests

from .utils import executar_http, redigir, verificar_http
from .journal_publicacao import Resumo

API_BUFFER = "https://api.buffer.com"
CATEGORIA_PADRAO = "24"  # Entertainment (YouTube)
THUMBNAIL_OFFSET_MS = 1500
# Horario padrao de publicacao: 18:00 de Sao Paulo em todas as redes (Marcos, 2026-10-08).
# Vale quando --publicar vem sem --agendar (e sem --rascunho): todas as plataformas no mesmo horario.
FUSO_PADRAO = ZoneInfo("America/Sao_Paulo")
HORARIO_PADRAO = (18, 0)
MARGEM_PADRAO = timedelta(minutes=30)  # o Buffer precisa baixar o video antes do horario


class BufferRecusou(RuntimeError):
    """O Buffer recusou o createPost (MutationError): nenhum post foi criado."""


class BufferPostNaoEncontrado(RuntimeError):
    """O Buffer informou conclusivamente que o post nao existe."""


def _erro_graphql_nao_encontrado(errors: object) -> bool:
    if not isinstance(errors, list) or not errors:
        return False
    for err in errors:
        if not isinstance(err, dict):
            return False
        msg = str(err.get("message") or "").lower()
        code = str((err.get("extensions") or {}).get("code") or "").upper()
        if any(auth in msg for auth in ("unauthorized", "forbidden", "unauthenticated")) or code in {
                "UNAUTHENTICATED", "FORBIDDEN"}:
            return False
        if code != "NOT_FOUND" and "not found" not in msg:
            return False
    return True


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
        msg = redigir(f"Buffer GraphQL: {dados['errors']}")
        if _erro_graphql_nao_encontrado(dados["errors"]):
            raise BufferPostNaoEncontrado(msg)
        raise RuntimeError(msg)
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


def _canais_da_conta(token: str, servicos: tuple[str, ...] | list[str],
                     *, exigir_conectado: bool = True) -> dict[str, dict]:
    """Resolve servico -> canal do Buffer pelo ID exato e org unica."""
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
        elif exigir_conectado and (canal.get("isDisconnected") or canal.get("isLocked")):
            erros.append(f"{var}={canal['id']} ({canal.get('name')}) desconectado ou bloqueado")
        else:
            alvos[servico] = canal
    if erros:
        raise RuntimeError(redigir("canais do Buffer: " + "; ".join(erros)))
    return alvos


def canais_do_perfil(token: str, servicos: tuple[str, ...] | list[str]) -> dict[str, dict]:
    """servico -> canal do Buffer, so pelo ID em BUFFER_CHANNEL_<SERVICO>.
    Nunca escolhe canal pelo tipo; junta todos os problemas num erro so."""
    return _canais_da_conta(token, servicos, exigir_conectado=True)


def texto_do_post(meta: dict) -> str:
    """Legenda: descricao, linha de credito da trilha (CC-BY exige atribuicao) e hashtags."""
    tags = " ".join(meta.get("hashtags", []))
    credito = str(meta.get("credito") or "").strip()
    if credito and not credito.startswith("🎵"):
        credito = f"🎵 {credito}"
    partes = [meta.get("descricao", "").strip(), credito, tags]
    return "\n\n".join(p for p in partes if p)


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


from .journal_publicacao import exigir_sem_publicacao_pendente as exigir_sem_publicacao_pendente


def estado_publicacao(pasta: str) -> Resumo | None:
    from . import artifacts
    from .journal_publicacao import RESUMOS, Journal
    with artifacts.slot(pasta):
        journal = Journal(pasta)
        if journal.legacy or journal.legacy_marker is not None:
            return "incerto"
        if not journal.data:
            return None
        if "resumo" not in journal.data:
            raise RuntimeError(f"resumo ausente em {journal.path}")
        resumo = journal.data["resumo"]
        if not isinstance(resumo, str) or resumo not in RESUMOS:
            raise RuntimeError(f"resumo {resumo!r} desconhecido em {journal.path}")
        return cast(Resumo, resumo)


def _agora() -> datetime:
    """Relogio do envio novo; os testes trocam por um instante fixo."""
    return datetime.now(timezone.utc)


def _valid_schedule(schedule):
    if schedule:
        try:
            parsed = datetime.fromisoformat(schedule.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError()
        except (TypeError, ValueError):
            raise RuntimeError("schedule must be ISO8601 with timezone") from None


def _exigir_horario_futuro(schedule):
    """Novo envio/agendamento exige instante estritamente futuro (fuso absoluto)."""
    if not schedule:
        return
    _valid_schedule(schedule)
    quando = datetime.fromisoformat(schedule.replace("Z", "+00:00"))
    if quando <= _agora():
        raise RuntimeError(f"horario {schedule} ja passou ou e agora; "
                           "novo envio exige horario futuro")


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
    editorial: dict[str, Resumo] = {"draft": "rascunho", "scheduled": "agendado", "sent": "no_ar"}
    return {"id": post["id"], "canal": channel, "dueAt": post.get("dueAt"),
            "estado_editorial": editorial.get(post.get("status"), "aceito")}


def _destination_binding(journal, services):
    """Token, perfil e canais do ambiente batem com o journal (sem ler verificacao.json)."""
    from .contrato import canal_do_contrato, perfil
    intention = journal.operation["intencao"]
    if intention.get("legacy"):
        raise RuntimeError("publicacao legada exige reconciliacao causal antes de retirar")
    journal_profile = intention.get("perfil")
    active_profile = os.environ.get("DRAMAMUSE_PERFIL")
    try:
        contrato = perfil(active_profile) if active_profile else None
    except ValueError:
        contrato = None
    if (not active_profile or contrato is None or not isinstance(journal_profile, str) or
            not journal_profile or contrato.nome != canal_do_contrato(journal_profile) or
            any(s not in contrato.servicos for s in services)):
        raise RuntimeError("perfil ativo diverge da intencao do journal")
    token = os.environ.get("BUFFER_API_KEY")
    ids = {s: os.environ.get("BUFFER_CHANNEL_" + s.upper()) for s in services}
    if not token or not all(ids.values()):
        raise RuntimeError("explicit Buffer token and exact destination IDs required")
    if (any(intention["destinations"].get(s) != ids[s] for s in services) or
            (os.environ.get("BUFFER_ORG") and os.environ["BUFFER_ORG"] != intention["organization"])):
        raise RuntimeError("destino de publicacao mudou; historico preservado")
    for s in services:
        dest = journal.operation["destinos"][s]
        post = dest["estado"].get("post")
        if isinstance(post, dict) and "canal" in post and post["canal"] is not None and post["canal"] != dest["canal"]:
            raise RuntimeError("destino de publicacao diverge do canal gravado no post")
    return token, ids


def _recibo_mudou(pasta, intention, receipt) -> bool:
    """O recibo aprovado no disco nao e o que a intencao congelada registrou."""
    from . import artifacts
    return (intention["bundle_id"] != receipt["bundle_id"] or
            intention["receipt_sha256"] != artifacts.sha(os.path.join(pasta, "verificacao.json")))


def _validate_active_binding(pasta, journal, services, receipt):
    _perfil_da_publicacao(pasta, services)
    token = os.environ.get("BUFFER_API_KEY")
    ids = {s: os.environ.get("BUFFER_CHANNEL_" + s.upper()) for s in services}
    if not token or not all(ids.values()):
        raise RuntimeError("explicit Buffer token and exact destination IDs required")
    if journal.data:
        intention = journal.operation["intencao"]
        if intention.get("legacy"):
            raise RuntimeError("publicacao incerto: legacy exige prova causal")
        if (intention["short_sha256"] != receipt["short_sha256"] or
                intention["perfil"] != receipt["perfil"] or
                any(intention["destinations"].get(s) != ids[s] for s in services) or
                (os.environ.get("BUFFER_ORG") and os.environ["BUFFER_ORG"] != intention["organization"]) or
                (_recibo_mudou(pasta, intention, receipt) and
                 not _recibo_renovavel(pasta, journal, intention, receipt))):
            raise RuntimeError("intencao de publicacao mudou; historico preservado")
    return token, ids


def _nada_enviado(journal) -> bool:
    """Todos os destinos em `preparado`: nenhum createPost/editPost foi tentado."""
    if not journal.data or journal.legacy or journal.legacy_marker is not None:
        return False
    destinos = journal.operation["destinos"]
    return bool(destinos) and all(d["estado"]["tipo"] == "preparado" for d in destinos.values())


def _destino_estritamente_preparado(dest: dict) -> bool:
    """Preparado sem tentativa, wire ou transicao: nada saiu para aquela rede."""
    return (dest.get("estado", {}).get("tipo") == "preparado" and
            not dest.get("tentativas") and "wire" not in dest and
            "wire_sha256" not in dest and "agendamento" not in dest)


def _parcial_reprogramavel(journal) -> bool:
    """Uma rede confirmada e as demais estritamente preparadas, sem tentativa."""
    if not journal.data or journal.legacy or journal.legacy_marker is not None:
        return False
    destinos = journal.operation["destinos"]
    tipos = [d["estado"]["tipo"] for d in destinos.values()]
    return ("confirmado" in tipos and "preparado" in tipos and
            all(tipo == "confirmado" or _destino_estritamente_preparado(dest)
                for tipo, dest in zip(tipos, destinos.values(), strict=True)))


def _horario_vencido(schedule) -> bool:
    """O horario congelado ja passou (ou e ilegivel/ausente): nao prova futuro."""
    if not isinstance(schedule, str) or not schedule.strip():
        return False
    try:
        quando = datetime.fromisoformat(schedule.replace("Z", "+00:00"))
    except ValueError:
        return False
    if quando.tzinfo is None:
        return False
    return quando <= _agora()


def _apenas_jev_atualizado_v1_para_v2(pasta: str, intention: dict, receipt: dict,
                                      inventario_anterior: str) -> bool:
    """True so quando o bundle congelado e o novo diferem exclusivamente no
    campo `jev` de `roteiro.json` (upgrade de recibo v1 obsoleto para v2 valido).

    Qualquer outro artefato alterado ou qualquer outro campo de `roteiro.json`
    alterado retorna False e preserva a recusa da intencao congelada.
    """
    from . import artifacts, temas
    from .contrato import perfil

    old_bundle_id = intention.get("bundle_id")
    if not isinstance(old_bundle_id, str) or not re.fullmatch(r"[0-9a-f]{64}", old_bundle_id):
        return False
    bundles_root = Path(pasta).parent / ".bundles"
    if not bundles_root.is_dir() or bundles_root.is_symlink():
        return False
    new_bundle_name = receipt.get("bundle")
    if not isinstance(new_bundle_name, str) or Path(new_bundle_name).name != new_bundle_name:
        return False
    new_bundle = bundles_root / new_bundle_name
    if new_bundle.is_symlink() or not new_bundle.is_dir():
        return False
    new_inv = receipt.get("inventory")
    if not isinstance(new_inv, dict):
        return False
    old_bundle = None
    old_inv = None
    for cand in sorted(bundles_root.glob(f"{old_bundle_id}-*")):
        if cand.is_symlink() or not cand.is_dir():
            continue
        try:
            cand_inv = artifacts.inventory(cand)
        except (OSError, RuntimeError, ValueError):
            continue
        if artifacts.digest(cand_inv) == inventario_anterior:
            old_bundle = cand
            old_inv = cand_inv
            break
    if old_bundle is None or old_inv is None:
        return False
    if ({k: v for k, v in old_inv.items() if k != "roteiro.json"}
            != {k: v for k, v in new_inv.items() if k != "roteiro.json"}):
        return False
    try:
        old_roteiro = json.loads((old_bundle / "roteiro.json").read_text(encoding="utf-8"))
        new_roteiro = json.loads((new_bundle / "roteiro.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(old_roteiro, dict) or not isinstance(new_roteiro, dict):
        return False
    if (temas.roteiro_para_recibo(old_roteiro)
            != temas.roteiro_para_recibo(new_roteiro)):
        return False
    continuidade_path = old_bundle / "continuidade.txt"
    try:
        continuidade = (continuidade_path.read_text(encoding="utf-8")
                        if continuidade_path.is_file() else "")
    except OSError:
        return False
    try:
        ct = perfil(receipt["perfil"]) if receipt.get("perfil") else None
    except (KeyError, ValueError):
        return False
    return (temas.recibo_jev_obsoleto(
                old_roteiro.get("jev"), old_roteiro, False,
                continuidade=continuidade, contrato=ct)
            and temas.recibo_jev_valido(
                new_roteiro.get("jev"), new_roteiro, False,
                continuidade=continuidade, contrato=ct))


def _recibo_renovavel(pasta, journal, intention, receipt) -> bool:
    """Recibo aprovado novo (re-verificacao/deploy) descreve a mesma midia e o mesmo inventario.

    So vale para journal sem envio: `bundle_id`/`receipt_sha256` novos com o
    mesmo `short.mp4` e o mesmo inventario da intencao congelada (ou upgrade
    exclusivo de `roteiro.json["jev"]` de v1 obsoleto para v2 valido). Qualquer
    destino ja enviado (`tentando`/`incerto`/`confirmado`/`retirado`) recusa:
    aquele envio aconteceu sob o recibo antigo.
    """
    from . import artifacts
    if not _nada_enviado(journal) or intention.get("legacy"):
        return False
    if intention["short_sha256"] != receipt["short_sha256"]:
        return False
    inventario = intention.get("inventory_sha256")
    if isinstance(inventario, str) and inventario:
        if artifacts.digest(receipt["inventory"]) == inventario:
            return True
        return _apenas_jev_atualizado_v1_para_v2(pasta, intention, receipt, inventario)
    # Journal gravado antes do campo: so o bundle_id (inventario + contrato +
    # politica) prova o mesmo inventario; politica trocada por deploy nao prova.
    return intention["bundle_id"] == receipt["bundle_id"]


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
    _exigir_horario_futuro(schedule)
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
            "inventory_sha256": artifacts.digest(receipt["inventory"]),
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
            if any(d["estado"]["tipo"] == "retirado" for d in journal.operation["destinos"].values()):
                raise RuntimeError("publicacao retirada; episodio retirado nao pode ser republicado")
            preparado = _nada_enviado(journal)
            muda_horario = bool(agendar and not _same_schedule(intention["schedule"], agendar))
            recibo_novo = _recibo_mudou(pasta, intention, receipt)
            if preparado and (muda_horario or recibo_novo):
                # Nada saiu: a intencao congelada pode ser trocada sem editar post remoto.
                if not muda_horario and rascunho != bool(intention["draft"]):
                    raise RuntimeError("intencao mudou; horario explicito necessario para editar rascunho")
                journal.rebind(_montar_intencao(
                    pasta, bundle, receipt, servicos, ids, token,
                    agendar if muda_horario else intention["schedule"],
                    rascunho if muda_horario else bool(intention["draft"])),
                    "re-vinculo ao recibo aprovado novo" if recibo_novo
                    else "horario novo antes de qualquer envio")
                intention = journal.operation["intencao"]
            elif (not intention["draft"] and not rascunho and agendar and muda_horario and
                  _horario_vencido(intention["schedule"]) and _parcial_reprogramavel(journal)):
                # Rede(s) confirmada(s) e demais estritamente preparadas quando o
                # horario venceu entre elas: reprograma so as pendentes, sem tocar
                # no wire/ID das confirmadas nem abrir novo envio.
                journal.reprogramar_pendentes(
                    _montar_intencao(pasta, bundle, receipt, servicos, ids, token,
                                     agendar, False),
                    "horario novo para redes pendentes depois de o horario vencer entre redes")
                intention = journal.operation["intencao"]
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
            # Retomada pendente: horario congelado no passado nao pode gerar envio novo.
            _exigir_horario_futuro(intention["schedule"])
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
                # Horario pode vencer durante o upload ou entre redes: cada wire
                # revalida o proprio dueAt antes de qualquer tentativa registrada,
                # para nenhuma chamada sair e nada ficar incerto.
                _exigir_horario_futuro(wire.get("dueAt"))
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


def _validar_horario_futuro(valor: object, agora: datetime) -> None:
    try:
        if not isinstance(valor, str) or not valor.strip():
            raise ValueError()
        quando = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        if quando.tzinfo is None:
            raise ValueError()
    except (AttributeError, TypeError, ValueError):
        raise RuntimeError(f"horario agendado ilegivel ({valor}); retirada bloqueada") from None
    if quando <= agora:
        raise RuntimeError(f"horario agendado {valor} ja passou; o episodio pode estar "
                           "no ar e nada foi apagado")


def _post_gravado_do_destino(dest: dict) -> dict | None:
    estado = dest["estado"]
    post = estado.get("post")
    if isinstance(post, dict):
        return post
    if _incerto_de_retirada(dest):
        for tent in reversed(dest.get("tentativas") or []):
            anterior = tent.get("anterior")
            if isinstance(anterior, dict) and isinstance(anterior.get("post"), dict):
                return anterior["post"]
    return None


def _recusar_retirada_depois_do_horario(operation):
    """Passou do horario, ja esta no ar ou nao tem horario verificavel: nao apaga nada."""
    agora = datetime.now(timezone.utc)
    intencao = operation["intencao"]
    is_draft = bool(intencao.get("draft"))
    schedule = intencao.get("schedule")
    if isinstance(schedule, str) and schedule.strip():
        _validar_horario_futuro(schedule, agora)
    for service, dest in operation["destinos"].items():
        estado = dest["estado"]
        if estado["tipo"] == "retirado":
            continue
        post = _post_gravado_do_destino(dest)
        if post and post.get("estado_editorial") == "no_ar":
            raise RuntimeError(f"publicacao em {service} ja esta no ar; retirada bloqueada")
        horarios = []
        if post and isinstance(post.get("dueAt"), str) and post["dueAt"].strip():
            horarios.append(post["dueAt"])
        agendamento = dest.get("agendamento")
        if isinstance(agendamento, dict) and isinstance(agendamento.get("dueAt"), str) and agendamento["dueAt"].strip():
            horarios.append(agendamento["dueAt"])
        if not horarios and isinstance(schedule, str) and schedule.strip():
            horarios.append(schedule)
        for valor in horarios:
            _validar_horario_futuro(valor, agora)
        precisa_horario = (
            (not is_draft) or
            bool(agendamento) or
            bool(post and post.get("estado_editorial") == "agendado")
        )
        if estado["tipo"] in {"confirmado", "incerto"} and precisa_horario and not horarios:
            raise RuntimeError(f"horario agendado ausente ou nao verificavel em {service}; "
                               "retirada bloqueada")


def _incerto_de_retirada(dest: dict) -> bool:
    estado = dest["estado"]
    if estado["tipo"] not in {"incerto", "tentando"}:
        return False
    post_id = estado.get("post_id")
    if not isinstance(post_id, str) or not post_id:
        return False
    tentativas = dest.get("tentativas") or []
    if tentativas and tentativas[-1].get("acao") == "delete":
        return True
    if estado["tipo"] == "tentando":
        return False
    motivo = str(estado.get("motivo") or "")
    return motivo.startswith("deletePost")


def _erro_post_nao_encontrado(erro: BaseException) -> bool:
    if isinstance(erro, (requests.RequestException, OSError)):
        return False
    if isinstance(erro, BufferPostNaoEncontrado):
        return True
    if isinstance(erro, RuntimeError):
        texto = str(erro).lower()
        return texto.startswith("buffer graphql:") and "not found" in texto and not any(
            auth in texto for auth in ("unauthorized", "forbidden", "unauthenticated", "401", "403")
        )
    return False


def _consultar_ausencia_ou_post(token: str, post_id: str) -> dict | None:
    try:
        return consultar_post(token, post_id)
    except Exception as erro:
        if _erro_post_nao_encontrado(erro):
            return None
        raise


def retirar_publicacao(pasta: str, motivo: str) -> list[dict]:
    """Tira do Buffer os posts agendados e grava `retirado` no journal.

    Idempotente: destino ja retirado e pulado. Destino incerto de criacao/edicao
    ou preparado exige reconciliacao; incerto gerado pela propria retirada e
    reconciliado consultando o post antes de apagar. Horario passado ou no_ar
    recusa. Canal desconectado nao impede retirar. Falha de rede no deletePost
    vira `incerto` e sobe.
    """
    from . import artifacts, auto_agendar
    from .journal_publicacao import Journal
    motivo = (motivo or "").strip()
    if not motivo:
        raise RuntimeError("retirar exige motivo (--motivo)")
    out = str(Path(pasta).resolve().parent)
    with auto_agendar._trava_agenda(out):
        with artifacts.slot(pasta):
            journal = Journal(pasta)
            if not journal.data or journal.legacy or journal.legacy_marker is not None:
                raise RuntimeError("journal de publicacao ausente ou legado; reconciliacao necessaria")
            destinos = journal.operation["destinos"]
            pendentes = []
            for service, dest in destinos.items():
                tipo = dest["estado"]["tipo"]
                if tipo == "retirado":
                    continue
                if tipo == "confirmado" or _incerto_de_retirada(dest):
                    pendentes.append(service)
                    continue
                raise RuntimeError(f"publicacao {tipo} em {service}: reconciliacao "
                                   "necessaria antes de retirar")
            if not pendentes:
                if journal.operation["intencao"].get("legacy"):
                    raise RuntimeError("journal de publicacao legado; reconciliacao necessaria")
                return []
            _recusar_retirada_depois_do_horario(journal.operation)
            # Retirar apaga pelo ID gravado: nao exige o recibo vigente (a politica do
            # verificador pode ter mudado justamente pelo defeito que motiva a retirada).
            token, ids = _destination_binding(journal, pendentes)
            try:
                canais = _canais_da_conta(token, pendentes, exigir_conectado=False)
            except RuntimeError:
                raise
            except Exception as erro:
                raise RuntimeError(redigir(f"validacao remota do Buffer falhou antes de retirar: {erro}")) from None
            expected_org = journal.operation["intencao"]["organization"]
            if any(canais[s]["id"] != ids[s] or canais[s]["organizationId"] != expected_org for s in pendentes):
                raise RuntimeError("organizacao remota diverge da intencao do journal")
            retirados = []
            for service in pendentes:
                estado = destinos[service]["estado"]
                post_id = estado["post"]["id"] if estado["tipo"] == "confirmado" else estado["post_id"]
                try:
                    observed = _consultar_ausencia_ou_post(token, post_id)
                except RuntimeError:
                    raise
                except Exception as erro:
                    motivo_erro = redigir(str(erro))[:300]
                    raise RuntimeError(f"retirada interrompida ao consultar {service}: {motivo_erro}") from None
                if observed is None:
                    journal.retired(service, post_id, motivo)
                    retirados.append({"servico": service, "post_id": post_id})
                    continue
                if not isinstance(observed, dict) or observed.get("id") != post_id:
                    raise RuntimeError(f"retirada bloqueada: resposta inesperada ao consultar {service}")
                if observed.get("channelId") != destinos[service]["canal"]:
                    raise RuntimeError(f"retirada bloqueada: canal remoto de {service} diverge do journal")
                if observed.get("channelService") and observed.get("channelService") != service:
                    raise RuntimeError(f"retirada bloqueada: servico remoto de {service} diverge do journal")
                if observed.get("status") in {"sent", "sending"}:
                    raise RuntimeError(f"retirada bloqueada: post em {service} ja foi enviado "
                                       f"({observed.get('status')})")
                due_remoto = observed.get("dueAt")
                if isinstance(due_remoto, str) and due_remoto.strip() and observed.get("status") != "draft":
                    _validar_horario_futuro(due_remoto, datetime.now(timezone.utc))
                journal.attempting(service, {"id": post_id}, action="delete", post_id=post_id)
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
                    msg = str(resposta["message"])
                    if "not found" in msg.lower():
                        try:
                            if _consultar_ausencia_ou_post(token, post_id) is None:
                                journal.retired(service, post_id, motivo)
                                retirados.append({"servico": service, "post_id": post_id})
                                continue
                        except Exception:
                            pass
                    journal.delete_refused(service, redigir(msg)[:300])
                    raise RuntimeError(redigir(f"Buffer deletePost: {msg}"))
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


def _wire_edicao_agendamento(post_id: str, agendar: str) -> dict:
    return {
        "id": post_id,
        "mode": "customScheduled",
        "dueAt": agendar,
        "saveToDraft": False,
        "schedulingType": "automatic",
    }


def _incerto_de_edicao_agendamento(dest: dict, agendar: str | None = None) -> bool:
    from . import artifacts
    from .journal_publicacao import edit_tem_origem_confirmada
    state = dest.get("estado")
    if not isinstance(state, dict) or state.get("tipo") != "incerto":
        return False
    post_id = state.get("post_id")
    transition = dest.get("agendamento")
    if not isinstance(post_id, str) or not post_id or not isinstance(transition, dict):
        return False
    due_at = transition.get("dueAt")
    if not isinstance(due_at, str) or not due_at:
        return False
    if agendar is not None and not _same_schedule(due_at, agendar):
        return False
    wire = _wire_edicao_agendamento(post_id, due_at)
    wire_sha = artifacts.digest(wire)
    if transition.get("post_id") != post_id or transition.get("wire_sha256") != wire_sha:
        return False
    if dest.get("wire") != wire or dest.get("wire_sha256") != wire_sha:
        return False
    return edit_tem_origem_confirmada(dest.get("tentativas") or [], post_id, wire_sha)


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
    if any(d["estado"]["tipo"] == "retirado" for d in op["destinos"].values()):
        raise RuntimeError("publicacao retirada; rascunho retirado nao pode ser agendado")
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
        if state["tipo"] == "retirado":
            raise RuntimeError("publicacao retirada; rascunho retirado nao pode ser agendado")
        if state["tipo"] == "confirmado":
            post_id = state["post"]["id"]
        elif _incerto_de_edicao_agendamento(dest, agendar):
            post_id = state["post_id"]
        else:
            raise RuntimeError("incerto exige reconciliacao antes de editar")
        observed = consultar_post(token, post_id)
        if (not isinstance(observed, dict) or observed.get("id") != post_id or
                observed.get("channelId") != dest["canal"] or
                observed.get("channelService") != service or not _matches_observed_content(observed, op, service)):
            raise RuntimeError("intencao: destino remoto divergente")
        if transition and observed.get("status") == "scheduled" and _same_schedule(observed.get("dueAt"), agendar):
            journal.confirmed(service, _post_result(observed, dest["canal"]))
            continue
        if observed.get("status") != "draft":
            raise RuntimeError("intencao: post existente nao e rascunho")
        # Reconciliacao de post ja agendado acima fica permitida; edicao nova exige futuro.
        _exigir_horario_futuro(agendar)
        due_at_wire = transition["dueAt"] if transition else agendar
        wire = _wire_edicao_agendamento(post_id, due_at_wire)
        dest["agendamento"] = {"dueAt": due_at_wire, "post_id": post_id,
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
