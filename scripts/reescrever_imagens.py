#!/usr/bin/env python3
"""Prova offline/LLM da reescrita de imagens do roteiro modelado pela fala.

Uso (o codigo e o DESTE checkout):

    PYTHONPATH=src .venv/bin/python scripts/reescrever_imagens.py caminho/para/roteiro.json --saida relatorio.md

Carrega o `roteiro.json` pronto, roda `modelado.reescrever_imagens` (chama o
LLM real quando sem `--dry-run`, sem ler/gravar cache `imagens.json` salvo com
`--usar-cache`) e grava o relatorio antes/depois por imagem com o trecho
proporcional da fala. Nunca altera o `roteiro.json` de entrada.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(RAIZ, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from dramamuse import cli, modelado


def gerar_relatorio(antes: dict, depois: dict) -> dict:
    """Compara cada imagem do roteiro antes e depois da reescrita."""
    itens_antes = modelado.trechos_das_imagens(antes)
    itens_depois = modelado.trechos_das_imagens(depois)
    linhas: list[dict] = []
    ant_antes: str | None = None
    ant_depois: str | None = None
    for item_a, item_d in zip(itens_antes, itens_depois, strict=False):
        desc_a = item_a["descricao_atual"]
        desc_d = item_d["descricao_atual"]
        if item_a["cartela"]:
            probs_a: list[str] = []
            probs_d: list[str] = []
        else:
            probs_a = modelado.problemas_da_descricao(desc_a, anterior=ant_antes)
            probs_d = modelado.problemas_da_descricao(desc_d, anterior=ant_depois)
            ant_antes = desc_a
            ant_depois = desc_d
        linhas.append({
            "imagem": item_a["global_idx"],
            "n": item_a["n"],
            "cena": item_a["cena_idx"] + 1,
            "cartela": item_a["cartela"],
            "enquadramento": item_a["enquadramento"],
            "trecho_fala": item_a["trecho"],
            "fala_cena": item_a["fala_cena"],
            "antes": desc_a,
            "problemas_antes": probs_a,
            "depois": desc_d,
            "problemas_depois": probs_d,
            "alterada": desc_a != desc_d,
        })
    gancho_a = antes.get("gancho_tela") if isinstance(antes.get("gancho_tela"), dict) else {}
    gancho_d = depois.get("gancho_tela") if isinstance(depois.get("gancho_tela"), dict) else {}
    return {
        "titulo": antes.get("titulo"),
        "cultura": antes.get("cultura"),
        "referencia_id": (antes.get("referencia") or {}).get("id")
        if isinstance(antes.get("referencia"), dict) else None,
        "frame0_antes": gancho_a.get("imagem_frame0"),
        "frame0_depois": gancho_d.get("imagem_frame0"),
        "total_imagens": len(linhas),
        "alteradas": sum(1 for linha in linhas if linha["alterada"]),
        "problemas_antes": sum(1 for linha in linhas if linha["problemas_antes"]),
        "problemas_depois": sum(1 for linha in linhas if linha["problemas_depois"]),
        "imagens": linhas,
    }


def formatar_markdown(relatorio: dict) -> str:
    """Formata o relatorio antes/depois em Markdown legivel."""
    partes = [
        f"# Reescrita de imagens — {relatorio.get('titulo') or '(sem titulo)'}",
        "",
        f"- **Referência:** {relatorio.get('referencia_id') or '-'}",
        f"- **Cultura:** {relatorio.get('cultura') or 'generica'}",
        f"- **Total de imagens:** {relatorio['total_imagens']} "
        f"({relatorio['alteradas']} alteradas)",
        f"- **Problemas nas travas:** {relatorio['problemas_antes']} antes → "
        f"{relatorio['problemas_depois']} depois",
        f"- **Frame 0 antes:** {relatorio.get('frame0_antes') or '-'}",
        f"- **Frame 0 depois:** {relatorio.get('frame0_depois') or '-'}",
        "",
    ]
    for item in relatorio["imagens"]:
        rotulo = "cartela" if item["cartela"] else f"n={item['n']}"
        partes.extend([
            f"## Imagem {item['imagem']} ({rotulo}, cena {item['cena']}, "
            f"{item['enquadramento']})",
            "",
            f"- **Trecho da fala:** {item['trecho_fala'] or '(vazio)'}",
            f"- **Antes:** {item['antes']}",
            f"- **Travas antes:** {', '.join(item['problemas_antes']) or 'ok'}",
            f"- **Depois:** {item['depois']}",
            f"- **Travas depois:** {', '.join(item['problemas_depois']) or 'ok'}",
            "",
        ])
    return "\n".join(partes)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Reescreve imagens de um roteiro.json modelado e grava relatorio.")
    ap.add_argument("roteiro", help="caminho do roteiro.json de entrada")
    ap.add_argument("--saida", required=True, help="arquivo de saida (.md ou .json)")
    ap.add_argument("--dry-run", action="store_true",
                    help="nao chama LLM; grava comparacao sem reescrever")
    ap.add_argument("--usar-cache", action="store_true",
                    help="le e grava o cache imagens.json na pasta da referencia (padrao: desligado)")
    args = ap.parse_args(argv)

    cli.carregar_dotenv()
    with open(args.roteiro, encoding="utf-8") as arquivo:
        antes = json.load(arquivo)
    depois = modelado.reescrever_imagens(
        antes, dry_run=args.dry_run, usar_cache=args.usar_cache)
    relatorio = gerar_relatorio(antes, depois)

    pasta_saida = os.path.dirname(os.path.abspath(args.saida))
    if pasta_saida:
        os.makedirs(pasta_saida, exist_ok=True)
    if args.saida.lower().endswith(".json"):
        conteudo = json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n"
    else:
        conteudo = formatar_markdown(relatorio)
    with open(args.saida, "w", encoding="utf-8") as arquivo:
        arquivo.write(conteudo)
    print(f"Relatorio gravado em {args.saida} "
          f"({relatorio['problemas_antes']} -> {relatorio['problemas_depois']} problemas)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
