"""Falha de download em asset T1: descarta so o item, sem repetir POST pago.

Regressoes offline do achado #390: `DownloadImagemFalhou` de um asset opcional
nao pode virar retry suave/borda, segundo POST, fallback MiniMax nem render
ffmpeg (que cobra imagens). O custo da tentativa ja cobrada continua persistido
no checkpoint, e o arquivo anterior nao vira resultado novo.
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
    """Simula a requisicao Runware ja cobrada antes do download falhar."""
    if custo is None:
        return
    custo["real_usd"] += 0.01
    por_imagem = custo["imagens"].setdefault(
        Path(destino).name, {"real_usd": 0.0, "estimado_usd": 0.0})
    por_imagem["real_usd"] += 0.01


def _preparar(monkeypatch, falhas: set[str], chamadas: list[str],
              minimax_chamadas: list[str], *, custo: dict | None = None):
    """Runware fake: cobra, registra e levanta DownloadImagemFalhou nos nomes dados."""
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave-fixture",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    # Remocao de fundo tem teste proprio; aqui o foco e o download das imagens.
    monkeypatch.setenv("DRAMAMUSE_RECORTE_FUNDO", "local")

    def minimax_proibido(prompt, destino, aspect):
        minimax_chamadas.append(Path(destino).name)
        raise AssertionError("DownloadImagemFalhou nao pode cair no MiniMax")

    def runware(prompt, destino, aspect, custo=None):
        destino = Path(destino)
        nome = destino.name
        chamadas.append(nome)
        _cobrar(destino, custo)
        if nome in falhas:
            raise minimax.DownloadImagemFalhou(
                f"download runware falhou ({nome}) URL=***"
            )
        if nome.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", minimax_proibido)
    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", runware)
    return custo


def test_download_falhou_recorte_opcional_descarta_sem_repetir_e_persiste(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    alvo = plano["recortes"][0]["id"]  # pose de apoio, descarte opcional
    pasta = tmp_path / "episodio"
    public = tmp_path / "public"
    custo = _custo_inicial()
    chamadas: list[str] = []
    mini: list[str] = []
    _preparar(monkeypatch, {f"recorte-{alvo}.png"}, chamadas, mini)

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, public, capa=None, custo=custo,
    )

    nome_alvo = f"recorte-{alvo}.png"
    assert chamadas.count(nome_alvo) == 1, "repetiu o POST pago do item descartado"
    assert mini == [], "DownloadImagemFalhou nao pode acionar o MiniMax"
    assert n_imagens == 7  # 1 falha cobrada + 4 recortes + 2 fundos
    assert chamadas == [
        nome_alvo,
        "recorte-sujeito_1.png",
        "recorte-sujeito_2.png",
        "recorte-sujeito_3.png",
        "recorte-sujeito_4.png",
        "fundo-rua.png",
        "fundo-quarto.png",
    ]
    ids = {item["id"] for item in manifest}
    assert alvo not in ids
    assert len([i for i in manifest if i["kind"] == "cutout"]) == 4
    assert not (pasta / nome_alvo).exists()
    assert not (public / "assets" / f"{alvo}.png").exists()
    estado = recuperacao.carregar(str(pasta))
    assert estado["custo_runware"]["real_usd"] == pytest.approx(0.07)
    assert estado["custo_runware"]["imagens"][nome_alvo]["real_usd"] == pytest.approx(0.01)


def test_download_falhou_revelacao_propaga_permanente_sem_continuar(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    revelacao = next(
        item["id"] for item in plano["recortes"] if item.get("pose") == "revelacao"
    )
    chamadas: list[str] = []
    mini: list[str] = []
    _preparar(monkeypatch, {f"recorte-{revelacao}.png"}, chamadas, mini)

    with pytest.raises(minimax.DownloadImagemFalhou):
        remotion_m4.preparar_assets_plano_visual(
            tmp_path / "episodio", plano, tmp_path / "public", capa=None,
        )

    # Para na hora: nao gasta os recortes/fundos restantes sabendo que falta a pose.
    assert chamadas == [
        "recorte-sujeito_0.png",
        "recorte-sujeito_1.png",
        "recorte-sujeito_2.png",
        f"recorte-{revelacao}.png",
    ]
    assert mini == []


def test_download_falhou_impede_minimo_propaga_permanente(tmp_path, monkeypatch):
    plano = _plano_valido()
    falhas = {
        f"recorte-{plano['recortes'][0]['id']}.png",
        f"recorte-{plano['recortes'][1]['id']}.png",
    }
    chamadas: list[str] = []
    mini: list[str] = []
    _preparar(monkeypatch, falhas, chamadas, mini)

    with pytest.raises(minimax.DownloadImagemFalhou):
        remotion_m4.preparar_assets_plano_visual(
            tmp_path / "episodio", plano, tmp_path / "public", capa=None,
        )

    assert chamadas == [
        f"recorte-{plano['recortes'][0]['id']}.png",
        f"recorte-{plano['recortes'][1]['id']}.png",
    ], "seguiu gastando sem conseguir 4 recortes"
    assert mini == []


def test_download_falhou_fundo_opcional_segue_sem_repetir(tmp_path, monkeypatch):
    plano = _plano_valido()
    chamadas: list[str] = []
    mini: list[str] = []
    _preparar(monkeypatch, {"fundo-rua.png"}, chamadas, mini)

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        tmp_path / "episodio", plano, tmp_path / "public", capa=None,
    )

    assert chamadas.count("fundo-rua.png") == 1, "fundo descartado repetiu o POST"
    assert chamadas.count("fundo-quarto.png") == 1
    assert n_imagens == 7
    assert mini == []
    ids = {item["id"] for item in manifest}
    assert "rua" not in ids and "quarto" in ids
    assert plano["atos"][0]["fundo_id"] is None
    assert plano["atos"][2]["fundo_id"] == "quarto"


def test_download_falhou_preserva_arquivo_anterior_sem_usa_lo(tmp_path, monkeypatch):
    plano = _plano_valido()
    alvo = plano["recortes"][0]["id"]
    nome_alvo = f"recorte-{alvo}.png"
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    anterior = pasta / nome_alvo
    Image.new("RGB", (64, 64), (20, 10, 8)).save(anterior)
    bytes_anteriores = anterior.read_bytes()
    chamadas: list[str] = []
    mini: list[str] = []
    _preparar(monkeypatch, {nome_alvo}, chamadas, mini)

    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )

    assert chamadas.count(nome_alvo) == 1
    assert anterior.read_bytes() == bytes_anteriores, "arquivo anterior foi apagado"
    assert alvo not in {item["id"] for item in manifest}, "arquivo anterior virou card"
    assert len({item["id"] for item in manifest}) == 6  # 4 recortes + 2 fundos


def test_download_falhou_nao_cai_no_ffmpeg(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)
    with pytest.raises(minimax.DownloadImagemFalhou):
        escolher_render_short(
            dry_run=False,
            tentar_remotion=lambda: (_ for _ in ()).throw(
                minimax.DownloadImagemFalhou("download runware falhou URL=***")),
            tentar_ffmpeg=lambda: pytest.fail(
                "DownloadImagemFalhou nao pode cair no ffmpeg"),
        )
