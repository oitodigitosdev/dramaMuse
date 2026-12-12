"""Gastos dos POSTs de geracao cobertos por `utils.executar_http`.

Testes offline: a requisicao HTTP e um callable falso, sem rede, API ou render.
Cobrem Runware (custo real), MiniMax imagem, LLM (OpenAI/Gemini), Jev, TTS e
qa_estilo, alem de GET/M4 ignorados, falha antes do parser, stream sem consumo
e sigilo do recibo (sem URL, segredo ou texto de erro).
"""
from __future__ import annotations

import requests
import pytest

from dramamuse import gastos, utils


class Resposta:
    def __init__(self, corpo, status_code: int = 200):
        self.corpo = corpo
        self.status_code = status_code
        self.json_chamado = False

    def json(self):
        self.json_chamado = True
        if isinstance(self.corpo, Exception):
            raise self.corpo
        return self.corpo


class Requisicao:
    """Callable com `__name__` de metodo HTTP, como `requests.post`/`get`."""

    def __init__(self, resposta=None, *, nome: str = "post", erro=None):
        self.resposta = resposta
        self.metodo = nome
        self.__name__ = nome
        self.erro = erro
        self.chamadas: list[dict] = []

    def __call__(self, *args, **kwargs):
        self.chamadas.append(kwargs)
        if self.erro is not None:
            raise self.erro
        return self.resposta


def _post(resposta=None, *, erro=None) -> Requisicao:
    return Requisicao(resposta, nome="post", erro=erro)


def _recebido(tmp_path):
    return gastos.recibos(tmp_path)


def test_runware_post_usa_custo_real_da_resposta(tmp_path):
    requisicao = _post(Resposta({"data": [{"cost": 0.042, "imageURL": "x"}]}))
    with gastos.contexto(tmp_path, episodio="ep"):
        resposta = utils.executar_http(
            requisicao, "https://fixture.invalid/runware", json=[{}],
            _servico="runware",
        )

    assert isinstance(resposta, Resposta)
    assert requisicao.chamadas[0]["allow_redirects"] is False
    assert "_servico" not in requisicao.chamadas[0]
    recibo = _recebido(tmp_path)[0]
    assert recibo["etapa"] == "imagens"
    assert recibo["provedor"] == "runware"
    assert recibo["status"] == "ok"
    assert recibo["custo_real_usd"] == pytest.approx(0.042)
    assert recibo["custo_desconhecido"] is False
    assert recibo["unidades"] == {"imagens": 1}
    assert recibo["duracao_s"] is not None


def test_runware_removebackground_registra_unidade_propria(tmp_path):
    corpo = {"data": [{"cost": 0.0006, "imageBase64Data": "x"}]}
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)), "https://fixture.invalid/runware",
            json=[{"taskType": "removeBackground"}], _servico="runware",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["unidades"] == {"remocao_fundo": 1}
    assert recibo["custo_real_usd"] == pytest.approx(0.0006)
    # O agregado separa remocao de fundo das imagens geradas.
    total = gastos.agregar(tmp_path)
    assert total["unidades"] == {"remocao_fundo": 1}


def test_cada_post_tem_id_novo_mesmo_servico(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        for _ in range(2):
            utils.executar_http(
                _post(Resposta({"data": [{"cost": 0.01}]})),
                "https://fixture.invalid/runware", _servico="runware",
            )
    recibos = _recebido(tmp_path)
    assert len(recibos) == 2
    assert len({r["id"] for r in recibos}) == 2
    assert gastos.agregar(tmp_path)["real_usd"] == pytest.approx(0.02)


def test_runware_sem_custo_valido_fica_desconhecido(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta({"data": [{"cost": "caro"}]})),
            "https://fixture.invalid/runware", _servico="runware",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["custo_real_usd"] is None
    assert recibo["custo_desconhecido"] is True
    assert recibo["unidades"] == {"imagens": 1}


@pytest.mark.parametrize(
    ("servico", "corpo", "etapa", "provedor", "unidades"),
    [
        ("minimax", {"data": {"image_urls": ["x"]}}, "imagens", "minimax",
         {"imagens": 1}),
        ("llm", {"usage": {"prompt_tokens": 10, "completion_tokens": 20}},
         "roteiro", "openai",
         {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}),
        ("jev", {"answers": {"x": 1}}, "julgamento", "typesafe", {}),
        ("tts_gemini", {"steps": []}, "narracao", "gemini", {}),
        ("qa_estilo", {"usageMetadata": {"promptTokenCount": 40,
                                         "candidatesTokenCount": 2,
                                         "totalTokenCount": 42}},
         "qa_estilo", "gemini",
         {"prompt_tokens": 40, "completion_tokens": 2, "total_tokens": 42}),
    ],
)
def test_cobertura_dos_posts_de_geracao(
    tmp_path, servico, corpo, etapa, provedor, unidades,
):
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)), "https://fixture.invalid/x",
            headers={}, _servico=servico,
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["etapa"] == etapa
    assert recibo["provedor"] == provedor
    assert recibo["status"] == "ok"
    assert recibo["unidades"] == unidades
    if servico == "runware":
        assert recibo["custo_real_usd"] == 0.01
    else:
        assert recibo["custo_real_usd"] is None
        assert recibo["custo_desconhecido"] is True


def test_llm_gemini_usa_usage_metadata_e_provedor_real(tmp_path):
    corpo = {"usageMetadata": {"promptTokenCount": 100,
                               "candidatesTokenCount": 20,
                               "totalTokenCount": 120}}
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)), "https://fixture.invalid/gemini",
            headers={"x-goog-api-key": "chave"}, _servico="llm",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["provedor"] == "gemini"
    assert recibo["unidades"] == {
        "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
    }


def test_llm_endpoint_google_openai_continua_gemini(tmp_path):
    # O endpoint compativel /openai usa Bearer, mas o host do Google manda.
    corpo = {"usage": {"prompt_tokens": 7, "completion_tokens": 3}}
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)),
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            headers={"Authorization": "Bearer chave"}, _servico="llm",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["provedor"] == "gemini"
    assert recibo["unidades"] == {
        "prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10,
    }


def test_tts_gemini_extrai_usage_metadata_quando_disponivel(tmp_path):
    corpo = {"steps": [], "usageMetadata": {"promptTokenCount": 12,
                                            "candidatesTokenCount": 34,
                                            "totalTokenCount": 46}}
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)), "https://fixture.invalid/tts",
            headers={"x-goog-api-key": "chave"}, _servico="tts_gemini",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["provedor"] == "gemini"
    assert recibo["unidades"] == {
        "prompt_tokens": 12, "completion_tokens": 34, "total_tokens": 46,
    }


def test_minimax_http_200_com_base_resp_ok_e_url_e_sucesso(tmp_path):
    corpo = {"base_resp": {"status_code": 0}, "data": {"image_urls": ["https://x/y"]}}
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)), "https://fixture.invalid/minimax",
            _servico="minimax",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["status"] == "ok"
    assert recibo["unidades"] == {"imagens": 1}
    assert recibo["motivo"] is None


@pytest.mark.parametrize(
    "corpo",
    [
        # base_resp.status_code != 0 invalida a resposta mesmo com URL.
        {"base_resp": {"status_code": 1002, "status_msg": "rate limit"},
         "data": {"image_urls": ["https://x/y"]}},
        # Sem URL valida nos caminhos que o parser do MiniMax aceita.
        {"base_resp": {"status_code": 0}, "data": {}},
        {"base_resp": {"status_code": 0}, "data": {"image_urls": []}},
        ["sem", "corpo", "de", "objeto"],
    ],
)
def test_minimax_http_200_sem_sucesso_vira_falha_erro_api(tmp_path, corpo):
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(Resposta(corpo)), "https://fixture.invalid/minimax",
            _servico="minimax",
        )
    recibo = _recebido(tmp_path)[0]
    assert recibo["status"] == "falha"
    assert recibo["motivo"] == "erro_api"
    assert recibo["unidades"] == {}
    assert recibo["custo_desconhecido"] is True
    texto = (tmp_path / "gastos.jsonl").read_text(encoding="utf-8")
    for proibido in ("https://", "rate limit", "sem", "objeto"):
        assert proibido not in texto



def test_get_e_m4_nao_duplicam_recibo(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            Requisicao(Resposta({"data": [{"cost": 0.01}]}), nome="get"),
            "https://fixture.invalid/img", _servico="runware",
        )
        utils.executar_http(
            _post(Resposta({"usage": {"prompt_tokens": 1}})),
            "https://fixture.invalid/m4", _servico="minimax_m4",
        )
        utils.executar_http(
            _post(Resposta({"ok": True})), "https://fixture.invalid/outro",
            _servico="cloudinary",
        )
    assert _recebido(tmp_path) == []


def test_stream_nao_consome_corpo_e_ainda_registra(tmp_path):
    resposta = Resposta(AssertionError("corpo do stream nao pode ser lido"))
    with gastos.contexto(tmp_path, episodio="ep"):
        utils.executar_http(
            _post(resposta), "https://fixture.invalid/codex",
            headers={"chatgpt-account-id": "conta"}, stream=True, _servico="llm",
        )
    assert resposta.json_chamado is False
    recibo = _recebido(tmp_path)[0]
    assert recibo["provedor"] == "codex"
    assert recibo["status"] == "ok"
    assert recibo["unidades"] == {}
    assert recibo["custo_desconhecido"] is True


def test_falha_antes_do_parser_registra_sem_url_nem_segredo(tmp_path):
    erro = requests.ConnectionError(
        "https://api.exemplo.test/segredo Bearer segredo123 /tmp/caminho"
    )
    with gastos.contexto(tmp_path, episodio="ep"):
        with pytest.raises(requests.ConnectionError):
            utils.executar_http(
                _post(erro=erro), "https://api.exemplo.test/segredo",
                headers={"Authorization": "Bearer segredo123"}, _servico="runware",
            )
    recibo = _recebido(tmp_path)[0]
    assert recibo["status"] == "falha"
    assert recibo["motivo"] == "erro_api"
    assert recibo["custo_desconhecido"] is True
    texto = (tmp_path / "gastos.jsonl").read_text(encoding="utf-8")
    for proibido in ("https://", "api.exemplo.test", "segredo123", "/tmp/caminho"):
        assert proibido not in texto


def test_http_erro_vira_recibo_de_falha_sem_preco(tmp_path):
    with gastos.contexto(tmp_path, episodio="ep"):
        resposta = utils.executar_http(
            _post(Resposta({"data": [{"cost": 0.99}]}, status_code=500)),
            "https://fixture.invalid/runware", _servico="runware",
        )
    assert resposta.status_code == 500
    recibo = _recebido(tmp_path)[0]
    assert recibo["status"] == "falha"
    assert recibo["motivo"] == "erro_api"
    assert recibo["custo_real_usd"] is None
    assert recibo["unidades"] == {}
