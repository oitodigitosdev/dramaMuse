import hashlib
import json

import pytest

from dramamuse.publicar import metadata_para, montar_input, publicar_episodio, texto_do_post

META = {
    "titulo_post": "O MORTO MANDOU ÁUDIO NO GRUPO DO TRABALHO 😱 você ouviria?",
    "descricao": "Três dias depois do velório, o Rafael voltou a falar no grupo.",
    "hashtags": ["#terror", "#mistério", "#shortsterror"],
}


def test_texto_do_post_junta_descricao_e_hashtags():
    texto = texto_do_post(META)
    assert META["descricao"] in texto
    assert texto.endswith("#terror #mistério #shortsterror")


def test_metadata_youtube_leva_titulo_e_categoria():
    meta = metadata_para("youtube", META)
    assert meta["title"] == META["titulo_post"]
    assert meta["categoryId"] == "24"
    assert meta["isAiGenerated"] is True
    assert meta["madeForKids"] is False


def test_metadata_instagram_e_reel_sem_primeiro_comentario():
    meta = metadata_para("instagram", META)
    assert meta["type"] == "reel"
    assert meta["shouldShareToFeed"] is True
    assert "firstComment" not in meta


def test_metadata_tiktok_divulga_ia():
    meta = metadata_para("tiktok", META)
    assert meta["isAiGenerated"] is True


def test_montar_input_agendado_usa_custom_scheduled():
    entrada = montar_input("youtube", "canal1", META, "https://x/y.mp4",
                           agendar="2026-09-24T21:00:00-03:00")
    assert entrada["mode"] == "customScheduled"
    assert entrada["dueAt"] == "2026-09-24T21:00:00-03:00"
    assert entrada["assets"][0]["video"]["url"] == "https://x/y.mp4"
    assert entrada["metadata"] == {"youtube": metadata_para("youtube", META)}
    assert "saveToDraft" not in entrada


def test_montar_input_rascunho_nao_agenda():
    entrada = montar_input("instagram", "canal2", META, "https://x/y.mp4", rascunho=True)
    assert entrada["mode"] == "addToQueue"
    assert entrada["saveToDraft"] is True
    assert "dueAt" not in entrada
    assert entrada["assets"][0]["video"]["metadata"]["thumbnailOffset"] == 1500


def _pasta_verificada(tmp_path, ok=True):
    (tmp_path / "short.mp4").write_bytes(b"video")
    (tmp_path / "verificacao.json").write_text(json.dumps({
        "ok": ok, "short_sha256": hashlib.sha256(b"video").hexdigest(),
        "checagens": [{"nome": "duracao", "ok": ok, "valor": "33.2s", "esperado": "38 a 42s"}]}))
    return str(tmp_path)


def test_publicar_recusa_sem_verificacao(tmp_path):
    (tmp_path / "short.mp4").write_bytes(b"video")
    with pytest.raises(RuntimeError, match="sem verificacao.json"):
        publicar_episodio(str(tmp_path))


def test_publicar_recusa_reprovado(tmp_path):
    with pytest.raises(RuntimeError, match=r"reprovado na verificacao \(duracao: 33.2s\)"):
        publicar_episodio(_pasta_verificada(tmp_path, ok=False))


def test_publicar_recusa_video_alterado_depois(tmp_path):
    pasta = _pasta_verificada(tmp_path)
    (tmp_path / "short.mp4").write_bytes(b"outro render")
    with pytest.raises(RuntimeError, match="short.mp4 mudou depois da verificacao"):
        publicar_episodio(pasta)


def test_publicar_aprovado_segue_para_o_buffer(tmp_path, monkeypatch):
    monkeypatch.delenv("BUFFER_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="BUFFER_API_KEY ausente"):
        publicar_episodio(_pasta_verificada(tmp_path))
