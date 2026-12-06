"""Regressoes de troca de nomes, normalizacao e validacao no roteiro modelado."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from dramamuse import artifacts, llm, modelado


def _criar_ref(tmp_path: Path, identificador: str, frases: list[dict],
               tomadas: list[dict] | None = None,
               descricao: str = "") -> dict:
    pasta = tmp_path / "referencias" / identificador
    pasta.mkdir(parents=True, exist_ok=True)
    duracao = max(f["fim_s"] for f in frases)
    if tomadas is None:
        terco = duracao / 3
        tomadas = [
            {"inicio_s": 0.0, "fim_s": terco, "tipo": "ilustracao",
             "assunto": "a figure", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "a figure in the dark in woodcut"},
            {"inicio_s": terco, "fim_s": terco * 2, "tipo": "ilustracao",
             "assunto": "a shadow", "enquadramento": "medium", "texto_tela": "",
             "prompt_imagem": "a shadow at the door in woodcut"},
            {"inicio_s": terco * 2, "fim_s": duracao, "tipo": "ilustracao",
             "assunto": "a road", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "a road at night in woodcut"},
        ]
    (pasta / "frases.json").write_text(json.dumps(frases), encoding="utf-8")
    (pasta / "storyboard.json").write_text(json.dumps({
        "tomadas": tomadas, "estilo": "woodcut", "narrador_em_camera": False,
    }), encoding="utf-8")
    return {
        "id": identificador,
        "pasta": str(pasta),
        "frases": str(pasta / "frases.json"),
        "storyboard": str(pasta / "storyboard.json"),
        "duracao_s": duracao,
        "descricao": descricao,
        "autor": "criador",
        "url": f"https://example.com/{identificador}",
        "views": 1000,
    }


def _fala(roteiro: dict) -> str:
    return " ".join(cena["fala"] for cena in roteiro["cenas"])


# 1. Possessivo 's nao vira variante
def test_possessivo_nao_vira_variante_e_mantem_apostrofo_s(tmp_path):
    ref = _criar_ref(tmp_path, "poss", [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "Carlos went to Carlos's house."},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "Carlos’s dog barked at the door."},
    ])
    roteiro = modelado.montar_roteiro(ref, [{"de": "Carlos", "para": "Diego"}])
    fala = _fala(roteiro)
    assert fala == "Diego went to Diego's house. Diego’s dog barked at the door."
    assert all("'" not in t["de"] and "’" not in t["de"]
               for t in roteiro["trocas_de_nome"])
    modelado.conferir_literal(ref, roteiro)


# 2. Maria->Sofia com MARIA e María no texto
def test_variantes_caixa_e_acento_de_nome_da_base_viram_o_mesmo_substituto(tmp_path):
    ref = _criar_ref(tmp_path, "maria-var", [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "Maria heard MARIA calling."},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "Then María opened the door."},
    ])
    roteiro = modelado.montar_roteiro(ref, [{"de": "Maria", "para": "SOFIA"}])
    fala = _fala(roteiro)
    assert fala == "Sofia heard Sofia calling. Then Sofia opened the door."
    modelado.conferir_literal(ref, roteiro)


# 3. de multipalavra nao troca palavras comuns (A vivid -> David)
def test_variante_multipalavra_nunca_troca_palavras_comuns(tmp_path):
    ref = _criar_ref(tmp_path, "john-miller", [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "John Miller could not sleep."},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "A vivid nightmare woke John Miller."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    fala = _fala(roteiro)
    assert fala == "David could not sleep. A vivid nightmare woke David."
    assert "A vivid" in fala
    modelado.conferir_literal(ref, roteiro)


# 4. Nome multipalavra dividido entre dois cues do VTT
def test_nome_multipalavra_dividido_entre_cues_passa_no_conferir_literal(tmp_path):
    ref = _criar_ref(tmp_path, "split-same-scene", [
        {"inicio_s": 0.0, "fim_s": 3.0, "texto": "One night John"},
        {"inicio_s": 3.0, "fim_s": 7.0, "texto": "miller heard a whisper."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    assert _fala(roteiro) == "One night David heard a whisper."
    modelado.conferir_literal(ref, roteiro)


def test_nome_multipalavra_dividido_entre_cenas_passa_no_conferir_literal(tmp_path):
    ref = _criar_ref(tmp_path, "split-cross-scene", [
        {"inicio_s": 0.0, "fim_s": 16.0,
         "texto": "Long into the freezing midnight John"},
        {"inicio_s": 16.0, "fim_s": 22.0,
         "texto": "miller heard footsteps behind him."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    assert len(roteiro["cenas"]) == 2
    assert _fala(roteiro) == (
        "Long into the freezing midnight David heard footsteps behind him.")
    modelado.conferir_literal(ref, roteiro)


# 5. _pessoa_plausivel recusa entidades acentuadas, compostas, hifen e tratamentos com ponto
@pytest.mark.parametrize("nome", [
    "Silbón",
    "Boitatá",
    "Charro Negro",
    "Teyau Kin",
    "Kuchisake-onna",
    "Mr. Smith",
    "Dr. Reyes",
])
def test_pessoa_plausivel_recusa_entidades_e_tratamentos(nome):
    texto = f"Everyone in the village feared {nome} after dark."
    assert not modelado._pessoa_plausivel(nome, texto)


# 6a. cultura_e_trocas: grafia com caixa diferente (Lallo->LALO + nomes [Lalo])
def test_cultura_e_trocas_unifica_grafia_em_caixa_alta_com_nome_inventado(monkeypatch):
    texto = "Lallo walked down the road. Lalo never returned."
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lalo"],
        "grafias": [{"errado": "Lallo", "certo": "LALO"}],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="lalo-a", evidencia="LALO")
    trocas = modelado.trocas_efetivas(resultado["trocas"], texto)
    fala = modelado.aplicar_trocas(texto, trocas)
    destinos = {t["para"] for t in trocas}
    assert len(destinos) == 1
    substituto = next(iter(destinos))
    assert substituto.casefold() != "lalo"
    assert fala == f"{substituto} walked down the road. {substituto} never returned."


# 6b. cultura_e_trocas: grafia Lallo->Lalo + nomes [Lallo]
def test_cultura_e_trocas_unifica_quando_errado_esta_em_nomes_inventados(monkeypatch):
    texto = "Lallo walked down the road. Lalo never returned."
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lallo"],
        "grafias": [{"errado": "Lallo", "certo": "Lalo"}],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="lalo-b", evidencia="Lalo")
    trocas = modelado.trocas_efetivas(resultado["trocas"], texto)
    fala = modelado.aplicar_trocas(texto, trocas)
    destinos = {t["para"] for t in trocas}
    assert len(destinos) == 1
    substituto = next(iter(destinos))
    assert substituto.casefold() != "lalo"
    assert "Lalo" not in fala and "Lallo" not in fala
    assert fala == f"{substituto} walked down the road. {substituto} never returned."


# 7. trocas_salvas nao grava cache em resposta invalida e usa escrita atomica
def test_trocas_salvas_nao_grava_cache_em_resposta_invalida(tmp_path, monkeypatch):
    ref = {"pasta": str(tmp_path)}
    respostas = iter([
        {"cultura": None, "trocas": [], "titulo": None, "capa": None},
        {"cultura": "mexicana", "trocas": [{"de": "Lalo", "para": "Diego"}]},
    ])
    chamadas = []

    def calcular():
        chamadas.append(1)
        return next(respostas)

    gravacoes = []
    original_atomic = artifacts.atomic_json

    def espiao_atomic(path, value):
        gravacoes.append(str(path))
        return original_atomic(path, value)

    monkeypatch.setattr(artifacts, "atomic_json", espiao_atomic)

    primeiro = modelado.trocas_salvas(ref, calcular)
    assert primeiro == {"cultura": None, "trocas": []}
    assert not (tmp_path / "trocas.json").exists()
    assert gravacoes == []

    segundo = modelado.trocas_salvas(ref, calcular)
    assert segundo == {"cultura": "mexicana",
                       "trocas": [{"de": "Lalo", "para": "Diego"}]}
    assert (tmp_path / "trocas.json").exists()
    assert len(gravacoes) == 1
    assert len(chamadas) == 2


# 8. _genero_do_nome ignora acento e usa primeiro nome
def test_genero_do_nome_sem_acento_e_primeiro_nome():
    assert modelado._genero_do_nome("María") == "feminino"
    assert modelado._genero_do_nome("Maria Santos") == "feminino"
    assert modelado._genero_do_nome("José García") == "masculino"
    femininos = set(modelado.base_de_nomes()["mexicana"]["feminino"])
    for nome in ("María", "Maria Santos"):
        subst = modelado._escolher_substituto(
            nome, "mexicana", f"{nome} heard a voice.", set(), "ref-gen")
        assert subst in femininos


# 9. _escolher_substituto e _nome_no_texto ignoram caixa e acento
def test_escolher_substituto_evita_nome_em_caixa_alta_ou_acentuado():
    assert modelado._nome_no_texto("Diego", "DIEGO ran into the woods.")
    assert modelado._nome_no_texto("Jose", "José ran into the woods.")
    masculinos = list(modelado.base_de_nomes()["mexicana"]["masculino"])
    outros_usados = {n.casefold() for n in masculinos if n not in ("Diego", "Carlos")}
    subst = modelado._escolher_substituto(
        "Carlos", "mexicana", "Carlos met DIEGO at midnight.",
        outros_usados, "ref-diego")
    assert subst is None


# 10. _titulo_valido e texto_da_capa recusam hashtag, @handle, emoji e nome inventado
@pytest.mark.parametrize("titulo_ruim", [
    "The Door #folklore",
    "The Door @darkcreator",
    "The Door 👻",
    "Carlos at the Door",
    "CARLOS at the Door",
    "María at the Door",
])
def test_titulo_valido_recusa_marcadores_e_nome_inventado(titulo_ruim):
    assert modelado._titulo_valido(
        titulo_ruim, "other description",
        nomes_inventados=["Carlos", "Maria"]) is None


def test_texto_da_capa_nao_vaza_nome_inventado_via_titulo_llm(tmp_path):
    capa = modelado.texto_da_capa(
        None,
        "Diego heard footsteps outside.",
        "Diego heard footsteps outside.",
        titulo_llm="Carlos in the Woods",
        nomes_inventados=["Carlos"],
    )
    assert "Carlos" not in capa

    ref = _criar_ref(tmp_path, "titulo-vaza", [
        {"inicio_s": 0.0, "fim_s": 8.0,
         "texto": "Carlos heard footsteps outside the window."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "Carlos", "para": "Diego"}],
        titulo="Carlos in the Woods", capa=None)
    assert "Carlos" not in roteiro["titulo"]
    assert "Carlos" not in roteiro["gancho_tela"]["texto"]


# 11. conferir_literal recusa reescrita arbitraria em trocas_de_nome
@pytest.mark.parametrize("troca_invalida", [
    {"de": "walked down the road", "para": "ran away quickly"},
    {"de": "night", "para": "day"},
    {"de": "Silbón", "para": "Diego"},
    {"de": "Mr. Smith", "para": "Diego"},
    {"de": "Carlos", "para": "the monster in the basement"},
])
def test_conferir_literal_recusa_troca_arbitraria(tmp_path, troca_invalida):
    fala_orig = (
        "One night Carlos walked down the road with Mr. Smith "
        "and heard Silbón whistle."
    )
    ref = _criar_ref(tmp_path, "literal-tamper", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": fala_orig},
    ])
    roteiro = modelado.montar_roteiro(ref, [])
    roteiro["trocas_de_nome"] = [troca_invalida]
    roteiro["cenas"][0]["fala"] = modelado.aplicar_trocas(
        fala_orig, [troca_invalida])
    with pytest.raises(ValueError):
        modelado.conferir_literal(ref, roteiro)


# 12. montar_roteiro usa maior fim_s em cues sobrepostos
def test_montar_roteiro_usa_maior_fim_s_em_cues_sobrepostos(tmp_path):
    frases = [
        {"inicio_s": 0.0, "fim_s": 12.0,
         "texto": "A long whisper echoed across the field"},
        {"inicio_s": 2.0, "fim_s": 4.0,
         "texto": "and froze the air."},
    ]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 4.0, "tipo": "ilustracao",
         "assunto": "shot 1", "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a dark field in woodcut"},
        {"inicio_s": 4.0, "fim_s": 8.0, "tipo": "ilustracao",
         "assunto": "shot 2", "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "a tall figure in woodcut"},
        {"inicio_s": 8.0, "fim_s": 12.0, "tipo": "ilustracao",
         "assunto": "shot 3", "enquadramento": "close", "texto_tela": "",
         "prompt_imagem": "glowing eyes in woodcut"},
    ]
    ref = _criar_ref(tmp_path, "overlap", frases, tomadas=tomadas)
    roteiro = modelado.montar_roteiro(ref, [])
    assert len(roteiro["cenas"]) == 1
    assert len(roteiro["cenas"][0]["imagens"]) == 3


# 13. Achado 1: regra unica de troca plausivel entre geracao e conferir_literal
@pytest.mark.parametrize("caso,texto,evidencia,resposta_llm,esperado_na_fala", [
    (
        "el-silbon-minusculo",
        "Everyone feared el silbon along the dark road.",
        "The legend of El Silbón",
        {
            "cultura": "mexicana",
            "nomes_inventados": [],
            "grafias": [{"errado": "el silbon", "certo": "El Silbón"}],
        },
        "Everyone feared El Silbón along the dark road.",
    ),
    (
        "saint-jude",
        "She prayed to Saint Jude before midnight.",
        "Miracle of St. Jude",
        {
            "cultura": "americana",
            "nomes_inventados": [],
            "grafias": [{"errado": "Saint Jude", "certo": "St. Jude"}],
        },
        "She prayed to St. Jude before midnight.",
    ),
    (
        "lady-of-the-lake",
        "He saw Lady of the Lake by the dark shore.",
        "The tale of Lady of the Lakes",
        {
            "cultura": "britanica",
            "nomes_inventados": [],
            "grafias": [{"errado": "Lady of the Lake", "certo": "Lady of the Lakes"}],
        },
        "He saw Lady of the Lakes by the dark shore.",
    ),
])
def test_cultura_montar_conferir_aceita_grafias_plausiveis(
        tmp_path, monkeypatch, caso, texto, evidencia, resposta_llm, esperado_na_fala):
    ref = _criar_ref(tmp_path, caso, [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ], descricao=evidencia)
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps(resposta_llm))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id=caso, evidencia=evidencia)
    roteiro = modelado.montar_roteiro(
        ref, resultado["trocas"], cultura=resultado["cultura"])
    assert _fala(roteiro) == esperado_na_fala
    assert all(t["de"] != "saw Lady of the" for t in roteiro["trocas_de_nome"])
    modelado.conferir_literal(ref, roteiro)


def test_cultura_montar_conferir_aceita_grafia_minuscula_de_nome_inventado(
        tmp_path, monkeypatch):
    texto = "lallo walked down the road. Lalo never returned."
    evidencia = "Story about Lalo"
    ref = _criar_ref(tmp_path, "lalo-minusculo", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ], descricao=evidencia)
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lalo"],
        "grafias": [{"errado": "lallo", "certo": "Lalo"}],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="lalo-min", evidencia=evidencia)
    roteiro = modelado.montar_roteiro(
        ref, resultado["trocas"], cultura=resultado["cultura"])
    destinos = {t["para"] for t in roteiro["trocas_de_nome"]}
    assert len(destinos) == 1
    substituto = next(iter(destinos))
    assert _fala(roteiro) == f"{substituto} walked down the road. {substituto} never returned."
    modelado.conferir_literal(ref, roteiro)


def test_grafias_recusa_troca_inplausivel_antes_de_chegar_ao_roteiro(
        tmp_path, monkeypatch):
    texto = "One night Mr. Smith walked down the road by the river."
    evidencia = "Mr. Smyth day The A B C D E"
    ref = _criar_ref(tmp_path, "grafias-ruins", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ], descricao=evidencia)
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "americana",
        "nomes_inventados": [],
        "grafias": [
            {"errado": "Mr. Smith", "certo": "Mr. Smyth"},
            {"errado": "night", "certo": "day"},
            {"errado": "the", "certo": "The"},
            {"errado": "walked down the road by", "certo": "A B C D E"},
        ],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="grafias-ruins", evidencia=evidencia)
    assert resultado["trocas"] == []
    roteiro = modelado.montar_roteiro(ref, resultado["trocas"])
    modelado.conferir_literal(ref, roteiro)


@pytest.mark.parametrize("texto,descricao,troca,fala_salva", [
    (
        "Everyone feared el silbon in the dark.",
        "El Silbón folklore",
        {"de": "el silbon", "para": "El Silbón"},
        "Everyone feared El Silbón in the dark.",
    ),
    (
        "He saw Lady of the Lake by the shore.",
        "Lady of the Lakes folklore",
        {"de": "Lady of the Lake", "para": "Lady of the Lakes"},
        "He saw Lady of the Lakes by the shore.",
    ),
])
def test_conferir_literal_aceita_roteiro_salvo_do_staging_na_retomada(
        tmp_path, texto, descricao, troca, fala_salva):
    ref = _criar_ref(tmp_path, "retomada-staging", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ], descricao=descricao)
    roteiro = modelado.montar_roteiro(ref, [])
    roteiro["trocas_de_nome"] = [troca]
    roteiro["cenas"][0]["fala"] = fala_salva
    modelado.conferir_literal(ref, roteiro)


# 14. Achado 2: nome multipalavra partido entre cenas com pontuacao ou possessivo
@pytest.mark.parametrize("cena1,cena2,esperado_junto,inicio_cena2", [
    (
        "Long into the freezing midnight they called John",
        "miller. Nobody answered.",
        "Long into the freezing midnight they called David. Nobody answered.",
        "Nobody",
    ),
    (
        "Long into the freezing midnight they found John",
        "miller's coat on the floor.",
        "Long into the freezing midnight they found David's coat on the floor.",
        "coat",
    ),
    (
        "Long into the freezing midnight they warned John",
        "miller, who never spoke again.",
        "Long into the freezing midnight they warned David, who never spoke again.",
        "who",
    ),
    (
        "Long into the freezing midnight they called John",
        "miller.",
        "Long into the freezing midnight they called David.",
        "David.",
    ),
])
def test_nome_multipalavra_partido_entre_cenas_com_pontuacao_ou_possessivo(
        tmp_path, cena1, cena2, esperado_junto, inicio_cena2):
    ref = _criar_ref(tmp_path, "split-pontuacao", [
        {"inicio_s": 0.0, "fim_s": 16.0, "texto": cena1},
        {"inicio_s": 16.0, "fim_s": 22.0, "texto": cena2},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    assert len(roteiro["cenas"]) == 2
    assert _fala(roteiro) == esperado_junto
    fala2 = roteiro["cenas"][1]["fala"]
    assert fala2.startswith(inicio_cena2)
    assert not fala2[0] in ".,;:!?'’\""
    modelado.conferir_literal(ref, roteiro)


# 15. Achado 3: _pessoa_plausivel exige ao menos uma ocorrencia capitalizada no texto
@pytest.mark.parametrize("nome,texto", [
    ("Grace", "She lost all grace before midnight."),
    ("Mark", "There was a dark mark on the door."),
    ("Rose", "The cold mist rose from the lake."),
    ("Will", "The shadow broke his will at dawn."),
    ("Hope", "There was no hope left in the village."),
    ("May", "It may return before sunrise."),
    ("Joy", "No joy remained inside the house."),
    ("Faith", "He lost all faith after that night."),
    ("Dawn", "Wait until dawn arrives."),
])
def test_pessoa_plausivel_recusa_palavra_comum_apenas_em_minuscula(nome, texto):
    assert not modelado._pessoa_plausivel(nome, texto)


@pytest.mark.parametrize("nome,texto", [
    ("Grace", "Grace lost all hope before midnight."),
    ("Maria", "MARIA ran down the street."),
    ("Maria", "Then María opened the door."),
    ("John Miller", "One night John miller heard a whisper."),
])
def test_pessoa_plausivel_aceita_ocorrencia_capitalizada_sem_acento(nome, texto):
    assert modelado._pessoa_plausivel(nome, texto)


# 16. Suspeita: titulo e capa recusam grafia errada de nome inventado trocado
def test_cultura_e_trocas_recusa_titulo_e_capa_com_grafia_errada_de_nome_trocado(
        monkeypatch):
    texto = "Lallo walked down the road. Lalo never returned."
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lalo"],
        "grafias": [{"errado": "Lallo", "certo": "Lalo"}],
        "titulo": "Lallo in the Woods",
        "capa": "LALLO HEARD THE WHISTLE",
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="lalo-titulo", evidencia="Lalo")
    assert resultado["titulo"] is None
    assert resultado["capa"] is None


# 17. Re-revisao achado 1: nomes reais em PALAVRAS_DE_PODA (Will, May) sao trocaveis
@pytest.mark.parametrize("nome,substituto_staging,frase_minuscula", [
    ("Will", "Daniel", "His will never broke."),
    ("May", "Sarah", "It may happen again."),
])
def test_nome_real_em_palavras_de_poda_e_trocado_e_aceito_na_retomada(
        tmp_path, monkeypatch, nome, substituto_staging, frase_minuscula):
    texto = f"One night {nome} walked home alone. {nome.upper()} heard steps. {frase_minuscula}"
    ref = _criar_ref(tmp_path, f"nome-poda-{nome.lower()}", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ])
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "americana",
        "nomes_inventados": [nome],
        "grafias": [],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id=f"poda-{nome.lower()}")
    assert len(resultado["trocas"]) == 1
    assert resultado["trocas"][0]["de"] == nome
    roteiro = modelado.montar_roteiro(
        ref, resultado["trocas"], cultura=resultado["cultura"])
    fala = _fala(roteiro)
    assert nome not in fala and nome.upper() not in fala
    assert frase_minuscula in fala
    modelado.conferir_literal(ref, roteiro)

    # Retomada de roteiro ja salvo no staging
    roteiro_staging = modelado.montar_roteiro(ref, [])
    roteiro_staging["trocas_de_nome"] = [{"de": nome, "para": substituto_staging}]
    roteiro_staging["cenas"][0]["fala"] = modelado.aplicar_trocas(
        texto, [{"de": nome, "para": substituto_staging}])
    modelado.conferir_literal(ref, roteiro_staging)


# 18. Re-revisao achado 2: invariante de _aplicar_trocas_grupos com prefixo/sufixo colado
@pytest.mark.parametrize("textos,trocas", [
    (
        ['Long into the night he yelled "John', 'miller"-Lalo ran away.'],
        [{"de": "John miller", "para": "David"}, {"de": "Lalo", "para": "Andres"}],
    ),
    (
        ['Long into the night he yelled "John', 'miller"!'],
        [{"de": "John miller", "para": "David"}],
    ),
    (
        ['Long into the night he yelled (John', 'miller)-Lalo ran away.'],
        [{"de": "John miller", "para": "David"}, {"de": "Lalo", "para": "Andres"}],
    ),
    (
        ['Long into the night he yelled (John', 'miller)!'],
        [{"de": "John miller", "para": "David"}],
    ),
    (
        ['"John', 'miller"-Lalo ran away.'],
        [{"de": "John miller", "para": "David"}, {"de": "Lalo", "para": "Andres"}],
    ),
    (
        ["Long into the freezing midnight they called John", "miller. Nobody answered."],
        [{"de": "John miller", "para": "David"}],
    ),
    (
        ["Long into the freezing midnight they found John", "miller's coat on the floor."],
        [{"de": "John miller", "para": "David"}],
    ),
    (
        ["Long into the freezing midnight they warned John", "miller, who never spoke again."],
        [{"de": "John miller", "para": "David"}],
    ),
    (
        ["Long into the freezing midnight they called John", "miller."],
        [{"de": "John miller", "para": "David"}],
    ),
])
def test_aplicar_trocas_grupos_preserva_invariante_com_aplicar_trocas_e_sem_cena_vazia(
        textos, trocas):
    grupos = modelado._aplicar_trocas_grupos(textos, trocas)
    assert len(grupos) == len(textos)
    assert all(grupos), f"cena vazia em {grupos!r}"
    assert (
        modelado._normalizar_espacos(" ".join(grupos))
        == modelado._normalizar_espacos(
            modelado.aplicar_trocas(" ".join(textos), trocas))
    )


# 19. Re-revisao achado 3: grafias respaldadas por evidencia com palavras comuns ou tratamento
@pytest.mark.parametrize("caso,de,para,texto,evidencia", [
    (
        "aswang",
        "as one",
        "Aswang",
        "One night as one flew over the roof.",
        "Aswang",
    ),
    (
        "la-llorona",
        "la your",
        "La Llorona",
        "One night la your cried by the river.",
        "La Llorona",
    ),
    (
        "pak-budi",
        "pack boody",
        "Pak Budi",
        "One night pack boody walked down the lane.",
        "Pak Budi",
    ),
    (
        "pak-budi-cap",
        "Pack Boody",
        "Pak Budi",
        "Pack Boody walked down the lane.",
        "Pak Budi",
    ),
])
def test_grafias_respaldadas_por_evidencia_aceitam_palavras_comuns_e_tratamento(
        tmp_path, monkeypatch, caso, de, para, texto, evidencia):
    assert modelado._troca_plausivel({"de": de, "para": para}, texto, evidencia)
    ref = _criar_ref(tmp_path, f"evid-{caso}", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ], descricao=evidencia)
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "filipina",
        "nomes_inventados": [],
        "grafias": [{"errado": de, "certo": para}],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id=f"evid-{caso}", evidencia=evidencia)
    assert resultado["trocas"] == [{"de": de, "para": para}]
    roteiro = modelado.montar_roteiro(
        ref, resultado["trocas"], cultura=resultado["cultura"])
    assert para in _fala(roteiro)
    modelado.conferir_literal(ref, roteiro)


# 20. Re-revisao final achado 1: palavras e frases comuns capitalizadas sem evidencia sao recusadas
@pytest.mark.parametrize("de,texto", [
    ("And", "And then the door closed."),
    ("From", "From the shadows it watched."),
    ("With", "With a lantern he walked."),
    ("Because", "Because the road was dark."),
    ("After the", "After the storm he left."),
    ("In the dark", "In the dark he heard steps."),
    ("Saw the", "Saw the shadow outside."),
])
def test_palavras_e_frases_comuns_capitalizadas_sao_recusadas_sem_evidencia(
        tmp_path, monkeypatch, de, texto):
    assert not modelado._pessoa_plausivel(de, texto)
    assert not modelado._troca_plausivel_direta(de, "Daniel", texto, "")

    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "americana",
        "nomes_inventados": [de],
        "grafias": [],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="comum-sem-evidencia")
    assert resultado["trocas"] == []

    ref = _criar_ref(tmp_path, "comum-de", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ])
    roteiro = modelado.montar_roteiro(ref, [])
    troca = {"de": de, "para": "Daniel"}
    roteiro["trocas_de_nome"] = [troca]
    roteiro["cenas"][0]["fala"] = modelado.aplicar_trocas(texto, [troca])
    with pytest.raises(ValueError):
        modelado.conferir_literal(ref, roteiro)


# 21. Re-revisao final achado 2: palavras funcionais comuns sao recusadas como destino `para`
@pytest.mark.parametrize("para", [
    "When",
    "In",
    "Never",
    "Nobody",
    "Nothing",
    "After",
    "Could",
])
def test_palavras_funcionais_comuns_sao_recusadas_como_destino_para(tmp_path, para):
    texto = "Carlos walked home."
    assert not modelado._troca_plausivel_direta("Carlos", para, texto, "")

    ref = _criar_ref(tmp_path, f"comum-para-{para.lower()}", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": texto},
    ])
    roteiro = modelado.montar_roteiro(ref, [])
    troca = {"de": "Carlos", "para": para}
    roteiro["trocas_de_nome"] = [troca]
    roteiro["cenas"][0]["fala"] = modelado.aplicar_trocas(texto, [troca])
    with pytest.raises(ValueError):
        modelado.conferir_literal(ref, roteiro)
