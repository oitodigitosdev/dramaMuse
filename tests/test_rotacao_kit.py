import json
from pathlib import Path

import pytest

from dramamuse import pipeline, verificar
from dramamuse.templates import direcao
from dramamuse.roteiros import registro


@pytest.mark.parametrize("video,renderer,quantidade", [
    ("atlas", "remotion_t4", 7), ("ficha", "remotion_t3", 5), ("roleta", "remotion_t5", 6),
])
def test_composicao_confere_texto_tempo_e_escolha(video, renderer, quantidade):
    escolha = {"template": "sobreviva", "versao": 1, "variantes":
               registro.variantes_obrigatorias(registro.obter("sobreviva"), video)}
    roteiro = {"roteiro_template": escolha, "cenas": [{"fala": "You're safe. Look back!"}]}
    manifesto = {"renderer": renderer, "template": video, "roteiro_template": escolha,
                 "trilha": "bgm.mp3", "metricas": {"cenas": quantidade, "duracao_s": 62,
                                                   "renderizado": True}}
    eventos = [(0, 1, "YOU'RE SAFE"), (1, 61.9, "look back")]

    def conferir(m=manifesto, e=eventos):
        return verificar._conferir_composicao(m, roteiro, 62, e).ok

    assert conferir()
    assert not conferir(dict(manifesto, so_props=True))
    assert not conferir(dict(manifesto, template="dossie"))
    assert not conferir(dict(manifesto, roteiro_template={}))
    assert not conferir(dict(manifesto, metricas={}))
    assert not conferir(e=[(0, 61.9, "You're safe")])
    assert not conferir(e=[(0, 61.9, "You're safe. Look ahead")])
    assert not conferir(e=[(0, 2, "You're safe"), (1, 61.9, "look back")])
    assert not conferir(e=[(0, 35, "You're safe look back")])


@pytest.mark.parametrize("video,fonte", [("atlas", "r5"), ("ficha", "r1"), ("roleta", "r1")])
def test_exemplos_cabem_na_composicao_sem_alterar_narracao(tmp_path, video, fonte):
    from importlib.util import module_from_spec, spec_from_file_location
    raiz = Path(__file__).resolve().parents[1]
    spec = spec_from_file_location("piloto_roteiros", raiz / "scripts/piloto_roteiros.py")
    piloto = module_from_spec(spec)
    spec.loader.exec_module(piloto)
    original = json.loads(next((raiz / "piloto/roteiros").glob(fonte + "*.json")).read_text())
    dados = piloto.montar_roteiro_json(original)
    assert not pipeline.problemas_composicao(dados, video)
    formato = registro.formato_para_prompt(dados["roteiro_template"], video)
    assert not pipeline.problemas_duracao_formato(dados, formato)
    if video == "roleta":
        from dramamuse.templates import animado
        plano = animado.montar_minimo(dados, dry_run=True, roleta=True)
        falas = plano["cenas"]
        assert plano["roleta"]["pergunta"] == falas[0]["fala"]
    else:
        falas = direcao.montar(video, dados, tmp_path, True)["falas"]
    assert " ".join(c["fala"] for c in falas).split() == " ".join(
        c["fala"] for c in dados["cenas"]).split()


def test_modelar_gera_historia_original_quando_rotacao_pede_atlas(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from dramamuse import cli

    gerar = Mock()
    monkeypatch.setattr(pipeline, "rodar_tema", gerar)
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIRO", raising=False)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "atlas,animado")
    monkeypatch.setenv("DRAMAMUSE_ROTEIROS_ROTACAO", "top5,sobreviva")
    args = SimpleNamespace(tema="avulso-2026-12-14-noite", out=str(tmp_path), voz=None,
                           musica=None, dry_run=False, reaproveitar=False, teto_usd=0.4,
                           referencia=None)
    cli._modelar(args)
    gerar.assert_called_once_with(args.tema, args.out, voz=None, bgm=None, dry_run=False,
                                  reaproveitar=False, teto_usd=0.4)
    assert not list(tmp_path.iterdir())
    args.referencia = "viral"
    with pytest.raises(SystemExit, match="espelho"):
        cli._modelar(args)
    assert gerar.call_count == 1


def test_avulso_ativo_identifica_roteiro_sem_variavel_fixa(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_ROTEIRO", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIROS_ROTACAO", raising=False)
    dados = dict(template="sobreviva", versao=1, variantes=dict(gancho="atlas", fecho="ordem"))
    assert registro.escolher(str(tmp_path), str(tmp_path / "r5"), "atlas",
                             exigido=dados) == dict(dados, origem="avulso")


@pytest.mark.parametrize("cenas", [None, [None] * 6, [{"fala": 1}] * 7, [{"fala": " "}] * 8])
def test_composicao_recusa_falas_invalidas_antes_da_voz(cenas):
    assert pipeline.problemas_composicao({"cenas": cenas}, "ficha")


@pytest.mark.parametrize("alteracao", [
    {"renderer": "remotion_t4"}, {"template": "atlas"}, {"so_props": True},
    {"metricas": {}}, {"mp4": None},
])
def test_render_real_incompleto_nao_grava_post(monkeypatch, tmp_path, alteracao):
    from dramamuse.templates import ilustrado

    resultado = dict(template="ficha", renderer="remotion_t3", mp4="short.mp4",
                     metricas={"renderizado": True})
    resultado.update(alteracao)
    monkeypatch.setattr(ilustrado, "renderizar_ilustrado", lambda *a, **kw: resultado)
    with pytest.raises(ValueError, match="vídeo final|template escolhido"):
        pipeline._render_animado(str(tmp_path), {}, template="ficha", trilha=None,
                                 ct=None, dry_run=False)
    assert not list(tmp_path.iterdir())


def test_espelho_animado_confere_recortes_em_vez_de_png_por_fala():
    metricas = dict(assets=4, imagens_geradas=2, imagens_reusadas=1,
                    imagens_reutilizadas=1, renderizado=True)
    manifesto = dict(template="animado", metricas=metricas)
    assert verificar._checar_recortes_modelado(manifesto).ok
    assert not verificar._checar_recortes_modelado(dict(manifesto, so_props=True)).ok
    assert not verificar._checar_recortes_modelado({}).ok
    for valor in (0, -1, True, "1"):
        metricas["imagens_reusadas"] = valor
        assert not verificar._checar_recortes_modelado(manifesto).ok
