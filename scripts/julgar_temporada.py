#!/usr/bin/env python3
"""Julga a temporada E16-E30 (deterministico + LLM + ligacao) e grava a tabela.

Uso (o codigo e o DESTE checkout):

    PYTHONPATH=src .venv/bin/python scripts/julgar_temporada.py \
        --de 16 --ate 30 \
        --saida /root/work/fechamento/notas.md \
        --pasta /root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01 \
        --pasta /root/work/prova-temporada/roteiros \
        --max-regeracoes 2

O que faz, sem publicar e sem chamar MiniMax/Cloudinary/Buffer:

- recusa qualquer intervalo que inclua E11-E15 (exit 2) e so le o
  `s01e15.md` para extrair o gancho final, sem gravar nada na pasta lida;
- carrega cada episodio, nesta ordem e so leitura: JSON (`s01eNN.json` ou
  `roteiros/s01eNN.json`) em alguma `--pasta`, secao `## Roteiro dos gates` do
  `s01eNN.md` e, sem arquivo, `fabrica_roteiros.roteiro(n, ficha do plano)`;
- o E16 nao tem roteiro na pasta: sai da fabrica e e julgado ligado ao gancho
  real do E15 (arquivo no ar) e ao E17 (conferido tambem no sentido E16->E17);
- roda `juizes.julgar_episodio`, `juizes.julgar_ligacao` e
  `juizes_llm.julgar_episodio`; PASS so com os tres ok;
- os que falham sao regerados so eles com `juizes_llm.reescrever_guiado`, no
  maximo `--max-regeracoes` vezes, e rejulgados (deterministico + LLM + ligacao);
  erro de chamada LLM registra so o tipo da excecao e segue para o proximo;
- depois do lote, `juizes.julgar_arco` e `juizes_llm.julgar_arco` sobre o lote
  inteiro (`arco_lote`, nao so os aceitos), com o canon/arco cortado em 4000 chars;
- grava os roteiros regerados em `--roteiros-saida` (padrao
  `/root/work/fechamento/roteiros`), nunca dentro de uma `--pasta` nem da pasta
  da temporada; `aprovado_pelos_gates` so entra no que passou.

Roteiro de arquivo sem `escolhas_criativas` (artefato anterior a esta leva) e
completado com o dict da fabrica APENAS quando o texto falado e os campos do
episodio sao identicos ao autorado: nenhuma fala muda, e a tabela diz que as
escolhas vieram da fabrica. Sem essa identidade, o campo falta e o juiz LLM
reprova (nada e inventado).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from datetime import datetime

from dramamuse import fabrica, fabrica_roteiros, juizes, juizes_llm, temporada

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLANO_PADRAO = os.path.join(RAIZ, "docs", "canal-en", "S01.json")
ROTEIROS_SAIDA_PADRAO = "/root/work/fechamento/roteiros"

CONGELADOS = (11, 12, 13, 14, 15)
MSG_CONGELADOS = "E11-E15 congelados; nao julgo nem regenero"
# Mesmo texto de tests/test_fabrica_temporada.py::GANCHO_E15. So entra se o
# s01e15.md nao abrir (ou nao tiver gancho extraivel).
GANCHO_E15_FALLBACK = ("That was the first tape with no sender. "
                       "Under the gravedigger's voice, something was whistling.")
MAX_CARACTERES_CANON = juizes_llm.MAX_CARACTERES_CANON
MAX_PROBLEMAS_NO_PROMPT = 20
MAX_PROBLEMAS_NA_TABELA = 3
MAX_CHARS_PROBLEMA = 240
CRITERIOS = ("gancho_3s", "reviravolta", "loop_aberto", "autenticidade_youtube")


def id_de(numero: int) -> str:
    return f"s01e{int(numero):02d}"


# --- leitura (nunca escreve nas pastas lidas) ---------------------------------

def _inclui_congelado(de: int, ate: int) -> bool:
    return any(int(de) <= n <= int(ate) for n in CONGELADOS)


def _ler_texto(caminho: str) -> str | None:
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _json_do_arquivo(caminho: str) -> dict | None:
    texto = _ler_texto(caminho)
    if texto is None:
        return None
    try:
        dado = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(dado, dict):
        return None
    cenas = dado.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        return None
    if not all(isinstance(c, dict) and str(c.get("fala") or "").strip()
               for c in cenas):
        return None
    return dado


def _arquivo_do_episodio(n: int, pastas: list[str]) -> tuple[dict | None, str | None, str | None]:
    """(roteiro, caminho, tipo) do primeiro arquivo que render; JSON antes de md."""
    nome_json = f"{id_de(n)}.json"
    for pasta in pastas:
        for relativo in (nome_json, os.path.join("roteiros", nome_json)):
            caminho = os.path.join(pasta, relativo)
            if not os.path.isfile(caminho):
                continue
            dado = _json_do_arquivo(caminho)
            if dado is not None:
                return dado, caminho, "JSON"
    nome_md = f"{id_de(n)}.md"
    for pasta in pastas:
        caminho = os.path.join(pasta, nome_md)
        if not os.path.isfile(caminho):
            continue
        texto = _ler_texto(caminho)
        if texto is None:
            continue
        dado = fabrica.roteiro_dos_gates(texto)
        if dado is not None:
            return dado, caminho, "secao Roteiro dos gates"
    return None, None, None


def _completar_escolhas(roteiro: dict, n: int, ficha: dict) -> bool:
    """Completa `escolhas_criativas` da fabrica so se o texto for o mesmo.

    Artefatos anteriores a esta leva nao declaram as escolhas; quando o roteiro
    carregado e literalmente o autorado (falas e campos do episodio iguais), o
    dict da fabrica descreve aquele texto e pode ser usado. Nenhuma fala muda.
    """
    atual = roteiro.get("escolhas_criativas")
    if isinstance(atual, dict) and atual:
        return False
    try:
        autorado = fabrica_roteiros.roteiro(n, ficha)
    except (KeyError, TypeError, ValueError):
        return False
    campos = ("id", "episodio", "titulo", "criatura", "estrutura", "local",
              "reviravolta", "loop_fim_inicio", "abre_do_anterior",
              "fio_que_avanca", "gancho_proximo")
    if juizes._narracao(autorado) != juizes._narracao(roteiro):
        return False
    if any(autorado.get(c) != roteiro.get(c) for c in campos):
        return False
    escolhas = autorado.get("escolhas_criativas")
    if not isinstance(escolhas, dict) or not escolhas:
        return False
    roteiro["escolhas_criativas"] = copy.deepcopy(escolhas)
    return True


def _bloco_narracao(texto: str) -> str:
    """Texto da cerca logo abaixo de 'Narracao EN continua', ou ''."""
    linhas = str(texto or "").splitlines()
    for i, linha in enumerate(linhas):
        if "narracao en continua" not in juizes._normalizar(linha):
            continue
        for j in range(i + 1, len(linhas)):
            if not linhas[j].lstrip().startswith("```"):
                continue
            corpo: list[str] = []
            for k in range(j + 1, len(linhas)):
                if linhas[k].lstrip().startswith("```"):
                    return "\n".join(corpo).strip()
                corpo.append(linhas[k])
            return ""
    return ""


def _ultimas_frases(texto: str, quantas: int = 2) -> str:
    frases = [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(texto or ""))
              if s.strip()]
    return " ".join(frases[-quantas:]) if frases else ""


def _gancho_do_e15(pastas: list[str]) -> tuple[str, str | None, str]:
    """(gancho, caminho, metodo) do E15 no ar; so leitura, nada e gravado."""
    abriu = False
    for pasta in pastas:
        caminho = os.path.join(pasta, "s01e15.md")
        if not os.path.isfile(caminho):
            continue
        texto = _ler_texto(caminho)
        if texto is None:
            continue
        abriu = True
        gancho = _ultimas_frases(_bloco_narracao(texto), 2)
        if len(juizes._tokens_distintivos(gancho)) >= 2:
            return gancho, caminho, "narracao final do arquivo"
        achado = temporada.gancho_final(texto, 15)
        if achado and len(juizes._tokens_distintivos(achado)) >= 2:
            return achado, caminho, "temporada.gancho_final"
    for pasta in pastas:
        caminho = os.path.join(pasta, "canon.md")
        if not os.path.isfile(caminho):
            continue
        texto = _ler_texto(caminho)
        if texto is None:
            continue
        achado = temporada.gancho_final(texto, 15)
        if achado and len(juizes._tokens_distintivos(achado)) >= 2:
            return achado, caminho, "canon.md (gancho final do E15)"
    detalhe = ("s01e15.md sem gancho extraivel; usei o GANCHO_E15 do teste"
               if abriu else "s01e15.md nao abriu; usei o GANCHO_E15 do teste")
    return GANCHO_E15_FALLBACK, None, detalhe


def _canon(pastas: list[str]) -> tuple[str, str | None]:
    """Texto de canon.md ou arco.md da primeira pasta que tiver, cortado."""
    for pasta in pastas:
        for nome in ("canon.md", "arco.md"):
            caminho = os.path.join(pasta, nome)
            if not os.path.isfile(caminho):
                continue
            texto = _ler_texto(caminho)
            if texto is None:
                continue
            return texto[:MAX_CARACTERES_CANON], caminho
    return "", None


# --- juizes -------------------------------------------------------------------

def _erro(exc: BaseException) -> dict:
    """Resultado de juiz que estourou: so o tipo, nunca o corpo (pode ter chave)."""
    nome = type(exc).__name__
    return {"ok": False, "notas": [], "problemas": [f"erro de chamada: {nome}"],
            "erro": nome}


def _combinar(*juizos: dict) -> dict:
    notas: list[dict] = []
    problemas: list[str] = []
    for juizo in juizos:
        notas.extend(juizo.get("notas") or [])
        problemas.extend(juizo.get("problemas") or [])
    return {"ok": all(bool(j.get("ok")) for j in juizos),
            "notas": notas, "problemas": problemas}


def _julgar(roteiro: dict, anterior_texto: str, anterior_roteiro: dict | None,
            seguinte: dict | None, aceitos: list[dict], ficha: dict,
            numero: int) -> tuple[dict, dict, dict]:
    """Os tres juizes do episodio; excecao vira resultado com o tipo do erro."""
    try:
        det = juizes.julgar_episodio(roteiro, anterior_texto, ficha)
    except Exception as exc:  # deterministico nao deve estourar; nao derruba o lote
        det = _erro(exc)
    try:
        ligacao = juizes.julgar_ligacao(anterior_roteiro, roteiro)
    except Exception as exc:
        ligacao = _erro(exc)
    if numero == 16 and isinstance(seguinte, dict):
        # E15 -> E16 (backward) e E16 -> E17 (forward): o E16 fecha o elo dos dois.
        try:
            ligacao = _combinar(ligacao, juizes.julgar_ligacao(roteiro, seguinte))
        except Exception as exc:
            ligacao = _combinar(ligacao, _erro(exc))
    anterior_llm = (anterior_roteiro if numero > 16
                    and isinstance(anterior_roteiro, dict) else anterior_texto)
    try:
        llm = juizes_llm.julgar_episodio(
            roteiro, anterior=anterior_llm, seguinte=seguinte,
            anteriores=list(aceitos[-5:]) or None)
    except Exception as exc:
        llm = _erro(exc)
    return det, ligacao, llm


def _passa(det: dict, ligacao: dict, llm: dict) -> bool:
    return bool(det.get("ok") and ligacao.get("ok") and llm.get("ok"))


def _problemas_para_prompt(det: dict, ligacao: dict, llm: dict) -> list[str]:
    vistos: list[str] = []
    for juizo in (det, ligacao, llm):
        for problema in juizo.get("problemas") or []:
            texto = str(problema)
            if texto not in vistos:
                vistos.append(texto)
    return vistos[:MAX_PROBLEMAS_NO_PROMPT]


def _reescrever(roteiro: dict, problemas: list[str]) -> tuple[dict, str | None]:
    """Reescrita guiada; devolve (roteiro, tipo do erro ou None)."""
    try:
        novo = juizes_llm.reescrever_guiado(roteiro, problemas)
    except Exception as exc:
        return roteiro, type(exc).__name__
    if not isinstance(novo, dict) or not novo.get("cenas"):
        return roteiro, "resposta vazia"
    for campo in ("id", "episodio"):
        if roteiro.get(campo) is not None and novo.get(campo) != roteiro.get(campo):
            novo[campo] = roteiro[campo]  # metadado do episodio nao muda na reescrita
    return novo, None


# --- tabela -------------------------------------------------------------------

def _nota(juizo: dict, nome: str) -> str:
    for nota in juizo.get("notas") or []:
        if nota.get("nome") != nome:
            continue
        valor = nota.get("nota")
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            return "—"
        return f"{float(valor):g}"
    return "—"


def _problemas_curtos(juizo: dict) -> list[str]:
    return [str(p)[:MAX_CHARS_PROBLEMA]
            for p in (juizo.get("problemas") or [])[:MAX_PROBLEMAS_NA_TABELA]]


def _linha(row: dict) -> str:
    llm = row["llm"]
    passou = "PASS" if row["pass"] else "FAIL"
    if row.get("erro"):
        passou = f"FAIL (erro {row['erro']})"
    celulas = [
        f"E{row['n']}", row["fonte"],
        "PASS" if row["det"].get("ok") else "FAIL",
        _nota(llm, "gancho_3s"), _nota(llm, "reviravolta"),
        _nota(llm, "loop_aberto"), _nota(llm, "autenticidade_youtube"),
        "PASS" if row["ligacao"].get("ok") else "FAIL",
        str(row["regens"]), passou,
    ]
    return "| " + " | ".join(celulas) + " |"


def _markdown(rel: dict) -> str:
    linhas = [
        "# Julgamento da temporada S01 — E16-E30",
        "",
        f"- Data: {rel['data']}",
        f"- Plano: `{rel['plano']}`",
        "- Pastas lidas (so leitura): " + ", ".join(f"`{p}`" for p in rel["pastas"]),
        f"- Gancho do E15: \"{rel['gancho']}\""
        + (f" — arquivo `{rel['gancho_caminho']}`" if rel["gancho_caminho"] else "")
        + f" ({rel['gancho_metodo']})",
        "- Fontes: " + "; ".join(rel["fontes"]),
        f"- Canon do arco: `{rel['canon_caminho']}` ({rel['canon_chars']} chars)"
        if rel["canon_caminho"] else "- Canon do arco: ausente (juiz LLM so com os resumos)",
    ]
    if rel["escolhas_completadas"]:
        linhas.append(
            "- Escolhas criativas completadas da fabrica (texto identico ao "
            "autorado, nenhuma fala mudou): "
            + ", ".join(f"E{n}" for n in rel["escolhas_completadas"]))
    if rel["notas_saida"]:
        linhas.append(f"- Roteiros regerados gravados em: `{rel['notas_saida']}`")
    linhas += [
        "",
        "| ep | fonte | det | gancho_3s | reviravolta | loop_aberto | "
        "autenticidade | ligacao | regens | pass |",
        "|---:|---|---|---|---|---|---|---|---:|---|",
    ]
    linhas += [_linha(row) for row in rel["rows"]]
    linhas += ["", "## Arco", ""]
    deterministico = rel["arco_det"]
    llm_arco = rel["arco_llm"]
    linhas.append(
        "- Deterministico: " + ("PASS" if deterministico.get("ok") else "FAIL")
        + " — " + "; ".join(_problemas_curtos(deterministico)
                            or [f"{len(rel['arco_lote'])} roteiros conferidos"]))
    if llm_arco is None:
        linhas.append("- LLM: — (nao rodou: lote vazio)")
    else:
        nota = _nota(llm_arco, "coerencia_arco")
        motivo = ""
        for item in llm_arco.get("notas") or []:
            if item.get("nome") == "coerencia_arco" and item.get("motivo"):
                motivo = f" — {item['motivo'][:MAX_CHARS_PROBLEMA]}"
                break
        problemas = "; ".join(_problemas_curtos(llm_arco))
        linhas.append(
            "- LLM: " + ("PASS" if llm_arco.get("ok") else "FAIL")
            + f" (nota {nota}, minimo {juizes_llm.ARCO_MIN})"
            + (f" — {problemas}" if problemas else motivo))
    falhas = [row for row in rel["rows"] if not row["pass"]]
    if falhas:
        linhas += ["", "## Falhas (motivo curto)", ""]
        for row in falhas:
            partes = []
            for rotulo, juizo in (("det", row["det"]), ("llm", row["llm"]),
                                  ("ligacao", row["ligacao"])):
                problemas = _problemas_curtos(juizo)
                if problemas:
                    partes.append(f"{rotulo}: " + "; ".join(problemas))
            if row.get("erro"):
                partes.append(f"erro: {row['erro']}")
            linhas.append(f"- E{row['n']}: " + (" | ".join(partes) or "sem detalhe"))
    total_pass = sum(1 for row in rel["rows"] if row["pass"])
    total_fail = len(rel["rows"]) - total_pass
    regens = sum(row["regens"] for row in rel["rows"])
    arco_det = "PASS" if deterministico.get("ok") else "FAIL"
    arco_llm_txt = ("—" if llm_arco is None
                    else ("PASS" if llm_arco.get("ok") else "FAIL"))
    linhas += [
        "",
        f"**Totais:** {total_pass} PASS / {total_fail} FAIL · regens {regens} · "
        f"arco deterministico {arco_det} · arco LLM {arco_llm_txt}",
        "",
    ]
    return "\n".join(linhas)


# --- fluxo --------------------------------------------------------------------

def julgar_temporada(de: int, ate: int, pastas: list[str], plano_caminho: str,
                     max_regeracoes: int = 2,
                     roteiros_saida: str = ROTEIROS_SAIDA_PADRAO) -> dict:
    """Julga o lote e devolve o relatorio da tabela (nao publica, nao grava midia)."""
    plano = juizes.carregar_plano(plano_caminho)
    indice = juizes._indice_plano(plano)
    gancho, gancho_caminho, gancho_metodo = _gancho_do_e15(pastas)

    carregados: dict[int, dict] = {}
    fontes: list[str] = []
    escolhas_completadas: list[int] = []
    for n in range(int(de), int(ate) + 1):
        dado, caminho, tipo = _arquivo_do_episodio(n, pastas)
        if dado is not None:
            fonte = f"arquivo ({tipo})"
            detalhe = f"E{n}: arquivo `{caminho}`"
            if _completar_escolhas(dado, n, indice.get(n) or {}):
                escolhas_completadas.append(n)
                detalhe += " (escolhas da fabrica)"
        else:
            ficha = indice.get(n)
            if ficha is None:
                carregados[n] = {"erro": "sem ficha no plano"}
                fontes.append(f"E{n}: sem ficha no plano")
                continue
            try:
                dado = fabrica_roteiros.roteiro(n, ficha)
            except (KeyError, TypeError, ValueError) as exc:
                carregados[n] = {"erro": f"fabrica: {type(exc).__name__}"}
                fontes.append(f"E{n}: fabrica falhou ({type(exc).__name__})")
                continue
            fonte = "fabrica"
            detalhe = f"E{n}: fabrica"
        carregados[n] = {"roteiro": dado, "fonte": fonte, "caminho": caminho}
        fontes.append(detalhe)

    rows: list[dict] = []
    aceitos: list[dict] = []
    anterior_roteiro: dict | None = {"gancho_proximo": gancho}
    anterior_texto = gancho
    roteiros_gravados: list[str] = []
    saida_proibida = _destino_proibido(roteiros_saida, pastas)

    for n in range(int(de), int(ate) + 1):
        carregado = carregados.get(n) or {"erro": "nao carregado"}
        if "roteiro" not in carregado:
            row = {"n": n, "fonte": "—", "regens": 0, "pass": False,
                   "erro": carregado.get("erro") or "sem roteiro",
                   "det": {"ok": False, "notas": [], "problemas": []},
                   "ligacao": {"ok": False, "notas": [], "problemas": []},
                   "llm": {"ok": False, "notas": [], "problemas": []}}
            rows.append(row)
            continue

        roteiro = carregado["roteiro"]
        ficha = indice.get(n) or {}
        seguinte = (carregados.get(n + 1) or {}).get("roteiro")
        det, ligacao, llm = _julgar(roteiro, anterior_texto, anterior_roteiro,
                                    seguinte, aceitos, ficha, n)
        regens = 0
        erro = llm.get("erro")
        while not _passa(det, ligacao, llm) and regens < max(0, int(max_regeracoes)):
            if llm.get("erro"):
                break  # erro de chamada: registra o tipo e segue para o proximo
            problemas = _problemas_para_prompt(det, ligacao, llm)
            regens += 1
            print(f"E{n}: reescrevendo ({regens}/{max_regeracoes})", flush=True)
            roteiro, falha = _reescrever(roteiro, problemas)
            if falha:
                erro = falha
                break
            det, ligacao, llm = _julgar(roteiro, anterior_texto, anterior_roteiro,
                                        seguinte, aceitos, ficha, n)
            erro = llm.get("erro")
        passou = _passa(det, ligacao, llm)
        if passou:
            roteiro["aprovado_pelos_gates"] = True
            aceitos.append(roteiro)
        anterior_roteiro = roteiro
        anterior_texto = juizes._narracao(roteiro)
        if regens and not saida_proibida:
            os.makedirs(roteiros_saida, exist_ok=True)
            caminho_saida = os.path.join(roteiros_saida, f"{id_de(n)}.json")
            with open(caminho_saida, "w", encoding="utf-8") as f:
                json.dump(roteiro, f, ensure_ascii=False, indent=2)
            roteiros_gravados.append(caminho_saida)
        rows.append({"n": n, "fonte": carregado["fonte"], "det": det,
                     "ligacao": ligacao, "llm": llm, "regens": regens,
                     "pass": passou, "erro": erro})
        print(f"E{n}: {'PASS' if passou else 'FAIL'} · det "
              f"{'ok' if det.get('ok') else 'falhou'} · llm "
              f"{'ok' if llm.get('ok') else 'falhou'} · ligacao "
              f"{'ok' if ligacao.get('ok') else 'falhou'} · regens {regens}",
              flush=True)

    lote = [row for row in carregados.values() if "roteiro" in row]
    arco_lote = [item["roteiro"] for item in lote]
    canon_texto, canon_caminho = _canon(pastas)
    try:
        arco_det = juizes.julgar_arco(arco_lote, plano)
    except Exception as exc:
        arco_det = _erro(exc)
    arco_llm = None
    if arco_lote:
        try:
            arco_llm = juizes_llm.julgar_arco(arco_lote, canon=canon_texto)
        except Exception as exc:
            arco_llm = _erro(exc)

    if saida_proibida:
        print(f"AVISO: roteiros regerados NAO gravados: {roteiros_saida} esta "
              f"dentro de {saida_proibida}", flush=True)

    return {
        "data": datetime.now().astimezone().isoformat(timespec="minutes"),
        "plano": os.path.abspath(plano_caminho),
        "pastas": [os.path.abspath(p) for p in pastas],
        "gancho": gancho, "gancho_caminho": gancho_caminho,
        "gancho_metodo": gancho_metodo,
        "fontes": fontes,
        "escolhas_completadas": escolhas_completadas,
        "canon_caminho": canon_caminho, "canon_chars": len(canon_texto),
        "rows": rows, "aceitos": len(aceitos), "arco_lote": arco_lote,
        "arco_det": arco_det, "arco_llm": arco_llm,
        "notas_saida": roteiros_saida if roteiros_gravados else None,
        "roteiros_gravados": roteiros_gravados,
    }


def _destino_proibido(destino: str, pastas: list[str]) -> str | None:
    """Pasta lida/pasta da temporada: nunca gravar roteiro regerado dentro."""
    alvo = os.path.abspath(destino)
    candidatas = list(pastas) + [temporada.pasta_temporada(), temporada.CAMINHO_PADRAO]
    for pasta in candidatas:
        base = os.path.abspath(pasta)
        if alvo == base or alvo.startswith(base + os.sep):
            return pasta
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Julga E16-E30 (deterministico + LLM + ligacao) e grava a "
                    "tabela markdown. Nao publica e nao chama MiniMax/Cloudinary/Buffer.")
    ap.add_argument("--de", type=int, default=16, metavar="N")
    ap.add_argument("--ate", type=int, default=30, metavar="N")
    ap.add_argument("--saida", required=True, help="arquivo markdown da tabela")
    ap.add_argument("--pasta", action="append", default=[], required=True,
                    help="pasta lida (pode repetir); nada e escrito nela")
    ap.add_argument("--plano", default=PLANO_PADRAO, help="plano S01.json")
    ap.add_argument("--max-regeracoes", type=int, default=2, metavar="N")
    ap.add_argument("--roteiros-saida", default=ROTEIROS_SAIDA_PADRAO,
                    help="destino dos roteiros regerados (nunca dentro de --pasta)")
    args = ap.parse_args(argv)

    if _inclui_congelado(args.de, args.ate):
        print(MSG_CONGELADOS, file=sys.stderr)
        return 2
    try:
        rel = julgar_temporada(args.de, args.ate, args.pasta, args.plano,
                               max_regeracoes=args.max_regeracoes,
                               roteiros_saida=args.roteiros_saida)
        texto = _markdown(rel)
        pasta_saida = os.path.dirname(os.path.abspath(args.saida))
        os.makedirs(pasta_saida, exist_ok=True)
        with open(args.saida, "w", encoding="utf-8") as f:
            f.write(texto)
    except OSError as exc:
        print(f"FALHA ao gravar a tabela: {type(exc).__name__}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError) as exc:
        print(f"FALHA ao julgar a temporada: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"tabela: {args.saida}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
