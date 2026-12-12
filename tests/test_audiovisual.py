import subprocess
from pathlib import Path

import pytest
from PIL import Image

from dramamuse import audiovisual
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
    # A amostragem comeca depois da capa (0,5 s) mais um quadro.
    assert detalhes["amostras_movimento"][0]["tempos_s"] == pytest.approx(
        [.8267, 1.2667, 1.7067], abs=1e-3)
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
         # 30 fps: a amostragem depois da capa nao pode cair no 1o quadro da
         # tomada seguinte por arredondamento de 0,1 s.
         "-i", "nullsrc=size=360x640:rate=30:duration=2,"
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


@pytest.mark.parametrize("duracao", [0.4, 0.7])
def test_tomada_sem_trecho_visivel_depois_da_capa_nao_e_medida(
        monkeypatch, duracao):
    """Tomada inteira sob a capa (ou com < 0,3 s visivel) fica NOT_MEASURED.

    Nenhum quadro dela e amostrado; a medida nao pode sair da troca capa ->
    tomada nem de um trecho curto demais para afirmar movimento ou parada.
    """
    tempos = []

    def quadro_falso(mp4, tempo):
        tempos.append(tempo)
        return Image.new("RGB", (100, 100), (40 * len(tempos), 0, 0))

    monkeypatch.setattr(audiovisual, "_quadro", quadro_falso)
    checks, detalhes = medir(
        ".", {},
        {"tomadas": [{"duracao_s": duracao, "movimento": "estatico"},
                     {"duracao_s": 1, "movimento": "zoom_in"}]},
        [], PoliticaAV(movimento_obrigatorio=True))
    amostras = detalhes["amostras_movimento"]
    assert len(tempos) == 3
    assert all(t > audiovisual.CAPA_INICIO_S + audiovisual.FOLGA_APOS_CAPA_S
               for t in tempos)
    assert amostras[0]["medida"] is False
    assert amostras[0]["tempos_s"] == []
    assert amostras[0]["mudanca_pixel_media"] == []
    assert amostras[0]["motivo_nao_medida"]
    assert amostras[0]["parada_observada"] is None
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "NOT_MEASURED", parada.motivo
    assert parada.ok is True
    assert parada.obrigatoria is False
    assert "sob a capa" in parada.valor
    assert next(c for c in checks if c.nome == "movimento_no_mp4").estado == "PASS"


def test_movel_sob_a_capa_nao_esconde_movel_parada_medida(monkeypatch):
    """Regressao: tomada movel sob a capa nao pode zerar a cobranca das demais.

    A 1a tomada movel fica inteira sob a capa; a 2a esta visivel e nao muda de
    pixels. Antes da correcao a checagem inteira virava NOT_MEASURED (nao
    obrigatoria) e a tomada parada passava.
    """

    def quadro_parado(mp4, tempo):
        return Image.new("RGB", (100, 100), (60, 0, 0))

    monkeypatch.setattr(audiovisual, "_quadro", quadro_parado)
    checks, detalhes = medir(
        ".", {},
        {"tomadas": [{"duracao_s": 0.4, "movimento": "zoom_in"},
                     {"duracao_s": 1, "movimento": "zoom_in"}]},
        [], PoliticaAV(movimento_obrigatorio=True))
    amostras = detalhes["amostras_movimento"]
    assert amostras[0]["medida"] is False
    assert amostras[1]["medida"] is True
    check = next(c for c in checks if c.nome == "movimento_no_mp4")
    assert check.estado == "FAIL", check.motivo
    assert check.ok is False
    assert check.obrigatoria is True
    assert check.valor.startswith("0/1")
    assert "1 sob a capa" in check.valor


def test_estatica_sob_a_capa_nao_esconde_cartela_que_se_move(monkeypatch):
    """Mesma regressao para a cartela: a estatica medida continua cobrada."""
    tempos = []

    def quadro_movendo(mp4, tempo):
        tempos.append(tempo)
        return Image.new("RGB", (100, 100), (40 * len(tempos), 0, 0))

    monkeypatch.setattr(audiovisual, "_quadro", quadro_movendo)
    checks, detalhes = medir(
        ".", {},
        {"tomadas": [{"duracao_s": 0.4, "movimento": "estatico"},
                     {"duracao_s": 1.4, "movimento": "estatico"}]},
        [], PoliticaAV(movimento_obrigatorio=True))
    amostras = detalhes["amostras_movimento"]
    assert amostras[0]["medida"] is False
    assert amostras[1]["medida"] is True
    assert max(amostras[1]["mudanca_pixel_media"]) > PoliticaAV().mudanca_pixel_estatico_max
    check = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert check.estado == "FAIL", check.motivo
    assert check.ok is False
    assert check.obrigatoria is True
    assert check.valor.startswith("0/1")
    assert "1 sob a capa" in check.valor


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


def test_lote_extrai_as_mesmas_miniaturas_do_caminho_antigo(video):
    """O lote nao pode mudar um pixel: miniatura identica byte a byte."""
    mp4 = str(video() / "short.mp4")
    tempos = [0.8267, 1.2667, 1.7067]
    antigas = [audiovisual._miniatura(audiovisual._quadro(mp4, t)) for t in tempos]
    novas = audiovisual._miniaturas_lote(mp4, tempos)
    assert [n.size for n in novas] == [(160, 96)] * len(tempos)
    assert [n.mode for n in novas] == ["L"] * len(tempos)
    assert [n.tobytes() for n in novas] == [a.tobytes() for a in antigas]


def test_medir_com_lote_igual_ao_fallback(video, monkeypatch):
    """Lote acelerado e extracao quadro a quadro dao o mesmo resultado."""
    pasta = video()
    manifesto = {"tomadas": [{"duracao_s": 1, "movimento": "zoom_in"},
                             {"duracao_s": 1, "movimento": "estatico"}]}
    checks_lote, det_lote = medir(str(pasta), {}, manifesto, [],
                                  PoliticaAV(movimento_obrigatorio=True))

    def falhar(*args, **kwargs):
        raise RuntimeError("lote desligado no teste")

    monkeypatch.setattr(audiovisual, "_miniaturas_lote", falhar)
    checks_fb, det_fb = medir(str(pasta), {}, manifesto, [],
                              PoliticaAV(movimento_obrigatorio=True))
    assert det_lote["amostras_movimento"] == det_fb["amostras_movimento"]
    assert [(c.nome, c.estado, c.ok, c.valor, c.obrigatoria) for c in checks_lote] == [
        (c.nome, c.estado, c.ok, c.valor, c.obrigatoria) for c in checks_fb]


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
