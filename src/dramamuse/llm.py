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
sozinho: quem instala exporta OPENCODE_GO_API_KEY sem ecoar o valor. Os prompts em si
(SYSTEM/SYSTEM_EN, PROIBIDOS e os pedidos de reescrita) e os roteiros do dry-run moram
em `llm_prompt.py`, reexportados aqui para os imports existentes seguirem valendo.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Callable, NamedTuple

import requests

from .contrato import perfil_ativo

# Prompts, PROIBIDOS e os roteiros do --dry-run moram em `llm_prompt.py`; aqui ficam
# cadeia de providers, retry, config e a validacao de contrato. O `nome as nome` marca
# reexport explicito: o import antigo (`from .llm import SYSTEM_EN`) segue valendo e o
# ruff nao trata os nomes como import morto.
from .llm_prompt import (
    SYSTEM as SYSTEM,
    SYSTEM_EN as SYSTEM_EN,
    METALINGUAGEM_BANIDA as METALINGUAGEM_BANIDA,
    _sem_acento as _sem_acento,
    _MENOR_RE as _MENOR_RE,
    PROIBIDOS as PROIBIDOS,
    PROIBIDOS_EN as PROIBIDOS_EN,
    ESTILO_FIXO as ESTILO_FIXO,
    PERSONAGENS_FIXOS as PERSONAGENS_FIXOS,
    ESTRUTURAS_EN as ESTRUTURAS_EN,
    PERSONAGENS_FIXOS_EN as PERSONAGENS_FIXOS_EN,
    _alvos as _alvos,
    _prompt_usuario as _prompt_usuario,
    _prompt_usuario_en as _prompt_usuario_en,
    feedback_duracao as feedback_duracao,
    feedback_qualidade as feedback_qualidade,
    _pedido_campo_vazio as _pedido_campo_vazio,
    _modelo_local as _modelo_local,
    _modelo_local_en as _modelo_local_en,
)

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
    erros = ct.erros_roteiro(dados)
    if not (not erros):
        raise ValueError(f"LLM fora do contrato: {'; '.join(erros)}")
    return dados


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
        sistema, usuario = SYSTEM_EN, _prompt_usuario_en(
            tema, ct, continuidade,
            vozes_personagem=bool(os.getenv("DRAMAMUSE_VOZES_PERSONAGEM")))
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
