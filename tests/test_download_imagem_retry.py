"""Retry curto de GET apos POST pago (Runware e MiniMax): somente respostas HTTP locais."""
import io
import traceback

import pytest
import requests
from PIL import Image

from dramamuse import custo, minimax

URL_RUNWARE = "https://fixture.invalid/runware.jpg"
URL_MINIMAX = "https://fixture.invalid/minimax.jpg"


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    for nome in ("RUNWARE_API_KEY", "RUNWARE_API_KEY_2", "RUNWARE_MODEL",
                 "RUNWARE_FALLBACK_MODEL", "RUNWARE_BASE", "MINIMAX_BASE",
                 "MINIMAX_BASE_URL", "MINIMAX_MODEL", "MINIMAX_IMAGE_MODEL"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(minimax, "_indice_runware", 0)
    monkeypatch.setattr(minimax, "_dormir", lambda *_a, **_k: None)
    monkeypatch.setenv("MINIMAX_API_KEY", "minimax-fixture")
    monkeypatch.setenv("MINIMAX_BASE", "https://fixture.invalid/v1")

    def proibida(*a, **k):
        raise AssertionError("rede externa proibida")

    monkeypatch.setattr(requests.sessions.Session, "request", proibida)


def resposta(corpo=None, content=b"", status=200, url="https://fixture.invalid"):
    r = requests.Response()
    r.status_code = status
    r.url = url
    r._content = content
    r.json = lambda: corpo
    return r


def imagem():
    out = io.BytesIO()
    Image.new("RGB", (3, 5)).save(out, format="JPEG")
    return out.getvalue()


def _sem_pixabay(monkeypatch):
    from dramamuse import pixabay

    def proibido(*a, **k):
        raise AssertionError("Pixabay nao pode ser acionado por erro de download")

    monkeypatch.setattr(pixabay, "buscar_imagem", proibido)


class Contador:
    def __init__(self):
        self.posts_runware = 0
        self.posts_minimax = 0
        self.gets = []


def _post_runware(contador, corpo):
    def post(url, **kwargs):
        contador.posts_runware += 1
        return resposta(corpo)
    return post


def _post_minimax(contador, corpo):
    def post(url, **kwargs):
        contador.posts_minimax += 1
        assert isinstance(kwargs["json"], dict)
        return resposta(corpo)
    return post


def _get_seq(contador, sequencia):
    """Cada item: status int (corpo de imagem) ou excecao a levantar."""
    def get(url, **kwargs):
        contador.gets.append((url, kwargs.get("timeout")))
        item = sequencia.pop(0)
        if isinstance(item, Exception):
            raise item
        return resposta(content=imagem(), status=item)
    return get


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_runware_get_transitorio_repete_e_conta(monkeypatch, tmp_path, status):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [status, 200]))
    with custo.execucao(tmp_path / "ep"):
        assert minimax.gerar_imagem("p", str(tmp_path / "a.png")) == "runware"
        assert custo.contagens() == {"runware": 3}
    assert contador.posts_runware == 1
    assert contador.gets == [(URL_RUNWARE, 180), (URL_RUNWARE, 180)]
    with Image.open(tmp_path / "a.png") as im:
        im.verify()


@pytest.mark.parametrize("erro", [requests.Timeout("timeout"), requests.ConnectionError("queda")])
def test_runware_get_transporte_transitorio_repete(monkeypatch, tmp_path, erro):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [erro, 200]))
    with custo.execucao(tmp_path / "ep"):
        assert minimax.gerar_imagem("p", str(tmp_path / "a.png")) == "runware"
        assert custo.contagens() == {"runware": 3}
    assert contador.posts_runware == 1
    assert len(contador.gets) == 2


def test_minimax_get_transitorio_repete_e_conta(monkeypatch, tmp_path):
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_minimax(
        contador, {"images": [URL_MINIMAX]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [503, 200]))
    with custo.execucao(tmp_path / "ep"):
        assert minimax.gerar_imagem("p", str(tmp_path / "a.png")) == "minimax"
        assert custo.contagens() == {"minimax": 3}
    assert contador.posts_minimax == 1
    assert contador.gets == [(URL_MINIMAX, 180), (URL_MINIMAX, 180)]


@pytest.mark.parametrize("status", [400, 403, 404])
def test_runware_get_permanente_nao_repete_nem_troca_de_provedor(monkeypatch, tmp_path, status):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    _sem_pixabay(monkeypatch)
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [status]))
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    assert contador.posts_runware == 1
    assert contador.posts_minimax == 0
    assert len(contador.gets) == 1
    assert not (tmp_path / "a.png").exists()


@pytest.mark.parametrize("status", [400, 403, 404])
def test_minimax_get_permanente_nao_cai_no_pixabay(monkeypatch, tmp_path, status):
    _sem_pixabay(monkeypatch)
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_minimax(
        contador, {"images": [URL_MINIMAX]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [status]))
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    assert contador.posts_minimax == 1
    assert len(contador.gets) == 1
    assert not (tmp_path / "a.png").exists()


def test_get_redirecionado_e_tratado_como_permanente(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [302]))
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    assert contador.posts_runware == 1
    assert len(contador.gets) == 1


@pytest.mark.parametrize("status", [500, 503])
def test_runware_get_esgotado_nao_repete_post_nem_aciona_minimax(monkeypatch, tmp_path, status):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    _sem_pixabay(monkeypatch)
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [status, status, status]))
    with custo.execucao(tmp_path / "ep", limite=10):
        with pytest.raises(minimax.DownloadImagemFalhou):
            minimax.gerar_imagem("p", str(tmp_path / "a.png"))
        assert custo.contagens() == {"runware": 4}
    assert contador.posts_runware == 1
    assert contador.posts_minimax == 0
    assert [url for url, _ in contador.gets] == [URL_RUNWARE] * 3
    assert not (tmp_path / "a.png").exists()


def test_minimax_get_esgotado_nao_cai_no_pixabay(monkeypatch, tmp_path):
    _sem_pixabay(monkeypatch)
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_minimax(
        contador, {"images": [URL_MINIMAX]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [500, 500, 500]))
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    assert contador.posts_minimax == 1
    assert len(contador.gets) == 3
    assert not (tmp_path / "a.png").exists()


def test_ssl_nao_repete(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(
        contador, [requests.exceptions.SSLError("certificado")]))
    with pytest.raises(minimax.DownloadImagemFalhou) as erro:
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    assert "SSL" in str(erro.value)
    assert contador.posts_runware == 1
    assert len(contador.gets) == 1


def test_conexao_esgotada_para_em_tres_gets(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(
        contador, [requests.ConnectionError("queda")] * 3))
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    assert contador.posts_runware == 1
    assert len(contador.gets) == 3


def test_timeout_esgotado_uma_postagem_tres_gets_sem_vazar_url(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    from dramamuse import recuperacao

    assinatura = "assinatura-secreta-do-timeout"
    url = f"https://fixture.invalid/img.jpg?X-Amz-Signature={assinatura}&Expires=1"
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": url, "cost": 0.001}]}))

    def get(url_pedido, **kwargs):
        contador.gets.append((url_pedido, kwargs.get("timeout")))
        raise requests.Timeout(f"timeout em {url_pedido}")

    monkeypatch.setattr(requests, "get", get)
    assert issubclass(minimax.DownloadImagemFalhou, recuperacao.Permanente)
    pasta = tmp_path / "ep"
    with pytest.raises(minimax.DownloadImagemFalhou) as erro:
        recuperacao.executar(
            str(pasta), "imagens",
            lambda: minimax.gerar_imagem("p", str(tmp_path / "a.png")),
        )
    texto = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert assinatura not in texto
    assert assinatura not in str(erro.value)
    assert "Timeout" in str(erro.value)
    assert "URL=***" in str(erro.value)
    # Permanente: a etapa nao e retentada nem conta tentativa nova.
    assert recuperacao.carregar(str(pasta))["tentativas"]["imagens"] == 0
    assert contador.posts_runware == 1
    assert contador.posts_minimax == 0
    assert len(contador.gets) == 3
    assert [url_pedido for url_pedido, _ in contador.gets] == [url] * 3
    assert not (tmp_path / "a.png").exists()


def test_runware_bytes_invalidos_nao_repete_nem_troca_provedor(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    _sem_pixabay(monkeypatch)
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))

    def get(url, **kwargs):
        contador.gets.append((url, kwargs.get("timeout")))
        return resposta(content=b"invalida")

    monkeypatch.setattr(requests, "get", get)
    destino = tmp_path / "a.png"
    destino.write_bytes(imagem())
    antes = destino.read_bytes()
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("p", str(destino))
    assert contador.posts_runware == 1
    assert contador.posts_minimax == 0
    assert len(contador.gets) == 1
    assert destino.read_bytes() == antes
    assert list(tmp_path.iterdir()) == [destino]


def test_custo_runware_conta_uma_vez_mesmo_com_get_repetido(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.0012}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [503, 200]))
    conta = {"teto_usd": None, "real_usd": 0.0, "estimado_usd": 0.0, "imagens": {}}
    minimax._gerar_runware("p", str(tmp_path / "a.png"), key="runware-fixture",
                           model="runware:400@2", custo=conta)
    assert conta["real_usd"] == pytest.approx(0.0012)
    assert conta["estimado_usd"] == 0.0
    assert set(conta["imagens"]) == {"a.png"}
    assert conta["imagens"]["a.png"]["real_usd"] == pytest.approx(0.0012)
    assert len(contador.gets) == 2


def test_custo_runware_e_do_post_mesmo_sem_download(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [403]))
    conta = {"teto_usd": None, "real_usd": 0.0, "estimado_usd": 0.0, "imagens": {}}
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax._gerar_runware("p", str(tmp_path / "a.png"), key="runware-fixture",
                               model="runware:400@2", custo=conta)
    assert conta["real_usd"] == pytest.approx(0.001)
    assert conta["estimado_usd"] == 0.0
    assert set(conta["imagens"]) == {"a.png"}


def test_orcamento_conta_cada_get_e_para_ao_esgotar(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [503, 503]))
    with custo.execucao(tmp_path / "ep", limite=2):
        with pytest.raises(custo.OrcamentoEsgotado):
            minimax.gerar_imagem("p", str(tmp_path / "a.png"))
        assert custo.contagens() == {"runware": 2}
    assert contador.posts_runware == 1
    assert len(contador.gets) == 1


def test_orcamento_cobre_tres_gets_e_sucesso(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]}))
    monkeypatch.setattr(requests, "get", _get_seq(contador, [503, 503, 200]))
    with custo.execucao(tmp_path / "ep", limite=4):
        assert minimax.gerar_imagem("p", str(tmp_path / "a.png")) == "runware"
        assert custo.contagens() == {"runware": 4}
    assert contador.posts_runware == 1
    assert len(contador.gets) == 3


def test_prompt_suavizado_com_download_falho_nao_aciona_outro_modelo(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    _sem_pixabay(monkeypatch)
    contador = Contador()
    recusa = {"errors": [{"code": "sensitiveContentDetected",
                          "message": "prompt bloqueado"}]}

    def post(url, **kwargs):
        contador.posts_runware += 1
        if contador.posts_runware == 1:
            return resposta(recusa, status=400)
        return resposta({"data": [{"imageURL": URL_RUNWARE, "cost": 0.001}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", _get_seq(contador, [403]))
    with pytest.raises(minimax.DownloadImagemFalhou):
        minimax.gerar_imagem("a teenage boy in the dark, no nudity",
                             str(tmp_path / "a.png"))
    assert contador.posts_runware == 2
    assert contador.posts_minimax == 0
    assert len(contador.gets) == 1
    assert "prompt suavizado" in capsys.readouterr().out


def test_url_assinada_nao_vaza_no_erro_de_download(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    assinatura = "assinatura-secreta-do-bucket"
    url = f"https://fixture.invalid/img.jpg?X-Amz-Signature={assinatura}&Expires=1"
    contador = Contador()
    monkeypatch.setattr(requests, "post", _post_runware(
        contador, {"data": [{"imageURL": url, "cost": 0.001}]}))

    def get(url_pedido, **kwargs):
        contador.gets.append((url_pedido, kwargs.get("timeout")))
        return resposta(status=403, url=url_pedido)

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(minimax.DownloadImagemFalhou) as erro:
        minimax.gerar_imagem("p", str(tmp_path / "a.png"))
    texto = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert assinatura not in texto
    assert assinatura not in str(erro.value)
    assert "HTTP 403" in str(erro.value)
    assert contador.posts_runware == 1
    assert len(contador.gets) == 1


def test_tentar_gerar_imagem_propaga_download_falhou_sem_minimax(monkeypatch, tmp_path):
    from dramamuse import remotion_m4

    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)

    def runware_falhou(*a, **k):
        raise minimax.DownloadImagemFalhou(
            "download runware recusado (HTTP 403) URL=***")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", runware_falhou)

    def minimax_proibido(*a, **k):
        raise AssertionError(
            "MiniMax proibido: falha de download nao vira fallback pago")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", minimax_proibido)
    destino = tmp_path / "asset.png"
    anteriores = imagem()
    destino.write_bytes(anteriores)

    with pytest.raises(minimax.DownloadImagemFalhou):
        remotion_m4._tentar_gerar_imagem("p", destino, "1:1")
    assert destino.read_bytes() == anteriores
