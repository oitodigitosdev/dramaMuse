"""Pausas internas da fala: compressao no audio antes das marcas e mix novo.

Audios sinteticos com ffmpeg (tons e silencios), sem rede e sem chamada paga.
A linha do tempo encurtada aqui e a que o resto do pipeline enxerga: legendas,
tomadas, SFX e trilha saem das mesmas marcas e duracoes.
"""
import subprocess

import pytest
from PIL import Image

from dramamuse import pipeline, render, tts

PARTES = [("tom", 0.5), ("silencio", 1.0), ("tom", 0.5),
          ("silencio", 0.15), ("tom", 0.5)]
FALA = "um dois tres quatro cinco seis sete oito nove"

ASS_TOMADAS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TikTok,Arial,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.50,TikTok,,0,0,0,,teste
"""


def _tom(destino, partes, formato="wav"):
    """Monta um audio com partes ('silencio'|'tom', segundos) e devolve o caminho."""
    entradas, rotulos = [], []
    for i, (tipo, dur) in enumerate(partes):
        fonte = ("anullsrc=r=24000:cl=mono" if tipo == "silencio"
                 else "sine=f=330:r=24000")
        entradas += ["-f", "lavfi", "-i", f"{fonte}:d={dur}"]
        rotulos.append(f"[{i}:a]")
    codec = (["-c:a", "libmp3lame", "-q:a", "2"] if formato == "mp3"
             else ["-c:a", "pcm_s16le"])
    subprocess.run(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex",
                    "".join(rotulos) + f"concat=n={len(partes)}:v=0:a=1[out]",
                    "-map", "[out]", *codec, "-f", formato, str(destino)], check=True)
    return str(destino)


def _duracao(caminho):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration", "-of", "csv=p=0", caminho],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def test_comprimir_pausas_encurta_so_a_pausa_interna_longa(tmp_path):
    wav = _tom(tmp_path / "pausas.wav", PARTES)
    antes = tts.duracao_audio(wav)

    removidos = tts.comprimir_pausas(wav)

    assert len(removidos) == 1
    assert removidos[0] == pytest.approx((0.625, 1.375), abs=0.03)
    depois = tts.duracao_audio(wav)
    assert antes - depois == pytest.approx(0.75, abs=0.05)

    pausas = tts._silencios(wav)
    assert len(pausas) == 2
    assert pausas[0][1] - pausas[0][0] == pytest.approx(0.25, abs=0.03)
    assert pausas[1][1] - pausas[1][0] == pytest.approx(0.15, abs=0.03)

    ilhas = tts.detectar_ilhas_fala(wav, 0, round(depois * 1000))
    assert len(ilhas) == 3
    for ini, fim in ilhas:
        assert (fim - ini) / 1000 == pytest.approx(0.5, abs=0.03)


def test_comprimir_pausas_sem_pausa_longa_nao_reescreve(tmp_path):
    wav = _tom(tmp_path / "curta.wav",
               [("tom", 0.5), ("silencio", 0.15), ("tom", 0.5)])
    antes = open(wav, "rb").read()

    assert tts.comprimir_pausas(wav) == []
    assert open(wav, "rb").read() == antes


def test_comprimir_pausas_com_arquivo_invalido_mantem_o_arquivo(tmp_path):
    ruim = tmp_path / "ruim.wav"
    ruim.write_bytes(b"nao e audio")

    assert tts.comprimir_pausas(str(ruim)) == []
    assert ruim.read_bytes() == b"nao e audio"


def test_remapear_ms_antes_dentro_e_depois_do_trecho_removido():
    removidos = [(1.0, 1.8)]

    assert tts.remapear_ms(500, removidos) == 500
    assert tts.remapear_ms(1400, removidos) == 1000  # dentro cai no inicio do trecho
    assert tts.remapear_ms(2000, removidos) == 1200

    dois = [(0.5, 1.0), (2.0, 2.5)]
    assert tts.remapear_ms(250, dois) == 250
    assert tts.remapear_ms(750, dois) == 500
    assert tts.remapear_ms(1500, dois) == 1000
    assert tts.remapear_ms(2250, dois) == 1500
    assert tts.remapear_ms(3000, dois) == 2000


def test_gemini_comprime_antes_de_distribuir_as_palavras(tmp_path, monkeypatch):
    def sintetizar(fala, destino, estilo=None, voz=None):
        _tom(destino, PARTES)

    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)

    _audio, _frases, sentencas, _durs, _cortadas = tts._sintetizar_gemini(
        [FALA], str(tmp_path), None)
    destino = str(tmp_path / "fala-01.wav")
    marcas = [p for s in sentencas for p in s["palavras"]]

    dur_ms = round(tts.duracao_audio(destino) * 1000)
    assert dur_ms == pytest.approx(1900, abs=50)  # a pausa de 1,0 s virou 0,25 s
    assert [m["word"] for m in marcas] == FALA.split()
    assert all(0 <= m["start_ms"] < m["end_ms"] <= dur_ms for m in marcas)
    longas = [(ini, fim) for ini, fim in tts._silencios(destino) if fim - ini > 0.3]
    assert longas == []


def test_sintetizar_cenas_reporta_as_pausas_cortadas(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")

    def sintetizar(fala, destino, estilo=None):
        _tom(destino, PARTES)

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)

    _, _, _, durs, info = tts.sintetizar_cenas([FALA], str(tmp_path))

    assert durs[0] == pytest.approx(1.9, abs=0.05)
    assert info["provedor_tts"] == "gemini"
    assert info["pausas_cortadas_s"] == pytest.approx(0.75, abs=0.05)


def test_edge_remapeia_as_marcas_depois_de_comprimir(tmp_path, monkeypatch):
    async def falar(texto, voz, destino, ritmo=tts.RITMO_PCT, boundary=None):
        _tom(destino, [("tom", 0.5), ("silencio", 1.0), ("tom", 0.5)],
             formato="mp3")
        return ([{"word": "antes", "start_ms": 0, "end_ms": 500},
                 {"word": "depois", "start_ms": 1500, "end_ms": 2000}], [], True)

    monkeypatch.setattr(tts, "_falar", falar)
    destino = str(tmp_path / "fala-01.mp3")

    sentencas, dur = tts._sintetizar_um("antes depois", destino, "voz", False)

    palavras = sentencas[0]["palavras"]
    assert dur < 1.5  # a fala de ~2,0 s perdeu 0,75 s da pausa de 1,0 s
    assert palavras[0]["start_ms"] == 0
    assert palavras[0]["end_ms"] == pytest.approx(500, abs=30)
    assert palavras[1]["start_ms"] == pytest.approx(750, abs=40)
    assert palavras[1]["end_ms"] == pytest.approx(1250, abs=40)
    assert all(0 <= p["start_ms"] < p["end_ms"] <= round(dur * 1000)
               for p in palavras)


def test_pipeline_narrar_propaga_as_pausas_cortadas(tmp_path, monkeypatch):
    def sintetizar(*args, **kwargs):
        return ("narracao.mp3", [], [], [1.0],
                {"provedor_tts": "edge", "sinteses_tts": 0,
                 "pausas_cortadas_s": 0.75})

    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)

    narracao = pipeline.narrar(["uma fala"], str(tmp_path), dry_run=True)

    assert narracao["pausas_cortadas_s"] == 0.75


def test_mix_usa_a_linha_do_tempo_comprimida(tmp_path):
    narracao = _tom(tmp_path / "narracao.wav",
                    [("tom", 0.9), ("silencio", 1.0)] * 4 + [("tom", 0.9)])
    removidos = tts.comprimir_pausas(narracao)
    assert len(removidos) == 4
    dur_narracao = tts.duracao_audio(narracao)
    assert dur_narracao == pytest.approx(5.5, abs=0.05)

    for i in range(2):
        Image.new("RGB", (540, 960), (18 + i * 20, 16, 30)).save(
            tmp_path / f"imagem-{i + 1:02d}.png")
    movimentos = ("zoom_in", "pan_left", "zoom_out", "pan_right", "hold_drift")
    tomadas = [{"imagem": f"imagem-{i % 2 + 1:02d}.png", "duracao_s": 1.1,
                "movimento": mov, "cena": 1}
               for i, mov in enumerate(movimentos)]
    ass = tmp_path / "legendas.ass"
    ass.write_text(ASS_TOMADAS, encoding="utf-8")
    trilha = tmp_path / "trilha.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=f=180:r=44100:d=1", "-ac", "2", str(trilha)],
                   check=True)
    saida = tmp_path / "short.mp4"

    render.montar_tomadas(str(tmp_path), tomadas, narracao, str(ass), str(saida),
                          bgm=str(trilha))

    soma = sum(t["duracao_s"] for t in tomadas)
    assert _duracao(str(saida)) == pytest.approx(soma, abs=1 / render.FPS)
    assert soma == pytest.approx(dur_narracao, abs=1 / render.FPS)
    # A trilha cobre o miolo: nenhum trecho < -45 dB por mais de 0,5 s antes
    # do fade-out final de 1,5 s do filtro.
    mudos = [(ini, fim) for ini, fim in tts._silencios(str(saida))
             if fim - ini > 0.5 and ini < soma - 1.6]
    assert mudos == []
