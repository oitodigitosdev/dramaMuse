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
    from dramamuse.verificar import verificar
    rel = verificar(res[0]["pasta"])
    assert rel["ok"] is False
    assert "imagens: cena-01 placeholder, cena-02 placeholder, cena-03 placeholder, " \
           "cena-04 placeholder, cena-05 placeholder, cena-06 placeholder " \
           "(esperado todas minimax)" in rel["motivos"]


def test_reaproveitar_roteiro_legado(tmp_path):
    from dramamuse.pipeline import _normalizar_roteiro
    fala = " ".join(["palavra"] * 18)
    legado = {"titulo": "O poco", "narracao": "x",
              "cenas": [{"prompt_imagem": "p", "legenda": "Ninguem acreditou " + fala}]
              + [{"prompt_imagem": "p2", "texto": fala}] * 5}
    r = _normalizar_roteiro(legado, "tema")
    assert r["cenas"][0]["fala"] == "Ninguem acreditou " + fala
    assert r["cenas"][1]["fala"] == fala
    assert r["metadados"]["titulo_post"] == "O poco"


def test_reaproveitar_recusa_roteiro_fora_do_contrato():
    import pytest
    from dramamuse.pipeline import _normalizar_roteiro
    curto = {"titulo": "O poco", "cenas": [{"prompt_imagem": "p", "fala": "Ninguem acreditou"}]}
    with pytest.raises(ValueError) as e:
        _normalizar_roteiro(curto, "tema")
    assert str(e.value) == ("roteiro fora do contrato: cenas: 1 (esperado 5 a 7); "
                            "palavras: 2 (esperado 106 a 113)")
