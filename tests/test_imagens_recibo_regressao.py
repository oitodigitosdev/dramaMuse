"""Regressao offline (sem rede/render) do recibo de imagem do T1.

Tres cenarios que a revisao separou: recibo persistido mas divergente do byte,
arquivo sem recibo no fluxo `--reaproveitar` e recibo divergente durante a
geracao do lote. Todo o teste e de disco/JSON; nada chama API paga.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from dramamuse import imagens_episodio, recuperacao as rec
from dramamuse.contrato import PERFIS


def _png(dest: Path, cor=(10, 20, 30)) -> None:
    Image.new("RGB", (8, 8), cor).save(dest, format="PNG")


def _produtor(pasta: Path, cenas: int, **kw) -> imagens_episodio.ProdutorImagens:
    roteiro = {"cenas": [{"fala": "noite", "prompt_imagem": "a door"}
                         for _ in range(cenas)]}
    opcoes = dict(dry_run=True, reaproveitar=False, roteiro_avulso=None,
                  avulso=False, custo_runware=None, imagens_compativeis=True)
    opcoes.update(kw)
    return imagens_episodio.ProdutorImagens(
        str(pasta), roteiro, PERFIS["pt_40s"], **opcoes)


def test_recibo_divergente_zera_origem_no_resultado(tmp_path):
    """Receipt divergente nao pode herdar saida da etapa nem manifesto."""
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "minimax")
    _png(tmp_path / "cena-01.png", cor=(200, 1, 1))
    produtor = _produtor(tmp_path, 1, origens_antigas=["runware"])

    com_saida = produtor.resultado(
        {"imagens": ["cena-01.png"], "origens": ["cartela"]})
    so_manifesto = produtor.resultado(None)

    assert com_saida["origens"] == ["desconhecida"]
    assert so_manifesto["origens"] == ["desconhecida"]


def test_reaproveitar_reusa_sem_recibo_sem_manifesto(tmp_path, monkeypatch):
    """Perfil sem tomadas: arquivo sem recibo e sem manifesto e reusado, origem None."""
    _png(tmp_path / "cena-01.png")

    def proibido(*a, **k):
        raise AssertionError("nao deveria gerar imagem")

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", proibido)
    produtor = _produtor(tmp_path, 1, reaproveitar=True)

    assert produtor.gerar_lote() == {"imagens": ["cena-01.png"],
                                     "origens": ["desconhecida"]}


def test_recibo_divergente_regera_no_gerar_lote(tmp_path, monkeypatch):
    """Recibo divergente nao herda manifesto: a imagem e regerada."""
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "minimax")
    _png(tmp_path / "cena-01.png", cor=(200, 1, 1))
    geradas: list[str] = []

    def gerar(prompt, destino, dry_run=False, **kwargs):
        geradas.append(destino)
        _png(Path(destino), cor=(1, 200, 1))
        return "runware"

    monkeypatch.setattr(imagens_episodio.minimax, "gerar_imagem", gerar)
    produtor = _produtor(tmp_path, 1, reaproveitar=True,
                         origens_antigas=["minimax"])

    lote = produtor.gerar_lote()

    assert geradas == [str(tmp_path / "cena-01.png")]
    assert lote["origens"] == ["runware"]
    assert rec.origem_imagem(str(tmp_path), "cena-01.png") == "runware"


def test_recibo_invalido_nao_herda_saida_nem_manifesto(tmp_path):
    """Recibo presente e malformado nao e 'sem recibo': origem desconhecida."""
    _png(tmp_path / "cena-01.png")
    estado = rec.carregar(str(tmp_path))
    estado["imagens_parciais"] = {"cena-01.png": "lixo"}
    rec.salvar(str(tmp_path), estado)
    produtor = _produtor(tmp_path, 1, origens_antigas=["runware"])

    saida = produtor.resultado(
        {"imagens": ["cena-01.png"], "origens": ["cartela"]})

    assert saida["origens"] == ["desconhecida"]


def test_erro_de_leitura_do_hash_nao_herda_saida_nem_manifesto(
        tmp_path, monkeypatch):
    """Falha de leitura do arquivo tambem corta os fallbacks antigos."""
    _png(tmp_path / "cena-01.png")
    rec.registrar_imagem(str(tmp_path), "cena-01.png", "minimax")
    monkeypatch.setattr(imagens_episodio, "_sha256_arquivo", lambda p: None)
    produtor = _produtor(tmp_path, 1, origens_antigas=["runware"])

    saida = produtor.resultado(
        {"imagens": ["cena-01.png"], "origens": ["cartela"]})

    assert saida["origens"] == ["desconhecida"]


def test_sem_recibo_preserva_origem_do_manifesto_legado(tmp_path):
    """Caso legado (sentinela absente) mantem a origem ja registrada."""
    _png(tmp_path / "cena-01.png")
    produtor = _produtor(tmp_path, 1, origens_antigas=["minimax"])

    assert produtor.resultado(None)["origens"] == ["minimax"]
