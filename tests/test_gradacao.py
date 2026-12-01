"""Gradacao de cor: a imagem paga do provedor pousa na paleta da xilogravura.

O que importa (comportamento, nao implementacao): cor fora da paleta vira a
escala preto/creme, vermelho e carmim continuam vermelhos e a ordem dos tons
nao muda. O PNG pago nunca e reescrito: o render e a capa leem uma copia.
"""
import colorsys
import hashlib
import os
import subprocess

import pytest
from PIL import Image

from dramamuse import capa, gradacao, pipeline, render


def _hsv(cor):
    """(matiz em graus, saturacao, valor) de um pixel RGB."""
    r, g, b = (c / 255.0 for c in cor)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return h * 360.0, s, v


def _pintar(pasta, nome, cor, tamanho=(96, 168)):
    caminho = os.path.join(str(pasta), nome)
    Image.new("RGB", tamanho, cor).save(caminho)
    return caminho


def _sha(caminho):
    with open(caminho, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _graduado(cor, tamanho=(8, 8)):
    return gradacao.aplicar(Image.new("RGB", tamanho, cor)).getpixel((2, 2))


# --- a paleta ---

def test_azul_saturado_vira_neutro():
    """Camisa azul do Runware: sai da paleta e entra na escala da xilogravura."""
    for azul in ((38, 74, 206), (40, 80, 220), (0, 0, 255)):
        assert _hsv(azul)[1] > 0.5, f"{azul} nao e o caso saturado do teste"
        _matiz, saturacao, _valor = _hsv(_graduado(azul))
        assert saturacao < 0.08, f"{azul} -> {_graduado(azul)}"


def test_vermelho_saturado_continua_vermelho():
    """O acento vermelho do canal atravessa a gradacao intacto."""
    for vermelho in ((205, 40, 32), (200, 30, 30), (180, 20, 25)):
        matiz, saturacao, _valor = _hsv(_graduado(vermelho))
        assert matiz >= 340.0 or matiz <= 20.0, f"{vermelho} -> matiz {matiz:.1f}"
        assert saturacao > 0.5, f"{vermelho} -> saturacao {saturacao:.2f}"


def test_cinza_fica_neutro():
    """Cinza ja e a paleta: sai cinza quente, nunca colorido."""
    for cinza in ((128, 128, 128), (60, 60, 60), (200, 200, 200)):
        _matiz, saturacao, _valor = _hsv(_graduado(cinza))
        assert saturacao < 0.08, f"{cinza} -> {_graduado(cinza)}"


def test_luminancia_preserva_a_ordem():
    """Mais escuro continua mais escuro: a escala mapeia tons em ordem."""
    tons = [_graduado((v, v, v)) for v in range(0, 256, 16)]
    luzes = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in tons]
    assert all(a < b for a, b in zip(luzes, luzes[1:], strict=False)), luzes


def test_escala_pousa_no_creme_e_no_preto_do_canal():
    """As pontas da escala sao as cores da capa, nao cinzas arbitrarios."""
    assert gradacao.CREME == capa.CREME
    assert _graduado((255, 255, 255)) == pytest.approx(gradacao.CREME, abs=2)
    assert _graduado((0, 0, 0)) == pytest.approx(gradacao.PRETO_ESCALA, abs=1)


def test_aplicar_nao_altera_a_imagem_de_entrada():
    original = Image.new("RGB", (8, 8), (38, 74, 206))
    antes = original.tobytes()
    gradacao.aplicar(original)
    assert original.tobytes() == antes


# --- as copias: o PNG pago nunca e reescrito ---

def test_copia_graduada_preserva_o_arquivo_pago(tmp_path):
    pago = _pintar(tmp_path, "imagem-01.png", (38, 74, 206))
    antes = _sha(pago)

    mapa, temp = gradacao.graduadas([pago])
    try:
        assert list(mapa) == [pago]
        assert mapa[pago] != pago
        assert _sha(pago) == antes, "a imagem paga nao pode ser reescrita"
        _matiz, saturacao, _valor = _hsv(Image.open(mapa[pago]).convert("RGB")
                                         .getpixel((10, 10)))
        assert saturacao < 0.08
    finally:
        gradacao.limpar(temp)
    assert not os.path.exists(temp)


def test_graduadas_desligada_nao_copia_nada(monkeypatch, tmp_path):
    pago = _pintar(tmp_path, "imagem-01.png", (38, 74, 206))
    monkeypatch.setattr(gradacao, "GRADACAO_ATIVA", False)
    mapa, temp = gradacao.graduadas([pago])
    assert mapa == {} and temp == ""


def test_graduadas_ignora_imagem_ausente(tmp_path):
    """Arquivo que nao existe nao derruba a etapa: o ffmpeg reclama como antes."""
    mapa, temp = gradacao.graduadas([os.path.join(str(tmp_path), "nao-existe.png")])
    assert mapa == {} and temp == ""


def test_graduadas_sem_extensao_e_jpg_saem_como_png_lossless(tmp_path):
    """Entrada .jpg ou sem extensao e gravada como PNG graduado (nao pula nem recodifica em JPEG)."""
    jpg = os.path.join(str(tmp_path), "foto.jpg")
    Image.new("RGB", (64, 64), (38, 74, 206)).save(jpg, format="JPEG")
    sem_ext = os.path.join(str(tmp_path), "quadro")
    Image.new("RGB", (64, 64), (38, 74, 206)).save(sem_ext, format="PNG")

    mapa, temp = gradacao.graduadas([jpg, sem_ext])
    try:
        assert set(mapa) == {jpg, sem_ext}
        for origem in (jpg, sem_ext):
            destino = mapa[origem]
            assert destino.endswith(".png")
            with Image.open(destino) as im:
                assert im.format == "PNG"
                _matiz, saturacao, _valor = _hsv(im.convert("RGB").getpixel((10, 10)))
                assert saturacao < 0.08
    finally:
        gradacao.limpar(temp)
    assert not os.path.exists(temp)


# --- no render ---

def test_render_le_a_copia_graduada_e_nao_o_png_pago(monkeypatch, tmp_path):
    """O ffmpeg recebe a copia graduada; o arquivo do episodio fica intacto."""
    pago = _pintar(tmp_path, "imagem-01.png", (38, 74, 206))
    antes = _sha(pago)
    entradas = []
    saturacao_lida = []

    def falso_segmentos(comandos):
        for cmd in comandos:
            entrada = cmd[cmd.index("-i") + 1]
            entradas.append(entrada)
            # a copia e apagada no fim do render: le antes de sair
            saturacao_lida.append(_hsv(Image.open(entrada).convert("RGB")
                                       .getpixel((10, 10)))[1])

    monkeypatch.setattr(render, "_rodar_segmentos", falso_segmentos)
    monkeypatch.setattr(render, "_rodar", lambda *a, **k: None)
    monkeypatch.setattr(render, "_executar",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    render.montar_tomadas(
        str(tmp_path),
        [{"imagem": "imagem-01.png", "duracao_s": 1.0,
          "movimento": "zoom_in", "cena": 1}],
        "voz.mp3", "l.ass", str(tmp_path / "short.mp4"))

    assert len(entradas) == 1
    assert entradas[0] != pago
    assert not os.path.exists(entradas[0]), "a copia temporaria e apagada no fim"
    assert saturacao_lida[0] < 0.08
    assert _sha(pago) == antes


def test_cartela_nao_e_graduada(monkeypatch, tmp_path):
    """Cartela ja nasce na paleta (`capa.desenhar_cartela`): o render le o PNG dela."""
    cartela = _pintar(tmp_path, "imagem-01.png", (38, 74, 206))
    entradas = []

    def falso_segmentos(comandos):
        entradas.extend(cmd[cmd.index("-i") + 1] for cmd in comandos)

    monkeypatch.setattr(render, "_rodar_segmentos", falso_segmentos)
    monkeypatch.setattr(render, "_rodar", lambda *a, **k: None)
    monkeypatch.setattr(render, "_executar",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    render.montar_tomadas(
        str(tmp_path),
        [{"imagem": "imagem-01.png", "duracao_s": 1.0,
          "movimento": render.MOVIMENTO_ESTATICO, "cena": 1}],
        "voz.mp3", "l.ass", str(tmp_path / "short.mp4"))

    assert entradas == [cartela]


def test_cartela_estatica_usa_original_mesmo_quando_arquivo_aparece_em_tomada_movel(
    monkeypatch, tmp_path
):
    """Mesma imagem em tomada movel e estatica: so a movel recebe a copia graduada."""
    original = _pintar(tmp_path, "imagem-01.png", (38, 74, 206))
    entradas = []
    saturacoes = []

    def falso_segmentos(comandos):
        for cmd in comandos:
            entrada = cmd[cmd.index("-i") + 1]
            entradas.append(entrada)
            saturacoes.append(_hsv(Image.open(entrada).convert("RGB")
                                   .getpixel((10, 10)))[1])

    monkeypatch.setattr(render, "_rodar_segmentos", falso_segmentos)
    monkeypatch.setattr(render, "_rodar", lambda *a, **k: None)
    monkeypatch.setattr(render, "_executar",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    render.montar_tomadas(
        str(tmp_path),
        [
            {"imagem": "imagem-01.png", "duracao_s": 1.0,
             "movimento": "zoom_in", "cena": 1},
            {"imagem": "imagem-01.png", "duracao_s": 1.0,
             "movimento": render.MOVIMENTO_ESTATICO, "cena": 2},
        ],
        "voz.mp3", "l.ass", str(tmp_path / "short.mp4"))

    assert len(entradas) == 2
    assert entradas[0] != original
    assert saturacoes[0] < 0.08
    assert entradas[1] == original
    assert saturacoes[1] > 0.5


def test_capa_do_frame0_usa_a_imagem_graduada(tmp_path):
    """O frame 0 tem o mesmo look das tomadas: fundo sem a camisa azul."""
    _pintar(tmp_path, "imagem-01.png", (38, 74, 206), tamanho=(768, 1344))
    caminho = pipeline._capa_do_frame0(
        str(tmp_path), {"avulso": True, "id": "avulso-2026-12-01",
                        "titulo": "The River"})
    with Image.open(caminho) as im:
        _matiz, saturacao, _valor = _hsv(im.convert("RGB").getpixel((540, 960)))
    assert saturacao < 0.15, f"fundo da capa ainda colorido (saturacao {saturacao:.2f})"
