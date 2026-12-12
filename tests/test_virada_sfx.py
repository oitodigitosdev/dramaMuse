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
                    "-vf", f"select=eq(n\\,{frame})", "-fps_mode", "passthrough",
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


def test_calcular_eventos_sfx_sem_tomadas_nao_emite_whoosh_no_fim():
    eventos = render.calcular_eventos_sfx([7.0, 7.0, 7.0], cena_virada=2)
    whooshes = [e["tempo_s"] for e in eventos if e["tipo"] == "whoosh"]
    assert 21.0 not in whooshes
    assert whooshes == [14.0]
    assert [e["tempo_s"] for e in eventos if e["tipo"] == "impact_boom"] == [7.0]


# --- filtro_audio: drop no ramo da trilha ---

def test_filtro_audio_com_drop_quebra_blocos_e_usa_janela_semiaberta():
    filtro = render.filtro_audio(10.0, drop_s=4.0)
    inicio = 4.0 - render.DROP_TRILHA_S
    # blocos de 441 amostras (10 ms a 44100 Hz) so no ramo da trilha, antes do volume
    assert f"asetnsamples=n=441:p=0,volume=volume='if(gte(t,{inicio:.3f})" in filtro
    # janela semiaberta: gte no inicio e lt no instante do boom (entrega no boom)
    assert "between(t," not in filtro
    assert f"lt(t,{4.0:.3f})" in filtro
    assert ":eval=frame" in filtro
    # asetpts sozinho nao resolve; nao deve aparecer
    assert "asetpts" not in filtro


def test_filtro_audio_sem_drop_nao_quebra_blocos():
    filtro = render.filtro_audio(10.0)
    assert "asetnsamples" not in filtro
    assert "volume=volume=" not in filtro
    assert "[trilha]" in filtro and "[a]" in filtro


def test_filtro_audio_drop_fora_da_faixa_e_ignorado():
    assert "asetnsamples" not in render.filtro_audio(10.0, drop_s=0.0)
    assert "asetnsamples" not in render.filtro_audio(10.0, drop_s=20.0)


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
    # Miolo da janela do drop (margem de 30 ms contra frame/priming do AAC)
    drop = _db_medio(video, 4.0 - render.DROP_TRILHA_S + 0.03,
                     render.DROP_TRILHA_S - 0.06)
    depois = _db_medio(video, 4.0, 0.3)
    assert antes - drop >= 20, (antes, drop)
    assert depois - drop >= 15, (drop, depois)


def test_drop_com_pausa_da_voz_e_faixa_da_biblioteca_passa_no_verificar(tmp_path, monkeypatch):
    from dramamuse import verificar

    monkeypatch.setattr(render, "W", 180)
    monkeypatch.setattr(render, "H", 320)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_SFX", "0")
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    trilha = os.path.join(raiz, "musica", "ghostpocalypse-4-temptress.mp3")
    assert os.path.isfile(trilha)

    imagens = _imagens(tmp_path, range(1, 5))
    tomadas = _tomadas(imagens, duracao=2.0)  # virada na cena 3 = 4.0 s, total 8.0 s
    voz = tmp_path / "voz.wav"
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
        "-i", "sine=f=220:d=8",
        "-af", "volume=enable='between(t,3.50,3.95)':volume=0",
        str(voz),
    ], check=True)
    ass = tmp_path / "legendas.ass"
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    video = tmp_path / "short.mp4"
    render.montar_tomadas(str(tmp_path), tomadas, str(voz), str(ass), str(video),
                          bgm=trilha, cena_virada=3)

    chec = verificar._checar_trilha(str(video), 8.0, {"trilha": os.path.basename(trilha)})
    assert chec.ok, chec
    # O drop segue presente e audivel dentro da pausa da voz (cai em relacao ao antes da janela).
    antes_drop = _db_medio(video, 3.55, 0.20)
    no_drop = _db_medio(video, 3.82, 0.10)
    assert antes_drop - no_drop >= 10, (antes_drop, no_drop)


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
