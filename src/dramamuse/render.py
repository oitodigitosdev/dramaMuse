"""Montagem ffmpeg: Ken Burns + narracao + trilha baixa + legenda queimada."""
from __future__ import annotations

import concurrent.futures
import contextvars
import functools
import json
import math
import os
import re
import signal
import subprocess
import time
import types
import unicodedata

from .utils import linha_concat
from .contrato import (
    CONTRATO,
    GANCHO_FIM_FRAMES,
    GANCHO_PRIMEIRO_CORTE_FRAMES,
    TOMADA_ALVO_FRAMES,
    TOMADA_MAX_FRAMES,
    perfil_ativo,
)
from . import desenho_som
from .subs import filtro_ass

W, H, FPS = CONTRATO.largura, CONTRATO.altura, CONTRATO.fps
# BT.709 explicito: sem a etiqueta o YouTube/TikTok adivinham o espaco de cor e o
# mesmo roxo de noite muda de tom entre o preview e o post publicado.
ARGS_COR_BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709",
                  "-color_trc", "bt709"]
# O aac nativo do ffmpeg 7, depois do loudnorm e sem -ar, escolhe 96 kHz.
# Sem +faststart o moov fica depois do mdat. Os dois impedem o playback no chat.
ARGS_MP4_MUX = ["-c:a", "aac", "-ar", "48000", "-movflags", "+faststart"]
ARGS_MP4_FINAL = [*ARGS_MP4_MUX, *ARGS_COR_BT709]
# No ffmpeg 9 os `-color_*` de saida deixam de chegar ao VUI do encoder quando
# ha cadeia de filtro (o arquivo sai com primaries/transfer "unknown"). Marcar os
# quadros no fim da cadeia de video garante as tres etiquetas no MP4 final; os
# `-color_*` acima continuam valendo no ffmpeg 6/7 e informam o muxer.
FILTRO_COR_BT709 = ("setparams=colorspace=bt709:color_primaries=bt709:"
                    "color_trc=bt709")


def marcar_bt709(filtro: str) -> str:
    """Acrescenta a marcacao BT.709 no fim de uma cadeia de video do encode final."""
    return f"{filtro},{FILTRO_COR_BT709}"


# Fade-in curto da trilha: o som entra no frame 0 junto com o gancho (era 1 s).
FADE_IN_TRILHA_S = 0.15
# Transicao visual do primeiro plano da cena da reviravolta (OIT-78).
FADEOUT_REVIRAVOLTA_S = 0.18
# Drop da trilha imediatamente antes da virada: quase mudo e volta no boom.
# Duracao abaixo do piso de 0,25 s do silencedetect (-45 dB) para nao reprovar
# no --verificar quando uma pausa natural da voz cai na janela da virada.
DROP_TRILHA_DB = -30.0
DROP_TRILHA_S = 0.20
# Tres ffmpeg de segmento ao mesmo tempo: cabe nos vCPU da VPS e corta o tempo do
# render sem competir com o TTS (que ja terminou quando o render comeca).
MAX_WORKERS_RENDER = 3
# Teto padrao de um ffmpeg do render/medicao (s). Um ffmpeg travado nao pode
# prender o turno do job para sempre; o T2 pede um teto menor no loudnorm.
TIMEOUT_FFMPEG_S = 1200.0
# Banco de SFX CC0 sintetizado (determinista), versionado fora do pacote:
# assets/sfx/ na raiz do checkout; `__file__` = .../src/dramamuse/render.py.
PASTA_SFX = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "assets", "sfx")
SFX_WHOOSH = os.path.join(PASTA_SFX, "whoosh_curto.wav")
SFX_BOOM = os.path.join(PASTA_SFX, "impact_boom.wav")


_DEADLINE = contextvars.ContextVar("render_deadline", default=None)


def _limitar(funcao):
    @functools.wraps(funcao)
    def executar(*args, **kwargs):
        limite = float(os.getenv("DRAMAMUSE_RENDER_TIMEOUT_S", str(TIMEOUT_FFMPEG_S)))
        if not math.isfinite(limite) or limite <= 0:
            raise ValueError("DRAMAMUSE_RENDER_TIMEOUT_S exige numero positivo finito")
        token = _DEADLINE.set(time.monotonic() + limite)
        try:
            return funcao(*args, **kwargs)
        finally:
            _DEADLINE.reset(token)
    return executar


def _executar(cmd, check=False, capture_output=False, text=False, timeout=None):
    # `timeout` explicito (s) vence o deadline do render; sem ele o T1 segue
    # igual (deadline do `_limitar` ou o teto padrao de um ffmpeg).
    if timeout is not None:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout de ffmpeg exige numero positivo finito")
        restante = timeout
        motivo_timeout = f"ffmpeg ultrapassou o timeout de {timeout:g}s"
    else:
        deadline = _DEADLINE.get()
        restante = max(0, deadline - time.monotonic()) if deadline else TIMEOUT_FFMPEG_S
        motivo_timeout = "render ultrapassou timeout total"
    if restante <= 0:
        raise TimeoutError(motivo_timeout)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE if capture_output else None,
                          stderr=subprocess.PIPE if capture_output else None,
                          text=text, start_new_session=True) as processo:
        try:
            stdout, stderr = processo.communicate(timeout=restante)
        except subprocess.TimeoutExpired:
            os.killpg(processo.pid, signal.SIGKILL)
            processo.communicate()
            raise TimeoutError(motivo_timeout) from None
        resultado = subprocess.CompletedProcess(cmd, processo.returncode, stdout, stderr)
        if check:
            resultado.check_returncode()
        return resultado


def _rodar(cmd: list[str]) -> None:
    _executar(cmd, check=True)


def _rodar_segmentos(comandos: list[list[str]]) -> None:
    """Renderiza os segmentos em paralelo (OIT-79), mantendo a ordem da lista.

    Cada tarefa leva uma copia do contexto: o `_DEADLINE` do `_limitar` e um
    ContextVar e sem a copia o ffmpeg de dentro da thread perderia o timeout.
    A primeira excecao sobe na hora; os demais ficam cancelados no shutdown.
    """
    if len(comandos) <= 1:
        for cmd in comandos:
            _rodar(cmd)
        return
    trabalhadores = min(MAX_WORKERS_RENDER, len(comandos))
    with concurrent.futures.ThreadPoolExecutor(max_workers=trabalhadores) as pool:
        futuros = [pool.submit(contextvars.copy_context().run, _rodar, cmd)
                   for cmd in comandos]
        try:
            for futuro in concurrent.futures.as_completed(futuros):
                futuro.result()
        except BaseException:
            for futuro in futuros:
                futuro.cancel()
            raise


def cena_virada_padrao(n_cenas: int) -> int | None:
    """Cena da virada quando o roteiro nao declara: ~70% do episodio (5 de 7)."""
    if n_cenas < 2:
        return None
    return min(n_cenas, max(2, round(0.7 * n_cenas)))


def _cena_virada_valida(valor: object, n_cenas: int) -> bool:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return False
    return (math.isfinite(valor) and float(valor).is_integer()
            and 2 <= int(valor) <= n_cenas)


def _resolver_virada(cena_virada: int | None, n_cenas: int) -> int | None:
    """A cena declarada, quando valida; senao o padrao de 70% do episodio."""
    if cena_virada is not None and _cena_virada_valida(cena_virada, n_cenas):
        return int(cena_virada)
    return cena_virada_padrao(n_cenas)


def _tempo_da_virada(cenas_duracoes: list[float], cena_virada: int | None) -> float | None:
    """Instante de entrada da cena da virada; None quando o episodio nao tem uma."""
    cena = _resolver_virada(cena_virada, len(cenas_duracoes))
    if cena is None:
        return None
    tempo = sum(float(d) for d in cenas_duracoes[:cena - 1])
    return tempo if tempo > 0 else None


# Cadeia de pos-processamento da voz (DRAMAMUSE_VOZ_EQ=1):
# EQ grave + presenca + compressor + ambiencia escura sutil para dar identidade
# de narrador ao edge-tts (custo US$0) antes da virada de preco do Gemini TTS.
FILTRO_VOZ_EQ = (
    "highpass=f=70,"
    "equalizer=f=130:t=q:w=1.1:g=3.5,"
    "equalizer=f=3200:t=q:w=1.2:g=2.0,"
    "acompressor=threshold=-20dB:ratio=3.5:attack=15:release=180:makeup=2,"
    "aecho=0.8:0.88:32:0.12"
)


def voz_eq_ativa() -> bool:
    """Ativa a cadeia de EQ/compressor da voz quando `DRAMAMUSE_VOZ_EQ` e verdadeiro."""
    return os.getenv("DRAMAMUSE_VOZ_EQ", "").strip().lower() in {
        "1", "true", "sim", "on",
    }


def sonoplastia_ligada() -> bool:
    """Foley recorrente ligado; `DRAMAMUSE_SONOPLASTIA=0` desliga de vez."""
    valor = os.getenv("DRAMAMUSE_SONOPLASTIA", "").strip().lower()
    return valor not in ("0", "false", "off", "no", "nao", "não")


def eventos_sonoplastia_m4(destino, duracao_total: float | None = None) -> list:
    """Eventos de foley do `legendas.ass` vizinho do destino (M4).

    `destino` é o mp4 final (pasta do episódio) ou o caminho do próprio ASS.
    Sem ASS ao lado, com `DRAMAMUSE_SONOPLASTIA=0` ou sem eventos, devolve
    `[]`: o mix sai exatamente como antes.
    """
    from . import sonoplastia

    if not sonoplastia_ligada():
        return []
    caminho = os.fspath(destino)
    ass = caminho if caminho.lower().endswith(".ass") else os.path.join(
        os.path.dirname(os.path.abspath(caminho)), "legendas.ass")
    if not os.path.isfile(ass):
        return []
    try:
        return sonoplastia.planejar(sonoplastia.ler_palavras_ass(ass),
                                     duracao_total=duracao_total)
    except (OSError, ValueError):
        return []


# Eventos disruptivos: a nota/trilha cala nestes instantes (o foley fica).
TIPOS_CORTE_TRILHA_M4 = frozenset({"chicote", "corte"})


def cortes_trilha_m4(destino, duracao_total: float | None = None) -> list[float]:
    """Instantes de corte da trilha vindos dos eventos disruptivos do M4.

    Le os eventos de `eventos_sonoplastia_m4` (respeitando
    `DRAMAMUSE_SONOPLASTIA=0` e a ausencia de ASS) e devolve, ordenados e
    sem repetir, os `tempo_s` dos eventos de tipo `"chicote"` ou `"corte"`
    dentro de `(0, duracao_total)`. Aceita evento-objeto ou dict. Sem
    evento disruptivo devolve `[]`: o chamador passa vazio/None ao
    `filtro_audio` e o grafo sai exatamente como antes.
    """
    total: float | None = None
    if duracao_total is not None:
        try:
            total = float(duracao_total)
        except (TypeError, ValueError):
            return []
        if not math.isfinite(total) or total <= 0:
            return []
    cortes: list[float] = []
    for evento in eventos_sonoplastia_m4(destino, duracao_total):
        if isinstance(evento, dict):
            tipo = str(evento.get("tipo") or "")
            tempo = evento.get("tempo_s")
        else:
            tipo = str(getattr(evento, "tipo", "") or "")
            tempo = getattr(evento, "tempo_s", None)
        if tipo not in TIPOS_CORTE_TRILHA_M4:
            continue
        if isinstance(tempo, bool) or not isinstance(tempo, (int, float)):
            continue
        t = float(tempo)
        if math.isfinite(t) and t > 0 and (total is None or t < total):
            cortes.append(round(t, 3))
    return sorted(set(cortes))


def preparar_sonoplastia_m4(destino, duracao_total: float) -> str | None:
    """Premix WAV único do foley do episódio; None quando não há o que mixar.

    O arquivo fica numa pasta temporária ao lado do destino (nunca em /tmp) e
    deve ser apagado pelo chamador com `limpar_sonoplastia` ao fim do ffmpeg.
    """
    from . import sonoplastia

    eventos = eventos_sonoplastia_m4(destino, duracao_total)
    if not eventos:
        return None
    pasta = os.path.dirname(os.path.abspath(os.fspath(destino)))
    temporaria = os.path.join(pasta, ".sonoplastia-tmp")
    os.makedirs(temporaria, exist_ok=True)
    caminho = os.path.join(temporaria, "sonoplastia_mix.wav")
    try:
        return sonoplastia.escrever_mix(eventos, caminho, float(duracao_total))
    except (OSError, ValueError):
        return None


def limpar_sonoplastia(caminho_wav: str | None) -> None:
    """Apaga o premix de `preparar_sonoplastia_m4` e a pasta temporária."""
    if not caminho_wav:
        return
    import logging

    log = logging.getLogger(__name__)
    pasta = os.path.dirname(os.path.abspath(caminho_wav))
    try:
        os.remove(caminho_wav)
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("limpar_sonoplastia: falha ao remover %s: %s", caminho_wav, exc)
    try:
        os.rmdir(pasta)
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("limpar_sonoplastia: pasta %s mantida (%s)", pasta, exc)


def filtro_audio(total: float, *, drop_s: float | None = None,
                 voz_eq: bool | None = None,
                 idx_voz: int = 1, idx_trilha: int = 2,
                 loudnorm: str | None = None,
                 sonoplastia_wav: str | None = None,
                 idx_sonoplastia: int | None = None,
                 cortes_trilha_s: list[float] | None = None) -> str:
    """Trilha em loop com fades e ducking suave: a voz comprime a musica (sidechain),
    que desce durante a fala e respira nas pausas entre cenas. Mix no fim.

    silenceremove antes do loop: faixas como ghostpocalypse tem descansos mudos
    no meio. A pausa da narracao que cai em cima fica abaixo de -45 dB e o
    verificar reprova. O corte continua o mesmo do verificar; o descanso sai.
    `drop_s` (entrada da virada) abaixa a trilha por `DROP_TRILHA_S` antes do
    instante e devolve o volume no proprio instante, sem cortar a faixa.
    `voz_eq` (ou `DRAMAMUSE_VOZ_EQ=1`) aplica EQ grave, compressor e ambiencia
    sutil na voz antes do ducking e do mix.
    `idx_voz`/`idx_trilha` deixam o renderer Remotion entrar com o audio do mp4
    (indice 0) e a trilha (indice 1); `loudnorm` emenda a normalizacao na mesma
    passada quando o chamador precisa de video e audio num encode so.
    `sonoplastia_wav` (premix de `preparar_sonoplastia_m4`) entra como entrada
    extra ao lado da voz/trilha — índice `idx_sonoplastia` (padrao: logo apos
    trilha/voz) — mixada sem normalizar, antes do `loudnorm`: o foley respeita
    a voz duckada em vez de furar o ducking. Sem o wav, o grafo é o de sempre.
    `cortes_trilha_s` (instantes em `(0, total)`) aplica
    `desenho_som.filtro_corte_nota` na cadeia `[trilha]`, alem do `drop_s`,
    interrompendo trilha/nota no instante exato do corte; sem ele (ou sem
    tempo valido), o grafo e 100% o de sempre.
    """
    aplicar_eq = voz_eq_ativa() if voz_eq is None else bool(voz_eq)
    fim = max(total - 1.5, 0)
    drop = ""
    if drop_s is not None and math.isfinite(drop_s) and 0 < drop_s <= total:
        inicio = max(0.0, drop_s - DROP_TRILHA_S)
        ganho = 10 ** (DROP_TRILHA_DB / 20)
        # `eval=frame` avalia o volume uma vez por bloco de amostras e reaproveita o
        # valor no bloco inteiro; com blocos longos o inicio do drop chega deslocado
        # (para frente) e o ganho nao entra no instante certo. `asetnsamples` quebra
        # o fluxo em blocos de 441 amostras, que a 44100 Hz sao exatamente 10 ms, de
        # modo que a janela do drop comeca (e volta) com no maximo 10 ms de atraso.
        # `gte*lt` (e nao `between`, que e inclusivo nos dois extremos) devolve o
        # volume no exato instante do boom, sem estender o drop um bloco adiante.
        drop = (f",asetnsamples=n=441:p=0,volume=volume='if(gte(t,{inicio:.3f})*"
                f"lt(t,{drop_s:.3f}),{ganho:.6f},1)':eval=frame")
    cortes_validos = [float(c) for c in (cortes_trilha_s or [])
                      if isinstance(c, (int, float)) and not isinstance(c, bool)
                      and math.isfinite(float(c)) and 0 < float(c) < total]
    corte_trilha = ""
    if cortes_validos:
        filtro_corte = desenho_som.filtro_corte_nota(cortes_validos)
        if filtro_corte:
            corte_trilha = f",{filtro_corte}"
    cadeia_voz = f"{FILTRO_VOZ_EQ}," if aplicar_eq else ""
    grafo = (
        f"[{idx_trilha}:a]silenceremove=start_periods=1:start_duration=0.2:start_threshold=-35dB:"
        "stop_periods=-1:stop_duration=0.25:stop_threshold=-35dB,"
        "volume=0.5,aloop=loop=-1:size=2e9,aformat=fltp:44100:stereo,"
        f"afade=t=in:d={FADE_IN_TRILHA_S:g},afade=t=out:st={fim:.3f}:d=1.5"
        f"{drop}{corte_trilha}[trilha];"
        f"[{idx_voz}:a]{cadeia_voz}aformat=fltp:44100:stereo,asplit=2[voz][sc];"
        "[trilha][sc]sidechaincompress=threshold=0.02:ratio=6:attack=300:release=1500[duck];"
        "[voz][duck]amix=inputs=2:duration=first:normalize=0"
    )
    if sonoplastia_wav and os.path.isfile(sonoplastia_wav):
        idx_sono = (idx_sonoplastia if idx_sonoplastia is not None
                    else max(idx_voz, idx_trilha) + 1)
        grafo = (f"{grafo}[mix];"
                 f"[{idx_sono}:a]aresample=48000,aformat=fltp:48000:stereo[sonop];"
                 "[mix][sonop]amix=inputs=2:duration=first:normalize=0")
        if loudnorm:
            return f"{grafo}[premix];[premix]{loudnorm}[a]"
        return f"{grafo}[a]"
    if loudnorm:
        return f"{grafo}[mix];[mix]{loudnorm}[a]"
    return f"{grafo}[a]"


# --- SFX (OIT-78): banco CC0 em assets/sfx, mix antes do loudnorm ---

SFX_CORTE_MIN_S = 0.5      # corte mais curto que isso nao merece whoosh
SFX_WHOOSH_MAX = 4         # no maximo 4 whooshes por video
SFX_WHOOSH_GAP_S = 6.0     # e nunca dois em menos de 6 s
SFX_CONFLITO_S = 0.5       # whoosh colado no boom vira lama: o boom fica sozinho
SFX_VOLUME_WHOOSH_DB = -18.0
SFX_VOLUME_BOOM_DB = -14.0


def calcular_eventos_sfx(cenas_duracoes: list[float],
                         tomadas: list[dict] | None = None,
                         cena_virada: int | None = None) -> list[dict]:
    """Cues de SFX deterministas: whoosh nos cortes, boom na cena da virada.

    Sem `tomadas`, os cortes sao as fronteiras de cena (caminho `montar`); com
    `tomadas`, cada corte que troca de imagem — punch-in na mesma imagem nao
    leva whoosh. O boom fica na entrada de `cena_virada` (a do roteiro; sem ela,
    o padrao de 70% do episodio), nunca numa posicao fixa.
    """
    lista = tomadas or []
    duracoes = ([float(t.get("duracao_s") or 0.0) for t in lista] if lista
                else [float(d) for d in cenas_duracoes])
    entrada_boom = _tempo_da_virada([float(d) for d in cenas_duracoes], cena_virada)
    tem_imagens = bool(lista) and all(
        isinstance(t.get("imagem"), str) and t["imagem"] for t in lista)
    eventos: list[dict] = []
    tempo = 0.0
    ultimo_whoosh: float | None = None
    for indice, dur in enumerate(duracoes):
        tempo += dur
        if indice + 1 >= len(duracoes):
            continue  # o fim do video nao e corte
        if tem_imagens and lista[indice + 1].get("imagem") == lista[indice].get("imagem"):
            continue  # punch-in na mesma imagem: sem whoosh
        if len([e for e in eventos if e["tipo"] == "whoosh"]) >= SFX_WHOOSH_MAX:
            continue
        if tempo <= SFX_CORTE_MIN_S:
            continue
        if entrada_boom is not None and abs(tempo - entrada_boom) <= SFX_CONFLITO_S:
            continue
        if ultimo_whoosh is not None and tempo - ultimo_whoosh < SFX_WHOOSH_GAP_S:
            continue
        eventos.append({"tipo": "whoosh", "tempo_s": round(tempo, 3),
                        "volume_db": SFX_VOLUME_WHOOSH_DB})
        ultimo_whoosh = tempo
    if entrada_boom is not None and entrada_boom > 0:
        eventos.append({"tipo": "impact_boom", "tempo_s": round(entrada_boom, 3),
                        "volume_db": SFX_VOLUME_BOOM_DB})
    eventos.sort(key=lambda e: (e["tempo_s"], e["tipo"] != "impact_boom"))
    return eventos


def filtro_sfx_audio(eventos_sfx: list[dict],
                     idx_base: int) -> tuple[list[str], str, int]:
    """Entradas `-i` e grafo de filtro que misturam os SFX na faixa `idx_base`.

    Devolve `(argumentos_de_entrada, grafo, proximo_indice)`. O grafo termina em
    `[aout]`, a uma passada de loudnorm do arquivo final; o whoosh/boom entra
    adiantado com `adelay` e o `amix` nao normaliza (senao a voz abaixaria).
    `idx_base` e a entrada do audio base; os SFX entram logo depois dela.
    """
    entradas: list[str] = []
    partes: list[str] = []
    idx = idx_base + 1
    rotulos: list[str] = []
    for numero, evento in enumerate(eventos_sfx):
        tipo = str(evento.get("tipo") or "")
        caminho = SFX_BOOM if tipo == "impact_boom" else SFX_WHOOSH
        if not os.path.isfile(caminho):
            continue  # banco ausente: o video sai sem SFX, nunca quebra o render
        entradas += ["-i", caminho]
        atraso = max(0, int(round(float(evento.get("tempo_s") or 0.0) * 1000)))
        volume = float(evento.get("volume_db", SFX_VOLUME_WHOOSH_DB))
        rotulo = f"sfx{numero}"
        partes.append(f"[{idx}:a]aresample=48000,aformat=fltp:48000:stereo,"
                      f"adelay={atraso}|{atraso},volume={volume:g}dB[{rotulo}]")
        rotulos.append(rotulo)
        idx += 1
    if not partes:
        return [], "", idx_base
    partes.append(f"[{idx_base}:a]aformat=fltp:48000:stereo[base]")
    mistura = "".join(f"[{r}]" for r in rotulos)
    partes.append(f"[base]{mistura}amix=inputs={len(rotulos) + 1}:duration=first:"
                  "normalize=0[aout]")
    return entradas, ";".join(partes), idx


def _sfx_ligado(usar_sfx: bool | None = None) -> bool:
    """SFX no perfil com tomadas por padrao; `DRAMAMUSE_SFX=0` desliga de vez."""
    valor = (os.environ.get("DRAMAMUSE_SFX") or "").strip().lower()
    if valor in ("0", "false", "off", "no", "nao"):
        return False
    if bool(usar_sfx) or valor in ("1", "true", "on", "yes", "sim"):
        return True
    return bool(perfil_ativo().tomadas)


def _grafo_sfx(eventos: list[dict], idx_base: int,
               loudnorm: str) -> tuple[list[str], str | None]:
    """`(entradas, filter_complex)` da passada final; `([], None)` sem SFX."""
    entradas, grafo, _ = filtro_sfx_audio(eventos, idx_base)
    if not grafo:
        return [], None
    return entradas, f"{grafo};[aout]{loudnorm}[a]"


def _exigir_bgm(bgm: str | None) -> None:
    """Trilha escolhida tem de existir no render; None e o episodio sem trilha."""
    if bgm is not None and not os.path.isfile(bgm):
        raise RuntimeError(f"trilha {os.path.basename(bgm)}: arquivo ausente no render")


def _exigir_capa(capa_jpg: str | None) -> None:
    """Capa escolhida tem de existir no render; None e o video sem capa."""
    if capa_jpg is not None and not os.path.isfile(capa_jpg):
        raise RuntimeError(f"capa {os.path.basename(capa_jpg)}: arquivo ausente no render")


def _entrada_da_capa(capa_jpg: str | None) -> list[str]:
    """`-i` do still da capa na passada final; vazio quando o video nao tem capa."""
    if capa_jpg is None:
        return []
    _exigir_capa(capa_jpg)
    return ["-i", capa_jpg]


def _filtro_final_com_capa(ass: str, idx_capa: int) -> str:
    """Cadeia `[0:v]` da passada final: legenda e, por cima, a capa do frame 0.

    O overlay entra DEPOIS do `ass`, igual a passada extra de
    `capa.queimar_no_frame0` que ele substitui: nos primeiros
    `capa.CAPA_INICIO_S` s a capa cobre a legenda e depois a cena fica limpa.
    `lt(n, ...)` nao insere frame, entao a duracao continua a do video base.
    """
    from . import capa

    quadros = max(1, round(capa.CAPA_INICIO_S * FPS))
    return (
        f"[0:v]{filtro_ass(ass)}[vleg];"
        f"[{idx_capa}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,"
        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[c];"
        f"[vleg][c]overlay=enable='lt(n,{quadros})':format=auto,"
        f"{FILTRO_COR_BT709}[v]"
    )


@_limitar
def montar(imagens: list[str], audio: str, ass: str, saida: str,
           durs: list[float], bgm: str | None = None,
           usar_sfx: bool = False, cena_virada: int | None = None,
           capa: str | None = None) -> str:
    _exigir_bgm(bgm)
    _exigir_capa(capa)
    # Import tardio: `capa` importa este modulo no topo (`ARGS_COR_BT709`), e
    # `gradacao` importa `capa` para pousar a escala no creme do canal.
    from . import gradacao

    assert len(imagens) == len(durs), "uma duracao de fala por imagem"
    cena_virada = _resolver_virada(cena_virada, len(durs))
    segs: list[str] = []
    temp_gradacao = ""
    try:
        # Copia graduada em /tmp: o PNG pago (sha256 no `recuperacao.json`) nao muda.
        graduadas, temp_gradacao = gradacao.graduadas(imagens)
        comandos: list[list[str]] = []
        for i, img in enumerate(imagens):
            img = graduadas.get(img) or img
            seg = f"{saida}.seg{i}.mp4"
            frames = max(1, int(durs[i] * FPS))
            # zoom suave: upscale 2x antes do zoompan (o tremido vinha de zoom em 720p);
            # alterna aproximar/afastar por cena
            if i % 2 == 0:
                zoom = f"z='1+0.12*on/{frames}'"
            else:
                zoom = f"z='1.12-0.12*on/{frames}'"
            filtro = ("scale=2160:3840:force_original_aspect_ratio=increase,"
                      "crop=2160:3840,"
                      f"zoompan={zoom}:d={frames}:"
                      "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                      f"s={W}x{H}:fps={FPS}")
            if cena_virada is not None and i == cena_virada - 1:  # uma imagem por cena
                filtro += f",fade=t=in:st=0:d={FADEOUT_REVIRAVOLTA_S:g}"
            segs.append(seg)
            comandos.append(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                             "-vf", filtro, "-frames:v", str(frames),
                             "-c:v", "libx264", "-pix_fmt", "yuv420p", seg])
        _rodar_segmentos(comandos)
        lista = f"{saida}.lista.txt"
        with open(lista, "w") as f:
            for s in segs:  # ordem [0..n-1], apesar do render paralelo (OIT-79)
                f.write(linha_concat(s))
        video = f"{saida}.video.mp4"
        _rodar(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                "-i", lista, "-c", "copy", video])
        # audio: narracao + trilha com ducking suave pela voz
        if bgm is not None:
            _exigir_bgm(bgm)
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-i", bgm, "-filter_complex",
                    filtro_audio(sum(durs), drop_s=_tempo_da_virada(list(durs), cena_virada)),
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", f"{saida}.av.mp4"])
        else:
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", f"{saida}.av.mp4"])
        # passada final: legenda + loudnorm (+ SFX opt-in, sempre antes do loudnorm)
        eventos = (calcular_eventos_sfx(list(durs), cena_virada=cena_virada)
                   if _sfx_ligado(usar_sfx) else [])
        loudnorm = "loudnorm=I=-14:TP=-1.5:LRA=11"
        entradas_sfx, grafo = _grafo_sfx(eventos, 0, loudnorm)
        entrada_capa = _entrada_da_capa(capa)
        comando = ["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                   *entradas_sfx, *entrada_capa]
        if entrada_capa:
            # Legenda + capa na mesma passada final: um encode, nao dois.
            video = _filtro_final_com_capa(ass, 1 + len(entradas_sfx) // 2)
            audio = grafo or f"[0:a]{loudnorm}[a]"
            comando += ["-filter_complex", f"{video};{audio}",
                        "-map", "[v]", "-map", "[a]"]
        else:
            comando += ["-vf", marcar_bt709(filtro_ass(ass))]
            if grafo:
                comando += ["-filter_complex", grafo, "-map", "0:v", "-map", "[a]"]
            else:
                comando += ["-af", loudnorm]
        r = _executar([*comando, *ARGS_MP4_FINAL, saida],
                      capture_output=True, text=True)
        if r.returncode != 0:
            if os.path.exists(saida):
                os.remove(saida)
            raise RuntimeError(f"falha ao queimar legenda/loudnorm (libass?): {r.stderr.strip()[-300:]}")
        return saida
    except TimeoutError:
        if os.path.exists(saida):
            os.remove(saida)
        raise
    finally:
        for p in segs + [f"{saida}.lista.txt", f"{saida}.video.mp4", f"{saida}.av.mp4"]:
            if os.path.exists(p):
                os.remove(p)
        gradacao.limpar(temp_gradacao)


# --- perfil com tomadas (en_folclore): cortes de 1,8 s ao teto, media < 4,5 s ---

MOVIMENTOS = ("zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "hold_drift")
# Tomada que repete a imagem da anterior: punch-in de 1,45 a 1,52, centrado no
# terco esquerdo, no direito ou no centro. Pan na mesma imagem voltaria pelo
# mesmo caminho; o corte tem de fechar o enquadramento.
MOVIMENTOS_CONTINUACAO = ("punch_esquerda", "punch_direita", "punch_centro")
# Cartela de texto nao recebe camera: o quadro inteiro, parado, do inicio ao fim.
MOVIMENTO_ESTATICO = "estatico"
PUNCH_ZOOM = (1.45, 1.52)
MIN_TOMADA_FRAMES = 54   # 1,8 s (nome do OIT-74; TOMADA_MIN_FRAMES fica como alias)
TOMADA_MIN_FRAMES = MIN_TOMADA_FRAMES
# `TOMADA_MAX_FRAMES` (120 = 4,0 s), `TOMADA_ALVO_FRAMES` (105 = 3,5 s),
# `GANCHO_PRIMEIRO_CORTE_FRAMES` (60 = 2,0 s) e `GANCHO_FIM_FRAMES` (105 = 3,5 s)
# vem de `contrato.py`, para o planejador e `limites_tomadas` usarem a mesma fonte.
# A mesma imagem aceita 1 movimento comum + os punches de continuacao; passar
# disso obrigaria a repetir punch (o zoom voltaria) no meio da mesma imagem.
GANCHO_PLANOS_POR_IMAGEM = 1 + len(MOVIMENTOS_CONTINUACAO)
# Modo modelado: a ancora do viral abre planos de 1,0 s ao teto por tomada.
MIN_TOMADA_MODELADO_FRAMES = 30  # 1,0 s
# O corte de ancora so desliza para uma fronteira de palavra a menos de 0,4 s.
ANCORA_RAIO_FRAMES = 12
# Edicao de impacto (Experimento Fase 1, DRAMAMUSE_EDICAO_IMPACTO=1):
# cortes mais curtos nos primeiros 10 s, revelacao em dois tempos no gancho
# (close fechado -> cena aberta), micro-shake e flash preto de 2 frames na virada.
IMPACTO_GANCHO_PRIMEIRO_CORTE_FRAMES = 45   # 1,5 s
IMPACTO_GANCHO_SEGUNDO_CORTE_FRAMES = 90    # 3,0 s
IMPACTO_JANELA_RAPIDA_FRAMES = 300          # 10,0 s
IMPACTO_TOMADA_MAX_FRAMES = 54              # 1,8 s
IMPACTO_FLASH_FRAMES = 2


def edicao_impacto_ativa() -> bool:
    """Ativa a edicao de impacto quando `DRAMAMUSE_EDICAO_IMPACTO` e verdadeiro."""
    return os.getenv("DRAMAMUSE_EDICAO_IMPACTO", "").strip().lower() in {
        "1", "true", "sim", "on",
    }


def _distribuir(total: int, partes: int, pesos: list[float] | None = None) -> list[int]:
    """Divide `total` em `partes` inteiros >= 0 pelo metodo do maior resto."""
    if partes <= 0:
        return []
    pesos = pesos or [1.0] * partes
    soma = float(sum(pesos)) or 1.0
    brutos = [total * p / soma for p in pesos]
    fatias = [int(b) for b in brutos]
    resto = total - sum(fatias)
    ordem = sorted(range(partes), key=lambda i: brutos[i] - fatias[i], reverse=True)
    for i in ordem[:resto]:
        fatias[i] += 1
    return fatias


def _limites_de_palavra(marcas_cena: list[dict] | None, dur_cena_s: float,
                        total_frames: int) -> list[int]:
    """Fronteiras de palavra da cena em frames (comeco e fim de cada palavra)."""
    if not marcas_cena or dur_cena_s <= 0:
        return []
    limites = set()
    for marca in marcas_cena:
        if not isinstance(marca, dict):
            continue
        for chave in ("start_ms", "end_ms"):
            ms = marca.get(chave)
            if not isinstance(ms, (int, float)) or isinstance(ms, bool):
                continue
            frame = int(round((float(ms) / 1000.0) / dur_cena_s * total_frames))
            if 0 < frame < total_frames:
                limites.add(frame)
    return sorted(limites)


def _equilibrar_piso(quadros: list[int], piso: int) -> list[int]:
    """Tira frames dos segmentos mais longos ate nenhum ficar abaixo do piso."""
    quadros = list(quadros)
    while True:
        curtos = [i for i, q in enumerate(quadros) if q < piso]
        if not curtos:
            return quadros
        alvo = curtos[0]
        doadores = [j for j in range(len(quadros)) if quadros[j] - piso > 0]
        if not doadores:
            return quadros
        doador = max(doadores, key=lambda j: (quadros[j] - piso, -j))
        move = min(piso - quadros[alvo], quadros[doador] - piso)
        quadros[doador] -= move
        quadros[alvo] += move


def _distribuir_ancoras(total_frames: int, tomadas_cena: list,
                        piso: int = MIN_TOMADA_FRAMES,
                        marcas_cena: list[dict] | None = None,
                        dur_cena_s: float = 0.0) -> list[int]:
    """Frames de cada tomada da cena cortando onde o roteiro pos a ancora (OIT-74).

    `ancora` de uma imagem e onde ela comeca dentro da cena (0.0 = frame 0). Com
    duas ancoras 0.0/0.35 o primeiro plano fica com 35% da cena. Ancora fora de
    ordem, repetida ou so uma tomada caem no `_distribuir` de sempre: o plano
    nunca fica pior do que era por causa de um roteiro torto.
    """
    n = len(tomadas_cena)
    if n <= 1:
        return _distribuir(total_frames, n)
    ancoras = []
    for tomada in tomadas_cena:
        try:
            ancoras.append(float(getattr(tomada, "ancora", 0.0)))
        except (TypeError, ValueError):
            return _distribuir(total_frames, n)
    if (any(not 0.0 <= a < 1.0 for a in ancoras)
            or any(b <= a for a, b in zip(ancoras, ancoras[1:], strict=False))
            or ancoras[1] <= 0.0):
        return _distribuir(total_frames, n)
    cortes = [int(round(a * total_frames)) for a in ancoras[1:]]
    if marcas_cena and dur_cena_s > 0:
        limites = _limites_de_palavra(marcas_cena, dur_cena_s, total_frames)
        ajustados = []
        for corte in cortes:
            perto = [lim for lim in limites
                     if abs(lim - corte) <= ANCORA_RAIO_FRAMES]
            ajustados.append(min(perto, key=lambda lim: (abs(lim - corte), lim))
                             if perto else corte)
        cortes = ajustados
    if (len(set(cortes)) != len(cortes)
            or any(b <= a for a, b in zip(cortes, cortes[1:], strict=False))
            or any(not 0 < c < total_frames for c in cortes)):
        return _distribuir(total_frames, n)
    quadros = [cortes[0]]
    quadros += [b - a for a, b in zip(cortes, cortes[1:], strict=False)]
    quadros.append(total_frames - cortes[-1])
    if any(q < piso for q in quadros):
        if total_frames < n * piso:
            return _distribuir(total_frames, n)
        quadros = _equilibrar_piso(quadros, piso)
    return quadros


def _n_tomadas(duracoes: list[float], total: float, teto: int = 44) -> list[int]:
    """Tomadas por cena: ~1 a cada 3,5 s, no minimo para nenhuma passar do teto
    por tomada e no maximo para nenhuma ficar abaixo do piso de 1,8 s.
    `teto` padrao = teto do contrato v2.4 (44); perfis curtos podem passar menos."""
    import math

    piso = [max(1, math.ceil(d * FPS / TOMADA_MAX_FRAMES)) for d in duracoes]
    teto_cena = [max(1, math.floor(d * FPS / MIN_TOMADA_FRAMES)) for d in duracoes]
    alvo = min(teto, max(12, math.ceil(total * FPS / TOMADA_ALVO_FRAMES)))
    alvo = max(alvo, sum(piso))
    alvo = min(alvo, sum(teto_cena))
    n = [min(teto_cena[i], max(piso[i], round(alvo * d / total)))
         for i, d in enumerate(duracoes)]
    while sum(n) < alvo and any(n[i] < teto_cena[i] for i in range(len(n))):
        n[max((i for i in range(len(n)) if n[i] < teto_cena[i]),
              key=lambda i: duracoes[i] / (n[i] + 0.5))] += 1
    while sum(n) > alvo and any(n[i] > piso[i] for i in range(len(n))):
        n[max((i for i in range(len(n)) if n[i] > piso[i]),
              key=lambda i: n[i] * TOMADA_ALVO_FRAMES / FPS - duracoes[i])] -= 1
    return n


def _ancoras_do_roteiro(imagens: list[str], n_cenas: int,
                        imagens_por_cena: list[int] | None = None
                        ) -> list[list[float]] | None:
    """Ancoras do `roteiro.json` que mora na mesma pasta das imagens.

    O pipeline passa as cenas em memoria (`cenas=`) mas nao as ancoras; o arquivo
    do episodio e a fonte das ancoras que o LLM ja escreveu. No modo modelado
    `imagens_por_cena` diz quantas imagens cada cena tem; sem ele vale o par do
    EN. Qualquer divergencia (nome, ordem, contagem, ancora invalida) desliga o
    recurso e o plano sai como antes: ler o roteiro nunca e motivo para falhar
    o render.
    """
    por_cena = list(imagens_por_cena) if imagens_por_cena is not None else [2] * n_cenas
    if (not imagens or n_cenas <= 0 or len(por_cena) != n_cenas
            or any(q < 1 for q in por_cena) or len(imagens) != sum(por_cena)):
        return None
    pasta = os.path.dirname(os.path.abspath(imagens[0]))
    try:
        with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return None
    cenas = dados.get("cenas") if isinstance(dados, dict) else None
    if not isinstance(cenas, list) or len(cenas) != n_cenas:
        return None
    ancoras: list[list[float]] = []
    deslocamento = 0
    for i, cena in enumerate(cenas):
        imgs = cena.get("imagens") if isinstance(cena, dict) else None
        if not isinstance(imgs, list) or len(imgs) != por_cena[i]:
            return None
        esperado = [f"imagem-{deslocamento + j + 1:02d}.png"
                    for j in range(por_cena[i])]
        if [os.path.basename(p)
                for p in imagens[deslocamento:deslocamento + por_cena[i]]] != esperado:
            return None
        valores = []
        for img in imgs:
            valor = img.get("ancora") if isinstance(img, dict) else None
            if not isinstance(valor, (int, float)) or isinstance(valor, bool):
                return None
            if not 0.0 <= float(valor) < 1.0:
                return None
            valores.append(float(valor))
        ancoras.append(valores)
        deslocamento += por_cena[i]
    return ancoras


def _ancoras_modelado(ancoras: list[float] | None) -> list[float] | None:
    """Ancoras do modo modelado: primeira 0.0, depois estritamente crescentes."""
    if not isinstance(ancoras, list) or not ancoras:
        return None
    valores = []
    for valor in ancoras:
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            return None
        numero = float(valor)
        if not math.isfinite(numero) or not 0.0 <= numero < 1.0:
            return None
        valores.append(numero)
    if valores[0] != 0.0:
        return None
    if any(b <= a for a, b in zip(valores, valores[1:], strict=False)):
        return None
    return valores


def _partes_modelado(frames: int, ancoras: list[float] | None) -> list[tuple[int, int]]:
    """(indice da imagem, frames) de cada tomada no ritmo do viral.

    Cada ancora abre o plano da sua imagem ate a proxima ancora, escalado pela
    duracao real da cena. Intervalo abaixo de 1,0 s junta com a tomada anterior
    (o plano curto nao vira corte) e intervalo acima do teto por tomada vira mais
    de uma tomada da mesma imagem, com punch-in na continuacao.
    """
    valores = _ancoras_modelado(ancoras)
    if valores is None:
        raise ValueError("ancoras ausentes ou invalidas no roteiro modelado")
    if frames <= 0:
        raise ValueError("cena sem frames")
    cortes = [int(round(a * frames)) for a in valores[1:]]
    quadros = [cortes[0]] if cortes else []
    quadros += [b - a for a, b in zip(cortes, cortes[1:], strict=False)]
    quadros.append(frames - cortes[-1] if cortes else frames)
    pares = [(indice, quadro) for indice, quadro in enumerate(quadros) if quadro > 0]
    while len(pares) > 1:
        curto = next(((i, q) for i, (_imagem, q) in enumerate(pares)
                      if q < MIN_TOMADA_MODELADO_FRAMES), None)
        if curto is None:
            break
        indice, quadro = curto
        if indice > 0:
            anterior, soma = pares[indice - 1]
            pares[indice - 1] = (anterior, soma + quadro)
            del pares[indice]
        else:
            seguinte, soma = pares[1]
            pares[1] = (seguinte, quadro + soma)
            del pares[0]
    tomadas: list[tuple[int, int]] = []
    for indice, quadro in pares:
        if quadro <= TOMADA_MAX_FRAMES:
            tomadas.append((indice, quadro))
            continue
        partes = math.ceil(quadro / TOMADA_MAX_FRAMES)
        tomadas += [(indice, fatia) for fatia in _distribuir(quadro, partes)]
    return tomadas


def _ancoras_de_corte(ancoras: list[float] | None) -> list[float] | None:
    """Duas ancoras crescentes em [0, 1). Qualquer outra forma desliga o corte."""
    if not ancoras or len(ancoras) != 2:
        return None
    if any(isinstance(a, bool) or not isinstance(a, (int, float)) for a in ancoras):
        return None
    inicio, troca = float(ancoras[0]), float(ancoras[1])
    if not (0.0 <= inicio < 1.0 and 0.0 < troca < 1.0 and troca > inicio):
        return None
    return [inicio, troca]


def _faixa_de_tomadas(quadros: int) -> tuple[int, int] | None:
    """Minimo e maximo de tomadas de 1,8 s ao teto (`TOMADA_MAX_FRAMES`) que somam `quadros`, ou None."""
    if quadros <= 0:
        return None
    kmin = math.ceil(quadros / TOMADA_MAX_FRAMES)
    kmax = math.floor(quadros / TOMADA_MIN_FRAMES)
    if kmin > kmax:
        return None
    return kmin, kmax


def _partes_da_cena(frames: int, quantas: int, ancoras: list[float] | None,
                    marcas_cena: list[dict] | None, dur_cena_s: float) -> list[tuple[int, int]]:
    """(indice da imagem, frames) de cada tomada.

    A segunda ancora e o corte. A primeira imagem vai do inicio da cena ate
    esse corte, mesmo quando a ancora dela nao e zero. Cada lado vira tomadas
    iguais da mesma imagem. Um lado abaixo de 1,8 s recusa, sem pedir frames
    ao outro lado. Sem ancora valida, a cena alterna as duas imagens.
    """
    padrao = [(j % 2, fatia) for j, fatia in enumerate(_distribuir(frames, quantas))]
    valores = _ancoras_de_corte(ancoras)
    if valores is None or frames <= 0:
        return padrao
    corte = int(round(valores[1] * frames))
    intervalos = [corte, frames - corte]
    faixas: list[list[int]] = []
    for quadros in intervalos:
        limites = _faixa_de_tomadas(quadros)
        if limites is None:
            raise ValueError(
                f"ancora {valores[1]:.2f} deixa {quadros / FPS:.2f}s, "
                f"abaixo de {TOMADA_MIN_FRAMES / FPS:g}s")
        kmin, kmax = limites
        faixas.append([quadros, kmin, kmax, kmin])
    cabe_numa_tomada = all(
        TOMADA_MIN_FRAMES <= quadros <= TOMADA_MAX_FRAMES for quadros in intervalos)
    if cabe_numa_tomada and quantas == len(valores):
        tomadas = [types.SimpleNamespace(ancora=a) for a in valores]
        plano = _distribuir_ancoras(frames, tomadas, MIN_TOMADA_FRAMES,
                                    marcas_cena=marcas_cena, dur_cena_s=dur_cena_s)
        if (len(plano) == quantas and min(plano) >= MIN_TOMADA_FRAMES
                and max(plano) <= TOMADA_MAX_FRAMES
                and all(abs(fatia - bruto) <= ANCORA_RAIO_FRAMES
                        for fatia, bruto in zip(plano, intervalos, strict=True))):
            return [(indice, fatia) for indice, fatia in enumerate(plano)]
    alvo = max(quantas, sum(faixa[3] for faixa in faixas))
    alvo = min(alvo, sum(faixa[2] for faixa in faixas))
    while sum(faixa[3] for faixa in faixas) < alvo:
        indice = max((i for i, faixa in enumerate(faixas) if faixa[3] < faixa[2]),
                     key=lambda i: faixas[i][0] / (faixas[i][3] + 0.5))
        faixas[indice][3] += 1
    partes: list[tuple[int, int]] = []
    for imagem, faixa in enumerate(faixas):
        for fatia in _distribuir(faixa[0], faixa[3]):
            partes.append((imagem, fatia))
    return partes


def camera_da_cena(cena: dict, *, gancho: bool = False, final: bool = False) -> str:
    """Direção de câmera por emoção explícita ou estilo de voz já presente no EN.

    A primeira tomada abre com gancho; a última cena fecha em pull-back. Texto
    desconhecido mantém o Ken Burns original, sem interpretar falas como ordens.
    """
    if gancho:
        return "gancho"
    if final:
        return "revelacao"
    texto = " ".join(str(cena.get(k) or "") for k in ("emocao", "estilo_voz"))
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    palavras = set(re.findall(r"[a-z]+", texto))
    if palavras & {"revelacao", "revelation", "reveal", "final", "ending"}:
        return "revelacao"
    if palavras & {"tensao", "choque", "medo", "tension", "tense", "shock",
                   "shocked", "fear", "fearful", "panic", "panicked", "terrified"}:
        return "tensao"
    return "neutra"


def _escolher_movimento(catalogo: tuple[str, ...], rot: int, nome: str,
                        ultimo: str | None,
                        usados: set[tuple[str, str]]) -> tuple[str, int]:
    """Primeiro movimento da rotacao que nao repete o anterior nem o par imagem/movimento.

    A rotacao avanca de um em um no indice global: voltar ao tamanho do catalogo
    local (3 punches) prendia o plano inteiro nos mesmos 3 movimentos sempre que
    uma ancora curta enchia a cena de continuacoes.
    Se o catalogo da tomada esgotar (mais tomadas seguidas da mesma imagem do que
    punches), completa com `MOVIMENTOS`, mantendo as duas proibicoes.
    """
    for k in range(len(catalogo)):
        candidato = catalogo[(rot + k) % len(catalogo)]
        if candidato != ultimo and (nome, candidato) not in usados:
            return candidato, rot + k + 1
    for candidato in MOVIMENTOS:
        if candidato != ultimo and (nome, candidato) not in usados:
            return candidato, rot + 1
    return next(m for m in catalogo if m != ultimo), rot + 1


def _fatias_do_gancho(quadro: int, piso: int, teto: int,
                      max_planos: int = GANCHO_PLANOS_POR_IMAGEM, *,
                      edicao_impacto: bool = False) -> list[int] | None:
    """Fatias do plano que abre o video: cortes do gancho e o resto pelo teto.

    Devolve `None` quando o gancho nao cabe (plano curto demais, ou a imagem ja
    precisa de mais planos do que os punches de continuacao ou a folga permitem)
    e quem chama mantem o plano de sempre. As fatias somam `quadro`, ficam entre
    `piso` e `teto` e cada corte depois da primeira e punch-in da mesma imagem.
    """
    limite_planos = min(GANCHO_PLANOS_POR_IMAGEM, max_planos)
    if edicao_impacto:
        primeiro = max(IMPACTO_GANCHO_PRIMEIRO_CORTE_FRAMES, piso)
        segundo = max(IMPACTO_GANCHO_SEGUNDO_CORTE_FRAMES, primeiro + piso)
        teto_efetivo = min(teto, max(IMPACTO_TOMADA_MAX_FRAMES, piso))
        cortes = [c for c in (primeiro, segundo) if c <= quadro - piso]
    else:
        teto_efetivo = teto
        cortes = [c for c in (GANCHO_PRIMEIRO_CORTE_FRAMES,
                              max(GANCHO_FIM_FRAMES,
                                  GANCHO_PRIMEIRO_CORTE_FRAMES + piso))
                  if c <= quadro - piso]
    for quantos in range(len(cortes), 0, -1):
        posicoes = cortes[:quantos]
        cabecas = [b - a for a, b in zip([0, *posicoes[:-1]], posicoes, strict=True)]
        if min(cabecas) < piso or max(cabecas) > teto:
            continue
        resto = quadro - posicoes[-1]
        quantas = math.ceil(resto / teto_efetivo)
        if resto < quantas * piso or quantos + quantas > limite_planos:
            continue
        return cabecas + _distribuir(resto, quantas)
    return None


def _com_gancho(partes: list[tuple[int, int]],
                piso: int, *,
                folga: int | None = None,
                edicao_impacto: bool = False) -> list[tuple[int, int]]:
    """Recorta o comeco do video em planos de gancho, sempre na mesma imagem.

    So a imagem que abre a cena 1 ganha cortes (punch-in) antes de a ancora
    trocar de imagem: o plano seguinte continua sendo ela, nunca outra cena.
    Quando `folga` e informada, limita o acrescimo de tomadas a essa folga.
    """
    if not partes or (folga is not None and folga <= 0):
        return partes
    imagem = partes[0][0]
    consumidas = total = 0
    for indice, (imagem_i, quadro) in enumerate(partes):
        if imagem_i != imagem:
            break
        total += quadro
        consumidas = indice + 1
    max_planos = (GANCHO_PLANOS_POR_IMAGEM if folga is None
                  else min(GANCHO_PLANOS_POR_IMAGEM, consumidas + folga))
    fatias = _fatias_do_gancho(total, piso, TOMADA_MAX_FRAMES,
                               max_planos=max_planos,
                               edicao_impacto=edicao_impacto)
    if fatias is None:
        return partes
    return [(imagem, fatia) for fatia in fatias] + list(partes[consumidas:])


def _aplicar_ritmo_impacto(partes: list[list[tuple[int, int]]],
                           piso: int, folga: int) -> list[list[tuple[int, int]]]:
    """Subdivide tomadas longas nos primeiros 10 s respeitando piso, teto e folga."""
    if folga <= 0:
        return partes
    teto_rapido = max(IMPACTO_TOMADA_MAX_FRAMES, piso)
    restante_folga = folga
    acumulado = 0
    resultado: list[list[tuple[int, int]]] = []
    for cena_partes in partes:
        nova_cena: list[tuple[int, int]] = []
        for imagem, quadros in cena_partes:
            if (acumulado < IMPACTO_JANELA_RAPIDA_FRAMES
                    and restante_folga > 0
                    and quadros > teto_rapido
                    and quadros >= 2 * piso):
                n_sub = min(
                    math.ceil(quadros / teto_rapido),
                    quadros // piso,
                    1 + restante_folga,
                    GANCHO_PLANOS_POR_IMAGEM,
                )
                if n_sub > 1:
                    fatias = _distribuir(quadros, n_sub)
                    nova_cena.extend((imagem, f) for f in fatias)
                    restante_folga -= (n_sub - 1)
                    acumulado += quadros
                    continue
            nova_cena.append((imagem, quadros))
            acumulado += quadros
        resultado.append(nova_cena)
    return resultado


def planejar_tomadas(duracoes: list[float], imagens: list[str],
                     ancoras: list[list[float]] | None = None,
                     legenda_cenas: list[list[dict]] | None = None,
                     semente: int = 0, *,
                     cenas: list[dict] | None = None,
                     tomadas_teto: int = 44,
                     cena_virada: int | None = None,
                     imagens_por_cena: list[int] | None = None,
                     cartelas: list[list[bool]] | None = None,
                     edicao_impacto: bool | None = None) -> list[dict]:
    """Plano de tomadas do perfil com tomadas (en_folclore): 2 imagens por cena.
    Sem ancora as imagens alternam. Com ancora cada uma segura o intervalo do
    roteiro, partido em tomadas de 1,8 s ao teto por tomada (`TOMADA_MAX_FRAMES`).
    A mesma imagem so volta com um punch de `MOVIMENTOS_CONTINUACAO` (nunca o
    mesmo da tomada anterior) e nenhum movimento se repete em seguida. Duracao
    em frames exatos de 30 fps, para a soma das tomadas bater com a duracao do
    video (checagem do `--verificar`).

    O gancho (do fim da capa ate `GANCHO_FIM_FRAMES` = 3,5 s, ou 3,8 s quando o
    piso por tomada empurra o segundo corte) corta a imagem que abre o video sem
    trocar de imagem (`_com_gancho`): o publico ve movimento antes de decidir ficar.

    `imagens` em pares por cena; `ancoras` (opcional) traz, por cena, a ancora de
    cada imagem — o corte cai onde o roteiro pos o plano (OIT-74). Sem `ancoras`,
    elas vem do `roteiro.json` da pasta do episodio; sem uma coisa nem outra vale
    a divisao equilibrada de sempre. `legenda_cenas` (marcas de palavra por cena)
    permite encaixar o corte numa fronteira de palavra. `cenas` (opcional) traz o
    roteiro ja em memoria para a camera por emocao (OIT-68); sem ele, a direcao
    de camera nao entra no plano. Devolve
    `[{imagem, duracao_s, movimento, cena, camera?}]`.

    `imagens_por_cena` liga o modo modelado: N imagens por cena, cada ancora abre
    um plano de 1,0 s ao teto por tomada (intervalo menor junta com a tomada
    anterior, maior vira punch-in da mesma imagem). Sem ele, o caminho do EN
    continua exatamente o de sempre.

    `cartelas` (opcional, mesma ordem cena->imagem) marca as imagens de cartela:
    elas saem com `MOVIMENTO_ESTATICO`, sem camera e fora das regras de rotacao
    de movimento.

    `tomadas_teto` e o teto de tomadas do contrato (`contrato.EN_FOLCLORE.tomadas`):
    o ritmo de ~3,5 s num episodio de ~145 s pede ~41 tomadas, entao quem chama
    passa `limites_tomadas(sum(duracoes))[1]`; o padrao de 44 e o teto do contrato
    v2.4. `cena_virada` vem do roteiro e marca a primeira tomada da cena; sem ela,
    vale o padrao de 70%.
    """
    modelado = imagens_por_cena is not None
    por_cena = imagens_por_cena if imagens_por_cena is not None else []
    if modelado:
        if len(por_cena) != len(duracoes):
            raise ValueError("imagens_por_cena e duracoes devem ter o mesmo tamanho")
        if any(isinstance(q, bool) or not isinstance(q, int) or q < 1
               for q in por_cena):
            raise ValueError("imagens_por_cena exige inteiros >= 1")
        if sum(por_cena) != len(imagens):
            raise ValueError("imagens nao batem com a soma de imagens_por_cena")
    else:
        assert len(imagens) == 2 * len(duracoes), \
            "perfil com tomadas exige 2 imagens por cena"
    if cenas is not None and len(cenas) != len(duracoes):
        raise ValueError("cenas e duracoes devem ter o mesmo tamanho")
    imagens_por_cena_efetivo = por_cena if modelado else [2] * len(duracoes)
    plano_cartelas: list[list[bool]] = []
    if cartelas is None and cenas is not None:
        tamanhos = [len(c.get("imagens") or []) for c in cenas]
        if tamanhos == imagens_por_cena_efetivo:
            plano_cartelas = [[str(img.get("tipo") or "") == "cartela"
                               for img in c.get("imagens") or []] for c in cenas]
    elif cartelas is not None and len(cartelas) == len(imagens_por_cena_efetivo) and all(
            isinstance(marcas, list) and len(marcas) == quantidade
            for marcas, quantidade in zip(cartelas, imagens_por_cena_efetivo,
                                          strict=True)):
        plano_cartelas = [[bool(valor) for valor in marcas] for marcas in cartelas]
    virada = _resolver_virada(cena_virada, len(duracoes))
    total = sum(duracoes)
    frames_total = int(round(total * FPS))
    n = [] if modelado else _n_tomadas(duracoes, total, teto=tomadas_teto)
    if ancoras is None:
        ancoras = _ancoras_do_roteiro(imagens, len(duracoes), imagens_por_cena)
    partes: list[list[tuple[int, int]]] = []
    for i, fi in enumerate(_distribuir(frames_total, len(duracoes),
                                       pesos=[float(d) for d in duracoes])):
        marcas = legenda_cenas[i] if legenda_cenas and i < len(legenda_cenas) else None
        da_cena = ancoras[i] if ancoras is not None and i < len(ancoras) else None
        piso = MIN_TOMADA_MODELADO_FRAMES if modelado else TOMADA_MIN_FRAMES
        try:
            if modelado:
                p = _partes_modelado(fi, da_cena)
            else:
                p = _partes_da_cena(fi, n[i], da_cena, marcas, float(duracoes[i]))
        except ValueError as erro:
            raise ValueError(f"cena {i + 1}: {erro}") from erro
        quadros = [fatia for _imagem, fatia in p]
        if quadros and (min(quadros) < piso or max(quadros) > TOMADA_MAX_FRAMES):
            if modelado:
                raise ValueError(
                    f"cena {i + 1}: {duracoes[i]:.2f}s nao divide em tomadas de "
                    f"{piso / FPS:g}-{TOMADA_MAX_FRAMES / FPS:g}s")
            raise ValueError(
                f"cena {i + 1}: {duracoes[i]:.2f}s nao divide em {n[i]} tomada(s) de "
                f"{TOMADA_MIN_FRAMES / FPS:g}-{TOMADA_MAX_FRAMES / FPS:g}s")
        partes.append(p)

    impacto = edicao_impacto_ativa() if edicao_impacto is None else bool(edicao_impacto)
    if partes and partes[0]:
        imagem_abertura = partes[0][0][0]
        cartela_na_abertura = (bool(plano_cartelas)
                               and imagem_abertura < len(plano_cartelas[0])
                               and bool(plano_cartelas[0][imagem_abertura]))
        folga = tomadas_teto - sum(len(p) for p in partes)
        if not cartela_na_abertura and folga > 0:
            piso_abertura = MIN_TOMADA_MODELADO_FRAMES if modelado else TOMADA_MIN_FRAMES
            partes[0] = _com_gancho(partes[0], piso_abertura, folga=folga,
                                    edicao_impacto=impacto)
    if impacto and partes:
        piso_rapido = MIN_TOMADA_MODELADO_FRAMES if modelado else TOMADA_MIN_FRAMES
        folga_rapida = tomadas_teto - sum(len(p) for p in partes)
        if folga_rapida > 0:
            partes = _aplicar_ritmo_impacto(partes, piso_rapido, folga_rapida)

    tomadas: list[dict] = []
    usados: set[tuple[str, str]] = set()
    ultimo: str | None = None
    anterior: str | None = None
    rot = int(semente) % len(MOVIMENTOS)
    deslocamento = 0
    for i, partes_cena in enumerate(partes):
        if modelado:
            quantidade = por_cena[i]
            nomes = [os.path.basename(p)
                     for p in imagens[deslocamento:deslocamento + quantidade]]
            deslocamento += quantidade
        else:
            nomes = [os.path.basename(imagens[2 * i]), os.path.basename(imagens[2 * i + 1])]
        for j, (imagem_i, frames) in enumerate(partes_cena):
            nome = nomes[imagem_i]
            estatica = (i < len(plano_cartelas) and imagem_i < len(plano_cartelas[i])
                        and plano_cartelas[i][imagem_i])
            if estatica:
                cand = MOVIMENTO_ESTATICO
            else:
                catalogo = MOVIMENTOS_CONTINUACAO if nome == anterior else MOVIMENTOS
                cand, rot = _escolher_movimento(catalogo, rot, nome, ultimo, usados)
                usados.add((nome, cand))
                ultimo = cand
                anterior = nome
            tomadas.append({"imagem": nome, "duracao_s": round(frames / FPS, 3),
                            "movimento": cand, "cena": i + 1})
            if j == 0 and i + 1 == virada:
                tomadas[-1]["virada"] = True
            if cenas is not None:
                tomadas[-1]["camera"] = camera_da_cena(
                    cenas[i], gancho=i == 0 and j == 0, final=i == len(cenas) - 1)
    # Cartela parada nao entra na rotacao: nem conta como movimento distinto,
    # nem quebra a regra de nao repetir o movimento da tomada anterior.
    movs = [t["movimento"] for t in tomadas if t["movimento"] != MOVIMENTO_ESTATICO]
    minimo = 1 if modelado else 12
    assert minimo <= len(tomadas) <= tomadas_teto, \
        f"{len(tomadas)} tomadas fora de {minimo}-{tomadas_teto}"
    assert len(set(movs)) >= min(4, len(movs)), "menos de 4 movimentos distintos"
    assert all(a != b for a, b in zip(movs, movs[1:])), "movimento repetido em seguida"
    assert len({(t["imagem"], t["movimento"]) for t in tomadas
                if t["movimento"] != MOVIMENTO_ESTATICO}) == len(movs), \
        "mesma imagem repetida com o mesmo movimento"
    # `duracao_s` arredonda para 3 casas; o frame e a unidade que tem de fechar,
    # inclusive num modelado com dezenas de planos curtos.
    assert sum(round(t["duracao_s"] * FPS) for t in tomadas) == frames_total, \
        "tomadas nao somam a duracao do video em frames"
    return tomadas


def _duracoes_por_cena(tomadas: list[dict]) -> list[float]:
    """Duracao de cada cena somando as tomadas que carregam `cena`; sem isso, [total]."""
    if not tomadas or any("cena" not in t for t in tomadas):
        return [sum(float(t["duracao_s"]) for t in tomadas)]
    duracoes: list[float] = []
    cena_atual = None
    for t in tomadas:
        if t["cena"] != cena_atual:
            duracoes.append(0.0)
            cena_atual = t["cena"]
        duracoes[-1] += float(t["duracao_s"])
    return duracoes


@_limitar
def montar_tomadas(pasta: str, tomadas: list[dict], audio: str, ass: str, saida: str,
                   bgm: str | None = None, usar_sfx: bool = False,
                   cena_virada: int | None = None,
                   capa: str | None = None, *,
                   edicao_impacto: bool | None = None) -> str:
    """Render por tomada (movimento proprio) + narracao + trilha + legenda queimada.
    O video sai com a soma exata dos frames das tomadas; o audio e cortado nessa duracao.
    `cena_virada` (do roteiro, ou a marcada no plano) leva fade, boom e drop a ela.
    `capa` (still 1080x1920) entra na mesma passada final do `ass`, sobre os
    primeiros `capa.CAPA_INICIO_S` s: um encode so, sem re-encodar o video."""
    _exigir_bgm(bgm)
    _exigir_capa(capa)
    # Import tardio: `capa` importa este modulo no topo (`ARGS_COR_BT709`), e
    # `gradacao` importa `capa` para pousar a escala no creme do canal.
    from . import gradacao

    total = sum(float(t["duracao_s"]) for t in tomadas)
    duracoes_cena = _duracoes_por_cena(tomadas)
    if not _cena_virada_valida(cena_virada, len(duracoes_cena)):
        cena_virada = next((t.get("cena") for t in tomadas if t.get("virada")), None)
    cena_virada = _resolver_virada(cena_virada, len(duracoes_cena))
    lim = f"{total:.3f}"
    segs: list[str] = []
    temp_gradacao = ""
    # Intermediários sem perdas ocupam mais disco. A saída mantém o encoder final.
    intermediario = (["-preset", "ultrafast", "-crf", "0", "-threads", "4"]
                     if os.getenv("DRAMAMUSE_SEGMENTOS_SEM_PERDA") == "1" else [])
    try:
        # Copia graduada em /tmp: o PNG pago (sha256 no `recuperacao.json`) nao muda.
        # Cartela (`capa.desenhar_cartela`) ja nasce na paleta: fica como esta.
        graduadas, temp_gradacao = gradacao.graduadas(
            os.path.join(pasta, str(t["imagem"])) for t in tomadas
            if t.get("movimento") != MOVIMENTO_ESTATICO)
        comandos: list[list[str]] = []
        for i, t in enumerate(tomadas):
            img = os.path.join(pasta, str(t["imagem"]))
            if t.get("movimento") != MOVIMENTO_ESTATICO:
                img = graduadas.get(img) or img
            frames = max(1, round(float(t["duracao_s"]) * FPS))
            seg = f"{saida}.seg{i}.mp4"
            # a virada entra com fade no primeiro plano da cena
            primeira = i == 0 or tomadas[i - 1].get("cena") != t.get("cena")
            com_fade = cena_virada is not None and t.get("cena") == cena_virada and primeira
            segs.append(seg)
            comandos.append(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                             "-vf", _filtro_tomada(str(t["movimento"]), frames,
                                                   com_fade=com_fade,
                                                   camera=str(t.get("camera", "neutra")),
                                                   edicao_impacto=edicao_impacto),
                             "-frames:v", str(frames), "-c:v", "libx264",
                             "-pix_fmt", "yuv420p", *intermediario, seg])
        _rodar_segmentos(comandos)
        lista = f"{saida}.lista.txt"
        with open(lista, "w") as f:
            for s in segs:  # ordem [0..n-1], apesar do render paralelo (OIT-79)
                f.write(linha_concat(s))
        video = f"{saida}.video.mp4"
        _rodar(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                "-i", lista, "-c", "copy", video])
        if bgm is not None:
            _exigir_bgm(bgm)
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-i", bgm, "-filter_complex",
                    filtro_audio(total, drop_s=_tempo_da_virada(duracoes_cena, cena_virada)),
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-t", lim, f"{saida}.av.mp4"])
        else:
            cmd_av = ["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                      "-map", "0:v", "-map", "1:a", "-c:v", "copy"]
            if voz_eq_ativa():
                cmd_av += ["-af", FILTRO_VOZ_EQ]
            _rodar([*cmd_av, "-c:a", "aac", "-t", lim, f"{saida}.av.mp4"])
        eventos = (calcular_eventos_sfx(duracoes_cena, tomadas=tomadas,
                                        cena_virada=cena_virada)
                   if _sfx_ligado(usar_sfx) else [])
        loudnorm = _loudnorm_medido(f"{saida}.av.mp4")
        entradas_sfx, grafo = _grafo_sfx(eventos, 0, loudnorm)
        entrada_capa = _entrada_da_capa(capa)
        comando = ["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                   *entradas_sfx, *entrada_capa]
        if entrada_capa:
            # Legenda + capa na mesma passada final: um encode, nao dois.
            video = _filtro_final_com_capa(ass, 1 + len(entradas_sfx) // 2)
            audio = grafo or f"[0:a]{loudnorm}[a]"
            comando += ["-filter_complex", f"{video};{audio}",
                        "-map", "[v]", "-map", "[a]"]
        else:
            comando += ["-vf", marcar_bt709(filtro_ass(ass))]
            if grafo:
                comando += ["-filter_complex", grafo, "-map", "0:v", "-map", "[a]"]
            else:
                comando += ["-af", loudnorm]
        r = _executar([*comando, "-t", lim, *ARGS_MP4_FINAL, saida],
                      capture_output=True, text=True)
        if r.returncode != 0:
            if os.path.exists(saida):
                os.remove(saida)
            raise RuntimeError(f"falha ao queimar legenda/loudnorm (libass?): {r.stderr.strip()[-300:]}")
        return saida
    except TimeoutError:
        if os.path.exists(saida):
            os.remove(saida)
        raise
    finally:
        for p in segs + [f"{saida}.lista.txt", f"{saida}.video.mp4", f"{saida}.av.mp4"]:
            if os.path.exists(p):
                os.remove(p)
        gradacao.limpar(temp_gradacao)


def _loudnorm_medido(caminho: str, *, alvo: float = -14.0,
                     timeout: float | None = None) -> str:
    """Loudnorm de dois passos: mede o resultado da passada 1 e aplica os valores
    medidos na passada final (a passada unica erra o alvo em conteudo com trechos
    quietos, ex. trilha legada com um trecho mudo).

    `alvo` e o LUFS alvo; o T1 usa o padrao -14 e o T2 animado passa o alvo do
    contrato (`contrato.lufs`) sem fixar numero no adaptador."""
    import json as _json
    import math

    r = _executar(["ffmpeg", "-nostats", "-i", caminho, "-vn", "-af",
                        f"loudnorm=I={alvo:g}:TP=-1.5:LRA=11:print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True,
                  **({"timeout": timeout} if timeout is not None else {}))
    try:
        texto = r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1]
        dados = _json.loads(texto)
        limites = {"input_i": (-99, 0), "input_tp": (-99, 0),
                   "input_lra": (0, 99), "input_thresh": (-99, 0)}
        numeros = {k: float(dados[k]) for k in (*limites, "target_offset")}
        if any(not math.isfinite(v) for v in numeros.values()) or any(
                not minimo <= numeros[k] <= maximo for k, (minimo, maximo) in limites.items()):
            raise ValueError("medida loudnorm fora da faixa")
        valores = ":".join(f"{k}={numeros[v]}" for k, v in (
            ("measured_I", "input_i"), ("measured_TP", "input_tp"),
            ("measured_LRA", "input_lra"), ("measured_thresh", "input_thresh"),
            ("offset", "target_offset")))
        return f"loudnorm=I={alvo:g}:TP=-1.5:LRA=11:{valores}:linear=true"
    except (ValueError, KeyError, TypeError, OverflowError):  # medida indisponivel: cai na passada unica
        return f"loudnorm=I={alvo:g}:TP=-1.5:LRA=11"


def _filtro_tomada(movimento: str, frames: int, com_fade: bool = False, *,
                   camera: str = "neutra",
                   edicao_impacto: bool | None = None) -> str:
    """Filtro de uma tomada: upscale 1,5x + recorte 9:16 + movimento (zoom/pan).

    `camera` (OIT-68) troca o movimento por uma direcao por emocao; `neutra`
    mantem o Ken Burns de sempre. Punch de continuacao prevalece sobre a camera,
    que so mantem a vinheta da revelacao. `estatico` (cartela) ignora a camera e
    o Ken Burns: o quadro inteiro fica parado. `com_fade` liga a transicao curta
    da reviravolta (OIT-78) sem mexer no numero de frames: `fade` nao descarta
    quadro, so muda o brilho dos primeiros. Com `edicao_impacto=True` (ou
    `DRAMAMUSE_EDICAO_IMPACTO=1`), o gancho faz revelacao em dois tempos (close
    fechado -> quadro amplo) e a virada recebe micro-shake + flash preto de 2 frames.
    """
    impacto = edicao_impacto_ativa() if edicao_impacto is None else bool(edicao_impacto)
    f = max(1, frames)
    if movimento == MOVIMENTO_ESTATICO:
        filtro = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
                  f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,"
                  f"fps={FPS}")
        if com_fade:
            filtro += f",fade=t=in:st=0:d={FADEOUT_REVIRAVOLTA_S:g}"
        return filtro
    centro = "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    punch_zoom = PUNCH_ZOOM[1] - PUNCH_ZOOM[0]

    def pan_x(sentido: str) -> str:
        return f"x='(iw-iw/zoom)*({sentido})':y='ih/2-(ih/zoom/2)'"

    def pan_y(sentido: str) -> str:
        return f"x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*({sentido})'"

    def punch(fracao: str) -> str:
        # Centro do recorte o mais perto possivel do ponto pedido sem passar da
        # area que o zoom deixa ver.
        alvo = f"{fracao}*iw-(iw/(2*zoom))"
        return f"x='max(0,min(iw-iw/zoom,{alvo}))':y='ih/2-(ih/zoom/2)'"

    z, xy = {
        "zoom_in": (f"1+0.12*on/{f}", centro),
        "zoom_out": (f"1.12-0.12*on/{f}", centro),
        "hold_drift": (f"1.02+0.03*on/{f}", centro),
        "pan_left": ("1.12", pan_x(f"1-on/{f}")),
        "pan_right": ("1.12", pan_x(f"on/{f}")),
        "pan_up": ("1.12", pan_y(f"1-on/{f}")),
        "pan_down": ("1.12", pan_y(f"on/{f}")),
        "punch_esquerda": (f"{PUNCH_ZOOM[0]}+{punch_zoom:g}*on/{f}", punch("1/3")),
        "punch_direita": (f"{PUNCH_ZOOM[0]}+{punch_zoom:g}*on/{f}", punch("2/3")),
        "punch_centro": (f"{PUNCH_ZOOM[0]}+{punch_zoom:g}*on/{f}", punch("1/2")),
    }[movimento]
    continuacao = movimento in MOVIMENTOS_CONTINUACAO
    efeito = ""
    if camera == "gancho":
        if impacto:
            # Revelacao em dois tempos: abre fechado no detalhe (1,42->1,34)
            # e abre para o quadro amplo (1,04->1,10) na continuacao.
            if not continuacao:
                z = f"1.42-0.08*on/{f}"
                xy = centro
            else:
                z = f"1.04+0.06*on/{f}"
                xy = centro
        elif not continuacao:
            # Push-in em 45 frames (1,5 s) dentro do primeiro plano do gancho (2 s):
            # o olho ve o quadro fechando antes do primeiro corte, e o zoom final
            # (1,24) fica abaixo do punch (1,45) para o corte fechar.
            z = f"1+0.16*min(on/{round(1.5 * FPS)},1)+0.08*on/{f}"
    elif camera == "tensao":
        if not continuacao:
            z = f"1.06+0.20*on/{f}"
    elif camera == "revelacao":
        if not continuacao:
            z = f"1.20-0.16*on/{f}"
        efeito = ",vignette=angle=PI/8"
    elif camera != "neutra":
        raise ValueError(f"camera desconhecida: {camera}")
    if com_fade and impacto:
        # Micro-shake amortecido nos primeiros 12 frames (0,4 s) + flash preto de 2 frames.
        z = f"max({z},1.08)"
        shake_x = "iw/2-(iw/zoom/2)+if(lt(on,12),sin(on*1.9)*exp(-on/6)*22,0)"
        shake_y = "ih/2-(ih/zoom/2)+if(lt(on,12),cos(on*2.3)*exp(-on/6)*16,0)"
        xy = (f"x='max(0,min(iw-iw/zoom,{shake_x}))':"
              f"y='max(0,min(ih-ih/zoom,{shake_y}))'")
        transicao = (f",drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:"
                     f"enable='lt(n,{IMPACTO_FLASH_FRAMES})'")
    elif com_fade:
        transicao = f",fade=t=in:st=0:d={FADEOUT_REVIRAVOLTA_S:g}"
    else:
        transicao = ""
    return ("scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
            f"zoompan=z='{z}':{xy}:d={f}:s={W}x{H}:fps={FPS}{efeito}{transicao}")
