"""Renderiza Ficha e Atlas com as falas aprovadas do episódio."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from .animado import _copiar_video_atomico, _video_final_valido
from .props_validacao import validar_props_antes_do_render

RAIZ = Path(__file__).resolve().parents[3]
SCRIPTS = RAIZ / "scripts"

ENV_SO_PROPS = "DRAMAMUSE_T2_SO_PROPS"

# Configuração por template: renderer do manifesto, composição/entrada do kit
# e o tamanho do grupo de legenda (3 palavras no T3, 1 no T4).
CONFIG = {
    "ficha": {
        "renderer": "remotion_t3",
        "composicao": "Ficha",
        "entry": "src/templates/ficha/index.ts",
        "grupo_legenda": 3,
        "preparo": "preparar_imagens",
    },
    "atlas": {
        "renderer": "remotion_t4",
        "composicao": "AtlasT4",
        "entry": "src/templates/atlas/index.ts",
        "grupo_legenda": 1,
        "preparo": "preparar_silhuetas",
    },
}


def _carregar_piloto(nome: str, caminho: Path):
    """Importa `scripts/piloto_*.py` uma vez (os scripts já ajustam o sys.path)."""
    if nome in sys.modules:
        return sys.modules[nome]
    spec = importlib.util.spec_from_file_location(nome, caminho)
    assert spec and spec.loader, f"não consegui importar {caminho}"
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


PILOTOS = {
    "ficha": _carregar_piloto("piloto_ficha", SCRIPTS / "piloto_ficha.py"),
    "atlas": _carregar_piloto("piloto_atlas", SCRIPTS / "piloto_atlas.py"),
}


def _config(template: str) -> dict:
    try:
        return CONFIG[template]
    except KeyError:
        conhecidos = ", ".join(CONFIG)
        raise ValueError(
            f"template ilustrado desconhecido: {template!r}; use um de: "
            f"{conhecidos}") from None


def _piloto(template: str):
    return PILOTOS[template]


def _montar_nativo(template: str, roteiro: dict, pasta_cache: Path,
                   dry_run: bool) -> dict:
    """Roteiro nativo do T3/T4 já validado pelos scripts de direção."""
    from .direcao import montar

    return montar(template, roteiro, pasta_cache, dry_run)


def _validar_duracao(narracao: dict, piloto) -> float:
    """Duração da narração dentro da faixa que o formato do piloto exige."""
    duracao = float(narracao.get("duracao_s") or 0.0)
    minimo = float(piloto.MIN_DURACAO_S)
    maximo = float(piloto.MAX_DURACAO_S)
    if not minimo <= duracao <= maximo:
        raise ValueError(
            f"narração em {duracao:.3f} s; o formato do template exige "
            f"{minimo:g}-{maximo:g} s")
    return duracao


def _narrar(template, piloto, nativo, pasta, dry_run):
    """Na retomada, reaproveita voz e marcas apenas se ambos continuam íntegros."""
    from .. import artifacts, recuperacao

    if dry_run:
        return piloto.preparar_narracao(nativo, pasta, True)
    ficha = template == "ficha"
    audio = pasta / "audio" / (piloto.NOME_AUDIO if ficha else "narracao.mp3")
    recibo = audio.with_name("tempos.json")
    entrada = recuperacao.impressao({
        "falas": nativo["falas"],
        "voz": piloto.VOZ_EN_PADRAO if ficha else piloto._voz_edge(),
        "ritmo": piloto.RITMO_EDGE if ficha else piloto.RITMO_PILOTO,
        "pausa": piloto.PAUSA_CENAS_S,
    })
    try:
        salvo = json.loads(recibo.read_text(encoding="utf-8"))
        tempos = salvo["tempos"]
        if (entrada == salvo["entrada"] and artifacts.sha(audio) == salvo["audio"]
                and recuperacao.impressao(tempos) == salvo["marcas"]):
            return tempos
    except (OSError, ValueError, KeyError, TypeError):
        pass
    resultado = piloto.preparar_narracao(nativo, pasta, False)
    _validar_duracao(resultado, piloto)
    tempos = {k: resultado[k] for k in ("cenas", "palavras", "duracao_s")}
    artifacts.atomic_json(recibo, {"entrada": entrada, "audio": artifacts.sha(audio),
                                   "marcas": recuperacao.impressao(tempos), "tempos": tempos})
    return tempos


def _planejar_legendas(palavras: list[dict], por_grupo: int) -> list[dict]:
    """Agrupa as marcas sem perder palavras de duração zero nem sobrepor eventos."""
    filtradas = [p for p in palavras if isinstance(p, dict) and p.get("palavra")]
    if not filtradas:
        return []
    eventos: list[dict] = []
    pendentes: list[dict] = []
    for inicio in range(0, len(filtradas), por_grupo):
        bloco = filtradas[inicio:inicio + por_grupo]
        palavras_grupo = [{"word": p["palavra"]} for p in bloco]
        tempos = [(float(p.get("inicio_s") or 0), float(p.get("fim_s") or 0))
                  for p in bloco]
        validos = [(ini, fim) for ini, fim in tempos if fim > ini]
        if not validos:
            if eventos:
                eventos[-1]["linhas"][0].extend(palavras_grupo)
            else:
                pendentes.extend(palavras_grupo)
            continue
        ini = max(validos[0][0], eventos[-1]["fim"] if eventos else 0.0)
        fim = validos[-1][1]
        if round(fim, 3) <= round(ini, 3):
            raise ValueError("marcas de legenda sobrepostas ou sem duração")
        eventos.append({"inicio": ini, "fim": fim,
                        "linhas": [pendentes + palavras_grupo]})
        pendentes = []
    if pendentes:
        raise ValueError("palavras de duração zero sem vizinha com duração para o SRT")
    return eventos


def _gravar_legendas(pasta: Path, eventos: list[dict]) -> str | None:
    from .. import subs

    destino = pasta / "legendas.srt"
    if not eventos:
        destino.unlink(missing_ok=True)
        return None
    return subs.escrever_srt(eventos, str(destino), preagrupadas=True)


def _escrever_legendas(pasta: Path, palavras: list[dict],
                       por_grupo: int) -> str | None:
    """Exporta o SRT a partir das marcas de palavra (grupo fixo por template)."""
    return _gravar_legendas(pasta, _planejar_legendas(palavras, por_grupo))


def _metricas(narracao: dict, props: dict, assets) -> dict:
    """Métricas JSON-simples do retorno do piloto (sem Path nem objetos)."""
    if isinstance(assets, dict):
        geradas = int(assets.get("geradas") or 0)
    else:
        geradas = len(assets or [])
    imagens = props["imagens"] if isinstance(props.get("imagens"), dict) else {}
    fundos = imagens.get("fundos") or ([imagens["fundo"]] if imagens.get("fundo") else [])
    return {
        "cenas": len(props.get("cenas") or []),
        "palavras": len(props.get("palavras") or []),
        "silhuetas": len(props.get("silhuetas") or []),
        "fundos": len(fundos),
        "duracao_s": round(float(narracao.get("duracao_s") or 0.0), 3),
        "provedor_tts": narracao.get("provedor_tts"),
        "voz_tts": narracao.get("voz_tts"),
        "fallback_tts": narracao.get("fallback_tts"),
        "ppm": narracao.get("ppm"),
        "imagens_geradas": geradas,
        "renderizado": False,
    }


def _montar_kit(pasta_cache: Path, template: str, piloto, kit: Path) -> None:
    """Copia o kit do repo e instala imagens, áudio e props em `public/<template>`."""
    from .. import remotion_m4

    shutil.copytree(
        remotion_m4.KIT_DIR, kit,
        ignore=shutil.ignore_patterns("node_modules", ".remotion"),
    )
    # Recursos citados sao conferidos no caminho real sob `public/` pela
    # validacao central de `remotion_executor.executar_render`, antes do render.
    public = kit / "public" / template
    (public / "img").mkdir(parents=True, exist_ok=True)
    for png in sorted((pasta_cache / "img").glob("*.png")):
        shutil.copy2(png, public / "img" / png.name)
    if template == "ficha":
        nome_audio = piloto.NOME_AUDIO
        shutil.copy2(pasta_cache / "audio" / nome_audio, public / nome_audio)
    else:
        shutil.copy2(
            pasta_cache / "audio" / "narracao.mp3",
            kit / "public" / piloto.AUDIO_PUBLICO,
        )
    shutil.copy2(pasta_cache / "props.json", public / "props.json")


def _renderizar_pelo_executor(pasta_cache: Path, pasta_saida: Path,
                              template: str, cfg: dict, piloto,
                              destino: Path) -> dict:
    """Renderiza o kit do template pelo mesmo executor do T1 (sem npm ci no repo)."""
    from .. import remotion_executor, remotion_m4

    raiz = remotion_m4.raiz_workspace_remotion()
    if raiz.is_relative_to("/tmp") or raiz.is_relative_to(pasta_saida.resolve()):
        raise RuntimeError(
            "DRAMAMUSE_REMOTION_DIR deve ficar em disco, fora de /tmp e do episódio")
    raiz.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=raiz, prefix=f"{template}-") as temporario:
        kit = Path(temporario) / "kit"
        _montar_kit(pasta_cache, template, piloto, kit)
        return remotion_executor.executar_render(
            kit, destino,
            entry=cfg["entry"], composicao=cfg["composicao"],
            props=f"public/{template}/props.json", preparar_deps=True,
        )


def renderizar_ilustrado(pasta: str, roteiro: dict, *, template: str,
                         trilha: str | None = None, dry_run: bool = False,
                         custo_runware: dict | None = None,
                         contrato=None) -> dict:
    """Roda o T3 (`ficha`) ou o T4 (`atlas`) e devolve o `short.mp4`.

    `roteiro` é o roteiro EN do pipeline; `template` escolhe o formato.
    `trilha` é a faixa já validada pelo prólogo e precisa existir. O dry-run com DRAMAMUSE_T2_SO_PROPS=1
    para depois das props (narração estimada + placeholders, sem render).
    `custo_runware`, quando passado, acumula o gasto de imagem. `contrato`
    existe para a assinatura do T2; o áudio final já sai normalizado.
    """
    cfg = _config(template)
    piloto = _piloto(template)
    if not dry_run and not trilha:
        raise ValueError("a composição final exige trilha")
    if trilha is not None and not Path(trilha).is_file():
        raise ValueError(f"trilha do template não existe: {trilha}")

    if custo_runware is not None:
        # Mesmo formato do T1/T2: o gerador de imagem só acumula com `imagens`.
        custo_runware.setdefault("teto_usd", None)
        custo_runware.setdefault("real_usd", 0.0)
        custo_runware.setdefault("estimado_usd", 0.0)
        custo_runware.setdefault("imagens", {})

    pasta_saida = Path(pasta)
    pasta_cache = pasta_saida / template
    pasta_cache.mkdir(parents=True, exist_ok=True)

    nativo = _montar_nativo(template, roteiro, pasta_cache, dry_run)
    narracao = _narrar(template, piloto, nativo, pasta_cache, dry_run)
    _validar_duracao(narracao, piloto)
    validar_linhas = getattr(piloto, "validar_linhas_visiveis", None)
    if callable(validar_linhas):
        validar_linhas(nativo, narracao)
    eventos_legenda = _planejar_legendas(
        narracao.get("palavras") or [], int(cfg["grupo_legenda"]))
    assets = getattr(piloto, cfg["preparo"])(
        nativo, pasta_cache, dry_run, custo=custo_runware)

    if cfg["preparo"] == "preparar_silhuetas":
        props = piloto.montar_props(nativo, narracao, assets)
    else:
        props = piloto.montar_props(nativo, narracao)
    validar_props = getattr(piloto, "validar_props", None)
    if callable(validar_props):
        validar_props(props)
    caminho_props = pasta_cache / "props.json"
    caminho_props.write_text(
        json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

    _gravar_legendas(pasta_saida, eventos_legenda)
    metricas = _metricas(narracao, props, assets)

    if not dry_run:
        metricas["provedor_tts"] = "edge"
        metricas["voz_tts"] = (piloto.VOZ_EN_PADRAO if template == "ficha"
                               else piloto._voz_edge())
    resultado = {
        "mp4": "short.mp4",
        "renderer": cfg["renderer"],
        "template": template,
        "metricas": metricas,
    }
    if custo_runware is not None:
        resultado["custo_runware"] = custo_runware

    # O env só encurta o dry-run; fora dele o vídeo é obrigatório.
    so_props = dry_run and os.environ.get(ENV_SO_PROPS) == "1"
    if so_props:
        return {
            "so_props": True,
            "renderer": cfg["renderer"],
            "template": template,
            "metricas": metricas,
            **({"custo_runware": custo_runware} if custo_runware is not None else {}),
        }

    # Antes do render (a previa so-props acima nao e bloqueada): props do
    # disco precisam cobrir a narracao medida desta rodada. A composicao
    # cartao/marcas ja foi validada na origem (direcao/piloto); a fronteira
    # do executor a reconfere nas props realmente entregues.
    props_disco = json.loads(caminho_props.read_text(encoding="utf-8"))
    validar_props_antes_do_render(
        props_disco,
        duracao_narracao_s=float(narracao.get("duracao_s") or 0.0) or None,
        palavras_esperadas=len(narracao.get("palavras") or []) or None,
        template=template,
        faixa_s=(float(piloto.MIN_DURACAO_S), float(piloto.MAX_DURACAO_S)),
        composicao=False)

    from .. import remotion_m4

    destino = pasta_saida / "short.mp4"
    origem = pasta_cache / f"{template}.mp4"
    origem.unlink(missing_ok=True)
    _renderizar_pelo_executor(
        pasta_cache, pasta_saida, template, cfg, piloto, origem)
    if not _video_final_valido(origem):
        raise RuntimeError(
            f"o render do {template} não gerou um vídeo final válido em "
            f"{origem} (arquivo ausente ou vazio)")
    total_s = metricas["duracao_s"] or None
    remotion_m4.finalizar_mp4_com_audio(
        origem, origem, bgm=trilha, total_s=total_s)
    if not _video_final_valido(origem):
        raise RuntimeError(
            f"o áudio final do {template} deixou um vídeo vazio em {origem}")
    _copiar_video_atomico(origem, destino)
    # Só aqui o vídeo final existe de fato; a métrica segue para o manifesto.
    metricas["renderizado"] = True
    return resultado
