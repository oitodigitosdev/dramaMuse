"""Modelado ponta a ponta em dry-run, sem passar pelo CLI (teste slow)."""
import json
from pathlib import Path

import pytest

from dramamuse import capa, modelado, pipeline, referencias

FIXTURES = Path(__file__).parent / "fixtures" / "referencias"
ID_TUNDA = "7705604752825928991"


def _transcricao() -> str:
    dados = json.loads((FIXTURES / "treg_tiktok_transcricao.json").read_text(encoding="utf-8"))
    return dados["output"]["data"]["transcript"]


def _frases() -> list[dict]:
    return referencias.parse_vtt(_transcricao())


def _storyboard_bruto():
    return json.loads((FIXTURES / "gemini_storyboard.json").read_text(encoding="utf-8"))


def _candidato(identificador: str) -> dict:
    dados = (FIXTURES / "treg_tiktok_busca.json").read_text(encoding="utf-8")
    return next(c for c in referencias.parse_busca(dados) if c["id"] == identificador)


def _criar_referencia(raiz, identificador: str, *, views=None, publicado_em=None,
                      narrador=False, frases=None, storyboard=None, descricao=None,
                      duracao_s=None) -> Path:
    pasta = Path(raiz) / "referencias" / identificador
    pasta.mkdir(parents=True, exist_ok=True)
    candidato = _candidato(identificador) if identificador == ID_TUNDA else {}
    meta = {
        "id": identificador,
        "plataforma": "tiktok",
        "autor": candidato.get("autor", "autor-teste"),
        "url": candidato.get("url", f"https://example.invalid/video/{identificador}"),
        "views": candidato.get("views", 1000) if views is None else views,
        "duracao_s": duracao_s or candidato.get("duracao_s", 103.68),
        "publicado_em": publicado_em or candidato.get("publicado_em", "2026-01-01"),
        "descricao": descricao if descricao is not None else candidato.get("descricao", ""),
        "coletado_em": "2026-11-19T00:00:00+00:00",
    }
    storyboard = (storyboard if storyboard is not None
                  else referencias.normalizar_storyboard(_storyboard_bruto(), meta["duracao_s"]))
    storyboard = dict(storyboard)
    storyboard["narrador_em_camera"] = narrador
    (pasta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (pasta / "transcricao.vtt").write_text(_transcricao(), encoding="utf-8")
    (pasta / "frases.json").write_text(json.dumps(frases or _frases()), encoding="utf-8")
    (pasta / "storyboard.json").write_text(json.dumps(storyboard), encoding="utf-8")
    return pasta


@pytest.mark.slow
@pytest.mark.timeout(900)
def test_cli_modelar_dry_run_ponta_a_ponta(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    out = tmp_path / "out"

    ref = modelado.escolher_referencia(referencias.raiz_padrao(), str(out))
    assert ref is not None
    tema = str(ref.get("id") or "")
    texto = modelado.texto_da_referencia(ref)
    salvas = modelado.trocas_salvas(
        ref,
        lambda: modelado.cultura_e_trocas(
            texto, True, referencia_id=str(ref.get("id") or ""),
            evidencia=modelado.evidencia_da_referencia(ref),
            descricao=str(ref.get("descricao") or "")),
        dry_run=True,
    )
    roteiro = modelado.montar_roteiro(
        ref, salvas["trocas"], cultura=salvas["cultura"],
        titulo=salvas.get("titulo"), capa=salvas.get("capa"),
        descricao=salvas.get("descricao"))
    roteiro = modelado.reescrever_imagens(roteiro, dry_run=True, referencia=ref)
    modelado.conferir_literal(ref, roteiro)
    pipeline.rodar_tema(tema, str(out), dry_run=True, roteiro_avulso=roteiro)

    pasta = out / ID_TUNDA
    assert (pasta / "short.mp4").is_file()
    assert (pasta / "short.mp4").stat().st_size > 1000
    roteiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["modo"] == "modelado"
    assert roteiro["referencia"]["id"] == ID_TUNDA
    assert roteiro["trocas_de_nome"] == []
    manifesto = json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["perfil"] == "en_modelado"
    assert "cartela" in manifesto["imagens"]
    from PIL import Image
    cartelas = []
    for png in pasta.glob("imagem-*.png"):
        with Image.open(png) as imagem:
            if imagem.size == (capa.CARTELA_LARGURA, capa.CARTELA_ALTURA):
                cartelas.append(png)
    assert cartelas
