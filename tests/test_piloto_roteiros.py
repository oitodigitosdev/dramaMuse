"""Pilotos offline dos roteiros R1-R5: forma, variantes, duracao e export.

Tudo aqui e local: nenhum teste abre socket, chama render ou gasta API.
"""
import importlib.util
import json
import socket
from pathlib import Path

import pytest

from dramamuse.roteiros import registro

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_roteiros.py"
PASTA = RAIZ / "piloto" / "roteiros"


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("piloto_roteiros", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


piloto = _carregar_modulo()


@pytest.fixture()
def sem_rede(monkeypatch):
    """Qualquer tentativa de rede estoura o teste."""
    def bloqueado(*args, **kwargs):
        raise AssertionError("piloto de roteiro nao pode usar rede")

    monkeypatch.setattr(socket, "socket", bloqueado)
    monkeypatch.setattr(socket, "create_connection", bloqueado)
    return True


def _exemplo(nome: str) -> dict:
    return piloto.carregar_roteiro(PASTA / nome)


# --------------------------------------------------------------------------
# catalogo
# --------------------------------------------------------------------------
def test_cinco_formatos_e_um_exemplo_cada():
    arquivos = sorted(PASTA.glob("*.json"))
    assert [arquivo.name for arquivo in arquivos] == [
        "r1_sobreviva.json",
        "r2_top5.json",
        "r3_duelo.json",
        "r4_pesadelo.json",
        "r5_atlas.json",
    ]
    formatos = [piloto.carregar_roteiro(arquivo)["formato"] for arquivo in arquivos]
    assert formatos == ["r1", "r2", "r3", "r4", "r5"]


@pytest.mark.parametrize("formato_id", piloto.FORMATOS_VALIDOS)
def test_batidas_do_piloto_batem_com_o_catalogo(formato_id):
    formato = piloto.FORMATOS[formato_id]
    template = registro.obter(formato["template"])
    assert len(formato["beats"]) == len(template.batidas)


@pytest.mark.parametrize("formato_id", piloto.FORMATOS_VALIDOS)
def test_variantes_do_piloto_existem_no_catalogo(formato_id):
    formato = piloto.FORMATOS[formato_id]
    catalogo = registro.obter(formato["template"]).variantes
    for slot, opcoes in formato["variantes"].items():
        assert slot in catalogo
        assert set(opcoes) <= set(catalogo[slot])


def test_r5_e_a_variante_atlas_de_r1():
    r1 = piloto.FORMATOS["r1"]
    r5 = piloto.FORMATOS["r5"]
    assert r5["template"] == r1["template"] == "sobreviva"
    assert r5["beats"] == r1["beats"]
    assert r5["variantes"]["gancho"] == ("atlas",)
    assert "atlas" in r1["variantes"]["gancho"]


# --------------------------------------------------------------------------
# exemplos
# --------------------------------------------------------------------------
@pytest.mark.parametrize("arquivo", sorted(PASTA.glob("*.json")))
def test_exemplo_valido_e_dentro_da_duracao(arquivo, sem_rede):
    roteiro = piloto.carregar_roteiro(arquivo)
    resumo = piloto.validar_roteiro(roteiro)
    minimo, maximo = resumo["duracao_alvo_s"]
    assert minimo <= resumo["duracao_estimada_s"] <= maximo
    assert resumo["palavras"] == piloto.contar_palavras(roteiro)
    assert resumo["template"] == piloto.FORMATOS[resumo["formato"]]["template"]


def test_exemplos_sao_originais_e_distintos():
    roteiros = [piloto.carregar_roteiro(arquivo)
                for arquivo in sorted(PASTA.glob("*.json"))]
    titulos = [roteiro["titulo"] for roteiro in roteiros]
    assert len(set(titulos)) == 5
    falas = [fala["texto"] for roteiro in roteiros for fala in roteiro["falas"]]
    assert len(falas) == len(set(falas))


def test_r4_usa_abertura_serie_e_pessoa_segunda():
    roteiro = _exemplo("r4_pesadelo.json")
    assert roteiro["variantes"] == {
        "abertura": "serie",
        "pessoa": "segunda",
        "ritmo": "rapido",
    }
    abertura = roteiro["falas"][0]["texto"]
    assert "Who is it tonight?" in abertura
    fecho = roteiro["falas"][-1]["texto"]
    assert "?" not in fecho
    assert "today" in fecho.casefold()
    assert "you" in fecho
    assert len(fecho.split()) <= 30


def test_r5_atlas_tem_pais_sinal_e_ordem():
    roteiro = _exemplo("r5_atlas.json")
    assert roteiro["variantes"]["gancho"] == "atlas"
    assert roteiro["pais"] and roteiro["sinal"]
    assert roteiro["ordem"] == roteiro["ordem"].upper()
    abertura = roteiro["falas"][0]["texto"]
    assert abertura.startswith(f"In {roteiro['pais']}")
    assert roteiro["ordem"] in abertura


def test_r2_cards_em_ordem_crescente_de_medo():
    roteiro = _exemplo("r2_top5.json")
    medos = [fala["card"]["medo"] for fala in roteiro["falas"]
             if "card" in fala]
    assert medos == [1, 2, 3, 4, 5]


def test_r3_tem_tres_batidas_de_choque():
    roteiro = _exemplo("r3_duelo.json")
    choques = [fala for fala in roteiro["falas"] if fala["beat"] == "choque"]
    assert len(choques) == 3


# --------------------------------------------------------------------------
# forma invalida
# --------------------------------------------------------------------------
def test_falta_de_batida_falha():
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro["falas"].pop(2)
    with pytest.raises(ValueError, match="sequencia de batidas"):
        piloto.validar_roteiro(roteiro)


def test_variante_desconhecida_falha():
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro["variantes"]["gancho"] = "sumido"
    with pytest.raises(ValueError, match="use uma de"):
        piloto.validar_roteiro(roteiro)


def test_r1_gancho_would_you_sem_criatura_falha():
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro["falas"][0]["texto"] = (
        "Would you survive this? One of the monsters has escaped: something else.")
    with pytest.raises(ValueError, match="criatura"):
        piloto.validar_roteiro(roteiro)


def test_r1_fecho_pergunta_sem_interrogacao_falha():
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro["falas"][-1]["texto"] = "Would you have survived."
    with pytest.raises(ValueError, match="fecho pergunta"):
        piloto.validar_roteiro(roteiro)


def test_r5_ordem_minuscula_falha():
    roteiro = _exemplo("r5_atlas.json")
    roteiro["ordem"] = "do not answer"
    with pytest.raises(ValueError, match="CAIXA ALTA"):
        piloto.validar_roteiro(roteiro)


def test_r5_nao_aceita_gancho_would_you():
    roteiro = _exemplo("r5_atlas.json")
    roteiro["variantes"]["gancho"] = "would_you"
    with pytest.raises(ValueError, match="use uma de"):
        piloto.validar_roteiro(roteiro)


def test_r2_cards_fora_de_ordem_falham():
    roteiro = _exemplo("r2_top5.json")
    roteiro["falas"][2]["card"]["medo"] = 1
    with pytest.raises(ValueError, match="ordem crescente"):
        piloto.validar_roteiro(roteiro)


def test_r2_card_sem_visual_falha():
    roteiro = _exemplo("r2_top5.json")
    roteiro["falas"][1]["card"]["visual"] = "something not in the text"
    with pytest.raises(ValueError, match="`visual`"):
        piloto.validar_roteiro(roteiro)


def test_r2_fecho_errado_falha():
    roteiro = _exemplo("r2_top5.json")
    roteiro["falas"][-1]["texto"] = "Which one is your favorite?"
    with pytest.raises(ValueError, match="Which one would you not survive"):
        piloto.validar_roteiro(roteiro)


def test_r3_choque_sem_fraqueza_falha():
    roteiro = _exemplo("r3_duelo.json")
    roteiro["falas"][3]["texto"] = "The Horseman charges and nothing else happens."
    with pytest.raises(ValueError, match="fraqueza"):
        piloto.validar_roteiro(roteiro)


def test_r3_vencedor_fora_do_duelo_falha():
    roteiro = _exemplo("r3_duelo.json")
    roteiro["veredito"]["vencedor"] = "Nobody"
    with pytest.raises(ValueError, match="vencedor"):
        piloto.validar_roteiro(roteiro)


def test_r4_serie_sem_who_is_it_tonight_falha():
    roteiro = _exemplo("r4_pesadelo.json")
    roteiro["falas"][0]["texto"] = roteiro["falas"][0]["texto"].replace(
        "Who is it tonight? ", "")
    with pytest.raises(ValueError, match="Who is it tonight"):
        piloto.validar_roteiro(roteiro)


def test_r4_fecho_com_pergunta_falha():
    roteiro = _exemplo("r4_pesadelo.json")
    roteiro["falas"][-1]["texto"] += " Are you safe?"
    with pytest.raises(ValueError, match="nao pode ser pergunta"):
        piloto.validar_roteiro(roteiro)


def test_r4_segunda_pessoa_sem_you_falha():
    roteiro = _exemplo("r4_pesadelo.json")
    roteiro["falas"][3]["texto"] = roteiro["falas"][3]["texto"].replace(
        "You ", "They ").replace("you ", "they ")
    with pytest.raises(ValueError, match="pessoa segunda"):
        piloto.validar_roteiro(roteiro)


def test_duracao_fora_da_faixa_falha():
    roteiro = {"falas": [{"texto": "one two three"}]}
    with pytest.raises(ValueError, match="fora de"):
        piloto._validar_duracao(roteiro, "sobreviva")


def test_duracao_estimada_usa_155_wpm():
    roteiro = {"falas": [{"texto": "one two three four five"}]}
    assert piloto.duracao_estimada(roteiro) == pytest.approx(5 * 60 / 155)


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------
def test_montar_roteiro_json_utilizavel():
    roteiro = _exemplo("r4_pesadelo.json")
    dados = piloto.montar_roteiro_json(roteiro, origem="r4_pesadelo.json")
    assert dados["id"].startswith("piloto-r4-")
    assert dados["roteiro_template"] == {
        "template": "pesadelo",
        "versao": registro.obter("pesadelo").versao,
        "variantes": roteiro["variantes"],
    }
    assert " ".join(c["fala"] for c in dados["cenas"]).split() == " ".join(
        f["texto"] for f in roteiro["falas"]).split()
    assert dados["palavras"] == piloto.contar_palavras(roteiro)
    assert dados["duracao_estimada_s"] == pytest.approx(
        piloto.duracao_estimada(roteiro), abs=1e-3)
    assert "dry_run" not in dados
    assert dados["piloto"]["formato"] == "r4"


def test_exportar_pasta_e_arquivo(tmp_path):
    roteiro = _exemplo("r1_sobreviva.json")
    pasta = tmp_path / "saida"
    destino = piloto.exportar(roteiro, pasta, origem="r1_sobreviva.json")
    assert destino == pasta / "roteiro.json"
    assert json.loads(destino.read_text(encoding="utf-8"))["roteiro_template"][
        "template"] == "sobreviva"

    arquivo = tmp_path / "outro" / "roteiro.json"
    destino2 = piloto.exportar(roteiro, arquivo, origem="r1_sobreviva.json")
    assert destino2 == arquivo and arquivo.is_file()


def test_cli_validar(capsys, sem_rede):
    assert piloto.main(["validar", str(PASTA / "r2_top5.json")]) == 0
    resumos = json.loads(capsys.readouterr().out)
    assert resumos[0]["formato"] == "r2"
    assert 90 <= resumos[0]["duracao_estimada_s"] <= 100


def test_cli_exportar(capsys, tmp_path, sem_rede):
    saida = tmp_path / "piloto-r5"
    assert piloto.main([
        "exportar", str(PASTA / "r5_atlas.json"), "--saida", str(saida)]) == 0
    resumo = json.loads(capsys.readouterr().out)
    assert resumo["template"] == "sobreviva"
    dados = json.loads((saida / "roteiro.json").read_text(encoding="utf-8"))
    assert dados["roteiro_template"]["variantes"]["gancho"] == "atlas"
    assert dados["pais"] == "Brazil"


def test_cli_catalogo(capsys):
    assert piloto.main(["catalogo"]) == 0
    formatos = json.loads(capsys.readouterr().out)
    assert [item["formato"] for item in formatos] == list(piloto.FORMATOS_VALIDOS)
    assert formatos[-1]["variantes"] == {"gancho": ["atlas"],
                                         "fecho": ["ordem"]}


def test_cli_invalido_retorna_2(capsys, tmp_path):
    roteiro = _exemplo("r3_duelo.json")
    roteiro["falas"].pop(3)
    caminho = tmp_path / "quebrado.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    assert piloto.main(["validar", str(caminho)]) == 2
    assert "sequencia de batidas" in capsys.readouterr().err


def test_r1_pergunta_deve_encerrar_a_fala():
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro["falas"][-1]["texto"] += " Stay safe."
    with pytest.raises(ValueError, match="fecho pergunta"):
        piloto.validar_roteiro(roteiro)


def test_ritmo_do_pesadelo_muda_a_duracao():
    roteiro = _exemplo("r4_pesadelo.json")
    roteiro["variantes"]["ritmo"] = "atmosferico"
    with pytest.raises(ValueError, match="duracao"):
        piloto.validar_roteiro(roteiro)


@pytest.mark.parametrize("arquivo", sorted(PASTA.glob("*.json")), ids=lambda p: p.stem)
def test_avulso_preserva_falas_e_passagem_pelo_pipeline(arquivo, tmp_path, monkeypatch):
    from dramamuse import abertura, llm, pipeline
    from dramamuse.contrato import EN_FOLCLORE

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    original = piloto.carregar_roteiro(arquivo)
    md = piloto.exportar(original, tmp_path / f"{arquivo.stem}.md")
    dados = pipeline.ler_avulso(str(md))
    assert abertura.checar_abertura(dados, exigir_gancho_tela=True) == []
    assert abertura.checar_gancho_forte(dados) == []
    validado = llm._normalizar_en(dict(dados), dados["id"], EN_FOLCLORE)
    formato = registro.formato_para_prompt(dados["roteiro_template"])
    assert pipeline.problemas_duracao_formato(validado, formato) == []
    assert " ".join(c["fala"] for c in validado["cenas"]).split() == " ".join(
        f["texto"] for f in original["falas"]).split()
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    monkeypatch.setenv(registro.ENV_FIXO, original["template"])
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado" if original["formato"] == "r4" else "dossie")

    class AntesDaMidia(Exception):
        pass

    def parar(*args, **kwargs):
        raise AntesDaMidia

    monkeypatch.setattr(pipeline, "_insumos_roteiro", parar)
    pasta = tmp_path / "episodio"
    with pytest.raises(AntesDaMidia):
        pipeline._gerar_episodio_corpo(str(pasta), dados["id"], dry_run=True,
                                       ct=EN_FOLCLORE, roteiro_avulso=dados)
    salvo = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert salvo["roteiro_template"] == dados["roteiro_template"]
    assert salvo["roteiro_template"]["variantes"] == original["variantes"]


@pytest.mark.parametrize("campo,valor,erro", [
    ("planos", [], "planos"),
    ("gancho_tela", "The thing at the end of your street", "abertura"),
])
def test_validacao_antecipa_erro_de_exportacao(campo, valor, erro):
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro[campo] = valor
    with pytest.raises(ValueError, match=erro):
        piloto.validar_roteiro(roteiro)


def test_exportar_nao_substitui_manifesto(tmp_path):
    destino = tmp_path / "manifesto.json"
    destino.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="reservado"):
        piloto.exportar(_exemplo("r1_sobreviva.json"), destino)
    assert destino.read_text() == "{}"


@pytest.mark.parametrize("arquivo", sorted(PASTA.glob("*.json")), ids=lambda p: p.stem)
def test_exemplo_cabe_tambem_na_previa_offline(arquivo):
    from dramamuse import tts

    dados = piloto.montar_roteiro_json(piloto.carregar_roteiro(arquivo))
    if dados["piloto"]["formato"] == "r4":
        from scripts import piloto_recortes
        duracao = sum(max(1.0, len(cena["fala"].split()) * 60 / piloto_recortes.PALAVRAS_POR_MINUTO_DRY)
                      for cena in dados["cenas"])
        duracao += (len(dados["cenas"]) - 1) * piloto_recortes.PAUSA_CENAS_S
    else:
        duracao = sum(max(4.0, len(cena["fala"].split()) * tts.SEGUNDOS_POR_PALAVRA)
                      for cena in dados["cenas"])
    minimo, maximo = dados["piloto"]["duracao_alvo_s"]
    assert minimo <= duracao <= maximo


def test_segunda_cena_com_frase_longa_falha():
    roteiro = _exemplo("r5_atlas.json")
    roteiro["falas"][1]["texto"] = roteiro["falas"][1]["texto"].replace(
        "ground. Beneath", "ground and beneath")
    with pytest.raises(ValueError, match="cena 2: 1a frase"):
        piloto.validar_roteiro(roteiro)


def test_capa_incompleta_falha():
    roteiro = _exemplo("r1_sobreviva.json")
    roteiro["gancho_tela"] = "The fire follows the"
    with pytest.raises(ValueError, match="capa termina"):
        piloto.validar_roteiro(roteiro)


@pytest.mark.parametrize("arquivo", sorted(PASTA.glob("*.json")), ids=lambda p: p.stem)
def test_piloto_planeja_tomadas_e_orienta_gemini(arquivo, monkeypatch, tmp_path):
    import re
    from dramamuse import pipeline, render, tts
    from dramamuse.contrato import EN_FOLCLORE as ct

    dados = piloto.montar_roteiro_json(piloto.carregar_roteiro(arquivo))
    cenas = dados["cenas"]
    if arquivo.stem.startswith("r2"):
        assert [f["card"]["medo"] for f in dados["falas"] if "card" in f] == [1, 2, 3, 4, 5]

    class Capturado(Exception):
        pass

    def capturar(falas, pasta, voz, dry_run, ritmo, estilos, *args, **kwargs):
        assert all("Brisk" not in e for e in estilos)
        alvos = [float(re.search(r"about ([0-9.]+) seconds", e)[1]) for e in estilos]
        lo, hi = dados["piloto"]["duracao_alvo_s"]
        assert lo <= sum(alvos) <= hi
        for durs in (alvos, [len(f.split()) * tts.SEGUNDOS_POR_PALAVRA for f in falas]):
            toms = render.planejar_tomadas(
                durs, [f"imagem-{i}.png" for i in range(len(cenas)*2)],
                ancoras=[[i["ancora"] for i in c["imagens"]] for c in cenas],
                cenas=cenas, tomadas_teto=ct.limites_tomadas(sum(durs))[1])
            assert toms[-1]["cena"] == len(cenas)
        raise Capturado

    monkeypatch.setattr(tts, "sintetizar_cenas", capturar)
    with pytest.raises(Capturado):
        pipeline._etapa_tts(str(tmp_path), dados,
                            [c["estilo_voz"] for c in cenas], ct=ct, voz=None, dry_run=False)


def test_avulso_piloto_invalido_para_antes_do_jev(tmp_path, monkeypatch):
    from dramamuse import pipeline, recuperacao, temas
    from dramamuse.contrato import EN_FOLCLORE
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    monkeypatch.setenv(registro.ENV_FIXO, "sobreviva")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "dossie")
    dados = piloto.montar_roteiro_json(_exemplo("r1_sobreviva.json"))
    dados["cenas"][0]["fala"] = "Would you survive?"
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: pytest.fail("Jev acionado"))
    with pytest.raises(recuperacao.Permanente, match="pergunta"):
        pipeline._gerar_episodio_corpo(str(tmp_path), dados["id"], ct=EN_FOLCLORE,
                                       dry_run=False, roteiro_avulso=dados)
    assert not (tmp_path / "template.json").exists()
    assert not (tmp_path / "roteiro_template.json").exists()


def test_atlas_com_artigo_depois_da_ameaca():
    r = _exemplo("r5_atlas.json")
    r["pais"] = "the Philippines"
    r["falas"][0]["texto"] = r["falas"][0]["texto"].replace(
        "In Brazil, the dust whistles your name.", "The dust whistles your name in the Philippines.")
    piloto.validar_roteiro(r)


def test_pesadelo_aceita_exclamacao_antes_da_pergunta():
    r = _exemplo("r4_pesadelo.json")
    r["variantes"]["abertura"] = "direta"
    r["falas"][0]["texto"] = r["falas"][0]["texto"].replace("door.", "door!", 1)
    piloto.validar_roteiro(r)
