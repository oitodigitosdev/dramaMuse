"""CLI: dramamuse --temas temas.txt --out out [--dry-run]"""
from __future__ import annotations

import argparse

from .pipeline import rodar_lote
from .utils import carregar_dotenv


def main() -> None:
    carregar_dotenv()
    ap = argparse.ArgumentParser(
        description="Gera shorts 9:16 em lote (perfil via DRAMAMUSE_PERFIL; padrao pt_40s)")
    ap.add_argument("--temas", default="temas.txt")
    ap.add_argument("--out", default="out")
    ap.add_argument("--voz", default=None, help="voz TTS (padrao: a do perfil ativo)")
    ap.add_argument("--musica", default=None, help="mp3 de trilha (opcional)")
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="sem rede: LLM modelo + PNG placeholder + audio estimado")
    ap.add_argument("--reaproveitar", action="store_true",
                    help="reusa roteiro.json e cena-*.png existentes (sem gastar LLM/MiniMax)")
    ap.add_argument("--publicar", action="store_true",
                    help="apos gerar, publica cada episodio no Buffer")
    ap.add_argument("--canais", default=None,
                    help="com --publicar, subconjunto dos servicos do perfil (virgula); padrao: todos")
    ap.add_argument("--agendar", default=None,
                    help="com --publicar, data ISO 8601 da publicacao (ex.: 2026-09-24T18:00:00-03:00); padrao: proximo 18:00 de Sao Paulo em todas as redes")
    ap.add_argument("--rascunho", action="store_true",
                    help="com --publicar, salva como rascunho (nao agenda)")
    ap.add_argument("--video-url", default=None,
                    help="com --publicar, URL publica do video (pula upload ao Cloudinary)")
    ap.add_argument("--abastecer-temas", type=int, default=None, metavar="N",
                    help="so abastece a fila de temas com N temas novos (Muse Spark + Jev) e sai")
    ap.add_argument("--verificar", default=None, metavar="PASTA",
                    help="so confere o episodio contra o contrato (verificacao.json + prova.jpg) e sai; "
                         "codigo 1 se reprovar")
    args = ap.parse_args()
    if args.verificar:
        from .verificar import verificar
        rel = verificar(args.verificar)
        for c in rel["checagens"]:
            print(f"{'ok   ' if c['ok'] else 'FALHA'} {c['nome']}: {c['valor']} (esperado {c['esperado']})")
        print(f"{'APROVADO' if rel['ok'] else 'REPROVADO'}  {rel.get('prova', '')}")
        raise SystemExit(0 if rel["ok"] else 1)
    if args.abastecer_temas:
        from .temas import abastecer
        abastecer(args.abastecer_temas, temas_txt=args.temas, dry_run=args.dry_run)
        print("Concluido.")
        return
    from .temporada import Recusa
    try:
        resultados = rodar_lote(args.temas, args.out, voz=args.voz, bgm=args.musica,
                                dry_run=args.dry_run, limite=args.limite,
                                reaproveitar=args.reaproveitar)
    except Recusa as e:
        # EN: recusa da temporada (ex.: roteiro aprovado que nao cabe) e falha
        # limpa, antes de LLM/TTS/imagem; sem traceback no job.log.
        raise SystemExit(f"FALHA recusa: {e}") from None
    if args.publicar:
        from .publicar import publicar_episodio
        from .verificar import verificar
        servicos = [s.strip() for s in args.canais.split(",") if s.strip()] if args.canais else None
        falhas = []
        for r in resultados:
            rel = verificar(r["pasta"])
            if not rel["ok"]:
                print(f"FALHA verificar: {r['pasta']}: {'; '.join(rel['motivos'])}")
                falhas.append(r["pasta"])
                continue
            try:
                publicar_episodio(r["pasta"], servicos=servicos, agendar=args.agendar,
                                  rascunho=args.rascunho, video_url=args.video_url)
            except RuntimeError as e:
                print(f"FALHA publicar: {e}")
                falhas.append(r["pasta"])
        if falhas:
            raise SystemExit(f"{len(falhas)} episodio(s) reprovado(s) ou com publicacao incompleta")
    print("Concluido.")


if __name__ == "__main__":
    main()
