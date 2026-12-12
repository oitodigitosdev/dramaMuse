"""Registro de templates de roteiro e a escolha por episodio (offline)."""
import json
import os
import time
from dataclasses import replace

import pytest

from dramamuse import pipeline
from dramamuse.roteiros import registro


def _limpar_env(monkeypatch):
    for chave in (registro.ENV_FIXO, registro.ENV_ROTACAO, registro.ENV_PILOTO):
        monkeypatch.delenv(chave, raising=False)


def _episodio(out_dir, nome, *, template="espelho", origem="rotacao", dias_atras=0.0):
    """Pasta irma com `roteiro_template.json` (a rotacao so conta origem rotacao)."""
    pasta = out_dir / nome
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / "roteiro_template.json"
    caminho.write_text(json.dumps({
        "template": template, "versao": 1, "variantes": {}, "origem": origem,
    }), encoding="utf-8")
    if dias_atras:
        antigo = time.time() - dias_atras * 86400
        os.utime(caminho, (antigo, antigo))
    return pasta


def _gravado(pasta):
    return json.loads((pasta / "roteiro_template.json").read_text(encoding="utf-8"))


def _catalogo_base():
    return [{
        "id": "espelho", "nome": "R0 Espelho do Viral", "status": "ativo",
        "versao": 1, "duracao_s": None, "videos_compativeis": ["dossie"],
        "batidas": ["historia do viral coletado"], "variantes": {},
    }]


def _escrever_catalogo(tmp_path, dados):
    caminho = tmp_path / "catalogo.json"
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    return caminho


@pytest.fixture
def dois_ativos(monkeypatch):
    monkeypatch.setattr(registro, "CATALOGO", (
        registro.TemplateRoteiro("espelho", "R0 Espelho do Viral", "ativo", 1,
                                 None, ("dossie",), ("historia",), {}),
        registro.TemplateRoteiro("sobreviva", "R1 Você Sobreviveria?", "ativo", 1,
                                 (55.0, 75.0), ("dossie", "ficha"),
                                 ("gancho",),
                                 {"gancho": ("would_you", "atlas")}),
    ))


def test_catalogo_valido_carrega():
    ids = [template.id for template in registro.CATALOGO]
    assert ids == ["espelho", "sobreviva", "top5", "duelo", "pesadelo"]
    assert registro.ativos() == ["espelho"]
    assert registro.obter("espelho").status == "ativo"
    assert registro.obter("sobreviva").status == "piloto"
    assert registro.obter("espelho").duracao_s is None
    assert registro.obter("sobreviva").duracao_s == (55.0, 75.0)
    assert registro.obter("sobreviva").metrica_extra == "comentarios"
    assert registro.obter("pesadelo").metrica_extra == "shares"
    assert registro.obter("espelho").metrica_extra is None
    compativeis = registro.compativeis("dossie")
    assert compativeis == ["espelho", "sobreviva", "top5", "duelo"]


@pytest.mark.parametrize("mudanca, erro", [
    (lambda dados: dados.append(dict(dados[0])), "duplicado"),
    (lambda dados: dados[0].update(status="sumido"), "status"),
    (lambda dados: dados[0].update(status="piloto"), "ativo"),
    (lambda dados: dados[0].pop("batidas"), "batidas"),
])
def test_catalogo_invalido_falha(tmp_path, mudanca, erro):
    dados = _catalogo_base()
    mudanca(dados)
    caminho = _escrever_catalogo(tmp_path, dados)
    with pytest.raises(ValueError, match=erro):
        registro.carregar(str(caminho))


def test_metrica_extra_invalida_falha(tmp_path):
    dados = _catalogo_base()
    dados[0]["metrica_extra"] = "views"
    caminho = _escrever_catalogo(tmp_path, dados)
    with pytest.raises(ValueError, match="metrica_extra"):
        registro.carregar(str(caminho))


def test_metrica_extra_aceita_null_e_lista_conhecida(tmp_path):
    dados = _catalogo_base()
    dados[0]["metrica_extra"] = "comentarios"
    caminho = _escrever_catalogo(tmp_path, dados)
    assert registro.carregar(str(caminho))[0].metrica_extra == "comentarios"


def test_padrao_e_espelho(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    escolha = registro.escolher(str(tmp_path / "out"), str(pasta), "dossie")
    assert escolha == {"template": "espelho", "versao": 1,
                       "variantes": {}, "origem": "padrao"}
    assert _gravado(pasta) == escolha


def test_roteiro_fixo_ativo(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_FIXO, "espelho")
    pasta = tmp_path / "out" / "ep"
    escolha = registro.escolher(str(tmp_path / "out"), str(pasta), "dossie")
    assert escolha["template"] == "espelho"
    assert escolha["origem"] == "fixo"
    assert _gravado(pasta)["origem"] == "fixo"


def test_roteiro_fixo_piloto_bloqueado_sem_env(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_FIXO, "sobreviva")
    pasta = tmp_path / "out" / "ep"
    with pytest.raises(ValueError, match="não está ativo"):
        registro.escolher(str(tmp_path / "out"), str(pasta), "dossie")
    assert not (pasta / "roteiro_template.json").exists()


def test_roteiro_fixo_piloto_liberado_com_env(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_FIXO, "sobreviva")
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    pasta = tmp_path / "out" / "ep"
    escolha = registro.escolher(str(tmp_path / "out"), str(pasta), "dossie")
    assert escolha["template"] == "sobreviva"
    assert escolha["origem"] == "fixo"
    assert escolha["variantes"]["gancho"] in ("would_you", "atlas")
    assert registro.ativos() == ["espelho"]


def test_rotacao_equilibra_por_turno(tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    _episodio(out_dir, "avulso-2026-12-01-manha", template="espelho")
    _episodio(out_dir, "avulso-2026-12-02-manha", template="espelho")
    monkeypatch.setenv(registro.ENV_ROTACAO, "espelho, sobreviva")
    pasta = out_dir / "avulso-2026-12-03-manha"
    escolha = registro.escolher(str(out_dir), str(pasta), "dossie")
    assert escolha["template"] == "sobreviva"
    assert escolha["origem"] == "rotacao"
    assert _gravado(pasta)["template"] == "sobreviva"


@pytest.mark.parametrize(
    ("rotacao", "esperados"),
    [
        ("pesadelo,top5,espelho", [("top5", "rotacao"), ("espelho", "rotacao")] * 2),
        ("pesadelo,top5", [("top5", "rotacao_unica")]),
        ("pesadelo", [("espelho", "padrao")]),
    ],
)
def test_rotacao_ignora_incompativeis(tmp_path, monkeypatch, rotacao, esperados):
    _limpar_env(monkeypatch)
    monkeypatch.setattr(registro, "CATALOGO", tuple(
        replace(registro.obter(nome), status="ativo")
        for nome in ("pesadelo", "top5", "espelho")
    ))
    monkeypatch.setenv(registro.ENV_ROTACAO, rotacao)
    for dia, (template, origem) in enumerate(esperados, start=1):
        pasta = tmp_path / f"avulso-2026-12-{dia:02d}-manha"
        escolha = registro.escolher(str(tmp_path), str(pasta), "dossie")
        assert (escolha["template"], escolha["origem"]) == (template, origem)


def test_retomada_mantem_a_escolha(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_FIXO, "espelho")
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    (pasta / "roteiro_template.json").write_text(json.dumps({
        "template": "sobreviva", "versao": 1,
        "variantes": {"gancho": "would_you"}, "origem": "fixo",
    }), encoding="utf-8")
    escolha = registro.escolher(str(tmp_path / "out"), str(pasta), "dossie")
    assert escolha["template"] == "sobreviva"
    assert escolha["origem"] == "fixo"
    assert _gravado(pasta)["variantes"] == {"gancho": "would_you"}


def test_compatibilidade_cai_para_o_ativo_compativel(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setattr(registro, "CATALOGO", (
        registro.TemplateRoteiro("espelho", "R0", "ativo", 1, None,
                                 ("dossie",), ("b",), {}),
        registro.TemplateRoteiro("atlas", "R5", "ativo", 1, (60.0, 90.0),
                                 ("atlas",), ("b",), {}),
    ))
    monkeypatch.setenv(registro.ENV_FIXO, "atlas")
    pasta = tmp_path / "out" / "ep"
    escolha = registro.escolher(str(tmp_path / "out"), str(pasta), "dossie")
    assert escolha["template"] == "espelho"
    assert escolha["origem"] == "compatibilidade"
    assert _gravado(pasta)["origem"] == "compatibilidade"


def test_compatibilidade_sem_candidato_falha(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setattr(registro, "CATALOGO", (
        registro.TemplateRoteiro("espelho", "R0", "ativo", 1, None,
                                 ("dossie",), ("b",), {}),
    ))
    with pytest.raises(ValueError, match="compativel"):
        registro.escolher(str(tmp_path / "out"), str(tmp_path / "out" / "ep"),
                          "atlas")


def test_compatibilidade_padrao_aposentado_nao_serve(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setattr(registro, "CATALOGO", (
        registro.TemplateRoteiro("espelho", "R0", "aposentado", 1, None,
                                 ("dossie",), ("b",), {}),
        registro.TemplateRoteiro("atlas", "R5", "ativo", 1, None,
                                 ("atlas",), ("b",), {}),
    ))
    monkeypatch.setenv(registro.ENV_FIXO, "atlas")
    with pytest.raises(ValueError, match="compativel"):
        registro.escolher(str(tmp_path / "out"), str(tmp_path / "out" / "ep"),
                          "dossie")


def test_variantes_deterministicas_pelo_slug(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_FIXO, "sobreviva")
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    slug = "avulso-2026-12-01-manha"
    primeira = registro.escolher(str(tmp_path / "a"), str(tmp_path / "a" / slug),
                                 "dossie", persistir=False)
    segunda = registro.escolher(str(tmp_path / "b"), str(tmp_path / "b" / slug),
                                "dossie", persistir=False)
    assert primeira["variantes"] == segunda["variantes"]
    assert primeira["variantes"]["gancho"] in ("would_you", "atlas")


def test_pipeline_grava_roteiro_template(tmp_path, monkeypatch):
    """Dry-run offline: manifesto e roteiro.json levam a escolha 'espelho'."""
    from pathlib import Path

    from dramamuse import capa, musica, render, tts

    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_TEMPLATES_ROTACAO", raising=False)

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10,
                   estilos=None, estilos_edge=None):
        durs = [6.6] * len(falas)
        sentencas = [{"inicio": i * 6.6, "fim": (i + 1) * 6.6, "palavras": [],
                      "ritmo": ritmo} for i in range(len(falas))]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "dry"}

    def imagem(prompt, destino, dry_run=False, **kwargs):
        Path(destino).write_bytes(b"png")
        return "placeholder"

    def montar(imagens, audio, ass, saida, **kwargs):
        Path(saida).write_bytes(b"short")
        return saida

    def queimar(video_in, capa_jpg, video_out):
        Path(video_out).write_bytes(Path(video_in).read_bytes())
        return video_out

    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(pipeline.minimax, "gerar_imagem", imagem)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)
    monkeypatch.setattr(render, "montar", montar)
    monkeypatch.setattr(capa, "queimar_no_frame0", queimar)

    episodio = pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)
    pasta = Path(episodio["pasta"])
    esperado = {"template": "espelho", "versao": 1, "variantes": {}}
    manifesto = pipeline.ler_manifesto(str(pasta))
    roteiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert manifesto["roteiro_template"] == esperado
    assert roteiro["roteiro_template"] == esperado
    assert json.loads((pasta / "roteiro_template.json").read_text()) == {
        **esperado, "origem": "padrao"}


@pytest.mark.parametrize("video,versao,gancho", [
    ("animado", 1, "atlas"), ("dossie", 2, "atlas"), ("dossie", 1, "invalido"),
])
def test_retomada_recusa_sem_sobrescrever(tmp_path, video, versao, gancho):
    arquivo = tmp_path / "roteiro_template.json"
    original = json.dumps({"template": "sobreviva", "versao": versao,
                           "variantes": {"gancho": gancho}, "origem": "avulso"})
    arquivo.write_text(original)
    with pytest.raises(ValueError):
        registro.escolher(str(tmp_path.parent), str(tmp_path), video)
    assert arquivo.read_text() == original
