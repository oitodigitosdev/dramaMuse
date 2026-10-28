import subprocess

import pytest

from dramamuse.audiovisual import PoliticaAV, medir


@pytest.fixture
def video(tmp_path):
    def criar(gancho=True, fonte=24, movendo=True):
        entrada = "nullsrc=size=360x640:rate=10:duration=2,geq=lum='128+100*sin(X/12+T)':cb=128:cr=128" if movendo else "color=c=gray:s=360x640:r=10:d=2"
        filtros = ["drawbox=x=0:y=0:w=iw:h=220:color=black:t=fill",
                   "drawbox=x=0:y=390:w=iw:h=250:color=black:t=fill",
                   f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:text=hello world:fontcolor=white:fontsize={fonte}:x=40:y=500"]
        if gancho:
            filtros.append("drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:text=THE DOOR:fontcolor=white:fontsize=30:x=40:y=70")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-threads", "1", "-f", "lavfi",
                        "-i", entrada, "-vf", ",".join(filtros), "-c:v", "libx264",
                        "-threads", "1", "-pix_fmt", "yuv420p", str(tmp_path / "short.mp4")], check=True)
        return tmp_path
    return criar


def executar(pasta, **politica):
    checks, detalhes = medir(str(pasta), {"gancho_tela": {"texto": "THE DOOR"}},
                            {"tomadas": [{"duracao_s": 2, "movimento": "zoom_in"}]},
                            [(0, 2, "hello world")], PoliticaAV(**politica))
    return {c.nome: c for c in checks}, detalhes


def test_exact_words_and_motion_are_observed(video):
    checks, detalhes = executar(video(), movimento_obrigatorio=True)
    assert checks["texto_no_mp4"].estado == "PASS"
    assert checks["legibilidade_amostrada"].estado == "PASS"
    assert checks["movimento_no_mp4"].estado == "PASS"
    assert len(detalhes["amostras_texto"]) == 2
    assert detalhes["amostras_movimento"][0]["tempos_s"] == [.4, 1., 1.6]
    assert checks["relacao_imagem_fala"].estado == "NOT_MEASURED"


def test_hook_metadata_cannot_replace_mp4_words(video):
    checks, detalhes = executar(video(gancho=False))
    assert checks["texto_no_mp4"].estado == "FAIL"
    assert detalhes["amostras_texto"][1]["texto_presente"] is False


def test_tiny_caption_cannot_pass_legibility(video):
    checks, _ = executar(video(fonte=5))
    assert checks["legibilidade_amostrada"].estado == "FAIL"


def test_declared_motion_does_not_replace_measurement(video):
    checks, _ = executar(video(movendo=False), movimento_obrigatorio=True)
    assert checks["movimento_no_mp4"].estado == "FAIL"
    assert checks["movimento_no_mp4"].ok is False


def test_missing_ocr_blocks_required_text(video, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_TESSERACT", "/not-installed/tesseract")
    checks, _ = executar(video())
    assert checks["texto_no_mp4"].estado == "NOT_MEASURED"
    assert checks["texto_no_mp4"].ok is False


def test_unknown_required_review_does_not_approve(video):
    checks, _ = executar(video(), alinhamento_obrigatorio=True,
                         semantica_obrigatoria=True, revisao_integral_obrigatoria=True)
    for nome in ("alinhamento_audio_legenda", "relacao_imagem_fala", "revisao_audiovisual_integral"):
        assert checks[nome].estado == "NOT_MEASURED"
        assert checks[nome].ok is False


def test_estimated_manifest_cannot_manufacture_alignment(video):
    checks, _ = medir(str(video()), {}, {"alinhamento": {"metodo": "medido", "ok": True}},
                     [(0, 2, "hello world")], PoliticaAV(alinhamento_obrigatorio=True))
    check = next(c for c in checks if c.nome == "alinhamento_audio_legenda")
    assert check.estado == "NOT_MEASURED"
    assert check.ok is False


@pytest.mark.parametrize("limites", [dict(altura_glifo_min_relativa=0), dict(mudanca_pixel_min=0), dict(mudanca_pixel_min=float("nan"))])
def test_invalid_observation_policy_rejected(limites):
    with pytest.raises(ValueError):
        PoliticaAV(**limites)


@pytest.mark.parametrize("config", [None, {"inventado": True}, {"semantica_obrigatoria": "false"}, {"altura_glifo_min_relativa": True}, {"texto_obrigatorio": False}])
def test_manifest_policy_cannot_silently_remove_required_measurement(config):
    from dramamuse.audiovisual import politica
    with pytest.raises(ValueError):
        politica({"politica_av": config})


def test_profile_motion_obligation_and_explicit_unknown_policy():
    from dramamuse.audiovisual import politica
    assert politica({}, True).movimento_obrigatorio is True
    assert politica({"politica_av": {"semantica_obrigatoria": True}}).semantica_obrigatoria is True
    with pytest.raises(ValueError):
        politica({"politica_av": {"movimento_obrigatorio": False}}, True)


def test_animated_caption_region_cannot_manufacture_scene_motion(tmp_path):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=360x640:r=10:d=2",
                    "-vf", "drawbox=x=0:y=390:w=iw:h=30:color=white:t=fill:enable='between(t,0.5,1.5)'",
                    "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", str(tmp_path / "short.mp4")], check=True)
    checks, details = medir(str(tmp_path), {}, {"tomadas": [{"duracao_s": 2}]}, [], PoliticaAV(movimento_obrigatorio=True))
    check = next(c for c in checks if c.nome == "movimento_no_mp4")
    assert check.estado == "FAIL"
    assert details["amostras_movimento"][0]["mudanca_pixel_media"] == [0, 0]

def test_string_narracao_does_not_crash_or_pass(video):
    checks, _ = medir(str(video()), {"narracao": "plain spoken text without sentence objects"},
                      {"tomadas": [{"duracao_s": 2}]},
                      [(0, 2, "hello world")], PoliticaAV(alinhamento_obrigatorio=True))
    by_name = {c.nome: c for c in checks}
    assert by_name["alinhamento_audio_legenda"].estado == "NOT_MEASURED"
    assert by_name["alinhamento_audio_legenda"].ok is False
    assert by_name["relacao_imagem_fala"].estado == "NOT_MEASURED"


def test_literal_ocr_quote_does_not_hide_following_caption(monkeypatch, tmp_path):
    from PIL import Image
    from dramamuse import audiovisual

    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        '5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t0\t"\n'
        "5\t1\t1\t1\t2\t1\t0\t100\t100\t40\t96\twhoever\n"
        "5\t1\t1\t1\t2\t2\t110\t100\t100\t40\t96\thears\n"
        "5\t1\t1\t1\t2\t3\t220\t100\t30\t40\t96\tit\n"
        "5\t1\t1\t1\t2\t4\t260\t100\t100\t40\t96\tpromises\n"
        "5\t1\t1\t1\t3\t1\t0\t150\t100\t40\t96\ttobacco\n"
        "5\t1\t1\t1\t3\t2\t110\t150\t50\t40\t96\tfor\n"
        "5\t1\t1\t1\t3\t3\t170\t150\t100\t40\t96\ttomorrow;\n"
    )
    monkeypatch.setattr(audiovisual, "_quadro", lambda *args: Image.new("RGB", (360, 640)))
    monkeypatch.setattr(audiovisual.shutil, "which", lambda name: "tesseract")
    monkeypatch.setattr(audiovisual.subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args[0], 0, stdout=tsv.encode()))

    checks, details = medir(str(tmp_path), {}, {},
                           [(0, 2, "whoever hears it promises tobacco for tomorrow;")])
    by_name = {check.nome: check for check in checks}
    assert by_name["texto_no_mp4"].estado == "PASS"
    assert by_name["legibilidade_amostrada"].estado == "PASS"
    assert details["amostras_texto"][0]["texto_ocr"] == "whoever hears it promises tobacco for tomorrow;"
    assert details["amostras_texto"][0]["linhas"] == 2


def _leitura(tempo, esperado, presente):
    return {"tempo_s": tempo, "esperado": esperado,
            "texto_ocr": esperado if presente else "ruido",
            "texto_presente": presente, "altura_glifo_min_px": 80,
            "altura_quadro_px": 1920, "linhas": 1,
            "legibilidade_geometrica": presente}


def test_text_missed_at_the_primary_instant_is_read_later_in_the_same_cue(monkeypatch, tmp_path):
    """A karaoke wipe or glare on one frame is not absence if the cue still shows the words."""
    def falso(mp4, tempo, esperado, gancho, politica):
        if gancho:
            presente = tempo > 0
        else:
            presente = abs(tempo - 0.5) > 1e-9
        return _leitura(tempo, esperado, presente)

    monkeypatch.setattr("dramamuse.audiovisual._texto", falso)
    checks, detalhes = medir(str(tmp_path),
                             {"gancho_tela": {"texto": "I ANSWERED ARLINDO'S LIGHT"}}, {},
                             [(0.0, 1.0, "northbound BR-364,")])
    por_nome = {c.nome: c for c in checks}
    assert por_nome["texto_no_mp4"].estado == "PASS"
    assert por_nome["legibilidade_amostrada"].estado == "PASS"
    assert all(a["texto_presente"] and a["legibilidade_geometrica"]
               for a in detalhes["amostras_texto"])


def test_text_missing_for_the_whole_cue_still_fails(monkeypatch, tmp_path):
    monkeypatch.setattr("dramamuse.audiovisual._texto",
                        lambda *args, **kwargs: _leitura(args[1], args[2], False))
    checks, _ = medir(str(tmp_path),
                      {"gancho_tela": {"texto": "I ANSWERED ARLINDO'S LIGHT"}}, {},
                      [(0.0, 1.0, "northbound BR-364,")])
    por_nome = {c.nome: c for c in checks}
    assert por_nome["texto_no_mp4"].estado == "FAIL"
    assert por_nome["legibilidade_amostrada"].estado == "FAIL"


def test_short_cue_is_not_resampled(monkeypatch, tmp_path):
    """A keyframe seek on a cue shorter than 0.35s can land on the next line."""
    def falso(mp4, tempo, esperado, gancho, politica):
        presente = (not gancho) and abs(tempo - 0.1) > 1e-9
        return _leitura(tempo, esperado, presente)

    monkeypatch.setattr("dramamuse.audiovisual._texto", falso)
    checks, _ = medir(str(tmp_path), {}, {}, [(0.0, 0.2, "engine running")])
    por_nome = {c.nome: c for c in checks}
    assert por_nome["texto_no_mp4"].estado == "FAIL"
    assert por_nome["legibilidade_amostrada"].estado == "FAIL"
