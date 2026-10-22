"""Fallbacks de confiabilidade: MiniMax->Pixabay, retry do LLM e guardas de producao."""
import json
import os
import subprocess

import pytest

from dramamuse import llm, minimax, pipeline, render, tts


def _bom_roteiro():
    return json.dumps({"titulo": "t",
                       "cenas": [{"fala": " ".join(["p"] * 18), "prompt_imagem": "x"}] * 6,
                       "metadados": {}})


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
    assert minimax.gerar_imagem("prompt", dest, dry_run=False) == "pixabay"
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
    import requests

    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setattr(llm, "_dormir", lambda s: None)
    n = {"i": 0}

    def instavel(base, model, chave, mensagens, **k):
        n["i"] += 1
        if n["i"] < 2:
            raise requests.Timeout("timeout transitorio")
        return _bom_roteiro()
    monkeypatch.setattr(llm, "_chamar_llm", instavel)
    assert llm.gerar_roteiro("tema", dry_run=False)["titulo"] == "t"
    assert n["i"] == 2


def test_llm_falha_transitoria_3x_erro_claro(monkeypatch):
    import requests

    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setattr(llm, "_dormir", lambda s: None)
    monkeypatch.setattr(llm, "_chamar_llm",
                        lambda *a, **k: (_ for _ in ()).throw(requests.Timeout("sempre")))
    try:
        llm.gerar_roteiro("x", dry_run=False)
        raise AssertionError("devia levantar")
    except RuntimeError as e:
        assert "3" in str(e)


def test_sem_chaves_fora_do_dry_run_aborta(monkeypatch, tmp_path):
    monkeypatch.delenv("COMMANDCODE_API_KEY", raising=False)
    monkeypatch.delenv("COMMAND_CODE_API_KEY", raising=False)
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_chave_do_arquivo", lambda: "")
    temas = tmp_path / "temas.txt"
    temas.write_text("o quarto 7\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        pipeline.rodar_lote(str(temas), str(tmp_path / "out"), dry_run=False)
    assert "MINIMAX_API_KEY ausente" in str(e.value)
    assert not (tmp_path / "out" / "o-quarto-7" / "roteiro.json").exists()
    with pytest.raises(RuntimeError, match="MINIMAX_API_KEY ausente"):
        minimax.gerar_imagem("prompt", str(tmp_path / "x.png"), dry_run=False)
    assert not (tmp_path / "x.png").exists()


def test_tts_sem_audio_fora_do_dry_run_aborta(monkeypatch, tmp_path):
    chamadas = []

    async def mudo(texto, voz, destino, ritmo, boundary=None):
        chamadas.append(texto)
        return [], [], False
    monkeypatch.setattr(tts, "_falar", mudo)
    with pytest.raises(RuntimeError, match=r"edge-tts falhou 3x \(sem audio\)"):
        tts.sintetizar_cenas(["uma fala"], str(tmp_path), dry_run=False)
    assert chamadas == ["uma fala"] * 3


def test_falha_na_legenda_nao_entrega_video(tmp_path):
    from PIL import Image
    imgs = []
    for i in range(2):
        imgs.append(str(tmp_path / f"c{i}.png"))
        Image.new("RGB", (720, 1280), (20, 20, 30)).save(imgs[-1])
    audio = str(tmp_path / "voz.mp3")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.6", audio],
                   check=True)
    saida = tmp_path / "short.mp4"
    saida.write_bytes(b"render antigo")
    with pytest.raises(RuntimeError, match="falha ao queimar legenda"):
        render.montar(imgs, audio, str(tmp_path / "nao-existe.ass"), str(saida), durs=[0.3, 0.3])
    assert not saida.exists()
