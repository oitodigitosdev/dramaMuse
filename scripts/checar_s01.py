#!/usr/bin/env python3
"""Check da S01 no segundo cerebro.

Nao publica e nao chama o Buffer. Sem --gerar, so le a pasta e recusa lacuna,
pulo e qualquer episodio em andamento (S01E10 avaliacao, S01E11 na fila).
Com --gerar, o pipeline roda em dry-run (sem TTS pago, sem imagem paga) e o
check confere se terminou no unico proximo.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

from dramamuse.temporada import anexar_diario, avaliar_saida, relatorio


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Le a S01 e confere o proximo. Nao publica.")
    ap.add_argument("--pasta", default=None, help="pasta da temporada; padrao DRAMAMUSE_TEMPORADA")
    ap.add_argument("--diario", default=None, help="anexa uma linha neste diario e nao em outro")
    ap.add_argument("--out", default=None, help="saida do dry-run, so com --gerar")
    ap.add_argument("--gerar", action="store_true",
                    help="dry-run do unico proximo; nunca no Buffer")
    args = ap.parse_args(argv)
    if args.pasta:
        os.environ["DRAMAMUSE_TEMPORADA"] = args.pasta
    rel = relatorio(args.pasta)
    if args.gerar:
        if not rel["pode_gerar"]:
            rel["gerou"] = False
            rel["terminou"] = False
        else:
            from dramamuse.pipeline import rodar_lote
            os.environ["DRAMAMUSE_PERFIL"] = "en_folclore"
            out = args.out or tempfile.mkdtemp(prefix="dramamuse-s01-")
            os.makedirs(out, exist_ok=True)
            temas = os.path.join(out, "temas-ignorados.txt")
            with open(temas, "w", encoding="utf-8") as f:
                f.write("nao usar este tema\noutro tema que nao pode virar episodio\n")
            try:
                res = rodar_lote(temas, out, dry_run=True, limite=1)
            except Exception as e:
                rel["ok"] = False
                rel["gerou"] = False
                rel["terminou"] = False
                rel["publicou"] = False
                rel["erro"] = f"{type(e).__name__}: {e}"
            else:
                rel["gerou"] = True
                rel["publicou"] = False
                saida = avaliar_saida(res[0]["pasta"], rel["id"])
                rel["terminou"] = saida["terminou"]
                rel["erro"] = saida["erro"]
                if saida.get("publicou"):
                    rel["ok"] = False
                    rel["publicou"] = True
                if not saida["terminou"]:
                    rel["ok"] = False
    if args.diario:
        anexar_diario(args.diario, rel)
    json.dump(rel, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if not rel["ok"]:
        return 1
    if args.gerar and not rel.get("terminou"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
