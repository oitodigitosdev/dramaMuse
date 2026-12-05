"""Testes da edicao de impacto no render (DRAMAMUSE_EDICAO_IMPACTO=1)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PIL import Image

from dramamuse import render


def _criar_png(caminho: Path, cor: tuple[int, int, int]) -> None:
    Image.new("RGB", (540, 960), cor).save(caminho)


def _criar_wav_silencio(caminho: Path, duracao_s: float) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
            "-t", f"{duracao_s:.3f}", str(caminho),
        ],
        check=True,
    )


def _criar_ass_minimo(caminho: Path) -> None:
    caminho.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,DejaVu Sans,64,&H00FFFFFF,&H0000FFFF,&H00000000,"
        "&H80000000,1,0,0,0,100,100,0,0,1,3,0,2,40,40,220,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.00,0:00:03.00,Default,,0,0,0,,Test impact edit\n",
        encoding="utf-8",
    )


def test_edicao_impacto_desligada_por_padrao(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_EDICAO_IMPACTO", raising=False)
    assert render.edicao_impacto_ativa() is False
    monkeypatch.setenv("DRAMAMUSE_EDICAO_IMPACTO", "1")
    assert render.edicao_impacto_ativa() is True


def test_gancho_impacto_corta_mais_rapido_no_modelado():
    duracoes = [6.0, 6.0, 6.0]
    imagens = ["c1_1.png", "c2_1.png", "c3_1.png"]
    ancoras = [[0.0], [0.0], [0.0]]
    normal = render.planejar_tomadas(
        duracoes, imagens, ancoras=ancoras, imagens_por_cena=[1, 1, 1],
        tomadas_teto=30, edicao_impacto=False,
    )
    impacto = render.planejar_tomadas(
        duracoes, imagens, ancoras=ancoras, imagens_por_cena=[1, 1, 1],
        tomadas_teto=30, edicao_impacto=True,
    )
    assert round(sum(t["duracao_s"] for t in impacto), 3) == 18.0
    assert impacto[0]["duracao_s"] == 1.5
    assert impacto[0]["duracao_s"] < normal[0]["duracao_s"]
    assert len(impacto) <= 30
    # Nos primeiros 10 s, as tomadas ficam dentro do teto rapido (1,8 s)
    acum = 0.0
    for t in impacto:
        if acum < 10.0:
            assert t["duracao_s"] <= 2.0 + 1e-6
        acum += t["duracao_s"]


def test_edicao_impacto_respeita_teto_no_avulso():
    duracoes = [6.0] * 6
    imagens = [f"img_{i}.png" for i in range(12)]
    tomadas = render.planejar_tomadas(
        duracoes, imagens, tomadas_teto=24, edicao_impacto=True,
    )
    assert round(sum(t["duracao_s"] for t in tomadas), 3) == 36.0
    assert 12 <= len(tomadas) <= 24


def test_filtro_tomada_impacto_gancho_dois_tempos_e_virada():
    f_abre = render._filtro_tomada("zoom_in", 45, camera="gancho", edicao_impacto=True)
    f_cont = render._filtro_tomada("punch_centro", 45, camera="gancho", edicao_impacto=True)
    f_virada = render._filtro_tomada("zoom_in", 60, com_fade=True, edicao_impacto=True)

    assert "1.42-0.08*on/45" in f_abre
    assert "1.04+0.06*on/45" in f_cont
    assert "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='lt(n,2)'" in f_virada
    assert "sin(on*1.9)*exp(-on/6)" in f_virada
    assert "max(1+0.12*on/60,1.08)" in f_virada


def test_montar_tomadas_com_edicao_impacto_gera_mp4_valido(tmp_path: Path):
    _criar_png(tmp_path / "img1.png", (140, 20, 20))
    _criar_png(tmp_path / "img2.png", (20, 30, 40))
    audio = tmp_path / "narracao.wav"
    bgm = tmp_path / "bgm.wav"
    ass = tmp_path / "legenda.ass"
    saida = tmp_path / "short.mp4"
    _criar_wav_silencio(audio, 4.5)
    _criar_wav_silencio(bgm, 5.0)
    _criar_ass_minimo(ass)

    tomadas = [
        {"imagem": "img1.png", "duracao_s": 1.5, "movimento": "zoom_in", "cena": 1, "camera": "gancho"},
        {"imagem": "img1.png", "duracao_s": 1.5, "movimento": "punch_centro", "cena": 1, "camera": "gancho"},
        {"imagem": "img2.png", "duracao_s": 1.5, "movimento": "zoom_out", "cena": 2, "camera": "revelacao", "virada": True},
    ]
    render.montar_tomadas(
        str(tmp_path), tomadas, str(audio), str(ass), str(saida),
        bgm=str(bgm), cena_virada=2, edicao_impacto=True,
    )
    assert saida.is_file() and os.path.getsize(saida) > 0
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,nb_frames",
            "-of", "csv=p=0", str(saida),
        ],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    largura, altura, frames = [int(x) for x in probe.split(",")]
    assert (largura, altura) == (render.W, render.H)
    assert abs(frames - 135) <= 2
