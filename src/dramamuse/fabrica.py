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
- E16 esta `congelado_decidir`: o Jarvis marcou decidir; nao se inventa roteiro
  por cima de uma decisao aberta.
- Qualquer id com classe `no_ar` ou `agendado` tambem e recusado.
- Reescrita limitada: 3 tentativas por episodio (2 reescritas locais, sem rede);
  na 3a falha o episodio NAO avanca, o alerta `alerta_slack` e gravado e o
  relatorio sai com `ok: false`. Falha nao e engolida.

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
CONGELADO_DECIDIR = ("s01e16",)
CLASSES_TERMINAIS = ("no_ar", "agendado")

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
                  pasta_temporada: str | None = None) -> dict:
    """Escreve e julga o lote `de`..`ate`; devolve relatorio com cada roteiro.

    Cada episodio tem ate 3 tentativas (2 reescritas locais). Na 3a falha o
    episodio nao entra no lote, um alerta Slack dry-run e gravado e o relatorio
    sai com `ok: false`: a falha nao e engolida.
    """
    plano_dados = plano if isinstance(plano, dict) else juizes.carregar_plano(plano)
    indice = juizes._indice_plano(plano_dados)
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
        if not ok_episodio:
            alvo = diretorio_alertas if diretorio_alertas is not None else os.getcwd()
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
            "problemas": list(problemas),
            "notas": episodio["notas"] if episodio else [],
            "colunas": _colunas(episodio, ligacao, originalidade_lote)
                       if episodio and ligacao and originalidade_lote
                       else {"ok": False},
            "roteiro": roteiro,
        })

    arco = (juizes.RevisorLocal().revisar(aceitos, plano_dados) if aceitos else {
        "ok": False, "resumo": "nenhum episodio aprovado no lote",
        "revisor": "local", "notas": [], "problemas": ["lote vazio"]})
    originalidade_final = originalidade.checar_lote(aceitos)
    desfecho = juizes.desfecho_repetido(aceitos)
    esqueleto = juizes.esqueleto_repetido(aceitos)
    ok = (all(r["ok"] for r in resultados) and arco["ok"]
          and originalidade_final["ok"] and desfecho["ok"] and esqueleto["ok"])
    return {
        "ok": bool(ok),
        "revisor": "local",
        "dry_run": bool(dry_run),
        "de": int(de), "ate": int(ate),
        "continuidade_e16": origem,
        "continuidade_detalhe": detalhe,
        "episodios": resultados,
        "arco": arco,
        "originalidade": originalidade_final,
        "desfecho": desfecho,
        "esqueleto": esqueleto,
        "alertas": alertas,
        "publicou": False,
        "chamou_imagem": False,
        "chamou_llm": False,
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
    `publicacao.json`. Recusa E11-E15, E16 (decidir) e classe no_ar/agendado.
    Sem `episodio_id`, escolhe o menor n>=17 cuja secao `## Roteiro dos gates`
    esteja completa, pulando o E16.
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
