"""Contrato Runware e fallbacks: somente respostas HTTP locais."""
import io
import traceback
from uuid import UUID

import pytest
import requests
from PIL import Image

from dramamuse import custo, minimax, verificar


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    for nome in ("RUNWARE_API_KEY", "RUNWARE_MODEL", "RUNWARE_FALLBACK_MODEL", "RUNWARE_BASE"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("MINIMAX_API_KEY", "minimax-fixture")

    def proibida(*a, **k):
        raise AssertionError("rede externa proibida")

    monkeypatch.setattr(requests.sessions.Session, "request", proibida)


def resposta(corpo=None, content=b"", status=200):
    r = requests.Response()
    r.status_code = status
    r.url = "https://fixture.invalid"
    r.json = lambda: corpo
    r._content = content
    return r


def imagem():
    out = io.BytesIO()
    Image.new("RGB", (3, 5)).save(out, format="JPEG")
    return out.getvalue()


@pytest.mark.parametrize("seed", [None, 0, -1, 23])
def test_runware_primario_payload_e_download(monkeypatch, tmp_path, seed):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append((url, kwargs))
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    downloads = []
    monkeypatch.setattr(requests, "get", lambda url, **k: (
        downloads.append((url, k)) or resposta(content=imagem())))
    destino = tmp_path / "imagem.png"
    with custo.execucao(tmp_path / "ep"):
        assert minimax.gerar_imagem("x" * 2100, str(destino), seed=seed) == "runware"
        assert custo.contagens() == {"runware": 2}
    url, opcoes = pedidos[0]
    assert url == "https://api.runware.ai/v1"
    assert opcoes["headers"] == {"Authorization": "Bearer runware-fixture"}
    payload = opcoes["json"][0]
    assert UUID(payload.pop("taskUUID")).version == 4
    assert payload == {"taskType": "imageInference", "positivePrompt": "x" * 2000,
                       "model": "runware:400@2", "width": 768, "height": 1344,
                       "numberResults": 1, "outputFormat": "JPG", "outputType": "URL",
                       **({"seed": seed} if seed and seed > 0 else {})}
    assert downloads[0][0] == "https://fixture.invalid/image.jpg"
    assert downloads[0][1]["timeout"] == 180
    with Image.open(destino) as im:
        im.verify()


@pytest.mark.parametrize("falhas,esperada", [(1, "runware"), (2, "minimax")])
def test_fallbacks_em_ordem(monkeypatch, tmp_path, falhas, esperada):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    modelos = []

    def post(url, **kwargs):
        payload = kwargs["json"]
        model = payload[0]["model"] if isinstance(payload, list) else payload["model"]
        modelos.append(model)
        if len(modelos) <= falhas:
            return resposta(status=503)
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]}
                        if isinstance(payload, list) else {"images": ["https://fixture.invalid/image.jpg"]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png")) == esperada
    assert modelos == ["runware:400@2", "runware:400@4"] + (["image-01"] if falhas == 2 else [])


def test_runware_configuravel_sem_minimax(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    monkeypatch.setenv("RUNWARE_MODEL", "modelo-primario")
    monkeypatch.setenv("RUNWARE_FALLBACK_MODEL", "modelo-reserva")
    monkeypatch.setenv("RUNWARE_BASE", "https://fixture.invalid/v1")
    pedidos = []

    def post(url, **k):
        pedidos.append((url, k["json"][0]["model"]))
        if len(pedidos) == 1:
            return resposta({"errors": [{"message": "falha"}]})
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png")) == "runware"
    assert pedidos == [("https://fixture.invalid/v1", "modelo-primario"),
                       ("https://fixture.invalid/v1", "modelo-reserva")]
    custo.preflight(cache_roteiro=True, cache_julgamento=True)


@pytest.mark.parametrize("tipo", ["corpo", "conexao", "download"])
def test_falhas_runware_redigem_segredo(monkeypatch, tmp_path, capsys, tipo):
    segredo = "runware-credencial-ficticia"
    monkeypatch.setenv("RUNWARE_API_KEY", segredo)
    monkeypatch.delenv("MINIMAX_API_KEY")

    def post(*a, **k):
        if tipo == "conexao":
            raise requests.ConnectionError(segredo)
        return resposta({"errors": [{"message": segredo}]} if tipo == "corpo" else
                        {"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    def get(*a, **k):
        falha = resposta(status=403)
        falha.url = f"https://fixture.invalid/{segredo}"
        return falha

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(RuntimeError) as erro:
        minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"))
    assert segredo not in "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert segredo not in capsys.readouterr().out


@pytest.mark.parametrize("origens,ok", [(["runware"], True), (["minimax"], True),
    (["runware", "minimax"], True), (["runware", "pixabay"], False), (["placeholder"], False)])
def test_origens_publicaveis(origens, ok):
    checagem = verificar._checar_imagens([f"imagem-{i}.png" for i in range(len(origens))],
                                        {"imagens": origens})
    assert checagem.ok is ok
    assert verificar.ORIGEM_PUBLICAVEL == "minimax"


def test_orcamento_esgotado_nao_tenta_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(status=503))
    with custo.execucao(tmp_path / "ep", limite=1):
        with pytest.raises(custo.OrcamentoEsgotado):
            minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"))
        assert custo.contagens() == {"runware": 1}


def test_download_invalido_preserva_destino(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(
        {"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]}))
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=b"invalida"))
    destino = tmp_path / "imagem.png"
    destino.write_bytes(imagem())
    antes = destino.read_bytes()
    with pytest.raises(RuntimeError):
        minimax.gerar_imagem("prompt", str(destino))
    assert destino.read_bytes() == antes
    assert list(tmp_path.iterdir()) == [destino]


@pytest.mark.parametrize("chave", [None, "", "   "])
def test_sem_runware_preserva_minimax(monkeypatch, tmp_path, chave):
    if chave is not None:
        monkeypatch.setenv("RUNWARE_API_KEY", chave)
    chamadas = []
    monkeypatch.setattr(minimax, "_gerar_minimax", lambda *a, **k: chamadas.append((a, k)))
    referencia = [{"type": "character", "image_file": "https://fixture.invalid/ref.jpg"}]
    assert minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"), seed=23,
                                subject_reference=referencia) == "minimax"
    assert chamadas[0][1] == {"seed": 23, "subject_reference": referencia}


def test_dry_run_nao_chama_runware(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    assert minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"), dry_run=True) == "placeholder"
