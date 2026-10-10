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

