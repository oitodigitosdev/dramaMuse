"""CLI: dramamuse --out out [--dry-run]

O app gera UM capitulo por dia da serie The Night Road Tapes (o proximo da
temporada). A fila avulsa (`temas.txt` / `--abastecer-temas`) e forma legada:
sai na hora com "forma legada removida". Gerar e publicar sao comandos
separados. --publicar nao chama o gerador: so publica a pasta --episodio se ela
ja tem short.mp4 que passou na verificacao.
"""
from __future__ import annotations

import argparse
import os

from .pipeline import rodar_lote
from .utils import carregar_dotenv

ABASTECER_REMOVIDO = (
    "forma legada removida: --abastecer-temas nao existe mais; a fila temas.txt "
    "acabou e o app so gera o proximo capitulo (en_folclore, um video por dia)."
)
FILA_REMOVIDA = (
    "forma legada removida: a fila temas.txt acabou e o app so gera o proximo "
    "capitulo (en_folclore, um video por dia)."
)


def _publicar_ja_verificado(args) -> None:
    """Publica um episodio pronto. Nao chama rodar_lote."""
    pasta = args.episodio
    if not pasta:
        raise SystemExit(
            "recuso publicar sem --episodio. Gerar (--temas) e publicar sao comandos separados."
        )
    short = os.path.join(pasta, "short.mp4")
    if not os.path.isdir(pasta) or not os.path.isfile(short):
        raise SystemExit(
            f"recuso publicar: {pasta} nao e um episodio ja gerado (sem short.mp4)"
        )
    from pathlib import Path

    from . import custo
    from .publicar import publicar_episodio
    servicos = [s.strip() for s in args.canais.split(",") if s.strip()] if args.canais else None
    try:
        # o host exige owner de orcamento ativo; mesmo destino/limite da geracao
        with custo.execucao(Path(pasta)):
            resultados = publicar_episodio(pasta, servicos=servicos, agendar=args.agendar,
                              rascunho=args.rascunho, video_url=args.video_url)
            custo.concluir()
        for resultado in resultados or []:
            estado = resultado.get("estado_editorial") or "aceito"
            horario = f" — {resultado['dueAt']}" if resultado.get("dueAt") else ""
            print(f"{resultado['servico']}: {estado}{horario}")
    except RuntimeError as e:
        print(f"FALHA publicar: {e}")
        raise SystemExit(1)


def main() -> None:
    carregar_dotenv()
    ap = argparse.ArgumentParser(
        description="Gera o proximo capitulo da serie The Night Road Tapes "
                    "(perfil via DRAMAMUSE_PERFIL; na geracao o padrao e en_folclore)")
    ap.add_argument("--temas", default="temas.txt",
                    help="legado: a geracao diaria ignora a fila e usa a temporada")
    ap.add_argument("--out", default="out")
    ap.add_argument("--voz", default=None, help="voz TTS (padrao: a do perfil ativo)")
    ap.add_argument("--musica", default=None, help="mp3 de trilha (opcional)")
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="sem rede: LLM modelo + PNG placeholder + audio estimado")
    ap.add_argument("--reaproveitar", action="store_true",
                    help="reusa roteiro.json e cena-*.png existentes (sem gastar LLM/MiniMax)")
    ap.add_argument("--publicar", action="store_true",
                    help="publica a pasta --episodio ja gerada e verificada; nao gera")
    ap.add_argument("--episodio", default=None,
                    help="com --publicar, pasta do episodio pronto (precisa de short.mp4)")
    ap.add_argument("--canais", default=None,
                    help="com --publicar, subconjunto dos servicos do perfil (virgula); padrao: todos")
    ap.add_argument("--agendar", default=None,
                    help="com --publicar, data ISO 8601 da publicacao (ex.: 2026-09-24T18:00:00-03:00); padrao: proximo 18:00 de Sao Paulo em todas as redes")
    ap.add_argument("--rascunho", action="store_true",
                    help="com --publicar, salva como rascunho (nao agenda)")
    ap.add_argument("--video-url", default=None,
                    help="com --publicar, URL externa recusada; exige hospedagem vinculada aos bytes verificados")
    ap.add_argument("--abastecer-temas", type=int, default=None, metavar="N",
                    help="forma legada removida: a fila temas.txt nao escolhe episodio")
    ap.add_argument("--verificar", default=None, metavar="PASTA",
                    help="so confere o episodio contra o contrato (verificacao.json + prova.jpg) e sai; "
                         "codigo 1 se reprovar")
    args = ap.parse_args()
    if args.abastecer_temas is not None:
        raise SystemExit(ABASTECER_REMOVIDO)
    if args.verificar:
        from .verificar import verificar
        rel = verificar(args.verificar)
        for c in rel["checagens"]:
            print(f"{'NOT_MEASURED' if c.get('estado') == 'NOT_MEASURED' else ('ok   ' if c['ok'] else 'FALHA')} {c['nome']}: {c['valor']} (esperado {c['esperado']})")
        print(f"{'APROVADO' if rel['ok'] else 'REPROVADO'}  {rel.get('prova', '')}")
        if not rel["ok"]:
            from . import alerta
            falhas = "; ".join(c["nome"] for c in (rel.get("checagens") or []) if not c["ok"])
            try:
                alerta.gravar(args.verificar,
                              os.path.basename(os.path.normpath(args.verificar)),
                              "verificacao", falhas or "verificacao reprovada")
            except OSError as e:
                print(f"Aviso: alerta local nao gravado ({type(e).__name__})")
        raise SystemExit(0 if rel["ok"] else 1)
    if args.publicar:
        _publicar_ja_verificado(args)
        print("Concluido.")
        return
    # Geracao: o app so gera o proximo capitulo da serie. Sem perfil explicito,
    # en_folclore; pt_40s explicito e a forma legada de geracao avulsa (fila).
    perfil = os.environ.get("DRAMAMUSE_PERFIL")
    if perfil is None:
        os.environ["DRAMAMUSE_PERFIL"] = "en_folclore"
    elif perfil == "pt_40s":
        raise SystemExit(FILA_REMOVIDA)
    # Contrato/transitorio esgotado em gerar_roteiro gravam alerta neste diretorio.
    alerta_anterior = os.environ.get("DRAMAMUSE_ALERTA")
    os.environ["DRAMAMUSE_ALERTA"] = args.out
    from .temporada import Recusa
    try:
        try:
            rodar_lote(args.temas, args.out, voz=args.voz, bgm=args.musica,
                       dry_run=args.dry_run, limite=args.limite,
                       reaproveitar=args.reaproveitar)
        except Recusa as e:
            # EN: recusa da temporada (ex.: roteiro aprovado que nao cabe) e falha
            # limpa, antes de LLM/TTS/imagem; sem traceback no job.log.
            from . import alerta
            try:
                alerta.gravar(args.out, "temporada", "recusa", str(e))
            except OSError as exc:
                print(f"Aviso: alerta local nao gravado ({type(exc).__name__})")
            raise SystemExit(f"FALHA recusa: {e}") from None
    finally:
        # o diretorio de alerta e por execucao: nao vaza para o processo (testes, job)
        if alerta_anterior is None:
            os.environ.pop("DRAMAMUSE_ALERTA", None)
        else:
            os.environ["DRAMAMUSE_ALERTA"] = alerta_anterior
    print("Concluido.")


if __name__ == "__main__":
    main()
