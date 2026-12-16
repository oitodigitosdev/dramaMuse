"""Revelação temporal do monstro no T2/T5 e entradas próprias no R2/R3.

Sem rede, sem render: só diretor e montagem de props em memória.
"""
import copy
import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_recortes.py"
TEMPLATE = RAIZ / "piloto" / "template_animado.json"


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("piloto_recortes", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


piloto = _carregar_modulo()


def _config() -> dict:
    return piloto.carregar_template(TEMPLATE)


def _mascote() -> dict:
    return {"pose": "parado", "expressao": "medo", "olhando": "dir"}


def _fundo(aid: str = "bg") -> dict:
    return {"id": aid, "tipo": "fundo", "papel": "fundo",
            "tipo_fundo": "floresta", "sujeito": "dark forest at night"}


def _monstro(aid: str, nomes: list[str], **extra) -> dict:
    return {"id": aid, "tipo": "recorte", "papel": "monstro",
            "sujeito": "a creature in the dark", "nomes": nomes, **extra}


def _objeto(aid: str, nomes: list[str]) -> dict:
    return {"id": aid, "tipo": "recorte", "papel": "objeto",
            "sujeito": "a clue on the ground", "nomes": nomes}


def _minimo(assets: list[dict], cenas: list[dict], **extra) -> dict:
    return {"titulo": "Teste", "assets": assets, "cenas": cenas, **extra}


def _narracao(roteiro: dict, *, passo: float = 0.25, pausa: float = 0.5,
              pausas: dict[str, float] | None = None) -> dict:
    """Marcas por palavra em tempos absolutos, determinísticas."""
    pausas = pausas or {}
    t = 0.0
    palavras: list[dict] = []
    cenas: list[dict] = []
    for cena in roteiro["cenas"]:
        ini = round(t, 3)
        tokens = cena["fala"].split()
        marcas = []
        for token in tokens:
            w = {"t": token, "ini": round(t, 3), "fim": round(t + 0.2, 3)}
            marcas.append(w)
            palavras.append(w)
            t += passo
        t += pausas.get(cena["id"], pausa)
        cenas.append({"id": cena["id"], "ini": ini,
                      "fim": round(t, 3), "palavras": marcas})
    return {"cenas": cenas, "palavras": palavras, "duracao_s": round(t, 3)}


def _props(minimo: dict, *, pausas: dict[str, float] | None = None,
           roleta: dict | None = None) -> tuple[dict, dict]:
    config = _config()
    rico = piloto.gerar_roteiro_rico(copy.deepcopy(minimo), config)
    narracao = _narracao(rico, pausas=pausas)
    props = piloto.montar_props(rico, narracao, "recortes", {}, {},
                                config=config, roleta=roleta)
    return props, rico


def _cena(props: dict, cid: str) -> dict:
    return next(c for c in props["cenas"] if c["id"] == cid)


def _tempo(props: dict, cid: str, palavra: str, ocorrencia: int = 1) -> float:
    cena = _cena(props, cid)
    achados = [
        p for p in props["palavras"]
        if cena["ini"] - 1e-6 <= p["ini"] < cena["fim"]
        and piloto._normalizar_palavra(p["t"])
        == piloto._normalizar_palavra(palavra)
    ]
    assert len(achados) >= ocorrencia, (cid, palavra, ocorrencia)
    return achados[ocorrencia - 1]["ini"]


def _camadas_monstro(cena: dict) -> list[dict]:
    return [c for c in cena["camadas"] if c.get("papel") == "monstro"]


# --------------------------------------------------------------------------
# nomes específicos da criatura
# --------------------------------------------------------------------------
def test_pronomes_e_genericos_nao_nomeiam_criatura():
    config = _config()
    asset = _monstro("voz", [
        "Borrowed Voice", "voice", "thread", "It", "it", "Fire Snake",
        "Fire", "snake", "coil", "creature", "monster",
    ])
    nomes = piloto._nomes_do_asset(asset, config)
    assert nomes == {"borrowed voice", "fire snake"}
    assert piloto._primeira_mencao(
        "Your mother's voice slips. It waits. Fire burns the thread.", nomes
    ) is None
    assert piloto._primeira_mencao(
        "The Borrowed Voice learns your cough.", nomes) == "Borrowed"
    assert piloto._primeira_mencao(
        "It's the Fire Snake of the cane fields.", nomes) == "Fire"
    assert piloto._nome_de_exibicao(
        {"id": "voz", "papel": "monstro", "nomes": ["creature", "It"]},
        config) is None
    assert piloto._nome_de_exibicao(
        {"id": "voz", "papel": "monstro",
         "ficha": {"titulo": "THE CREATURE"}}, config) is None
    assert piloto._nome_de_exibicao(
        {"id": "voz", "papel": "monstro",
         "nomes": ["Borrowed Voice", "voice"]}, config) == "Borrowed Voice"


# --------------------------------------------------------------------------
# T2: abertura só com pistas, menção específica e persistência
# --------------------------------------------------------------------------
def _minimo_t2() -> dict:
    assets = [
        _fundo(),
        _monstro("bicho", [
            "Borrowed Voice", "voice", "thread", "It", "it", "thing",
        ], ficha={"titulo": "BORROWED VOICE"}),
    ]
    cenas = [
        {"id": "c01", "fala": "Your mother's voice slips under the door. "
                              "It waits.", "fundo": "bg",
         "presentes": ["bicho"], "mascote": _mascote(), "momento": "gancho"},
        {"id": "c02", "fala": "The Borrowed Voice learns your cough. "
                              "The thing watches.", "fundo": "bg",
         "presentes": ["bicho"], "mascote": _mascote(), "momento": "normal"},
        {"id": "c03", "fala": "It steps into the light.", "fundo": "bg",
         "presentes": ["bicho"], "mascote": _mascote(),
         "momento": "revelacao"},
        {"id": "c04", "fala": "The thread is cut.", "fundo": "bg",
         "presentes": ["bicho"], "mascote": _mascote(), "momento": "normal"},
    ]
    return _minimo(assets, cenas)


def test_t2_abertura_so_pistas_sem_corpo_nem_ficha():
    props, _ = _props(_minimo_t2())
    c01 = _cena(props, "c01")
    assert _camadas_monstro(c01) == []
    assert c01["insercao"] is None


def test_t2_aparece_e_ficha_na_primeira_mencao_especifica():
    props, _ = _props(_minimo_t2())
    c02 = _cena(props, "c02")
    monstro = _camadas_monstro(c02)
    assert len(monstro) == 1
    assert monstro[0].get("silhueta") is True
    assert monstro[0]["aparece_em"] == pytest.approx(
        _tempo(props, "c02", "Borrowed"), abs=1e-3)
    # "thing" é genérico e não antecipa a ficha.
    assert c02["insercao"] is not None
    assert c02["insercao"]["titulo"] == "BORROWED VOICE"
    assert c02["insercao"]["ini"] == pytest.approx(
        _tempo(props, "c02", "Borrowed") - c02["ini"], abs=1e-3)


def test_t2_revelacao_mostra_corpo_e_camada_persistente_nao_some():
    props, _ = _props(_minimo_t2())
    c03 = _cena(props, "c03")
    revelacao = _camadas_monstro(c03)
    assert len(revelacao) == 1
    assert not revelacao[0].get("silhueta")
    assert "aparece_em" not in revelacao[0]
    c04 = _cena(props, "c04")
    persistente = _camadas_monstro(c04)
    assert len(persistente) == 1
    assert not persistente[0].get("silhueta")
    assert persistente[0]["entrada"] == "nenhuma"
    # "thread" no meio da fala não faz o monstro sumir e voltar.
    assert "aparece_em" not in persistente[0]


def test_cena_sem_pista_nem_mascote_nao_fica_vazia():
    assets = [_fundo(), _monstro("bicho", ["Nuckelavee", "it"])]
    cenas = [
        {"id": "c01", "fala": "A whistle.", "fundo": "bg",
         "presentes": [], "mascote": _mascote(), "momento": "gancho"},
        {"id": "c02", "fala": "Silence.", "fundo": "bg",
         "presentes": ["bicho"], "mascote": None, "momento": "normal"},
        {"id": "c03", "fala": "The Nuckelavee arrives.", "fundo": "bg",
         "presentes": ["bicho"], "mascote": _mascote(),
         "momento": "revelacao"},
    ]
    props, _ = _props(_minimo(assets, cenas))
    c02 = _cena(props, "c02")
    camadas = _camadas_monstro(c02)
    assert not camadas
    assert c02["mascote"] is not None


# --------------------------------------------------------------------------
# T5: nunca antes do giro completo
# --------------------------------------------------------------------------
def _minimo_t5() -> dict:
    assets = [
        _fundo(),
        _monstro("criatura_noite", ["Fire Snake", "Fire", "it"],
                 ficha={"titulo": "FIRE SNAKE"}),
    ]
    cenas = [
        {"id": "c01", "fala": "Who is it tonight?", "fundo": "bg",
         "presentes": ["criatura_noite"], "mascote": _mascote(),
         "momento": "gancho"},
        {"id": "c02", "fala": "It's the Fire Snake of the cane fields.",
         "fundo": "bg", "presentes": ["criatura_noite"],
         "mascote": _mascote(), "momento": "normal"},
        {"id": "c03", "fala": "The Fire Snake steps out.", "fundo": "bg",
         "presentes": ["criatura_noite"], "mascote": _mascote(),
         "momento": "revelacao"},
        {"id": "c04", "fala": "The cane is black.", "fundo": "bg",
         "presentes": [], "mascote": _mascote(), "momento": "fim"},
    ]
    roleta = {
        "pergunta": "Who is it tonight?",
        "escolhida": "criatura_noite",
        "criaturas": [
            {"id": "criatura_noite", "nome": "Fire Snake",
             "sujeito": "a snake made of fire",
             "nomes": ["Fire Snake", "Fire", "it"],
             "ficha": {"titulo": "FIRE SNAKE"}},
            {"id": "outra", "nome": "Other", "sujeito": "another creature",
             "nomes": ["it"]},
        ],
    }
    return _minimo(assets, cenas, roleta=roleta)


def test_t5_nunca_antes_do_giro_completo(tmp_path):
    minimo = _minimo_t5()
    resolvido, bloco = piloto._resolver_roleta(minimo, tmp_path)
    props, _ = _props(resolvido, roleta=bloco,
                      pausas={"c01": 3.0})
    roleta = props["roleta"]
    assert 0 < roleta["revelar_em"] < roleta["fim"]
    c01 = _cena(props, "c01")
    assert _camadas_monstro(c01) == []
    assert c01["insercao"] is None
    c02 = _cena(props, "c02")
    monstro = _camadas_monstro(c02)
    assert len(monstro) == 1
    assert monstro[0].get("silhueta") is True
    assert roleta["revelar_em"] == pytest.approx(
        _tempo(props, "c02", "Fire"), abs=1e-3)
    assert monstro[0]["aparece_em"] == pytest.approx(roleta["fim"])
    assert c02["insercao"] is not None
    assert (c02["ini"] + c02["insercao"]["ini"]) >= roleta["fim"]
    # Loop do primeiro quadro: a abertura não tem monstro nem ficha.
    assert props["loop"]["cena"] == "c01"
    assert _camadas_monstro(c01) == [] and c01["insercao"] is None


def test_t5_monstro_fica_depois_do_giro_mesmo_com_mencao_cedo(tmp_path):
    minimo = _minimo_t5()
    minimo["cenas"][1]["fala"] = "Fire Snake, fire everywhere."
    resolvido, bloco = piloto._resolver_roleta(minimo, tmp_path)
    props, _ = _props(resolvido, roleta=bloco, pausas={"c01": 0.1})
    roleta = props["roleta"]
    monstro = _camadas_monstro(_cena(props, "c02"))
    assert len(monstro) == 1
    assert monstro[0]["aparece_em"] >= roleta["fim"]


# --------------------------------------------------------------------------
# R2/R3: uma entrada própria por lenda, sem vazamento
# --------------------------------------------------------------------------
def _minimo_r2() -> dict:
    assets = [
        _fundo(),
        _objeto("botas", ["boots"]),
        _monstro("curupira", ["Curupira", "he", "His"]),
        _monstro("iara", ["Iara", "Her"]),
        _monstro("mapinguari", ["Mapinguari", "its"]),
    ]
    cenas = [
        {"id": "c01", "fala": "My brother's empty boots walked out.",
         "fundo": "bg", "presentes": ["botas"],
         "mascote": _mascote(), "momento": "gancho"},
        {"id": "c02", "fala": "Curupira was first. He walks backward.",
         "fundo": "bg", "presentes": ["curupira"],
         "mascote": _mascote(), "momento": "normal"},
        {"id": "c03", "fala": "Blue sparks. Iara was singing.",
         "fundo": "bg", "presentes": ["iara"],
         "mascote": _mascote(), "momento": "normal"},
        {"id": "c04", "fala": "The dark thing waits. Mapinguari from the deep.",
         "fundo": "bg", "presentes": ["mapinguari"],
         "mascote": _mascote(), "momento": "revelacao"},
        {"id": "c05", "fala": "The empty boots walked home.",
         "fundo": "bg", "presentes": ["botas"],
         "mascote": _mascote(), "momento": "fim"},
    ]
    return _minimo(assets, cenas)


def test_r2_cada_lenda_tem_entrada_propria_sem_vazar():
    props, rico = _props(_minimo_r2())
    c01 = _cena(props, "c01")
    assert _camadas_monstro(c01) == []
    assert c01["insercao"] is None
    esperados = {
        "c02": ("curupira", "Curupira"),
        "c03": ("iara", "Iara"),
        "c04": ("mapinguari", "Mapinguari"),
    }
    vistas = []
    for cid, (mid, palavra) in esperados.items():
        cena = _cena(props, cid)
        camadas = _camadas_monstro(cena)
        assert [c["id"] for c in camadas] == [mid]
        assert not camadas[0].get("silhueta")
        assert camadas[0]["aparece_em"] == pytest.approx(
            _tempo(props, cid, palavra), abs=1e-3)
        assert cena["insercao"] is None
        vistas.append(mid)
    # Nenhuma lenda vaza para a camada, plano ou abertura de outra.
    for cena in props["cenas"]:
        ids = {c["id"] for c in cena["camadas"]}
        for plano in cena["planos"]:
            alvo = plano.get("alvo")
            if alvo in {a["id"] for a in rico["assets"]
                        if a.get("papel") == "monstro"}:
                assert alvo in ids, (cena["id"], plano)
                camada = next(c for c in cena["camadas"] if c["id"] == alvo)
                if camada.get("aparece_em") is not None:
                    assert plano["ini"] >= camada["aparece_em"] - 1e-3
    assert len(set(vistas)) == 3
    assert props["loop"]["cena"] == "c01"
    assert _camadas_monstro(c01) == []


def _minimo_r3() -> dict:
    assets = [
        _fundo(),
        _objeto("marca", ["hoofprint"]),
        _monstro("curupira", ["Curupira"]),
        _monstro("montado", ["Headless Horseman", "Horseman", "rider"]),
    ]
    cenas = [
        {"id": "c01", "fala": "The horse steps into a hoofprint. "
                              "But the Headless Horseman never rode here.",
         "fundo": "bg", "presentes": ["montado", "marca"],
         "mascote": _mascote(), "momento": "gancho"},
        {"id": "c02", "fala": "Curupira whistles from behind the rider.",
         "fundo": "bg", "presentes": ["curupira", "montado"],
         "mascote": _mascote(), "momento": "normal"},
        {"id": "c03", "fala": "The Headless Horseman feeds on fear.",
         "fundo": "bg", "presentes": ["montado"],
         "mascote": _mascote(), "momento": "normal"},
        {"id": "c04", "fala": "Curupira whistles again. The stream cuts.",
         "fundo": "bg", "presentes": ["curupira", "montado"],
         "mascote": _mascote(), "momento": "normal"},
        {"id": "c05", "fala": "Curupira wins. The hoofprint burns.",
         "fundo": "bg", "presentes": ["curupira", "montado", "marca"],
         "mascote": _mascote(), "momento": "fim"},
    ]
    return _minimo(assets, cenas)


def test_r3_abertura_so_pistas_e_entradas_proprias_por_lenda():
    props, rico = _props(_minimo_r3())
    c01 = _cena(props, "c01")
    assert _camadas_monstro(c01) == []
    assert any(c["id"] == "marca" for c in c01["camadas"])
    assert c01["insercao"] is None

    c02 = _cena(props, "c02")
    assert [c["id"] for c in _camadas_monstro(c02)] == ["curupira"]
    curupira = _camadas_monstro(c02)[0]
    assert not curupira.get("silhueta")
    assert curupira["aparece_em"] == pytest.approx(
        _tempo(props, "c02", "Curupira"), abs=1e-3)

    c03 = _cena(props, "c03")
    assert [c["id"] for c in _camadas_monstro(c03)] == ["montado"]
    montado = _camadas_monstro(c03)[0]
    assert not montado.get("silhueta")
    assert montado["aparece_em"] == pytest.approx(
        _tempo(props, "c03", "Headless"), abs=1e-3)

    # Em c04 Curupira reentra pela própria menção; montado persiste. Em c05 as
    # duas lendas persistem sem sumir na palavra seguinte.
    c04 = _cena(props, "c04")
    camadas04 = {c["id"]: c for c in _camadas_monstro(c04)}
    assert set(camadas04) == {"curupira", "montado"}
    assert camadas04["curupira"]["aparece_em"] == pytest.approx(
        _tempo(props, "c04", "Curupira"), abs=1e-3)
    assert "aparece_em" not in camadas04["montado"]
    c05 = _cena(props, "c05")
    camadas05 = {c["id"]: c for c in _camadas_monstro(c05)}
    assert set(camadas05) == {"curupira", "montado"}
    assert all("aparece_em" not in c for c in camadas05.values())

    ids_monstros = {a["id"] for a in rico["assets"]
                    if a.get("papel") == "monstro"}
    for cena in props["cenas"]:
        presentes = {c["id"] for c in cena["camadas"] if c["id"] in ids_monstros}
        for plano in cena["planos"]:
            alvo = plano.get("alvo")
            if alvo in ids_monstros:
                assert alvo in presentes, (cena["id"], plano)
                camada = next(c for c in cena["camadas"] if c["id"] == alvo)
                if camada.get("aparece_em") is not None:
                    assert plano["ini"] >= camada["aparece_em"] - 1e-3
    assert props["loop"]["cena"] == "c01"
    assert _camadas_monstro(c01) == []


def test_gesto_narrativo_nao_se_repete_por_tempo_ou_tensao():
    piloto = _carregar_modulo()
    pai = {"papel": "personagem", "poses": {"parada": "standing", "reage": "two fingers"},
           "gesto": "holds up two fingers"}
    neutra = {"pose": "parada", "trocas": []}
    for momento in ("tensao", "revelacao", "normal"):
        assert piloto.poses_da_figura(pai, "He waits. " * 30, momento, {}) == neutra
    fala = "He holds the latch. He holds up two fingers. He turns."
    assert piloto.poses_da_figura(pai, fala, "tensao", {}) == {
        "pose": "parada", "trocas": [
            {"pose": "reage", "na_palavra": "holds", "ocorrencia": 2},
            {"pose": "parada", "na_palavra": "He", "ocorrencia": 3}]}


@pytest.mark.parametrize("saida", ["hissed", "road", "loudly"])
def test_ficha_tem_ocorrencias_independentes_para_entrada_e_saida(saida):
    minimo = _minimo_t2()
    minimo["assets"][1]["nomes"] = ["The Fire Snake"]
    minimo["cenas"][1]["fala"] = (
        "The road was empty, the trees were silent, then The Fire Snake "
        f"emerged from the ditch and hissed {saida} again.")
    props, rico = _props(minimo)
    piloto.validar_roteiro(rico)
    cena = _cena(props, "c02")
    cartao = cena["insercao"]
    assert cartao["ini"] == pytest.approx(_tempo(props, "c02", "The", 3) - cena["ini"])
    assert cartao["fim"] == pytest.approx(_tempo(props, "c02", saida, 1 if saida == "loudly" else 2) - cena["ini"])


def test_camadas_e_mascote_tambem_separam_ocorrencias_de_entrada_e_saida():
    palavras = [
        {"t": "the", "ini": 0.0, "fim": 0.2},
        {"t": "beast", "ini": 0.3, "fim": 0.5},
        {"t": "vanished", "ini": 0.6, "fim": 0.8},
    ]
    camada = piloto._camada_props(
        {"asset": "bicho", "plano": "meio", "x": 0.5, "y": 0.8,
         "altura": 0.5, "aparece_na_palavra": "the", "ocorrencia": 1,
         "sai_na_palavra": "vanished", "sai_ocorrencia": 1},
        1.0, palavras)
    assert camada["aparece_em"] == pytest.approx(0.0)
    assert camada["sai_em"] == pytest.approx(0.6)
    mascote = piloto._mascote_props(
        {**_mascote(), "aparece_na_palavra": "the", "ocorrencia": 1,
         "sai_na_palavra": "vanished", "sai_ocorrencia": 1},
        {"mascote_neutro": 1.0}, palavras)
    assert mascote["aparece_em"] == pytest.approx(0.0)
    assert mascote["sai_em"] == pytest.approx(0.6)


def _roteiro_validavel(fala: str, alvo: str, **campos) -> dict:
    assets = [
        _fundo(),
        {"id": "bicho", "tipo": "recorte", "papel": "monstro",
         "sujeito": "a creature in the dark", "nomes": ["beast"]},
    ]
    cena = {
        "id": "c01", "fala": fala, "fundo": "bg",
        "camera": {"mov": "parada", "intensidade": 1.0},
        "particulas": "nenhuma",
    }
    if alvo == "camada":
        cena["camadas"] = [{
            "asset": "bicho", "plano": "meio", "entrada": "pop",
            "anim": "nenhuma", "x": 0.5, "y": 0.8, "altura": 0.5,
            **campos,
        }]
    else:
        cena["mascote"] = {
            **_mascote(), "x": 0.5, "y": 0.8, "altura": 0.3, **campos,
        }
    return _minimo(assets, [cena])


@pytest.mark.parametrize("alvo", ["camada", "mascote"])
def test_validacao_de_saida_nao_herda_ocorrencia_da_entrada(alvo):
    # Entrada na 2ª ocorrência; saída sem sai_ocorrencia usa a 1ª (default 1).
    roteiro = _roteiro_validavel(
        "beast beast vanished", alvo,
        aparece_na_palavra="beast", ocorrencia=2,
        sai_na_palavra="vanished")
    piloto.validar_roteiro(roteiro)

    # Saída explícita na 3ª ocorrência aceita com 3 aparições na fala.
    roteiro = _roteiro_validavel(
        "beast beast vanished vanished vanished", alvo,
        aparece_na_palavra="beast", ocorrencia=2,
        sai_na_palavra="vanished", sai_ocorrencia=3)
    piloto.validar_roteiro(roteiro)

    # E recusa quando a fala não tem a 3ª ocorrência.
    roteiro = _roteiro_validavel(
        "beast beast vanished vanished", alvo,
        aparece_na_palavra="beast", ocorrencia=2,
        sai_na_palavra="vanished", sai_ocorrencia=3)
    with pytest.raises(ValueError, match="sai_na_palavra"):
        piloto.validar_roteiro(roteiro)


@pytest.mark.parametrize("sai_ocorrencia, esperado_sai", [(None, 0.4), (3, 0.8)])
def test_props_de_saida_nao_herdam_ocorrencia_da_entrada(
        sai_ocorrencia, esperado_sai):
    palavras = [
        {"t": "beast", "ini": 0.0, "fim": 0.1},
        {"t": "beast", "ini": 0.2, "fim": 0.3},
        {"t": "vanished", "ini": 0.4, "fim": 0.5},
        {"t": "vanished", "ini": 0.6, "fim": 0.7},
        {"t": "vanished", "ini": 0.8, "fim": 0.9},
    ]
    comum = {"aparece_na_palavra": "beast", "ocorrencia": 2,
             "sai_na_palavra": "vanished"}
    camada = {"asset": "bicho", "plano": "meio", "x": 0.5, "y": 0.8,
              "altura": 0.5, **comum}
    mascote = {**_mascote(), **comum}
    if sai_ocorrencia is not None:
        camada["sai_ocorrencia"] = sai_ocorrencia
        mascote["sai_ocorrencia"] = sai_ocorrencia

    props_camada = piloto._camada_props(camada, 1.0, palavras)
    assert props_camada["aparece_em"] == pytest.approx(0.2)
    assert props_camada["sai_em"] == pytest.approx(esperado_sai)

    props_mascote = piloto._mascote_props(
        mascote, {"mascote_parado_medo": 1.0}, palavras)
    assert props_mascote["aparece_em"] == pytest.approx(0.2)
    assert props_mascote["sai_em"] == pytest.approx(esperado_sai)
