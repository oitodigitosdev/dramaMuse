import errno
import os
import traceback
from urllib.parse import quote, quote_plus

import pytest
import requests

from dramamuse import minimax, musica, pixabay, publicar, tts_gemini, utils

SEGREDO = "credencial-falsa-r5a-nao-usar"


@pytest.fixture(autouse=True)
def ambiente_isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "environ", {})
    monkeypatch.chdir(tmp_path)

    def rede_proibida(*args, **kwargs):
        raise AssertionError("rede externa proibida")

    monkeypatch.setattr(requests.sessions.Session, "request", rede_proibida)


def resposta(corpo=None, status=200, url="https://exemplo.invalid/api"):
    r = requests.Response()
    r.status_code = status
    r.url = url
    r.json = lambda: corpo
    return r


@pytest.mark.parametrize("origem", ["gemini", "minimax", "buffer_graphql", "buffer_message", "buffer_inesperado"])
def test_corpo_de_resposta_nao_expoe_chave(monkeypatch, tmp_path, capsys, origem):
    for nome in ("GEMINI_API_KEY", "MINIMAX_API_KEY", "PIXABAY_API_KEY", "BUFFER_API_KEY"):
        monkeypatch.setenv(nome, SEGREDO)
    corpo = {"erro": SEGREDO}
    if origem == "buffer_graphql":
        corpo = {"errors": [{"message": SEGREDO}]}
    elif origem == "buffer_message":
        corpo = {"data": {"createPost": {"message": SEGREDO}}}
    elif origem == "buffer_inesperado":
        corpo = {"data": {"createPost": {"erro": SEGREDO}}}
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(corpo))
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(status=403))
    destino = str(tmp_path / "artefato.wav")
    with pytest.raises(RuntimeError) as erro:
        if origem == "gemini":
            tts_gemini.sintetizar("fala ficticia", destino)
        elif origem == "minimax":
            minimax.gerar_imagem("imagem ficticia", destino)
        else:
            publicar.criar_post(SEGREDO, {})
    exibido = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert SEGREDO not in str(erro.value)
    assert SEGREDO not in exibido
    assert SEGREDO not in capsys.readouterr().out
    assert "***" in str(erro.value)


@pytest.mark.parametrize("origem", ["gemini", "minimax", "pixabay", "buffer", "cloudinary", "musica_catalogo", "musica_download"])
def test_erro_http_nao_expoe_chave_na_url(monkeypatch, tmp_path, capsys, origem):
    for nome in ("GEMINI_API_KEY", "MINIMAX_API_KEY", "PIXABAY_API_KEY", "BUFFER_API_KEY",
                 "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"):
        monkeypatch.setenv(nome, SEGREDO)
    r = resposta(status=403, url=f"https://exemplo.invalid/{SEGREDO}?key={SEGREDO}")
    monkeypatch.setattr(requests, "get", lambda *a, **k: r)
    monkeypatch.setattr(requests, "post", lambda *a, **k: r)
    destino = tmp_path / "artefato.mp4"
    destino.write_bytes(b"fixture offline")
    with pytest.raises((requests.HTTPError, RuntimeError)) as erro:
        if origem == "gemini":
            tts_gemini.sintetizar("fala ficticia", str(destino))
        elif origem == "minimax":
            minimax.gerar_imagem("imagem ficticia", str(destino))
        elif origem == "pixabay":
            pixabay.buscar_imagem("imagem ficticia", str(destino))
        elif origem == "buffer":
            publicar.organizacao(SEGREDO)
        elif origem == "cloudinary":
            publicar.subir_video(str(destino))
        elif origem == "musica_catalogo":
            musica.garantir(str(tmp_path))
        else:
            monkeypatch.setattr(musica, "_catalogo", lambda pasta: [
                {"title": "Ghost horror", "filename": "fixture.mp3", "feel": "haunting"}])
            musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=1)
    exibido = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert SEGREDO not in str(erro.value)
    assert SEGREDO not in exibido
    assert SEGREDO not in capsys.readouterr().out
    assert "403" in str(erro.value)
    assert "***" in str(erro.value)


@pytest.mark.parametrize("nome", ["GEMINI_API_KEY", "OUTRO_TOKEN", "OUTRO_SECRET", "BUFFER_ORG", "CLOUDINARY_CLOUD_NAME"])
def test_redigir_valores_do_ambiente(monkeypatch, nome):
    monkeypatch.setenv(nome, SEGREDO)
    assert utils.redigir(f"erro {SEGREDO}; novamente {SEGREDO}") == "erro ***; novamente ***"


def test_redigir_variantes_e_sobreposicao(monkeypatch):
    monkeypatch.setenv("OUTRO_TOKEN", "Bearer falso+com/espaco segredo")
    monkeypatch.setenv("OUTRO_SECRET", "falso+com/espaco")
    valor = "falso+com/espaco segredo"
    for variante in (valor, quote(valor, safe=""), quote_plus(valor)):
        assert utils.redigir(f"erro {variante}") == "erro ***"


@pytest.mark.parametrize("chave", [
    "sk-" + "a" * 32,
    "sk-proj-" + "b" * 48,
    "AIza" + "c" * 35,
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmaWN0aWNpbyJ9.assinatura_falsa",
])
def test_redigir_formatos_conhecidos_sem_ambiente(chave):
    assert utils.redigir(f"chave {chave}") == "chave ***"


@pytest.mark.parametrize("texto, esperado", [
    ("Authorization: Bearer token-falso", "Authorization: Bearer ***"),
    ("https://exemplo.invalid/?key=falso&pagina=2", "https://exemplo.invalid/?key=***&pagina=2"),
    ("{'api_key': 'falso', 'erro': 'negado'}", "{'api_key': '***', 'erro': 'negado'}"),
    ("token=falso secret=outro", "token=*** secret=***"),
    ("erro 403 sem audio na resposta", "erro 403 sem audio na resposta"),
])
def test_redigir_preserva_contexto(texto, esperado):
    assert utils.redigir(texto) == esperado


def test_redigir_ambiente_vazio_e_valores_nao_sensiveis(monkeypatch):
    monkeypatch.setenv("OUTRO_TOKEN", "")
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    assert utils.redigir("perfil en_folclore") == "perfil en_folclore"


@pytest.mark.parametrize("nome, valor", [
    ("DRAMAMUSE_SLACK_WEBHOOK", "https://hooks.slack.invalid/services/T000/B000/credencial-falsa"),
    ("DRAMAMUSE_S3_SECRET_ACCESS_KEY", "segredo+com/barra falsa"),
    ("DRAMAMUSE_S3_ACCESS_KEY_ID", "chave+com/barra falsa"),
    ("OUTRO_KEY", "credencial-falsa-de-key"),
    ("OUTRO_KEY_ID", "identificador-falso-de-key"),
    ("OUTRO_WEBHOOK", "webhook-falso-nao-usar"),
    ("OUTRO_PASSWORD", "senha-falsa-nao-usar"),
    ("OUTRO_COFRE_SECRETO", "segredo-no-meio-do-nome"),
    ("OUTRO_COFRE_TOKEN", "token-no-meio-do-nome"),
])
def test_redigir_amplia_nomes_de_segredo(monkeypatch, nome, valor):
    monkeypatch.setenv(nome, valor)
    for variante in (valor, quote(valor, safe=""), quote_plus(valor)):
        assert utils.redigir(f"erro {variante}") == "erro ***"


def test_redigir_regra_nova_ignora_valor_curto_numerico_e_booleano(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_AUTO_AGENDAR", "1")
    monkeypatch.setenv("DRAMAMUSE_KEY", "abc")
    monkeypatch.setenv("DRAMAMUSE_PASSWORD", "12345678")
    monkeypatch.setenv("DRAMAMUSE_WEBHOOK", "true")
    texto = "agenda 1; chave abc; senha 12345678; webhook true"
    assert utils.redigir(texto) == texto


def test_redigir_regra_antiga_continua_redigindo_valor_curto(monkeypatch):
    monkeypatch.setenv("BUFFER_ORG", "1")
    assert utils.redigir("org 1") == "org ***"


def test_redigir_antes_de_truncar_corpo(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", SEGREDO)
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta({"erro": "x" * 180 + SEGREDO}))
    with pytest.raises(RuntimeError) as erro:
        tts_gemini.sintetizar("fala", str(tmp_path / "fala.wav"))
    assert "credencial-falsa" not in str(erro.value)
    assert "***" in str(erro.value)


@pytest.mark.parametrize("origem", ["minimax", "pixabay"])
def test_download_de_imagem_nao_expoe_chave(monkeypatch, tmp_path, origem):
    monkeypatch.setenv("MINIMAX_API_KEY", SEGREDO)
    monkeypatch.setenv("PIXABAY_API_KEY", SEGREDO)
    url = f"https://exemplo.invalid/imagem?token={SEGREDO}"
    falha = resposta(status=403, url=url)
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta({"images": [url]}))

    def get(url_pedido, **kwargs):
        if url_pedido == "https://pixabay.com/api/":
            return resposta({"hits": [{"largeImageURL": url}]})
        return falha

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises((requests.HTTPError, RuntimeError)) as erro:
        if origem == "minimax":
            minimax.gerar_imagem("imagem", str(tmp_path / "imagem.jpg"))
        else:
            pixabay.buscar_imagem("imagem", str(tmp_path / "imagem.jpg"))
    assert SEGREDO not in "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert "***" in str(erro.value)


def test_verificar_http_preserva_tipo_resposta_e_sucesso(monkeypatch):
    monkeypatch.setenv("OUTRO_TOKEN", SEGREDO)
    r = resposta(status=503, url=f"https://exemplo.invalid/{SEGREDO}")
    with pytest.raises(requests.HTTPError) as erro:
        utils.verificar_http(r)
    assert erro.value.response is r
    assert str(erro.value) == "503 Server Error: None for url: https://exemplo.invalid/***"
    assert utils.verificar_http(resposta()) is None


@pytest.mark.parametrize("tipo", [requests.ConnectionError, requests.Timeout])
@pytest.mark.parametrize("origem", [
    "gemini", "pixabay", "pixabay_download", "buffer", "cloudinary",
    "publicacao", "musica_catalogo", "musica_download",
])
def test_falha_de_transporte_nao_expoe_chave(monkeypatch, tmp_path, capsys, tipo, origem):
    import hashlib
    import json

    for nome in ("GEMINI_API_KEY", "PIXABAY_API_KEY", "BUFFER_API_KEY",
                 "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"):
        monkeypatch.setenv(nome, SEGREDO)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("BUFFER_CHANNEL_YOUTUBE", "canal-fixture")

    def transporte(*args, **kwargs):
        try:
            raise ValueError("causa token=" + SEGREDO)
        except ValueError as causa:
            raise tipo("transporte indisponivel https://exemplo.invalid/?key=" + SEGREDO) from causa

    monkeypatch.setattr(requests, "get", transporte)
    monkeypatch.setattr(requests, "post", transporte)
    destino = tmp_path / "short.mp4"
    destino.write_bytes(b"fixture offline")
    (tmp_path / "verificacao.json").write_text(json.dumps({
        "ok": True, "perfil": "en_folclore",
        "short_sha256": hashlib.sha256(destino.read_bytes()).hexdigest(),
    }))
    if origem == "publicacao":
        from pathlib import Path
        from dramamuse import artifacts, verificar
        (tmp_path / "roteiro.json").write_text(json.dumps({"metadados": {
            "titulo_post": "Fixture", "descricao": "Fixture offline", "hashtags": []}}))
        (tmp_path / "manifesto.json").write_text(json.dumps({
            "perfil": "en_folclore", "trilha": None, "credito": None}))
        artifacts.record_render_rights(tmp_path, None)
        monkeypatch.setattr(verificar, "_medir", lambda pasta: {
            "ok": True, "perfil": "en_folclore", "checagens": [],
            "short_sha256": artifacts.sha(Path(pasta) / "short.mp4")})
        verificar.verificar(str(tmp_path))
        monkeypatch.setattr(publicar, "canais_do_perfil", lambda *args: {
            "youtube": {"id": "canal-fixture", "organizationId": "org-fixture"}})
        monkeypatch.setattr(publicar, "_host_verified", lambda path, sha: publicar.HostedMedia(
            sha, "fixture-version-1", "https://fixture.invalid/video.mp4"))
    if origem == "pixabay_download":
        def get(url, **kwargs):
            if url == "https://pixabay.com/api/":
                return resposta({"hits": [{"largeImageURL": "https://exemplo.invalid/imagem"}]})
            return transporte(url, **kwargs)
        monkeypatch.setattr(requests, "get", get)
    if origem == "musica_download":
        monkeypatch.setattr(musica, "_catalogo", lambda pasta: [
            {"title": "Ghost horror", "filename": "fixture.mp3", "feel": "haunting"}])
    chamadas = {
        "gemini": lambda: tts_gemini.sintetizar("fala ficticia", str(destino)),
        "pixabay": lambda: pixabay.buscar_imagem("imagem ficticia", str(destino)),
        "pixabay_download": lambda: pixabay.buscar_imagem("imagem ficticia", str(destino)),
        "buffer": lambda: publicar.criar_post(SEGREDO, {}),
        "cloudinary": lambda: publicar.subir_video(str(destino)),
        "publicacao": lambda: publicar.publicar_episodio(str(tmp_path), servicos=["youtube"], rascunho=True),
        "musica_catalogo": lambda: musica.garantir(str(tmp_path)),
        "musica_download": lambda: musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=1),
    }
    if origem == "publicacao":
        with pytest.raises(RuntimeError, match="publicacao incompleta") as erro:
            chamadas[origem]()
        exibido = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
        assert SEGREDO not in str(erro.value)
        assert SEGREDO not in exibido
        assert SEGREDO not in (tmp_path / "publicacao.json").read_text()
        assert SEGREDO not in capsys.readouterr().out
        return
    with pytest.raises(tipo) as erro:
        chamadas[origem]()
    assert str(erro.value) == "transporte indisponivel https://exemplo.invalid/?key=***"
    exibido = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert SEGREDO not in exibido
    assert "causa token=" not in exibido
    assert SEGREDO not in capsys.readouterr().out


@pytest.mark.parametrize("tipo", [requests.ConnectionError, requests.Timeout])
@pytest.mark.parametrize("etapa", ["abertura", "corpo"])
def test_musica_stream_protege_erro_e_permite_retentativa(monkeypatch, tmp_path, capsys, tipo, etapa, audio_mp3):
    monkeypatch.setenv("PIXABAY_API_KEY", SEGREDO)
    catalogo = resposta([{"title": "Ghost horror", "filename": "fixture.mp3", "feel": "haunting"}])
    r = resposta()

    def falha():
        try:
            raise ValueError("causa token=" + SEGREDO)
        except ValueError as causa:
            raise tipo("download interrompido ?key=" + SEGREDO) from causa

    def blocos(tamanho):
        yield b"parcial"
        falha()

    r.iter_content = blocos

    def get(url, **kwargs):
        if url == musica.CATALOGO_URL:
            return catalogo
        if etapa == "abertura":
            falha()
        return r

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(tipo) as erro:
        musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=1)
    assert str(erro.value) == "download interrompido ?key=***"
    exibido = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert SEGREDO not in exibido
    assert "causa token=" not in exibido
    assert SEGREDO not in capsys.readouterr().out
    assert not list(tmp_path.glob("*.part"))
    assert not (tmp_path / "ghost-horror.mp3").exists()
    assert not (tmp_path / "ghost-horror.credito.txt").exists()
    assert not (tmp_path / "ghost-horror.humor.txt").exists()
    audio = audio_mp3
    r.iter_content = lambda tamanho: iter([audio])
    monkeypatch.setattr(requests, "get", lambda *a, **k: r)
    assert musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=1) == 1
    assert (tmp_path / "ghost-horror.mp3").read_bytes() == audio
    assert (tmp_path / "ghost-horror.humor.txt").read_text() == "relato_sobrenatural\n"
    assert "Kevin MacLeod" in (tmp_path / "ghost-horror.credito.txt").read_text()
    assert musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=1) == 0


@pytest.mark.parametrize("tipo", [requests.ConnectionError, requests.Timeout])
@pytest.mark.parametrize("etapa", ["iterador", "leitura"])
def test_iterar_http_preserva_tipo_atributos_e_blocos(monkeypatch, tipo, etapa):
    monkeypatch.setenv("OUTRO_TOKEN", SEGREDO)
    r = resposta()
    pedido = requests.Request("GET", "https://exemplo.invalid").prepare()
    falha = tipo("leitura indisponivel token=" + SEGREDO, request=pedido, response=r)

    def levantar():
        try:
            raise ValueError("causa token=" + SEGREDO)
        except ValueError as causa:
            raise falha from causa

    def blocos(tamanho):
        assert tamanho == 16
        yield b"parte inicial"
        levantar()

    def criar_iterador(tamanho):
        levantar()

    r.iter_content = criar_iterador if etapa == "iterador" else blocos
    fluxo = utils.iterar_http(r, 16)
    if etapa == "leitura":
        assert next(fluxo) == b"parte inicial"
    with pytest.raises(tipo) as erro:
        next(fluxo)
    assert erro.value is falha
    assert erro.value.request is pedido
    assert erro.value.response is r
    assert str(erro.value) == "leitura indisponivel token=***"
    exibido = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert SEGREDO not in exibido
    assert "causa token=" not in exibido


def test_iterar_http_preserva_sucesso_e_erro_inesperado():
    r = resposta()
    r.iter_content = lambda tamanho: iter([b"abc", b"", b"def"])
    assert list(utils.iterar_http(r)) == [b"abc", b"", b"def"]
    falha = ValueError("erro de programacao")

    def blocos(tamanho):
        yield b"abc"
        raise falha

    r.iter_content = blocos
    fluxo = utils.iterar_http(r)
    assert next(fluxo) == b"abc"
    with pytest.raises(ValueError) as erro:
        next(fluxo)
    assert erro.value is falha


def test_recuperacao_redige_segredo_no_sidecar_stdout_e_mensagem_esgotada(
        monkeypatch, tmp_path, capsys):
    from dramamuse import recuperacao

    monkeypatch.setenv("GEMINI_API_KEY", SEGREDO)
    monkeypatch.setattr(recuperacao, "_dormir", lambda s: None)
    pasta = tmp_path / "ep"
    pasta.mkdir()

    def falhar():
        raise RuntimeError(f"falha com key={SEGREDO} e Bearer {SEGREDO}")

    with pytest.raises(recuperacao.Esgotada) as exc:
        recuperacao.executar(str(pasta), "tts", falhar)

    saida = capsys.readouterr().out
    sidecar = (pasta / "recuperacao.json").read_text(encoding="utf-8")
    assert SEGREDO not in saida
    assert SEGREDO not in sidecar
    assert SEGREDO not in str(exc.value)
    assert "***" in saida
    assert "***" in sidecar
    assert "***" in str(exc.value)

    # Mesmo que um sidecar antigo tenha segredo em ultimo_erro, mensagem_esgotada redige.
    estado_antigo = recuperacao.carregar(str(pasta))
    estado_antigo["ultimo_erro"] = f"tts: vazou {SEGREDO}"
    msg = recuperacao.mensagem_esgotada(str(pasta), estado_antigo)
    assert SEGREDO not in msg
    assert "***" in msg


def test_recuperacao_esgotada_nao_encadeia_causa_com_segredo(monkeypatch, tmp_path,
                                                             capsys):
    from dramamuse import recuperacao

    monkeypatch.setenv("GEMINI_API_KEY", SEGREDO)
    monkeypatch.setattr(recuperacao, "_dormir", lambda s: None)
    pasta = tmp_path / "ep"
    pasta.mkdir()

    def falhar():
        raise RuntimeError(f"falha com key={SEGREDO} e Bearer {SEGREDO}")

    with pytest.raises(recuperacao.Esgotada) as exc:
        recuperacao.executar(str(pasta), "tts", falhar)

    erro = exc.value
    exibido = "".join(traceback.format_exception(erro))
    capturado = capsys.readouterr()
    assert erro.__cause__ is None
    assert erro.__context__ is None
    assert SEGREDO not in str(erro)
    assert SEGREDO not in exibido
    assert SEGREDO not in capturado.out
    assert SEGREDO not in capturado.err
    assert "***" in str(erro)


def _cadeia_de_excecoes(erro: BaseException) -> list[BaseException]:
    vistos: list[BaseException] = []
    pilha = [erro]
    while pilha:
        atual = pilha.pop()
        if atual is None or any(atual is v for v in vistos):
            continue
        vistos.append(atual)
        pilha.extend([atual.__cause__, atual.__context__])
    return vistos


def test_falha_ao_registrar_a_falha_nao_leva_o_segredo_do_provedor(
        monkeypatch, tmp_path, capsys):
    """ENOSPC ao gravar o sidecar sobe sozinho: sem a exceção crua do provedor
    em `__cause__`/`__context__` (nem no traceback do CLI)."""
    from dramamuse import recuperacao

    segredo_provedor = "AIzaSyFAKE1234567890"
    monkeypatch.setenv("GEMINI_API_KEY", SEGREDO)
    monkeypatch.setattr(recuperacao, "_dormir", lambda s: None)
    pasta = tmp_path / "ep"
    pasta.mkdir()

    def salvar_quebrado(_pasta, _estado):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(recuperacao, "salvar", salvar_quebrado)

    def falhar():
        raise RuntimeError(f"provedor recusou key={segredo_provedor}")

    with pytest.raises(OSError) as exc:
        recuperacao.executar(str(pasta), "tts", falhar)

    cadeia = _cadeia_de_excecoes(exc.value)
    exibido = "".join(traceback.format_exception(exc.value))
    assert [type(erro) for erro in cadeia] == [OSError]
    assert "No space left on device" in str(exc.value)
    assert segredo_provedor not in exibido
    assert segredo_provedor not in str(exc.value)
    for erro in cadeia:
        assert segredo_provedor not in str(erro)
    capturado = capsys.readouterr()
    assert segredo_provedor not in capturado.out
    assert segredo_provedor not in capturado.err


def test_variavel_secreta_numerada_tambem_e_redigida(monkeypatch):
    """RUNWARE_API_KEY_2 tem o mesmo tratamento de RUNWARE_API_KEY."""
    monkeypatch.setenv("RUNWARE_API_KEY_2", SEGREDO)
    assert utils.redigir(f"recusou {SEGREDO}") == "recusou ***"
