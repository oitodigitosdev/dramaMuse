from dramamuse.publicar import metadata_para, montar_input, texto_do_post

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
