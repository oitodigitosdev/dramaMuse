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

from .contrato import CONTRATO

W, H, FPS = CONTRATO.largura, CONTRATO.altura, CONTRATO.fps
# BT.709 explicito: sem a etiqueta o YouTube/TikTok adivinham o espaco de cor e o
# mesmo roxo de noite muda de tom entre o preview e o post publicado.
ARGS_COR_BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709",
                  "-color_trc", "bt709"]
# O aac nativo do ffmpeg 7, depois do loudnorm e sem -ar, escolhe 96 kHz.
# Sem +faststart o moov fica depois do mdat. Os dois impedem o playback no chat.
ARGS_MP4_FINAL = ["-c:a", "aac", "-ar", "48000", "-movflags", "+faststart",
                  *ARGS_COR_BT709]
# Encode de video da passada final (legenda + capa do frame 0): veryfast/20
# pesa pouco na qualidade final e evita o 3o re-encode completo do video.
ARGS_VIDEO_FINAL = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-pix_fmt", "yuv420p"]
# Encode dos segmentos intermediarios: serão re-encodados na passada final,
# entao vale o preset mais rapido.
ARGS_VIDEO_SEGMENTO = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                       "-pix_fmt", "yuv420p"]
# Fade-in curto da trilha: o som entra no frame 0 junto com o gancho (era 1 s).
FADE_IN_TRILHA_S = 0.15
# Transicao visual do primeiro plano da cena da reviravolta (OIT-78).
FADEOUT_REVIRAVOLTA_S = 0.18
CENA_REVIRAVOLTA = 5
# Tres ffmpeg de segmento ao mesmo tempo: cabe nos vCPU da VPS e corta o tempo do
# render sem competir com o TTS (que ja terminou quando o render comeca).
MAX_WORKERS_RENDER = 3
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
        limite = float(os.getenv("DRAMAMUSE_RENDER_TIMEOUT_S", "1200"))
        if not math.isfinite(limite) or limite <= 0:
            raise ValueError("DRAMAMUSE_RENDER_TIMEOUT_S exige numero positivo finito")
        token = _DEADLINE.set(time.monotonic() + limite)
        try:
            return funcao(*args, **kwargs)
        finally:
            _DEADLINE.reset(token)
    return executar


def _executar(cmd, check=False, capture_output=False, text=False):
    deadline = _DEADLINE.get()
    restante = max(0, deadline - time.monotonic()) if deadline else 1200
    if restante <= 0:
        raise TimeoutError("render ultrapassou timeout total")
    with subprocess.Popen(cmd, stdout=subprocess.PIPE if capture_output else None,
                          stderr=subprocess.PIPE if capture_output else None,
                          text=text, start_new_session=True) as processo:
        try:
            stdout, stderr = processo.communicate(timeout=restante)
        except subprocess.TimeoutExpired:
            os.killpg(processo.pid, signal.SIGKILL)
            processo.communicate()
            raise TimeoutError("render ultrapassou timeout total") from None
        resultado = subprocess.CompletedProcess(cmd, processo.returncode, stdout, stderr)
        if check:
            resultado.check_returncode()
        return resultado


def _rodar(cmd: list[str]) -> None:
    _executar(cmd, check=True)


def _workers_render() -> int:
    """Numero de ffmpeg de segmento em paralelo; DRAMAMUSE_RENDER_WORKERS ajusta."""
    bruto = os.getenv("DRAMAMUSE_RENDER_WORKERS")
    if bruto is None or not bruto.strip():
        return MAX_WORKERS_RENDER
    try:
        valor = int(bruto)
    except ValueError:
        return MAX_WORKERS_RENDER
    return valor if valor >= 1 else MAX_WORKERS_RENDER


# O FFmpeg desescapa o argumento do filtro em DOIS niveis (libavfilter):
# primeiro o parser do filtergraph e depois o parser de opcoes do filtro.
# Cada nivel consome uma barra invertida, entao os especiais de cada nivel
# precisam ser escapados duas vezes quando atravessam os dois.
_ESPECIAIS_OPCAO_FILTRO = set("\\:'")
_ESPECIAIS_GRAFO_FILTRO = set("\\'[],;")


def _escapar_nivel_filtro(texto: str, especiais: set[str]) -> str:
    return "".join(f"\\{c}" if c in especiais else c for c in texto)


def _escapar_caminho_filtro(caminho: str) -> str:
    """Escapa um caminho para o filtro `ass=` (dois niveis do libavfilter)."""
    return _escapar_nivel_filtro(
        _escapar_nivel_filtro(caminho, _ESPECIAIS_OPCAO_FILTRO),
        _ESPECIAIS_GRAFO_FILTRO,
    )


def _filtro_final(idx_capa: int, ass_path: str) -> str:
    """Grafo de video da passada final com a capa POR CIMA do ass no frame 0."""
    from . import capa as capa_mod

    largura, altura = capa_mod.LARGURA, capa_mod.ALTURA
    return (
        f"[0:v]ass={_escapar_caminho_filtro(ass_path)}[leg];"
        f"[{idx_capa}:v]scale={largura}:{altura}:force_original_aspect_ratio=decrease,"
        f"pad={largura}:{altura}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
        "format=yuv420p[c];"
        "[leg][c]overlay=enable='eq(n,0)':format=auto[v]"
    )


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
    trabalhadores = min(_workers_render(), len(comandos))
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


def filtro_audio(total: float) -> str:
    """Trilha em loop com fades e ducking suave: a voz comprime a musica (sidechain),
    que desce durante a fala e respira nas pausas entre cenas. Mix no fim.

    silenceremove antes do loop: faixas como ghostpocalypse tem descansos mudos
    no meio. A pausa da narracao que cai em cima fica abaixo de -45 dB e o
    verificar reprova. O corte continua o mesmo do verificar; o descanso sai.
    """
    fim = max(total - 1.5, 0)
    return (
        "[2:a]silenceremove=start_periods=1:start_duration=0.2:start_threshold=-35dB:"
        "stop_periods=-1:stop_duration=0.25:stop_threshold=-35dB,"
        "volume=0.5,aloop=loop=-1:size=2e9,aformat=fltp:44100:stereo,"
        f"afade=t=in:d={FADE_IN_TRILHA_S:g},afade=t=out:st={fim:.3f}:d=1.5[trilha];"
        "[1:a]aformat=fltp:44100:stereo,asplit=2[voz][sc];"
        "[trilha][sc]sidechaincompress=threshold=0.02:ratio=6:attack=300:release=1500[duck];"
        "[voz][duck]amix=inputs=2:duration=first:normalize=0[a]"
    )


# --- SFX (OIT-78): banco CC0 em assets/sfx, mix antes do loudnorm ---

SFX_CORTE_MIN_S = 0.5      # corte mais curto que isso nao merece whoosh
SFX_WHOOSH_MAX = 4         # no maximo 4 whooshes por video
SFX_WHOOSH_GAP_S = 6.0     # e nunca dois em menos de 6 s
SFX_CONFLITO_S = 0.5       # whoosh colado no boom vira lama: o boom fica sozinho
SFX_VOLUME_WHOOSH_DB = -18.0
SFX_VOLUME_BOOM_DB = -14.0


def calcular_eventos_sfx(cenas_duracoes: list[float],
                         tomadas: list[dict] | None = None) -> list[dict]:
    """Cues de SFX deterministas: whoosh nos cortes internos, boom na reviravolta.

    Sem `tomadas`, os cortes sao as fronteiras de cena (caminho `montar`); com
    `tomadas`, cada troca de plano. O boom fica na entrada da cena 5, onde mora a
    reviravolta do formato (nao depende de acaso: mesma entrada, mesma saida).
    """
    duracoes = ([float(t.get("duracao_s") or 0.0) for t in tomadas] if tomadas
                else [float(d) for d in cenas_duracoes])
    entrada_boom = (sum(float(d) for d in cenas_duracoes[:CENA_REVIRAVOLTA - 1])
                    if len(cenas_duracoes) >= CENA_REVIRAVOLTA else None)
    eventos: list[dict] = []
    tempo = 0.0
    ultimo_whoosh: float | None = None
    for dur in duracoes:
        tempo += dur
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
    """
    entradas: list[str] = []
    partes: list[str] = []
    # idx_base e a entrada base (ex.: 0 = av.mp4); os SFX entram depois dela.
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
    return bool(usar_sfx) or os.environ.get("DRAMAMUSE_SFX") == "1"


def _grafo_sfx(eventos: list[dict], idx_base: int,
               loudnorm: str) -> tuple[list[str], str | None]:
    """`(entradas, filter_complex)` da passada final; `([], None)` sem SFX."""
    entradas, grafo, _ = filtro_sfx_audio(eventos, idx_base)
    if not grafo:
        return [], None
    return entradas, f"{grafo};[aout]{loudnorm}[a]"


@_limitar
def montar(imagens: list[str], audio: str, ass: str, saida: str,
           durs: list[float], bgm: str | None = None,
           usar_sfx: bool = False, capa_frame0: str | None = None) -> str:
    assert len(imagens) == len(durs), "uma duracao de fala por imagem"
    segs: list[str] = []
    try:
        comandos: list[list[str]] = []
        for i, img in enumerate(imagens):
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
            if i == CENA_REVIRAVOLTA - 1:  # uma imagem por cena neste caminho
                filtro += f",fade=t=in:st=0:d={FADEOUT_REVIRAVOLTA_S:g}"
            segs.append(seg)
            comandos.append(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                             "-vf", filtro, "-frames:v", str(frames),
                             *ARGS_VIDEO_SEGMENTO, seg])
        _rodar_segmentos(comandos)
        lista = f"{saida}.lista.txt"
        with open(lista, "w") as f:
            for s in segs:  # ordem [0..n-1], apesar do render paralelo (OIT-79)
                f.write(f"file '{os.path.abspath(s)}'\n")
        video = f"{saida}.video.mp4"
        _rodar(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                "-i", lista, "-c", "copy", video])
        # audio: narracao + trilha com ducking suave pela voz
        if bgm and os.path.exists(bgm):
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-i", bgm, "-filter_complex", filtro_audio(sum(durs)),
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", f"{saida}.av.mp4"])
        else:
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", f"{saida}.av.mp4"])
        # passada final: legenda + loudnorm (+ SFX opt-in, sempre antes do loudnorm)
        eventos = calcular_eventos_sfx(list(durs)) if _sfx_ligado(usar_sfx) else []
        loudnorm = "loudnorm=I=-14:TP=-1.5:LRA=11"
        entradas_sfx, grafo = _grafo_sfx(eventos, 0, loudnorm)
        comando = ["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                   *entradas_sfx]
        if capa_frame0:
            idx_capa = 1 + len(entradas_sfx) // 2
            comando += ["-i", capa_frame0]
            video_grafo = _filtro_final(idx_capa, os.path.abspath(ass))
            if grafo:
                comando += ["-filter_complex", f"{video_grafo};{grafo}"]
            else:
                comando += ["-filter_complex",
                            f"{video_grafo};[0:a]{loudnorm}[a]"]
            comando += ["-map", "[v]", "-map", "[a]"]
        else:
            comando += ["-vf", f"ass={_escapar_caminho_filtro(os.path.abspath(ass))}"]
            if grafo:
                comando += ["-filter_complex", grafo, "-map", "0:v", "-map", "[a]"]
            else:
                comando += ["-af", loudnorm]
        r = _executar([*comando, *ARGS_VIDEO_FINAL, *ARGS_MP4_FINAL, saida],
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


# --- perfil com tomadas (en_folclore): cortes de 1,8-6 s, media <=4,5 s ---

MOVIMENTOS = ("zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "hold_drift")
MIN_TOMADA_FRAMES = 54   # 1,8 s (nome do OIT-74; TOMADA_MIN_FRAMES fica como alias)
TOMADA_MIN_FRAMES = MIN_TOMADA_FRAMES
TOMADA_MAX_FRAMES = 180  # 6,0 s
# O corte de ancora so desliza para uma fronteira de palavra a menos de 0,4 s.
ANCORA_RAIO_FRAMES = 12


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
    """Tomadas por cena: ~1 a cada 4,45 s (margem sob a media de 4,5 s do contrato),
    no minimo para nenhuma passar de 6 s e no maximo para nenhuma ficar abaixo de 1,8 s.
    `teto` padrao = teto do contrato v2.4 (44); perfis curtos podem passar menos."""
    import math

    piso = [max(1, math.ceil(d / 6.0)) for d in duracoes]
    teto_cena = [max(1, math.floor(d / 1.8)) for d in duracoes]
    alvo = min(teto, max(12, math.ceil(total / 4.45)))
    alvo = max(alvo, sum(piso))
    alvo = min(alvo, sum(teto_cena))
    n = [min(teto_cena[i], max(piso[i], round(alvo * d / total)))
         for i, d in enumerate(duracoes)]
    while sum(n) < alvo and any(n[i] < teto_cena[i] for i in range(len(n))):
        n[max((i for i in range(len(n)) if n[i] < teto_cena[i]),
              key=lambda i: duracoes[i] / (n[i] + 0.5))] += 1
    while sum(n) > alvo and any(n[i] > piso[i] for i in range(len(n))):
        n[max((i for i in range(len(n)) if n[i] > piso[i]),
              key=lambda i: n[i] * 4.5 - duracoes[i])] -= 1
    return n


def _ancoras_do_roteiro(imagens: list[str], n_cenas: int) -> list[list[float]] | None:
    """Ancoras do `roteiro.json` que mora na mesma pasta das imagens.

    O pipeline passa as cenas em memoria (`cenas=`) mas nao as ancoras; o arquivo
    do episodio e a fonte das ancoras que o LLM ja escreveu. Qualquer
    divergencia (nome, ordem, contagem, ancora invalida) desliga o recurso e o
    plano sai como antes: ler o roteiro nunca e motivo para falhar o render.
    """
    if not imagens or n_cenas <= 0 or len(imagens) != 2 * n_cenas:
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
    for i, cena in enumerate(cenas):
        imgs = cena.get("imagens") if isinstance(cena, dict) else None
        if not isinstance(imgs, list) or len(imgs) != 2:
            return None
        esperado = [f"imagem-{2 * i + 1:02d}.png", f"imagem-{2 * i + 2:02d}.png"]
        if [os.path.basename(p) for p in imagens[2 * i:2 * i + 2]] != esperado:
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
    return ancoras


def _partes_da_cena(frames: int, quantas: int, ancoras: list[float] | None,
                    marcas_cena: list[dict] | None, dur_cena_s: float) -> list[int]:
    """Frames das tomadas da cena: pelas ancoras quando elas fazem sentido."""
    padrao = _distribuir(frames, quantas)
    if not ancoras or len(ancoras) != quantas or quantas < 2:
        return padrao
    tomadas = [types.SimpleNamespace(ancora=a) for a in ancoras]
    plano = _distribuir_ancoras(frames, tomadas, MIN_TOMADA_FRAMES,
                                marcas_cena=marcas_cena, dur_cena_s=dur_cena_s)
    if (len(plano) != quantas or min(plano) < MIN_TOMADA_FRAMES
            or max(plano) > TOMADA_MAX_FRAMES):
        return padrao  # ancora fora da faixa de 1,8-6 s: fica a divisao de sempre
    return plano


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


def planejar_tomadas(duracoes: list[float], imagens: list[str],
                     ancoras: list[list[float]] | None = None,
                     legenda_cenas: list[list[dict]] | None = None,
                     semente: int = 0, *,
                     cenas: list[dict] | None = None,
                     tomadas_teto: int = 22) -> list[dict]:
    """Plano de tomadas do perfil com tomadas (en_folclore): 2 imagens por cena,
    alternadas; a mesma imagem so volta com outro movimento e nenhum movimento se
    repete em seguida. Duracao em frames exatos de 30 fps, para a soma das tomadas
    bater com a duracao do video (checagem do `--verificar`).

    `imagens` em pares por cena; `ancoras` (opcional) traz, por cena, a ancora de
    cada imagem — o corte cai onde o roteiro pos o plano (OIT-74). Sem `ancoras`,
    elas vem do `roteiro.json` da pasta do episodio; sem uma coisa nem outra vale
    a divisao equilibrada de sempre. `legenda_cenas` (marcas de palavra por cena)
    permite encaixar o corte numa fronteira de palavra. `cenas` (opcional) traz o
    roteiro ja em memoria para a camera por emocao (OIT-68); sem ele, a direcao
    de camera nao entra no plano. Devolve
    `[{imagem, duracao_s, movimento, cena, camera?}]`.

    `tomadas_teto` e o teto de tomadas do contrato (`contrato.EN_FOLCLORE.tomadas`):
    a media de 4,5 s num episodio de ~145 s pede ~33 tomadas, entao quem chama passa
    o teto do perfil em vez do 22 fixo que valia para 75 s.
    """
    assert len(imagens) == 2 * len(duracoes), "perfil com tomadas exige 2 imagens por cena"
    if cenas is not None and len(cenas) != len(duracoes):
        raise ValueError("cenas e duracoes devem ter o mesmo tamanho")
    total = sum(duracoes)
    frames_total = int(round(total * FPS))
    n = _n_tomadas(duracoes, total, teto=tomadas_teto)
    if ancoras is None:
        ancoras = _ancoras_do_roteiro(imagens, len(duracoes))
    partes: list[list[int]] = []
    for i, fi in enumerate(_distribuir(frames_total, len(duracoes),
                                       pesos=[float(d) for d in duracoes])):
        marcas = legenda_cenas[i] if legenda_cenas and i < len(legenda_cenas) else None
        da_cena = ancoras[i] if ancoras is not None and i < len(ancoras) else None
        p = _partes_da_cena(fi, n[i], da_cena, marcas, float(duracoes[i]))
        if p and (min(p) < TOMADA_MIN_FRAMES or max(p) > TOMADA_MAX_FRAMES):
            raise ValueError(
                f"cena {i + 1}: {duracoes[i]:.2f}s nao divide em {n[i]} tomada(s) de "
                f"{TOMADA_MIN_FRAMES / FPS:g}-{TOMADA_MAX_FRAMES / FPS:g}s")
        partes.append(p)

    tomadas: list[dict] = []
    usados: set[tuple[str, str]] = set()
    ultimo: str | None = None
    rot = int(semente) % len(MOVIMENTOS)
    for i, partes_cena in enumerate(partes):
        nomes = [os.path.basename(imagens[2 * i]), os.path.basename(imagens[2 * i + 1])]
        for j, frames in enumerate(partes_cena):
            nome = nomes[j % 2]
            for k in range(len(MOVIMENTOS)):
                cand = MOVIMENTOS[(rot + k) % len(MOVIMENTOS)]
                if cand != ultimo and (nome, cand) not in usados:
                    rot = (rot + k + 1) % len(MOVIMENTOS)
                    break
            else:
                cand = next(m for m in MOVIMENTOS if m != ultimo)
            usados.add((nome, cand))
            ultimo = cand
            tomadas.append({"imagem": nome, "duracao_s": round(frames / FPS, 3),
                            "movimento": cand, "cena": i + 1})
            if cenas is not None:
                tomadas[-1]["camera"] = camera_da_cena(
                    cenas[i], gancho=i == 0 and j == 0, final=i == len(cenas) - 1)
    movs = [t["movimento"] for t in tomadas]
    assert 12 <= len(tomadas) <= tomadas_teto, \
        f"{len(tomadas)} tomadas fora de 12-{tomadas_teto}"
    assert len(set(movs)) >= 4, "menos de 4 movimentos distintos"
    assert all(a != b for a, b in zip(movs, movs[1:])), "movimento repetido em seguida"
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas), \
        "mesma imagem repetida com o mesmo movimento"
    assert abs(sum(t["duracao_s"] for t in tomadas) - frames_total / FPS) < 0.02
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
                   capa_frame0: str | None = None) -> str:
    """Render por tomada (movimento proprio) + narracao + trilha + legenda queimada.
    O video sai com a soma exata dos frames das tomadas; o audio e cortado nessa duracao."""
    total = sum(float(t["duracao_s"]) for t in tomadas)
    lim = f"{total:.3f}"
    segs: list[str] = []
    try:
        comandos: list[list[str]] = []
        for i, t in enumerate(tomadas):
            img = os.path.join(pasta, str(t["imagem"]))
            frames = max(1, round(float(t["duracao_s"]) * FPS))
            seg = f"{saida}.seg{i}.mp4"
            # a reviravolta entra com fade: o primeiro plano da cena 5
            primeira = i == 0 or tomadas[i - 1].get("cena") != t.get("cena")
            com_fade = t.get("cena") == CENA_REVIRAVOLTA and primeira
            segs.append(seg)
            comandos.append(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                             "-vf", _filtro_tomada(str(t["movimento"]), frames,
                                                   com_fade=com_fade,
                                                   camera=str(t.get("camera", "neutra"))),
                             "-frames:v", str(frames), *ARGS_VIDEO_SEGMENTO, seg])
        _rodar_segmentos(comandos)
        lista = f"{saida}.lista.txt"
        with open(lista, "w") as f:
            for s in segs:  # ordem [0..n-1], apesar do render paralelo (OIT-79)
                f.write(f"file '{os.path.abspath(s)}'\n")
        video = f"{saida}.video.mp4"
        _rodar(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                "-i", lista, "-c", "copy", video])
        if bgm and os.path.exists(bgm):
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-i", bgm, "-filter_complex", filtro_audio(total),
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-t", lim, f"{saida}.av.mp4"])
        else:
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-t", lim, f"{saida}.av.mp4"])
        eventos = (calcular_eventos_sfx(_duracoes_por_cena(tomadas), tomadas=tomadas)
                   if _sfx_ligado(usar_sfx) else [])
        loudnorm = _loudnorm_medido(f"{saida}.av.mp4")
        entradas_sfx, grafo = _grafo_sfx(eventos, 0, loudnorm)
        comando = ["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                   *entradas_sfx]
        if capa_frame0:
            idx_capa = 1 + len(entradas_sfx) // 2
            comando += ["-i", capa_frame0]
            video_grafo = _filtro_final(idx_capa, os.path.abspath(ass))
            if grafo:
                comando += ["-filter_complex", f"{video_grafo};{grafo}"]
            else:
                comando += ["-filter_complex",
                            f"{video_grafo};[0:a]{loudnorm}[a]"]
            comando += ["-map", "[v]", "-map", "[a]"]
        else:
            comando += ["-vf", f"ass={_escapar_caminho_filtro(os.path.abspath(ass))}"]
            if grafo:
                comando += ["-filter_complex", grafo, "-map", "0:v", "-map", "[a]"]
            else:
                comando += ["-af", loudnorm]
        r = _executar([*comando, "-t", lim, *ARGS_VIDEO_FINAL, *ARGS_MP4_FINAL, saida],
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


def _loudnorm_medido(caminho: str) -> str:
    """Loudnorm de dois passos: mede o resultado da passada 1 e aplica os valores
    medidos na passada final (a passada unica erra o alvo em conteudo com trechos
    quietos, ex. trilha legada com um trecho mudo)."""
    import json as _json

    r = _executar(["ffmpeg", "-nostats", "-i", caminho, "-vn", "-af",
                        "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True)
    try:
        texto = r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1]
        dados = _json.loads(texto)
        valores = ":".join(f"{k}={dados[v]}" for k, v in (
            ("measured_I", "input_i"), ("measured_TP", "input_tp"),
            ("measured_LRA", "input_lra"), ("measured_thresh", "input_thresh"),
            ("offset", "target_offset")))
        return f"loudnorm=I=-14:TP=-1.5:LRA=11:{valores}:linear=true"
    except (ValueError, KeyError):  # medida indisponivel: cai na passada unica
        return "loudnorm=I=-14:TP=-1.5:LRA=11"


def _filtro_tomada(movimento: str, frames: int, com_fade: bool = False, *,
                   camera: str = "neutra") -> str:
    """Filtro de uma tomada: upscale 1,5x + recorte 9:16 + movimento (zoom/pan).

    `camera` (OIT-68) troca o movimento por uma direcao por emocao; `neutra`
    mantem o Ken Burns de sempre. `com_fade` liga a transicao curta da reviravolta
    (OIT-78) sem mexer no numero de frames: `fade` nao descarta quadro, so muda o
    brilho dos primeiros.
    """
    f = max(1, frames)
    centro = "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"

    def pan_x(sentido: str) -> str:
        return f"x='(iw-iw/zoom)*({sentido})':y='ih/2-(ih/zoom/2)'"

    def pan_y(sentido: str) -> str:
        return f"x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*({sentido})'"

    z, xy = {
        "zoom_in": (f"1+0.12*on/{f}", centro),
        "zoom_out": (f"1.12-0.12*on/{f}", centro),
        "hold_drift": (f"1.02+0.03*on/{f}", centro),
        "pan_left": ("1.12", pan_x(f"1-on/{f}")),
        "pan_right": ("1.12", pan_x(f"on/{f}")),
        "pan_up": ("1.12", pan_y(f"1-on/{f}")),
        "pan_down": ("1.12", pan_y(f"on/{f}")),
    }[movimento]
    efeito = ""
    if camera == "gancho":
        # Push-in em 45 frames (1,5 s); drift depois evita congelar o gancho.
        z = f"1+0.16*min(on/{round(1.5 * FPS)},1)+0.08*on/{f}"
    elif camera == "tensao":
        z = f"1.06+0.20*on/{f}"
        # ~1 px na saída: mão discreta, determinística, sem bordas pretas.
        xy = xy.replace("x='", "x='2*sin(on*1.7)+").replace("y='", "y='2*sin(on*1.3)+")
    elif camera == "revelacao":
        z = f"1.20-0.16*on/{f}"
        efeito = ",vignette=angle=PI/8"
    elif camera != "neutra":
        raise ValueError(f"camera desconhecida: {camera}")
    return ("scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
            f"zoompan=z='{z}':{xy}:d={f}:s={W}x{H}:fps={FPS}{efeito}"
            + (f",fade=t=in:st=0:d={FADEOUT_REVIRAVOLTA_S:g}" if com_fade else ""))
