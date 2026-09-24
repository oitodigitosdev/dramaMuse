"""CLI: dramamuse --temas temas.txt --out out [--dry-run]"""
from __future__ import annotations

import argparse

from .pipeline import rodar_lote
from .tts import VOZ_PADRAO
from .utils import carregar_dotenv


def main() -> None:
    carregar_dotenv()
    ap = argparse.ArgumentParser(description="Gera shorts 9:16 em lote (terror PT-BR)")
    ap.add_argument("--temas", default="temas.txt")
    ap.add_argument("--out", default="out")
    ap.add_argument("--voz", default=VOZ_PADRAO)
    ap.add_argument("--musica", default=None, help="mp3 de trilha (opcional)")
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="sem rede: LLM modelo + PNG placeholder + audio estimado")
    ap.add_argument("--reaproveitar", action="store_true",
                    help="reusa roteiro.json e cena-*.png existentes (sem gastar LLM/MiniMax)")
    ap.add_argument("--publicar", action="store_true",
                    help="apos gerar, publica cada episodio no Buffer")
    ap.add_argument("--canais", default="youtube,instagram,tiktok",
                    help="canais do Buffer para --publicar (virgula)")
    ap.add_argument("--agendar", default=None,
                    help="com --publicar, data ISO 8601 da publicacao (ex.: 2026-09-24T21:00:00-03:00)")
    ap.add_argument("--rascunho", action="store_true",
                    help="com --publicar, salva como rascunho (nao agenda)")
    ap.add_argument("--video-url", default=None,
                    help="com --publicar, URL publica do video (pula upload ao Cloudinary)")
    ap.add_argument("--abastecer-temas", type=int, default=None, metavar="N",
                    help="so abastece a fila de temas com N temas novos (Muse Spark + Jev) e sai")
    args = ap.parse_args()
    if args.abastecer_temas:
        from .temas import abastecer
        abastecer(args.abastecer_temas, temas_txt=args.temas, dry_run=args.dry_run)
        print("Concluido.")
        return
    resultados = rodar_lote(args.temas, args.out, voz=args.voz, bgm=args.musica,
                            dry_run=args.dry_run, limite=args.limite,
                            reaproveitar=args.reaproveitar)
    if args.publicar:
        from .publicar import publicar_episodio
        servicos = [s.strip() for s in args.canais.split(",") if s.strip()]
        for r in resultados:
            publicar_episodio(r["pasta"], servicos=servicos, agendar=args.agendar,
                              rascunho=args.rascunho, video_url=args.video_url)
    print("Concluido.")


if __name__ == "__main__":
    main()
