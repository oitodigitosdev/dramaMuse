"""CLI: dramamuse --out out [--dry-run]

O padrão é um vídeo independente por dia, em xilogravura. --tema escolhe a
premissa; --avulso importa um roteiro escrito. Publicação é um comando separado.
"""
from __future__ import annotations

import argparse
import os

from .pipeline import rodar_lote
from .utils import carregar_dotenv

ABASTECER_REMOVIDO = (
    "forma legada removida: --abastecer-temas nao existe mais; a fila temas.txt "
    "acabou; o padrao e um video avulso independente por dia."
)
FILA_REMOVIDA = (
    "forma legada removida: a fila temas.txt acabou; use --tema para uma premissa "
    "avulsa (en_folclore, um video por dia)."
)
FABRICA_SEM_REDE = (
    "a fabrica de roteiro em rede nao esta liberada: use --escrever-temporada "
    "com --dry-run (escritor local + gates, sem LLM e sem imagem)."
)
MAX_REFERENCIAS_POR_TURNO = 3


def _escrever_temporada(args) -> None:
    """Escreve o lote da temporada em dry-run e grava os artefatos do passo 1."""
    import json

    from . import fabrica

    if not args.dry_run:
        raise SystemExit(FABRICA_SEM_REDE)
    destino = args.saida or os.path.join(args.out, "temporada")
    rel = fabrica.escrever_lote(plano=None, de=args.de, ate=args.ate, dry_run=True,
                                diretorio_alertas=destino)
    pasta_roteiros = os.path.join(destino, "roteiros")
    os.makedirs(pasta_roteiros, exist_ok=True)
    linhas = ["| episodio | gancho | reviravolta | loop | ligacao | originalidade "
              "| desfecho | esqueleto | ok |",
              "|---|---|---|---|---|---|---|---|---|"]
    for episodio in rel["episodios"]:
        roteiro = episodio.get("roteiro")
        if roteiro:
            base = os.path.join(pasta_roteiros, episodio["id"])
            with open(base + ".json", "w", encoding="utf-8") as f:
                json.dump(roteiro, f, ensure_ascii=False, indent=2)
            with open(base + ".md", "w", encoding="utf-8") as f:
                f.write(f"# {roteiro['id'].upper()} — {roteiro.get('titulo', '')}\n\n")
                f.write(fabrica.anexar_secao_gates("", roteiro))
        colunas = episodio.get("colunas") or {}
        marca = lambda ok: "PASS" if ok else "FALHA"
        linhas.append(
            f"| {episodio['id']} | {marca(colunas.get('gancho'))} | "
            f"{marca(colunas.get('reviravolta'))} | {marca(colunas.get('loop'))} | "
            f"{marca(colunas.get('ligacao'))} | {marca(colunas.get('originalidade'))} | "
            f"{marca(colunas.get('desfecho'))} | {marca(colunas.get('esqueleto'))} | "
            f"{marca(episodio.get('ok'))} |")
    linhas += ["", f"Revisor: {rel['revisor']} (deterministico, sem LLM).",
               f"Continuidade do E16: {rel['continuidade_e16']} "
               f"({rel['continuidade_detalhe']}).",
               "Publicacao: nao. Este passo so escreve roteiro.",
               f"Alertas: {len(rel['alertas'])}."]
    with open(os.path.join(destino, "notas-gates.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")
    arco = rel["arco"]
    with open(os.path.join(destino, "arco.md"), "w", encoding="utf-8") as f:
        f.write(f"# Arco S01 (revisor local)\n\n{arco['resumo']}\n\n")
        for nota in arco.get("notas") or []:
            f.write(f"- {nota['nome']}: {'ok' if nota['ok'] else 'FALHA'} — {nota['detalhe']}\n")
        if arco.get("problemas"):
            f.write("\n## Problemas\n\n" + "\n".join(f"- {p}" for p in arco["problemas"]) + "\n")
    print(f"roteiros: {pasta_roteiros}")
    print(f"notas: {os.path.join(destino, 'notas-gates.md')}")
    print(f"arco: {os.path.join(destino, 'arco.md')} (revisor {rel['revisor']})")
    print(f"episodios ok: {sum(1 for e in rel['episodios'] if e['ok'])}"
          f"/{len(rel['episodios'])}")
    if not rel["ok"]:
        for episodio in rel["episodios"]:
            for problema in episodio["problemas"]:
                print(f"FALHA {episodio['id']}: {problema}")
        raise SystemExit(1)


def _amostra_frame0(destino: str) -> None:
    """Amostra local (~1 s) com a capa queimada no frame 0; sem upload."""
    import subprocess

    from . import capa

    os.makedirs(destino, exist_ok=True)
    clip = os.path.join(destino, "amostra.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=0x101014:s=1080x1920:d=1:r=30",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                    "-t", "1", "-shortest", "-c:v", "libx264", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", clip],
                   check=True)
    capa_jpg = capa.capa_do_gancho(os.path.join(destino, "capa.jpg"),
                                   "NEVER LOOK AT ITS FACE", episodio=17)
    queimado = clip + ".burn.mp4"
    capa.queimar_no_frame0(clip, capa_jpg, queimado)
    os.replace(queimado, clip)
    frame = capa.extrair_frame0(clip, os.path.join(destino, "frame0.png"))
    print(clip)
    print(capa_jpg)
    print(frame)


def _retirar_agendado(args) -> None:
    """Tira do Buffer um episodio ja agendado; o journal fica `retirado`."""
    pasta = args.episodio
    if not pasta:
        raise SystemExit(
            "recuso retirar sem --episodio. O comando age num episodio ja agendado."
        )
    motivo = (args.motivo or "").strip()
    if not motivo:
        raise SystemExit(
            "recuso retirar sem --motivo: o journal guarda por que o episodio saiu."
        )
    from .publicar import retirar_publicacao

    slug = os.path.basename(os.path.normpath(pasta))
    try:
        retirados = retirar_publicacao(pasta, motivo)
    except RuntimeError as e:
        print(f"FALHA retirar: {e}")
        raise SystemExit(1) from None
    for resultado in retirados:
        print(f"RETIRADO {slug} {resultado['servico']} {resultado['post_id']}")
    print("Concluido.")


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


def _limpar_recusada(out_dir: str, tema: str, referencia_id: str) -> None:
    """Remove roteiro/sidecar da tentativa recusada na pasta e no staging.

    Sem isso `_ids_usados` e a retomada adotam a referencia que o Jev recusou.
    """
    import glob
    import json

    from .utils import slugify

    slug = slugify(tema)
    alvos = [os.path.join(out_dir, slug)]
    alvos.extend(glob.glob(os.path.join(out_dir, f".{slug}.staging-*")))
    for pasta in alvos:
        caminho = os.path.join(pasta, "roteiro.json")
        if not os.path.isfile(caminho):
            continue
        try:
            with open(caminho, encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
        except (OSError, ValueError):
            continue
        referencia = dados.get("referencia") if isinstance(dados, dict) else None
        if not isinstance(referencia, dict):
            continue
        if str(referencia.get("id") or "") != referencia_id:
            continue
        for nome in ("roteiro.json", "recuperacao.json"):
            alvo = os.path.join(pasta, nome)
            if os.path.isfile(alvo):
                os.remove(alvo)


def _modelar(args) -> None:
    """Gera um episodio a partir de um viral: fala literal e nomes inventados trocados.

    Referencia abaixo do corte no Jev e recusada de vez (`recusa.json`) e o
    turno tenta a proxima, ate `MAX_REFERENCIAS_POR_TURNO`; sem nenhuma, cai no
    avulso inventado. A recusa acontece antes de TTS/imagem.
    """
    from . import avulsos, modelado, pipeline, referencias
    from .pipeline import ReferenciaRecusada, rodar_tema

    raiz = referencias.raiz_padrao()
    referencia_explicita = args.referencia
    preferida = referencia_explicita
    tema_busca = args.tema
    if preferida is None and tema_busca:
        salvo_inicial = pipeline.roteiro_salvo_na_retomada(tema_busca, args.out)
        if salvo_inicial is not None:
            preferida = pipeline._id_da_referencia(salvo_inicial) or None
    recusadas: set[str] = set()
    for _ in range(MAX_REFERENCIAS_POR_TURNO):
        ref = modelado.escolher_referencia(raiz, args.out, preferida=preferida,
                                           tema=tema_busca, ignorar=recusadas)
        if ref is None and referencia_explicita is not None:
            raise SystemExit(
                f"FALHA modelado: referencia {referencia_explicita!r} indisponivel "
                "(inexistente, ja usada, recusada ou invalida)"
            )
        if ref is None and (preferida is not None or tema_busca is not None):
            # A preferida (da retomada) foi recusada/usada:
            # o turno segue para a proxima referencia em vez de desistir. Sem
            # `tema`, a retomada nao reescolhe a mesma preferida.
            ref = modelado.escolher_referencia(raiz, args.out, ignorar=recusadas)
        preferida = None
        tema_busca = None
        if ref is None:
            break
        tema = args.tema or str(ref.get("id") or "")
        salvo = pipeline.roteiro_salvo_na_retomada(
            tema, args.out, referencia_id=str(ref.get("id") or ""))
        if salvo is not None:
            roteiro = salvo
        else:
            texto = modelado.texto_da_referencia(ref)
            salvas = modelado.trocas_salvas(
                ref, lambda ref=ref, texto=texto: modelado.cultura_e_trocas(
                    texto, args.dry_run, referencia_id=str(ref.get("id") or ""),
                    evidencia=modelado.evidencia_da_referencia(ref),
                    descricao=str(ref.get("descricao") or "")), dry_run=args.dry_run)
            trocas = salvas["trocas"]
            roteiro = modelado.montar_roteiro(ref, trocas, cultura=salvas["cultura"],
                                              titulo=salvas.get("titulo"),
                                              capa=salvas.get("capa"),
                                              descricao=salvas.get("descricao"))
            roteiro = modelado.reescrever_imagens(
                roteiro, dry_run=args.dry_run, referencia=ref)
        try:
            modelado.conferir_literal(ref, roteiro)
        except ValueError as erro:
            raise SystemExit(f"FALHA modelado: {erro}") from None
        print(f"referencia: {ref.get('id')} ({ref.get('autor') or 'autor desconhecido'})")
        for troca in roteiro.get("trocas_de_nome") or []:
            print(f"nome trocado: {troca['de']} -> {troca['para']}")
        try:
            rodar_tema(tema, args.out, voz=args.voz, bgm=args.musica,
                       dry_run=args.dry_run, reaproveitar=args.reaproveitar,
                       roteiro_avulso=roteiro, teto_usd=args.teto_usd)
        except ReferenciaRecusada as erro:
            identificador = str(ref.get("id") or erro.referencia_id)
            print(f"REFERENCIA_RECUSADA {identificador} {erro.nota:.1f}/10 — {erro.motivo}")
            recusadas.add(identificador)
            if args.dry_run:
                print(f"aviso: dry-run nao grava recusa persistente para {identificador}")
            else:
                modelado.recusar_referencia(ref, erro.nota, erro.motivo, tema=tema)
            _limpar_recusada(args.out, tema, identificador)
            if referencia_explicita is not None:
                raise SystemExit(1) from None
            continue
        return
    print("SEM_REFERENCIA: gerando avulso inventado")
    tema = args.tema or avulsos.tema_do_dia()
    rodar_tema(tema, args.out, voz=args.voz, bgm=args.musica,
               dry_run=args.dry_run, reaproveitar=args.reaproveitar,
               teto_usd=args.teto_usd)


def _coletar_virais(args) -> None:
    """Baixa virais do nicho (treg), transcreve e grava o storyboard do Gemini."""
    from . import referencias
    from .utils import ler_temas

    termos = ler_temas(args.termos) if args.termos else None
    limite = referencias.LIMITE_PADRAO if args.limite is None else args.limite
    min_views = (referencias.VIEWS_MIN_PADRAO if args.min_views is None
                 else args.min_views)
    teto = referencias.TETO_USD_PADRAO if args.teto_usd is None else args.teto_usd
    try:
        resumo = referencias.coletar(termos=termos, limite=limite,
                                     min_views=min_views, teto_usd=teto)
    except referencias.SemConfiguracao as erro:
        print(f"FALHA coleta de virais: {erro}")
        raise SystemExit(1) from None
    for aviso in resumo["avisos"]:
        print(f"aviso: {aviso}")
    motivos = ", ".join(f"{motivo}={quantidade}" for motivo, quantidade
                        in sorted(resumo["descartados"].items()))
    print(f"coleta de virais: buscas={resumo['buscas']} "
          f"candidatos={resumo['candidatos']}")
    print(f"descartados: {motivos or 'nenhum'}")
    print(f"referencias novas: {resumo['novas']}")
    print(f"custo treg somado: US$ {resumo['custo_usd']:.4f}")
    for aweme_id in resumo["ids_novos"]:
        print(f"referencia nova: {aweme_id}")


def _calibrar_juizes(args) -> None:
    """Relatorio shadow juiz x metrica real. Nunca derruba o processo.

    Analitico, sem publicar e sem pipeline: falta de token, de video_id ou de
    nota vira aviso no proprio relatorio. Erro inesperado imprime o tipo e sai
    com 0 (a flag e de diagnostico, nao um portao).
    """
    from .calibracao_juizes import gerar_relatorio

    try:
        saida = gerar_relatorio(args.out, notas=args.calibracao_notas,
                                metricas=args.calibracao_metricas,
                                saida=args.calibracao_saida)
    except Exception as exc:  # noqa: BLE001 - shadow: nunca falha o job
        print(f"calibracao indisponivel: {type(exc).__name__}: {exc}")
        return
    print(f"calibracao: {saida['markdown']}")
    print(f"calibracao: {saida['json']}")
    for aviso in saida["avisos"]:
        print(f"aviso: {aviso}")
    print(saida["resumo"])


def main() -> None:
    carregar_dotenv()
    from . import capa
    ap = argparse.ArgumentParser(
        description=f"Gera vídeos avulsos de terror folclórico do canal {capa.SERIE_PADRAO} "
                    "(perfil via DRAMAMUSE_PERFIL; na geracao o padrao e en_folclore)")
    ap.add_argument("--temas", default="temas.txt",
                    help="legado: a geracao diaria ignora a fila e usa a temporada")
    ap.add_argument("--out", default="out")
    ap.add_argument("--teto-usd", type=float, default=None, help="teto estimado de imagens do avulso em USD; com --coletar-virais, teto do custo treg (padrao 0.30)")
    ap.add_argument("--tema", default=None, help="premissa do vídeo independente; sem ela, cria uma história original")
    ap.add_argument("--avulso", default=None, metavar="ARQ", help="gera episodio independente a partir do Markdown")
    ap.add_argument("--modelar", action="store_true",
                    help="gera a partir de um viral coletado: fala literal, storyboard do viral "
                         "e so os nomes inventados trocados")
    ap.add_argument("--referencia", default=None, metavar="ID",
                    help="com --modelar, id da referencia coletada (padrao: a melhor ainda nao usada)")
    ap.add_argument("--voz", default=None, help="voz TTS (padrao: a do perfil ativo)")
    ap.add_argument("--musica", default=None, help="mp3 de trilha (opcional)")
    ap.add_argument("--limite", type=int, default=None,
                    help="com --coletar-virais, quantas referencias novas por execucao (padrao 10)")
    ap.add_argument("--dry-run", action="store_true",
                    help="sem rede: LLM modelo + PNG placeholder + audio estimado")
    ap.add_argument("--reaproveitar", action="store_true",
                    help="reusa roteiro.json e cena-*.png existentes (sem gastar LLM/MiniMax)")
    ap.add_argument("--retirar", action="store_true",
                    help="tira do Buffer os posts agendados de --episodio e grava o motivo "
                         "no journal; nao apaga depois do horario agendado")
    ap.add_argument("--motivo", default=None,
                    help="com --retirar, motivo da retirada (obrigatorio)")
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
    ap.add_argument("--conferir-molde", default=None, metavar="ARQ",
                    help="confere se o molde dos concorrentes tem a transcricao de "
                         "cada video baixado; codigo 1 se faltar")
    ap.add_argument("--raiz-transcricoes", default=None, metavar="DIR",
                    help="com --conferir-molde, pasta das transcricoes quando os "
                         "links do molde apontam para outro lugar")
    ap.add_argument("--coletar-virais", action="store_true",
                    help="coleta virais de folclore do TikTok pelo treg, transcreve e "
                         "grava o storyboard do Gemini em DRAMAMUSE_DADOS/referencias")
    ap.add_argument("--termos", default=None, metavar="ARQ",
                    help="com --coletar-virais, arquivo com um termo de busca por linha "
                         "(padrao: os termos do modulo referencias)")
    ap.add_argument("--min-views", type=int, default=None,
                    help="com --coletar-virais, corte de views (padrao 100000)")
    ap.add_argument("--escrever-temporada", action="store_true",
                    help="passo 1 da fabrica: escreve o lote de roteiros e roda os gates "
                         "(exige --dry-run; sem LLM, sem imagem, sem publicar)")
    ap.add_argument("--de", type=int, default=17, metavar="N",
                    help="com --escrever-temporada, primeiro episodio (padrao 17; "
                         "E11-E16 sao congelados)")
    ap.add_argument("--ate", type=int, default=30, metavar="N",
                    help="com --escrever-temporada, ultimo episodio (padrao 30)")
    ap.add_argument("--saida", default=None, metavar="DIR",
                    help="com --escrever-temporada, diretorio dos roteiros; "
                         "com --conferir-molde, arquivo de saida validado")
    ap.add_argument("--amostra-frame0", default=None, metavar="DIR",
                    help="gera um clip de ~1 s com a capa queimada no frame 0 e extrai frame0.png")
    ap.add_argument("--calibrar-juizes", action="store_true",
                    help="relatorio shadow: notas dos juizes x views/retencao reais do "
                         "YouTube (nao muda o pipeline; escreve em OUT/calibracao-juizes)")
    ap.add_argument("--calibracao-notas", default=None, metavar="ARQ",
                    help="com --calibrar-juizes, notas.md do julgar_temporada ou JSON "
                         "com as notas por episodio (padrao: procura em OUT)")
    ap.add_argument("--calibracao-metricas", default=None, metavar="ARQ",
                    help="com --calibrar-juizes, JSON de metricas por episodio "
                         "(sem ele, consulta o YouTube Analytics)")
    ap.add_argument("--calibracao-saida", default=None, metavar="DIR",
                    help="com --calibrar-juizes, diretorio do relatorio "
                         "(padrao: OUT/calibracao-juizes)")
    args = ap.parse_args()
    if args.calibrar_juizes:
        _calibrar_juizes(args)
        return
    if args.amostra_frame0:
        _amostra_frame0(args.amostra_frame0)
        return
    if args.escrever_temporada:
        _escrever_temporada(args)
        return
    if args.coletar_virais:
        _coletar_virais(args)
        return
    if args.abastecer_temas is not None:
        raise SystemExit(ABASTECER_REMOVIDO)
    if args.conferir_molde:
        from .molde import conferir
        problemas = conferir(args.conferir_molde, raiz=args.raiz_transcricoes)
        if problemas:
            print(f"REPROVADO molde: {len(problemas)} problema(s) "
                  "(sem transcricao de video baixado)")
            for problema in problemas:
                print(f"  - {problema}")
            raise SystemExit(1)
        if args.saida:
            from .molde import gerar
            with open(args.conferir_molde, encoding="utf-8") as arquivo:
                conteudo = arquivo.read()
            gerar(conteudo, args.saida, raiz=args.raiz_transcricoes)
        print("APROVADO molde: transcricoes dos videos baixados conferidas")
        return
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
    if args.retirar:
        _retirar_agendado(args)
        return
    if args.publicar:
        _publicar_ja_verificado(args)
        print("Concluido.")
        return
    # Geracao: avulsos independentes. Sem perfil explicito,
    # en_folclore; pt_40s explicito e a forma legada de geracao avulsa (fila).
    perfil = os.environ.get("DRAMAMUSE_PERFIL")
    if perfil is None:
        os.environ["DRAMAMUSE_PERFIL"] = "en_folclore"
    elif perfil == "pt_40s":
        raise SystemExit(FILA_REMOVIDA)
    # Contrato/transitorio esgotado em gerar_roteiro gravam alerta neste diretorio.
    alerta_anterior = os.environ.get("DRAMAMUSE_ALERTA")
    os.environ["DRAMAMUSE_ALERTA"] = args.out
    from .pipeline import ReferenciaRecusada
    from .temporada import Recusa
    try:
        try:
            if args.tema and args.avulso:
                raise SystemExit("use --tema ou --avulso, nao ambos")
            if args.modelar and args.avulso:
                raise SystemExit("use --modelar ou --avulso, nao ambos")
            if args.modelar:
                _modelar(args)
            elif args.tema:
                from .pipeline import rodar_tema
                rodar_tema(args.tema, args.out, voz=args.voz, bgm=args.musica,
                           dry_run=args.dry_run, reaproveitar=args.reaproveitar,
                           teto_usd=args.teto_usd)
            elif args.avulso:
                from .pipeline import ler_avulso, rodar_tema
                roteiro = ler_avulso(args.avulso)
                rodar_tema(roteiro["id"], args.out, voz=args.voz, bgm=args.musica,
                           dry_run=args.dry_run, reaproveitar=args.reaproveitar,
                           roteiro_avulso=roteiro, teto_usd=args.teto_usd)
            else:
                rodar_lote(args.temas, args.out, voz=args.voz, bgm=args.musica,
                           dry_run=args.dry_run, limite=args.limite,
                           reaproveitar=args.reaproveitar, teto_usd=args.teto_usd)
        except Recusa as e:
            # EN: recusa da temporada (ex.: roteiro aprovado que nao cabe) e falha
            # limpa, antes de LLM/TTS/imagem; sem traceback no job.log.
            from . import alerta
            try:
                alerta.gravar(args.out, "temporada", "recusa", str(e))
            except OSError as exc:
                print(f"Aviso: alerta local nao gravado ({type(exc).__name__})")
            raise SystemExit(f"FALHA recusa: {e}") from None
        except ReferenciaRecusada as e:
            # Fora do --modelar (ex.: --avulso modelado) nao ha proxima
            # referencia; a falha e limpa e nao gasta midia.
            print(f"REFERENCIA_RECUSADA {e.referencia_id} {e.nota:.1f}/10 — {e.motivo}")
            raise SystemExit(1) from None
    finally:
        # o diretorio de alerta e por execucao: nao vaza para o processo (testes, job)
        if alerta_anterior is None:
            os.environ.pop("DRAMAMUSE_ALERTA", None)
        else:
            os.environ["DRAMAMUSE_ALERTA"] = alerta_anterior
    print("Concluido.")


if __name__ == "__main__":
    main()
