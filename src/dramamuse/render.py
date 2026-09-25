"""Montagem ffmpeg: Ken Burns + narracao + trilha baixa + legenda queimada."""
from __future__ import annotations

import os
import subprocess

from .contrato import CONTRATO

W, H, FPS = CONTRATO.largura, CONTRATO.altura, CONTRATO.fps


def _rodar(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def filtro_audio(total: float) -> str:
    """Trilha em loop com fades e ducking suave: a voz comprime a musica (sidechain),
    que desce durante a fala e respira nas pausas entre cenas. Mix no fim."""
    fim = max(total - 1.5, 0)
    return (
        "[2:a]volume=0.5,aloop=loop=-1:size=2e9,aformat=fltp:44100:stereo,"
        f"afade=t=in:d=1,afade=t=out:st={fim:.3f}:d=1.5[trilha];"
        "[1:a]aformat=fltp:44100:stereo,asplit=2[voz][sc];"
        "[trilha][sc]sidechaincompress=threshold=0.02:ratio=6:attack=300:release=1500[duck];"
        "[voz][duck]amix=inputs=2:duration=first:normalize=0[a]"
    )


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
            _rodar(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                    "-vf", ("scale=2160:3840:force_original_aspect_ratio=increase,"
                            "crop=2160:3840,"
                            f"zoompan={zoom}:d={frames}:"
                            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                            f"s={W}x{H}:fps={FPS}"),
                    "-frames:v", str(frames), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", seg])
            segs.append(seg)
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
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                            "-vf", f"ass={os.path.abspath(ass)}",
                            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                            "-c:a", "aac", saida], capture_output=True, text=True)
        if r.returncode != 0:
            if os.path.exists(saida):
                os.remove(saida)
            raise RuntimeError(f"falha ao queimar legenda/loudnorm (libass?): {r.stderr.strip()[-300:]}")
        return saida
    finally:
        for p in segs + [f"{saida}.lista.txt", f"{saida}.video.mp4", f"{saida}.av.mp4"]:
            if os.path.exists(p):
                os.remove(p)
