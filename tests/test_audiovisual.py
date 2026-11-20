import subprocess
from pathlib import Path

import pytest

from dramamuse.audiovisual import MOTIVO_OCR_REMOVIDO, PoliticaAV, medir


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


def _assert_texto_nao_lido(checks):
    for nome in ("texto_no_mp4", "legibilidade_amostrada"):
        assert checks[nome].estado == "NOT_MEASURED"
        assert checks[nome].obrigatoria is False
        assert checks[nome].ok is True
        assert checks[nome].valor == MOTIVO_OCR_REMOVIDO
        assert checks[nome].valor == "OCR removido por decisão do usuário"


def _vigia_sem_tesseract(monkeypatch):
    real = subprocess.run

    def vigia(cmd, *args, **kwargs):
        argv = cmd if isinstance(cmd, (list, tuple)) else [cmd]
        assert not any("tesseract" in str(parte) for parte in argv), argv
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", vigia)


def test_texto_queimado_nao_vira_pass_e_movimento_mede(video, monkeypatch):
    pasta = video()
    monkeypatch.setenv("DRAMAMUSE_TESSERACT", "/not-installed/tesseract")
    _vigia_sem_tesseract(monkeypatch)
    checks, detalhes = executar(pasta, movimento_obrigatorio=True)
    _assert_texto_nao_lido(checks)
    assert checks["movimento_no_mp4"].estado == "PASS"
    assert detalhes["amostras_texto"] == []
    assert detalhes["metodo_texto"] == "nao-lido"
    assert detalhes["amostras_movimento"][0]["tempos_s"] == [.4, 1., 1.6]
    assert detalhes["amostras_movimento"][0]["parada_observada"] is None
    assert checks["cartela_parada_no_mp4"].estado == "NOT_MEASURED"
    assert checks["cartela_parada_no_mp4"].obrigatoria is False
    assert checks["cartela_parada_no_mp4"].ok is True
    assert checks["relacao_imagem_fala"].estado == "NOT_MEASURED"


def test_gancho_queimado_tambem_nao_e_lido(video, monkeypatch):
    _vigia_sem_tesseract(monkeypatch)
    checks, detalhes = executar(video(gancho=False))
    _assert_texto_nao_lido(checks)
    assert detalhes["amostras_texto"] == []


def test_glifo_minusculo_nao_vira_pass_nem_fail_de_leitura(video):
    checks, _ = executar(video(fonte=5))
    _assert_texto_nao_lido(checks)


def test_declared_motion_does_not_replace_measurement(video):
    checks, _ = executar(video(movendo=False), movimento_obrigatorio=True)
    assert checks["movimento_no_mp4"].estado == "FAIL"
    assert checks["movimento_no_mp4"].ok is False
    _assert_texto_nao_lido(checks)


def test_tomada_estatica_de_cartela_nao_exige_movimento(tmp_path):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "nullsrc=size=360x640:rate=10:duration=2,"
               "geq=lum='if(lt(T,1),128,128+100*sin(X/12+T))':cb=128:cr=128",
         "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
         str(tmp_path / "short.mp4")], check=True)
    checks, detalhes = medir(
        str(tmp_path), {},
        {"tomadas": [{"duracao_s": 1, "movimento": "estatico"},
                     {"duracao_s": 1, "movimento": "zoom_in"}]},
        [], PoliticaAV(movimento_obrigatorio=True))
    check = next(c for c in checks if c.nome == "movimento_no_mp4")
    assert check.estado == "PASS", check.motivo
    assert check.valor.startswith("1/1")
    assert [a["estatico"] for a in detalhes["amostras_movimento"]] == [True, False]
    paradas = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert paradas.estado == "PASS", paradas.motivo
    assert detalhes["amostras_movimento"][0]["parada_observada"] is True
    assert detalhes["amostras_movimento"][1]["parada_observada"] is None


def test_cartela_marcada_estatica_que_se_move_reprova(video):
    """Regressao: a marca `estatico` sozinha nao pode isentar a cartela do pixel."""
    checks, detalhes = medir(
        str(video(movendo=True)), {},
        {"tomadas": [{"duracao_s": 2, "movimento": "estatico"}]},
        [], PoliticaAV(movimento_obrigatorio=True))
    check = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert check.estado == "FAIL", check.motivo
    assert check.ok is False
    assert detalhes["amostras_movimento"][0]["parada_observada"] is False
    assert all(m > PoliticaAV().mudanca_pixel_estatico_max
               for m in detalhes["amostras_movimento"][0]["mudanca_pixel_media"])


def test_manifesto_todo_estatico_continua_reprovando(tmp_path):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "color=c=gray:s=360x640:r=10:d=2", "-c:v", "libx264",
         "-threads", "1", "-pix_fmt", "yuv420p", str(tmp_path / "short.mp4")],
        check=True)
    checks, _ = medir(
        str(tmp_path), {},
        {"tomadas": [{"duracao_s": 1, "movimento": "estatico"},
                     {"duracao_s": 1, "movimento": "estatico"}]},
        [], PoliticaAV(movimento_obrigatorio=True))
    check = next(c for c in checks if c.nome == "movimento_no_mp4")
    assert check.estado == "FAIL"
    assert check.ok is False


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


@pytest.mark.parametrize("limites", [
    dict(mudanca_pixel_min=0), dict(mudanca_pixel_min=float("nan")),
    dict(mudanca_pixel_estatico_max=-0.1),
    dict(mudanca_pixel_estatico_max=float("nan")),
    dict(mudanca_pixel_estatico_max=255),
])
def test_invalid_observation_policy_rejected(limites):
    with pytest.raises(ValueError):
        PoliticaAV(**limites)


@pytest.mark.parametrize("config", [
    None,
    {"inventado": True},
    {"semantica_obrigatoria": "false"},
    {"altura_glifo_min_relativa": True},
    {"altura_glifo_min_relativa": 0.02},
    {"texto_obrigatorio": False},
    {"texto_obrigatorio": True},
])
def test_manifest_policy_cannot_silently_remove_required_measurement(config):
    from dramamuse.audiovisual import politica
    with pytest.raises(ValueError):
        politica({"politica_av": config})


def test_profile_motion_obligation_and_explicit_unknown_policy():
    from dramamuse.audiovisual import politica
    from dramamuse.artifacts import verifier_policy
    assert politica({}, True).movimento_obrigatorio is True
    assert politica({"politica_av": {"semantica_obrigatoria": True}}).semantica_obrigatoria is True
    assert politica({"politica_av": {"mudanca_pixel_estatico_max": 0.1}}
                    ).mudanca_pixel_estatico_max == 0.1
    assert politica({}).versao == "av-sem-ocr-v2"
    assert verifier_policy()["audiovisual_defaults"]["versao"] == "av-sem-ocr-v2"
    assert verifier_policy()["audiovisual_defaults"]["mudanca_pixel_estatico_max"] == 0.25
    assert "texto_obrigatorio" not in verifier_policy()["audiovisual_defaults"]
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


def test_runtime_nao_nomeia_tesseract():
    raiz = Path(__file__).resolve().parents[1]
    alvos = [p for p in (raiz / "src").rglob("*.py") if p.is_file()]
    alvos += [p for p in (raiz / "scripts").glob("*") if p.is_file()]
    alvos.append(raiz / ".github/workflows/offline.yml")
    ruins = []
    for caminho in alvos:
        texto = caminho.read_text(encoding="utf-8", errors="ignore").casefold()
        if "tesseract" in texto:
            ruins.append(str(caminho.relative_to(raiz)))
    assert not ruins
    from dramamuse import audiovisual
    for nome in ("_ocr", "_texto", "_medir_texto", "_mascara_legenda",
                 "_mascara_cores_legenda", "_mascara_bloco_central", "_fold_ocr"):
        assert not hasattr(audiovisual, nome)
