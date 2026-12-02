"""Hook sem titulo queimado: o ASS nao tem "Gancho"; o texto grande fica na capa.

O verificador foi invertido: em vez de exigir o evento Gancho de 0 s, ele reprova
qualquer evento desse estilo (ou com o texto do gancho fora do frame 0).
"""
import os
import subprocess

from dramamuse import render, subs, tts, verificar


def _frases():
    pals = [{"word": w, "start_ms": i * 300, "end_ms": (i + 1) * 300}
            for i, w in enumerate("Never take a tape from a dying woman.".split())]
    return subs.agrupar_frases(pals)


def test_ass_nao_tem_estilo_nem_dialogue_gancho(tmp_path):
    txt = open(subs.escrever_ass(_frases(), str(tmp_path / "s.ass")), encoding="utf-8").read()
    assert "Gancho" not in txt
    dialogos = [l for l in txt.splitlines() if l.startswith("Dialogue:")]
    assert sum(1 for l in dialogos if l.startswith("Dialogue: 0,")) == 2
    assert all(l.split(",", 4)[3] == "TikTok" for l in dialogos)
    assert "Style: Gancho" not in txt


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
    _, _, _, durs, _ = tts._sintetizar_gemini(["One two.", "Three four."], str(tmp_path), None)
    assert verificar._inicio_da_fala(str(tmp_path / "fala-01.wav")) <= 0.1
    # a pausa entre cenas fica, mas limitada ao respiro maximo
    assert 0.3 < verificar._inicio_da_fala(str(tmp_path / "fala-02.wav")) <= 0.36
    assert durs[1] > durs[0]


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


def test_verificar_reprova_gancho_no_ass(tmp_path):
    subs.escrever_ass(_frases(), str(tmp_path / "legendas.ass"))
    assert verificar._checar_gancho(str(tmp_path), "NEVER TAKE A DYING WOMAN'S TAPE").ok
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 1,0:00:00.00,0:00:02.90,Gancho,NEVER TAKE A DYING WOMAN'S TAPE\n",
        encoding="utf-8")
    c = verificar._checar_gancho(str(tmp_path), "NEVER TAKE A DYING WOMAN'S TAPE")
    assert not c.ok and "Gancho" in c.valor
    # texto do gancho como legenda comum depois do frame 0 tambem reprova
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 0,0:00:01.00,0:00:03.00,TikTok,{\\q2}NEVER TAKE A DYING WOMAN'S TAPE\n",
        encoding="utf-8")
    c = verificar._checar_gancho(str(tmp_path), "NEVER TAKE A DYING WOMAN'S TAPE")
    assert not c.ok and "fora do frame 0" in c.valor


def test_brilho_do_frame0_so_avisa(tmp_path):
    mp4 = str(tmp_path / "preto.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=108x192:d=1", "-pix_fmt", "yuv420p", mp4], check=True)
    c = verificar._checar_brilho_frame0(mp4)
    assert c.ok and c.valor.startswith("aviso")


def test_verificar_preserva_karaoke_que_coincide_com_titulo(tmp_path):
    subs.escrever_ass(_frases(), str(tmp_path / "legendas.ass"))
    assert verificar._checar_gancho(str(tmp_path), "Never take a tape from a").ok
