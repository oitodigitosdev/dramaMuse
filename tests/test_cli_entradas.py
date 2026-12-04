"""Entradas da CLI: teto, reaproveitar e modelado avulso na fronteira.

Regressao (2026-11-20): --teto-usd era ignorado no lote padrao, --reaproveitar
nao chegava ao pipeline pelos ramos --tema/--avulso/--modelar e o Markdown
modelado entrava sem a transcricao do viral.
"""
import json
import sys

import pytest

from conftest import CRED_PADRAO
from dramamuse import cli, custo, llm, minimax, pipeline, tts

FALA_VIRAL = "In the Philippines, if you hear ticking, never open the door."


def _cli(monkeypatch, argv):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", *argv])
    cli.main()


def _escrever_md(tmp_path, nome, dados):
    caminho = tmp_path / nome
    caminho.write_text("```json\n" + json.dumps(dados) + "\n```", encoding="utf-8")
    return caminho


def _referencia(raiz, identificador, falas):
    pasta = raiz / "referencias" / identificador
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text(json.dumps({"id": identificador}),
                                     encoding="utf-8")
    (pasta / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (pasta / "frases.json").write_text(json.dumps(falas), encoding="utf-8")
    (pasta / "storyboard.json").write_text("{}", encoding="utf-8")
    return pasta


def _modelado(falas, referencia_id="viral-1"):
    return {
        "modo": "modelado",
        "referencia": {"id": referencia_id, "url": "https://example.invalid/1",
                       "autor": "autor", "views": 10},
        "titulo": "The Ticking Door",
        "gancho_tela": {"texto": "NEVER OPEN THE TICKING DOOR",
                        "imagem_frame0": "a ticking wooden door"},
        "cenas": [{"fala": fala, "estilo_voz": "hushed",
                   "imagens": [{"ancora": 0.0, "descricao": "a red door"}]}
                  for fala in falas],
    }


def test_teto_usd_zero_no_lote_padrao_recusa_antes_de_llm_e_imagem(
        tmp_path, monkeypatch):
    """Sem repasse, o lote padrao gerava sem teto (o decorador via None)."""
    chamadas = {"llm": 0, "imagem": 0}
    monkeypatch.setattr(custo, "preflight", lambda *a, **k: None)
    monkeypatch.setattr(llm, "_config_llm", lambda: llm.ConfigLLM(
        llm.GEMINI_BASE, llm.GEMINI_MODEL, "fixture", "high", 32000, "gemini"))

    def llm_nao_deveria(*a, **k):
        chamadas["llm"] += 1
        raise AssertionError("o teto tem de recusar antes do roteiro")

    def imagem_nao_deveria(*a, **k):
        chamadas["imagem"] += 1
        raise AssertionError("o teto tem de recusar antes da imagem")

    monkeypatch.setattr(llm, "completar", llm_nao_deveria)
    monkeypatch.setattr(minimax, "gerar_imagem", imagem_nao_deveria)

    with pytest.raises(SystemExit) as erro:
        _cli(monkeypatch, ["--out", str(tmp_path / "out"), "--teto-usd", "0"])

    assert "excede --teto-usd" in str(erro.value)
    assert chamadas == {"llm": 0, "imagem": 0}


@pytest.mark.parametrize("entrada", ["--tema", "--avulso"])
def test_reaproveitar_pela_cli_recusa_antes_de_llm_e_tts(
        tmp_path, monkeypatch, entrada):
    """O ramo --tema (e --avulso) descartava a flag; a recusa do perfil vale la."""
    monkeypatch.setattr(custo, "preflight", lambda *a, **k: None)
    monkeypatch.setattr(llm, "_config_llm", lambda: llm.ConfigLLM(
        llm.GEMINI_BASE, llm.GEMINI_MODEL, "fixture", "high", 32000, "gemini"))
    monkeypatch.setattr(llm, "completar",
                        lambda *a, **k: pytest.fail("nao deve chamar o LLM"))
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: pytest.fail("nao deve chamar o TTS"))

    argv = ["--out", str(tmp_path / "out"), "--reaproveitar"]
    if entrada == "--tema":
        argv += ["--tema", "A ferry at midnight"]
    else:
        roteiro = {"titulo": "A casa", "metadados": {"titulo_post": "A casa"},
                   "cenas": [{"fala": "A door opened.",
                              "imagens": [{"descricao": "a door"},
                                          {"descricao": "a room"}]}]}
        argv += ["--avulso", str(_escrever_md(tmp_path, "ep01.md", roteiro))]

    with pytest.raises(RuntimeError,
                       match="reaproveitar ainda nao existe para o perfil en_folclore"):
        _cli(monkeypatch, argv)


def test_avulso_modelado_sem_referencia_recusa(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: pytest.fail("nao deveria gerar"))
    dados = _modelado([FALA_VIRAL])
    dados.pop("referencia")
    caminho = _escrever_md(tmp_path, "sem-referencia.md", dados)

    with pytest.raises(ValueError, match="sem referencia com id"):
        _cli(monkeypatch, ["--avulso", str(caminho), "--dry-run"])


def test_avulso_modelado_com_referencia_inexistente_recusa(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path / "dados"))
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: pytest.fail("nao deveria gerar"))
    caminho = _escrever_md(tmp_path, "referencia-sumida.md", _modelado([FALA_VIRAL]))

    with pytest.raises(ValueError, match="referencia viral-1 nao encontrada"):
        _cli(monkeypatch, ["--avulso", str(caminho), "--dry-run"])


def test_musica_ausente_pela_cli_recusa_antes_do_tts(tmp_path, monkeypatch):
    """Sidecar valido com o MP3 apagado: recusa antes de narrar."""
    faixa = tmp_path / "trilha-sumida.mp3"
    (tmp_path / "trilha-sumida.credito.txt").write_text(
        "Trilha — " + CRED_PADRAO, encoding="utf-8")
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: pytest.fail("nao deve chamar o TTS"))
    roteiro = {"titulo": "The mile", "metadados": {"titulo_post": "The mile"},
               "cenas": [{"fala": "A door opened in the hallway.",
                          "imagens": [{"descricao": "a door"},
                                      {"descricao": "a room"}]}
                         for _ in range(6)]}
    caminho = _escrever_md(tmp_path, "musica-ausente.md", roteiro)

    with pytest.raises(RuntimeError,
                       match="trilha trilha-sumida.mp3: arquivo ausente"):
        _cli(monkeypatch, ["--avulso", str(caminho), "--out",
                           str(tmp_path / "out"), "--dry-run",
                           "--musica", str(faixa)])


def test_avulso_modelado_com_fala_divergente_recusa(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _referencia(raiz, "viral-1", [{"inicio_s": 0.0, "fim_s": 5.0,
                                   "texto": FALA_VIRAL}])
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: pytest.fail("nao deveria gerar"))
    dados = _modelado(["A fala inventada que nunca existiu no viral."])
    caminho = _escrever_md(tmp_path, "fala-inventada.md", dados)

    with pytest.raises(ValueError, match="nao preserva a transcricao literal"):
        _cli(monkeypatch, ["--avulso", str(caminho), "--dry-run"])
