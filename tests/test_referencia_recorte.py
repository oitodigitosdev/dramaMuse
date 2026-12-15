"""Referência PNG do mascote na inferência Runware dos recortes do T2/T5."""
import base64
import json
from pathlib import Path

from dramamuse import minimax, remotion_m4
from dramamuse.templates import animado


PNG_FIXTURE = b"\x89PNG\r\n\x1a\nmascote-parado-medo"
DATA_URI = "data:image/png;base64," + base64.b64encode(PNG_FIXTURE).decode("ascii")


def _pasta_mascote(tmp_path: Path) -> Path:
    pasta = tmp_path / "mascote"
    pasta.mkdir()
    (pasta / "parado_medo.png").write_bytes(PNG_FIXTURE)
    return pasta


def test_data_uri_referencia_mascote_usa_parado_medo(tmp_path):
    pasta = _pasta_mascote(tmp_path)
    assert animado._referencia_mascote_data_uri(pasta) == DATA_URI


def test_renderizar_animado_envia_referencia_so_em_recortes(tmp_path, monkeypatch):
    pasta_mascote = _pasta_mascote(tmp_path)
    monkeypatch.setenv(animado.ENV_MASCOTE_DIR, str(pasta_mascote))
    monkeypatch.setenv(animado.ENV_SO_PROPS, "1")
    chamadas: list[dict] = []
    monkeypatch.setattr(animado, "montar_minimo", lambda *a, **k: {
        "assets": [{"id": "pai", "papel": "personagem",
                    "poses": {"parada": "guard", "reage": "warning"}}]})

    def fake_gerar(prompt, destino, aspect, **kwargs):
        chamadas.append({"prompt": prompt, "destino": destino,
                         "aspect": aspect, **kwargs})
        Path(destino).write_bytes(b"ok")
        return True

    from dramamuse import remotion_m4 as m4
    monkeypatch.setattr(m4, "_tentar_gerar_imagem", fake_gerar)

    def fake_executar(caminho, saida, **kwargs):
        t2 = Path(saida)
        assert kwargs["gerar_imagem"]("p recorte", t2 / "re.png", "1:1") is True
        assert kwargs["gerar_imagem"]("p fundo", t2 / "fu.png", "9:16") is True
        base = t2 / "img/_cache_real/pai__parada.png"
        base.parent.mkdir(parents=True)
        base.write_bytes(b"pai")
        gerar = kwargs["gerar_imagem"]
        gerar("two fingers", t2 / "pai__reage.parcial.png", "1:1")
        gerar(animado.PILOTO.PREFIXO_RECORTE_OBJETO, t2 / "chair.png", "1:1")
        (t2 / "props_recortes.json").write_text(
            json.dumps({"palavras": [], "cenas": []}), encoding="utf-8")
        return {"narracao": {"duracao_s": 1.0}, "roteiro": {},
                "imagens": {}, "renders": {},
                "props": {"recortes": t2 / "props_recortes.json"}}

    monkeypatch.setattr(animado.PILOTO, "executar", fake_executar)
    custo_runware = {"teto_usd": 1.0, "real_usd": 0.0,
                     "estimado_usd": 0.0, "imagens": {}}
    roteiro = {"titulo": "Teste", "cenas": [{"fala": "One line."}]}

    animado.renderizar_animado(
        str(tmp_path), roteiro, dry_run=True, custo_runware=custo_runware)

    recorte, fundo, gesto, cadeira = chamadas
    assert gesto["referencia"] == "data:image/png;base64,cGFp"
    assert "Same character" in gesto["prompt"]
    assert "referencia" not in cadeira
    assert recorte["aspect"] == "1:1"
    assert recorte["referencia"] == DATA_URI
    assert recorte["custo"] is custo_runware
    assert recorte["permitir_minimax"] is False
    assert fundo["aspect"] == "9:16"
    assert "referencia" not in fundo
    assert fundo["custo"] is custo_runware


def test_tentar_gerar_imagem_compativel_sem_referencia(tmp_path, monkeypatch):
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    chamadas: list[tuple] = []

    def fake_runware(prompt, destino, aspect, custo=None):
        chamadas.append((prompt, destino, aspect, custo))

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", fake_runware)
    destino = tmp_path / "a.png"
    assert remotion_m4._tentar_gerar_imagem("p", destino, "1:1") is True
    assert chamadas == [("p", destino, "1:1", None)]


def test_tentar_gerar_imagem_passa_referencia_e_ignora_fundo(tmp_path, monkeypatch):
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    chamadas: list[dict] = []

    def fake_runware(prompt, destino, aspect, **kwargs):
        chamadas.append({"prompt": prompt, "aspect": aspect, **kwargs})

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", fake_runware)
    destino = tmp_path / "a.png"
    assert remotion_m4._tentar_gerar_imagem(
        "p", destino, "3:4", referencia=DATA_URI) is True
    assert remotion_m4._tentar_gerar_imagem(
        "p", destino, "9:16", referencia=DATA_URI) is True
    assert chamadas[0]["referencia"] == DATA_URI
    assert chamadas[0]["aspect"] == "3:4"
    assert "referencia" not in chamadas[1]
    assert chamadas[1]["aspect"] == "9:16"


def test_gerar_imagem_runware_envia_data_uri_e_prompt_de_estilo(tmp_path, monkeypatch):
    chamadas: list[dict] = []

    def fake_runware(prompt, destino, **kwargs):
        chamadas.append({"prompt": prompt, "destino": destino, **kwargs})

    monkeypatch.setattr(minimax, "_gerar_runware", fake_runware)
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave",))

    remotion_m4._gerar_imagem_runware(
        "prompt recorte", tmp_path / "r.png", "3:4", referencia=DATA_URI)
    remotion_m4._gerar_imagem_runware(
        "prompt fundo", tmp_path / "f.png", "9:16", referencia=DATA_URI)
    remotion_m4._gerar_imagem_runware(
        "prompt sem ref", tmp_path / "s.png", "1:1")

    recorte, fundo, sem_ref = chamadas
    assert recorte["referencia"] == DATA_URI
    assert "STYLE REFERENCE ONLY" in recorte["prompt"]
    assert "cartoon proportions" not in recorte["prompt"]
    assert "do NOT copy the boy's identity" in recorte["prompt"]
    assert "monsters" in recorte["prompt"] and "objects" in recorte["prompt"]
    assert "referencia" not in fundo
    assert fundo["prompt"] == "prompt fundo"
    assert "referencia" not in sem_ref
    assert sem_ref["prompt"] == "prompt sem ref"
    assert DATA_URI not in recorte["prompt"]
