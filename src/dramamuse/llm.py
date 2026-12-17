"""Roteiro e cenas via Gemini Hydrogen, com fallback GPT-6.2-Sol no Codex.

A cadeia comeca com Hydrogen (Gemini, effort medium) e cai no GPT-6.2-Sol (backend
Codex do ChatGPT, effort medium) pelo login que o Codex CLI guarda em
~/.codex/auth.json. O token nao e renovado aqui: expirado, o elo falha com erro
claro e quem renova e o Codex CLI (`codex login`). DRAMAMUSE_LLM_EFFORT sobrescreve
o effort padrao em toda a cadeia; DRAMAMUSE_LLM_BASE ou DRAMAMUSE_LLM_MODEL
seleciona uma configuracao unica, com credencial escolhida pela URL do provider.

Erros 401/402 e 400/403 de credito ou plano passam ao proximo modelo. Timeout,
429 e 5xx esgotam tres tentativas antes do fallback. Cada resposta 2xx do
Gemini soma uma linha de tokens em `gasto-gemini.jsonl` (sem prompt nem chave),
inclusive quando o conteudo vem invalido ou vazio.

Prompts e roteiros deterministas de dry-run ficam em llm_prompt.py. A validacao
do contrato usa o perfil ativo; sem dry-run, a falta de credenciais aborta.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Callable, NamedTuple
from urllib.parse import urlsplit

import requests

from .contrato import perfil_ativo
from . import gasto_gemini

# Prompts, PROIBIDOS e os roteiros do --dry-run moram em `llm_prompt.py`; aqui ficam
# cadeia de providers, retry, config e a validacao de contrato. O `nome as nome` marca
# reexport explicito: o import antigo (`from .llm import SYSTEM_EN`) segue valendo e o
# ruff nao trata os nomes como import morto.
from .llm_prompt import (
    SYSTEM as SYSTEM,
    SYSTEM_EN as SYSTEM_EN,
    SYSTEM_EN_ANIMADO as SYSTEM_EN_ANIMADO,
    METALINGUAGEM_BANIDA as METALINGUAGEM_BANIDA,
    _sem_acento as _sem_acento,
    _MENOR_RE as _MENOR_RE,
    PROIBIDOS as PROIBIDOS,
    PROIBIDOS_EN as PROIBIDOS_EN,
    ESTILO_FIXO as ESTILO_FIXO,
    PERSONAGENS_FIXOS as PERSONAGENS_FIXOS,
    _alvos as _alvos,
    _prompt_usuario as _prompt_usuario,
    _prompt_usuario_en as _prompt_usuario_en,
    feedback_duracao as feedback_duracao,
    feedback_qualidade as feedback_qualidade,
    _pedido_campo_vazio as _pedido_campo_vazio,
    _modelo_local as _modelo_local,
    _modelo_local_en as _modelo_local_en,
)

EFFORTS_VALIDOS = ("off", "low", "medium", "high", "max")
PADRAO_EFFORT = "medium"
PROVEDOR_GEMINI = "gemini"
PROVEDOR_CODEX = "openai-codex"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL = "gemini-4-hydrogen"
CODEX_BASE = "https://chatgpt.com/backend-api/codex"
CODEX_MODEL = "gpt-6.2-sol"
CODEX_EFFORT = "medium"
CODEX_AUTH_PATH = Path.home() / ".codex" / "auth.json"
PADRAO_BASE = GEMINI_BASE
PADRAO_MODEL = GEMINI_MODEL
PROVEDOR_OVERRIDE = "override"
CADEIA_ASSINATURAS = (
    (PROVEDOR_GEMINI, GEMINI_BASE, GEMINI_MODEL, "medium"),
    (PROVEDOR_CODEX, CODEX_BASE, CODEX_MODEL, CODEX_EFFORT),
)
USER_AGENT_LLM = "dramamuse/1.0"
# Corpo de 400/403 que indica credito/billing/plano: troca de provider sem retentar.
MARCADORES_BILLING = ("insufficient credit", "insufficient credits", "billing",
                      "payment", "quota", "model_not_in_plan")
SEM_CHAVE = ("GEMINI_API_KEY ausente e sem login do Codex CLI "
             "(~/.codex/auth.json): sem --dry-run o roteiro exige GEMINI_API_KEY "
             "ou `codex login`")
TOKEN_CODEX_EXPIRADO = ("token do Codex expirado; quem renova e o Codex CLI: "
                        "rode `codex login` ou use o codex")
MAX_TOKENS_LLM_PADRAO = 32000  # effort max gasta tokens de raciocinio alem do conteudo
TIMEOUT_LLM_S = 600
# Retentativa HTTP so de falha transitoria; nao consome reescrita de qualidade.
MAX_TENTATIVAS_HTTP = 3
BACKOFF_HTTP_S = (1, 2, 4)
_dormir = time.sleep
_relogio = time.monotonic
_PROVEDORES_FRIOS: dict[str, float] = {}
TTL_PROVEDOR_FRIO_S = 900.0


class TransitorioEsgotado(RuntimeError):
    """As tentativas HTTP transitorias acabaram: o roteiro nao foi escrito."""


class CodexSemConteudo(RuntimeError):
    """`response.completed` bem-sucedido veio vazio: transitorio raro, 1 repeticao."""


class TokenCodexExpirado(RuntimeError):
    """Login do Codex vencido ou recusado; quem renova e o Codex CLI."""


def _status_http(erro: BaseException) -> int | None:
    resposta = getattr(erro, "response", None)
    status = getattr(resposta, "status_code", None)
    return status if isinstance(status, int) else None


def _transitorio(erro: BaseException) -> bool:
    """Timeout, conexao/chunked, Codex vazio, erro sem status, 5xx e 429. O resto (4xx, InvalidURL, ValueError, JSON) nao."""
    if isinstance(erro, (requests.Timeout, TimeoutError,
                         requests.ConnectionError,
                         requests.exceptions.ChunkedEncodingError,
                         CodexSemConteudo)):
        return True
    if isinstance(erro, requests.HTTPError):
        status = _status_http(erro)
        return status is None or status == 429 or status >= 500
    return False


def _chamar_com_retry(cfg: "ConfigLLM", mensagens: list[dict]) -> str:
    """`_chamar_llm` ate 3 vezes, so em falha transitoria, com backoff 1s/2s."""
    from .custo import OrcamentoEsgotado
    from .utils import redigir

    repetiu_vazio = False
    for tentativa in range(1, MAX_TENTATIVAS_HTTP + 1):
        try:
            return _chamar_llm(cfg.base, cfg.model, cfg.chave, mensagens,
                               effort=cfg.effort, max_tokens=cfg.max_tokens,
                               provedor=cfg.nome)
        except OrcamentoEsgotado:
            raise
        except Exception as erro:
            transitorio = _transitorio(erro)
            if not transitorio:
                raise
            if isinstance(erro, CodexSemConteudo):
                # Término bem-sucedido vazio: no máximo UMA repetição,
                # sem consumir as 3 tentativas dos erros de transporte.
                if repetiu_vazio or tentativa == MAX_TENTATIVAS_HTTP:
                    raise TransitorioEsgotado(redigir(
                        f"LLM sem resposta apos {tentativa} tentativas "
                        f"({type(erro).__name__}: {erro})")) from erro
                repetiu_vazio = True
            elif tentativa == MAX_TENTATIVAS_HTTP:
                raise TransitorioEsgotado(redigir(
                    f"LLM sem resposta apos {tentativa} tentativas "
                    f"({type(erro).__name__}: {erro})")) from erro
            espera = BACKOFF_HTTP_S[tentativa - 1]
            print(redigir(f"LLM transitorio tentativa {tentativa} "
                          f"({type(erro).__name__}), backoff {espera}s"),
                  file=sys.stderr, flush=True)
            _dormir(espera)
    raise TransitorioEsgotado("LLM sem resposta")  # inalcancavel


def _corpo_do_erro(erro: BaseException) -> str:
    """Corpo da resposta HTTP do erro, quando houver; vazio se nao der para ler."""
    resposta = getattr(erro, "response", None)
    try:
        return str(getattr(resposta, "text", "") or "")
    except Exception:  # corpo nao lido/resposta falsa de teste: sem corpo
        return ""


def _eh_erro_billing(erro: BaseException) -> bool:
    if _status_http(erro) == 402:
        return True
    corpo = (_corpo_do_erro(erro) + " " + str(erro)).lower()
    return any(marcador in corpo for marcador in MARCADORES_BILLING)


def _fallback_imediato(erro: BaseException) -> bool:
    """401/402 e 400/403 de credito/billing trocam de provider na hora, sem retentar.

    400 que nao e billing e bug nosso: estoura. 403 sem marcador (ex.: modelo fora
    do plano sem detalhe no corpo) tambem estoura.
    """
    if isinstance(erro, TokenCodexExpirado):
        return True
    status = _status_http(erro)
    if status in (401, 402):
        return True
    if status not in (400, 403):
        return False
    corpo = _corpo_do_erro(erro).lower()
    if "api_key_invalid" in corpo:
        return True
    return any(marcador in corpo for marcador in MARCADORES_BILLING)


def completar(mensagens: list[dict], effort: str | None = None,
              max_tokens: int | None = None) -> str:
    """Pede o roteiro na cadeia de providers e devolve o texto do primeiro que responder."""
    from .utils import redigir

    if effort is not None and effort not in EFFORTS_VALIDOS:
        raise ValueError(f"effort invalido: {effort!r} "
                         f"(aceita {'/'.join(EFFORTS_VALIDOS)})")
    if max_tokens is not None and (isinstance(max_tokens, bool)
                                   or not isinstance(max_tokens, int)
                                   or max_tokens <= 0):
        raise ValueError("max_tokens exige inteiro positivo")
    cadeia = _cadeia_llm()
    if not cadeia:
        raise RuntimeError(SEM_CHAVE)
    if effort is not None or max_tokens is not None:
        cadeia = [
            cfg._replace(
                effort=cfg.effort if effort is None else effort,
                max_tokens=cfg.max_tokens if max_tokens is None else max_tokens,
            )
            for cfg in cadeia
        ]
    agora = _relogio()
    quentes, frios = [], []
    for cfg in cadeia:
        chave = f"{cfg.nome}:{cfg.model}"
        if _PROVEDORES_FRIOS.get(chave, 0.0) > agora:
            frios.append(cfg)
        else:
            quentes.append(cfg)
    cadeia = quentes + frios
    for indice, cfg in enumerate(cadeia):
        proximo = cadeia[indice + 1] if indice + 1 < len(cadeia) else None
        try:
            texto = _chamar_com_retry(cfg, mensagens)
        except TransitorioEsgotado:
            if proximo is None:
                raise
            print(redigir(f"LLM fallback {cfg.nome} -> {proximo.nome}"),
                  file=sys.stderr, flush=True)
            continue
        except Exception as erro:
            if _eh_erro_billing(erro):
                _PROVEDORES_FRIOS[f"{cfg.nome}:{cfg.model}"] = _relogio() + TTL_PROVEDOR_FRIO_S
            if proximo is None or not _fallback_imediato(erro):
                raise
            print(redigir(f"LLM fallback {cfg.nome} -> {proximo.nome}"),
                  file=sys.stderr, flush=True)
            continue
        # stdout do seletor e o protocolo do job; diagnostico fica no stderr
        print(f"LLM provider {cfg.nome}", file=sys.stderr, flush=True)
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


def _extrair_json(texto: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", texto, re.S)
    blob = m.group(1) if m else texto[texto.find("{"): texto.rfind("}") + 1]
    return json.loads(blob)


class CampoVazio(ValueError):
    """Campo obrigatorio veio vazio: o JSON veio legivel, so o campo falta.

    Distingue esse caso dos outros erros de contrato (JSON ilegivel, tipo ou limite
    errado), que continuam permanentes sem reescrita: o campo vazio ganha UMA reescrita
    nomeando o campo; se voltar vazio, e permanente."""

    def __init__(self, campo: str, cena: int, imagem: int | None = None):
        self.campo, self.cena, self.imagem = campo, cena, imagem
        onde = f"imagem {imagem} da cena {cena}" if imagem else f"cena {cena}"
        super().__init__(f"LLM fora do contrato: campo {campo!r} de {onde} veio vazio")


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
    erros = [e for e in ct.erros_roteiro(dados) if not e.startswith("palavras:")]
    if erros:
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
        cena = {"fala": fala, "estilo_voz": estilo, "imagens": imgs}
        # OIT-67: voz por personagem e opcional. Ausente = comportamento antigo;
        # presente, vira a chave do papel (fallback para a narracao no TTS).
        voz_personagem = str(baixo.get("voz_personagem") or "").strip()
        if voz_personagem:
            cena["voz_personagem"] = voz_personagem
        cenas.append(cena)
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
    erros = [e for e in ct.erros_roteiro(dados) if not e.startswith("palavras:")]
    if erros:
        raise ValueError(f"LLM fora do contrato: {'; '.join(erros)}")
    return dados


def gerar_roteiro(tema: str, dry_run: bool = False,
                  medir: Callable[[dict], str | None] | None = None,
                  revisao: tuple[str, str] | None = None,
                  antes_de_medir: Callable[[dict, int], str | None] | None = None,
                  template_video: str | None = None,
                  roteiro_template: dict | None = None) -> dict:
    """Gera uma versão inicial e no máximo duas correções na mesma conversa.

    O callback valida cada roteiro antes do TTS; dry-run não chama modelos.
    `roteiro_template` (template, versao, variantes) entra no prompt EN com as
    batidas e variantes do catalogo. No dry-run ele exige roteiro avulso: o
    modelo local generico nao representa os pilotos.
    """
    ct = perfil_ativo()
    formato = None
    if roteiro_template is not None:
        from .roteiros import registro as roteiros_registro
        if not ct.tomadas:
            raise ValueError(
                "roteiro_template so vale no perfil EN; ajuste DRAMAMUSE_PERFIL")
        formato = roteiros_registro.formato_para_prompt(roteiro_template, template_video)
        if formato["template"] == roteiros_registro.PADRAO:
            formato = None
        elif dry_run:
            raise ValueError(
                f"dry-run nao gera o roteiro {formato['template']}: os pilotos "
                "exigem roteiro avulso explicito (--avulso) ou geracao real")
    if dry_run:
        # O modelo local acompanha o contrato: a previa sem gasto tem a mesma
        # forma (e o mesmo numero de cenas) do episodio real.
        dados = (_modelo_local_en(tema) if ct.tomadas
                 else _modelo_local(tema))
        if ct.tomadas:
            from .avulsos import marcar
            marcar(dados, tema)
        if antes_de_medir is not None:
            for tentativa in range(3):
                pedido = antes_de_medir(dados, tentativa)
                if not pedido:
                    return dados
            raise RuntimeError(pedido)
        return dados
    cfg = _config_llm()
    if not cfg.chave:
        raise RuntimeError(SEM_CHAVE)
    if ct.tomadas:  # en_folclore: SYSTEM/prompt em ingles e JSON com 2 imagens por cena
        sistema = (SYSTEM_EN_ANIMADO if template_video in ("animado", "roleta")
                   else SYSTEM_EN)
        if formato:
            from .llm_prompt import SYSTEM_EN_PILOTO
            sistema = SYSTEM_EN_PILOTO
        usuario = _prompt_usuario_en(tema, ct, template_video=template_video,
                                     formato=formato)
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
            return completar(mensagens)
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
        if ct.tomadas:
            from .avulsos import marcar
            marcar(dados, tema)
        pedido = (antes_de_medir(dados, tentativa)
                  if antes_de_medir else None)
        if pedido is None:
            pedido = medir(dados) if medir else None
            if pedido is None:
                return dados
        ultimo_erro = RuntimeError(pedido)
        if tentativa == 2:  # a terceira ja foi julgada: nao pede uma quarta
            break
        print(f"LLM tentativa {tentativa + 1} recusada ({ultimo_erro}), "
              "pedindo reescrita...", flush=True)
        mensagens = mensagens + [{"role": "assistant", "content": texto},
                                 {"role": "user", "content": pedido}]
        texto = _pedir(mensagens)
    raise RuntimeError(f"LLM falhou 3x: {ultimo_erro}")


class ConfigLLM(NamedTuple):
    base: str
    model: str
    chave: str
    effort: str
    max_tokens: int
    nome: str  # nome do provider, so para log


def _payload_jwt(token: str) -> dict | None:
    """Payload do JWT sem validar a assinatura; None quando o formato nao ajuda."""
    partes = token.split(".")
    if len(partes) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(
            partes[1] + "=" * (-len(partes[1]) % 4)))
    except (ValueError, binascii.Error, UnicodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _jwt_expira_em_breve(token: str, margem_s: int = 120) -> bool:
    """Inspeciona somente exp; nao autentica nem valida a assinatura do JWT."""
    payload = _payload_jwt(token)
    exp = payload.get("exp") if payload else None
    return isinstance(exp, (int, float)) and exp <= time.time() + margem_s


def _conta_codex(token: str, alternativa: str = "") -> str:
    """chatgpt_account_id do payload; `alternativa` cobre o JWT que nao traz o id."""
    payload = _payload_jwt(token) or {}
    auth = payload.get("https://api.openai.com/auth")
    conta = auth.get("chatgpt_account_id") if isinstance(auth, dict) else None
    if isinstance(conta, str) and conta:
        return conta
    return alternativa


def _caminho_auth_codex(caminho: Path | None = None) -> Path:
    """`auth.json` informado, `CODEX_HOME/auth.json` ou o padrao do Codex CLI."""
    if caminho is not None:
        return Path(caminho)
    casa = (os.getenv("CODEX_HOME") or "").strip()
    if casa:
        return Path(casa).expanduser() / "auth.json"
    return CODEX_AUTH_PATH


def _tokens_codex(caminho: Path | None = None) -> dict:
    """Objeto `tokens` do auth.json do Codex CLI; vazio se ausente ou ilegivel."""
    try:
        dados = json.loads(_caminho_auth_codex(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    tokens = dados.get("tokens") if isinstance(dados, dict) else None
    return tokens if isinstance(tokens, dict) else {}


def _credencial_codex(caminho: Path | None = None) -> tuple[str, str] | None:
    """(access_token, CODEX_BASE) do login do Codex CLI (`~/.codex/auth.json`).

    Le apenas; nao renova o token, porque o refresh rotaciona o refresh_token e
    derrubaria o login do proprio Codex CLI.
    """
    token = _tokens_codex(caminho).get("access_token")
    if not isinstance(token, str) or not token.strip():
        return None
    return token.strip(), CODEX_BASE


def _conta_do_arquivo_codex(caminho: Path | None = None) -> str:
    """chatgpt_account_id gravado em tokens.account_id; vazio quando ausente."""
    conta = _tokens_codex(caminho).get("account_id")
    return conta.strip() if isinstance(conta, str) and conta.strip() else ""


def tem_chave_roteiro() -> bool:
    """Existe credencial de algum provider do roteiro?"""
    from .tts_gemini import chave as chave_gemini

    return bool(chave_gemini() or _credencial_codex())


def _eh_gemini(base: str) -> bool:
    url = urlsplit(base)
    return url.scheme == "https" and url.hostname == "generativelanguage.googleapis.com"


def _eh_codex(base: str) -> bool:
    url = urlsplit(base)
    return (url.scheme == "https" and url.hostname == "chatgpt.com"
            and url.path.rstrip("/").endswith("/codex"))


def _effort_e_tokens() -> tuple[str, int]:
    effort = os.getenv("DRAMAMUSE_LLM_EFFORT", PADRAO_EFFORT)
    if effort not in EFFORTS_VALIDOS:
        raise RuntimeError(f"DRAMAMUSE_LLM_EFFORT invalido: {effort!r} "
                           f"(aceita {'/'.join(EFFORTS_VALIDOS)})")
    try:
        max_tokens = int(os.getenv("DRAMAMUSE_LLM_MAX_TOKENS", str(MAX_TOKENS_LLM_PADRAO)))
    except ValueError:
        raise RuntimeError("DRAMAMUSE_LLM_MAX_TOKENS exige inteiro") from None
    return effort, max_tokens


def _cadeia_llm() -> list[ConfigLLM]:
    """Cadeia de assinaturas filtrada por credencial, ou um override explicito."""
    from .tts_gemini import chave as chave_gemini

    effort, max_tokens = _effort_e_tokens()
    effort_env = os.getenv("DRAMAMUSE_LLM_EFFORT")
    base_env = os.getenv("DRAMAMUSE_LLM_BASE")
    model_env = os.getenv("DRAMAMUSE_LLM_MODEL")
    chave_google = chave_gemini()
    credencial_codex = _credencial_codex()
    token_codex, base_codex = credencial_codex or ("", CODEX_BASE)
    if base_env is not None or model_env is not None:
        base = (base_env or PADRAO_BASE).rstrip("/")
        chave = (chave_google if _eh_gemini(base)
                 else token_codex if _eh_codex(base) else "")
        return [ConfigLLM(base=base,
                          model=model_env or PADRAO_MODEL, chave=chave,
                          effort=effort, max_tokens=max_tokens, nome=PROVEDOR_OVERRIDE)]
    chaves = {PROVEDOR_GEMINI: chave_google, PROVEDOR_CODEX: token_codex}
    bases = {PROVEDOR_CODEX: base_codex}
    return [ConfigLLM(base=bases.get(nome, base), model=model, chave=chaves[nome],
                      effort=effort_env or padrao, max_tokens=max_tokens, nome=nome)
            for nome, base, model, padrao in CADEIA_ASSINATURAS if chaves[nome]]


def _config_llm() -> ConfigLLM:
    """Provider primario (o primeiro da cadeia), modelo, credencial, effort e tokens.

    Sem nenhuma chave devolve Gemini com chave vazia; `gerar_roteiro` recusa.
    """
    cadeia = _cadeia_llm()
    if cadeia:
        return cadeia[0]
    effort, max_tokens = _effort_e_tokens()
    return ConfigLLM(base=PADRAO_BASE, model=PADRAO_MODEL, chave="",
                     effort=effort, max_tokens=max_tokens, nome=PROVEDOR_GEMINI)


def _chamar_gemini(base: str, model: str, chave: str, mensagens: list[dict],
                   effort: str, max_tokens: int) -> str:
    from .utils import executar_http, verificar_http

    sistema = [{"text": m["content"]} for m in mensagens if m["role"] == "system"]
    corpo = {
        "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                      "parts": [{"text": m["content"]}]}
                     for m in mensagens if m["role"] != "system"],
        "generationConfig": {
            "responseMimeType": "application/json",
            "maxOutputTokens": max_tokens,
            "thinkingConfig": {"thinkingLevel": {
                "off": "LOW", "low": "LOW", "medium": "MEDIUM",
                "high": "HIGH", "max": "XHIGH",
            }[effort]},
        },
    }
    if sistema:
        corpo["systemInstruction"] = {"parts": sistema}
    resposta = executar_http(
        requests.post, f"{base}/models/{model}:generateContent",
        headers={"x-goog-api-key": chave, "User-Agent": USER_AGENT_LLM},
        json=corpo, timeout=TIMEOUT_LLM_S, _servico="llm")
    verificar_http(resposta)
    devolvido = resposta.json()
    # O uso e medido antes de interpretar o conteudo: resposta com finish SAFETY,
    # texto vazio ou partes invalidas tambem gastou tokens. Erro de registro vira
    # aviso e nunca derruba a geracao.
    _registrar_gasto(model, effort,
                     devolvido.get("usageMetadata") if isinstance(devolvido, dict) else None)
    candidatos = devolvido.get("candidates") or []
    candidato = candidatos[0] if candidatos else {}
    partes = (candidato.get("content") or {}).get("parts") or []
    texto = "".join(p.get("text", "") for p in partes
                    if not p.get("thought"))
    if not texto.strip():
        raise RuntimeError(f"Gemini sem conteudo (finish={candidato.get('finishReason')})")
    return texto


def _registrar_gasto(model: str, effort: str, usage) -> None:
    """Grava o `usageMetadata` sem deixar erro de medicao derrubar a chamada."""
    try:
        gasto_gemini.registrar(model, effort, usage)
    except Exception as erro:
        from .utils import redigir

        print(redigir(f"gasto-gemini: aviso, sem registro ({type(erro).__name__})"),
              file=sys.stderr, flush=True)


def _textos_output_codex(output) -> list[str]:
    """Trechos `output_text` de um output/mensagem do backend Codex."""
    partes = []
    for item in output or []:
        if not isinstance(item, dict):
            continue
        for conteudo in item.get("content") or []:
            if (isinstance(conteudo, dict)
                    and conteudo.get("type") == "output_text"
                    and isinstance(conteudo.get("text"), str)):
                partes.append(conteudo["text"])
    return partes


def _output_codex_recusado(output) -> bool:
    """Recusa explicita da resposta (parte `refusal`), que nao deve ser retentada."""
    for item in output or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("type") or "").lower() == "refusal":
            return True
        for conteudo in item.get("content") or []:
            if not isinstance(conteudo, dict):
                continue
            if (str(conteudo.get("type") or "").lower() == "refusal"
                    or conteudo.get("refusal")):
                return True
    return False


def _texto_sse_codex(resposta) -> str:
    """Texto valido do SSE do Codex sem duplicar deltas.

    Prioriza o output de `response.completed`; se ele vier vazio, recupera o
    texto completo de `response.output_text.done`/`response.content_part.done`,
    depois `response.output_item.done` e, por fim, os deltas acumulados.
    Stream sem `response.completed`, incompleto ou recusado nunca vira roteiro.
    """
    from .utils import iterar_http

    evento, buffer = "", ""
    completado = False
    recusado = False
    falha = ""
    texto_final = ""
    deltas: dict[tuple[int, int], str] = {}
    feitos: dict[tuple[int, int], str] = {}
    itens: dict[tuple[int, int], str] = {}

    def indice(dado: dict, nome: str) -> int:
        valor = dado.get(nome)
        return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0

    def chave(dado: dict) -> tuple[int, int]:
        return indice(dado, "output_index"), indice(dado, "content_index")

    def consumir(linha: str) -> None:
        nonlocal evento, completado, recusado, falha, texto_final
        linha = linha.rstrip("\r")
        if not linha.strip():
            evento = ""
            return
        if linha.startswith("event:"):
            evento = linha[len("event:"):].strip()
            return
        if not linha.startswith("data:"):
            return
        try:
            dado = json.loads(linha[len("data:"):].strip())
        except ValueError:
            return
        if not isinstance(dado, dict):
            return
        tipo = str(dado.get("type") or evento or "")
        if tipo == "response.output_text.delta":
            texto = dado.get("delta")
            if isinstance(texto, str):
                k = chave(dado)
                if k not in feitos:
                    deltas[k] = deltas.get(k, "") + texto
            return
        if tipo in ("response.output_text.done", "response.content_part.done"):
            texto = dado.get("text")
            parte = dado.get("part")
            if isinstance(parte, dict):
                if (str(parte.get("type") or "").lower() == "refusal"
                        or parte.get("refusal")):
                    recusado = True
                if not isinstance(texto, str) and parte.get("type") == "output_text":
                    texto = parte.get("text")
            if isinstance(texto, str):
                feitos[chave(dado)] = texto
            return
        if tipo == "response.output_item.done":
            item = dado.get("item")
            if isinstance(item, dict):
                if _output_codex_recusado([item]):
                    recusado = True
                oi = indice(dado, "output_index")
                for ci, conteudo in enumerate(item.get("content") or []):
                    if (isinstance(conteudo, dict)
                            and conteudo.get("type") == "output_text"
                            and isinstance(conteudo.get("text"), str)):
                        itens[(oi, ci)] = conteudo["text"]
            return
        if tipo in ("response.refusal.delta", "response.refusal.done"):
            recusado = True
            return
        if tipo in ("response.failed", "error"):
            falha = tipo
            return
        if tipo == "response.incomplete":
            falha = tipo
            return
        if tipo != "response.completed":
            return
        final = dado.get("response")
        if not isinstance(final, dict):
            falha = "response.completed sem response"
            return
        status = final.get("status")
        if status is not None and status != "completed":
            falha = f"response.completed com status={status}"
            return
        if final.get("incomplete_details"):
            falha = "response.completed com incomplete_details"
            return
        completado = True
        if final.get("error"):
            falha = "response.completed com error"
            return
        output = final.get("output") or []
        if _output_codex_recusado(output):
            recusado = True
        partes = _textos_output_codex(output)
        if partes:
            texto_final = "".join(partes)

    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    for bloco in iterar_http(resposta):
        buffer += decoder.decode(bloco)
        while "\n" in buffer:
            linha, buffer = buffer.split("\n", 1)
            consumir(linha)
    buffer += decoder.decode(b"", final=True)
    if buffer:
        consumir(buffer)
    if recusado:
        raise RuntimeError("Codex recusou a resposta (refusal)")
    if falha:
        raise RuntimeError(f"Codex falhou ({falha})")
    if not completado:
        raise RuntimeError("Codex stream interrompido (sem response.completed)")
    if texto_final.strip():
        return texto_final
    chaves = sorted(set(feitos) | set(itens) | set(deltas))
    texto = "".join(feitos[k] if k in feitos else itens[k] if k in itens else deltas[k]
                    for k in chaves)
    return texto


def _chamar_codex(base: str, model: str, chave: str, mensagens: list[dict],
                  effort: str) -> str:
    """Backend Codex do ChatGPT: SSE em /responses, sem renovar o login do Codex CLI."""
    from .utils import executar_http, verificar_http

    if _jwt_expira_em_breve(chave, margem_s=0):
        raise TokenCodexExpirado(TOKEN_CODEX_EXPIRADO)
    conta = _conta_codex(chave, _conta_do_arquivo_codex())
    if not conta:
        raise RuntimeError("credencial do Codex sem chatgpt_account_id no JWT "
                           "nem em tokens.account_id")
    sistema = "\n\n".join(str(m.get("content") or "") for m in mensagens
                          if m.get("role") == "system")
    entrada = []
    for mensagem in mensagens:
        papel = mensagem.get("role")
        if papel == "system":
            continue
        assistente = papel == "assistant"
        entrada.append({
            "role": "assistant" if assistente else "user",
            "content": [{"type": "output_text" if assistente else "input_text",
                         "text": str(mensagem.get("content") or "")}],
        })
    corpo = {
        "model": model,
        "instructions": sistema,
        "input": entrada,
        # `medium` e effort valido do Codex (o mesmo do elo padrao), entao o
        # DRAMAMUSE_LLM_EFFORT=medium atravessa o fallback sem traducao.
        "reasoning": {"effort": effort},
        "stream": True,
        "store": False,
    }
    headers = {
        "Authorization": f"Bearer {chave}",
        "Content-Type": "application/json",
        "chatgpt-account-id": conta,
        "OpenAI-Beta": "responses=experimental",
        "originator": "codex_cli_rs",
        "Accept": "text/event-stream",
    }
    try:
        resposta = executar_http(
            requests.post, f"{base.rstrip('/')}/responses",
            headers=headers, json=corpo, timeout=TIMEOUT_LLM_S,
            stream=True, _servico="llm")
        verificar_http(resposta)
    except Exception as erro:
        if _status_http(erro) == 401:
            raise TokenCodexExpirado(TOKEN_CODEX_EXPIRADO) from erro
        raise
    try:
        texto = _texto_sse_codex(resposta)
    finally:
        resposta.close()
    if not texto.strip():
        raise CodexSemConteudo(
            "Codex sem conteudo (response.completed sem output_text)")
    return texto


def _chamar_llm(base: str, model: str, chave: str, mensagens: list[dict],
                effort: str = PADRAO_EFFORT,
                max_tokens: int = MAX_TOKENS_LLM_PADRAO,
                provedor: str = "") -> str:
    from .utils import executar_http, verificar_http
    if provedor == PROVEDOR_CODEX or _eh_codex(base):
        return _chamar_codex(base, model, chave, mensagens, effort)
    if _eh_gemini(base) and not urlsplit(base).path.rstrip("/").endswith("/openai"):
        return _chamar_gemini(base, model, chave, mensagens, effort, max_tokens)
    headers = {"Authorization": f"Bearer {chave}", "User-Agent": USER_AGENT_LLM}
    r = executar_http(requests.post,
        f"{base}/chat/completions",
        headers=headers,
        json={
            "model": model,
            "messages": mensagens,
            # Sem temperature: o effort gasta tokens de raciocinio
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
            f"LLM sem conteudo (finish={escolha.get('finish_reason')}, "
            f"usage={corpo.get('usage')})"
        )
    return texto
