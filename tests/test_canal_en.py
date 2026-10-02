"""Canal EN: tomadas do plano de render e dry-run ponta a ponta do perfil en_folclore."""
import glob
import json
import os
import subprocess
import sys

import pytest

from dramamuse import pipeline, render
from dramamuse.verificar import verificar


def _checar_tomadas(tomadas):
    """Invariantes do contrato en_folclore (as mesmas checagens do --verificar)."""
    assert 12 <= len(tomadas) <= 22, len(tomadas)
    durs = [t["duracao_s"] for t in tomadas]
    assert min(durs) >= 1.8 and max(durs) <= 6.0, (min(durs), max(durs))
    assert sum(durs) / len(durs) <= 4.5
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4, movs
    assert all(a != b for a, b in zip(movs, movs[1:])), movs
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas)
    return durs


@pytest.mark.parametrize("duracoes", [
    [61 / 6] * 6,
    [75 / 7] * 7,
    [95 / 8] * 8,
    [8.0, 14.0, 9.0, 12.0, 10.0, 10.0, 7.0],  # cenas irregulares, 70 s
])
def test_planejar_tomadas_respeita_o_contrato(duracoes, tmp_path):
    imagens = []
    for i in range(len(duracoes) * 2):
        p = tmp_path / f"imagem-{i + 1:02d}.png"
        p.write_bytes(b"png")  # o plano nao le o conteudo das imagens
        imagens.append(str(p))
    tomadas = render.planejar_tomadas(duracoes, imagens)
    durs = _checar_tomadas(tomadas)
    total_frames = round(sum(duracoes) * render.FPS)
    assert abs(sum(durs) - total_frames / render.FPS) < 0.02
    assert len({t["imagem"] for t in tomadas}) == 2 * len(duracoes)


def test_planejar_tomadas_recusa_cena_curta_demais(tmp_path):
    # cena de 1,5 s nao comporta nenhuma tomada de 1,8 s: falha clara, nada silencioso
    duracoes = [1.5] * 7
    imagens = []
    for i in range(len(duracoes) * 2):
        p = tmp_path / f"imagem-{i + 1:02d}.png"
        p.write_bytes(b"png")
        imagens.append(str(p))
    with pytest.raises(ValueError, match="nao divide"):
        render.planejar_tomadas(duracoes, imagens)


def test_dry_run_en_ponta_a_ponta(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    temas = tmp_path / "temas.txt"
    temas.write_text("the night bus on the river road\n", encoding="utf-8")
    out = tmp_path / "out"
    res = pipeline.rodar_lote(str(temas), str(out), dry_run=True)
    assert len(res) == 1
    pasta = res[0]["pasta"]

    with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
        roteiro = json.load(f)
    cenas = roteiro["cenas"]
    assert 6 <= len(cenas) <= 8
    assert all(len(c["imagens"]) == 2 for c in cenas)

    manifesto = pipeline.ler_manifesto(pasta)
    assert manifesto["perfil"] == "en_folclore"
    assert len(manifesto["duracoes_cenas"]) == len(cenas)
    _checar_tomadas(manifesto["tomadas"])
    pngs = sorted(glob.glob(os.path.join(pasta, "imagem-*.png")))
    assert 12 <= len(pngs) <= 16
    assert not glob.glob(os.path.join(pasta, "cena-*.png"))

    rel = verificar(pasta)
    assert rel["perfil"] == "en_folclore"
    # no dry-run so a origem placeholder reprova (nunca publicavel, como no PT); a trilha
    # pode reprovar quando a faixa legada do sorteio tem trecho mudo (catalogo EN = M16)
    falhas = [c["nome"] for c in rel["checagens"] if not c["ok"]]
    assert "imagens" in falhas and set(falhas) <= {"imagens", "trilha"}, falhas
    assert rel["ok"] is False


def test_cli_recusa_geracao_real_en(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    r = subprocess.run([sys.executable, "-m", "dramamuse.cli",
                        "--temas", str(tmp_path / "temas.txt"),
                        "--out", str(tmp_path / "out")],
                       capture_output=True, text=True)
    assert r.returncode == 1
    assert "geracao real ainda nao existe" in r.stderr
