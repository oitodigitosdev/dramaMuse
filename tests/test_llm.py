import json

import pytest

from dramamuse import llm


def test_extrair_json_com_cerca():
    dados = llm._extrair_json('```json\n{"narracao": "x", "cenas": []}\n```')
    assert dados["narracao"] == "x"


def test_modelo_local_no_novo_contrato():
    dados = llm.gerar_roteiro("tema teste", dry_run=True)
    assert 5 <= len(dados["cenas"]) <= 7
    for c in dados["cenas"]:
        assert c["fala"] and c["prompt_imagem"]
    # narracao deriva das falas; metadados para post.md presentes
    assert dados["narracao"] == " ".join(c["fala"] for c in dados["cenas"])
    assert 60 <= len(dados["narracao"].split()) <= 120
    assert dados["metadados"]["hashtags"] and dados["metadados"]["titulo_post"]


def test_ban_metalinguagem_na_narracao():
    from dramamuse.llm import _normalizar
    import pytest
    ruim = {"titulo": "t", "narracao": "",
            "cenas": [{"fala": "Era uma noite fria.", "prompt_imagem": "x"}] * 5
            + [{"fala": "Historia inventada para arrepiar. Voce entraria?",
                "prompt_imagem": "x"}],
            "metadados": {}}
    with pytest.raises(AssertionError):
        _normalizar(ruim, "tema")


def _roteiro(falas, prompt="a 40-year-old man, dark hallway"):
    return {"titulo": "t", "metadados": {"titulo_post": "O porteiro abriu a caixa"},
            "cenas": [{"fala": f, "prompt_imagem": prompt} for f in falas]}


def _palavras(n):
    return " ".join(["noite"] * n)


def test_roteiro_curto_volta_com_feedback_e_segunda_resposta_vale(monkeypatch):
    monkeypatch.setenv("META_API_KEY", "fake")
    curto = json.dumps(_roteiro([_palavras(24)] * 3 + [_palavras(25)]))
    pedidos = []

    def falso(base, model, chave, mensagens):
        pedidos.append(mensagens)
        return curto if len(pedidos) == 1 else json.dumps(_roteiro([_palavras(18)] * 6))
    monkeypatch.setattr(llm, "_chamar_llm", falso)

    dados = llm.gerar_roteiro("tema", dry_run=False)

    assert len(dados["narracao"].split()) == 108
    assert len(pedidos) == 2
    assert pedidos[1][:2] == pedidos[0]
    assert pedidos[1][2] == {"role": "assistant", "content": curto}
    assert pedidos[1][3] == {"role": "user", "content": (
        "Voce escreveu 97 palavras e 4 cenas (LLM fora do contrato: cenas: 4 (esperado 5 a 7); "
        "palavras: 97 (esperado 106 a 113)). Reescreva mantendo a historia com 106-113 palavras "
        "e 5-7 cenas (cerca de 18 palavras por cena), seguindo todas as regras, "
        "e responda so o JSON completo.")}


def test_tres_roteiros_fora_do_contrato_falham_com_o_ultimo_erro(monkeypatch):
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a: json.dumps(_roteiro([_palavras(10)] * 6)))
    with pytest.raises(RuntimeError, match=r"falhou 3x: .*palavras: 60 \(esperado 106 a 113\)"):
        llm.gerar_roteiro("tema", dry_run=False)


@pytest.mark.parametrize("fala, prompt, violacao", [
    ("A menina bateu na porta", "a 30-year-old woman", "(menor de idade): 'menina'"),
    ("Ela bateu na porta", "a young girl at the door", "(menor de idade): 'young girl'"),
    ("A criança chorou no corredor", "a 30-year-old woman", "(menor de idade): 'crianca'"),
    ("Eu voltei de manhã para ver", "a 30-year-old woman", "(cena de dia): 'de manha'"),
    ("Isso aconteceu de verdade comigo", "a 30-year-old woman",
     "(alegacao de caso real): 'aconteceu de verdade'"),
])
def test_regras_de_idade_horario_e_caso_real(fala, prompt, violacao):
    falas = [f"{fala} {_palavras(13)}"] + [_palavras(18)] * 5
    with pytest.raises(AssertionError) as e:
        llm._normalizar(_roteiro(falas, prompt=prompt), "tema")
    assert str(e.value) == f"LLM quebrou regra {violacao}"


def test_noite_adultos_e_baba_passam():
    fala = "A babá atendeu às três da manhã, já tarde da noite, e realmente ouviu alguém chamar"
    falas = [f"{fala} {_palavras(3)}"] + [_palavras(18)] * 5
    dados = llm._normalizar(_roteiro(falas, prompt="a 35-year-old nanny near the canteen"), "t")
    assert dados["narracao"].startswith("A babá atendeu às três da manhã")
