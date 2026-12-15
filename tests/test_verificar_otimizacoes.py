"""Testes unitarios das otimizacoes do --verificar (sem render real)."""
import shutil
import subprocess
import threading

import pytest
from PIL import Image, ImageDraw, ImageFont

from dramamuse import audiovisual, verificar
from dramamuse.audiovisual import PoliticaAV, medir


def _run_falso(saida_erro="", chamadas=None):
    def falso(cmd, **kwargs):
        if chamadas is not None:
            chamadas.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=saida_erro)
    return falso


def test_ffmpeg_stderr_usa_vn(monkeypatch):
    chamadas = []
    monkeypatch.setattr(verificar.subprocess, "run", _run_falso(chamadas=chamadas))
    assert verificar._ffmpeg_stderr("x.mp4", "ebur128") == ""
    cmd = chamadas[0]
    assert cmd[0] == "ffmpeg" and "-vn" in cmd
    assert cmd.index("-vn") < cmd.index("-af")


def test_lufs_e_pausas_diretos_mantem_filtros(monkeypatch):
    filtros = []

    def falso(mp4, filtro):
        filtros.append(filtro)
        if filtro == "ebur128":
            return "I: -14.5 LUFS\n"
        return "silence_start: 1.0\nsilence_start: 10.0\n"

    monkeypatch.setattr(verificar, "_ffmpeg_stderr", falso)
    assert verificar._lufs("x.mp4") == -14.5
    assert verificar._pausas_mudas("x.mp4", 40.0) == 2
    assert filtros == ["ebur128", "silencedetect=n=-45dB:d=0.25"]


def test_medidas_audio_combina_ebur128_e_silencedetect_numa_passada(monkeypatch):
    saida = (
        "  Integrated loudness:\n    I:         -14.2 LUFS\n"
        "silence_start: 1.0\nsilence_end: 1.5\n"
        "silence_start: 10.0\nsilence_start: 39.0\n"
    )
    chamadas = []
    monkeypatch.setattr(verificar.subprocess, "run", _run_falso(saida, chamadas))
    lufs, pausas = verificar._medidas_audio("x.mp4", 40.0)
    assert lufs == -14.2
    assert pausas == 2  # 1.0 e 10.0; 39.0 passa de dur - 2.0
    assert len(chamadas) == 1
    cmd = chamadas[0]
    assert "-vn" in cmd
    filtro = cmd[cmd.index("-af") + 1]
    assert "ebur128" in filtro
    assert "silencedetect=n=-45dB:d=0.25" in filtro


def test_medidas_audio_respeita_monkeypatch_de_lufs_e_pausas(monkeypatch):
    chamadas = []
    monkeypatch.setattr(verificar.subprocess, "run", _run_falso(chamadas=chamadas))
    monkeypatch.setattr(verificar, "_lufs", lambda _: -13.0)
    monkeypatch.setattr(verificar, "_pausas_mudas", lambda *_: 3)
    assert verificar._medidas_audio("x.mp4", 40.0) == (-13.0, 3)
    assert chamadas == []


def _legenda_referencia(quadro):
    w, h = quadro.size
    px = quadro.crop((0, int(h * verificar.FAIXA_LEGENDA[0]), w,
                      int(h * verificar.FAIXA_LEGENDA[1]))).tobytes()
    visiveis = sum(
        1 for i in range(0, len(px), 3)
        if (px[i] > 180 and px[i + 1] > 160 and px[i + 2] < 90)
        or (px[i] > 180 and px[i + 1] < 90 and px[i + 2] < 90))
    return visiveis >= verificar.MIN_PIXELS_LEGENDA


def test_checar_legenda_visivel_equivalente_ao_criterio_de_pixels():
    cores = [
        (0, 0, 0), (255, 255, 0), (255, 51, 51), (255, 0, 0),
        (180, 160, 89), (181, 161, 89), (181, 160, 90),
        (181, 90, 89), (181, 89, 89), (180, 89, 89),
        (255, 237, 0), (255, 85, 85), (250, 62, 58),
    ]
    for cor in cores:
        quadro = Image.new("RGB", (80, 100), cor)
        assert verificar._checar_legenda_visivel(quadro) is _legenda_referencia(quadro)

    # Limiar exato de MIN_PIXELS_LEGENDA: 399 vs 400 pixels amarelos na faixa.
    for quantidade in (verificar.MIN_PIXELS_LEGENDA - 1, verificar.MIN_PIXELS_LEGENDA):
        quadro = Image.new("RGB", (40, 100), (0, 0, 0))
        px = quadro.load()
        restantes = quantidade
        for y in range(int(100 * verificar.FAIXA_LEGENDA[0]),
                       int(100 * verificar.FAIXA_LEGENDA[1])):
            for x in range(40):
                if restantes:
                    px[x, y] = (255, 255, 0)
                    restantes -= 1
        assert verificar._checar_legenda_visivel(quadro) == (
            quantidade >= verificar.MIN_PIXELS_LEGENDA)
        assert verificar._checar_legenda_visivel(quadro) is _legenda_referencia(quadro)


def test_texto_gancho_usa_mascara_quando_bruto_falha(monkeypatch):
    chamadas = []

    def ocr_falso(imagem):
        chamadas.append(imagem)
        return []

    monkeypatch.setattr(audiovisual, "_quadro", lambda *_: Image.new("RGB", (200, 300)))
    monkeypatch.setattr(audiovisual, "_ocr", ocr_falso)
    r = audiovisual._texto("x.mp4", 1.0, "THE DOOR", True, PoliticaAV())
    assert len(chamadas) > 1  # gancho tambem tenta as mascaras quando o bruto falha
    assert r["ocr"] == "bruto" and not r["texto_presente"]
    chamadas.clear()
    audiovisual._texto("x.mp4", 1.0, "THE DOOR", False, PoliticaAV())
    assert len(chamadas) > 1  # legenda karaoke ainda tenta as mascaras


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract ausente")
def test_gancho_creme_sobre_fundo_listrado_e_detectado(monkeypatch):
    quadro = Image.new("RGB", (1080, 1920), (18, 22, 35))
    desenho = ImageDraw.Draw(quadro)
    for y in range(0, 1920, 24):
        cor = (60 + (y // 24) % 5 * 20, 30 + (y // 24) % 3 * 25, 70 + (y // 24) % 7 * 15)
        desenho.rectangle((0, y, 1080, y + 11), fill=cor)
    fonte = ImageFont.truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 150)
    desenho.text((110, 240), "THE DOOR", font=fonte, fill=(245, 235, 195),
                 stroke_width=2, stroke_fill=(10, 10, 10))
    monkeypatch.setattr(audiovisual, "_quadro", lambda *_: quadro)
    r = audiovisual._texto("x.mp4", 0.2, "THE DOOR", True, PoliticaAV())
    assert r["texto_presente"] and r["legibilidade_geometrica"], r


def test_titulo_fora_do_frame0_paralelo_reporta_menor_tempo(monkeypatch, tmp_path):
    (tmp_path / "legendas.ass").write_text("", encoding="utf-8")
    chamadas = []
    lock = threading.Lock()

    def ocr_falso(_mp4, tempo, _esperado, _gancho, _politica):
        with lock:
            chamadas.append(tempo)
        if tempo == 3.0:
            return {"texto_presente": True}
        if tempo == 6.0:
            raise ValueError("falha")
        return {"texto_presente": False}

    monkeypatch.setattr(audiovisual, "_texto", ocr_falso)
    check = verificar._checar_titulo_fora_do_frame0(
        str(tmp_path), "x.mp4", 30.0, 8.0, {"titulo": "TITULO"})
    assert check.ok is False
    assert "OCR achou 'TITULO' em 3s" in check.valor
    assert "6s" not in check.valor
    assert 3.0 in chamadas and 6.0 in chamadas  # todas as amostras rodaram


def test_titulo_fora_do_frame0_paralelo_erro_menor_tempo_vence(monkeypatch, tmp_path):
    (tmp_path / "legendas.ass").write_text("", encoding="utf-8")

    def ocr_falso(_mp4, tempo, _esperado, _gancho, _politica):
        if tempo == 0.5:
            raise ValueError("falha")
        if tempo == 1.5:
            return {"texto_presente": True}
        return {"texto_presente": False}

    monkeypatch.setattr(audiovisual, "_texto", ocr_falso)
    check = verificar._checar_titulo_fora_do_frame0(
        str(tmp_path), "x.mp4", 30.0, 8.0, {"titulo": "TITULO"})
    assert check.ok is False
    assert "OCR nao medido em 0.5s (ValueError)" in check.valor
    assert "OCR achou" not in check.valor


def test_titulo_fora_do_frame0_amostras_rodam_em_paralelo(monkeypatch, tmp_path):
    (tmp_path / "legendas.ass").write_text("", encoding="utf-8")
    barreira = threading.Barrier(2, timeout=5)

    def ocr_falso(_mp4, tempo, _esperado, _gancho, _politica):
        if abs(tempo - 1 / 30) < 1e-6 or abs(tempo - 0.5) < 1e-6:
            barreira.wait()
        return {"texto_presente": False}

    monkeypatch.setattr(audiovisual, "_texto", ocr_falso)
    check = verificar._checar_titulo_fora_do_frame0(
        str(tmp_path), "x.mp4", 30.0, 6.0, {"titulo": "TITULO"})
    assert check.ok is True


def _leitura(tempo, esperado, presente=True):
    return {"tempo_s": tempo, "esperado": esperado, "texto_ocr": esperado,
            "texto_presente": presente, "altura_glifo_min_px": 80,
            "altura_quadro_px": 1920, "linhas": 1,
            "legibilidade_geometrica": presente}


def test_medir_paralelo_preserva_ordem_das_amostras_de_texto(monkeypatch, tmp_path):
    liberar = threading.Event()

    def texto_falso(_mp4, tempo, esperado, _gancho, _politica):
        if esperado == "primeiro":
            assert liberar.wait(timeout=5)
        elif esperado == "segundo":
            liberar.set()
        return _leitura(tempo, esperado, True)

    monkeypatch.setattr(audiovisual, "_texto", texto_falso)
    _, detalhes = medir(
        str(tmp_path), {}, {},
        [(0.0, 1.0, "primeiro"), (1.0, 2.0, "segundo")], PoliticaAV())
    assert [a["esperado"] for a in detalhes["amostras_texto"]] == ["primeiro", "segundo"]


def test_medir_paralelo_preserva_ordem_dos_erros(monkeypatch, tmp_path):
    depois_c = threading.Event()
    depois_b = threading.Event()

    def texto_falso(_mp4, _tempo, esperado, _gancho, _politica):
        if esperado == "a":
            assert depois_b.wait(timeout=5)
            raise OSError("a")
        if esperado == "b":
            assert depois_c.wait(timeout=5)
            depois_b.set()
            raise ValueError("b")
        depois_c.set()
        raise KeyError("c")

    monkeypatch.setattr(audiovisual, "_texto", texto_falso)
    checks, detalhes = medir(
        str(tmp_path), {}, {},
        [(0.0, 0.2, "a"), (1.0, 1.2, "b"), (2.0, 2.2, "c")], PoliticaAV())
    assert detalhes["amostras_texto"] == []
    check = next(c for c in checks if c.nome == "texto_no_mp4")
    assert check.valor == "0/3 amostras; erros=OSError,ValueError,KeyError"


def test_medir_paralelo_preserva_ordem_das_amostras_de_movimento(monkeypatch, tmp_path):
    liberar = threading.Event()

    def quadro_falso(_mp4, tempo):
        if tempo < 2.0:
            assert liberar.wait(timeout=5)
        elif tempo > 3.5:
            liberar.set()
        return Image.new("RGB", (100, 100), (10, 10, 10))

    monkeypatch.setattr(audiovisual, "_quadro", quadro_falso)
    _, detalhes = medir(
        str(tmp_path), {},
        {"tomadas": [{"duracao_s": 2.0}, {"duracao_s": 2.0}]},
        [], PoliticaAV())
    amostras = detalhes["amostras_movimento"]
    assert [a["inicio_s"] for a in amostras] == [0.0, 2.0]
    assert amostras[0]["tempos_s"] == [0.4, 1.0, 1.6]
    assert amostras[1]["tempos_s"] == [2.4, 3.0, 3.6]


def test_medir_tomada_com_falha_mantem_inicio_real_da_seguinte(monkeypatch, tmp_path):
    chamadas = []
    falhou = False
    lock = threading.Lock()

    def quadro_falso(_mp4, tempo):
        nonlocal falhou
        with lock:
            chamadas.append(tempo)
            # Falha no instante da primeira tomada, nao na primeira thread do lock.
            if abs(tempo - 0.4) < 1e-6 and not falhou:
                falhou = True
                raise OSError("falha")
        return Image.new("RGB", (100, 100), (10, 10, 10))

    monkeypatch.setattr(audiovisual, "_quadro", quadro_falso)
    checks, detalhes = medir(
        str(tmp_path), {},
        {"tomadas": [{"duracao_s": 2.0}, {"duracao_s": 2.0}]},
        [], PoliticaAV())
    check = next(c for c in checks if c.nome == "movimento_no_mp4")
    assert "erros=OSError" in check.valor
    assert [a["inicio_s"] for a in detalhes["amostras_movimento"]] == [0.0]
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["tempos_s"] == pytest.approx([0.4, 1.0, 1.6])
    # A segunda tomada rodou otimista em 2.4..3.6 e foi reexecutada no inicio real.
    assert 2.4 in chamadas
    assert sum(1 for t in chamadas if abs(t - 1.0) < 1e-9) == 1
