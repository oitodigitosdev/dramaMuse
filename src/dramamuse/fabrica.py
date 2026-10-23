"""Fabrica de roteiro da temporada: o roteiro e o PASSO 1, antes de qualquer render.

A temporada inteira (o tamanho vem do plano; The Night Road Tapes S01 = 30) e
escrita e aprovada pelos gates deterministas (`juizes`, `originalidade`) ANTES de
qualquer TTS, imagem ou render. O roteiro aprovado mora na pasta da temporada do
segundo cerebro (biblia, canon, status e roteiro no mesmo lugar;
`DRAMAMUSE_TEMPORADA`, padrao em `temporada.CAMINHO_PADRAO`), na secao
`## Roteiro dos gates` — titulo que `temporada.roteiro_aprovado` IGNORA de
proposito, para o roteiro dos gates nunca virar "aprovado pelo Jarvis".

O job das 18:00 (`scripts/dramamuse-job-1800-en.sh`, nao instalado) so BUSCA esse
roteiro ja aprovado e gera plano de imagens + capa local: `buscar_e_planejar`.
Sem LLM de rede nesse passo.

Regras duras desta fabrica:
- E11-E15 estao no ar: conjunto congelado. Nao escreve, nao regera, nao republica.
- E16 esta liberado: a fabrica escreve quando o lote pede `de=16`. O lote padrao
  e `buscar_e_planejar` continuam a partir do E17 (`PRIMEIRO_N`), entao o E16 so
  entra com o numero explicito.
- Qualquer id com classe `no_ar` ou `agendado` tambem e recusado.
- Reescrita limitada: 3 tentativas por episodio (2 reescritas locais, sem rede);
  na 3a falha o episodio NAO avanca, o alerta `alerta_slack` e gravado e o
  relatorio sai com `ok: false`. Falha nao e engolida.
- Juizes LLM (`juizes_llm`) sao OPT-IN: so rodam com `com_juizes_llm=True` ou
  `DRAMAMUSE_JUIZES_LLM=1/true/sim/yes`. Depois dos gates deterministicos, cada
  episodio tem no maximo 2 reescritas guiadas e, no fim do lote, o arco e
  julgado; falha vira alerta (dry-run), nunca publicacao.

O roteiro e AUTORADO episodio por episodio (`fabrica_roteiros.py`), nao gerado
por molde: prosa EN unica, 1a pessoa do caminhoneiro da serie, 6-7 cenas,
106-157 palavras faladas e 2 descricoes de imagem por cena. Nao ha chamada de
modelo nesta versao e `_corrigir` nao recria template: se o texto autorado nao
passa, o episodio reprova e o alerta e gravado.
"""
from __future__ import annotations

import json
import os
import re

from . import alerta_slack, capa, juizes, originalidade, seriado, temporada

PRIMEIRO_N = 17
CONGELADOS = tuple(f"s01e{n:02d}" for n in range(11, 16))
# Vazio de proposito: o E16 saiu do "decidir" e a fabrica o escreve com `de=16`.
CONGELADO_DECIDIR = ()
CLASSES_TERMINAIS = ("no_ar", "agendado")

# Juizes LLM: no maximo 2 reescritas guiadas e 3 julgamentos por episodio.
MAX_REESCRITAS_LLM = 2
VARIAVEL_JUIZES_LLM = "DRAMAMUSE_JUIZES_LLM"
VARIAVEL_MENCAO_SLACK = "DRAMAMUSE_SLACK_MENTION"
VALORES_LIGADOS = ("1", "true", "sim", "yes")

# Semente documentada do anterior de E17 (plano S01.json, E16: rule_list com
# pegadas viradas / nó de cipó). Usada quando o cerebro nao rende um gancho com
# tokens suficientes para a coesao medida (`seriado.checar_coesao` exige 2).
SEMENTE_E16 = "If the footprints face you, tie the vine and do not look for its end."

TITULO_SECAO = "Roteiro dos gates"


class RecusaFabrica(RuntimeError):
    """A fabrica nao escreve/busca este episodio. Nao e falha de rede."""


def _normalizar(texto: str) -> str:
    return juizes._normalizar(texto)


def id_de(numero: int) -> str:
    return f"s01e{int(numero):02d}"


def numero_de(episodio_id: str) -> int:
    m = re.search(r"e(\d{1,3})\s*$", str(episodio_id or ""), re.I)
    if not m:
        raise RecusaFabrica(f"id de episodio ilegivel: {episodio_id!r}")
    return int(m.group(1))


# --- secao de roteiro dos gates ----------------------------------------------

def _secao(texto: str, alvo: str) -> str | None:
    """Corpo da secao `## alvo` (ate o proximo titulo de nivel 1 ou 2, fora de cerca)."""
    quer = _normalizar(alvo)
    dentro = False
    corpo: list[str] = []
    cerca = False
    for linha in str(texto or "").splitlines():
        if linha.lstrip().startswith("```"):
            cerca = not cerca
        m = None if cerca else re.match(r"^(#{1,2})\s+(.*)$", linha)
        if m:
            if dentro:
                break
            if _normalizar(m.group(2)).strip() == quer:
                dentro = True
            continue
        if dentro:
            corpo.append(linha)
    if not dentro:
        return None
    return "\n".join(corpo).strip("\n")


def _primeira_cerca(corpo: str, lingua: str = "") -> str | None:
    m = re.search(r"^```" + lingua + r"[^\n]*\n(.*?)^```", corpo, re.M | re.S)
    return m.group(1).strip() if m else None


def roteiro_dos_gates(texto: str) -> dict | None:
    """Roteiro aprovado pelos gates na secao `## Roteiro dos gates`, ou None.

    A secao nao comeca com "roteiro en": `temporada.roteiro_aprovado` a ignora de
    proposito, entao o roteiro dos gates nunca e confundido com aprovacao do
    Jarvis. O bloco JSON e o roteiro completo; as cercas `### Cena N` sao leitura
    humana. Secao ausente, JSON ilegivel ou cenas vazias devolvem None.
    """
    corpo = _secao(texto, TITULO_SECAO)
    if not corpo:
        return None
    bloco = _primeira_cerca(corpo, "json")
    if not bloco:
        return None
    try:
        dado = json.loads(bloco)
    except ValueError:
        return None
    if not isinstance(dado, dict):
        return None
    cenas = dado.get("cenas")
    if not (isinstance(cenas, list) and cenas):
        return None
    if not all(isinstance(c, dict) and str(c.get("fala") or "").strip() for c in cenas):
        return None
    return dado


def _secao_markdown(roteiro: dict) -> str:
    """Secao `## Roteiro dos gates`: cercas por cena + JSON completo."""
    linhas = [f"## {TITULO_SECAO}", ""]
    for i, cena in enumerate(roteiro.get("cenas") or [], 1):
        linhas += [f"### Cena {i}", "", "```en", str(cena.get("fala") or "").strip(), "```", ""]
    linhas += ["```json", json.dumps(roteiro, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(linhas)


def anexar_secao_gates(texto: str, roteiro: dict) -> str:
    """Anexa a secao ao arquivo do episodio SEM tocar em nenhuma linha existente.

    A linha `Status:` (e todo o resto) fica byte-identica: so se acrescenta no
    fim. A prova anexa em arquivo de teste, nunca nos arquivos do cerebro.
    """
    base = str(texto or "")
    secao = _secao_markdown(roteiro)
    if not base:
        return secao + "\n"
    if roteiro_dos_gates(base) is not None:
        raise RecusaFabrica("arquivo ja tem secao dos gates; nao duplico roteiro")
    return base.rstrip("\n") + "\n\n" + secao + "\n"


def _faixa_da_secao(texto: str, alvo: str) -> tuple[int, int] | None:
    """(primeira linha do titulo, primeira linha fora da secao) do `## alvo`."""
    quer = _normalizar(alvo)
    linhas = str(texto or "").split("\n")
    inicio: int | None = None
    cerca = False
    for i, linha in enumerate(linhas):
        if linha.lstrip().startswith("```"):
            cerca = not cerca
        m = None if cerca else re.match(r"^(#{1,2})\s+(.*)$", linha)
        if not m:
            continue
        if inicio is None:
            if _normalizar(m.group(2)).strip() == quer:
                inicio = i
            continue
        return inicio, i
    return None if inicio is None else (inicio, len(linhas))


def substituir_secao_gates(texto: str, roteiro: dict) -> str:
    """Troca SO o corpo da secao `## Roteiro dos gates`; o resto fica identico.

    Sem secao no arquivo, anexa (mesma forma de `anexar_secao_gates`). A linha
    `Status:` e o texto do episodio nao sao tocados aqui: quem marca o status e
    `temporada.marcar_proximo`.
    """
    base = str(texto or "")
    faixa = _faixa_da_secao(base, TITULO_SECAO)
    if faixa is None:
        return anexar_secao_gates(base, roteiro)
    inicio, fim = faixa
    linhas = base.split("\n")
    corpo = _secao_markdown(roteiro).split("\n")[1:]  # sem o proprio titulo
    novo = linhas[: inicio + 1] + corpo
    if fim < len(linhas):
        if novo and novo[-1].strip():
            novo.append("")
        novo += linhas[fim:]
    texto_novo = "\n".join(novo)
    # `_faixa_da_secao` corta em "\n" (nao em splitlines): com a secao no fim do
    # arquivo, reponho a cauda original para o resultado nao perder newline.
    if fim >= len(linhas):
        cauda = base[len(base.rstrip("\n")):]
        texto_novo = texto_novo.rstrip("\n") + (cauda or "\n")
    elif base.endswith("\n") and not texto_novo.endswith("\n"):
        texto_novo += "\n"
    return texto_novo


# --- escritor autorado ------------------------------------------------------
#
# O roteiro e AUTORADO por episodio em `fabrica_roteiros.py`: prosa unica, fiel
# a premissa do plano, sem molde de frases. Nao ha gerador de sentenca aqui; a
# funcao so empacota o episodio autorado com a ficha do plano e deriva o
# `gancho_proximo` da ultima frase falada.


def _escrever_episodio(numero: int, ficha: dict, tentativa: int = 1) -> dict:
    """Episodio autorado (deterministico). `tentativa` nao muda o texto.

    O texto autoral ja passa nos gates na 1a tentativa; a reescrita so entra se
    um gate reprovar (ver `_corrigir`), e nunca recria molde de frases.
    """
    from . import fabrica_roteiros

    return fabrica_roteiros.roteiro(numero, ficha)


def _palavras(roteiro: dict) -> int:
    return len(" ".join(str(c.get("fala") or "") for c in roteiro["cenas"]).split())


def _sentencas(fala: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(fala or "")) if s.strip()]


def _corrigir(roteiro: dict, problemas: list[str]) -> dict:
    """Reescrita local minima sobre o texto autorado, sem rede e sem molde.

    So duas coisas: encurta a 1a frase se ela passar de 10 palavras (nunca troca
    as palavras por marcador) e remove uma frase do meio se a soma passar do teto
    do contrato. As cenas 1 e 7 nao sao tocadas (abertura e gancho). Se nada se
    aplica, o roteiro volta identico e o gate reprova: o texto autorado nao e
    substituido por template.
    """
    from .abertura import MAX_PALAVRAS_FRASE

    texto = " | ".join(problemas)
    cena1 = roteiro["cenas"][0]
    frases = _sentencas(cena1["fala"])
    if frases and "1a frase" in texto and "palavras" in texto:
        palavras = frases[0].split()[:MAX_PALAVRAS_FRASE]
        frases[0] = " ".join(palavras).rstrip(",;:") + "."
        cena1["fala"] = " ".join(frases)
    if "palavras faladas" in texto and _palavras(roteiro) > juizes.PALAVRAS_MAX:
        for indice in (4, 3, 2, 5):
            cena = roteiro["cenas"][indice]
            sentencas = _sentencas(cena["fala"])
            if len(sentencas) > 1:
                cena["fala"] = " ".join(sentencas[:-1])
                break
    return roteiro


# --- gates + lote -------------------------------------------------------------

def _gates(roteiro: dict, ficha: dict, anterior_roteiro: dict | None,
           anterior_texto: str, aceitos: list[dict]) -> tuple[dict, dict, dict, list[str]]:
    episodio = juizes.julgar_episodio(roteiro, anterior_texto, ficha)
    ligacao = juizes.julgar_ligacao(anterior_roteiro, roteiro)
    originalidade_lote = originalidade.checar_lote(aceitos + [roteiro])
    desfecho = juizes.desfecho_repetido(aceitos + [roteiro])
    esqueleto = juizes.esqueleto_repetido(aceitos + [roteiro])
    episodio["notas"].extend(desfecho["notas"] + esqueleto["notas"])
    problemas = (episodio["problemas"] + ligacao["problemas"]
                 + originalidade_lote["problemas"]
                 + desfecho["problemas"] + esqueleto["problemas"])
    return episodio, ligacao, originalidade_lote, problemas


def _colunas(episodio: dict, ligacao: dict, originalidade_lote: dict) -> dict:
    por = {n["nome"]: bool(n["ok"]) for n in episodio["notas"]}
    return {
        "gancho": por.get("gancho_3s", False),
        "reviravolta": por.get("reviravolta", False),
        "loop": por.get("open_loop", False),
        "ligacao": bool(ligacao["ok"]),
        "originalidade": bool(originalidade_lote["ok"]),
        "desfecho": por.get("desfecho_repetido", False),
        "esqueleto": por.get("esqueleto_repetido", False),
        "ok": bool(episodio["ok"] and ligacao["ok"] and originalidade_lote["ok"]),
    }


def _juizes_llm_ligados(flag: bool | None) -> bool:
    """Juizes LLM ligados? Argumento explicito manda; senao, so por env.

    Default efetivo False quando a env nao existe: a suite e a fabrica offline
    nunca chamam modelo por acidente.
    """
    if flag is not None:
        return bool(flag)
    return os.environ.get(VARIAVEL_JUIZES_LLM, "").strip().lower() in VALORES_LIGADOS


def _mencao_slack() -> str:
    """Mencao do alerta: env normalizada (`<@U999>`/`@U999` -> `U999`)."""
    bruto = os.environ.get(VARIAVEL_MENCAO_SLACK, "").strip()
    if not bruto:
        return alerta_slack.MENCAO
    limpo = bruto[2:] if bruto.startswith("<@") else bruto
    limpo = limpo.rstrip(">").lstrip("@").strip()
    return limpo or alerta_slack.MENCAO


def _aplicar_juizes_llm(roteiro: dict, ficha: dict,
                        anterior_roteiro: dict | None, anterior_texto: str,
                        aceitos: list[dict], completar=None) -> dict:
    """Julga o episodio ja aprovado nos gates e reescreve no maximo 2 vezes.

    Separado do loop de `_escrever_episodio` de proposito: aquele sempre devolve
    o texto autorado, entao a reescrita guiada so acontece aqui, depois que o
    deterministico passou. Cada reescrita roda os gates de novo; se eles
    reprovarem, o loop para (sem reescrita extra). Devolve o roteiro (com
    `aprovado_pelos_gates` quando passa), ok, problemas e a contagem de chamadas.
    """
    from . import juizes_llm

    anterior = anterior_roteiro if isinstance(anterior_roteiro, dict) else None
    escolhas = juizes_llm.checar_escolhas_criativas(roteiro, anterior)
    if not escolhas["ok"]:
        return {"roteiro": roteiro, "ok": False,
                "problemas": escolhas["problemas"], "reescritas": 0,
                "julgamentos": 0, "chamou_llm": False}

    atual = roteiro
    reescritas = 0
    julgamentos = 0
    problemas = list(escolhas["problemas"])
    while True:
        julgamentos += 1
        julgado = juizes_llm.julgar_episodio(
            atual, anterior_texto, anteriores=aceitos[-5:] or None,
            completar=completar)
        problemas = list(julgado["problemas"])
        if julgado["ok"]:
            atual["aprovado_pelos_gates"] = True
            return {"roteiro": atual, "ok": True, "problemas": [],
                    "reescritas": reescritas, "julgamentos": julgamentos,
                    "chamou_llm": True}
        if reescritas >= MAX_REESCRITAS_LLM:
            break
        reescritas += 1
        atual = juizes_llm.reescrever_guiado(atual, problemas,
                                             completar=completar)
        _, _, _, novos = _gates(atual, ficha, anterior_roteiro, anterior_texto,
                                aceitos)
        if novos:
            problemas = [f"reescrita {reescritas} reprovada nos gates "
                         f"deterministicos: " + "; ".join(novos)]
            break
    return {"roteiro": atual, "ok": False, "problemas": problemas,
            "reescritas": reescritas, "julgamentos": julgamentos,
            "chamou_llm": True}


def _motivo_recusa(episodio_id: str, classes: dict[str, str] | None = None) -> str | None:
    """Motivo para a fabrica NAO tocar no episodio, ou None."""
    if episodio_id in CONGELADOS:
        return (f"{episodio_id} esta congelado (E11-E15 no ar): a fabrica nao "
                "escreve, nao regera e nao republica")
    if episodio_id in CONGELADO_DECIDIR:
        return (f"{episodio_id} esta congelado_decidir: o Jarvis marcou decidir; "
                "a fabrica nao inventa roteiro por cima dessa decisao")
    classe = (classes or {}).get(episodio_id)
    if classe in CLASSES_TERMINAIS:
        return f"{episodio_id} esta {classe}: nao gera, nao regera e nao publica de novo"
    return None


def _semente_do_anterior(pasta_temporada: str | None = None) -> tuple[str, str, str]:
    """(texto, origem, detalhe): gancho final do E16 no cerebro, so leitura.

    Sem gancho utilizavel (>=2 tokens distintivos, o piso de `seriado.checar_coesao`)
    cai na semente documentada do plano. Nada e escrito na pasta do cerebro.
    """
    pasta = pasta_temporada or temporada.pasta_temporada()
    detalhes: list[str] = []
    for nome in ("s01e16.md", "canon.md"):
        caminho = os.path.join(pasta, nome)
        try:
            with open(caminho, encoding="utf-8") as f:
                texto = f.read()
        except OSError as exc:
            detalhes.append(f"{nome}: {type(exc).__name__}")
            continue
        gancho = temporada.gancho_final(texto, 16)
        tokens = seriado._tokens_distintivos(gancho or "")
        if gancho and len(tokens) >= 2:
            return gancho, "cerebro", f"{nome}: {gancho!r}"
        detalhes.append(
            f"{nome}: gancho com {len(tokens)} token(s) distintivo(s)"
            + (f" ({gancho!r})" if gancho else ""))
    return SEMENTE_E16, "semente_do_plano", "; ".join(detalhes) or "cerebro ausente"


def escrever_lote(plano=None, de: int = PRIMEIRO_N, ate: int = 30,
                  dry_run: bool = True, semente_anterior: str | None = None,
                  diretorio_alertas: str | None = None,
                  pasta_temporada: str | None = None,
                  com_juizes_llm: bool | None = None) -> dict:
    """Escreve e julga o lote `de`..`ate`; devolve relatorio com cada roteiro.

    Cada episodio tem ate 3 tentativas (2 reescritas locais). Na 3a falha o
    episodio nao entra no lote, um alerta Slack dry-run e gravado e o relatorio
    sai com `ok: false`: a falha nao e engolida.

    Com juizes LLM ligados (`com_juizes_llm=True` ou env `DRAMAMUSE_JUIZES_LLM`),
    o episodio que passou nos gates deterministicos ainda passa pelos juizes de
    `juizes_llm` (2 reescritas guiadas no maximo) e o lote fecha com o juiz de
    arco. Desligado, o comportamento e o antigo e nenhum modelo e chamado.
    """
    plano_dados = plano if isinstance(plano, dict) else juizes.carregar_plano(plano)
    indice = juizes._indice_plano(plano_dados)
    ligado = _juizes_llm_ligados(com_juizes_llm)
    chamou_llm = False
    if semente_anterior:
        texto_anterior, origem, detalhe = semente_anterior, "semente_do_plano", "semente explicita"
    else:
        texto_anterior, origem, detalhe = _semente_do_anterior(pasta_temporada)

    alertas: list[str] = []
    resultados: list[dict] = []
    aceitos: list[dict] = []
    anterior_roteiro: dict | None = None

    for numero in range(int(de), int(ate) + 1):
        episodio_id = id_de(numero)
        motivo = _motivo_recusa(episodio_id)
        if motivo:
            resultados.append({"id": episodio_id, "n": numero, "ok": False,
                               "pulado": motivo, "tentativas": 0,
                               "problemas": [motivo], "notas": [],
                               "colunas": {}, "roteiro": None})
            continue
        ficha = indice.get(numero)
        if ficha is None:
            sem_ficha = [f"{episodio_id}: sem ficha no plano da temporada"]
            resultados.append({"id": episodio_id, "n": numero, "ok": False,
                               "tentativas": 0, "problemas": sem_ficha,
                               "notas": [], "colunas": {"ok": False}, "roteiro": None})
            continue

        roteiro: dict = {}
        problemas: list[str] = []
        episodio: dict | None = None
        ligacao: dict | None = None
        originalidade_lote: dict | None = None
        for tentativa in range(1, 4):
            roteiro = _escrever_episodio(numero, ficha, tentativa)
            if tentativa > 1:
                roteiro = _corrigir(roteiro, problemas)
            episodio, ligacao, originalidade_lote, problemas = _gates(
                roteiro, ficha, anterior_roteiro, texto_anterior, aceitos)
            if not problemas:
                break
        ok_episodio = not problemas
        falha_llm = False
        reescritas_llm = 0
        julgamentos_llm = 0
        if ok_episodio and ligado:
            juizo = _aplicar_juizes_llm(roteiro, ficha, anterior_roteiro,
                                        texto_anterior, aceitos)
            chamou_llm = chamou_llm or juizo["chamou_llm"]
            reescritas_llm = juizo["reescritas"]
            julgamentos_llm = juizo["julgamentos"]
            if juizo["ok"]:
                roteiro = juizo["roteiro"]
            else:
                ok_episodio = False
                falha_llm = True
                problemas = juizo["problemas"]
        if not ok_episodio:
            alvo = diretorio_alertas if diretorio_alertas is not None else os.getcwd()
            if falha_llm:
                alertas.append(alerta_slack.registrar(
                    episodio_id,
                    f"{episodio_id} reprovou nos juizes LLM apos "
                    f"{reescritas_llm} reescritas: "
                    + "; ".join(problemas)[:1500],
                    dry_run=dry_run, diretorio=alvo, mencao=_mencao_slack()))
            else:
                alertas.append(alerta_slack.registrar(
                    episodio_id,
                    f"{episodio_id} reprovou nos gates em 3 tentativas: "
                    + "; ".join(problemas)[:1500],
                    dry_run=dry_run, diretorio=alvo))
        else:
            aceitos.append(roteiro)
            anterior_roteiro = roteiro
            texto_anterior = juizes._narracao(roteiro)
        resultados.append({
            "id": episodio_id, "n": numero, "ok": ok_episodio,
            "tentativas": tentativa,
            "reescritas_llm": reescritas_llm,
            "julgamentos_llm": julgamentos_llm,
            "problemas": list(problemas),
            "notas": episodio["notas"] if episodio else [],
            "colunas": _colunas(episodio, ligacao, originalidade_lote)
                       if episodio and ligacao and originalidade_lote
                       else {"ok": False},
            "roteiro": roteiro,
        })

    arco_llm: dict | None = None
    falha_arco_llm = False
    if ligado and aceitos:
        from . import juizes_llm

        arco_llm = juizes_llm.julgar_arco(
            aceitos, canon=str(plano_dados.get("arco") or ""))
        chamou_llm = True
        if not arco_llm["ok"]:
            falha_arco_llm = True
            alvo = diretorio_alertas if diretorio_alertas is not None else os.getcwd()
            alertas.append(alerta_slack.registrar(
                "s01-arco",
                "s01-arco reprovou nos juizes LLM: "
                + "; ".join(arco_llm["problemas"])[:1500],
                dry_run=dry_run, diretorio=alvo, mencao=_mencao_slack()))

    arco = (juizes.RevisorLocal().revisar(aceitos, plano_dados) if aceitos else {
        "ok": False, "resumo": "nenhum episodio aprovado no lote",
        "revisor": "local", "notas": [], "problemas": ["lote vazio"]})
    originalidade_final = originalidade.checar_lote(aceitos)
    desfecho = juizes.desfecho_repetido(aceitos)
    esqueleto = juizes.esqueleto_repetido(aceitos)
    ok = (all(r["ok"] for r in resultados) and arco["ok"]
          and originalidade_final["ok"] and desfecho["ok"] and esqueleto["ok"]
          and not falha_arco_llm)
    return {
        "ok": bool(ok),
        "revisor": "local",
        "dry_run": bool(dry_run),
        "de": int(de), "ate": int(ate),
        "continuidade_e16": origem,
        "continuidade_detalhe": detalhe,
        "episodios": resultados,
        "arco": arco,
        "arco_llm": arco_llm,
        "originalidade": originalidade_final,
        "desfecho": desfecho,
        "esqueleto": esqueleto,
        "alertas": alertas,
        "publicou": False,
        "chamou_imagem": False,
        "chamou_llm": bool(chamou_llm),
    }


# --- job das 18:00: buscar o roteiro aprovado e planejar ----------------------

_DESTINOS_PROIBIDOS = ("/projetos", "/root/dramaMuse")


def _classes_da_temporada(pasta: str) -> dict[str, str]:
    try:
        return {e.id: e.classe for e in temporada.ler_temporada(pasta)}
    except temporada.Recusa as exc:
        raise RecusaFabrica(str(exc)) from exc


def _checar_destino(destino: str) -> None:
    alvo = os.path.abspath(destino)
    for proibido in _DESTINOS_PROIBIDOS:
        if alvo == proibido or alvo.startswith(proibido + os.sep):
            raise RecusaFabrica(
                f"destino {destino} esta na arvore de producao ({proibido}); "
                "a fabrica escreve so no diretorio de trabalho/prova")


def buscar_e_planejar(pasta_temporada: str, destino: str,
                      episodio_id: str | None = None) -> dict:
    """Le o roteiro ja aprovado pelos gates e gera plano de imagens + capa local.

    Nao chama LLM, gerador de imagem, Cloudinary nem Buffer; nao cria
    `publicacao.json`. Recusa E11-E15 (no ar) e classe no_ar/agendado. Sem
    `episodio_id`, escolhe o menor n>=17 (`PRIMEIRO_N`), entao o E16 so entra
    quando pedido pelo id.
    """
    _checar_destino(destino)
    classes = _classes_da_temporada(pasta_temporada)
    episodios = temporada.ler_temporada(pasta_temporada)
    por_id = {e.id: e for e in episodios}

    if episodio_id:
        alvo = por_id.get(episodio_id)
        motivo = _motivo_recusa(episodio_id, classes)
        if motivo:
            raise RecusaFabrica(motivo)
        if alvo is None:
            raise RecusaFabrica(f"{episodio_id} nao esta na pasta da temporada")
        roteiro = roteiro_dos_gates(alvo.texto)
        if roteiro is None:
            raise RecusaFabrica(
                f"{episodio_id} sem secao `## {TITULO_SECAO}` completa")
    else:
        roteiro = None
        alvo = None
        for episodio in sorted(episodios, key=lambda e: e.numero):
            if episodio.numero < PRIMEIRO_N:
                continue
            if _motivo_recusa(episodio.id, classes):
                continue
            candidato = roteiro_dos_gates(episodio.texto)
            if candidato is None:
                continue
            roteiro, alvo = candidato, episodio
            break
        if roteiro is None or alvo is None:
            raise RecusaFabrica(
                "nenhum episodio >=E17 com `## Roteiro dos gates` aprovado na "
                f"pasta {pasta_temporada}")

    numero = int(roteiro.get("episodio") or numero_de(alvo.id))
    if numero != alvo.numero:
        raise RecusaFabrica(
            f"{alvo.id}: roteiro dos gates e do E{numero}; nao misturo episodio")
    os.makedirs(destino, exist_ok=True)

    dados = dict(roteiro)
    dados.update({"fonte": "roteiro_dos_gates", "aprovado_jarvis": False,
                  "aprovado_pelos_gates": True,
                  "id": alvo.id, "episodio": numero,
                  "fonte_arquivo": os.path.basename(alvo.caminho)})
    dados.setdefault("metadados", {})
    caminho_roteiro = os.path.join(destino, "roteiro.json")
    with open(caminho_roteiro, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

    plano = {"id": alvo.id, "episodio": numero, "fonte": "roteiro_dos_gates",
             "gerador": None, "total_cenas": len(dados.get("cenas") or []),
             "cenas": [{"n": i, "imagens": list(c.get("imagens") or [])}
                       for i, c in enumerate(dados.get("cenas") or [], 1)]}
    caminho_plano = os.path.join(destino, "plano-imagens.json")
    with open(caminho_plano, "w", encoding="utf-8") as f:
        json.dump(plano, f, ensure_ascii=False, indent=2)

    gancho = dados.get("gancho_tela")
    texto_gancho = (str(gancho.get("texto") or "") if isinstance(gancho, dict)
                    else str(gancho or ""))
    caminho_capa = capa.capa_do_gancho(
        os.path.join(destino, "capa.jpg"),
        texto_gancho or str(dados.get("titulo") or "THE NIGHT ROAD TAPES"),
        temporada=int(dados.get("temporada") or 1), episodio=numero)

    return {"ok": True, "id": alvo.id, "n": numero, "destino": destino,
            "roteiro": caminho_roteiro, "plano_imagens": caminho_plano,
            "capa": caminho_capa, "publicou": False, "chamou_imagem": False,
            "chamou_llm": False}
