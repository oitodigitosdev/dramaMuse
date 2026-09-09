"""Montagem ffmpeg: Ken Burns + narracao + trilha baixa + legenda queimada."""
from __future__ import annotations

import os
import subprocess

W, H, FPS = 1080, 1920, 30


def _rodar(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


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
        # audio: narracao + trilha baixa opcional
        if bgm and os.path.exists(bgm):
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-i", bgm, "-filter_complex",
                    "[2:a]volume=0.12,aloop=loop=-1:size=2e9[trilha];"
                    "[1:a][trilha]amix=inputs=2:duration=first:normalize=0[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", f"{saida}.av.mp4"])
        else:
            _rodar(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", audio,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", f"{saida}.av.mp4"])
        # legenda queimada (se libass existir; senao entrega sem queimar)
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{saida}.av.mp4",
                            "-vf", f"ass={os.path.abspath(ass)}",
                            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                            "-c:a", "aac", saida])
        if r.returncode != 0:
            os.replace(f"{saida}.av.mp4", saida)
        return saida
    finally:
        for p in segs + [f"{saida}.lista.txt", f"{saida}.video.mp4", f"{saida}.av.mp4"]:
            if os.path.exists(p):
                os.remove(p)
