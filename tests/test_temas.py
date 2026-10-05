import os

from dramamuse.temas import (_nota_score, abastecer, combinar, maior_similaridade,
                             similaridade)

RESPOSTAS_BOAS = {
    "nicho": {"type": "choice", "choice": "caso_estranho"},
    "gancho": {"type": "score", "score": 2.0},
    "open_loop": {"type": "score", "score": 2.0},
    "monetizacao": {"type": "noul", "noul": 0.95},
    "repete_historico": {"type": "noul", "noul": 0.05},
    "viabilidade": {"type": "noul", "noul": 0.9},
}


def test_similaridade_pegta_repeticao_de_premissa():
    assert similaridade("a babá ouviu a criança no interfone às 3h",
                        "a babá ouviu a criança no interfone as tres da manha") > 0.8
    assert similaridade("o porteiro recebeu encomenda para o 402 lacrado",
                        "a foto da formatura tinha um aluno a mais") < 0.3


def test_maior_similaridade_aponta_o_culpado():
    ratio, alvo = maior_similaridade("o cachorro latia para a janela fechada",
                                     ["tema de futebol", "o cachorro latia para a janela do quarto"])
    assert ratio > 0.7
    assert "cachorro" in alvo


def test_combinar_aceita_tema_bom():
    nota, motivos = combinar(RESPOSTAS_BOAS)
    assert not motivos
    assert nota > 0.8


def test_combinar_rejeita_fora_do_nicho_e_repetido():
    respostas = dict(RESPOSTAS_BOAS, nicho={"choice": "fora_do_nicho"},
                     repete_historico={"noul": 0.95})
    nota, motivos = combinar(respostas)
    assert any("nicho" in m for m in motivos)
    assert any("repete" in m for m in motivos)
    assert nota < 0.8
    assert nota < combinar(RESPOSTAS_BOAS)[0]


def test_combinar_rejeita_monetizacao():
    respostas = dict(RESPOSTAS_BOAS, monetizacao={"noul": 0.1})
    _, motivos = combinar(respostas)
    assert motivos == ["monetizacao=0.10"]


def test_nota_score_normaliza_escalas():
    assert _nota_score({"score": 2.0}, 3) == 1.0
    assert _nota_score({"score": 0}, 3) == 0.0
    assert _nota_score({"score": 1.0}, 3) == 0.5
    assert abs(_nota_score({"score": 1.43}, 3) - 0.715) < 1e-9
    assert _nota_score(None, 3) == 0.0


def test_abastecer_grava_na_fila_sem_dependencias_externas(tmp_path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("META_API_KEY", raising=False)
    monkeypatch.delenv("MUSE", raising=False)
    fila = tmp_path / "temas.txt"
    fila.write_text("tema ja existente na fila\n", encoding="utf-8")
    aceitos = abastecer(2, temas_txt=str(fila),
                        historico_txt=str(tmp_path / "sem_historico.txt"), dry_run=True)
    assert len(aceitos) == 2
    linhas = fila.read_text(encoding="utf-8").splitlines()
    assert linhas[0] == "tema ja existente na fila"
    assert linhas[1:] == aceitos
    assert not os.environ.get("TYPESAFE_API_KEY")


def test_prompt_e_juiz_de_temas_usam_o_formato_do_contrato():
    from dramamuse.temas import PROMPT_SISTEMA, _perguntas
    assert "38-42s, 5-7 cenas, ~120 palavras de narracao" in PROMPT_SISTEMA
    viab = _perguntas()["viabilidade"]["instructions"]
    assert "38-42s, 5-7 cenas, ~120 palavras de narracao" in viab
    assert viab.startswith("The theme fits a short of")
    # Jev instructions/criteria are English
    assert _perguntas()["nicho"]["instructions"].startswith("Which niche")
    assert "Everyday supernatural" in _perguntas()["nicho"]["criteria"]["relato_sobrenatural"]


def test_abastecer_dry_run_com_chave_nao_chama_jev(tmp_path, monkeypatch):
    from dramamuse import temas
    chamadas = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.delenv("META_API_KEY", raising=False)
    monkeypatch.delenv("MUSE", raising=False)
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a) or {})
    fila = tmp_path / "temas.txt"
    fila.write_text("", encoding="utf-8")
    aceitos = temas.abastecer(1, temas_txt=str(fila),
                              historico_txt=str(tmp_path / "h.txt"), dry_run=True)
    assert aceitos and chamadas == []
