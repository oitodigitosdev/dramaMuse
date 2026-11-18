"""Virada do roteiro: fade, boom e drop da trilha seguem `cena_virada`.

Os testes de midia renderizam com ffmpeg de verdade (sem rede): o fade e medido
no pixel do frame renderizado e o drop no audio decodificado do MP4.
"""
import os
import re
import subprocess

import pytest
from PIL import Image

from dramamuse import llm_prompt, pipeline, render
from dramamuse.contrato import EN_FOLCLORE

ASS_MINIMO = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TikTok,Arial,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _imagens(pasta, cenas, cor=(70, 70, 70)):
    caminhos = []
    for numero in cenas:
        caminho = pasta / f"imagem-{numero:02d}.png"
        Image.new("RGB", (180, 320), cor).save(caminho)
        caminhos.append(caminho)
    return caminhos


def _tomadas(imagens, duracao=2.0):
    return [{"imagem": p.name, "duracao_s": duracao, "movimento": "zoom_in",
             "cena": i + 1} for i, p in enumerate(imagens)]


def _audio_mudo(caminho, segundos):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"anullsrc=r=48000:cl=stereo:d={segundos:g}", str(caminho)],
                   check=True)
    return str(caminho)


def _render(pasta, tomadas, *, cena_virada=None, bgm=None):
    audio = _audio_mudo(pasta / "voz.wav", sum(t["duracao_s"] for t in tomadas))
    ass = pasta / "legendas.ass"
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    saida = pasta / "short.mp4"
    render.montar_tomadas(str(pasta), tomadas, audio, str(ass), str(saida),
                          bgm=bgm, cena_virada=cena_virada)
    return saida


def _luminancia(video, frame, destino):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video),
                    "-vf", f"select=eq(n\\,{frame})", "-vsync", "0",
                    "-frames:v", "1", str(destino)], check=True)
    histograma = Image.open(destino).convert("L").histogram()
    total = sum(histograma)
    return sum(valor * quantidade for valor, quantidade in enumerate(histograma)) / total


def _db_medio(video, inicio, duracao):
    wav = str(video) + ".medir.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn",
                    "-ac", "1", "-ar", "48000", wav], check=True)
    medicao = subprocess.run(
        ["ffmpeg", "-nostats", "-ss", f"{inicio:g}", "-t", f"{duracao:g}",
         "-i", wav, "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True)
    os.remove(wav)
    achado = re.search(r"mean_volume:\s*(-?[\d.]+) dB", medicao.stderr)
    assert achado, medicao.stderr[-400:]
    return float(achado.group(1))


# --- roteiro: campo cena_virada ---

def test_pedido_do_roteiro_declara_cena_virada():
    pedido = llm_prompt._prompt_avulso("the night bus", EN_FOLCLORE)
    assert "cena_virada" in pedido
    assert "1-based" in pedido


def test_cena_virada_efetiva_usa_a_declarada_ou_o_padrao():
    sete = {"cenas": [{}] * 7}
    assert pipeline.cena_virada_efetiva(sete) == 5  # round(0,7 * 7), como hoje
    assert pipeline.cena_virada_efetiva({**sete, "cena_virada": 2}) == 2
    assert pipeline.cena_virada_efetiva({**sete, "cena_virada": 7}) == 7


@pytest.mark.parametrize("invalida", [None, 0, 1, 6, "3", 2.5, True])
def test_cena_virada_invalida_cai_no_padrao(invalida):
    dados = {"cenas": [{}] * 5}
    if invalida is not None:
        dados["cena_virada"] = invalida
    assert pipeline.cena_virada_efetiva(dados) == 4  # round(0,7 * 5)


# --- boom e fade na cena declarada ---

def test_boom_e_fade_caem_no_inicio_da_cena_da_virada(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "W", 180)
    monkeypatch.setattr(render, "H", 320)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_SFX", "1")
    imagens = _imagens(tmp_path, range(1, 6))
    tomadas = _tomadas(imagens)

    eventos = render.calcular_eventos_sfx([2.0] * 5, tomadas=tomadas, cena_virada=3)
    assert [e["tempo_s"] for e in eventos if e["tipo"] == "impact_boom"] == [4.0]

    video = _render(tmp_path, tomadas, cena_virada=3)
    primeiro = _luminancia(video, 120, tmp_path / "cena3-f0.png")  # 4,0 s
    quarto = _luminancia(video, 123, tmp_path / "cena3-f3.png")    # 4,1 s
    assert primeiro < quarto * 0.5, (primeiro, quarto)


# --- whoosh so em corte que troca de imagem ---

def test_whoosh_nao_aparece_em_corte_da_mesma_imagem():
    imagens = ["a", "a", "b", "b", "c", "c", "d", "d", "e", "e"]
    tomadas = [{"imagem": nome, "duracao_s": 2.5,
                "movimento": "punch_centro" if i % 2 else "zoom_in"}
               for i, nome in enumerate(imagens)]
    eventos = render.calcular_eventos_sfx([5.0] * 5, tomadas=tomadas, cena_virada=5)
    whooshes = [e["tempo_s"] for e in eventos if e["tipo"] == "whoosh"]
    assert whooshes == [5.0, 15.0]
    assert not set(whooshes) & {2.5, 7.5, 12.5, 17.5, 22.5}


# --- drop da trilha imediatamente antes do boom ---

def test_drop_da_trilha_antes_do_boom_e_volta_depois(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "W", 180)
    monkeypatch.setattr(render, "H", 320)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_SFX", "0")  # mede so a trilha, sem boom
    imagens = _imagens(tmp_path, range(1, 6))
    tomadas = _tomadas(imagens)
    trilha = tmp_path / "trilha.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=f=440:d=10,volume=0.3", str(trilha)], check=True)

    video = _render(tmp_path, tomadas, cena_virada=3, bgm=str(trilha))
    antes = _db_medio(video, 2.4, 1.0)
    drop = _db_medio(video, 3.5, 0.5)
    depois = _db_medio(video, 4.0, 0.3)
    assert antes - drop >= 20, (antes, drop)
    assert depois - drop >= 15, (drop, depois)


# --- SFX ligados por padrao no en_folclore ---

def test_sfx_ligados_por_padrao_no_en_folclore_e_desligados_com_env0(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("DRAMAMUSE_SFX", raising=False)
    assert render._sfx_ligado() is True
    monkeypatch.setenv("DRAMAMUSE_SFX", "0")
    assert render._sfx_ligado() is False
    assert render._sfx_ligado(usar_sfx=True) is False
    monkeypatch.delenv("DRAMAMUSE_SFX", raising=False)
    assert render._sfx_ligado(usar_sfx=True) is True


def test_render_no_en_folclore_tem_boom_por_padrao_e_env0_desliga(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "W", 180)
    monkeypatch.setattr(render, "H", 320)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def render_em(nome):
        pasta = tmp_path / nome
        pasta.mkdir()
        return _render(pasta, _tomadas(_imagens(pasta, (1, 2)), duracao=1.8),
                       cena_virada=2)

    monkeypatch.delenv("DRAMAMUSE_SFX", raising=False)
    com_sfx = render_em("com")
    monkeypatch.setenv("DRAMAMUSE_SFX", "0")
    sem_sfx = render_em("sem")

    boom_com = _db_medio(com_sfx, 1.8, 0.4)
    boom_sem = _db_medio(sem_sfx, 1.8, 0.4)
    assert boom_com - boom_sem >= 20, (boom_com, boom_sem)
