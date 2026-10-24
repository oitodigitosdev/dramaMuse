"""Montagem ffmpeg: Ken Burns + narracao + trilha baixa + legenda queimada."""
from __future__ import annotations

import os
import re
import unicodedata
import subprocess
import contextvars
import functools
import math
import signal
import time

from .contrato import CONTRATO

W, H, FPS = CONTRATO.largura, CONTRATO.altura, CONTRATO.fps
# O aac nativo do ffmpeg 7, depois do loudnorm e sem -ar, escolhe 96 kHz.
# Sem +faststart o moov fica depois do mdat. Os dois impedem o playback no chat.
ARGS_MP4_FINAL = ["-c:a", "aac", "-ar", "48000", "-movflags", "+faststart"]
# Fade-in curto da trilha: o som entra no frame 0 junto com o gancho (era 1 s).
FADE_IN_TRILHA_S = 0.15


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


def filtro_audio(total: float) -> str:
    """Trilha em loop com fades e ducking suave: a voz comprime a musica (sidechain),
    que desce durante a fala e respira nas pausas entre cenas. Mix no fim.

    silenceremove antes do loop: faixas como ghostpocalypse tem descansos mudos
    no meio. A pausa da narracao que cai em cima fica abaixo de -45 dB e o
    verificar reprova. O corte continua o mesmo do verificar; o descanso sai.
    """
    fim = max(total - 1.5, 0)
    return (
        "[2:a]silenceremove=start_periods=1:start_duration=0.2:start_threshold=-45dB:"
        "stop_periods=-1:stop_duration=0.25:stop_threshold=-45dB,"
        "volume=0.5,aloop=loop=-1:size=2e9,aformat=fltp:44100:stereo,"
        f"afade=t=in:d={FADE_IN_TRILHA_S:g},afade=t=out:st={fim:.3f}:d=1.5[trilha];"
        "[1:a]aformat=fltp:44100:stereo,asplit=2[voz][sc];"
        "[trilha][sc]sidechaincompress=threshold=0.02:ratio=6:attack=300:release=1500[duck];"
        "[voz][duck]amix=inputs=2:duration=first:normalize=0[a]"
    )


@_limitar
def montar(imagens: list[str], audio: str, ass: str, saida: str,
           durs: list[float], bgm: str | None = None) -> str:
    assert len(imagens) == len(durs), "uma duracao de fala por imagem"
    segs: list[str] = []
    try:
        for i, img in enumerate(imagens):
            seg = f"{saida}.seg{i}.mp4"
            frames = max(1, int(durs[i] * FPS))
            # zoom suave: upscale 2x antes do zoompan (o tremido vinha de zoom em 720p);
            # alterna aproximar/afastar por cena
            if i % 2 == 0:
                zoom = f"z='1+0.12*on/{frames}'"
            else:
                zoom = f"z='1.12-0.12*on/{frames}'"
            segs.append(seg)
            _rodar(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                    "-vf", ("scale=2160:3840:force_original_aspect_ratio=increase,"
                            "crop=2160:3840,"
                            f"zoompan={zoom}:d={frames}:"
                            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                            f"s={W}x{H}:fps={FPS}"),
                    "-frames:v", str(frames), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", seg])
        lista = f"{saida}.lista.txt"
        with open(lista, "w") as f:
            for s in segs:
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
        r = _executar(["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                            "-vf", f"ass={os.path.abspath(ass)}",
                            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                            *ARGS_MP4_FINAL, saida], capture_output=True, text=True)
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
TOMADA_MIN_FRAMES = 54   # 1,8 s
TOMADA_MAX_FRAMES = 180  # 6,0 s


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


def _n_tomadas(duracoes: list[float], total: float, teto: int = 22) -> list[int]:
    """Tomadas por cena: ~1 a cada 4,45 s (margem sob a media de 4,5 s do contrato),
    no minimo para nenhuma passar de 6 s e no maximo para nenhuma ficar abaixo de 1,8 s."""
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


def planejar_tomadas(duracoes: list[float], imagens: list[str], *,
                     cenas: list[dict] | None = None) -> list[dict]:
    """Plano de tomadas do perfil com tomadas (en_folclore): 2 imagens por cena,
    alternadas; a mesma imagem so volta com outro movimento e nenhum movimento se
    repete em seguida. Duracao em frames exatos de 30 fps, para a soma das tomadas
    bater com a duracao do video (checagem do `--verificar`).

    `imagens` em pares por cena; devolve `[{imagem (nome do arquivo), duracao_s, movimento}]`."""
    assert len(imagens) == 2 * len(duracoes), "perfil com tomadas exige 2 imagens por cena"
    if cenas is not None and len(cenas) != len(duracoes):
        raise ValueError("cenas e duracoes devem ter o mesmo tamanho")
    total = sum(duracoes)
    frames_total = int(round(total * FPS))
    n = _n_tomadas(duracoes, total)
    partes: list[list[int]] = []
    for i, fi in enumerate(_distribuir(frames_total, len(duracoes),
                                       pesos=[float(d) for d in duracoes])):
        p = _distribuir(fi, n[i])
        if p and (min(p) < TOMADA_MIN_FRAMES or max(p) > TOMADA_MAX_FRAMES):
            raise ValueError(
                f"cena {i + 1}: {duracoes[i]:.2f}s nao divide em {n[i]} tomada(s) de "
                f"{TOMADA_MIN_FRAMES / FPS:g}-{TOMADA_MAX_FRAMES / FPS:g}s")
        partes.append(p)

    tomadas: list[dict] = []
    usados: set[tuple[str, str]] = set()
    ultimo: str | None = None
    rot = 0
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
                            "movimento": cand})
            if cenas is not None:
                tomadas[-1]["camera"] = camera_da_cena(
                    cenas[i], gancho=i == 0 and j == 0, final=i == len(cenas) - 1)
    movs = [t["movimento"] for t in tomadas]
    assert 12 <= len(tomadas) <= 22, f"{len(tomadas)} tomadas fora de 12-22"
    assert len(set(movs)) >= 4, "menos de 4 movimentos distintos"
    assert all(a != b for a, b in zip(movs, movs[1:])), "movimento repetido em seguida"
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas), \
        "mesma imagem repetida com o mesmo movimento"
    assert abs(sum(t["duracao_s"] for t in tomadas) - frames_total / FPS) < 0.02
    return tomadas


@_limitar
def montar_tomadas(pasta: str, tomadas: list[dict], audio: str, ass: str, saida: str,
                   bgm: str | None = None) -> str:
    """Render por tomada (movimento proprio) + narracao + trilha + legenda queimada.
    O video sai com a soma exata dos frames das tomadas; o audio e cortado nessa duracao."""
    total = sum(float(t["duracao_s"]) for t in tomadas)
    lim = f"{total:.3f}"
    segs: list[str] = []
    try:
        for i, t in enumerate(tomadas):
            img = os.path.join(pasta, str(t["imagem"]))
            frames = max(1, round(float(t["duracao_s"]) * FPS))
            seg = f"{saida}.seg{i}.mp4"
            segs.append(seg)
            _rodar(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                    "-vf", _filtro_tomada(str(t["movimento"]), frames,
                                          camera=str(t.get("camera", "neutra"))),
                    "-frames:v", str(frames), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", seg])
        lista = f"{saida}.lista.txt"
        with open(lista, "w") as f:
            for s in segs:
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
        r = _executar(["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                            "-vf", f"ass={os.path.abspath(ass)}",
                            "-af", _loudnorm_medido(f"{saida}.av.mp4"),
                            "-t", lim, *ARGS_MP4_FINAL, saida], capture_output=True, text=True)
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


def _filtro_tomada(movimento: str, frames: int, *, camera: str = "neutra") -> str:
    """Filtro de uma tomada: upscale 1,5x + recorte 9:16 + movimento (zoom/pan)."""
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
            f"zoompan=z='{z}':{xy}:d={f}:s={W}x{H}:fps={FPS}{efeito}")
