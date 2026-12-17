"""Juiz do roteiro pelo Jev (TypeSafe): nota 0-10, corte e recibo vinculado.

O Jev responde Score/Noul com probabilidades calibradas; o mapeamento para a
nota 0-10, o corte e o vinculo (sha256 do roteiro + das regras) ficam em codigo,
para que o cache aprovado so valha para o mesmo roteiro e contexto. A fila
avulsa de temas foi removida: nao ha mais geracao de tema solto.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import time

import requests

from .abertura import imagem_do_frame_zero, primeira_frase, primeira_imagem_da_cena
from .contrato import Contrato, perfil_ativo
from .plano_causal import roteiro_e1

BASE_JEV_PADRAO = "https://api.typesafe.ai/v1"  # na Vercel: https://ai-gateway.vercel.sh/typesafe/v1
MODELO_JEV_PADRAO = "jev-1.13.0"  # na Vercel: typesafe-ai/jev

# Paleta visual fixa do canal: o mesmo trio de cores e a mesma textura nos
# prompts de imagem. O texto entra no design do roteiro (parte do recibo Jev).
PALETA_PADRAO = (
    "sodium-vapor amber (#D9822B), damp asphalt slate (#1A2228), "
    "cassette-LED crimson (#B8292F), 35mm grain, heavy chiaroscuro"
)


def jev_offline(dry_run: bool = False) -> bool:
    """Simula so com dry_run explicito; flag conflitante ou invalida recusa."""
    flag = (os.getenv("DRAMAMUSE_EN_DRY") or "").strip().lower()
    if flag not in {"", "0", "false", "no", "off", "1", "true", "yes", "on"}:
        raise RuntimeError("DRAMAMUSE_EN_DRY invalido; execucao recusada")
    if flag in {"1", "true", "yes", "on"} and not dry_run:
        raise RuntimeError("DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada")
    return bool(dry_run)


_dormir = time.sleep
_BACKOFF_JEV_S = (1.0, 2.0)


def _jev_transitorio(erro: requests.RequestException) -> bool:
    """So timeout, conexao/chunked, 429 e 5xx justificam nova tentativa."""
    if isinstance(erro, (requests.Timeout, requests.ConnectionError,
                         requests.exceptions.ChunkedEncodingError)):
        return True
    if isinstance(erro, requests.HTTPError):
        status = getattr(erro.response, "status_code", None)
        return status == 429 or (isinstance(status, int) and 500 <= status < 600)
    return False


def consultar_jev(estado, perguntas: dict) -> dict:
    """Uma chamada ao Jev (state + questions tipadas) -> answers com probabilidades."""
    from .utils import executar_http, redigir, verificar_http
    chave = os.environ["TYPESAFE_API_KEY"]
    corpo = {
        "state": estado,
        "model": os.getenv("TYPESAFE_MODELO", MODELO_JEV_PADRAO),
        "questions": perguntas,
    }
    url = os.getenv("TYPESAFE_BASE", BASE_JEV_PADRAO).rstrip("/") + "/systemone"
    ultimo_erro: Exception | None = None
    for tentativa in range(3):
        try:
            r = executar_http(requests.post, url,
                              headers={"Authorization": f"Bearer {chave}",
                                       "Content-Type": "application/json"},
                              json=corpo, timeout=30, _servico="jev")
            verificar_http(r)
            return r.json().get("answers", {})
        except ValueError as e:
            raise ValueError(redigir(str(e))) from None
        except requests.RequestException as e:
            if not _jev_transitorio(e):
                raise RuntimeError(f"Jev falhou: {redigir(str(e))}") from None
            ultimo_erro = e
            if tentativa < 2:
                print(f"Jev: tentativa {tentativa + 1} falhou "
                      f"({type(e).__name__}), repetindo...", flush=True)
                _dormir(_BACKOFF_JEV_S[tentativa])
    raise RuntimeError(f"Jev falhou 3x: {redigir(str(ultimo_erro))}") from None


CRITERIOS_QUALIDADE_ROTEIRO = [
    "incoherent story with no meaningful progression",
    "very weak: no hook and no story",
    "weak: generic premise, no tension",
    "below cut: moves, but the hook does not hold",
    "average: correct but predictable horror",
    "acceptable: one mystery, payoff still loose",
    "good: hook and loops, uneven pacing",
    "very good: almost ready, payoff needs one tighten",
    "excellent: hook, loops and payoff ready to narrate",
    "exceptional: the channel would publish without reservation",
]
CORTE_QUALIDADE_ROTEIRO = 8.0

# Versao do mapeamento resposta do Jev -> nota 0-10. Mudanca de semantica
# (projecao, arredondamento, escala) muda o veredito perto do corte, entao
# exige bump: o recibo antigo deixa de ser vigente e o roteiro e rejulgado,
# sem refazer a midia paga. v2 = sem duplo arredondamento (7.151/9 -> 7.9).
MAPEAMENTO_NOTA_JEV_ANTERIOR = "mapear_nota_0_a_10-v1"
MAPEAMENTO_NOTA_JEV = "mapear_nota_0_a_10-v2"

# Chaves de topo que ficam fora do `roteiro_sha256`: `jev` e o proprio recibo e
# `roteiro_template` e metadado de experimento, nao conteudo do roteiro. Sem
# isso, um episodio antigo retomado ganha a chave e o recibo deixa de bater.
CHAVES_FORA_DO_RECIBO = frozenset({"jev", "roteiro_template"})


def roteiro_para_recibo(roteiro: dict) -> dict:
    """Roteiro sem as chaves que nao entram no hash do recibo Jev."""
    return {k: v for k, v in roteiro.items() if k not in CHAVES_FORA_DO_RECIBO}


def nota_julgada(nota: float) -> float:
    """Nota na mesma casa do log (1 decimal). O corte usa este valor, nao o float cru.

    7.96 e impresso como 8.0 e passa; 7.94 aparece como 7.9 e fica abaixo.
    """
    return float(f"{float(nota):.1f}")


def passa_corte(nota: float, corte: float = CORTE_QUALIDADE_ROTEIRO) -> bool:
    """True se a nota exibida e >= corte. 8.0 exibido passa, inclusive o limite."""
    return nota_julgada(nota) >= corte


BEATS_ROTEIRO = {
    "risco": "a named protagonist and clear stakes",
    "manifestacao": "the threat appears through action or sensory detail",
    "escalada": "a failed attempt and repeated tension build escalation",
    "piora": "the danger worsens before the twist",
    "virada": "the twist is earned and shown through action",
    "resolucao": "the protagonist escapes or changes while the threat remains",
    "fecho": "a new present threat or ambiguity ends the story without mechanical repetition",
}

CRITERIOS_RECONSTRUCAO_CAUSAL_E1 = [
    "cannot reconstruct the threat, rule, turn or price from the lines",
    "reconstruction relies on prior legend knowledge, not the spoken lines",
    "threat or rule missing, or contradicted later",
    "turn or price missing; causality has a gap",
    "partial: threat and rule clear, turn or price only implied",
    "reconstructable with effort; one incoherence in time, objects or narrator",
    "threat, rule, turn and price reconstructable, evidence thin in one place",
    "reconstructable from the lines with clear evidence for each beat",
    "threat, rule, turn and price each evidenced by a specific spoken line",
    "fully reconstructable: every beat evidenced, no gaps or contradictions",
]


def _perguntas_qualidade_roteiro(e1: bool = False) -> dict:
    """Perguntas efetivamente lidas e usadas no julgamento: qualidade e gancho.

    Com `e1` (roteiro novo EN com plano causal), a MESMA chamada ganha a
    reconstrucao causal: o plano e a justificativa do autor nunca sao
    mostrados e essa pergunta usa so `scenes[].speech` como evidencia
    (ignora `hook_pieces`, que fica no pacote para a pergunta `gancho`).
    Sem `e1`, as perguntas sao as de sempre.
    """
    perguntas = {
        "qualidade": {
            "type": "score",
            "instructions": (
                "Rate this ready horror short script against the story rubric. Judge "
                "the spoken story, not image prompts or fixed visual design. A weak hook must score below the "
                "approval cut. Judge named stakes, sensory manifestation, failed attempt, "
                "worsening danger, earned twist, resolution and a closing new threat "
                "or ambiguity. Do not reject for word count or duration. Ordered worst to best. "
                "The score is a rating, not a probability."
            ),
            "criteria": CRITERIOS_QUALIDADE_ROTEIRO,
        },
        "gancho": {
            "type": "score",
            "instructions": (
                "Rate the opening as the viewer meets it in the first two seconds: "
                "first spoken sentence, on-screen text and the frame-zero and first "
                "images. A strong hook shows the wrong thing or immediate danger "
                "with stakes, in words and image; generic warnings, scenery-only "
                "images or a threat that is only implied score low."
            ),
            "criteria": ["no hook", "confusing and inert", "generic with no tension", "weak, no compelling question", "mild intrigue", "some intrigue but weak stakes", "engaging with unclear stakes", "compelling but imperfect", "compelling with clear stakes", "exceptional hook"],
        },
    }
    if e1:
        perguntas["reconstrucao_causal"] = {
            "type": "score",
            "instructions": (
                "Reconstruct from the spoken lines ALONE, in one sentence each, "
                "the threat, the rule, the turn and its price, with a specific "
                "spoken line as evidence for each. Use ONLY scenes[].speech as "
                "evidence for this question: ignore hook_pieces and every other "
                "state field. The hook_pieces and opening images in this same "
                "package exist only so the gancho question can judge the "
                "opening; they are not evidence for threat, rule, turn or price. "
                "The author's plan and "
                "justification are NOT shown: never assume them. If a beat can "
                "only be supplied from prior knowledge of the legend, it is "
                "missing from the script. Penalize gaps and contradictions in "
                "causality, chronology, time passage, objects (where each used "
                "object came from and who held it, visible motivation for each "
                "decisive choice), narrator knowledge, a supernatural exception "
                "that was not prepared or that costs nothing, and an ending that "
                "could close another legend instead of resignifying the "
                "particular opening object or clue in the resolution before any "
                "mandatory closing question. Ordered worst to best."
            ),
            "criteria": CRITERIOS_RECONSTRUCAO_CAUSAL_E1,
        }
    return perguntas


def design_do_roteiro(roteiro: dict, ct=None) -> dict:
    """Design e prompts que a imagem realmente recebe. Avulso e serie nao se misturam."""
    if not isinstance(roteiro, dict):
        return {"modo": "indefinido", "prompts": []}
    from .contrato import perfil_ativo
    ct = ct or perfil_ativo()
    avulso = roteiro.get("avulso") is True
    from .pipeline import _prompt_da_imagem
    prompts = []
    for cena in roteiro.get("cenas") or []:
        if not isinstance(cena, dict):
            continue
        if ct.tomadas or avulso:
            for img in cena.get("imagens") or []:
                if isinstance(img, dict):
                    prompts.append(_prompt_da_imagem(
                        str(img.get("descricao") or ""),
                        str(img.get("personagens") or ""),
                        ct.nome, avulso=avulso))
        elif cena.get("prompt_imagem"):
            prompts.append(_prompt_da_imagem(
                str(cena.get("prompt_imagem") or ""),
                str(cena.get("personagens") or ""),
                ct.nome))
    if avulso:
        from .estilo_xilogravura import ESTILO, MODELO
        return {"modo": "avulso", "estilo": ESTILO, "modelo": MODELO, "prompts": prompts}
    if ct.tomadas:
        return {"modo": "seriado", "paleta": PALETA_PADRAO, "prompts": prompts}
    return {"modo": "pt", "prompts": prompts}


def _hook_pieces(roteiro: dict) -> dict:
    """As quatro pecas do hook que o Jev julga na pergunta `gancho`."""
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    fala = ""
    if isinstance(cenas, list) and cenas and isinstance(cenas[0], dict):
        fala = str(cenas[0].get("fala") or "").strip()
    gancho = roteiro.get("gancho_tela") if isinstance(roteiro, dict) else None
    if isinstance(gancho, dict):
        texto = str(gancho.get("texto") or "").strip()
    elif isinstance(gancho, str):
        texto = gancho.strip()
    else:
        texto = ""
    return {
        "first_spoken_sentence": primeira_frase(fala) if fala else "",
        "screen_text": texto,
        "frame_zero_image": imagem_do_frame_zero(roteiro) if isinstance(roteiro, dict) else "",
        "first_scene_image": (primeira_imagem_da_cena(roteiro)
                              if isinstance(roteiro, dict) else ""),
    }


def montar_estado_roteiro(roteiro, *, regras=None, design=None,
                          continuidade: str = "", ct=None) -> dict:
    """Estado enxuto que o Jev ve: historia falada, hook_pieces, metadados e regras.

    Nao duplica o roteiro inteiro nem `design.prompts` no payload de rede; o
    roteiro completo segue vinculado em `roteiro_sha256` e o `design` em
    `regras_sha256`.
    """
    del design  # mantido na assinatura por compatibilidade; vinculado em regras_sha256
    if isinstance(roteiro, str):
        texto = roteiro.strip()
        return {
            "hook": texto[:240],
            "hook_pieces": {
                "first_spoken_sentence": primeira_frase(texto) if texto else "",
                "screen_text": "",
                "frame_zero_image": "",
                "first_scene_image": "",
            },
            "tension": "",
            "twist": "",
            "payoff": "",
            "continuity": "",
            "cliffhanger": texto[-240:] if len(texto) > 240 else texto,
            "structure": "",
            "title": "",
            "word_count": len(texto.split()),
            "scenes": [{"index": 1, "speech": texto}] if texto else [],
            "channel": "dark horror short",
        }
    if not isinstance(roteiro, dict):
        raise RuntimeError("roteiro vazio: Jev nao julgou, episodio parado")
    if "hook" in roteiro and "scenes" in roteiro and "cenas" not in roteiro:
        estado = dict(roteiro)
        estado.setdefault("hook_pieces", _hook_pieces(roteiro.get("roteiro") or {}))
        return estado
    # E1: a reconstrucao usa SO as falas — sem pistas de autor
    # (continuity/desfecho, structure, creature, titulo, contexto); o
    # hook_pieces fica integral para a pergunta `gancho` do mesmo pacote.
    # Sem plano (legado/modelado) ou sob contrato nao-EN, estado de sempre.
    e1 = roteiro_e1(roteiro, ct)
    cenas = roteiro.get("cenas") or []
    falas = []
    scenes = []
    for cena in cenas:
        if isinstance(cena, dict):
            fala = str(cena.get("fala") or "").strip()
            if fala:
                falas.append(fala)
                item = {"index": len(falas), "speech": fala}
                estilo_voz = str(cena.get("estilo_voz") or "").strip()
                if estilo_voz and not e1:
                    item["estilo_voz"] = estilo_voz
                scenes.append(item)
    narracao = str(roteiro.get("narracao") or "").strip()
    if not falas and narracao:
        falas = [narracao]
        scenes = [{"index": 1, "speech": narracao}]
    n = len(falas)
    meio = falas[n // 2] if n else ""
    meta = roteiro.get("metadados") if isinstance(roteiro.get("metadados"), dict) else {}
    # E1 preserva o hook_pieces integral: a pergunta `gancho` do mesmo
    # pacote julga a abertura (texto de tela e imagens iniciais). Quem
    # ignora hook_pieces e so a pergunta de reconstrucao (ver instrucoes).
    hook_pieces = _hook_pieces(roteiro)
    return {
        "modo": "avulso" if roteiro.get("avulso") is True else "legado",
        "title": "" if e1 else str(roteiro.get("titulo") or ""),
        "hook": falas[0] if falas else "",
        "hook_pieces": hook_pieces,
        "tension": " ".join(falas[1:3]) if n > 1 else "",
        "twist": meio,
        "payoff": falas[-2] if n >= 2 else (falas[-1] if falas else ""),
        "cliffhanger": falas[-1] if falas else "",
        "continuity": "" if e1 else str(
            roteiro.get("continuidade")
            or roteiro.get("desfecho")
            or meta.get("continuidade")
            or ""
        ),
        "structure": "" if e1 else str(roteiro.get("estrutura") or ""),
        "creature": "" if e1 else str(roteiro.get("criatura") or ""),
        "word_count": len((narracao or " ".join(falas)).split()),
        "scenes": scenes,
        "channel": "dark horror short",
        "regras": dataclasses.asdict(regras) if regras is not None else None,
        "continuidade_contexto": "" if e1 else (continuidade or ""),
    }


def _sha256_json(objeto) -> str:
    return hashlib.sha256(json.dumps(
        objeto, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode("utf-8")).hexdigest()


def _pacote_jev(roteiro: dict, continuidade: str = "", contrato=None) -> tuple[Contrato, dict, dict]:
    """(contrato, design, estado) usados juntos pelo julgamento e pelo recibo."""
    from .contrato import eh_modelado, para_roteiro
    if contrato is None:
        ct = (para_roteiro(roteiro) if eh_modelado(roteiro) else perfil_ativo())
    else:
        ct = contrato
    design = design_do_roteiro(roteiro, ct) if isinstance(roteiro, dict) else None
    estado = montar_estado_roteiro(
        roteiro, regras=ct.regras, design=design,
        continuidade=continuidade or "", ct=ct)
    return ct, design, estado


def _vinculo_jev_para(roteiro: dict, dry_run: bool = False, *,
                      continuidade: str = "", contrato=None,
                      mapeamento: str = MAPEAMENTO_NOTA_JEV,
                      incluir_mapeamento: bool = True) -> dict:
    ct, design, estado = _pacote_jev(roteiro, continuidade, contrato)
    e1 = roteiro_e1(roteiro, ct)
    regras = {
        "versao": "dramamuse.jev.rules.v3",
        "regras_roteiro": dataclasses.asdict(ct.regras),
        "perguntas": _perguntas_qualidade_roteiro(e1),
        "corte": CORTE_QUALIDADE_ROTEIRO,
        "arredondamento": "nota_julgada-1-decimal-v1",
        "mapeamento": mapeamento,
        "design": design,
        "perfil": ct.nome,
        # E1 so entra no hash de roteiro novo com plano: recibos v1/v2 e
        # roteiros legados/modelados mantem o vinculo de sempre.
        **({"plano_causal": "dramamuse.plano_causal.v1"} if e1 else {}),
    }
    base = os.getenv("TYPESAFE_BASE", BASE_JEV_PADRAO).rstrip("/")
    vinculo = {
        "schema": "dramamuse.jev.v1",
        "roteiro_sha256": _sha256_json(roteiro_para_recibo(roteiro)),
        "estado_sha256": _sha256_json(estado),
        "regras_sha256": _sha256_json(regras),
        "modelo": os.getenv("TYPESAFE_MODELO", MODELO_JEV_PADRAO),
        "provedor_sha256": hashlib.sha256(base.encode("utf-8")).hexdigest(),
        "origem": "dry-run" if dry_run else "jev",
    }
    if incluir_mapeamento:
        # Repetido fora do hash para o recibo vigente declarar o mapeamento.
        vinculo["mapeamento"] = mapeamento
    return vinculo


def vinculo_jev(roteiro: dict, dry_run: bool = False, *,
                continuidade: str = "", contrato=None) -> dict:
    """Identidade local, nao assinatura: so o registro top-level Jev fica fora.

    O roteiro entra cru, menos `CHAVES_FORA_DO_RECIBO` (recibo `jev` e o
    metadado `roteiro_template`). Regras, design e continuidade entram no
    estado e no hash. Nao e um veredito deterministico do modelo.
    """
    return _vinculo_jev_para(
        roteiro, dry_run, continuidade=continuidade, contrato=contrato,
        mapeamento=MAPEAMENTO_NOTA_JEV, incluir_mapeamento=True)


def _nota_jev_valida(nota: object) -> bool:
    return (type(nota) in (int, float) and 0 <= nota <= 10
            and math.isfinite(nota))


def _recibo_jev_forma_aprovada(jev: object) -> bool:
    if not isinstance(jev, dict) or jev.get("aprovado") is not True:
        return False
    nota, corte = jev.get("nota"), jev.get("corte")
    return (_nota_jev_valida(nota) and passa_corte(nota)
            and type(corte) in (int, float) and corte == CORTE_QUALIDADE_ROTEIRO
            and math.isfinite(corte))


def _vinculo_confere(vinculo: object, roteiro: dict, dry_run: bool,
                     continuidade: str, contrato, *,
                     mapeamento: str = MAPEAMENTO_NOTA_JEV,
                     incluir_mapeamento: bool = True) -> bool:
    if not isinstance(vinculo, dict):
        return False
    try:
        esperado = _vinculo_jev_para(
            roteiro, dry_run, continuidade=continuidade, contrato=contrato,
            mapeamento=mapeamento, incluir_mapeamento=incluir_mapeamento)
    except (TypeError, ValueError, RuntimeError, OverflowError):
        return False
    return (vinculo.keys() == esperado.keys()
            and all(type(v) is str for v in vinculo.values())
            and vinculo == esperado)


def recibo_jev_valido(jev: object, roteiro: dict, dry_run: bool = False, *,
                      continuidade: str = "", contrato=None) -> bool:
    """Cache aprovado so vale para o mesmo roteiro, regras, design e contexto.

    Origem dry-run nao vale com dry_run falso. Recibo reprovado nao passa aqui.
    O vinculo carrega o mapeamento da nota: recibo de mapeamento anterior nao
    confere e exige novo julgamento (`recibo_jev_obsoleto`).
    """
    if not isinstance(jev, dict) or not _recibo_jev_forma_aprovada(jev):
        return False
    return _vinculo_confere(jev.get("vinculo"), roteiro, dry_run, continuidade, contrato)


def recibo_jev_obsoleto(jev: object, roteiro: dict, dry_run: bool = False, *,
                        continuidade: str = "", contrato=None) -> bool:
    """True so para recibo aprovado que o mapeamento anterior (v1) aceitaria.

    Valida a forma aprovada e o vinculo exato do mapeamento v1 para este
    roteiro, regras, design e contexto. Vinculo vazio, mapeamento desconhecido
    ou hash divergente sao invalidos (nao obsoletos) e continuam recusando sem
    chamar o Jev.
    """
    if not isinstance(jev, dict) or not _recibo_jev_forma_aprovada(jev):
        return False
    return _vinculo_confere(
        jev.get("vinculo"), roteiro, dry_run, continuidade, contrato,
        mapeamento=MAPEAMENTO_NOTA_JEV_ANTERIOR, incluir_mapeamento=False)


def _como_float(valor):
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    if isinstance(valor, str):
        try:
            return float(valor.strip().replace(",", "."))
        except ValueError:
            return None
    return None


def _topo_escala(resposta: dict, niveis: int) -> float | None:
    legend = resposta.get("legend")
    indices = []
    if isinstance(legend, dict):
        for chave in legend:
            numero = _como_float(chave)
            if numero is not None:
                indices.append(numero)
    if indices:
        return max(indices)
    criterios = resposta.get("criteria")
    if isinstance(criterios, list) and len(criterios) >= 2:
        return float(len(criterios) - 1)
    if str(resposta.get("type") or "").lower() == "score" and niveis >= 2:
        return float(niveis - 1)
    return None


def _escala_nota(resposta: dict, niveis: int) -> tuple[str, float | None]:
    tipo = str(resposta.get("type") or "").lower()
    if not tipo and resposta.get("noul") is not None and resposta.get("score") is None:
        tipo = "noul"
    topo = _topo_escala(resposta, niveis) if tipo != "noul" else None
    return tipo, topo


def _motivo_curto(resposta: dict, numero: float, topo: float | None) -> str:
    legend = resposta.get("legend") if isinstance(resposta.get("legend"), dict) else {}
    criterios = resposta.get("criteria") if isinstance(resposta.get("criteria"), list) else []
    texto = ""
    if topo is not None and topo >= 0:
        idx = int(round(min(max(numero, 0.0), topo)))
        texto = str(legend.get(str(idx)) or legend.get(idx) or "")
        if not texto and 0 <= idx < len(criterios):
            texto = str(criterios[idx])
    return re.sub(r"\s+", " ", texto).strip()[:160]


def _projetar_nota(numero: float, topo: float | None, tipo: str) -> float:
    """Score 0..topo vira 0..10. Noul ou numero em [0, 1] vezes 10. Resto clamp."""
    if not math.isfinite(numero):
        raise RuntimeError("nota Jev invalida: numero nao finito")
    if tipo == "noul" or (tipo != "score" and topo is None and 0.0 <= numero <= 1.0):
        nota = numero * 10.0
    elif topo is not None and topo > 0 and tipo != "noul":
        nota = numero / topo * 10.0
    elif 0.0 <= numero <= 10.0:
        nota = numero
    elif numero <= 100.0:
        nota = numero / 10.0
    else:
        nota = 10.0
    return min(max(nota, 0.0), 10.0)


def mapear_nota_0_a_10(resposta, niveis: int = 10) -> tuple[float, str]:
    """Qualquer formato devolvido pelo Jev vira nota 0-10 e um motivo curto.

    Sem numero utilizavel a nota e 0 (nao passa no corte). Nao inventa aprovacao.
    """
    if isinstance(resposta, dict) and isinstance(resposta.get("answers"), dict):
        resposta = resposta["answers"]
    if isinstance(resposta, dict) and "qualidade" in resposta and not any(
            chave in resposta for chave in ("score", "noul", "nota")):
        resposta = resposta["qualidade"]
    if not isinstance(resposta, dict):
        numero = _como_float(resposta)
        if numero is None:
            return 0.0, "resposta do Jev sem nota numerica"
        return _projetar_nota(numero, None, ""), "nota informada pelo Jev"
    numero = None
    for chave in ("score", "nota", "noul", "value", "rating"):
        numero = _como_float(resposta.get(chave))
        if numero is not None:
            break
    if numero is None:
        for valor in resposta.values():
            if isinstance(valor, dict):
                nota, motivo = mapear_nota_0_a_10(valor, niveis=niveis)
                if motivo != "resposta do Jev sem nota numerica":
                    return nota, motivo
        choice = resposta.get("choice")
        if isinstance(choice, str) and choice.strip():
            return 0.0, re.sub(r"\s+", " ", choice).strip()[:160]
        return 0.0, "resposta do Jev sem nota numerica"
    tipo, topo = _escala_nota(resposta, niveis)
    nota = _projetar_nota(numero, topo, tipo)
    motivo = _motivo_curto(resposta, numero, topo)
    if not motivo:
        choice = resposta.get("choice")
        motivo = choice.strip() if isinstance(choice, str) else ""
    if not motivo:
        motivo = "nota informada pelo Jev"
    return nota, motivo


def julgar_roteiro(roteiro, dry_run: bool = False, *,
                   continuidade: str = "") -> tuple[float, str]:
    """Julga o roteiro pronto com state estruturado EN. Sem chave nao passa.

    Aceita o dict do roteiro, um state ja montado, ou string (legado).
    So dry_run explicito simula sem rede; DRAMAMUSE_EN_DRY nao ativa simulacao.
    """
    if jev_offline(dry_run):
        return 9.0, "dry-run: Jev skipped"
    if not os.getenv("TYPESAFE_API_KEY"):
        raise RuntimeError(
            "TYPESAFE_API_KEY ausente: roteiro sem julgamento do Jev, episodio parado")
    _ct, _design, estado = _pacote_jev(roteiro, continuidade)
    falas = estado.get("scenes") or []
    if not falas and not str(estado.get("hook") or "").strip():
        raise RuntimeError("roteiro vazio: Jev nao julgou, episodio parado")
    e1 = roteiro_e1(roteiro, _ct)
    try:
        respostas = consultar_jev(estado, _perguntas_qualidade_roteiro(e1))
        if not isinstance(respostas, dict) or "qualidade" not in respostas:
            raise ValueError("campo qualidade ausente")
        qualidade = respostas["qualidade"]
        niveis_qualidade = len(CRITERIOS_QUALIDADE_ROTEIRO)
        topo_qualidade = niveis_qualidade - 1
        if not isinstance(qualidade, dict):
            raise ValueError("qualidade sem nota")
        tipo, topo = _escala_nota(qualidade, niveis_qualidade)
        if tipo != "score" or topo != topo_qualidade:
            raise ValueError(f"qualidade exige score na escala 0-{topo_qualidade}")
        numero = _como_float(qualidade.get("score"))
        if numero is None or not math.isfinite(numero) or not 0 <= numero <= topo_qualidade:
            raise ValueError("qualidade fora da escala")
        nota, motivo = mapear_nota_0_a_10(qualidade, niveis=niveis_qualidade)
        if _ct.nome in ("en_folclore", "en_modelado"):
            gancho = respostas.get("gancho")
            if not isinstance(gancho, dict):
                raise ValueError("gancho sem nota")
            tipo_gancho, topo_gancho = _escala_nota(gancho, 10)
            if tipo_gancho != "score" or topo_gancho != 9:
                raise ValueError("gancho exige score na escala 0-9")
            valor_gancho = _como_float(gancho.get("score"))
            if valor_gancho is None or not math.isfinite(valor_gancho) or not 0 <= valor_gancho <= 9:
                raise ValueError("gancho fora da escala")
            nota_gancho = _projetar_nota(valor_gancho, topo_gancho, tipo_gancho)
            if not passa_corte(nota_gancho):
                qualidade_reprovou = not passa_corte(nota)
                nota = min(nota, nota_gancho)
                detalhe_gancho = _motivo_curto(gancho, valor_gancho, 9)
                motivo_gancho = (
                    f"hook {nota_julgada(nota_gancho):.1f}/10 ({detalhe_gancho})"
                    if detalhe_gancho
                    else f"hook {nota_julgada(nota_gancho):.1f}/10"
                )
                motivo = (
                    f"{motivo}; {motivo_gancho}"
                    if qualidade_reprovou and motivo
                    else motivo_gancho
                )
        if e1:
            reconstrucao = respostas.get("reconstrucao_causal")
            if not isinstance(reconstrucao, dict):
                raise ValueError("reconstrucao_causal sem nota")
            tipo_rec, topo_rec = _escala_nota(reconstrucao, 10)
            if tipo_rec != "score" or topo_rec != 9:
                raise ValueError("reconstrucao_causal exige score na escala 0-9")
            valor_rec = _como_float(reconstrucao.get("score"))
            if valor_rec is None or not math.isfinite(valor_rec) or not 0 <= valor_rec <= 9:
                raise ValueError("reconstrucao_causal fora da escala")
            nota_rec = _projetar_nota(valor_rec, topo_rec, tipo_rec)
            if not passa_corte(nota_rec):
                reprovou_antes = not passa_corte(nota)
                nota = min(nota, nota_rec)
                detalhe_rec = _motivo_curto(reconstrucao, valor_rec, 9)
                if not detalhe_rec:
                    indice_rec = int(round(min(max(valor_rec, 0.0), 9.0)))
                    detalhe_rec = CRITERIOS_RECONSTRUCAO_CAUSAL_E1[indice_rec]
                motivo_rec = (
                    f"causal reconstruction {nota_julgada(nota_rec):.1f}/10 "
                    f"({detalhe_rec}): threat, rule, turn and price must each "
                    "be reconstructable from specific spoken lines, without "
                    "prior legend knowledge"
                )
                motivo = (
                    f"{motivo}; {motivo_rec}"
                    if reprovou_antes and motivo
                    else motivo_rec
                )
        extras = []
        for campo in ("publish_ready", "needs_rewrite"):
            if campo not in respostas:
                continue
            resposta = respostas[campo]
            valor = _como_float(resposta.get("noul")) if isinstance(resposta, dict) else None
            if valor is None or not math.isfinite(valor) or not 0 <= valor <= 1:
                raise ValueError(f"{campo} sem probabilidade valida")
            if valor:
                extras.append(f"{campo}={valor:.2f}")
    except (ValueError, TypeError, AttributeError, OverflowError) as e:
        raise RuntimeError("resposta Jev invalida: roteiro sem julgamento utilizavel, episodio parado") from e
    if extras:
        motivo = f"{motivo} ({', '.join(extras)})"
    return nota, motivo

