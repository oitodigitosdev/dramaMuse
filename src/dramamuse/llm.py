"""Roteiro + cenas via DeepSeek V4.1 (OpenAI-compatible), por perfil.

Cadeia de providers do roteiro, nesta ordem: OpenCode Go (primario, quando
OPENCODE_GO_API_KEY existe) e Command Code (fallback, COMMANDCODE_API_KEY,
COMMAND_CODE_API_KEY ou ~/.commandcode/auth.json). `DRAMAMUSE_LLM_BASE` ou
`DRAMAMUSE_LLM_MODEL` setado vira UM provider "override", sem fallback: o OpenCode Go e
detectado pela base conter "opencode.ai". Troca de provider na hora em 401/402 e em
400/403 de credito/billing (inclusive 403 MODEL_NOT_IN_PLAN); falha transitoria
(timeout/429/5xx) gasta as 3 tentativas no provider atual e so entao cai no proximo.

O perfil PT usa o SYSTEM/prompt de sempre; o en_folclore tem SYSTEM/prompt proprios em
ingles (M3 da spec), com JSON de 2 imagens por cena e PROIBIDOS EN. Com dry_run=True usa
um roteiro modelo deterministico, para o pipeline ser testavel offline; fora do dry-run
a falta das duas credenciais aborta. O job das 20:30 nao carrega /root/.hermes/.env
sozinho: quem instala exporta OPENCODE_GO_API_KEY sem ecoar o valor.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Callable, NamedTuple

import requests

from .contrato import perfil_ativo

# Roteiro no provider Command Code (OpenAI-compatible): DeepSeek V4.1.
EFFORTS_LLM = ("off", "low", "high", "max")
EFFORT_LLM_PADRAO = "max"
BASE_LLM_PADRAO = "https://api.commandcode.ai/provider/v1"
MODELO_LLM_PADRAO = "deepseek/deepseek-v4.1-flash"
# OpenCode Go: primario. O gateway exige o header x-opencode-session (400 MissingSessionID).
BASE_LLM_OC_GO = "https://opencode.ai/inference/go/openai/v1"
MODELO_LLM_OC_GO = "deepseek-v4.1-flash"
PROVEDOR_OC_GO = "opencode-go"
PROVEDOR_COMMANDCODE = "commandcode"
PROVEDOR_OVERRIDE = "override"
USER_AGENT_LLM = "dramamuse/1.0"
# Corpo de 400/403 que indica credito/billing/plano: troca de provider sem retentar.
MARCADORES_BILLING = ("insufficient credit", "insufficient credits", "billing",
                      "payment", "quota", "model_not_in_plan")
SEM_CHAVE = ("OPENCODE_GO_API_KEY e COMMANDCODE_API_KEY ausentes: sem --dry-run o roteiro "
             "exige a credencial de um provider (env OPENCODE_GO_API_KEY, "
             "COMMANDCODE_API_KEY ou COMMAND_CODE_API_KEY, ou ~/.commandcode/auth.json)")
MAX_TOKENS_LLM_PADRAO = 32000  # effort max gasta tokens de raciocinio alem do conteudo
TIMEOUT_LLM_S = 600
# Retentativa HTTP so de falha transitoria; nao consome reescrita de qualidade.
MAX_TENTATIVAS_HTTP = 3
BACKOFF_HTTP_S = (1, 2, 4)
_dormir = time.sleep


class TransitorioEsgotado(RuntimeError):
    """As tentativas HTTP transitorias acabaram: o roteiro nao foi escrito."""


def _status_http(erro: BaseException) -> int | None:
    resposta = getattr(erro, "response", None)
    status = getattr(resposta, "status_code", None)
    return status if isinstance(status, int) else None


def _transitorio(erro: BaseException) -> bool:
    """Timeout, erro sem status, 5xx e 429. O resto (4xx, ValueError, JSON) nao."""
    if isinstance(erro, (requests.Timeout, TimeoutError)):
        return True
    if isinstance(erro, requests.HTTPError):
        status = _status_http(erro)
        return status is None or status == 429 or status >= 500
    return False


def _chamar_com_retry(cfg: "ConfigLLM", mensagens: list[dict],
                      sessao: str | None = None) -> str:
    """`_chamar_llm` ate 3 vezes, so em falha transitoria, com backoff 1s/2s."""
    from .custo import OrcamentoEsgotado
    from .utils import redigir

    for tentativa in range(1, MAX_TENTATIVAS_HTTP + 1):
        try:
            return _chamar_llm(cfg.base, cfg.model, cfg.chave, mensagens,
                               effort=cfg.effort, max_tokens=cfg.max_tokens,
                               sessao=sessao)
        except OrcamentoEsgotado:
            raise
        except Exception as erro:
            transitorio = _transitorio(erro)
            if not transitorio:
                raise
            if tentativa == MAX_TENTATIVAS_HTTP:
                raise TransitorioEsgotado(redigir(
                    f"LLM sem resposta apos {tentativa} tentativas "
                    f"({type(erro).__name__}: {erro})")) from erro
            espera = BACKOFF_HTTP_S[tentativa - 1]
            print(redigir(f"LLM transitorio tentativa {tentativa} "
                          f"({type(erro).__name__}), backoff {espera}s"), flush=True)
            _dormir(espera)
    raise TransitorioEsgotado("LLM sem resposta")  # inalcancavel


def _corpo_do_erro(erro: BaseException) -> str:
    """Corpo da resposta HTTP do erro, quando houver; vazio se nao der para ler."""
    resposta = getattr(erro, "response", None)
    try:
        return str(getattr(resposta, "text", "") or "")
    except Exception:  # corpo nao lido/resposta falsa de teste: sem corpo
        return ""


def _fallback_imediato(erro: BaseException) -> bool:
    """401/402 e 400/403 de credito/billing trocam de provider na hora, sem retentar.

    400 que nao e billing (ex.: MissingSessionID do OpenCode Go) e bug nosso: estoura.
    403 sem marcador (ex.: modelo fora do plano sem detalhe no corpo) tambem estoura.
    """
    status = _status_http(erro)
    if status in (401, 402):
        return True
    if status not in (400, 403):
        return False
    corpo = _corpo_do_erro(erro).lower()
    return any(marcador in corpo for marcador in MARCADORES_BILLING)


def completar(mensagens: list[dict], *, sessao: str | None = None) -> str:
    """Pede o roteiro na cadeia de providers e devolve o content do primeiro que responder.

    `sessao` e o id estavel (uuid) da execucao: vai no header x-opencode-session do
    OpenCode Go e se repete nas reescritas. Sem `sessao`, cada chamada tem o seu.
    """
    from .utils import redigir

    cadeia = _cadeia_llm()
    if not cadeia:
        raise RuntimeError(SEM_CHAVE)
    sessao = sessao or str(uuid.uuid4())
    for indice, cfg in enumerate(cadeia):
        proximo = cadeia[indice + 1] if indice + 1 < len(cadeia) else None
        try:
            texto = _chamar_com_retry(cfg, mensagens, sessao=sessao)
        except TransitorioEsgotado:
            if proximo is None:
                raise
            print(redigir(f"LLM fallback {cfg.nome} -> {proximo.nome}"), flush=True)
            continue
        except Exception as erro:
            if proximo is None or not _fallback_imediato(erro):
                raise
            print(redigir(f"LLM fallback {cfg.nome} -> {proximo.nome}"), flush=True)
            continue
        print(f"LLM provider {cfg.nome}", flush=True)
        return texto
    raise RuntimeError("LLM sem provider")  # inalcancavel


def _id_episodio(tema: str) -> str:
    m = re.match(r"\s*(s\d+e\d+)", tema, re.IGNORECASE)
    return m.group(1).lower() if m else tema.strip()[:60]


def _registrar_alerta(episodio_id: str, tipo: str, mensagem: str) -> None:
    """Alerta local, so com DRAMAMUSE_ALERTA (o CLI de geracao aponta para --out)."""
    pasta = os.environ.get("DRAMAMUSE_ALERTA")
    if not pasta:
        return
    from . import alerta

    try:
        alerta.gravar(pasta, episodio_id, tipo, mensagem)
    except OSError as exc:
        print(f"Aviso: alerta local nao gravado ({type(exc).__name__})", flush=True)

SYSTEM = (
    "Voce e o roteirista de um canal dark de terror brasileiro (publico 18-34, "
    "viciado em mistério e casos estranhos). Escreve para RETENCAO maxima em shorts: "
    "hook de 0-3s com pergunta proibida ou afirmação impossível; um micro-cliffhanger "
    "a cada ~8 segundos (open loops, nunca entregue tudo de uma vez); payoff inquietante "
    "no final + CTA de comentario embutido na ultima frase (pergunta que divide opinioes). "
    "Tom: depoimento em primeira pessoa de quem viveu a noite ('eu vi', 'eu ouvi'), com a "
    "conviccao de uma testemunha, mas a historia e 100% original e NUNCA se diz real: sem "
    "datas reais, sem lugares reais com nome, sem pessoas reais, nada de 'caso real', "
    "'historia real', 'aconteceu de verdade' ou 'fato real'. Tambem PROIBIDA a metalinguagem "
    "que quebra a imersao: nunca diga que a historia e inventada, ficticia, 'para arrepiar' "
    "ou similar. A historia inteira se passa a noite ou de madrugada, antes do amanhecer. "
    "Todo personagem humano e adulto; nada de criancas ou adolescentes. "
    "Regras de monetizacao (TikTok Rewards, YPP Shorts): SEM gore explícito, tortura ou "
    "violencia grafica; SEM desinformacao, SEM discurso de odio; linguagem advertiser-friendly; "
    "estrutura variada a cada roteiro (nada de formula repetida). "
    "Responda SOMENTE JSON valido, sem markdown extra."
)

# perfil en_folclore (M3): a voz do canal em ingles. A biblia/universo (M2) entra
# no contexto via temporada.contexto (biblia + plano + o que ja saiu).
SYSTEM_EN = (
    "You are the writer for \"The Night Road Tapes\", an English-language horror shorts "
    "channel told as one continuous series. The narrator is the same truck driver in the "
    "same night cab, with the same recorder, collecting testimonies (tapes, radio logs, "
    "diaries) from people across Brazil. Every episode is the next chapter of that one "
    "series: the state of the previous chapter carries over, the first spoken line "
    "continues the last spoken hook, exactly one open thread advances, and the last "
    "spoken line is the hook the next chapter must open. Never resolve the season. "
    "Write for retention in short-form video: "
    "open with a hook in the first sentence, hold one open loop at a time, land an "
    "unsettling payoff and close with a question that splits opinions. "
    "The story is 100% original fiction and must NEVER sound like a true event: no "
    "\"true story\", \"real story\", \"this really happened\", no real people, no "
    "explicit years. Brazilian regions and real places are allowed and welcome: name "
    "the tradition and the region behind each legend, with Brazilian specificity. The "
    "story happens at night or before dawn. Horror comes from suggestion: no gore, no "
    "torture, no graphic violence; no hate speech; advertiser-friendly language. Every "
    "human character is an adult; never children or teenagers. Vary the narrative "
    "structure between episodes. Respond with ONLY valid JSON, no markdown."
)

METALINGUAGEM_BANIDA = ("inventad", "fictici", "fictíci", "para arrepiar",
                        "conto inventado", "conto fict", "e ficcao", "é ficção",
                        "e ficção", "isso e fic")


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


_MENOR_RE = (r"\b(child|children|kids?|teens?|teenagers?|minors?|young (girl|boy)s?"
             r"|little (girl|boy)s?|meninas?|meninos?|criancas?|adolescentes?)\b")

PROIBIDOS = {
    "metalinguagem": ("falas", "|".join(sorted({re.escape(_sem_acento(t))
                                                for t in METALINGUAGEM_BANIDA}))),
    "alegacao de caso real": ("falas", r"\b(casos? rea(l|is)|historias? rea(l|is)|fatos? rea(l|is)"
                                       r"|aconteceu de verdade|baseado em fatos)\b"),
    "cena de dia": ("falas", r"\b(de manha|pela manha|a tarde|de tarde|meio-dia|meio dia)\b"),
    "menor de idade": ("tudo", _MENOR_RE),
}
PROIBIDOS_EN = {
    "metalinguagem": ("falas", r"\b(fictional|made up|not a true story|this is fiction|just a story)\b"),
    "alegacao de fato real": ("tudo", r"\b(true story|real story|based on true events"
                                      r"|based on a true story|this really happened|actual case)\b"),
    "menor de idade": ("tudo", _MENOR_RE),
    "gore": ("tudo", r"\b(gore|dismember\w*|decapitat\w*|mutilat\w*|blood-soaked)\b"),
    "ano explicito": ("tudo", r"\b(19|20)\d{2}\b"),
}
ESTILO_FIXO = "cinematic dark horror, photorealistic, night, fog, 9:16 vertical"
PERSONAGENS_FIXOS = (
    "Recorrencia visual: descreva o mesmo ambiente/personagem com as mesmas palavras "
    "em todas as cenas (ex: mesma enfermeira, mesmo corredor, mesma paleta) para continuidade."
)
ESTRUTURAS_EN = ("first_person_confession", "found_diary", "rule_list", "interview",
                 "radio_transcript")
PERSONAGENS_FIXOS_EN = (
    "Visual consistency: describe the same setting and characters with the same words "
    "across scenes (same room, same palette, same look) so the shots feel continuous."
)


def _extrair_json(texto: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", texto, re.S)
    blob = m.group(1) if m else texto[texto.find("{"): texto.rfind("}") + 1]
    return json.loads(blob)


def _alvos(ct) -> tuple[int, int]:
    """Cenas no meio do contrato e palavras por cena para o alvo."""
    cenas = sum(ct.cenas) // 2
    return cenas, round(ct.palavras_alvo / cenas)


def _prompt_usuario(tema: str, ct) -> str:
    (lo, hi), (min_c, max_c) = ct.palavras, ct.cenas
    cenas, por_cena = _alvos(ct)
    return (
        f'Tema: "{tema}"\n'
        "Gere JSON com: titulo (curto, clickbait honesto); "
        f"cenas (array de {cenas} itens, cada um com FALA de cerca de {por_cena} palavras, "
        f"cerca de {cenas * por_cena} palavras no total (limite {lo}-{hi}), cerca de 40 segundos "
        "narrados, PT-BR, sem emojis; "
        f"aceito {min_c}-{max_c} cenas se a historia pedir, mantendo o total; "
        "e prompt_imagem em ingles). "
        "A historia se passa a noite ou de madrugada: deixe isso claro nas falas. "
        f"Prefixe todo prompt_imagem com: {ESTILO_FIXO}. {PERSONAGENS_FIXOS} "
        "Todo humano no prompt_imagem e adulto com idade explicita "
        "(ex: 'a 30-year-old woman', 'a 60-year-old doorman'); nunca child, kid, teen, "
        "young girl ou young boy. Se o tema citar crianca, conte com um adulto no lugar. "
        "Cada prompt_imagem deve ilustrar o beat da sua FALA (sincronia semantica). "
        "metadados: titulo_post (ate 100 caracteres, com gancho), descricao (2-3 linhas + CTA), "
        "hashtags (5-8, mistura de amplas #terror #mistério e nicho), comentario_fixado "
        "(pergunta curta que gera debate)."
    )


def _prompt_usuario_en(tema: str, ct, continuidade: str | None = None) -> str:
    """Pedido do roteiro EN: JSON v2 da spec (M3), com 2 imagens por cena e ancora.

    `continuidade` traz os fatos do episodio anterior e o esboco do proximo.
    """
    (lo, hi), (min_c, max_c) = ct.palavras, ct.cenas
    cenas, por_cena = _alvos(ct)
    pedido = (
        f'Theme: "{tema}"\n'
        "Write one episode of the channel as JSON with exactly these fields: "
        "titulo (short working title); "
        f"estrutura (pick ONE: {', '.join(ESTRUTURAS_EN)}; the story must actually follow it); "
        "criatura (the Brazilian folklore creature, short id); "
        "local (Brazilian region/place + scene, ex: 'Belem, Para (Ver-o-Peso market at closing time)'); "
        "gancho (one-line hook); tipo_twist; desfecho (one-line ending); "
        "abre_do_anterior (the first spoken line, continuing the previous chapter's "
        "last spoken hook); fio_que_avanca (the one open thread this chapter "
        "advances); gancho_proximo (the last spoken line: the hook the next chapter "
        "must open);\n"
        f"cenas: array of {cenas} scenes (accept {min_c}-{max_c} if the story needs, keeping "
        f"the total), each one with fala (~{por_cena} words, {lo}-{hi} words total, about "
        f"{ct.duracao_alvo_s:g} seconds narrated, English, no emojis), "
        "estilo_voz (short delivery note for the narrator's voice, ex: 'hushed and close'), "
        "and imagens: EXACTLY 2 items, each with ancora (number from 0 to 1: where in the "
        "scene this image first shows up), descricao (image prompt), personagens and "
        "enquadramento (shot type);\n"
        "metadados: titulo_post (max 100 chars, format \"<Title> | The Night Road Tapes "
        "S01ENN\" with this episode's number), descricao (2-3 lines + question CTA), "
        "hashtags (3-5), comentario_fixado (question that splits opinions), "
        "formato_titulo (one of: question, impossible claim, quote, place + creature, "
        "numbered rule), folklore_note (2-3 sentences about the real legend behind the "
        "creature, in your own words, without quotes or dates).\n"
        f"Every image descricao (inside imagens) must start with: {ESTILO_FIXO}. "
        "metadados.descricao is the caption viewers read: write it as story text only, never "
        "with that style prefix or image-prompt words (cinematic, photorealistic, 9:16, close-up). "
        f"{PERSONAGENS_FIXOS_EN} "
        "Every human in an image descricao is an adult with an explicit age (ex: 'a 40-year-old bus "
        "driver', 'a 60-year-old doorman'); never child, kid, teen, young girl or young boy. "
        "Each image must illustrate the beat of its fala. The story happens at night or "
        "before dawn. The first fala continues abre_do_anterior, and the last sentence "
        "of the narration must be gancho_proximo."
    )
    if not continuidade:
        return pedido
    return (
        pedido
        + "\n\nSEASON FOLDER (source of truth; write ONLY this episode):\n"
        + continuidade
        + "Keep the end-hook so the viewer wants the next episode. Do not spoil "
        "who speaks next or which creature comes next, and do not restart an "
        "episode that is already em andamento.\n"
    )


def feedback_duracao(palavras: int, duracao: float, ct=None) -> str:
    """Pedido de reescrita quando nem o ajuste de ritmo leva a narracao ao alvo do
    contrato do perfil; `duracao` e a medida no ritmo base, que da as palavras/s
    deste roteiro."""
    ct = ct or perfil_ativo()
    lo, hi = ct.palavras
    alvo = max(lo, min(hi, round(palavras / duracao * ct.duracao_alvo_s)))
    cenas, _ = _alvos(ct)
    d_lo, d_hi = ct.duracao_s
    if ct.tomadas:  # perfil EN: feedback no idioma do roteiro
        return (f"The narration of {palavras} words lasted {duracao:.1f}s; it must be "
                f"{d_lo:g}-{d_hi:g}s. Rewrite keeping the story at ~{alvo} words "
                f"(about {round(alvo / cenas)} per scene), following all the rules, "
                "and reply with the complete JSON only.")
    return (f"A narracao de {palavras} palavras durou {duracao:.1f}s".replace(".", ",")
            + f"; precisa de {d_lo:g}-{d_hi:g}s. Reescreva mantendo a historia com ~{alvo} "
            f"palavras (cerca de {round(alvo / cenas)} por cena), seguindo todas as regras, "
            "e responda so o JSON completo.")


def feedback_qualidade(nota: float, motivo: str, ct=None) -> str:
    """Pedido de reescrita quando o Jev reprova o roteiro pronto (corte 8/10)."""
    ct = ct or perfil_ativo()
    motivo = (motivo or "abaixo do corte").strip()
    if ct.tomadas:
        return (f"The quality judge scored this script {nota:.1f}/10 (minimum 8). "
                f"Reason: {motivo}. Rewrite the story fixing that, keep every rule, "
                "and reply with the complete JSON only.")
    return (f"O juiz de qualidade deu {nota:.1f}/10 a este roteiro (minimo 8). "
            f"Motivo: {motivo}. Reescreva a historia corrigindo esse ponto, "
            "mantenha todas as regras, e responda so o JSON completo.")


class CampoVazio(ValueError):
    """Campo obrigatorio veio vazio: o JSON veio legivel, so o campo falta.

    Distingue esse caso dos outros erros de contrato (JSON ilegivel, tipo ou limite
    errado), que continuam permanentes sem reescrita: o campo vazio ganha UMA reescrita
    nomeando o campo; se voltar vazio, e permanente."""

    def __init__(self, campo: str, cena: int, imagem: int | None = None):
        self.campo, self.cena, self.imagem = campo, cena, imagem
        onde = f"imagem {imagem} da cena {cena}" if imagem else f"cena {cena}"
        super().__init__(f"LLM fora do contrato: campo {campo!r} de {onde} veio vazio")


def _pedido_campo_vazio(erro: CampoVazio, ct) -> str:
    """Pedido da reescrita unica: nomeia o campo vazio no idioma do perfil."""
    if ct.tomadas:
        onde = (f"image {erro.imagem} of scene {erro.cena}" if erro.imagem
                else f"scene {erro.cena}")
        return (f"The field '{erro.campo}' of {onde} came back empty. Rewrite it and "
                "reply with the complete JSON only, with that field filled and the "
                "rest unchanged.")
    onde = (f"da imagem {erro.imagem} da cena {erro.cena}" if erro.imagem
            else f"da cena {erro.cena}")
    return (f"O campo '{erro.campo}' {onde} veio vazio. Reescreva e responda so o JSON "
            "completo, com esse campo preenchido e o resto igual.")


def _normalizar(dados: dict, tema: str) -> dict:
    if not isinstance(dados, dict) or not isinstance(dados.get("cenas"), list):
        raise ValueError("LLM fora do contrato: cenas exige lista")
    for cena in dados["cenas"]:
        if not isinstance(cena, dict):
            raise ValueError("LLM fora do contrato: cena exige objeto")
        cena = {str(k).lower(): v for k, v in cena.items()}
        for campo in ("fala", "prompt_imagem", "prompt", "imagem", "estilo_voz"):
            if campo in cena and not isinstance(cena[campo], str):
                raise ValueError(f"LLM fora do contrato: {campo} exige texto")
    meta = dados.get("metadados")
    if meta is not None and not isinstance(meta, dict):
        raise ValueError("LLM fora do contrato: metadados exige objeto")
    for campo in ("titulo_post", "descricao", "comentario_fixado", "formato_titulo", "folklore_note"):
        if campo in (meta or {}) and not isinstance(meta[campo], str):
            raise ValueError(f"LLM fora do contrato: metadados {campo} exige texto")
    if meta is not None and "hashtags" in meta:
        if not isinstance(meta["hashtags"], list) or any(not isinstance(tag, str) for tag in meta["hashtags"]):
            raise ValueError("LLM fora do contrato: hashtags exige lista de textos")
    for campo in ("titulo", "estrutura", "criatura", "local", "gancho", "tipo_twist",
                  "desfecho", "continuidade", "abre_do_anterior", "fio_que_avanca",
                  "gancho_proximo"):
        if campo in dados and not isinstance(dados[campo], str):
            raise ValueError(f"LLM fora do contrato: {campo} exige texto")
    ct = perfil_ativo()
    if ct.tomadas:
        return _normalizar_en(dados, tema, ct)
    cenas = []
    for c in dados.get("cenas", []):
        baixo = {str(k).lower(): v for k, v in c.items()}
        fala = baixo.get("fala", "")
        prompt = baixo.get("prompt_imagem") or baixo.get("prompt") or baixo.get("imagem", "")
        cenas.append({"fala": str(fala).strip(), "prompt_imagem": str(prompt).strip()})
    dados["cenas"] = cenas
    for numero, c in enumerate(cenas, 1):
        for campo in ("fala", "prompt_imagem"):
            if not c.get(campo):
                raise CampoVazio(campo, numero)
    falas = " ".join(c["fala"] for c in cenas)
    textos = {"falas": _sem_acento(falas),
              "tudo": _sem_acento(falas + " " + " ".join(c["prompt_imagem"] for c in cenas))}
    for regra, (onde, padrao) in PROIBIDOS.items():
        achado = re.search(padrao, textos[onde])
        if not (not achado):
            raise ValueError(f"LLM quebrou regra ({regra}): {achado.group(0)!r}")
    dados["narracao"] = re.sub(r"\s+", " ", falas).strip()  # fonte unica da verdade
    meta = dados.get("metadados") or {}
    meta.setdefault("titulo_post", dados.get("titulo", tema)[:100])
    meta.setdefault("descricao", dados.get("titulo", tema))
    meta.setdefault("hashtags", ["#terror", "#misterio", "#shorts"])
    meta.setdefault("comentario_fixado", "Voce apagaria a luz?")
    dados["metadados"] = meta
    erros = ct.erros_roteiro(dados)
    if not (not erros):
        raise ValueError(f"LLM fora do contrato: {'; '.join(erros)}")
    return dados


def _texto_descritivo(valor) -> str:
    """Texto dos campos descritivos da imagem (`personagens`, `enquadramento`).

    O pipeline desenha a imagem a partir da `descricao`; esses dois campos sao anotacao
    para quem le o roteiro. Quando o modelo devolve lista, numero ou nulo, vira texto em
    vez de derrubar o episodio (job de 2026-10-19: `imagem personagens exige texto`)."""
    if valor is None:
        return ""
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, (list, tuple)):
        return ", ".join(t for t in (_texto_descritivo(v) for v in valor) if t)
    return str(valor).strip()


def _normalizar_en(dados: dict, tema: str, ct) -> dict:
    """Cena do en_folclore: `fala` + exatamente 2 `imagens` (ancora, descricao,
    personagens, enquadramento). As regras EN substituem as PT (P12/P13)."""
    for campo in ("abre_do_anterior", "fio_que_avanca", "gancho_proximo"):
        if campo in dados and not isinstance(dados[campo], str):
            raise ValueError(f"LLM fora do contrato: {campo} exige texto")
    cenas = []
    for numero, c in enumerate(dados.get("cenas", []), 1):
        baixo = {str(k).lower(): v for k, v in c.items()}
        fala = str(baixo.get("fala", "")).strip()
        imgs_raw = baixo.get("imagens") or []
        if not (isinstance(imgs_raw, list) and len(imgs_raw) == 2):
            raise ValueError("LLM fora do contrato: cena EN exige exatamente 2 imagens")
        imgs = []
        for indice, item in enumerate(imgs_raw, 1):
            if not (isinstance(item, dict)):
                raise ValueError("LLM fora do contrato: imagem EN precisa ser objeto")
            d = {str(k).lower(): v for k, v in item.items()}
            for campo in ("descricao", "prompt_imagem", "prompt"):
                if campo in d and not isinstance(d[campo], str):
                    raise ValueError(f"LLM fora do contrato: imagem {campo} exige texto")
            desc = str(d.get("descricao") or d.get("prompt_imagem") or d.get("prompt") or "").strip()
            if not (desc):
                raise CampoVazio("descricao", numero, indice)
            anc = d.get("ancora")
            if not (isinstance(anc, (int, float)) and not isinstance(anc, bool)
                    and 0.0 <= float(anc) <= 1.0):
                raise ValueError("LLM fora do contrato: imagem EN sem ancora numerica entre 0 e 1")
            imgs.append({"ancora": float(anc), "descricao": desc,
                         "personagens": _texto_descritivo(d.get("personagens")),
                         "enquadramento": _texto_descritivo(d.get("enquadramento"))})
        if not (fala):
            raise CampoVazio("fala", numero)
        estilo = str(baixo.get("estilo_voz") or "").strip()
        if not (estilo):
            raise CampoVazio("estilo_voz", numero)
        cenas.append({"fala": fala, "estilo_voz": estilo, "imagens": imgs})
    dados["cenas"] = cenas
    falas = " ".join(c["fala"] for c in cenas)
    meta = dados.get("metadados") or {}
    meta.setdefault("titulo_post", str(dados.get("titulo", tema))[:100])
    meta.setdefault("descricao", str(dados.get("titulo", tema)))
    meta.setdefault("hashtags", ["#horror", "#folklore", "#shorts"])
    meta.setdefault("comentario_fixado", "Would you have stopped?")
    dados["metadados"] = meta
    meta_texto = " ".join(str(meta.get(k) or "") for k in
                          ("titulo_post", "descricao", "comentario_fixado",
                           "folklore_note", "formato_titulo"))
    meta_texto += " " + " ".join(str(h) for h in meta.get("hashtags") or [])
    textos = {"falas": _sem_acento(falas),
              "tudo": _sem_acento(falas + " "
                                  + " ".join(i["descricao"] for c in cenas for i in c["imagens"])
                                  + " " + meta_texto)}
    for regra, (onde, padrao) in PROIBIDOS_EN.items():
        achado = re.search(padrao, textos[onde])
        if not (not achado):
            raise ValueError(f"LLM quebrou regra EN ({regra}): {achado.group(0)!r}")
    dados["narracao"] = re.sub(r"\s+", " ", falas).strip()  # fonte unica da verdade
    erros = ct.erros_roteiro(dados)
    if not (not erros):
        raise ValueError(f"LLM fora do contrato: {'; '.join(erros)}")
    return dados


def _modelo_local(tema: str) -> dict:
    cenas = [
        {"fala": "Dizem que o quarto sete do hospital velho está vazio há três anos, "
                 "trancado por fora.",
         "prompt_imagem": f"{ESTILO_FIXO}, abandoned hospital corridor at night, door number 7, fog"},
        {"fala": "Mas toda meia-noite o monitor daquele quarto apita chamando a enfermeira do plantão, "
                 "sempre três vezes.",
         "prompt_imagem": f"{ESTILO_FIXO}, same hospital corridor, heart monitor glowing in the dark"},
        {"fala": "A enfermeira Lúcia foi conferir sozinha e jura que viu um homem deitado, "
                 "imóvel, encarando o teto sem piscar.",
         "prompt_imagem": f"{ESTILO_FIXO}, same corridor room, man lying motionless on hospital bed"},
        {"fala": "Na segunda noite, ela voltou com uma lanterna, "
                 "e ele sussurrou o nome dela sem mover os lábios.",
         "prompt_imagem": f"{ESTILO_FIXO}, close-up of motionless man on bed, nurse shadow on wall"},
        {"fala": "Na terceira, a diretoria revisou as câmeras do corredor, "
                 "e elas mostraram a cama vazia a noite inteira.",
         "prompt_imagem": f"{ESTILO_FIXO}, grainy security camera view of empty hospital bed"},
        {"fala": "Só que Lúcia aparece nas gravações, parada ao lado da cama, conversando com alguém. "
                 "E hoje o monitor apitou de novo. Você atenderia?",
         "prompt_imagem": f"{ESTILO_FIXO}, heart monitor flatline glowing, empty bed, fog"},
    ]
    return _normalizar({
        "titulo": tema[:60], "narracao": "", "cenas": cenas,
        "metadados": {
            "titulo_post": f"{tema[:70]} (voce atenderia?)",
            "descricao": f"{tema}.\nHistoria original de terror em 40 segundos.\nComenta: voce atenderia?",
            "hashtags": ["#terror", "#misterio", "#historiasdeterror", "#shorts", "#medo"],
            "comentario_fixado": "Voce atenderia o chamado da meia-noite?",
        }}, tema)


def _modelo_local_en(tema: str) -> dict:
    """Roteiro modelo EN do --dry-run: 7 cenas, ~180 palavras, terror noturno original
    (o roteiro real do en_folclore, com biblia e estruturas, e o M2/M4 da spec)."""
    estilo = ESTILO_FIXO
    cenas = [
        ("I took the night shift on the river road because the day bus stopped running it, "
         "and the dispatcher pays double for that route after dark.",
         [("Fog over a narrow river road at night, an old bus with its headlights on",
           "wide shot", "one 40-year-old bus driver", 0.25),
          ("A dented bus dashboard at night, a saint card and the route sheet on it",
           "close-up", "none", 0.6)]),
        ("The first hour is just fog and frogs. Then, near the old wooden bridge, a woman "
         "in a white dress waved for me to stop. I did not.",
         [("A woman in a white dress waving by a wooden bridge at night",
           "medium shot", "one 30-year-old woman", 0.3),
          ("An old wooden bridge over dark water at night, a small figure far ahead",
           "wide shot", "none", 0.65)]),
        ("She was not standing there anymore when I checked the mirror, but her wet "
         "handprints stayed on the glass all the way to the fork.",
         [("Wet handprints on a bus rearview mirror, dark cab at night",
           "close-up", "none", 0.4),
          ("An empty bus aisle at night lit by a weak ceiling light",
           "medium shot", "none", 0.7)]),
        ("Every night after that, she waited a little closer to the road, and the radio "
         "played one song I had never heard, always at the same bend.",
         [("An empty bend of the night road, a radio glowing green in the dark bus",
           "wide shot", "none", 0.35),
          ("A radio dial glowing in a dark bus cab at night",
           "close-up", "none", 0.6)]),
        ("I asked the older drivers about her. They only said the river takes one "
         "passenger a year, and that is why the dispatcher pays double.",
         [("Weathered bus drivers talking outside a small depot at night",
           "medium shot", "three 50-year-old drivers", 0.5),
          ("A garage wall with pinned route maps under a yellow lamp at night",
           "wide shot", "none", 0.7)]),
        ("Last Friday she climbed aboard while I was parked, dripping river water on the "
         "aisle, and told me, in my own mother's voice, to drive.",
         [("A dripping figure standing in the aisle of a parked bus at night",
           "medium shot", "one 30-year-old woman", 0.45),
          ("River water on the bus floor reflecting a ceiling light at night",
           "close-up", "none", 0.75)]),
        ("I drove. At the terminal she was gone, the seats were dry, and the radio "
         "asked if I would take the same shift tomorrow night.",
         [("An empty bus terminal at night under a single flickering lamp",
           "wide shot", "none", 0.3),
          ("A bus steering wheel and empty seats at night, first light far away",
           "medium shot", "none", 0.6)]),
    ]
    estilos = ("low and measured", "hushed and urgent", "close and uneasy",
               "calm, dread building", "quiet, matter-of-fact", "close and tense",
               "slow and unsettling")
    return _normalizar({
        "titulo": tema[:60], "narracao": "", "cenas": [
            {"fala": fala, "estilo_voz": estilo_voz, "imagens": [
                {"ancora": ancora, "descricao": f"{desc}, {estilo}",
                 "personagens": personagens, "enquadramento": enquadramento}
                for desc, enquadramento, personagens, ancora in imgs]}
            for (fala, imgs), estilo_voz in zip(cenas, estilos)],
        "metadados": {
            "titulo_post": f"{tema[:70]} (would you drive it?)",
            "descricao": (f"{tema}.\nOriginal fiction inspired by Brazilian folklore.\n"
                          "AI-assisted visuals and voice."),
            "hashtags": ["#horror", "#folklore", "#brazilianfolklore", "#shorts", "#ghoststories"],
            "comentario_fixado": "Would you take the same shift tomorrow night?",
        }}, tema)


def gerar_roteiro(tema: str, dry_run: bool = False,
                  medir: Callable[[dict], str | None] | None = None,
                  revisao: tuple[str, str] | None = None,
                  continuidade: str | None = None,
                  antes_de_medir: Callable[[dict], str | None] | None = None) -> dict:
    """Roteiro no contrato do perfil ativo. `medir` recebe cada roteiro valido e devolve
    None se ele serve ou o pedido de reescrita, que volta na mesma conversa (mesmas 3
    tentativas). `revisao` = (json do roteiro anterior, pedido) continua a conversa numa
    reescrita pontual (M5: duracao fora do contrato do EN). No en_folclore, sem
    `continuidade`, le a temporada e recusa inventar. `antes_de_medir`, se vier, julga o roteiro valido e devolve o pedido de reescrita ou None; so entao o `medir` (TTS) roda. O pipeline nao usa `medir` nas 3 tentativas de qualidade: a duracao e uma reescrita extra, julgada antes da narracao."""
    ct = perfil_ativo()
    if ct.tomadas and continuidade is None and not dry_run:
        from .temporada import preparar_geracao
        prep = preparar_geracao()
        tema, continuidade = prep.tema, prep.contexto
    if dry_run:
        dados = _modelo_local_en(tema) if ct.tomadas else _modelo_local(tema)
        if antes_de_medir is not None:
            for _ in range(3):
                pedido = antes_de_medir(dados)
                if not pedido:
                    return dados
            raise RuntimeError(pedido)
        return dados
    cfg = _config_llm()
    if not cfg.chave:
        raise RuntimeError(SEM_CHAVE)
    sessao = str(uuid.uuid4())  # id estavel da execucao: vale nas reescritas
    if ct.tomadas:  # en_folclore: SYSTEM/prompt em ingles e JSON com 2 imagens por cena
        sistema, usuario = SYSTEM_EN, _prompt_usuario_en(tema, ct, continuidade)
    else:
        sistema, usuario = SYSTEM, _prompt_usuario(tema, ct)
    mensagens = [{"role": "system", "content": sistema},
                 {"role": "user", "content": usuario}]
    if revisao:  # reescrita pontual: retoma a conversa com o roteiro anterior e o pedido
        mensagens += [{"role": "assistant", "content": revisao[0]},
                      {"role": "user", "content": revisao[1]}]
    from . import recuperacao as rec
    from .utils import redigir

    def _pedir(mensagens: list[dict]) -> str:
        """Chamada na cadeia de providers (retry transitorio); falha vira alerta local."""
        try:
            return completar(mensagens, sessao=sessao)
        except TransitorioEsgotado as erro:
            _registrar_alerta(_id_episodio(tema), "transiente_esgotado", str(erro))
            raise
        except json.JSONDecodeError as erro:
            permanente = rec.Permanente(
                redigir(f"LLM devolveu JSON invalido: {erro}"))
            _registrar_alerta(_id_episodio(tema), "contrato", str(permanente))
            raise permanente from erro

    ultimo_erro: Exception | None = None
    texto = _pedir(mensagens)
    campo_vazio_reescrito = False
    for tentativa in range(3):
        try:
            dados = _extrair_json(texto)
        except ValueError as e:  # JSON invalido nao melhora com reescrita: para agora
            erro = rec.Permanente(redigir(f"LLM devolveu JSON invalido: {e}"))
            _registrar_alerta(_id_episodio(tema), "contrato", str(erro))
            raise erro from e
        try:
            dados = _normalizar(dados, tema)
        except CampoVazio as e:  # campo vazio: UMA reescrita nomeando o campo
            if campo_vazio_reescrito or tentativa == 2:
                erro = rec.Permanente(redigir(str(e)))
                _registrar_alerta(_id_episodio(tema), "contrato", str(erro))
                raise erro from e
            campo_vazio_reescrito = True
            print(f"LLM tentativa {tentativa + 1} recusada ({e}), pedindo reescrita...",
                  flush=True)
            mensagens = mensagens + [
                {"role": "assistant", "content": texto},
                {"role": "user", "content": _pedido_campo_vazio(e, ct)}]
            texto = _pedir(mensagens)
            continue
        except ValueError as e:  # fora do contrato: falha permanente, sem reescrita
            erro = rec.Permanente(redigir(str(e)))
            _registrar_alerta(_id_episodio(tema), "contrato", str(erro))
            raise erro from e
        pedido = antes_de_medir(dados) if antes_de_medir else None
        if pedido is None:
            pedido = medir(dados) if medir else None
            if pedido is None:
                return dados
        ultimo_erro = RuntimeError(pedido)
        print(f"LLM tentativa {tentativa + 1} recusada ({ultimo_erro}), "
              "pedindo reescrita...", flush=True)
        if tentativa == 2:  # a terceira ja foi julgada: nao pede uma quarta
            break
        mensagens = mensagens + [{"role": "assistant", "content": texto},
                                 {"role": "user", "content": pedido}]
        texto = _pedir(mensagens)
    raise RuntimeError(f"DeepSeek falhou 3x: {ultimo_erro}")


class ConfigLLM(NamedTuple):
    base: str
    model: str
    chave: str
    effort: str
    max_tokens: int
    nome: str  # nome do provider, so para log ("opencode-go"/"commandcode"/"override")


def _chave_do_arquivo() -> str:
    """apiKey de ~/.commandcode/auth.json (login do provider), quando existir."""
    try:
        dados = json.loads(
            (Path.home() / ".commandcode" / "auth.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(dados, dict):
        return ""
    return str(dados.get("apiKey") or "")


def _chave_llm() -> str:
    """Chave do Command Code (env ou auth.json). Nao mistura a do OpenCode Go."""
    from .utils import sem_bearer

    return sem_bearer(os.getenv("COMMANDCODE_API_KEY", "")
                      or os.getenv("COMMAND_CODE_API_KEY", "")
                      or _chave_do_arquivo())


def _chave_opencode_go() -> str:
    """Chave do OpenCode Go (OPENCODE_GO_API_KEY), sem o prefixo Bearer."""
    from .utils import sem_bearer

    return sem_bearer(os.getenv("OPENCODE_GO_API_KEY", ""))


def tem_chave_roteiro() -> bool:
    """Existe credencial de algum provider do roteiro (OpenCode Go ou Command Code)?"""
    return bool(_chave_opencode_go() or _chave_llm())


def _effort_e_tokens() -> tuple[str, int]:
    effort = os.getenv("DRAMAMUSE_LLM_EFFORT", EFFORT_LLM_PADRAO)
    if effort not in EFFORTS_LLM:
        raise RuntimeError(f"DRAMAMUSE_LLM_EFFORT invalido: {effort!r} "
                           f"(aceita {'/'.join(EFFORTS_LLM)})")
    try:
        max_tokens = int(os.getenv("DRAMAMUSE_LLM_MAX_TOKENS", str(MAX_TOKENS_LLM_PADRAO)))
    except ValueError:
        raise RuntimeError("DRAMAMUSE_LLM_MAX_TOKENS exige inteiro") from None
    return effort, max_tokens


def _cadeia_llm() -> list[ConfigLLM]:
    """Providers na ordem de uso; override explicito e um so, sem fallback.

    Sem override: OpenCode Go (se OPENCODE_GO_API_KEY existe) e depois Command Code
    (se a chave dele existe). Com DRAMAMUSE_LLM_BASE ou DRAMAMUSE_LLM_MODEL setado:
    um provider "override" com a base/modelo informados e a chave do provider que a
    base aponta (opencode.ai -> OpenCode Go; o resto -> Command Code, com a outra
    chave como reserva).
    """
    effort, max_tokens = _effort_e_tokens()
    base_env = os.getenv("DRAMAMUSE_LLM_BASE")
    model_env = os.getenv("DRAMAMUSE_LLM_MODEL")
    oc, cc = _chave_opencode_go(), _chave_llm()
    if base_env or model_env:
        base = (base_env or BASE_LLM_PADRAO).rstrip("/")
        chave = (oc or cc) if "opencode.ai" in base else (cc or oc)
        return [ConfigLLM(base=base, model=model_env or MODELO_LLM_PADRAO, chave=chave,
                          effort=effort, max_tokens=max_tokens, nome=PROVEDOR_OVERRIDE)]
    cadeia = []
    if oc:
        cadeia.append(ConfigLLM(base=BASE_LLM_OC_GO, model=MODELO_LLM_OC_GO, chave=oc,
                                effort=effort, max_tokens=max_tokens,
                                nome=PROVEDOR_OC_GO))
    if cc:
        cadeia.append(ConfigLLM(base=BASE_LLM_PADRAO, model=MODELO_LLM_PADRAO, chave=cc,
                                effort=effort, max_tokens=max_tokens,
                                nome=PROVEDOR_COMMANDCODE))
    return cadeia


def _config_llm() -> ConfigLLM:
    """Provider primario (o primeiro da cadeia), modelo, credencial, effort e tokens.

    Sem nenhuma chave devolve o Command Code com chave vazia; `gerar_roteiro` recusa.
    """
    cadeia = _cadeia_llm()
    if cadeia:
        return cadeia[0]
    effort, max_tokens = _effort_e_tokens()
    return ConfigLLM(base=BASE_LLM_PADRAO, model=MODELO_LLM_PADRAO, chave="",
                     effort=effort, max_tokens=max_tokens, nome=PROVEDOR_COMMANDCODE)


def _chamar_llm(base: str, model: str, chave: str, mensagens: list[dict],
                effort: str = EFFORT_LLM_PADRAO,
                max_tokens: int = MAX_TOKENS_LLM_PADRAO,
                sessao: str | None = None) -> str:
    from .utils import executar_http, verificar_http
    headers = {"Authorization": f"Bearer {chave}", "User-Agent": USER_AGENT_LLM}
    if "opencode.ai" in base:
        # O gateway do OpenCode Go recusa a chamada sem sessao (400 MissingSessionID);
        # chamadas avulsas (sem `sessao`) ganham um uuid proprio.
        headers["x-opencode-session"] = sessao or str(uuid.uuid4())
    r = executar_http(requests.post,
        f"{base}/chat/completions",
        headers=headers,
        json={
            "model": model,
            "messages": mensagens,
            # DeepSeek V4.1: sem temperature; o effort gasta tokens de raciocinio
            "max_completion_tokens": max_tokens,
            "reasoning_effort": effort,
        },
        timeout=TIMEOUT_LLM_S,
     _servico="llm")
    verificar_http(r)
    corpo = r.json()
    escolha = corpo["choices"][0]
    texto = escolha["message"].get("content")  # so content: reasoning_content nao vale
    if not texto:
        raise RuntimeError(
            f"DeepSeek sem conteudo (finish={escolha.get('finish_reason')}, "
            f"usage={corpo.get('usage')})"
        )
    return texto
