"""Custo Runware dos assets do T1: persistencia obrigatoria e sem fallback pago.

Testes offline e pequenos: nenhuma chamada de rede, node ou API. Cobrem o
achado do checkpoint de custo: falhar ao gravar vira `Permanente` (nao fallback),
borda escura paga a repeticao e download ja cobrado nao duplica na retomada.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from dramamuse import minimax, recuperacao, remotion_m4
from dramamuse.pipeline import escolher_render_short
from test_remotion_m4 import _imagem_sujeito, _plano_valido


def _custo_inicial() -> dict:
    return {
        "teto_usd": 1.0,
        "real_usd": 0.0,
        "estimado_usd": 0.0,
        "maior_custo_usd": 0.0,
        "imagens": {},
    }


def _cobrar(destino: Path, custo: dict | None) -> None:
    """Simula uma requisicao Runware ja cobrada e o arquivo gravado."""
    assert custo is not None
    custo["real_usd"] += 0.01
    por_imagem = custo["imagens"].setdefault(
        Path(destino).name, {"real_usd": 0.0, "estimado_usd": 0.0})
    por_imagem["real_usd"] += 0.01


def _sem_minimax(monkeypatch) -> None:
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave-fixture",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    # O recorte aqui e local: estes testes medem o custo dos assets gerados.
    monkeypatch.setenv("DRAMAMUSE_RECORTE_FUNDO", "local")
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("MiniMax proibido")),
    )


def test_persistir_custo_cria_checkpoint_ausente_quando_ha_custo(tmp_path):
    pasta = tmp_path / "episodio"
    custo = _custo_inicial()
    custo["real_usd"] = 0.01
    custo["imagens"]["recorte-x.png"] = {"real_usd": 0.01, "estimado_usd": 0.0}

    remotion_m4._persistir_custo_runware(pasta, custo)

    assert Path(recuperacao.caminho(str(pasta))).is_file()
    estado = recuperacao.carregar(str(pasta))
    assert estado["custo_runware"] == custo


def test_erro_ao_persistir_custo_vira_permanente_e_nao_cai_no_ffmpeg(
    tmp_path, monkeypatch,
):
    def salvar_quebrado(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr(recuperacao, "salvar", salvar_quebrado)
    with pytest.raises(recuperacao.Permanente, match="persistir custo Runware"):
        remotion_m4._persistir_custo_runware(tmp_path / "episodio", _custo_inicial())

    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)
    with pytest.raises(recuperacao.Permanente):
        escolher_render_short(
            dry_run=False,
            tentar_remotion=lambda: (_ for _ in ()).throw(
                recuperacao.Permanente("checkpoint ilegivel")),
            tentar_ffmpeg=lambda: pytest.fail("Permanente nao pode cair no ffmpeg"),
        )


def test_borda_escura_paga_repeticao_e_persiste_custo(tmp_path, monkeypatch):
    plano = _plano_valido()
    alvo = plano["recortes"][0]["id"]
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    recuperacao.salvar(str(pasta), recuperacao.novo())
    custo = _custo_inicial()
    chamadas: dict[str, int] = {}

    def fake_gerar(prompt, destino, aspect, custo=None):
        nome = Path(destino).name
        chamadas[nome] = chamadas.get(nome, 0) + 1
        _cobrar(destino, custo)
        if nome == f"recorte-{alvo}.png" and chamadas[nome] == 1:
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
        elif nome.startswith("recorte-"):
            _imagem_sujeito(Path(destino), 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    _sem_minimax(monkeypatch)
    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", fake_gerar)

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=custo,
    )

    assert chamadas[f"recorte-{alvo}.png"] == 2, "borda escura nao pagou a repeticao"
    assert n_imagens == 8  # 5 recortes (1 com repeticao) + 2 fundos
    assert custo["real_usd"] == pytest.approx(0.08)
    estado = recuperacao.carregar(str(pasta))
    assert estado["custo_runware"]["real_usd"] == pytest.approx(0.08)
    assert alvo in {item["id"] for item in manifest}


def test_falha_de_download_cobrada_retomada_reusa_sem_duplicar(tmp_path, monkeypatch):
    alvo = _plano_valido()["recortes"][0]["id"]
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    recuperacao.salvar(str(pasta), recuperacao.novo())
    custo = _custo_inicial()
    falhar = {"ativo": True}
    chamadas: list[str] = []

    def fake_gerar(prompt, destino, aspect, custo=None):
        nome = Path(destino).name
        chamadas.append(nome)
        _cobrar(destino, custo)
        if nome == f"recorte-{alvo}.png" and falhar["ativo"]:
            raise RuntimeError("download falhou depois de cobrar")
        if nome.startswith("recorte-"):
            _imagem_sujeito(Path(destino), 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    _sem_minimax(monkeypatch)
    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", fake_gerar)

    # Primeira execucao: o download do alvo falha duas vezes, ja cobrado, e o
    # recorte e descartado (4 validos restam).
    remotion_m4.preparar_assets_plano_visual(
        pasta, _plano_valido(), tmp_path / "public1", capa=None, custo=custo,
    )
    assert custo["imagens"][f"recorte-{alvo}.png"]["real_usd"] == pytest.approx(0.02)
    assert custo["real_usd"] == pytest.approx(0.08)

    # Retomada: recarrega o custo do checkpoint, reusa os arquivos em disco e
    # o alvo e gerado outra vez. O reuso nao cobra nem duplica a contagem.
    custo_retomada = recuperacao.carregar(str(pasta))["custo_runware"]
    falhar["ativo"] = False
    chamadas.clear()

    remotion_m4.preparar_assets_plano_visual(
        pasta, _plano_valido(), tmp_path / "public2", capa=None, custo=custo_retomada,
    )

    assert chamadas == [f"recorte-{alvo}.png"], "reuso chamou a API de novo"
    assert custo_retomada["real_usd"] == pytest.approx(0.09)
    assert len(custo_retomada["imagens"]) == 7, "reuso duplicou a contagem"
    assert custo_retomada["imagens"][f"recorte-{alvo}.png"]["real_usd"] == pytest.approx(0.03)
