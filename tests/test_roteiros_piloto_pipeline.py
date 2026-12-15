"""Pilotos de roteiro no pipeline EN em modo explicito (offline)."""
import json

import pytest

from dramamuse import llm, llm_prompt, pipeline
from dramamuse.contrato import EN_FOLCLORE
from dramamuse.roteiros import registro

ATLAS = {"template": "sobreviva", "versao": 1,
         "variantes": {"gancho": "atlas", "fecho": "ordem"}}


def _limpar_env(monkeypatch):
    for chave in (registro.ENV_FIXO, registro.ENV_ROTACAO, registro.ENV_PILOTO):
        monkeypatch.delenv(chave, raising=False)


def _piloto(monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_FIXO, "sobreviva")
    monkeypatch.setenv(registro.ENV_PILOTO, "1")


def _escolha(pasta):
    return json.loads((pasta / "roteiro_template.json").read_text(encoding="utf-8"))


def _roteiro_avulso():
    fala = ("In Brazil, if you hear a distant whistle, never answer it. "
            + " ".join(["word"] * 40))
    return {
        "titulo": "The Whistler",
        "roteiro_template": dict(ATLAS),
        "cenas": [{"fala": fala,
                   "imagens": [{"descricao": "a"}, {"descricao": "b"}]}
                  for _ in range(6)],
        "metadados": {"titulo_post": "The Whistler"},
    }


class _Fim(Exception):
    pass


def test_avulso_novo_persiste_a_variante_exata(tmp_path, monkeypatch):
    _piloto(monkeypatch)
    out = tmp_path / "out"
    pasta = out / "the-whistler"
    escolha = registro.escolher(str(out), str(pasta), "dossie", exigido=ATLAS)
    assert escolha == {**ATLAS, "origem": "avulso"}
    assert _escolha(pasta) == escolha


def test_retomada_nao_relabela_o_registro(tmp_path, monkeypatch):
    _piloto(monkeypatch)
    out = tmp_path / "out"
    pasta = out / "the-whistler"
    registro.escolher(str(out), str(pasta), "dossie", exigido=ATLAS)
    antes = (pasta / "roteiro_template.json").read_bytes()
    escolha = registro.escolher(str(out), str(pasta), "dossie", exigido=ATLAS)
    assert escolha == {**ATLAS, "origem": "avulso"}
    assert (pasta / "roteiro_template.json").read_bytes() == antes


@pytest.mark.parametrize(("conflito", "erro"), [
    ({"template": "sobreviva", "versao": 1,
      "variantes": {"gancho": "would_you", "fecho": "ordem"}}, "conflit"),
    ({"template": "sobreviva", "versao": 2, "variantes": ATLAS["variantes"]},
     "versao"),
    ({"template": "top5", "versao": 1, "variantes": {}}, "conflit"),
])
def test_retomada_recusa_conflito_com_o_avulso(
        tmp_path, monkeypatch, conflito, erro):
    _piloto(monkeypatch)
    out = tmp_path / "out"
    pasta = out / "the-whistler"
    registro.escolher(str(out), str(pasta), "dossie", exigido=ATLAS)
    with pytest.raises(ValueError, match=erro):
        registro.escolher(str(out), str(pasta), "dossie", exigido=conflito)


@pytest.mark.parametrize(("dados", "erro"), [
    ({"template": "sobreviva", "versao": 2,
      "variantes": {"gancho": "atlas"}}, "versao"),
    ({"template": "sobreviva", "versao": 1,
      "variantes": {"gancho": "neon"}}, "invalida"),
    ({"template": "sobreviva", "versao": 1,
      "variantes": {"ritmo": "rapido"}}, "nao existe"),
])
def test_avulso_invalido_recusa(dados, erro):
    with pytest.raises(ValueError, match=erro):
        registro.validar_escolha(dados, contexto="roteiro avulso")


def test_r5_sobreviva_gancho_atlas_e_aceito():
    canonica = registro.validar_escolha(
        {"template": "sobreviva", "versao": 1,
         "variantes": {"gancho": "atlas"}})
    assert canonica["variantes"] == {"gancho": "atlas"}
    formato = registro.formato_para_prompt(canonica)
    assert formato["template"] == "sobreviva"
    assert formato["duracao_s"] == (55.0, 75.0)


def test_novo_episodio_avulso_grava_registro_e_roteiro(tmp_path, monkeypatch):
    _piloto(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(pipeline.musica, "escolher", lambda *a, **k: None)

    def parar(*a, **k):
        raise _Fim

    monkeypatch.setattr(pipeline, "_insumos_roteiro", parar)
    pasta = tmp_path / "out" / "the-whistler"
    with pytest.raises(_Fim):
        pipeline._gerar_episodio_corpo(
            str(pasta), "the-whistler", dry_run=True, ct=EN_FOLCLORE,
            roteiro_avulso=_roteiro_avulso())

    assert _escolha(pasta) == {**ATLAS, "origem": "avulso"}
    roteiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["roteiro_template"] == ATLAS
    assert roteiro["roteiro_template"]["variantes"]["gancho"] == "atlas"


def test_dry_run_piloto_sem_avulso_falha_antes_do_llm(tmp_path, monkeypatch):
    from unittest.mock import Mock

    _piloto(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    gerar = Mock()
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro", gerar)
    with pytest.raises(ValueError, match="roteiro avulso"):
        pipeline.rodar_tema("the-whistler", str(tmp_path / "out"), dry_run=True)
    gerar.assert_not_called()


def test_geracao_nova_passa_batidas_e_variantes_ao_llm(tmp_path, monkeypatch):
    _piloto(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    chamadas = []

    def capturar(tema, **kwargs):
        chamadas.append(kwargs)
        raise _Fim

    monkeypatch.setattr(pipeline.llm, "gerar_roteiro", capturar)
    monkeypatch.setattr(pipeline.custo, "preflight", lambda *a, **k: None)
    with pytest.raises(_Fim):
        pipeline.rodar_tema("the-whistler", str(tmp_path / "out"))
    assert chamadas[0]["roteiro_template"]["template"] == "sobreviva"
    assert chamadas[0]["roteiro_template"]["versao"] == 1


def test_prompt_do_formato_traz_batidas_variantes_e_duracao(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    formato = registro.formato_para_prompt(ATLAS)
    prompt = llm_prompt._prompt_usuario_en("El Silbon", EN_FOLCLORE, formato=formato)
    assert "sobreviva" in prompt
    assert "gancho=atlas" in prompt
    assert "Would you survive this?" in prompt
    assert "55-75s" in prompt
    assert "replacing the generic duration" in prompt
    alvo = registro.alvo_palavras(formato)
    assert f"{alvo[0]}-{alvo[1]} words" in prompt


def test_llm_dry_run_exige_avulso_no_piloto(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    with pytest.raises(ValueError, match="roteiro avulso"):
        llm.gerar_roteiro("tema", dry_run=True, roteiro_template=ATLAS)


def test_duracao_do_formato_reprova_roteiro_fora_da_faixa():
    formato = registro.formato_para_prompt(ATLAS)
    dentro = {"cenas": [{"fala": " ".join(["word"] * 165)}]}
    fora = {"cenas": [{"fala": " ".join(["word"] * 200)}]}
    assert pipeline.problemas_duracao_formato(dentro, formato) == []
    problemas = pipeline.problemas_duracao_formato(fora, formato)
    assert problemas and problemas[0].startswith("duracao_formato:")


def test_espelho_explicito_preserva_prompt_padrao(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(llm, "_config_llm", lambda: SimpleNamespace(chave="stub"))
    prompts = []

    def capturar(mensagens):
        prompts.append(mensagens)
        raise _Fim

    monkeypatch.setattr(llm, "completar", capturar)
    for escolha in (None, {"template": "espelho", "versao": 1, "variantes": {}}):
        with pytest.raises(_Fim):
            llm.gerar_roteiro("tema", roteiro_template=escolha)
    assert prompts[0] == prompts[1]
