"""Pipeline ponta a ponta em dry-run, com video curto para o teste ser rapido."""
import os

from dramamuse import pipeline


def test_pipeline_dryrun(tmp_path):
    temas = tmp_path / "temas.txt"
    temas.write_text("o quarto 7 estava ocupado\n", encoding="utf-8")
    out = tmp_path / "out"
    res = pipeline.rodar_lote(str(temas), str(out), dry_run=True)
    assert len(res) == 1
    mp4 = res[0]["mp4"]
    assert os.path.exists(mp4) and os.path.getsize(mp4) > 10_000
    assert os.path.exists(os.path.join(res[0]["pasta"], "legendas.srt"))
    assert os.path.exists(os.path.join(res[0]["pasta"], "roteiro.json"))


def test_reaproveitar_roteiro_legado(tmp_path):
    import json
    from dramamuse.pipeline import _normalizar_roteiro
    legado = {"titulo": "O poco", "narracao": "x",
              "cenas": [{"prompt_imagem": "p", "legenda": "Ninguem acreditou"},
                        {"prompt_imagem": "p2", "texto": "Mas era verdade"}]}
    r = _normalizar_roteiro(legado, "tema")
    assert [c["fala"] for c in r["cenas"]] == ["Ninguem acreditou", "Mas era verdade"]
    assert r["metadados"]["titulo_post"] == "O poco"
