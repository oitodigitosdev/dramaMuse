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
