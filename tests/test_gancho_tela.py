"""Gancho dos 3 s: texto no topo desde o frame 0, 1a fala sem silencio na frente,
trilha com fade curto e o --verificar conferindo isso (2026-10-06)."""
import os
import subprocess

from dramamuse import render, subs, tts, verificar


def _frases():
    pals = [{"word": w, "start_ms": i * 300, "end_ms": (i + 1) * 300}
            for i, w in enumerate("Never take a tape from a dying woman.".split())]
    return subs.agrupar_frases(pals)


def test_ass_com_gancho_tem_estilo_no_topo_e_evento_de_0s(tmp_path):
    ass = subs.escrever_ass(_frases(), str(tmp_path / "g.ass"),
                            gancho=("NEVER TAKE A DYING WOMAN'S TAPE", 2.876))
    txt = open(ass, encoding="utf-8").read()
    estilo = next(l for l in txt.splitlines() if l.startswith("Style: Gancho,"))
    campos = estilo.split(",")
    assert campos[2] == str(subs.GANCHO_FONTE) and int(campos[2]) >= 72  # grande
    assert campos[-4] == "8"  # topo centro
    assert 0.12 <= int(campos[-1]) / 1920 <= 0.18  # fora da UI do TikTok/Shorts
    assert int(campos[-3]) >= 90 and int(campos[-2]) >= 90  # margens laterais seguras
    assert "Dialogue: 1,0:00:00.00,0:00:02.87,Gancho,NEVER TAKE A DYING WOMAN'S TAPE\n" in txt
    assert txt.index("Style: Gancho") < txt.index("[Events]")
    assert txt.count(",TikTok,") == 2  # frase longa subdividida pela largura


def test_ass_sem_gancho_igual_ao_de_antes(tmp_path):
    txt = open(subs.escrever_ass(_frases(), str(tmp_path / "s.ass")), encoding="utf-8").read()
    assert "Gancho" not in txt


def test_texto_do_gancho_sem_override_ass(tmp_path):
    txt = open(subs.escrever_ass(_frases(), str(tmp_path / "o.ass"),
                                 gancho=("A {\\b1} B", 1.0)), encoding="utf-8").read()
    assert ",Gancho,A (/b1) B\n" in txt


def test_filtro_audio_fade_in_curto():
    assert render.FADE_IN_TRILHA_S <= 0.2
    assert "afade=t=in:d=0.15," in render.filtro_audio(80.0)


def _audio(destino, silencio, voz=1.0):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"anullsrc=r=24000:cl=mono:d={silencio}", "-f", "lavfi", "-i",
                    f"sine=f=330:d={voz}:sample_rate=24000", "-filter_complex",
                    "[0:a][1:a]concat=n=2:v=0:a=1", destino], check=True)
    return destino


def test_corta_so_o_silencio_inicial(tmp_path):
    wav = _audio(str(tmp_path / "fala-01.wav"), 0.5)
    antes = tts.duracao_audio(wav)
    assert verificar._inicio_da_fala(wav) > 0.4
    assert tts.cortar_silencio_inicial(wav) is True
    assert verificar._inicio_da_fala(wav) <= 0.1
    assert abs(tts.duracao_audio(wav) - (antes - 0.45)) < 0.06  # 50 ms de respiro ficam


def test_corte_que_falha_mantem_a_fala(tmp_path):
    ruim = tmp_path / "fala-01.wav"
    ruim.write_bytes(b"nao e audio")
    assert tts.cortar_silencio_inicial(str(ruim)) is False
    assert ruim.read_bytes() == b"nao e audio"
    assert not os.path.exists(tmp_path / "fala-01.corte.wav")


def test_gemini_corta_o_silencio_so_da_fala_01(tmp_path, monkeypatch):
    def sintetizar(fala, dest, estilo=None):
        _audio(dest, 0.4)

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)
    _, _, _, durs = tts._sintetizar_gemini(["One two.", "Three four."], str(tmp_path), None)
    assert verificar._inicio_da_fala(str(tmp_path / "fala-01.wav")) <= 0.1
    assert verificar._inicio_da_fala(str(tmp_path / "fala-02.wav")) > 0.3  # pausa entre cenas fica
    assert durs[0] < durs[1] - 0.3


def test_verificar_primeira_fala(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    _audio(str(pasta / "fala-01.wav"), 0.1)
    assert verificar._checar_primeira_fala(str(pasta)).ok
    _audio(str(pasta / "fala-01.wav"), 0.6)
    c = verificar._checar_primeira_fala(str(pasta))
    assert not c.ok and c.valor.startswith("0.6")
    dry = verificar._checar_primeira_fala(str(pasta), {"provedor_tts": "dry"})
    assert not dry.ok and dry.estado == "NOT_MEASURED" and "dry-run" in dry.valor
    os.remove(pasta / "fala-01.wav")
    c = verificar._checar_primeira_fala(str(pasta))
    assert not c.ok and c.estado == "NOT_MEASURED"


def test_verificar_gancho(tmp_path):
    subs.escrever_ass(_frases(), str(tmp_path / "legendas.ass"),
                      gancho=("NEVER TAKE A DYING WOMAN'S TAPE", 2.9))
    assert verificar._checar_gancho(str(tmp_path), "NEVER TAKE A DYING WOMAN'S TAPE").ok
    assert not verificar._checar_gancho(str(tmp_path), "OUTRO TEXTO").ok
    subs.escrever_ass(_frases(), str(tmp_path / "legendas.ass"))
    c = verificar._checar_gancho(str(tmp_path), "NEVER TAKE A DYING WOMAN'S TAPE")
    assert not c.ok and "sem evento Gancho" in c.valor


def test_brilho_do_frame0_so_avisa(tmp_path):
    mp4 = str(tmp_path / "preto.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=108x192:d=1", "-pix_fmt", "yuv420p", mp4], check=True)
    c = verificar._checar_brilho_frame0(mp4)
    assert c.ok and c.valor.startswith("aviso")
