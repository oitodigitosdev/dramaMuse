"""E1: plano causal antes da prosa, so na geracao nova EN (offline, mocks)."""
import copy
import json
import os

import pytest

from dramamuse import llm, pipeline, plano_causal, temas
from dramamuse.contrato import EN_FOLCLORE, PT_40S
from dramamuse.roteiros import registro

GANCHO = "Mara locked the boathouse door with her own key"
ORDEM = "STAY OFF THE WET STEPS"
JUSTIFICATIVA_SECRETA = "justificativa-secreta-e1-xyz"


def _falas(ordem=False, pergunta=False):
    primeira = GANCHO + "."
    if ordem:
        primeira += f" In Brazil, if the tide pushes handprints, {ORDEM}."
    falas = [
        primeira + " The tide pushed wet handprints up the glass."
                   " Mara counted the missing oar twice.",
        "Old Tomas lifted the brass lantern and knocked the salt tin over.",
        "The lantern swung without a hand and the tin rolled uphill.",
        "Mara traded her dry boots for a rope ladder over the black water.",
        "The handprints faded from the glass when she cut the mooring line.",
        "The boathouse stood empty with the ladder gone at dawn.",
    ]
    if pergunta:
        falas[-1] += " Would you have traded the boots?"
    elif ordem:
        # Atlas/E0: ordem repetida na PENULTIMA; consequencia na ultima.
        falas[-2] += f" Then {ORDEM}."
        falas[-1] += " The wet steps stayed empty at dawn."
    return falas


def _plano(falas):
    ancoras = [
        "locked the boathouse door",
        "lifted the brass lantern",
        "lantern swung without a hand",
        "traded her dry boots",
        "cut the mooring line",
        "stood empty with the ladder gone",
    ]
    acoes = [
        ("Mara locks the boathouse door with a brass key",
         "the boathouse is sealed from the tide",
         "wet handprints climb the glass"),
        ("Tomas lifts the brass lantern and knocks the salt tin",
         "the lantern tilts over the salt",
         "the salt tin rolls across the boards"),
        ("the lantern swings by itself and pushes the tin uphill",
         "no hand holds the lantern",
         "the tin stops against the locked door"),
        ("Mara trades dry boots for a rope ladder over black water",
         "her feet lose the dry floor",
         "the black water reaches the ladder rungs"),
        ("Mara cuts the mooring line with the boathouse key",
         "the boat leaves the boathouse wall",
         "the handprints fade from the glass"),
        ("Mara abandons the ladder and watches the empty boathouse",
         "the boathouse and ladder are gone",
         "only wet boards remain at dawn"),
    ]
    cenas = []
    for i, (ancora, acao) in enumerate(zip(ancoras, acoes, strict=True)):
        assert ancora in falas[i]
        cenas.append({
            "agente": "Mara" if i != 1 else "Tomas",
            "objetivo": f"objetivo proprio da cena {i + 1}",
            "informacao_conhecida": f"o publico ja sabe o fato {i + 1}",
            "informacao_oculta": f"a autoria do sinal {i + 1} segue oculta",
            "acao": acao[0], "mudanca": acao[1], "consequencia": acao[2],
            "ancora_fala": ancora,
        })
    return {
        "fato_central": "a tide that leaves handprints on locked glass",
        "ameaca": "the tide handprint on the glass",
        "regra": "never trust a sealed door when the tide writes on it",
        "virada": "the boat leaves when the mooring line is cut",
        "preco": "Mara loses the dry boots and the ladder",
        "ganchos": [
            {"tipo": "consequencia", "texto": GANCHO,
             "prova_visivel": "handprints on the locked glass",
             "notas": {"especificidade": 5, "prova_visivel": 4,
                       "viabilidade": 5, "vinculo_fecho": 5}},
            {"tipo": "contradicao", "texto": "The locked boathouse opened itself",
             "prova_visivel": "the door swinging open",
             "notas": {"especificidade": 4, "prova_visivel": 4,
                       "viabilidade": 4, "vinculo_fecho": 4}},
            {"tipo": "escolha_urgente", "texto": "Run past the tide or climb the roof",
             "prova_visivel": "the ladder over black water",
             "notas": {"especificidade": 3, "prova_visivel": 3,
                       "viabilidade": 5, "vinculo_fecho": 3}},
        ],
        "escolha": {"tipo": "consequencia", "texto": GANCHO,
                    "justificativa": JUSTIFICATIVA_SECRETA},
        "continuacao": {
            "prova_frase": "The tide pushed wet handprints up the glass",
            "preco_frase": "Mara counted the missing oar twice",
        },
        "cenas": cenas,
        "promessas": [
            {"texto": "quem escreveu no vidro trancado?",
             "ancora_fala": GANCHO,
             "cena_pagamento": 5,
             "ancora_pagamento": "cut the mooring line"},
            {"texto": "a lanterna se mexe sozinha?",
             "ancora_fala": "lifted the brass lantern",
             "cena_pagamento": 4,
             "ancora_pagamento": "traded her dry boots"},
        ],
    }


def _roteiro(ordem=False, pergunta=False):
    return {"titulo": "The Boathouse Tide",
            "criatura": "tide handprint",
            "cenas": [{"fala": f} for f in _falas(ordem, pergunta)],
            "plano_causal": _plano(_falas(ordem, pergunta))}


def _validar(dados, **kw):
    return plano_causal.validar_plano_causal(dados, **kw)


def test_plano_valido_passa_sem_formato_e_nos_formatos():
    assert _validar(_roteiro()) == []
    ficha = registro.formato_para_prompt(
        {"template": "sobreviva", "versao": 1,
         "variantes": {"gancho": "would_you", "fecho": "pergunta"}}, "ficha")
    assert _validar(_roteiro(pergunta=True), formato=ficha,
                    template_video="ficha") == []
    atlas = registro.formato_para_prompt(
        {"template": "sobreviva", "versao": 1,
         "variantes": {"gancho": "atlas", "fecho": "ordem"}}, "atlas")
    assert _validar(_roteiro(ordem=True), formato=atlas,
                    template_video="atlas") == []
    assert _validar(_roteiro(), template_video="roleta") != []  # prova na cena 1
    roleta = _roteiro(pergunta=True)
    roleta["cenas"][1]["fala"] += (" The tide pushed wet handprints up the "
                                   "glass. Mara counted the missing oar twice.")
    roleta["plano_causal"]["continuacao"] = {
        "prova_frase": "The tide pushed wet handprints up the glass",
        "preco_frase": "Mara counted the missing oar twice"}
    # Roleta valida (E0): perigo fisico curto + pergunta, <=10 palavras
    # antes do '?'; escolha.texto e a 1a frase (sem '?').
    roleta["cenas"][0]["fala"] = ("Mara locked the boathouse door. "
                                  "Would you survive?")
    curta = "Mara locked the boathouse door"
    roleta["plano_causal"]["ganchos"][0]["texto"] = curta
    roleta["plano_causal"]["escolha"]["texto"] = curta
    roleta["plano_causal"]["promessas"][0]["ancora_fala"] = curta
    assert _validar(roleta, template_video="roleta") == []
    # E composicao E0 da roleta tambem aceita essa abertura.
    assert pipeline.problemas_composicao(roleta, "roleta") == []


def test_plano_ausente_e_obrigatorio_na_geracao_nova():
    dados = _roteiro()
    del dados["plano_causal"]
    problemas = _validar(dados)
    assert any("plano_causal:" in p and "ausente" in p for p in problemas)


@pytest.mark.parametrize("mutacao, trecho", [
    (lambda p: p.update({"ganchos": p["ganchos"][:2]}), "exatamente 3"),
    (lambda p: p["ganchos"][0].update(
        {"notas": {"especificidade": 1, "prova_visivel": 1,
                   "viabilidade": 1, "vinculo_fecho": 1}}), "escolha"),
    (lambda p: p["escolha"].update(texto="A different opening entirely"),
     "escolha"),
    (lambda p: p["continuacao"].update(
        preco_frase="The tide pushed wet handprints up the glass",
        prova_frase="Mara counted the missing oar twice"), "ordem prova"),
    (lambda p: p["cenas"].pop(), "1 registro por cena"),
    (lambda p: p["cenas"][2].update(ancora_fala="frase que nao existe"),
     "ancora_fala nao esta literalmente"),
    (lambda p: p["cenas"][3].update(mudanca=p["cenas"][0]["mudanca"]),
     "mudanca repete"),
    (lambda p: p["cenas"][2].update(
        acao=p["cenas"][1]["acao"], mudanca=p["cenas"][1]["mudanca"],
        consequencia=p["cenas"][1]["consequencia"]), "repete a cena anterior"),
    (lambda p: p["promessas"][0].update(cena_pagamento=1), "posterior"),
    (lambda p: p["promessas"][0].update(ancora_pagamento="nao esta la"),
     "ancora_pagamento"),
    (lambda p: p.update({"promessas": []}), "promessas"),
])
def test_plano_invalido_e_rejeitado_pontualmente(mutacao, trecho):
    dados = _roteiro()
    mutacao(dados["plano_causal"])
    assert any(trecho in p for p in _validar(dados)), _validar(dados)


def test_fecho_pergunta_e_ordem_nos_lugares_certos():
    pergunta = {"template": "sobreviva",
                "variantes": {"gancho": "would_you", "fecho": "pergunta"}}
    assert any("fecho=pergunta" in p
               for p in _validar(_roteiro(), formato=pergunta))
    ordem = {"template": "sobreviva",
             "variantes": {"gancho": "atlas", "fecho": "ordem"}}
    assert any("fecho=ordem" in p
               for p in _validar(_roteiro(), formato=ordem))
    pesadelo = {"template": "pesadelo", "variantes": {}}
    assert any("pesadelo" in p
               for p in _validar(_roteiro(pergunta=True), formato=pesadelo))
    for nome in ("top5", "duelo"):
        fmt = {"template": nome, "variantes": {}}
        assert any("pergunta final" in p
                   for p in _validar(_roteiro(), formato=fmt))


def test_escolha_no_meio_da_primeira_frase_nao_vale():
    # Prova do sino: trecho no meio da 1a frase nao e o gancho escolhido.
    dados = _roteiro()
    meio = "locked the boathouse door with her own key"
    dados["plano_causal"]["ganchos"][0]["texto"] = meio
    dados["plano_causal"]["escolha"]["texto"] = meio
    problemas = _validar(dados)
    assert any("IGUAL a 1a frase" in p for p in problemas), problemas


def test_ancora_parcial_dentro_de_palavra_nao_vale():
    dados = _roteiro()
    dados["cenas"][1]["fala"] += " The ferry docked at dawn beside the pier."
    dados["plano_causal"]["cenas"][1]["ancora_fala"] = "erry docked at dawn"
    assert not plano_causal._em("err", "the ferry docked at dawn")
    problemas = _validar(dados)
    assert any("ancora_fala nao esta literalmente" in p for p in problemas), problemas


def test_ancora_curta_menos_de_tres_palavras_nao_vale():
    dados = _roteiro()
    dados["plano_causal"]["cenas"][2]["ancora_fala"] = "lantern swung"
    problemas = _validar(dados)
    assert any("menos de 3 palavras" in p for p in problemas), problemas


def test_prova_embutida_no_hook_e_sobreposicao_prova_preco_falham():
    dados = _roteiro()
    dados["plano_causal"]["continuacao"]["prova_frase"] = \
        "Mara locked the boathouse"
    assert any("embutida no hook" in p for p in _validar(dados))
    dados = _roteiro()
    dados["plano_causal"]["continuacao"]["preco_frase"] = \
        "wet handprints up the glass"
    assert any("sobreposicao" in p for p in _validar(dados))


def test_prova_repetida_depois_do_hook_vale():
    dados = _roteiro()
    dados["cenas"][0]["fala"] = (
        GANCHO + ". Mara locked the boathouse door again."
        " The tide pushed wet handprints up the glass."
        " Mara counted the missing oar twice.")
    dados["plano_causal"]["continuacao"] = {
        "prova_frase": "Mara locked the boathouse door",
        "preco_frase": "The tide pushed wet handprints"}
    assert _validar(dados) == []


def test_mesma_acao_com_nova_mudanca_e_consequencia_passa():
    dados = _roteiro()
    cenas = dados["plano_causal"]["cenas"]
    cenas[3]["acao"] = cenas[1]["acao"]
    assert _validar(dados) == []


def test_mesma_acao_sem_consequencia_nova_e_estagnacao():
    dados = _roteiro()
    cenas = dados["plano_causal"]["cenas"]
    cenas[3]["acao"] = cenas[1]["acao"]
    cenas[3]["consequencia"] = cenas[1]["consequencia"]
    problemas = _validar(dados)
    assert any("estagnacao" in p and "acao repete" in p
               for p in problemas), problemas


def test_fala_identica_adjacente_com_metadados_diferentes_falha():
    dados = _roteiro()
    dados["cenas"][1]["fala"] = dados["cenas"][0]["fala"]
    dados["plano_causal"]["cenas"][1]["ancora_fala"] = "Mara locked the"
    problemas = _validar(dados)
    assert any("fala identica a cena 1" in p for p in problemas), problemas


def test_ordem_atlas_so_na_ultima_falha_e_na_penultima_passa():
    atlas = {"template": "sobreviva",
             "variantes": {"gancho": "atlas", "fecho": "ordem"}}
    dados = _roteiro(ordem=True)
    dados["cenas"][-2]["fala"] = dados["cenas"][-2]["fala"].replace(
        f" Then {ORDEM}.", "")
    dados["cenas"][-1]["fala"] += f" Then {ORDEM}."
    assert any("penultima" in p
               for p in _validar(dados, formato=atlas)), _validar(dados, formato=atlas)
    # Ordem tambem na ultima (3a vez) nao e exigida nem proibida.
    dados = _roteiro(ordem=True)
    dados["cenas"][-1]["fala"] += f" Then {ORDEM}."
    assert _validar(dados, formato=atlas,
                    template_video="atlas") == []


def _irmao_copia():
    dados = _roteiro()
    plano = dados["plano_causal"]
    for registro_cena in plano["cenas"]:
        for campo in ("acao", "mudanca", "consequencia"):
            registro_cena[campo] = (registro_cena[campo]
                                    .replace("Mara", "Lena")
                                    .replace("Tomas", "Rui"))
    # Falas tambem com nomes trocados: copia por falas x falas.
    for cena in dados["cenas"]:
        cena["fala"] = (cena["fala"].replace("Mara", "Lena")
                        .replace("Tomas", "Rui"))
    dados["titulo"] = "Outra historia"
    return dados


def _irmao_pre_e1_copia():
    dados = _irmao_copia()
    del dados["plano_causal"]
    return dados


def _irmao_distinto():
    dados = _roteiro()
    acoes = [
        "the ferryman rows the cable ferry through ice fog",
        "a bell rings under the river ice",
        "the ferry cable snaps against the pier",
        "the ferryman dives beneath the black hull",
        "the bell stops when the hatch closes",
        "the ferry drifts empty past the far shore",
    ]
    for registro_cena, acao in zip(dados["plano_causal"]["cenas"], acoes, strict=True):
        registro_cena["acao"] = acao
        registro_cena["mudanca"] = acao + " cambia o estado"
        registro_cena["consequencia"] = acao + " cobra o preco"
    # Falas de outro mecanismo (mesmo esqueleto de formato pergunto apenas
    # no controle de copia): sem isso falas x falas veria a mesma fala.
    dados["cenas"] = [{"fala": fala} for fala in (
        "The ferryman rows the cable ferry through ice fog at dawn.",
        "A bell rings under the river ice beside the pier.",
        "The ferry cable snaps against the pier in the fog.",
        "The ferryman dives beneath the black hull of the ferry.",
        "The bell stops when the hatch closes over the ice.",
        "The ferry drifts empty past the far shore. "
        "Would you have dived under the hull?",
    )]
    return dados


def test_copia_estrutural_com_nomes_trocados_e_detectada():
    dados = _roteiro()
    problemas = _validar(dados, historico=[_irmao_copia()])
    assert any("copia um roteiro irmao" in p for p in problemas)
    # Irmao pre-E1 (sem plano): falas x falas tambem detecta.
    problemas = _validar(dados, historico=[_irmao_pre_e1_copia()])
    assert any("copia um roteiro irmao" in p for p in problemas)
    # Controle valido: mesmo formato/pergunta, mecanismo e falas outros.
    assert _validar(dados, historico=[_irmao_distinto()]) == []


def test_historico_exclui_proprio_ep_e_exige_aprovado_recente(tmp_path):
    out = tmp_path / "out"
    propria = out / "ep-novo"
    irmao = out / "ep-irmao"
    velho = out / "ep-velho"
    for pasta in (propria, irmao, velho):
        pasta.mkdir(parents=True)
    aprovado = _irmao_copia()
    aprovado["jev"] = {"aprovado": True, "nota": 9.0}
    (propria / "roteiro.json").write_text(json.dumps(aprovado))
    (irmao / "roteiro.json").write_text(json.dumps(aprovado))
    antigo = dict(aprovado)
    (velho / "roteiro.json").write_text(json.dumps(antigo))
    velho_mtime = (velho / "roteiro.json").stat().st_mtime - 20 * 86400
    os.utime(velho / "roteiro.json", (velho_mtime, velho_mtime))
    reprovado = out / "ep-reprovado"
    reprovado.mkdir()
    nao_aprovado = _irmao_copia()
    nao_aprovado["jev"] = {"aprovado": False, "nota": 5.0}
    (reprovado / "roteiro.json").write_text(json.dumps(nao_aprovado))
    # Symlinks (pasta e arquivo) e JSON invalido nunca entram no historico.
    os.symlink(str(irmao), str(out / "ep-link-pasta"))
    pasta_link_arquivo = out / "ep-link-arquivo"
    pasta_link_arquivo.mkdir()
    os.symlink(str(irmao / "roteiro.json"),
               str(pasta_link_arquivo / "roteiro.json"))
    quebrado = out / "ep-quebrado"
    quebrado.mkdir()
    (quebrado / "roteiro.json").write_text("{json invalido")

    historico = plano_causal.carregar_historico(str(out), str(propria))
    assert historico == [aprovado]


def test_prompt_en_pede_o_plano_e_o_pt_nao():
    from dramamuse import llm_prompt
    from dramamuse.contrato import PT_40S
    prompt_en = llm_prompt._prompt_usuario_en("tema", EN_FOLCLORE)
    for trecho in ("plano_causal", "consequencia", "contradicao",
                   "escolha_urgente", "especificidade", "prova_visivel",
                   "viabilidade", "vinculo_fecho", "justificativa",
                   "ancora_fala", "cena_pagamento", "informacao_oculta",
                   # mini-esquema inequívoco, campos aninhados exatos
                   "ganchos[].texto", "ganchos[].prova_visivel",
                   "ganchos[].notas.prova_visivel", "promessas[].texto",
                   "promessas[].ancora_fala", "promessas[].ancora_pagamento",
                   "escolha.texto", "continuacao.prova_frase",
                   "continuacao.preco_frase", "fato_central", "ameaca",
                   "regra", "virada", "preco",
                   # abertura 0-2 / prova 2-5 / preco 5-10 como alvos
                   "0-2", "2-5", "5-10", "never a reason to pad",
                   # formatos: atlas penultima, roleta, R4
                   "PENULTIMATE", "roleta", "R4 pesadelo",
                    # E1 editorial (plano astra15): motivacao visivel, cronologia/
                    # saber do narrador, origem dos objetos, excecao preparada com
                    # preco, fecho especifico ressignificando a abertura e
                    # viabilidade = encenavel com assets simples/custo baixo
                    "simple assets", "low cost", "visible motivation",
                    "narrator's knowledge", "origin of every object",
                    "supernatural exception", "resignify",
                    "could not close another legend",
                    "BEFORE the mandatory closing question"):
        assert trecho in prompt_en, trecho
    assert "plano_causal" not in llm_prompt._prompt_usuario("tema", PT_40S)


def test_jev_e1_recebe_reconstrucao_sem_plano_nem_justificativa(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    capturado = {}

    def consultar(estado, perguntas):
        capturado["estado"] = estado
        capturado["perguntas"] = perguntas
        return {
            "qualidade": {"type": "score", "score": 9},
            "gancho": {"type": "score", "score": 9},
            "reconstrucao_causal": {"type": "score", "score": 4},
        }

    chamadas = {"n": 0}

    def consultar_contando(estado, perguntas):
        chamadas["n"] += 1
        return consultar(estado, perguntas)

    monkeypatch.setattr(temas, "consultar_jev", consultar_contando)
    dados = _roteiro()
    # Pistas de autor fora das falas: continuity/desfecho, structure etc.
    segredos = ["desfecho-secreto-e1", "estrutura-secreta-e1",
                "continuidade-secreta-e1", "criatura-secreta-e1",
                "titulo-secreto-e1"]
    dados["desfecho"] = segredos[0]
    dados["estrutura"] = segredos[1]
    dados["continuidade"] = segredos[2]
    dados["criatura"] = segredos[3]
    dados["titulo"] = segredos[4]
    nota, motivo = temas.julgar_roteiro(dados, continuidade="contexto-secreto-e1")
    # Sem retry extra dentro do julgamento: uma unica chamada ao Jev.
    assert chamadas["n"] == 1
    assert nota == pytest.approx(4 / 9 * 10)
    assert "causal reconstruction" in motivo
    assert "spoken line" in motivo
    assert set(capturado["perguntas"]) == {
        "qualidade", "gancho", "reconstrucao_causal"}
    instrucoes = capturado["perguntas"]["reconstrucao_causal"]["instructions"]
    for trecho in ("Reconstruct", "threat", "rule", "turn", "price",
                   "NOT shown", "prior knowledge of the legend",
                   "ONLY scenes[].speech", "ignore hook_pieces",
                   # E1 editorial (plano astra15) tambem cobrado na reconstrucao
                   "chronology", "visible motivation",
                   "where each used object came from", "narrator knowledge",
                   "supernatural exception",
                   "could close another legend", "resignifying",
                   "particular opening object or clue",
                   "before any mandatory closing question"):
        assert trecho in instrucoes
    visivel = json.dumps(capturado, ensure_ascii=False)
    assert JUSTIFICATIVA_SECRETA not in visivel
    assert "plano_causal" not in json.dumps(capturado["estado"])
    assert "prova_visivel" not in json.dumps(capturado["estado"])
    for segredo in segredos + ["contexto-secreto-e1"]:
        assert segredo not in json.dumps(capturado["estado"]), segredo
    estado = capturado["estado"]
    assert estado["continuity"] == estado["structure"] \
        == estado["creature"] == estado["title"] \
        == estado["continuidade_contexto"] == ""
    # As falas, essas sim, chegam intactas.
    assert [c["speech"] for c in estado["scenes"]] \
        == [c["fala"] for c in dados["cenas"]]
    assert all("estilo_voz" not in cena for cena in estado["scenes"])


def test_pacote_e1_gancho_completo_sem_vazamento_e_pt_intacto():
    dados = _roteiro()
    segredos = ["desfecho-secreto-e1", "estrutura-secreta-e1",
                "continuidade-secreta-e1", "criatura-secreta-e1",
                "titulo-secreto-e1", "contexto-secreto-e1",
                "estilo-secreto-e1"]
    dados["desfecho"] = segredos[0]
    dados["estrutura"] = segredos[1]
    dados["continuidade"] = segredos[2]
    dados["criatura"] = segredos[3]
    dados["titulo"] = segredos[4]
    dados["cenas"][0]["estilo_voz"] = segredos[6]
    dados["gancho_tela"] = {"texto": "THE TIDE WROTE BACK",
                            "imagem_frame0": "wet handprint on locked glass"}
    dados["cenas"][0]["imagens"] = [
        {"ancora": 0.0, "descricao": "boathouse door and brass key"}]

    # E1 (EN efetivo via _pacote_jev): hook_pieces integral para a pergunta
    # gancho do mesmo pacote, sem vazar plano/justificativa/pistas de autor.
    _ct, _design, estado = temas._pacote_jev(
        dados, segredos[5], contrato=EN_FOLCLORE)
    assert _ct.nome == "en_folclore"
    assert estado["hook_pieces"] == temas._hook_pieces(dados)
    assert estado["hook_pieces"] == {
        "first_spoken_sentence": GANCHO,
        "screen_text": "THE TIDE WROTE BACK",
        "frame_zero_image": "wet handprint on locked glass",
        "first_scene_image": "boathouse door and brass key",
    }
    assert estado["title"] == estado["continuity"] == estado["structure"] \
        == estado["creature"] == estado["continuidade_contexto"] == ""
    assert all("estilo_voz" not in cena for cena in estado["scenes"])
    visivel = json.dumps(estado, ensure_ascii=False)
    assert "plano_causal" not in visivel
    for segredo in segredos + [JUSTIFICATIVA_SECRETA]:
        assert segredo not in visivel, segredo
    instrucoes = temas._perguntas_qualidade_roteiro(
        e1=True)["reconstrucao_causal"]["instructions"]
    assert "ONLY scenes[].speech" in instrucoes
    assert "ignore hook_pieces" in instrucoes

    # PT com plano inesperado: o contrato efetivo manda — nada e stripped,
    # como no legado (titulo/criatura/estrutura/continuidade/estilo intactos).
    _ct_pt, _design_pt, estado_pt = temas._pacote_jev(
        dados, segredos[5], contrato=PT_40S)
    assert _ct_pt.nome == "pt_40s"
    assert estado_pt["hook_pieces"] == estado["hook_pieces"]
    assert estado_pt["title"] == segredos[4]
    assert estado_pt["creature"] == segredos[3]
    assert estado_pt["structure"] == segredos[1]
    assert estado_pt["continuity"] == segredos[2]
    assert estado_pt["continuidade_contexto"] == segredos[5]
    assert estado_pt["scenes"][0]["estilo_voz"] == segredos[6]
    # montar_estado_roteiro direto com ct explicito segue a mesma regra.
    assert temas.montar_estado_roteiro(dados, ct=PT_40S)["title"] == segredos[4]
    assert temas.montar_estado_roteiro(
        dados, ct=EN_FOLCLORE)["hook_pieces"]["screen_text"] \
        == "THE TIDE WROTE BACK"


def test_jev_e1_ausencia_e_aprovacao_da_reconstrucao(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    dados = _roteiro()
    monkeypatch.setattr(temas, "consultar_jev", lambda estado, perguntas: {
        "qualidade": {"type": "score", "score": 9},
        "gancho": {"type": "score", "score": 9}})
    with pytest.raises(RuntimeError):
        temas.julgar_roteiro(dados)
    monkeypatch.setattr(temas, "consultar_jev", lambda estado, perguntas: {
        "qualidade": {"type": "score", "score": 9},
        "gancho": {"type": "score", "score": 9},
        "reconstrucao_causal": {"type": "score", "score": 9}})
    nota, motivo = temas.julgar_roteiro(dados)
    assert nota == pytest.approx(10.0)
    assert "causal reconstruction" not in motivo


def test_estado_sem_plano_mantem_pistas_de_sempre(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    dados = _roteiro()
    del dados["plano_causal"]
    dados["desfecho"] = "desfecho-legado"
    dados["estrutura"] = "estrutura-legada"
    estado = temas.montar_estado_roteiro(dados)
    assert estado["continuity"] == "desfecho-legado"
    assert estado["structure"] == "estrutura-legada"
    assert estado["title"] == dados["titulo"]


def test_feedback_reconstrucao_baixa_e_especifico():
    from dramamuse import llm_prompt
    msg = llm_prompt.feedback_qualidade(
        4.4, "causal reconstruction 4.4/10 (turn or price missing)", EN_FOLCLORE)
    for trecho in ("CAUSAL RECONSTRUCTION FIX", "threat", "rule", "turn",
                   "price", "specific spoken line", "prior knowledge"):
        assert trecho in msg, trecho


def test_jev_sem_plano_mantem_perguntas_e_vinculo_de_sempre(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    assert set(temas._perguntas_qualidade_roteiro()) == {"qualidade", "gancho"}
    dados = _roteiro()
    del dados["plano_causal"]
    vinculo = temas.vinculo_jev(dados, False)
    assert set(vinculo) == {"schema", "roteiro_sha256", "estado_sha256",
                            "regras_sha256", "modelo", "provedor_sha256",
                            "origem", "mapeamento"}
    assert temas.recibo_jev_valido({"nota": 9.0, "aprovado": True, "corte": 8.0,
                                    "vinculo": vinculo}, dados, False)


def test_vinculo_e1_muda_o_hash_e_amarrar_o_plano(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    dados = _roteiro()
    vinculo = temas.vinculo_jev(dados, False)
    jev = {"nota": 9.0, "aprovado": True, "corte": 8.0, "vinculo": vinculo}
    assert temas.recibo_jev_valido(jev, dados, False)
    assert not temas.recibo_jev_obsoleto(jev, dados, False)
    adulterado = copy.deepcopy(dados)
    adulterado["plano_causal"]["cenas"][0]["acao"] = "outra acao qualquer"
    assert not temas.recibo_jev_valido(jev, adulterado, False)
    sem_plano = _roteiro()
    del sem_plano["plano_causal"]
    assert temas.vinculo_jev(sem_plano, False)["regras_sha256"] \
        != vinculo["regras_sha256"]


def _roteiro_en_json(com_plano=True):
    enchimento = " ".join(["river fog bells rope"] * 8)
    cenas = []
    for fala in _falas():
        cenas.append({
            "fala": f"{fala} {enchimento}",
            "estilo_voz": "hushed and close",
            "imagens": [
                {"ancora": 0.25,
                 "descricao": "tide handprint on boathouse glass at night, "
                              "take one",
                 "personagens": "one 40-year-old woman",
                 "enquadramento": "close-up"},
                {"ancora": 0.65,
                 "descricao": "boathouse door and brass key at night",
                 "personagens": "one 40-year-old woman",
                 "enquadramento": "medium shot"},
            ],
        })
    dados = {
        "titulo": "The Boathouse Tide", "estrutura": "found_diary",
        "criatura": "tide handprint", "local": "the river boathouse",
        "gancho": "hook", "tipo_twist": "twist", "desfecho": "ending",
        "cenas": cenas, "humor_bgm": "noturno_neutro",
        "gancho_tela": {"texto": "THE TIDE WROTE BACK",
                        "imagem_frame0": "tide handprint on glass close-up"},
        "metadados": {"titulo_post": "The Boathouse Tide",
                      "descricao": "desc", "hashtags": ["#horror"],
                      "comentario_fixado": "Would you cut the line?"},
    }
    if com_plano:
        dados["plano_causal"] = _plano(_falas())
    return json.dumps(dados)


def _preparar_integracao(monkeypatch, tmp_path, respostas,
                         scores_reconstrucao=None):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    for chave in ("DRAMAMUSE_TEMPLATE", "DRAMAMUSE_TEMPLATES_ROTACAO",
                  "DRAMAMUSE_ROTEIRO", "DRAMAMUSE_ROTEIROS_ROTACAO"):
        monkeypatch.delenv(chave, raising=False)
    eventos = {"llm": [], "jev": [], "tts": [], "img": [], "historico": 0}
    fila = list(respostas)
    fila_scores = list(scores_reconstrucao or [])

    def llm_falso(base, model, chave, mensagens, **k):
        eventos["llm"].append(mensagens)
        return fila.pop(0)

    def jev_falso(estado, perguntas):
        eventos["jev"].append((estado, perguntas))
        return {"qualidade": {"type": "score", "score": 9},
                "gancho": {"type": "score", "score": 9},
                "reconstrucao_causal": {
                    "type": "score",
                    "score": fila_scores.pop(0) if fila_scores else 9}}

    historico_real = plano_causal.carregar_historico

    def historico_contando(*args, **kwargs):
        eventos["historico"] += 1
        return historico_real(*args, **kwargs)

    monkeypatch.setattr(plano_causal, "carregar_historico", historico_contando)

    def tts_falso(*args, **kwargs):
        eventos["tts"].append(args)
        raise RuntimeError("chegou no tts apos o Jev")

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(pipeline.tts, "sintetizar_cenas", tts_falso)
    monkeypatch.setattr(pipeline.minimax, "gerar_imagem",
                        lambda *a, **k: eventos["img"].append(a))
    (tmp_path / "trilha.mp3").write_bytes(b"trilha de teste")
    monkeypatch.setattr(pipeline.musica, "escolher",
                        lambda *a, **k: str(tmp_path / "trilha.mp3"))
    monkeypatch.setattr(pipeline.musica, "credito_para_uso",
                        lambda p: "credito da trilha")
    return eventos


def test_integracao_reescreve_plano_invalido_sem_jev_nem_midia(
        monkeypatch, tmp_path):
    eventos = _preparar_integracao(
        monkeypatch, tmp_path,
        [_roteiro_en_json(com_plano=False), _roteiro_en_json(com_plano=True)])
    with pytest.raises(Exception) as exc:
        pipeline.rodar_tema("the boathouse tide", str(tmp_path / "out"))
    assert "chegou no tts" in str(exc.value)
    assert len(eventos["llm"]) == 2
    # A correcao e pontual, na mesma conversa, e so depois o Jev e chamado.
    assert "plano_causal" in eventos["llm"][1][-1]["content"]
    assert len(eventos["llm"][1]) > len(eventos["llm"][0])
    assert len(eventos["jev"]) == 1
    # Historico de copia carregado uma vez e reutilizado na correcao.
    assert eventos["historico"] == 1
    assert eventos["img"] == []
    estado, perguntas = eventos["jev"][0]
    assert "reconstrucao_causal" in perguntas
    assert JUSTIFICATIVA_SECRETA not in json.dumps(estado)


def test_integracao_plano_sempre_invalido_para_sem_jev_e_sem_midia(
        monkeypatch, tmp_path):
    eventos = _preparar_integracao(
        monkeypatch, tmp_path,
        [_roteiro_en_json(com_plano=False)] * 3)
    with pytest.raises(Exception) as exc:
        pipeline.rodar_tema("the boathouse tide", str(tmp_path / "out"))
    assert "plano_causal" in str(exc.value)
    assert len(eventos["llm"]) == 3
    assert eventos["historico"] == 1
    assert eventos["jev"] == []
    assert eventos["tts"] == []
    assert eventos["img"] == []


def test_integracao_reconstrucao_baixa_reescreve_com_feedback_especifico(
        monkeypatch, tmp_path):
    eventos = _preparar_integracao(
        monkeypatch, tmp_path,
        [_roteiro_en_json(com_plano=True), _roteiro_en_json(com_plano=True)],
        scores_reconstrucao=[4, 9])
    with pytest.raises(Exception) as exc:
        pipeline.rodar_tema("the boathouse tide", str(tmp_path / "out"))
    assert "chegou no tts" in str(exc.value)
    assert len(eventos["llm"]) == 2
    assert len(eventos["jev"]) == 2
    assert eventos["historico"] == 1
    feedback = eventos["llm"][1][-1]["content"]
    assert "CAUSAL RECONSTRUCTION FIX" in feedback
    for trecho in ("threat", "rule", "turn", "price", "spoken line"):
        assert trecho in feedback
