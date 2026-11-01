"""Juiz visual: HTTP sempre injetado; nenhum teste aqui abre socket.

As respostas do Jev sao falsas e o JPEG e gerado com Pillow em `tmp_path`.
O autouse da suite desliga `DRAMAMUSE_JUIZ_VISUAL`; o fixture `juiz_ligado`
apaga a env, e o monkeypatch do teste roda depois do autouse.
"""
import base64
import io
import json
import os

import pytest
from PIL import Image

from dramamuse import juiz_visual


@pytest.fixture(autouse=True)
def juiz_ligado(monkeypatch):
    monkeypatch.delenv(juiz_visual.VARIAVEL_LIGA, raising=False)


@pytest.fixture
def imagem(tmp_path):
    caminho = tmp_path / "cena-01.png"
    Image.new("RGB", (1200, 1600), (12, 24, 36)).save(caminho)
    return str(caminho)


def respostas(**mudancas):
    answers = {
        "anatomy_ok": {"noul": 0.81},
        "garbled_text": {"noul": 0.09},
        "text_legible": {"noul": 0.96},
        "ai_slop": {"choice": "crafted",
                    "probabilities": {"crafted": 0.91, "generic": 0.05,
                                      "broken": 0.04}},
        "title_box": {"x": 0.1, "y": 0.6, "w": 0.8, "h": 0.2},
    }
    answers.update(mudancas)
    return {"answers": answers}


class Resposta:
    def __init__(self, dados):
        self.dados = dados

    def json(self):
        return self.dados

    def raise_for_status(self):
        return None


def postar_com(dados, chamadas=None):
    def postar(url, headers=None, json=None, timeout=None):
        if chamadas is not None:
            chamadas.append({"url": url, "headers": headers, "corpo": json,
                             "timeout": timeout})
        if isinstance(dados, Exception):
            raise dados
        return Resposta(dados)
    return postar


def test_sem_chave_pula_sem_http(monkeypatch, imagem):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    chamadas = []
    r = juiz_visual.julgar_arquivo(imagem, postar=postar_com(respostas(), chamadas))
    assert r["ok"] is True and r["pulado"] is True
    assert r["motivo"] == "sem TYPESAFE_API_KEY"
    assert chamadas == []
    lote = juiz_visual.revisar_lote([imagem], postar=postar_com(respostas(), chamadas))
    assert lote["ok"] is True and lote["pulado"] is True
    assert lote["motivo"] == "sem TYPESAFE_API_KEY"
    assert chamadas == []


def test_dry_run_nao_chama_http(imagem):
    chamadas = []
    lote = juiz_visual.revisar_lote([(imagem, "prompt")], dry_run=True,
                                    postar=postar_com(respostas(), chamadas))
    assert lote["ok"] is True and lote["pulado"] is True
    assert lote["motivo"] == "dry-run"
    assert chamadas == []


def test_env_desligada_nao_chama_http(monkeypatch, imagem):
    monkeypatch.setenv(juiz_visual.VARIAVEL_LIGA, "0")
    chamadas = []
    lote = juiz_visual.revisar_lote([imagem],
                                    postar=postar_com(respostas(), chamadas))
    assert lote["ok"] is True and lote["pulado"] is True
    assert chamadas == []


def test_cena_com_notas_boas_passa(imagem):
    r = juiz_visual.julgar_arquivo(imagem, postar=postar_com(respostas()))
    assert r["ok"] is True and r["pulado"] is False
    assert r["arquivo"] == "cena-01.png"
    assert r["notas"]["anatomy_ok"] == pytest.approx(0.81)
    assert r["notas"]["garbled_text"] == pytest.approx(0.09)
    assert r["notas"]["text_legible"] == pytest.approx(0.96)
    assert r["notas"]["p_broken"] == pytest.approx(0.04)
    assert r["notas"]["p_generic"] == pytest.approx(0.05)
    assert set(r["notas"]["title_box"]) == {"x", "y", "w", "h"}
    assert r["problemas"] == []


def test_capa_com_notas_boas_passa(imagem):
    r = juiz_visual.julgar_arquivo(imagem, capa=True,
                                   postar=postar_com(respostas()))
    assert r["ok"] is True


def test_anatomia_ruim_reprova(imagem):
    r = juiz_visual.julgar_arquivo(
        imagem, postar=postar_com(respostas(anatomy_ok={"noul": 0.05})))
    assert r["ok"] is False
    assert any("anatomy_ok" in p for p in r["problemas"])


def test_texto_embaralhado_reprova(imagem):
    r = juiz_visual.julgar_arquivo(
        imagem, postar=postar_com(respostas(garbled_text={"noul": 0.9})))
    assert r["ok"] is False
    assert any("garbled_text" in p for p in r["problemas"])


def test_capa_exige_texto_legivel(imagem):
    dados = respostas(text_legible={"noul": 0.5})
    capa = juiz_visual.julgar_arquivo(imagem, capa=True, postar=postar_com(dados))
    assert capa["ok"] is False
    assert any("text_legible" in p for p in capa["problemas"])
    cena = juiz_visual.julgar_arquivo(imagem, postar=postar_com(dados))
    assert cena["ok"] is True
    assert cena["notas"]["text_legible"] == pytest.approx(0.5)


def test_ai_slop_broken_reprova(imagem):
    r = juiz_visual.julgar_arquivo(
        imagem, postar=postar_com(respostas(
            ai_slop={"choice": "crafted",
                     "probabilities": {"crafted": 0.55, "generic": 0.05,
                                       "broken": 0.4}})))
    assert r["ok"] is False
    assert any("broken" in p for p in r["problemas"])


def test_ai_slop_generic_reprova(imagem):
    r = juiz_visual.julgar_arquivo(
        imagem, postar=postar_com(respostas(
            ai_slop={"choice": "generic",
                     "probabilities": {"crafted": 0.35, "generic": 0.6,
                                       "broken": 0.05}})))
    assert r["ok"] is False
    assert any("generic" in p for p in r["problemas"])


def test_ai_slop_so_com_rotulo(imagem):
    r = juiz_visual.julgar_arquivo(
        imagem, postar=postar_com(respostas(ai_slop={"choice": "generic"})))
    assert r["notas"]["p_generic"] == 1.0
    assert r["notas"]["p_broken"] == 0.0
    assert r["ok"] is False


def test_corpo_manda_header_modelo_e_jpeg_reduzido(imagem):
    chamadas = []
    juiz_visual.julgar_arquivo(imagem, postar=postar_com(respostas(), chamadas))
    assert len(chamadas) == 1
    chamada = chamadas[0]
    assert chamada["url"].endswith("/systemone")
    assert chamada["timeout"] == 30
    assert chamada["headers"]["TypeSafe-Danger-Zone-Images"] == "true"
    assert chamada["headers"]["Authorization"].startswith("Bearer ")
    assert chamada["headers"]["Content-Type"] == "application/json"
    corpo = chamada["corpo"]
    assert corpo["model"] == "jev-1.14.0"
    ref = corpo["state"]["frame"]
    # OIT-39: a ref e o VALOR no state e a chave do asset (nao o nome do arquivo)
    assert set(corpo["assets"]) == {ref}
    assert ref.startswith("img-")
    asset = corpo["assets"][ref]
    for pergunta in corpo["questions"].values():
        assert "`frame`" in pergunta["instructions"]
    assert asset["type"] == "image" and asset["format"] == "jpg"
    assert asset["data_base64"]
    bruto = base64.b64decode(asset["data_base64"])
    assert bruto[:2] == b"\xff\xd8"
    with Image.open(io.BytesIO(bruto)) as reduzida:
        assert max(reduzida.size) <= 768
        assert reduzida.format == "JPEG"
    perguntas = corpo["questions"]
    assert {nome: pergunta["type"] for nome, pergunta in perguntas.items()} == {
        "anatomy_ok": "noul", "garbled_text": "noul", "text_legible": "noul",
        "ai_slop": "choice", "title_box": "box"}


def test_modelo_visual_por_env(monkeypatch, imagem):
    monkeypatch.setenv("TYPESAFE_MODELO_VISUAL", "jev-9.0.0")
    chamadas = []
    juiz_visual.julgar_arquivo(imagem, postar=postar_com(respostas(), chamadas))
    assert chamadas[0]["corpo"]["model"] == "jev-9.0.0"


def test_regeracao_para_em_duas_e_alerta(tmp_path, monkeypatch, imagem):
    monkeypatch.setenv(juiz_visual.VARIAVEL_MENCAO, "U999")
    chamadas, regeracoes = [], []

    def regenerar(prompt, caminho):
        regeracoes.append((prompt, caminho))
        return caminho

    lote = juiz_visual.revisar_lote(
        [(imagem, "um corredor vazio a noite")], regenerar=regenerar,
        episodio_id="s01e17", diretorio=str(tmp_path),
        postar=postar_com(respostas(anatomy_ok={"noul": 0.05}), chamadas))

    assert lote["ok"] is False
    assert len(chamadas) == 3          # 1 julgamento + 2 regeracoes
    assert len(regeracoes) == 2
    assert regeracoes[0] == ("um corredor vazio a noite", imagem)
    assert lote["imagens"][0]["regeracoes"] == 2
    assert lote["alertas"] and os.path.isfile(lote["alertas"][0])
    with open(lote["alertas"][0], encoding="utf-8") as f:
        dado = json.load(f)
    assert dado["texto"].startswith("<@U999>")
    assert dado["id"] == "s01e17"
    assert dado["dry_run"] is True and dado["enviado"] is False


def test_regeracao_que_passa_nao_alerta(tmp_path, imagem):
    chamadas = []

    def postar(url, headers=None, json=None, timeout=None):
        chamadas.append(url)
        notch = 0.05 if len(chamadas) == 1 else 0.81
        return Resposta(respostas(anatomy_ok={"noul": notch}))

    def regenerar(prompt, caminho):
        return caminho

    lote = juiz_visual.revisar_lote(
        [(imagem, "prompt")], regenerar=regenerar, episodio_id="s01e17",
        diretorio=str(tmp_path), postar=postar)

    assert lote["ok"] is True
    assert len(chamadas) == 2
    assert lote["imagens"][0]["regeracoes"] == 1
    assert lote["alertas"] == []
    assert not (tmp_path / "alertas").exists()


def test_erro_de_rede_reprova_sem_levantar(tmp_path, imagem):
    r = juiz_visual.julgar_arquivo(
        imagem, postar=postar_com(ConnectionError("sem rede")))
    assert r["ok"] is False
    assert r["pulado"] is False
    assert any("ConnectionError" in p for p in r["problemas"])
    lote = juiz_visual.revisar_lote(
        [imagem], diretorio=str(tmp_path),
        postar=postar_com(ConnectionError("sem rede")))
    assert lote["ok"] is False


def test_resposta_sem_answers_reprova(tmp_path, imagem):
    r = juiz_visual.julgar_arquivo(imagem, postar=postar_com({"estado": "ok"}))
    assert r["ok"] is False
    assert r["problemas"] == ["resposta sem answers"]
    lote = juiz_visual.revisar_lote([imagem], diretorio=str(tmp_path),
                                    postar=postar_com({"estado": "ok"}))
    assert lote["ok"] is False


def test_nota_ausente_ou_fora_da_faixa_reprova(imagem):
    for bruto in ({"noul": 1.5}, {}, 0.81):
        r = juiz_visual.julgar_arquivo(
            imagem, postar=postar_com(respostas(anatomy_ok=bruto)))
        if bruto == 0.81:
            assert r["ok"] is True   # float solto, no intervalo
        else:
            assert r["ok"] is False
            assert any("anatomy_ok" in p for p in r["problemas"])


@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_pipeline_chama_o_juiz_visual_no_dry_run(tmp_path, monkeypatch):
    from dramamuse import juiz_visual as modulo, pipeline

    chamadas = []

    def revisar(pares, **kwargs):
        chamadas.append((list(pares), kwargs))
        return {"ok": True, "pulado": True, "imagens": [], "alertas": [],
                "problemas": []}

    monkeypatch.setattr(modulo, "revisar_lote", revisar)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro",
                        lambda *a, **k: (9.0, "ok"))
    temas = tmp_path / "temas.txt"
    temas.write_text("o quarto 7 estava ocupado\n", encoding="utf-8")
    pipeline.rodar_lote(str(temas), str(tmp_path / "out"), dry_run=True)

    assert [kwargs["capa"] for _, kwargs in chamadas] == [False, True]
    pares, kwargs = chamadas[0]
    assert kwargs["dry_run"] is True
    assert kwargs["regenerar"] is None
    assert kwargs["capa"] is False
    assert [os.path.basename(c) for c, _ in pares] == [
        f"cena-{i:02d}.png" for i in range(1, len(pares) + 1)]
    assert len(pares) == 6
    assert all(prompt for _, prompt in pares)
    assert kwargs["episodio_id"]
    # Depois do render, o frame 0 recebe a capa com o titulo: o mesmo juiz em
    # modo capa mede o texto que fica queimado antes da cena 1 (sem regerar).
    pares_capa, kwargs_capa = chamadas[1]
    assert kwargs_capa["capa"] is True
    assert kwargs_capa["regenerar"] is None
    assert [os.path.basename(c) for c, _ in pares_capa] == ["capa.jpg"]
