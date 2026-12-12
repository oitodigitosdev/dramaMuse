"""Regressao offline do registro/preparo de imagens do T1.

Cobre a proveniencia na retomada: a origem sai do recibo (hash do arquivo) ou
do manifesto que ja registrava aquela imagem, nunca de um palpite. Quando o
arquivo muda ou o recibo some, a imagem e regerada.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from dramamuse import imagens_episodio, recuperacao as rec
from dramamuse.contrato import PERFIS


def _png(dest: Path, cor=(10, 20, 30)) -> None:
    Image.new("RGB", (8, 8), cor).save(dest, format="PNG")


def _produtor(pasta: Path, cenas: int = 2, **kw) -> imagens_episodio.ProdutorImagens:
    roteiro = {"cenas": [{"fala": "noite", "prompt_imagem": "a door"}
                         for _ in range(cenas)]}
    opcoes = dict(dry_run=True, reaproveitar=False, roteiro_avulso=None,
                  avulso=False, custo_runware=None, imagens_compativeis=True)
    opcoes.update(kw)
    return imagens_episodio.ProdutorImagens(
        str(pasta), roteiro, PERFIS["pt_40s"], **opcoes)


def test_resultado_recupera_origem_do_recibo_na_retomada(tmp_path):
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "runware")
    produtor = _produtor(tmp_path, cenas=1)

    saida = produtor.resultado({"imagens": ["cena-01.png"], "origens": []})

    assert saida["imagens"] == [str(tmp_path / "cena-01.png")]
    assert saida["origens"] == ["runware"]


def test_resultado_nao_inventa_origem_sem_recibo_nem_manifesto(tmp_path):
    _png(tmp_path / "cena-01.png")
    produtor = _produtor(tmp_path, cenas=1)

    saida = produtor.resultado({"imagens": ["cena-01.png"], "origens": []})

    # Sem fonte demonstrável o manifesto recebe a string, não None: o
    # verificador não pode adivinhar MiniMax pelo tamanho do PNG.
    assert saida["origens"] == ["desconhecida"]


def test_resultado_usa_manifesto_na_retomada_quando_nao_ha_saida(tmp_path):
    for i in (1, 2):
        _png(tmp_path / f"cena-{i:02d}.png")
    produtor = _produtor(tmp_path, cenas=2, origens_antigas=["minimax", "cartela"])

    saida = produtor.resultado(None)

    assert saida["origens"] == ["minimax", "cartela"]


def test_reuso_em_retomada_nao_regera_nem_perde_origem(tmp_path, monkeypatch):
    for i in (1, 2):
        _png(tmp_path / f"cena-{i:02d}.png")
        rec.registrar_imagem(str(tmp_path), f"cena-{i:02d}.png", "placeholder")

    def proibido(*a, **k):
        raise AssertionError("imagem paga nao deveria ser gerada de novo")

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", proibido)
    produtor = _produtor(tmp_path, cenas=2)

    lote = produtor.gerar_lote()

    assert lote == {"imagens": ["cena-01.png", "cena-02.png"],
                    "origens": ["placeholder", "placeholder"]}


def test_reaproveitar_le_origem_do_manifesto_sem_sidecar(tmp_path, monkeypatch):
    for i in (1, 2):
        _png(tmp_path / f"cena-{i:02d}.png")

    def proibido(*a, **k):
        raise AssertionError("--reaproveitar nao podia pagar imagem")

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", proibido)
    produtor = _produtor(tmp_path, cenas=2, reaproveitar=True,
                         origens_antigas=["runware", "minimax"])

    lote = produtor.gerar_lote()

    assert lote["origens"] == ["runware", "minimax"]


def test_png_alterado_nao_herda_origem_antiga(tmp_path, monkeypatch):
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "minimax")
    _png(tmp_path / "cena-01.png", cor=(200, 1, 1))  # conteudo trocado

    def gerar(prompt, destino, dry_run=False, **kwargs):
        _png(Path(destino))
        return "runware"

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", gerar)
    produtor = _produtor(tmp_path, cenas=1,
                         origens_antigas=["minimax"])

    lote = produtor.gerar_lote()

    assert lote["origens"] == ["runware"]
    assert rec.origem_imagem(str(tmp_path), "cena-01.png") == "runware"


# -- recibo divergente x ausente --------------------------------------------

def test_resultado_recibo_divergente_nao_herda_saida_nem_manifesto(tmp_path):
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "minimax")
    _png(tmp_path / "cena-01.png", cor=(200, 1, 1))  # byte diferente do pago
    produtor = _produtor(tmp_path, cenas=1, origens_antigas=["runware"])

    saida = produtor.resultado(
        {"imagens": ["cena-01.png"], "origens": ["cartela"]})

    # Origem explicitamente desconhecida: nem saida nem manifesto antigos.
    assert saida["origens"] == ["desconhecida"]


def test_reaproveitar_reusa_arquivo_sem_recibo_e_sem_manifesto(tmp_path, monkeypatch):
    _png(tmp_path / "cena-01.png")

    def proibido(*a, **k):
        raise AssertionError("arquivo existente sem recibo nao podia ser pago de novo")

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", proibido)
    produtor = _produtor(tmp_path, cenas=1, reaproveitar=True)

    lote = produtor.gerar_lote()

    assert lote == {"imagens": ["cena-01.png"], "origens": ["desconhecida"]}


def test_gerar_lote_recibo_divergente_regera_e_nao_herda_manifesto(tmp_path, monkeypatch):
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "minimax")
    _png(tmp_path / "cena-01.png", cor=(200, 1, 1))
    geradas = []

    def gerar(prompt, destino, dry_run=False, **kwargs):
        geradas.append(destino)
        _png(Path(destino), cor=(1, 200, 1))
        return "runware"

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", gerar)
    produtor = _produtor(tmp_path, cenas=1, reaproveitar=True,
                         origens_antigas=["minimax"])

    lote = produtor.gerar_lote()

    assert len(geradas) == 1
    assert lote["origens"] == ["runware"]
    assert rec.origem_imagem(str(tmp_path), "cena-01.png") == "runware"


def test_resultado_le_checkpoint_uma_vez_por_chamada(tmp_path, monkeypatch):
    for i in (1, 2, 3):
        _png(tmp_path / f"cena-{i:02d}.png")
    produtor = _produtor(tmp_path, cenas=3)
    chamadas = []
    original = rec.carregar

    def carregar_contando(pasta):
        chamadas.append(pasta)
        return original(pasta)

    monkeypatch.setattr(rec, "carregar", carregar_contando)

    produtor.resultado(None)

    assert len(chamadas) == 1


def test_prova_png_720x1280_sem_recibo_nao_passa_por_pixels(tmp_path):
    """A string `desconhecida` fecha o furo do PASS por tamanho de imagem."""
    from dramamuse import verificar

    png = tmp_path / "cena-01.png"
    Image.new("RGB", (720, 1280), (10, 20, 30)).save(png, format="PNG")
    produtor = _produtor(tmp_path, cenas=1)

    saida = produtor.resultado({"imagens": ["cena-01.png"], "origens": []})

    assert saida["origens"] == ["desconhecida"]
    # Prova do bug: sem manifesto, 720x1280 vira MiniMax e passa.
    assert verificar._checar_imagens([str(png)], {"imagens": [None]}).ok
    # Com a saida real do produtor, a mesma imagem reprova.
    checagem = verificar._checar_imagens(
        [str(png)], {"imagens": saida["origens"]})
    assert not checagem.ok
    assert "desconhecida" in checagem.valor


# -- fluxo real (pipeline._gerar_episodio) offline ---------------------------

def _roteiro_json(palavras: int = 22) -> dict:
    return {"titulo": "t", "metadados": {"titulo_post": "O porteiro abriu a caixa"},
            "cenas": [{"fala": " ".join(["noite"] * palavras),
                       "prompt_imagem": "a 40-year-old man"}] * 6}


def _tts_falso():
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10,
                   estilos=None, estilos_edge=None):
        durs = [len(f.split()) / 3.25 * 1.10 / (1 + ritmo / 100) for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo}
                     for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge"}
    return sintetizar


def _preparar_fluxo(monkeypatch, tmp_path):
    from dramamuse import llm, minimax, musica, pipeline, render, tts

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: _roteiro_json())
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso())
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)
    chamadas = []

    def imagem(prompt, destino, dry_run=False, **kwargs):
        chamadas.append(destino)
        _png(Path(destino))
        return "placeholder"

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)

    def montar(imagens, audio, ass, saida, **kwargs):
        Path(saida).write_bytes(b"short")
        return saida

    monkeypatch.setattr(render, "montar", montar)
    return chamadas, pipeline


def test_fluxo_retomada_concluida_preserva_origem_no_manifesto(tmp_path, monkeypatch):
    chamadas, pipeline = _preparar_fluxo(monkeypatch, tmp_path)
    ct = PERFIS["pt_40s"]
    pipeline._gerar_episodio(str(tmp_path), "tema", dry_run=True, ct=ct)
    assert len(chamadas) == 6

    # Checkpoint antigo: etapa concluida, mas a saida perdeu as origens.
    estado = rec.carregar(str(tmp_path))
    estado["saidas"]["imagens"] = {"imagens": estado["saidas"]["imagens"]["imagens"]}
    estado["concluidas"] = [c for c in estado["concluidas"]
                            if c not in ("legendas", "render")]
    estado["saidas"].pop("legendas", None)
    estado["saidas"].pop("render", None)
    rec.salvar(str(tmp_path), estado)
    (tmp_path / "manifesto.json").write_text(
        json.dumps({"perfil": "pt_40s", "imagens": []}), encoding="utf-8")

    pipeline._gerar_episodio(str(tmp_path), "tema", dry_run=True, ct=ct)

    assert len(chamadas) == 6  # nada repago na retomada
    manifesto = pipeline.ler_manifesto(str(tmp_path))
    assert manifesto["imagens"] == ["placeholder"] * 6


def test_fluxo_retomada_no_meio_das_imagens_nao_repaga(tmp_path, monkeypatch):
    chamadas, pipeline = _preparar_fluxo(monkeypatch, tmp_path)
    ct = PERFIS["pt_40s"]
    pipeline._gerar_episodio(str(tmp_path), "tema", dry_run=True, ct=ct)
    assert len(chamadas) == 6

    # Queda depois dos recibos: a etapa "imagens" nao foi marcada.
    estado = rec.carregar(str(tmp_path))
    estado["concluidas"] = [c for c in estado["concluidas"]
                            if c not in ("imagens", "legendas", "render")]
    estado["saidas"].pop("imagens", None)
    estado["saidas"].pop("legendas", None)
    estado["saidas"].pop("render", None)
    rec.salvar(str(tmp_path), estado)
    (tmp_path / "manifesto.json").unlink()

    pipeline._gerar_episodio(str(tmp_path), "tema", dry_run=True, ct=ct)

    assert len(chamadas) == 6  # reaproveitou os 6 recibos, sem pagar de novo
    manifesto = pipeline.ler_manifesto(str(tmp_path))
    assert manifesto["imagens"] == ["placeholder"] * 6
