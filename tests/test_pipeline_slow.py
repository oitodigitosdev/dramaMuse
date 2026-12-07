"""Pipeline ponta a ponta em dry-run, com video curto para o teste ser rapido."""
import os

import pytest

from dramamuse import pipeline


@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_pipeline_dryrun(tmp_path, monkeypatch):
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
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
    assert rel["perfil"] == "pt_40s"
    assert pipeline.ler_manifesto(res[0]["pasta"])["perfil"] == "pt_40s"
    assert "imagens: cena-01 placeholder, cena-02 placeholder, cena-03 placeholder, " \
           "cena-04 placeholder, cena-05 placeholder, cena-06 placeholder " \
           "(esperado todas minimax)" in rel["motivos"]
