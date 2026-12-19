"""Sonoplastia recorrente: plano por ação narrada + síntese stdlib + mix."""

import math
import wave

import pytest

from dramamuse import sonoplastia


def palavras(texto, inicio=0.0, passo=0.30):
    return [{"text": w, "startSec": round(inicio + i * passo, 3),
             "endSec": round(inicio + (i + 1) * passo, 3)}
            for i, w in enumerate(texto.split())]


def tipos(eventos):
    return [e.tipo for e in eventos]


# --- casos narrados (ações audíveis em inglês, tempo real das palavras) ---

def test_tick_em_sequencia_cada_palavra_um_tick():
    ev = sonoplastia.planejar(palavras(
        "you'll hear it on the roof tick tick tick never open the window"))
    ticks = [e for e in ev if e.tipo == "tick"]
    assert len(ticks) == 3
    assert [e.palavra for e in ticks] == ["tick"] * 3
    assert ticks[0].tempo_s == pytest.approx(1.80)
    assert not [e for e in ev if e.tipo == "porta"]  # "never open": negação


def test_pouso_impacto_no_landed():
    ev = sonoplastia.planejar(palavras("that night something landed on the roof"))
    assert tipos(ev) == ["impacto_pouso"]
    assert ev[0].tempo_s == pytest.approx(3 * 0.30 + 0.03)


def test_chicote_so_no_cracked_com_chicote_no_contexto():
    ev = sonoplastia.planejar(palavras(
        "lola ran in with a whip made from a stingray's tail and cracked it "
        "at the ceiling"))
    assert tipos(ev) == ["chicote"]
    assert ev[0].palavra == "cracked"
    # a menção ao objeto ("a whip made...") não dispara som
    assert ev[0].tempo_s > 3.0


def test_estalo_generico_sem_chicote_no_contexto():
    ev = sonoplastia.planejar(palavras("the dry branch cracked under his foot"))
    assert tipos(ev) == ["estalo"]


def test_sal_so_com_arremesso_narrado():
    ev = sonoplastia.planejar(palavras("then she threw a handful of salt"))
    assert tipos(ev) == ["sal"]
    assert ev[0].palavra == "salt"
    assert sonoplastia.planejar(palavras("a handful of salt sat by the door")) == []
    assert sonoplastia.planejar(palavras("she threw the old ball away")) == []


def test_guito_criatura_e_fuga_com_ticks():
    ev = sonoplastia.planejar(palavras(
        "something on the roof shrieked and the tick tick ran off into the dark"))
    assert tipos(ev) == ["grito_criatura", "tick", "tick", "fuga"]
    assert ev[0].palavra == "shrieked"
    assert ev[-1].palavra == "ran"


def test_grito_humano_nao_duplica_na_voz():
    assert sonoplastia.planejar(palavras("i screamed")) == []
    assert sonoplastia.planejar(palavras("she shrieked at the spider")) == []


def test_alerta_de_mensagem_no_texted():
    ev = sonoplastia.planejar(palavras("last week isagani texted me"))
    assert tipos(ev) == ["alerta_mensagem"]
    assert ev[0].palavra == "texted"


def test_tensao_gancho_run_e_revelacao_upside_down():
    gancho = sonoplastia.planejar(palavras(
        "your reflection is upside down run", inicio=0.0))
    assert tipos(gancho) == ["tensao"]
    assert gancho[0].palavra == "run"
    revelacao = sonoplastia.planejar(palavras("there i was upside down"))
    assert tipos(revelacao) == ["tensao"]
    assert revelacao[0].palavra == "down"
    # "show you upside down": descrição sem revelação -> sem sting
    assert sonoplastia.planejar(palavras("eyes show you upside down")) == []


def test_negacao_e_mencao_nao_disparam():
    assert sonoplastia.planejar(palavras("it never landed on the roof")) == []
    assert sonoplastia.planejar(palavras("never open the window")) == []
    assert sonoplastia.planejar(palavras("the whip and the salt by the door")) == []
    assert sonoplastia.planejar(palavras("this is the aswang the shapeshifter")) == []
    assert sonoplastia.planejar(palavras("it will land on the roof")) == []


def test_sem_rajada_duplicada():
    ev = sonoplastia.planejar(
        palavras("a whip tail cracked cracked it", passo=0.10))
    assert tipos(ev) == ["estalo"] or tipos(ev) == ["chicote"]
    assert len(ev) == 1
    # ticks colados demais (mesma palavra fatiada) viram um tick só
    ev = sonoplastia.planejar(palavras("tick tick", passo=0.05))
    assert tipos(ev) == ["tick"]


def test_limites_respeitam_voz_e_janela():
    palavras_ep = palavras(
        "something landed on the roof tick tick tick it walked slowly "
        "lola ran in with a whip and cracked it she threw salt "
        "something shrieked and the tick ran off isagani texted me")
    ev = sonoplastia.planejar(palavras_ep, duracao_total=5.0)
    assert ev == sorted(ev, key=lambda e: e.tempo_s)
    assert all(e.tempo_s < 5.0 for e in ev)
    assert all(-24.0 <= e.volume_db <= -11.0 for e in ev)
    assert all(e.tipo in sonoplastia.TIPOS for e in ev)


def test_aceita_start_ms_e_cena():
    palavras_ms = [{"word": "landed", "start_ms": 1200, "end_ms": 1500, "cena": 9},
                   {"word": "texted", "start_ms": 3000, "end_ms": 3300, "cena": 13}]
    ev = sonoplastia.planejar(palavras_ms)
    assert [e.tempo_s for e in ev] == pytest.approx([1.23, 3.08])
    assert [e.cena for e in ev] == [9, 13]


# --- leitura do ASS (karaoke \\k, camada 0) ---

ASS_MINIMO = """[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:04.37,0:00:05.16,TikTok,{\\q2}{\\k27}down{\\k20} {\\k31}run
Dialogue: 1,0:00:04.37,0:00:04.47,TikTok,{\\q2}down run
Dialogue: 0,0:00:30.06,0:00:32.00,TikTok,{\\q2}{\\k44}roof{\\k18} {\\k29}tick{\\k23} {\\k36}tick
"""


def test_ler_palavras_ass_so_camada_zero_com_tempo_real(tmp_path):
    ass = tmp_path / "legendas.ass"
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    palavras_ass = sonoplastia.ler_palavras_ass(ass)
    assert [p["text"] for p in palavras_ass] == ["down", "run", "roof", "tick", "tick"]
    assert palavras_ass[1]["startSec"] == pytest.approx(4.84, abs=0.02)
    assert palavras_ass[3]["startSec"] == pytest.approx(30.68, abs=0.02)
    assert palavras_ass[4]["startSec"] == pytest.approx(31.20, abs=0.03)


# --- síntese stdlib ---

@pytest.mark.parametrize("tipo", sorted(sonoplastia.TIPOS))
def test_sintese_deterministica_limitada_e_sem_clique(tipo):
    a = sonoplastia.sintetizar(tipo)
    b = sonoplastia.sintetizar(tipo)
    assert a == b
    assert a and all(math.isfinite(x) for x in a)
    assert max(abs(x) for x in a) <= 1.0
    duracao, _vol, _pan = sonoplastia.TIPOS[tipo]
    assert len(a) == pytest.approx(duracao * 48000, abs=48000 * 0.02)
    assert abs(a[0]) < 0.05 and abs(a[-1]) < 0.05


def test_sintese_recusa_tipo_desconhecido():
    with pytest.raises(ValueError):
        sonoplastia.sintetizar("explosao_de_lenda")


def test_escrever_mix_wav_estereo_48k_com_pico_limitado(tmp_path):
    eventos = sonoplastia.planejar(palavras(
        "something landed tick tick she threw a handful of salt"))
    caminho = sonoplastia.escrever_mix(eventos, tmp_path / "foley.wav", 6.0)
    with wave.open(caminho) as wav:
        assert wav.getframerate() == 48000
        assert wav.getnchannels() == 2
        assert wav.getnframes() == 6 * 48000
        frames = wav.readframes(wav.getnframes())
    import struct
    amostras = struct.unpack(f"<{len(frames) // 2}h", frames)
    assert max(abs(a) for a in amostras) <= 32767
    # há foley audível no premix, não só silêncio
    assert max(abs(a) for a in amostras) > 1000


# --- integração com o render (caminho do finalizar_mp4_com_audio) ---

def test_filtro_audio_sem_sonoplastia_inalterado():
    from dramamuse.render import filtro_audio

    grafo = filtro_audio(33.1)
    assert "sonop" not in grafo
    assert grafo.index("silenceremove=") < grafo.index("aloop=")
    assert "amix=inputs=2:duration=first:normalize=0" in grafo


def test_filtro_audio_com_premix_mixa_antes_do_loudnorm(tmp_path):
    from dramamuse.render import filtro_audio

    eventos = sonoplastia.planejar(palavras("something landed on the roof"))
    wav = sonoplastia.escrever_mix(eventos, tmp_path / "foley.wav", 10.0)
    grafo = filtro_audio(10.0, idx_voz=0, idx_trilha=1, idx_sonoplastia=2,
                         sonoplastia_wav=wav,
                         loudnorm="loudnorm=I=-14:TP=-1.5:LRA=11")
    assert "[2:a]aresample=48000" in grafo
    assert "[mix][sonop]amix=inputs=2:duration=first:normalize=0" in grafo
    assert grafo.index("[sonop]") < grafo.index("loudnorm=")
    assert grafo.endswith("[a]")


def test_eventos_m4_sem_ass_ou_desligado(tmp_path, monkeypatch):
    from dramamuse import render

    assert render.eventos_sonoplastia_m4(tmp_path / "short.mp4", 10.0) == []
    assert render.preparar_sonoplastia_m4(tmp_path / "short.mp4", 10.0) is None
    (tmp_path / "legendas.ass").write_text(ASS_MINIMO, encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_SONOPLASTIA", "0")
    assert render.eventos_sonoplastia_m4(tmp_path / "short.mp4", 10.0) == []
    monkeypatch.setenv("DRAMAMUSE_SONOPLASTIA", "1")
    eventos = render.eventos_sonoplastia_m4(tmp_path / "short.mp4", 40.0)
    assert [e.tipo for e in eventos] == ["tensao", "tick", "tick"]


def test_preparar_e_limpar_sonoplastia_m4(tmp_path):
    from dramamuse import render

    (tmp_path / "legendas.ass").write_text(ASS_MINIMO, encoding="utf-8")
    wav = render.preparar_sonoplastia_m4(tmp_path / "short.mp4", 40.0)
    assert wav and wave.open(wav).getnframes() == 40 * 48000
    render.limpar_sonoplastia(wav)
    assert not (tmp_path / ".sonoplastia-tmp").exists()


def test_finalizar_mp4_com_audio_integra_e_limpa_sonoplastia(tmp_path, monkeypatch):
    from dramamuse import remotion_m4

    (tmp_path / "legendas.ass").write_text(ASS_MINIMO, encoding="utf-8")
    raw, bgm, destino = tmp_path / "raw.mp4", tmp_path / "bgm.mp3", tmp_path / "short.mp4"
    raw.write_bytes(b"raw")
    bgm.write_bytes(b"bgm")
    cmd_visto: list[str] = []

    def _fake_rodar(cmd, **_kwargs):
        cmd_visto[:] = list(cmd)
        (tmp_path / "short.mp4.tmp.mp4").write_bytes(b"ok")

    monkeypatch.setattr(remotion_m4, "rodar_comando", _fake_rodar)
    remotion_m4.finalizar_mp4_com_audio(raw, destino, bgm=str(bgm), total_s=40.0)
    assert any(a.endswith("sonoplastia_mix.wav") for a in cmd_visto)
    assert "[2:a]aresample=48000" in cmd_visto[cmd_visto.index("-filter_complex") + 1]
    assert not (tmp_path / ".sonoplastia-tmp").exists()


def test_limpar_sonoplastia_parcial_avisa_e_apaga_pasta_vazia(tmp_path, caplog):
    from dramamuse import render

    pasta = tmp_path / ".sonoplastia-tmp"
    pasta.mkdir()
    wav = pasta / "sonoplastia_mix.wav"
    extra = pasta / "sobra.tmp"
    wav.write_bytes(b"wav")
    extra.write_bytes(b"x")
    with caplog.at_level("WARNING"):
        render.limpar_sonoplastia(str(wav))
    assert not wav.exists()
    assert extra.exists() and pasta.exists()
    assert "mantida" in caplog.text
    extra.unlink()
    render.limpar_sonoplastia(str(wav))
    assert not pasta.exists()
