"""Contrato Runware e fallbacks: somente respostas HTTP locais."""
import base64
import io
import json
import threading
import time
import traceback
from uuid import UUID

import pytest
import requests
from PIL import Image

from dramamuse import custo, minimax, verificar


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    for nome in ("RUNWARE_API_KEY", "RUNWARE_API_KEY_2", "RUNWARE_MODEL",
                 "RUNWARE_FALLBACK_MODEL", "RUNWARE_BASE"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(minimax, "_indice_runware", 0)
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
                       "includeCost": True,
                       **({"seed": seed} if seed and seed > 0 else {})}
    assert downloads[0][0] == "https://fixture.invalid/image.jpg"
    assert downloads[0][1]["timeout"] == 180
    with Image.open(destino) as im:
        im.verify()


def test_runware_manda_negative_prompt_so_quando_informado(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))

    assert minimax.gerar_imagem("prompt", str(tmp_path / "sem.png")) == "runware"
    assert "negativePrompt" not in pedidos[0]
    assert minimax.gerar_imagem(
        "prompt", str(tmp_path / "com.png"),
        negativo="phone, screen") == "runware"
    assert pedidos[1]["negativePrompt"] == "phone, screen"
    assert pedidos[1]["positivePrompt"] == "prompt"


@pytest.mark.parametrize("negativo", [None, ""])
def test_runware_sem_negativo_nao_manda_negative_prompt(monkeypatch, tmp_path, negativo):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"),
                                negativo=negativo) == "runware"
    assert "negativePrompt" not in pedidos[0]


def test_runware_negative_prompt_respeita_o_teto_de_2000(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"),
                         negativo="phone, " + "x" * 2100)
    assert pedidos[0]["negativePrompt"] == ("phone, " + "x" * 2100)[:2000]


def test_modelo_travado_tambem_recebe_o_negative_prompt(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem(
        "prompt", str(tmp_path / "imagem.png"), model="runware:400@2",
        negativo="phone") == "runware"
    assert pedidos[0]["negativePrompt"] == "phone"


def test_runware_devolve_custo_e_respeita_dimensoes(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg",
                                   "cost": 0.031}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    custo_runware = {}
    minimax._gerar_runware("prompt", str(tmp_path / "arte.jpg"), key="runware-fixture",
                           model="runware:400@2", seed=4242, custo=custo_runware,
                           width=512, height=896)
    assert custo_runware == {"usd": 0.031}
    assert (pedidos[0]["width"], pedidos[0]["height"]) == (512, 896)
    assert pedidos[0]["includeCost"] is True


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


def resposta_bytes(conteudo: bytes, status: int):
    """Response real: json() le o corpo, sem override do metodo."""
    http = requests.Response()
    http.status_code = status
    http.reason = "Bad Request"
    http.url = "https://fixture.invalid/v1"
    http.encoding = "utf-8"
    http._content = conteudo
    return http


def test_http_400_json_preserva_diagnostico_e_redige_mensagem(monkeypatch, tmp_path):
    segredo = "runware-credencial-ficticia"
    monkeypatch.setenv("RUNWARE_API_KEY", segredo)
    monkeypatch.delenv("MINIMAX_API_KEY")
    corpo = {"errors": [{
        "code": "invalidProviderContent",
        "message": f"prompt recusado {segredo}",
        "taskUUID": "11111111-1111-4111-8111-111111111111",
        "parameter": "positivePrompt",
        "documentation": "NAO_INCLUIR_CAMPO_EXTRA",
        "taskType": "imageInference",
    }]}
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta_bytes(json.dumps(corpo).encode(), 400))
    with pytest.raises(RuntimeError) as erro:
        minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"))
    texto = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert "400" in texto
    assert "invalidProviderContent" in texto
    assert "11111111-1111-4111-8111-111111111111" in texto
    assert "positivePrompt" in texto
    assert segredo not in texto
    assert "***" in texto
    assert "NAO_INCLUIR_CAMPO_EXTRA" not in texto
    assert "imageInference" not in texto


@pytest.mark.parametrize("conteudo,marca", [
    (b"corpo-cru-nao-json", "JSON invalido"),
    (json.dumps({"error": "NAO_INCLUIR_CORPO"}).encode(), "sem errors"),
])
def test_http_400_sem_diagnostico_nao_despeja_corpo(monkeypatch, tmp_path, conteudo, marca):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta_bytes(conteudo, 400))
    with pytest.raises(RuntimeError) as erro:
        minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"))
    texto = str(erro.value)
    assert "400" in texto
    assert marca in texto
    assert b"corpo-cru-nao-json".decode() not in texto
    assert "NAO_INCLUIR_CORPO" not in texto


def _limite_concorrencia(task_uuid: str) -> requests.Response:
    corpo = {"errors": [{
        "code": "concurrentRequestLimitExceeded",
        "message": (
            "Insufficient available balance. 1.8 credits are currently "
            "reserved for requests in progress, and this request needs "
            "0.1587 credits. Please wait"
        ),
        "taskUUID": task_uuid,
    }]}
    return resposta_bytes(json.dumps(corpo).encode(), 400)


def test_quatro_inferencias_completam_sem_sobrepor(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    estado = {"ativos": 0, "pico": 0, "recusas": 0, "modelos": []}
    mu = threading.Lock()
    primeiro_dentro = threading.Event()
    liberar = threading.Event()
    segurou = {"feito": False}
    partida = threading.Barrier(4)

    def post(url, **kwargs):
        item = kwargs["json"][0]
        with mu:
            estado["ativos"] += 1
            estado["pico"] = max(estado["pico"], estado["ativos"])
            sobrepoe = estado["ativos"] > 1
            if sobrepoe:
                estado["ativos"] -= 1
                estado["recusas"] += 1
            else:
                estado["modelos"].append(item["model"])
        if sobrepoe:
            return _limite_concorrencia(item["taskUUID"])
        with mu:
            segurar = not segurou["feito"]
            segurou["feito"] = True
        if segurar:
            primeiro_dentro.set()
            if not liberar.wait(timeout=2):
                raise AssertionError("agendamento da primeira inferencia expirou")
        with mu:
            estado["ativos"] -= 1
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    origens = [None] * 4
    erros = []

    def trabalhar(indice):
        try:
            partida.wait(timeout=2)
            destino = tmp_path / f"imagem-{indice}.png"
            origens[indice] = minimax.gerar_imagem(f"cena {indice}", str(destino))
        except Exception as erro:
            erros.append(f"{type(erro).__name__}: {erro}")

    fios = [threading.Thread(target=trabalhar, args=(indice,)) for indice in range(4)]
    try:
        for fio in fios:
            fio.start()
        assert primeiro_dentro.wait(timeout=2)
        prazo = time.monotonic() + 1
        while time.monotonic() < prazo:
            with mu:
                if estado["recusas"] >= 3:
                    break
            liberar.wait(timeout=0.01)
        liberar.set()
        for fio in fios:
            fio.join(timeout=2)
            assert not fio.is_alive()
    finally:
        liberar.set()
        for fio in fios:
            fio.join(timeout=2)
    assert erros == []
    assert origens == ["runware"] * 4
    assert estado["pico"] == 1
    assert estado["recusas"] == 0
    assert estado["modelos"] == ["runware:400@2"] * 4
    for indice in range(4):
        with Image.open(tmp_path / f"imagem-{indice}.png") as im:
            im.verify()


def test_falha_http_libera_a_inferencia_seguinte(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    chamadas = {"n": 0}
    monkeypatch.setattr(time, "sleep", lambda _: None)

    def post(url, **kwargs):
        chamadas["n"] += 1
        if chamadas["n"] <= 3:
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    with pytest.raises(minimax.RunwareOcupada) as erro:
        minimax.gerar_imagem("prompt", str(tmp_path / "ruim.png"))
    assert chamadas["n"] == 3
    assert "concurrentRequestLimitExceeded" in str(erro.value)
    caixa = {}

    def seguinte():
        caixa["origem"] = minimax.gerar_imagem("prompt", str(tmp_path / "boa.png"))

    fio = threading.Thread(target=seguinte)
    fio.start()
    fio.join(timeout=2)
    assert not fio.is_alive()
    assert caixa["origem"] == "runware"
    with Image.open(tmp_path / "boa.png") as im:
        im.verify()


def test_orcamento_esgotado_nao_prende_a_inferencia_seguinte(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(status=503))
    with custo.execucao(tmp_path / "ep", limite=1):
        with pytest.raises(custo.OrcamentoEsgotado):
            minimax.gerar_imagem("prompt", str(tmp_path / "a.png"))
        assert custo.contagens() == {"runware": 1}
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(
        {"data": [{"imageURL": "https://fixture.invalid/image.jpg"}]}))
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    caixa = {}

    def seguinte():
        with custo.execucao(tmp_path / "ep2", limite=4):
            caixa["origem"] = minimax.gerar_imagem("prompt", str(tmp_path / "b.png"))

    fio = threading.Thread(target=seguinte)
    fio.start()
    fio.join(timeout=2)
    assert not fio.is_alive()
    assert caixa["origem"] == "runware"


def test_minimax_permanece_paralelo(monkeypatch, tmp_path):
    barreira = threading.Barrier(4)

    def post(url, **kwargs):
        assert isinstance(kwargs["json"], dict)
        barreira.wait(timeout=2)
        return resposta({"images": ["https://fixture.invalid/image.jpg"]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    origens = [None] * 4
    erros = []

    def trabalhar(indice):
        try:
            origens[indice] = minimax.gerar_imagem("prompt", str(tmp_path / f"m-{indice}.png"))
        except Exception as erro:
            erros.append(f"{type(erro).__name__}: {erro}")

    fios = [threading.Thread(target=trabalhar, args=(indice,)) for indice in range(4)]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(timeout=2)
        assert not fio.is_alive()
    assert erros == []
    assert origens == ["minimax"] * 4


PROMPT_DO_PROBLEMA = (
    "Close-up of the teenage boy's tense face in the dark with eyelids tightly shut "
    "as a monstrous shadow hovers directly above him, American people and setting, "
    "fully clothed, no nudity, no text, no letters")

PROMPT_COM_IDADE = (
    "Close-up of the 16-year-old teenage boy's tense face in the dark, American people "
    "and setting, fully clothed, no nudity, no text, no letters")


def _recusa_sensivel():
    corpo = {"errors": [{
        "code": "sensitiveContentDetected",
        "parameter": "positivePrompt",
        "message": "Request blocked. The prompt was flagged",
        "taskUUID": "11111111-1111-4111-8111-111111111111",
    }]}
    return resposta_bytes(json.dumps(corpo).encode(), 400)


def test_suavizar_prompt_tira_menor_e_nudez_e_preserva_o_resto():
    assert minimax.suavizar_prompt(PROMPT_DO_PROBLEMA) == (
        "Close-up of the young man's tense face in the dark with eyelids tightly shut "
        "as a monstrous shadow hovers directly above him, American people and setting, "
        "no text, no letters")


def test_modelo_travado_repete_uma_vez_com_prompt_suavizado(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        if len(pedidos) == 1:
            return _recusa_sensivel()
        return resposta({"data": [{"imageURL": "https://fixture.invalid/image.jpg",
                                   "cost": 0.001}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    destino = tmp_path / "imagem.png"
    assert minimax.gerar_imagem(PROMPT_COM_IDADE, str(destino),
                                model="runware:400@2") == "runware"
    assert len(pedidos) == 2
    assert pedidos[0]["positivePrompt"] == PROMPT_COM_IDADE
    suavizado = pedidos[1]["positivePrompt"]
    assert "no nudity" not in suavizado
    assert "16-year-old" not in suavizado
    assert "boy" not in suavizado.lower()
    assert "no text, no letters" in suavizado
    assert "Runware recusou o prompt (sensitiveContentDetected); tentando de novo " \
           "com o prompt suavizado" in capsys.readouterr().out
    with Image.open(destino) as im:
        im.verify()


def test_recusa_nas_duas_levanta_e_nao_repete_seis_vezes(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos, pausas = [], []
    monkeypatch.setattr(time, "sleep", pausas.append)

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return _recusa_sensivel()

    monkeypatch.setattr(requests, "post", post)
    destino = tmp_path / "imagem.png"
    with pytest.raises(minimax.RunwarePromptRecusado) as erro:
        minimax.gerar_imagem(PROMPT_COM_IDADE, str(destino), model="runware:400@2")
    assert "sensitiveContentDetected" in str(erro.value)
    assert erro.value.response is not None and erro.value.response.status_code == 400
    assert len(pedidos) == 2
    assert pausas == []
    assert not destino.exists()


def test_400_com_outro_code_nao_repete_suavizado(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        corpo = {"errors": [{"code": "invalidModel", "parameter": "model",
                             "message": "modelo inexistente"}]}
        return resposta_bytes(json.dumps(corpo).encode(), 400)

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(requests.HTTPError) as erro:
        minimax.gerar_imagem(PROMPT_COM_IDADE, str(tmp_path / "imagem.png"),
                             model="runware:400@2")
    assert not isinstance(erro.value, minimax.RunwarePromptRecusado)
    assert len(pedidos) == 1
    assert pedidos[0]["positivePrompt"] == PROMPT_COM_IDADE


def test_suavizar_prompt_so_troca_palavra_inteira_e_cobre_teenage():
    prompt_seguro = (
        "Skid marks outside a canteen at thirteen minutes past midnight, "
        "kidney-shaped puddle, boyfriend and girlfriend in childhood hallway")
    assert minimax.suavizar_prompt(prompt_seguro) == prompt_seguro
    assert minimax.suavizar_prompt("A teenage figure in a dark corridor") == (
        "A young figure in a dark corridor")


def test_recusa_sem_nada_para_suavizar_nao_repete(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []
    prompt = "Empty dark corridor, woodcut style, no text, no letters"

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return _recusa_sensivel()

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(minimax.RunwarePromptRecusado):
        minimax.gerar_imagem(prompt, str(tmp_path / "imagem.png"), model="runware:400@2")
    assert len(pedidos) == 1


def test_recusa_com_duas_contas_nao_tenta_outra_conta_nem_espera_ocupada(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    esperas, chamadas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post_direto(url, **kwargs):
        chamadas.append((kwargs["headers"]["Authorization"], kwargs["json"][0]["positivePrompt"]))
        if len(chamadas) == 1:
            return _recusa_sensivel()
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post_direto)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem(PROMPT_COM_IDADE, str(tmp_path / "imagem-a.png"),
                                model="runware:400@2") == "runware"
    assert esperas == []
    assert [conta for conta, _ in chamadas] == [f"Bearer {CHAVE_1}", f"Bearer {CHAVE_1}"]
    assert chamadas[0][1] == PROMPT_COM_IDADE
    assert chamadas[1][1] == minimax.suavizar_prompt(PROMPT_COM_IDADE)

    chamadas.clear()

    def post_ocupada_depois_recusa(url, **kwargs):
        chamadas.append((kwargs["headers"]["Authorization"], kwargs["json"][0]["positivePrompt"]))
        if len(chamadas) == 1:
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        if len(chamadas) == 2:
            return _recusa_sensivel()
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post_ocupada_depois_recusa)
    assert minimax.gerar_imagem(PROMPT_COM_IDADE, str(tmp_path / "imagem-b.png"),
                                model="runware:400@2") == "runware"
    assert esperas == []
    assert len(chamadas) == 3
    assert chamadas[0][1] == PROMPT_COM_IDADE
    assert chamadas[1][1] == PROMPT_COM_IDADE
    assert chamadas[2][1] == minimax.suavizar_prompt(PROMPT_COM_IDADE)


def test_laco_de_modelos_repete_suavizado_e_propaga_orcamento(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    pedidos = []

    def post(url, **kwargs):
        pedidos.append((kwargs["json"][0]["model"], kwargs["json"][0]["positivePrompt"]))
        if len(pedidos) == 1:
            return _recusa_sensivel()
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem(PROMPT_COM_IDADE, str(tmp_path / "a.png")) == "runware"
    assert [m for m, _ in pedidos] == ["runware:400@2", "runware:400@2"]
    assert pedidos[1][1] == minimax.suavizar_prompt(PROMPT_COM_IDADE)

    pedidos.clear()
    with custo.execucao(tmp_path / "ep", limite=1):
        with pytest.raises(custo.OrcamentoEsgotado):
            minimax.gerar_imagem(PROMPT_COM_IDADE, str(tmp_path / "b.png"))
        assert custo.contagens() == {"runware": 1}
    assert len(pedidos) == 1


def test_http_400_preserva_uuid_com_mensagem_longa(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY")
    uuid = "11111111-1111-4111-8111-111111111111"
    corpo = {"errors": [{"code": "c" * 160, "message": "m" * 1000,
                         "taskUUID": uuid, "parameter": "positivePrompt"}]}
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta_bytes(json.dumps(corpo).encode(), 400))
    with pytest.raises(RuntimeError) as erro:
        minimax.gerar_imagem("prompt", str(tmp_path / "imagem.png"))
    assert uuid in str(erro.value)
    assert "runware:400@4" in str(erro.value)


def test_gerar_imagem_encaminha_custo_real_runware(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta({
        "data": [{"imageURL": "https://fixture.invalid/image.jpg", "cost": 0.0012}]}))
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    custo_real = {}
    minimax.gerar_imagem("prompt", str(tmp_path / "imagem.jpg"),
                         model="runware:400@2", custo=custo_real)
    assert custo_real == {"usd": 0.0012}


def test_teto_runware_soma_reais_e_bloqueia_antes_da_proxima(monkeypatch, tmp_path):
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture')
    pedidos = []
    def post(*args, **kwargs):
        pedidos.append(kwargs['json'][0])
        return resposta({'data': [{'imageURL': 'https://fixture.invalid/img', 'cost': 0.001}]})
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: resposta(content=imagem()))
    conta = {'teto_usd': 0.002, 'real_usd': 0.0, 'estimado_usd': 0.0, 'imagens': {}}
    for nome in ('a', 'b'):
        minimax.gerar_imagem('p', str(tmp_path / nome), model='runware:400@2', custo=conta)
    with pytest.raises(custo.OrcamentoEsgotado, match='teto'):
        minimax.gerar_imagem('p', str(tmp_path / 'c'), model='runware:400@2', custo=conta)
    assert len(pedidos) == 2 and all(p['includeCost'] for p in pedidos)
    assert conta['real_usd'] == pytest.approx(0.002)
    assert conta['estimado_usd'] == 0
    assert conta['imagens']['a']['real_usd'] == pytest.approx(0.001)


@pytest.mark.parametrize('falha', ['sem_custo', 'timeout'])
def test_teto_runware_conta_estimativa_apos_envio(monkeypatch, tmp_path, falha):
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture')
    pedidos = []
    def post(*args, **kwargs):
        pedidos.append(1)
        if falha == 'timeout':
            raise requests.Timeout('timeout')
        return resposta({'data': [{'imageURL': 'https://fixture.invalid/img'}]})
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: resposta(content=imagem()))
    conta = {'teto_usd': 0.0008, 'real_usd': 0.0, 'estimado_usd': 0.0, 'imagens': {}}
    if falha == 'timeout':
        with pytest.raises(custo.OrcamentoEsgotado, match='teto'):
            minimax.gerar_imagem('p', str(tmp_path / 'a'), custo=conta)
    else:
        minimax.gerar_imagem('p', str(tmp_path / 'a'), custo=conta)
        with pytest.raises(custo.OrcamentoEsgotado, match='teto'):
            minimax.gerar_imagem('p', str(tmp_path / 'b'), custo=conta)
    assert len(pedidos) == 1
    assert conta['estimado_usd'] == pytest.approx(0.0008)
    assert conta['imagens']['a']['estimado_usd'] == pytest.approx(0.0008)


def test_sem_teto_permite_retry_e_contabiliza(monkeypatch, tmp_path):
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture')
    pedidos = []
    def post(*args, **kwargs):
        pedidos.append(1)
        if len(pedidos) == 1:
            raise requests.Timeout('timeout')
        return resposta({'data': [{'imageURL': 'https://fixture.invalid/img', 'cost': 0.001}]})
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: resposta(content=imagem()))
    conta = {'teto_usd': None, 'real_usd': 0.0, 'estimado_usd': 0.0, 'imagens': {}}
    assert minimax.gerar_imagem('p', str(tmp_path / 'a'), custo=conta) == 'runware'
    assert len(pedidos) == 2
    assert conta['real_usd'] == pytest.approx(0.001)
    assert conta['estimado_usd'] == pytest.approx(0.0008)


def test_teto_usa_maior_custo_observado_para_proxima_tentativa(monkeypatch, tmp_path):
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture')
    pedidos = []
    def post(*args, **kwargs):
        pedidos.append(1)
        return resposta({'data': [{'imageURL': 'https://fixture.invalid/img', 'cost': 0.001}]})
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: resposta(content=imagem()))
    conta = {'teto_usd': 0.00185, 'real_usd': 0.0, 'estimado_usd': 0.0, 'imagens': {}}
    minimax.gerar_imagem('p', str(tmp_path / 'a'), model='runware:400@2', custo=conta)
    with pytest.raises(custo.OrcamentoEsgotado, match='teto'):
        minimax.gerar_imagem('p', str(tmp_path / 'b'), model='runware:400@2', custo=conta)
    assert len(pedidos) == 1


def test_reserva_do_piloto_espera_e_tenta_mesmo_modelo(monkeypatch, tmp_path):
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture')
    pedidos, esperas = [], []
    monkeypatch.setattr(time, 'sleep', esperas.append)
    def post(*args, **kwargs):
        pedido = kwargs['json'][0]
        pedidos.append(pedido.copy())
        if len(pedidos) == 1:
            return _limite_concorrencia(pedido['taskUUID'])
        return resposta({'data': [{'imageURL': 'https://fixture.invalid/img', 'cost': 0.00078}]})
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: resposta(content=imagem()))
    conta = {'teto_usd': 0.025, 'real_usd': 0.01716, 'estimado_usd': 0.00169,
             'imagens': {}, 'maior_custo_usd': 0.00169}
    assert minimax.gerar_imagem('p', str(tmp_path / 'imagem-16.png'),
                                model='runware:400@2', custo=conta) == 'runware'
    assert len(pedidos) == 2
    assert pedidos[0] == pedidos[1]
    assert esperas == [5]
    assert conta['real_usd'] == pytest.approx(0.01794)
    assert conta['estimado_usd'] == pytest.approx(0.00169)


def test_ocupada_registra_latencia_e_espera_sem_timestamp_no_job(monkeypatch, tmp_path, capsys):
    """A espera da reserva sai medida no stdout: o job.log nao tem timestamp por linha."""
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    relogio = {"agora": 0.0}
    monkeypatch.setattr(minimax, "_agora", lambda: relogio["agora"])

    def dormir(segundos):
        relogio["agora"] += segundos

    monkeypatch.setattr(time, "sleep", dormir)
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0]["taskUUID"])
        if len(pedidos) == 1:
            relogio["agora"] += 0.4  # latencia da resposta recusada
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/img", "cost": 0.001}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    conta = {"teto_usd": 0.025, "real_usd": 0.0, "estimado_usd": 0.0,
             "imagens": {}, "maior_custo_usd": 0.0}
    assert minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"),
                                model="runware:400@2", custo=conta) == "runware"
    saida = capsys.readouterr().out
    assert "aguardando 5s antes da tentativa 2/3" in saida
    assert "requisicoes em 0.4s" in saida
    assert "espera acumulada 0s" in saida
    assert "Runware liberou na tentativa 2 apos 5.4s" in saida
    # Medir nao mexe no recibo: uma imagem paga, sem estimativa.
    assert conta["real_usd"] == pytest.approx(0.001)
    assert conta["estimado_usd"] == 0.0
    assert set(conta["imagens"]) == {"imagem-01.png"}


def test_primeira_tentativa_sem_ocupada_nao_polui_o_log(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(
        {"data": [{"imageURL": "https://fixture.invalid/img"}]}))
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("p", str(tmp_path / "a.png")) == "runware"
    assert "Runware" not in capsys.readouterr().out


def test_erro_http_apos_ocupada_nao_imprime_liberou(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    relogio = {"agora": 0.0}
    monkeypatch.setattr(minimax, "_agora", lambda: relogio["agora"])

    def dormir(segundos):
        relogio["agora"] += segundos

    monkeypatch.setattr(time, "sleep", dormir)
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0]["taskUUID"])
        if len(pedidos) == 1:
            relogio["agora"] += 0.4
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return resposta({"errors": [{"code": "internalError"}]}, status=500)

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(requests.HTTPError):
        minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"), model="runware:400@2")
    saida = capsys.readouterr().out
    assert len(pedidos) == 2
    assert "aguardando 5s antes da tentativa 2/3" in saida
    assert "liberou" not in saida


@pytest.mark.parametrize('falhas', [5, 6])
def test_sobrecarga_429_espera_ate_seis_vezes_sem_trocar_tarefa(monkeypatch, tmp_path, falhas):
    monkeypatch.setenv('RUNWARE_API_KEY', 'runware-fixture')
    pedidos, pausas = [], []
    monkeypatch.setattr(time, 'sleep', pausas.append)
    def post(url, **kwargs):
        pedidos.append(kwargs['json'][0].copy())
        if len(pedidos) <= falhas:
            return resposta({'errors': [{'code': 'serviceOverloaded'}]}, status=429)
        return resposta({'data': [{'imageURL': 'https://fixture.invalid/image.jpg', 'cost': 0.001}]})
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: resposta(content=imagem()))
    destino = tmp_path / 'imagem.png'
    if falhas == 6:
        with pytest.raises(minimax.RunwareOcupada):
            minimax.gerar_imagem('prompt', str(destino), model='runware:400@2')
        assert not destino.exists()
    else:
        assert minimax.gerar_imagem('prompt', str(destino), model='runware:400@2') == 'runware'
        assert destino.exists()
    assert len(pedidos) == 6
    assert pausas == [5, 15, 30, 60, 60]
    assert all(p == pedidos[0] for p in pedidos)


@pytest.mark.parametrize('status,codigo', [(401, 'invalidApiKey'), (402, 'insufficientBalance'), (429, 'otherError')])
def test_erro_sem_sobrecarga_nao_entra_nas_seis_tentativas(monkeypatch, tmp_path, status, codigo):
    monkeypatch.setenv('RUNWARE_API_KEY', 'runware-fixture')
    pedidos, pausas = [], []
    monkeypatch.setattr(time, 'sleep', pausas.append)
    def post(*a, **k):
        pedidos.append(k['json'])
        return resposta({'errors': [{'code': codigo}]}, status=status)
    monkeypatch.setattr(requests, 'post', post)
    with pytest.raises(requests.HTTPError):
        minimax.gerar_imagem('prompt', str(tmp_path / 'imagem.png'), model='runware:400@2')
    assert len(pedidos) == 1
    assert pausas == []


CHAVE_1 = "runware-conta-um-fake"
CHAVE_2 = "runware-conta-dois-fake"


def _imagem_paga():
    return resposta({"data": [{"imageURL": "https://fixture.invalid/img", "cost": 0.001}]})


def test_chaves_runware_ordena_sem_vazias_nem_repetidas(monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", " Bearer conta-um ")
    monkeypatch.setenv("RUNWARE_API_KEY_2", "conta-um")
    assert minimax.chaves_runware() == ("conta-um",)
    monkeypatch.setenv("RUNWARE_API_KEY_2", "conta-dois")
    assert minimax.chaves_runware() == ("conta-um", "conta-dois")
    monkeypatch.setenv("RUNWARE_API_KEY", "   ")
    assert minimax.chaves_runware() == ("conta-dois",)


def test_conta_2_assume_na_hora_quando_a_conta_1_esta_ocupada(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    esperas, contas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if kwargs["headers"]["Authorization"] == f"Bearer {CHAVE_1}":
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    conta = {"teto_usd": 0.025, "real_usd": 0.0, "estimado_usd": 0.0,
             "imagens": {}, "maior_custo_usd": 0.0}
    assert minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"),
                                model="runware:400@2", custo=conta) == "runware"
    assert esperas == []
    assert contas == [f"Bearer {CHAVE_1}", f"Bearer {CHAVE_2}"]
    saida = capsys.readouterr().out
    assert "Runware conta 1 ocupada; tentando a conta 2" in saida
    assert "aguardando" not in saida
    assert conta["real_usd"] == pytest.approx(0.001)
    assert conta["estimado_usd"] == 0.0
    assert set(conta["imagens"]) == {"imagem-01.png"}


def test_so_espera_quando_as_duas_contas_recusam_na_mesma_rodada(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    esperas, contas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if len(contas) <= 2:
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"),
                                model="runware:400@2") == "runware"
    assert esperas == [5]
    # Rodada 1: as duas contas ocupadas; rodada 2: a conta 1 responde.
    assert contas == [f"Bearer {CHAVE_1}", f"Bearer {CHAVE_2}", f"Bearer {CHAVE_1}"]


def test_proxima_imagem_comeca_pela_conta_que_funcionou(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    contas = []

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if kwargs["headers"]["Authorization"] == f"Bearer {CHAVE_1}":
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    for nome in ("a.png", "b.png"):
        assert minimax.gerar_imagem("p", str(tmp_path / nome),
                                    model="runware:400@2") == "runware"
    assert contas == [f"Bearer {CHAVE_1}", f"Bearer {CHAVE_2}", f"Bearer {CHAVE_2}"]


def test_uma_conta_so_mantem_a_espera_e_as_mensagens_atuais(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.delenv("MINIMAX_API_KEY")
    esperas, contas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if len(contas) == 1:
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"),
                                model="runware:400@2") == "runware"
    saida = capsys.readouterr().out
    assert esperas == [5]
    assert contas == [f"Bearer {CHAVE_1}"] * 2
    assert "aguardando 5s antes da tentativa 2/3" in saida
    assert "tentando a conta" not in saida


def test_nenhuma_conta_aparece_no_stdout_nem_na_excecao(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    monkeypatch.setattr(time, "sleep", lambda _: None)

    def post(url, **kwargs):
        task_uuid = kwargs["json"][0]["taskUUID"]
        if kwargs["headers"]["Authorization"] == f"Bearer {CHAVE_2}":
            corpo = {"errors": [{"code": "invalidProviderContent",
                                 "message": f"recusado {CHAVE_2}", "taskUUID": task_uuid}]}
            return resposta_bytes(json.dumps(corpo).encode(), 400)
        return _limite_concorrencia(task_uuid)

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(requests.HTTPError) as erro:
        minimax.gerar_imagem("p", str(tmp_path / "imagem.png"), model="runware:400@2")
    texto = "".join(traceback.format_exception(erro.type, erro.value, erro.tb))
    saida = capsys.readouterr().out
    for chave in (CHAVE_1, CHAVE_2):
        assert chave not in texto
        assert chave not in saida


def test_conta_com_401_passa_a_vez_e_nao_vira_a_preferida(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    monkeypatch.setattr(minimax, "_indice_runware", 1)
    esperas, contas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if kwargs["headers"]["Authorization"] == f"Bearer {CHAVE_2}":
            return resposta({"errors": [{"code": "invalidApiKey"}]}, status=401)
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    for nome in ("a.png", "b.png"):
        assert minimax.gerar_imagem("p", str(tmp_path / nome),
                                    model="runware:400@2") == "runware"
    # A conta 2 recusa na primeira imagem; a conta 1 responde e vira a preferida.
    assert esperas == []
    assert contas == [f"Bearer {CHAVE_2}", f"Bearer {CHAVE_1}", f"Bearer {CHAVE_1}"]
    assert minimax._indice_runware == 0


def test_401_numa_conta_e_a_outra_ocupada_espera_pela_ocupada(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    esperas, contas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if kwargs["headers"]["Authorization"] == f"Bearer {CHAVE_2}":
            return resposta({"errors": [{"code": "invalidApiKey"}]}, status=401)
        if len(contas) <= 2:
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return _imagem_paga()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=imagem()))
    assert minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"),
                                model="runware:400@2") == "runware"
    # Rodada 1: conta 1 ocupada e conta 2 recusa; o 401 nao anula a espera.
    # Rodada 2: a conta 1 responde.
    assert esperas == [5]
    assert contas == [f"Bearer {CHAVE_1}", f"Bearer {CHAVE_2}", f"Bearer {CHAVE_1}"]


def test_esgotamento_com_uma_ocupada_e_outra_401_mantem_diagnostico_ocupada(
        monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", CHAVE_1)
    monkeypatch.setenv("RUNWARE_API_KEY_2", CHAVE_2)
    monkeypatch.delenv("MINIMAX_API_KEY")
    esperas, contas = [], []
    monkeypatch.setattr(time, "sleep", esperas.append)

    def post(url, **kwargs):
        contas.append(kwargs["headers"]["Authorization"])
        if kwargs["headers"]["Authorization"] == f"Bearer {CHAVE_2}":
            return resposta({"errors": [{"code": "invalidApiKey"}]}, status=401)
        return _limite_concorrencia(kwargs["json"][0]["taskUUID"])

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(minimax.RunwareOcupada) as erro:
        minimax.gerar_imagem("p", str(tmp_path / "imagem-01.png"), model="runware:400@2")
    mensagem = str(erro.value)
    saida = capsys.readouterr().out
    assert esperas == [5, 15]
    assert contas == [f"Bearer {CHAVE_1}", f"Bearer {CHAVE_2}"] * 3
    assert "concurrentRequestLimitExceeded" in mensagem
    assert "invalidApiKey" not in mensagem
    assert erro.value.response is not None and erro.value.response.status_code != 401
    assert "Runware conta 2 recusou (HTTP 401)" in saida
    for chave in (CHAVE_1, CHAVE_2):
        assert chave not in mensagem
        assert chave not in saida


@pytest.mark.parametrize("status", [400, 429, 500])
def test_erro_http_runware_nao_soma_estimado_usd(monkeypatch, tmp_path, status):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    monkeypatch.setattr(time, "sleep", lambda *_: None)

    def post(url, **kwargs):
        if status == 429:
            return _limite_concorrencia(kwargs["json"][0]["taskUUID"])
        return resposta({"errors": [{"message": f"http {status}"}]}, status=status)

    monkeypatch.setattr(requests, "post", post)
    conta = {"teto_usd": 0.005, "real_usd": 0.0, "estimado_usd": 0.0, "imagens": {}}
    erro_esperado = minimax.RunwareOcupada if status == 429 else requests.HTTPError
    with pytest.raises(erro_esperado):
        minimax.gerar_imagem(
            "p", str(tmp_path / "imagem-01.png"), model="runware:400@2", custo=conta
        )
    assert conta["estimado_usd"] == 0.0
    assert conta["real_usd"] == 0.0
    assert conta["imagens"] == {}


# --- remocao de fundo dos recortes (BiRefNet) -------------------------------

def _png_rgba(tamanho=(10, 10), caixa=(2, 2, 8, 8), alfa=255):
    im = Image.new("RGBA", tamanho, (0, 0, 0, 0))
    for x in range(caixa[0], caixa[2]):
        for y in range(caixa[1], caixa[3]):
            im.putpixel((x, y), (90, 40, 20, alfa))
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def _png_do_bruto(caminho):
    return base64.b64encode(caminho.read_bytes()).decode()


def test_remover_fundo_runware_payload_custo_e_alfa(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("RUNWARE_BG_MODEL", raising=False)
    pedidos = []

    def post(url, **kwargs):
        pedidos.append((url, kwargs))
        return resposta({"data": [{"imageBase64Data": base64.b64encode(_png_rgba()).decode(),
                                   "cost": 0.0006}]})

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    Image.new("RGB", (10, 10), (255, 255, 255)).save(origem)
    destino = tmp_path / "recorte-alfa.png"
    conta = {}
    minimax.remover_fundo_runware(origem, destino, "runware-fixture", custo=conta)

    url, opcoes = pedidos[0]
    assert url == "https://api.runware.ai/v1"
    assert opcoes["headers"] == {"Authorization": "Bearer runware-fixture"}
    payload = opcoes["json"][0]
    assert UUID(payload.pop("taskUUID")).version == 4
    assert payload == {
        "taskType": "removeBackground",
        "model": "runware:112@5",
        "inputs": {"image": "data:image/png;base64," + _png_do_bruto(origem)},
        "outputFormat": "PNG",
        "outputType": "base64Data",
        "includeCost": True,
    }
    assert conta == {"usd": 0.0006}
    with Image.open(destino) as im:
        assert im.mode == "RGBA"
        assert im.getchannel("A").getbbox() == (2, 2, 8, 8)
    assert destino.read_bytes()


def test_remover_fundo_runware_modelo_configuravel_e_url(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setenv("RUNWARE_BG_MODEL", "modelo-gravado@9")
    pedidos, downloads = [], []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/bg.png",
                                   "cost": 0.0007}]})

    def get(url, **kwargs):
        downloads.append(url)
        return resposta(content=_png_rgba())

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    destino = tmp_path / "alfa.png"
    minimax.remover_fundo_runware(origem, destino, ("runware-fixture",))
    assert pedidos[0]["model"] == "modelo-gravado@9"
    assert pedidos[0]["outputType"] == "base64Data"
    assert downloads == ["https://fixture.invalid/bg.png"]
    with Image.open(destino) as im:
        assert im.mode == "RGBA"


@pytest.mark.parametrize(("png", "marca"), [
    (lambda: _png_rgb(), "sem alfa"),
    (lambda: _png_rgba(alfa=0), "alfa vazio"),
    (lambda: _png_rgba(alfa=100), "alfa vazio"),
    (lambda: _png_rgba(caixa=(0, 0, 10, 10)), "cobre"),
])
def test_remover_fundo_runware_recusa_png_inutil(monkeypatch, tmp_path, png, marca):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")

    def post(url, **kwargs):
        return resposta({"data": [{"imageBase64Data": base64.b64encode(png()).decode()}]})

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    destino = tmp_path / "alfa.png"
    with pytest.raises(RuntimeError, match=marca):
        minimax.remover_fundo_runware(origem, destino, "runware-fixture")
    assert not destino.exists()


def _png_rgb(tamanho=(10, 10)):
    out = io.BytesIO()
    Image.new("RGB", tamanho, (200, 100, 50)).save(out, format="PNG")
    return out.getvalue()


def test_remover_fundo_runware_erro_http_nao_grava(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(
        {"errors": [{"code": "internalError"}]}, status=500))
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    destino = tmp_path / "alfa.png"
    with pytest.raises(requests.HTTPError):
        minimax.remover_fundo_runware(origem, destino, "runware-fixture")
    assert not destino.exists()


def _png_rgba_fundo_fraco(tamanho=(10, 10), caixa=(2, 2, 8, 8),
                          fundo_alfa=2, sujeito_alfa=255):
    """Fundo com alfa fraco (abaixo do limiar) e sujeito opaco."""
    im = Image.new("RGBA", tamanho, (10, 10, 10, fundo_alfa))
    for x in range(caixa[0], caixa[2]):
        for y in range(caixa[1], caixa[3]):
            im.putpixel((x, y), (90, 40, 20, sujeito_alfa))
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def test_remover_fundo_runware_cobertura_ignora_fundo_fraco(monkeypatch, tmp_path):
    # Fundo em alfa 2 nao entra na cobertura medida no limiar 128: o sujeito
    # opaco (36% do quadro) e aceito.
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")

    def post(url, **kwargs):
        return resposta({"data": [{"imageBase64Data": base64.b64encode(
            _png_rgba_fundo_fraco()).decode(), "cost": 0.0006}]})

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    destino = tmp_path / "alfa.png"
    minimax.remover_fundo_runware(origem, destino, "runware-fixture")
    with Image.open(destino) as im:
        assert im.mode == "RGBA"


def test_remover_fundo_runware_sem_cost_soma_estimativa(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")

    def post(url, **kwargs):
        return resposta({"data": [{"imageBase64Data": base64.b64encode(
            _png_rgba()).decode()}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.delenv("RUNWARE_BG_CUSTO_ESTIMADO_USD", raising=False)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 1.0, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    minimax.remover_fundo_runware(origem, tmp_path / "alfa.png", "runware-fixture",
                                  custo=conta)
    assert conta["estimado_usd"] == pytest.approx(0.0006)
    assert conta["real_usd"] == 0.0
    entrada = conta["imagens"]["alfa.png"]
    assert entrada["estimado_usd"] == pytest.approx(0.0006)
    assert entrada["tarefa"] == "removeBackground"


def test_remover_fundo_runware_teto_antes_do_post(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post",
                        lambda *a, **k: pytest.fail("teto: nao podia chamar a Runware"))
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.001, "real_usd": 0.0008, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    assert minimax.remover_fundo_runware(
        origem, tmp_path / "alfa.png", "runware-fixture", custo=conta) is None
    assert conta["imagens"] == {}


def test_remover_fundo_runware_erro_http_nao_soma_custo(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(
        {"errors": [{"code": "internalError"}]}, status=500))
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.0008, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(requests.HTTPError):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == 0.0
    assert conta["real_usd"] == 0.0
    assert conta["imagens"] == {}


@pytest.mark.parametrize("falha", [requests.Timeout, requests.ConnectionError])
def test_remover_fundo_runware_falha_de_rede_soma_estimativa_e_barra_o_proximo_post(
        monkeypatch, tmp_path, falha):
    # O POST pode ter sido aceito e cobrado antes do timeout/conexao cair: a
    # estimativa precisa entrar para o teto do proximo recorte enxergar o gasto.
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("RUNWARE_BG_CUSTO_ESTIMADO_USD", raising=False)
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(url)
        raise falha("sem resposta")

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.0008, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(falha):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == pytest.approx(0.0006)
    entrada = conta["imagens"]["alfa.png"]
    assert entrada["estimado_usd"] == pytest.approx(0.0006)
    assert entrada["tarefa"] == "removeBackground"
    # A soma estimada passaria do teto: o segundo recorte nao faz outro POST.
    assert minimax.remover_fundo_runware(
        origem, tmp_path / "alfa-2.png", "runware-fixture", custo=conta) is None
    assert len(pedidos) == 1
    assert conta["estimado_usd"] == pytest.approx(0.0006)


def test_remover_fundo_runware_json_truncado_soma_estimativa_e_barra_o_proximo_post(
        monkeypatch, tmp_path):
    # HTTP 200 com corpo truncado levanta RuntimeError depois do POST: o
    # provedor pode ter cobrado, entao a estimativa precisa entrar no teto.
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("RUNWARE_BG_CUSTO_ESTIMADO_USD", raising=False)
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(url)
        return resposta(content=b'{"data": [{"imageBase64Data": "abc')

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.0008, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(RuntimeError):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == pytest.approx(0.0006)
    assert conta["imagens"]["alfa.png"]["estimado_usd"] == pytest.approx(0.0006)
    # A soma estimada passaria do teto: o segundo recorte nao faz outro POST.
    assert minimax.remover_fundo_runware(
        origem, tmp_path / "alfa-2.png", "runware-fixture", custo=conta) is None
    assert len(pedidos) == 1
    assert conta["estimado_usd"] == pytest.approx(0.0006)


def test_remover_fundo_runware_url_invalida_nao_soma_estimativa(monkeypatch, tmp_path):
    # RUNWARE_BASE sem esquema falha no prepare do requests: o pedido nunca sai
    # e a Runware nao pode ter cobrado nada.
    monkeypatch.undo()  # desfaz o bloqueio de rede do fixture: a falha e local
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setenv("RUNWARE_BASE", "runware-sem-esquema")

    def send_proibido(*a, **k):
        raise AssertionError("POST efetivo nao podia sair")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send_proibido)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.0008, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(requests.exceptions.MissingSchema):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == 0.0
    assert conta["imagens"] == {}


@pytest.mark.parametrize("falha", [
    requests.exceptions.ConnectTimeout,
    requests.exceptions.InvalidURL,
    requests.exceptions.MissingSchema,
])
def test_remover_fundo_runware_falha_de_preparacao_nao_soma_estimativa(
        monkeypatch, tmp_path, falha):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")

    def post(url, **kwargs):
        raise falha("nem chegou ao provedor")

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.0008, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(falha):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == 0.0
    assert conta["imagens"] == {}


def test_remover_fundo_runware_dns_nao_soma_estimativa(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")

    def post(url, **kwargs):
        raise requests.ConnectionError(
            "HTTPSConnectionPool(host='api.runware.ai', port=443): Max retries "
            "exceeded with url: /v1 (Caused by "
            "NameResolutionError(\"Failed to resolve 'api.runware.ai'\"))")

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 0.0008, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(requests.ConnectionError):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == 0.0
    assert conta["imagens"] == {}


def test_remover_fundo_runware_read_timeout_soma_estimativa(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("RUNWARE_BG_CUSTO_ESTIMADO_USD", raising=False)

    def post(url, **kwargs):
        raise requests.exceptions.ReadTimeout("resposta nao voltou")

    monkeypatch.setattr(requests, "post", post)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    conta = {"teto_usd": 1.0, "real_usd": 0.0, "estimado_usd": 0.0,
             "maior_custo_usd": 0.0, "imagens": {}}
    with pytest.raises(requests.exceptions.ReadTimeout):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png",
                                      "runware-fixture", custo=conta)
    assert conta["estimado_usd"] == pytest.approx(0.0006)
    assert conta["imagens"]["alfa.png"]["estimado_usd"] == pytest.approx(0.0006)


def test_remover_fundo_runware_post_curto_sem_espera_de_reserva(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    esperas, pedidos = [], []

    def post(url, **kwargs):
        pedidos.append(kwargs)
        return resposta({"errors": [{"code": "serviceOverloaded"}]}, status=429)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(time, "sleep", esperas.append)
    origem = tmp_path / "recorte.png"
    origem.write_bytes(_png_rgba())
    with pytest.raises(requests.HTTPError):
        minimax.remover_fundo_runware(origem, tmp_path / "alfa.png", "runware-fixture")
    assert esperas == []
    assert len(pedidos) == 1
    assert pedidos[0]["timeout"] == minimax.TEMPO_REMOCAO_FUNDO_S
