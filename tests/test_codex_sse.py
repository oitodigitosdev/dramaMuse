"""SSE do Codex: recupera texto sem duplicar deltas, rejeita stream interrompido
e trata `response.completed` vazio como transitorio com no maximo uma repeticao."""
import base64
import json

import pytest
import requests

from dramamuse import llm


def _jwt(payload):
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


def _auth(tmp_path):
    token = _jwt({"exp": 9999999999,
                  "https://api.openai.com/auth": {"chatgpt_account_id": "conta"}})
    caminho = tmp_path / "auth.json"
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": "conta",
        "refresh_token": "refresh-fixture"}}), encoding="utf-8")
    return caminho, token


@pytest.fixture
def ambiente(monkeypatch, tmp_path):
    for nome in ("GEMINI_API_KEY", "DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL",
                 "DRAMAMUSE_LLM_EFFORT", "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(nome, raising=False)
    caminho, token = _auth(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    monkeypatch.setattr(llm, "_PROVEDORES_FRIOS", {})
    dormidas = []
    monkeypatch.setattr(llm, "_dormir", lambda s: dormidas.append(s))
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(url)
        return requests.Response()

    return {"token": token, "dormidas": dormidas, "chamadas": chamadas,
            "monkeypatch": monkeypatch}


def _sse(eventos):
    linhas = []
    for nome, dado in eventos:
        linhas.append(f"event: {nome}")
        linhas.append("data: " + json.dumps(dado, ensure_ascii=False))
        linhas.append("")
    return "\n".join(linhas).encode()


def _completed(output=None):
    return ("response.completed",
            {"type": "response.completed", "response": {"output": output or []}})


def _resposta(corpo=b"", status=200):
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = corpo
    resposta._content_consumed = True
    return resposta


def _resposta_blocos(blocos):
    resposta = _resposta()
    resposta._content = None
    resposta.iter_content = lambda chunk_size=1, decode_unicode=False: iter(blocos)
    return resposta


def _preparar(ambiente, corpos):
    restantes = list(corpos)

    def post(url, **kwargs):
        ambiente["chamadas"].append(url)
        corpo = restantes.pop(0)
        return _resposta(corpo)

    ambiente["monkeypatch"].setattr(requests, "post", post)
    return ambiente


def test_recupera_texto_dos_deltas_sem_duplicar(ambiente):
    sse = _sse([
        ("response.created", {"type": "response.created", "response": {"output": []}}),
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": '{"a":'}),
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "1}"}),
        _completed(),
    ])
    _preparar(ambiente, [sse])

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == '{"a":1}'
    assert len(ambiente["chamadas"]) == 1


def test_prioriza_response_completed_sem_somar_deltas(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "parcial"}),
        ("response.output_text.done", {"type": "response.output_text.done",
                                       "text": "parcial"}),
        _completed([{"type": "message", "content": [
            {"type": "output_text", "text": "final completo"}]}]),
    ])
    _preparar(ambiente, [sse])

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == "final completo"


def test_output_text_done_recupera_sem_duplicar_deltas(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "abc"}),
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "def"}),
        ("response.output_text.done", {"type": "response.output_text.done",
                                       "text": "abcdef"}),
        _completed(),
    ])
    _preparar(ambiente, [sse])

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == "abcdef"


def test_output_item_done_recupera_mensagem(ambiente):
    sse = _sse([
        ("response.output_item.done", {
            "type": "response.output_item.done",
            "output_index": 0,
            "item": {"type": "message", "content": [
                {"type": "output_text", "text": "texto do item"}]},
        }),
        _completed(),
    ])
    _preparar(ambiente, [sse])

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == "texto do item"


def test_utf8_cortado_entre_blocos_nao_corrompe_texto(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "ação"}),
        _completed(),
    ])
    corte = sse.index("ç".encode()) + 1
    chunks = [sse[:corte], sse[corte:]]

    def post(url, **kwargs):
        ambiente["chamadas"].append(url)
        return _resposta_blocos(chunks)

    ambiente["monkeypatch"].setattr(requests, "post", post)

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == "ação"
    assert len(ambiente["chamadas"]) == 1


def test_completed_sem_response_recusa_sem_repetir(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "parcial"}),
        ("response.completed", {"type": "response.completed"}),
    ])
    _preparar(ambiente, [sse])

    with pytest.raises(RuntimeError, match="sem response"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_combina_done_de_varios_outputs_sem_duplicar(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "output_index": 0, "content_index": 0,
                                        "delta": "A"}),
        ("response.output_text.done", {"type": "response.output_text.done",
                                       "output_index": 0, "content_index": 0,
                                       "text": "A"}),
        ("response.output_item.done", {
            "type": "response.output_item.done", "output_index": 0,
            "item": {"type": "message", "content": [
                {"type": "output_text", "text": "A"}]},
        }),
        ("response.output_item.done", {
            "type": "response.output_item.done", "output_index": 1,
            "item": {"type": "message", "content": [
                {"type": "output_text", "text": "B"}]},
        }),
        _completed(),
    ])
    _preparar(ambiente, [sse])

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == "AB"
    assert len(ambiente["chamadas"]) == 1


def test_stream_interrompido_nao_aceita_deltas(ambiente):
    sse = _sse([
        ("response.created", {"type": "response.created", "response": {"output": []}}),
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "parcial"}),
    ])
    _preparar(ambiente, [sse])

    with pytest.raises(RuntimeError, match="interrompido"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_response_failed_nao_aceita_conteudo(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "parcial"}),
        ("response.failed", {"type": "response.failed",
                             "response": {"error": {"message": "falhou"}}}),
    ])
    _preparar(ambiente, [sse])

    with pytest.raises(RuntimeError, match="response.failed"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_recusa_nao_e_repetida(ambiente):
    sse = _sse([
        _completed([{"type": "message", "content": [
            {"type": "refusal", "refusal": "nao posso ajudar"}]}]),
    ])
    _preparar(ambiente, [sse, _resposta_com_texto("nao deveria chamar de novo")])

    with pytest.raises(RuntimeError, match="recus"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def _resposta_com_texto(texto):
    return _sse([_completed([{"type": "message", "content": [
        {"type": "output_text", "text": texto}]}])])


def test_completed_vazio_repete_uma_vez_e_da_certo(ambiente):
    vazio = _sse([_completed()])
    _preparar(ambiente, [vazio, _resposta_com_texto("recuperado")])

    texto = llm.completar([{"role": "user", "content": "oi"}])

    assert texto == "recuperado"
    assert len(ambiente["chamadas"]) == 2
    assert ambiente["dormidas"] == [1]


def test_completed_vazio_duas_vezes_para_apos_uma_repeticao(ambiente):
    vazio = _sse([_completed()])
    _preparar(ambiente, [vazio, vazio, _resposta_com_texto("nao deveria chamar")])

    with pytest.raises(llm.TransitorioEsgotado, match="Codex sem conteudo"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 2
    assert ambiente["dormidas"] == [1]


@pytest.mark.parametrize("status", ["incomplete", "failed", "cancelled"])
def test_completed_com_status_diferente_nao_aceita_nem_repete(ambiente, status):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "parcial"}),
        ("response.completed", {
            "type": "response.completed",
            "response": {"status": status, "output": [
                {"type": "message", "content": [
                    {"type": "output_text", "text": "nao aceitar"}]}]},
        }),
    ])
    _preparar(ambiente, [sse, _resposta_com_texto("nao deveria chamar")])

    with pytest.raises(RuntimeError, match="status="):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_completed_com_incomplete_details_nao_aceita_nem_repete(ambiente):
    sse = _sse([
        ("response.output_text.delta", {"type": "response.output_text.delta",
                                        "delta": "parcial"}),
        ("response.completed", {
            "type": "response.completed",
            "response": {"status": "completed",
                         "incomplete_details": {"reason": "max_output_tokens"},
                         "output": [{"type": "message", "content": [
                             {"type": "output_text", "text": "nao aceitar"}]}]},
        }),
    ])
    _preparar(ambiente, [sse, _resposta_com_texto("nao deveria chamar")])

    with pytest.raises(RuntimeError, match="incomplete_details"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_completed_com_status_ausente_ou_completed_aceita(ambiente):
    for status in (None, "completed"):
        response = {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": "ok"}]}]}
        if status is not None:
            response["status"] = status
        sse = _sse([("response.completed", {"type": "response.completed",
                                            "response": response})])
        _preparar(ambiente, [sse])

        assert llm.completar([{"role": "user", "content": "oi"}]) == "ok"


def test_event_anterior_nao_marca_sucesso_com_tipo_divergente(ambiente):
    corpo = (b"event: response.completed\n"
             b'data: {"type": "response.output_text.delta", "delta": "x"}\n\n'
             b"event: response.completed\n"
             b'data: {"type": "response.other", "response": {"output": '
             b'[{"type": "message", "content": '
             b'[{"type": "output_text", "text": "nao aceitar"}]}]}}\n\n')
    _preparar(ambiente, [corpo])

    with pytest.raises(RuntimeError, match="interrompido"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_tipo_do_json_vence_event_e_falha_terminal(ambiente):
    corpo = (b"event: response.completed\n"
             b'data: {"type": "response.incomplete", "response": {}}\n\n')
    _preparar(ambiente, [corpo])

    with pytest.raises(RuntimeError, match="response.incomplete"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(ambiente["chamadas"]) == 1


def test_401_nao_e_duplicado_pelo_retry(ambiente):
    chamadas = []
    ambiente["monkeypatch"].setattr(
        requests, "post",
        lambda url, **kwargs: chamadas.append(url) or _resposta(
            b'{"error": "unauthorized"}', status=401))

    with pytest.raises(llm.TokenCodexExpirado, match="token do Codex expirado"):
        llm.completar([{"role": "user", "content": "oi"}])

    assert len(chamadas) == 1
