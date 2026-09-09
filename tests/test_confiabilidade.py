"""Fallbacks de confiabilidade: MiniMax->Pixabay e retry do LLM (tudo mockado)."""
import os

from dramamuse import llm, minimax


def _bom_roteiro():
    return {"titulo": "t", "narracao": " ".join(["p"] * 80),
            "cenas": [{"fala": " ".join(["p"] * 14), "prompt_imagem": "x"}] * 6,
            "metadados": {}}


def test_minimax_cai_pixabay_assume(monkeypatch, tmp_path):
    monkeypatch.setenv("MINIMAX_API_KEY", "fake")

    def quebrar(*a, **k):
        raise RuntimeError("boom-500")
    monkeypatch.setattr(minimax.requests, "post", quebrar)

    import dramamuse.pixabay as pb
    from PIL import Image
    dest = str(tmp_path / "cena.png")
    monkeypatch.setattr(
        pb, "buscar_imagem",
        lambda prompt, destino, seed="": (
            Image.new("RGB", (1080, 1920), (40, 0, 0)).save(destino), destino)[1])
    assert minimax.gerar_imagem("prompt", dest, dry_run=False) == dest
    assert os.path.exists(dest)


def test_minimax_e_pixabay_falham_erro_claro(monkeypatch):
    monkeypatch.setenv("MINIMAX_API_KEY", "fake")

    def quebrar(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(minimax.requests, "post", quebrar)
    import dramamuse.pixabay as pb
    monkeypatch.setattr(pb, "buscar_imagem",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("pb-down")))
    try:
        minimax.gerar_imagem("prompt", "/tmp/x.png", dry_run=False)
        raise AssertionError("devia levantar")
    except RuntimeError as e:
        assert "Pixabay" in str(e)


def test_llm_tenta_de_novo_ate_dar(monkeypatch):
    monkeypatch.setenv("META_API_KEY", "fake")
    n = {"i": 0}

    def instavel(base, model, chave, tema):
        n["i"] += 1
        if n["i"] < 2:
            raise ValueError("json truncado")
        return _bom_roteiro()
    monkeypatch.setattr(llm, "_chamar_llm", instavel)
    assert llm.gerar_roteiro("tema", dry_run=False)["titulo"] == "t"
    assert n["i"] == 2


def test_llm_falha_3x_erro_claro(monkeypatch):
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setattr(llm, "_chamar_llm",
                        lambda *a: (_ for _ in ()).throw(ValueError("sempre")))
    try:
        llm.gerar_roteiro("x", dry_run=False)
        raise AssertionError("devia levantar")
    except RuntimeError as e:
        assert "3x" in str(e)
