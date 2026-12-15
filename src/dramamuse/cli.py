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
MAX_REFERENCIAS_POR_TURNO = 3
# Acoes que mexem em agenda, Buffer, coleta ou publicacao: nao tem modo dry-run.
ACOES_SEM_DRY_RUN = {
    "liberar": "--liberar",
    "recusar": "--recusar",
    "retirar": "--retirar",
    "coletar_virais": "--coletar-virais",
    "publicar": "--publicar",
}
# Acoes principais: so uma por execucao (geracao avulsa entra como uma so).
ACOES_PRINCIPAIS = (
    ("limpar_antigos", "--limpar-antigos"),
    ("amostra_frame0", "--amostra-frame0"),
    ("coletar_virais", "--coletar-virais"),
    ("conferir_molde", "--conferir-molde"),
    ("verificar", "--verificar"),
    ("retirar", "--retirar"),
    ("liberar", "--liberar"),
    ("recusar", "--recusar"),
    ("publicar", "--publicar"),
)


def _acoes_selecionadas(args) -> list[str]:
    """Flags de acao principal presentes; --modelar/--tema/--avulso contam como geracao."""
    selecionadas = [flag for attr, flag in ACOES_PRINCIPAIS if getattr(args, attr)]
    if args.modelar or args.tema or args.avulso:
        selecionadas.append("geracao (--modelar/--tema/--avulso)")
    return selecionadas


def _validar_acoes(args) -> None:
    """Recusa --dry-run com efeito e acoes principais conflitantes antes de agir."""
    selecionadas = _acoes_selecionadas(args)
    if len(selecionadas) > 1:
        raise SystemExit(
            "recuso combinar acoes principais: " + ", ".join(selecionadas)
            + "; escolha uma so."
        )
    if not args.dry_run:
        return
    for attr, flag in ACOES_SEM_DRY_RUN.items():
        if not getattr(args, attr):
            continue
        if attr == "publicar":
            raise SystemExit(
                "recuso --publicar com --dry-run: publicacao nao tem modo dry-run no CLI; "
                "use control-dramamuse publish-plan --dry-run para simular sem rede."
            )
        raise SystemExit(
            f"recuso {flag} com --dry-run: a acao tem efeito real "
            f"({', '.join(selecionadas)}); rode sem --dry-run e com a permissao exigida."
        )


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
    if getattr(args, "dry_run", False):
        raise SystemExit(
            "recuso --publicar com --dry-run: publicacao nao tem modo dry-run no CLI; "
            "use control-dramamuse publish-plan --dry-run para simular sem rede."
        )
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
        raise SystemExit(1) from None


def _liberar_episodio(args) -> None:
    """Agenda um episodio que estava em espera, ignorando so a espera."""
    pasta = args.episodio
    if not pasta:
        raise SystemExit(
            "recuso liberar sem --episodio. O comando age num episodio verificado."
        )
    from pathlib import Path

    from . import auto_agendar

    out = args.out or str(Path(pasta).resolve().parent)
    try:
        rel = auto_agendar.liberar(pasta, out=out)
    except (auto_agendar.RecusaAgenda, RuntimeError, OSError, ValueError) as e:
        print(f"FALHA liberar: {e}")
        raise SystemExit(1) from None
    if not rel.get("ok"):
        print(f"NAO_AGENDADO {rel.get('id')} {rel.get('motivo')}: nada agendado")
        raise SystemExit(1)
    print(f"AGENDADO {rel['id']} {rel['agendar']}")
    for resultado in rel.get("resultados") or []:
        estado = resultado.get("estado_editorial") or "aceito"
        quando = resultado.get("dueAt") or ""
        print(f"{resultado.get('servico')}: {estado} {quando}".strip())


def _recusar_episodio(args) -> None:
    """Recusa de vez um episodio em espera: sem publicar e zerando o contador."""
    pasta = args.episodio
    if not pasta:
        raise SystemExit(
            "recuso recusar sem --episodio. O comando age num episodio verificado."
        )
    from pathlib import Path

    from . import auto_agendar

    out = args.out or str(Path(pasta).resolve().parent)
    try:
        rel = auto_agendar.recusar(pasta, motivo=args.motivo or "", out=out)
    except (auto_agendar.RecusaAgenda, RuntimeError, OSError, ValueError) as e:
        print(f"FALHA recusar: {e}")
        raise SystemExit(1) from None
    motivo = f" ({rel['motivo']})" if rel.get("motivo") else ""
    print(f"RECUSADO {rel['id']}{motivo}")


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
    from . import avulsos, modelado, pipeline, recuperacao, referencias
    from .pipeline import ReferenciaRecusada, rodar_tema
    from .utils import slugify

    from .templates import registro as videos
    from .roteiros import registro as roteiros

    if os.getenv(roteiros.ENV_ROTACAO) or os.getenv(roteiros.ENV_FIXO) or os.getenv(
            "DRAMAMUSE_TEMPLATES_ROTACAO") or os.getenv("DRAMAMUSE_TEMPLATE"):
        tema = args.tema or avulsos.tema_do_dia()
        pasta = pipeline.pasta_preflight(tema, args.out)
        video = videos.escolher(args.out, pasta, persistir=False)
        escolha = roteiros.escolher(args.out, pasta, video, persistir=False)
        if escolha["template"] != roteiros.PADRAO:
            if args.referencia:
                raise SystemExit("referência explícita exige roteiro espelho e vídeo compatível")
            print(f"Rotação escolheu {video} e {escolha['template']}. Gerando avulso original.")
            return rodar_tema(tema, args.out, voz=args.voz, bgm=args.musica,
                              dry_run=args.dry_run, reaproveitar=args.reaproveitar,
                              teto_usd=args.teto_usd)

    raiz = referencias.raiz_padrao()
    referencia_explicita = args.referencia
    preferida = referencia_explicita
    tema_busca = args.tema
    recusadas: set[str] = set()
    if preferida is None and tema_busca:
        salvo_inicial = pipeline.roteiro_salvo_na_retomada(tema_busca, args.out)
        if salvo_inicial is not None:
            preferida = pipeline._id_da_referencia(salvo_inicial) or None
        else:
            destino_anterior = os.path.join(args.out, slugify(tema_busca))
            if (recuperacao._destino_concluido(destino_anterior)
                    and not pipeline._episodio_pronto(destino_anterior)):
                # Episodio ja promovido que falhou no --verificar: descarta a referencia
                # anterior para o turno avancar em vez de repetir o mesmo roteiro.
                roteiro_anterior = os.path.join(destino_anterior, "roteiro.json")
                ref_anterior = ""
                if os.path.isfile(roteiro_anterior):
                    try:
                        import json
                        with open(roteiro_anterior, encoding="utf-8") as arquivo:
                            ref_anterior = pipeline._id_da_referencia(json.load(arquivo))
                    except (OSError, ValueError):
                        ref_anterior = ""
                if ref_anterior:
                    recusadas.add(ref_anterior)
                tema_busca = None
                print(f"REGERACAO: episodio anterior {slugify(args.tema)} reprovado no "
                      "--verificar; gerando nova tentativa")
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
        from .templates import registro as templates_registro
        template_modelado = templates_registro.escolher(
            args.out, os.path.join(args.out, slugify(tema)), persistir=False)
        if salvo is not None:
            if (template_modelado == "animado"
                    and modelado.falas_com_marca_de_adulto(salvo)):
                identificador = str(ref.get("id") or "")
                print(f"NARRADOR_ADULTO {identificador} — fala adulta em 1a pessoa "
                      "no roteiro salvo; modelado recusado para o T2")
                recusadas.add(identificador)
                continue
            roteiro = salvo
        else:
            if not args.dry_run:
                pipeline.exigir_mascote_antes_de_modelar(tema, args.out)
            texto = modelado.texto_da_referencia(ref)
            salvas = modelado.trocas_salvas(
                ref, lambda ref=ref, texto=texto, template_modelado=template_modelado: modelado.cultura_e_trocas(
                    texto, args.dry_run, referencia_id=str(ref.get("id") or ""),
                    evidencia=modelado.evidencia_da_referencia(ref),
                    descricao=str(ref.get("descricao") or ""),
                    template_video=template_modelado), dry_run=args.dry_run)
            trocas = salvas["trocas"]
            roteiro = modelado.montar_roteiro(ref, trocas, cultura=salvas["cultura"],
                                              titulo=salvas.get("titulo"),
                                              capa=salvas.get("capa"),
                                              descricao=salvas.get("descricao"))
            if (template_modelado == "animado"
                    and modelado.falas_com_marca_de_adulto(roteiro)):
                identificador = str(ref.get("id") or "")
                print(f"NARRADOR_ADULTO {identificador} — fala adulta em 1a pessoa; "
                      "modelado recusado para o T2")
                recusadas.add(identificador)
                continue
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
    opcoes: dict = {
        "termos": termos,
        "limite": limite,
        "min_views": min_views,
        "teto_usd": teto,
    }
    if args.forcar:
        opcoes["forcar"] = True
    try:
        resumo = referencias.coletar(**opcoes)
    except (referencias.SemConfiguracao, ValueError) as erro:
        print(f"FALHA coleta de virais: {erro}")
        raise SystemExit(1) from None
    if resumo.get("pulada"):
        return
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


def main() -> None:
    carregar_dotenv()
    from . import capa
    ap = argparse.ArgumentParser(
        description=f"Gera vídeos avulsos de terror folclórico do canal {capa.SERIE_PADRAO} "
                    "(perfil via DRAMAMUSE_PERFIL; na geracao o padrao e en_folclore)")
    ap.add_argument("--temas", default="temas.txt",
                    help="legado: a geracao diaria ignora a fila e cria um avulso por dia")
    ap.add_argument("--out", default=None)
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
                    help="com --retirar ou --recusar, motivo gravado no journal/marcador")
    ap.add_argument("--publicar", action="store_true",
                    help="publica a pasta --episodio ja gerada e verificada; nao gera")
    ap.add_argument("--liberar", action="store_true",
                    help="com --episodio, agenda um episodio em espera pelo Marcos "
                         "(ignora so espera_marcos.json; a verificacao continua)")
    ap.add_argument("--recusar", action="store_true",
                    help="com --episodio, recusa de vez o episodio em espera "
                         "(recusado_marcos.json, sem publicar, zera o contador)")
    ap.add_argument("--episodio", default=None,
                    help="com --publicar/--liberar/--recusar/--retirar, pasta do episodio")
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
    ap.add_argument("--forcar", action="store_true",
                    help="com --coletar-virais, ignora o piso de estoque livre "
                         "(DRAMAMUSE_COLETA_ESTOQUE_MIN) e coleta mesmo com acervo cheio")
    ap.add_argument("--saida", default=None, metavar="DIR",
                    help="com --conferir-molde, arquivo de saida validado")
    ap.add_argument("--amostra-frame0", default=None, metavar="DIR",
                    help="gera um clip de ~1 s com a capa queimada no frame 0 e extrai frame0.png")
    ap.add_argument("--limpar-antigos", action="store_true",
                    help="remove midia pesada de episodios antigos ja publicados (no_ar/retirado) e bundles orfaos")
    ap.add_argument("--dias", type=int, default=30,
                    help="com --limpar-antigos, idade minima em dias (padrao 30, minimo 1)")
    args = ap.parse_args()
    _validar_acoes(args)
    if args.limpar_antigos:
        from . import limpeza
        try:
            resumo = limpeza.limpar_antigos(args.out or "out", dias=args.dias, dry_run=args.dry_run)
        except ValueError as erro:
            print(f"FALHA limpar-antigos: {erro}")
            raise SystemExit(1) from None
        print(limpeza.formatar_resumo(resumo))
        return
    if args.amostra_frame0:
        _amostra_frame0(args.amostra_frame0)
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
    if args.liberar:
        _liberar_episodio(args)
        print("Concluido.")
        return
    if args.recusar:
        _recusar_episodio(args)
        print("Concluido.")
        return
    if args.publicar:
        _publicar_ja_verificado(args)
        print("Concluido.")
        return
    if args.out is None:
        args.out = "out"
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
