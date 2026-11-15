"""Juizes LLM: nota por criterio, portao deterministico e reescrita guiada na fabrica.

Tudo offline: o modelo e sempre um `completar=` falso ou `llm.completar`
monkeypatchado. Nenhum teste aqui abre socket, chama provider ou publica.
"""
import json

import pytest

from dramamuse import fabrica, fabrica_roteiros, juizes, juizes_llm, llm

PERSONA = fabrica_roteiros.PERSONA_NARRADOR["id"]
FICHA_17 = {
    "n": 17, "id": "S01E17", "criatura": "iara", "estrutura": "found_diary",
    "local": "Rio Negro, near Novo Airão, Amazonas",
}
# Gancho real do E15 no ar (segundo cerebro, s01e15.md, cena 7 / narracao final).
GANCHO_E15 = ("That was the first tape with no sender. "
              "Under the gravedigger's voice, something was whistling.")


class Fake:
    """Modelo falso: guarda os prompts e repete a ultima resposta se acabar."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.prompts = []

    def __call__(self, mensagens):
        self.prompts.append(mensagens[-1]["content"])
        indice = min(len(self.prompts), len(self.respostas)) - 1
        return self.respostas[indice]


def escolhas(tipo="question", **mudancas):
    dado = {
        "ritmo": "short sentence, long sentence, one held pause",
        "detalhe_imperfeito": "the diary keeps a fold around the song",
        "persona": PERSONA,
        "decisao_visual": "E17: two shots on the song, one insert on the diary",
        "tipo_gancho": tipo,
        "cta": None,
    }
    dado.update(mudancas)
    return dado


def roteiro_minimo(numero=17, tipo="question", falas=None):
    falas = falas or [
        "The vine holds. I park the truck below the trailhead and count every "
        "window of the empty house before the engine dies. Nobody answers.",
        "The vine is tied.",
    ]
    return {
        "id": f"s01e{numero:02d}", "episodio": numero, "temporada": 1,
        "titulo": "The Song Under the Hull",
        "reviravolta": "The wet page waits.",
        "loop_fim_inicio": "the vine",
        "abre_do_anterior": "The vine is still tied.",
        "fio_que_avanca": "the vine knot on the trail",
        "gancho_proximo": "The vine waits in the dark.",
        "gancho_tela": {"texto": "THE VINE HOLDS"},
        "cenas": [{"fala": f, "imagens": ["a", "b"]} for f in falas],
        "escolhas_criativas": escolhas(tipo),
    }


def resposta(gancho=8, reviravolta=7, loop=8, autenticidade=8,
             flags_autenticidade=None):
    return {
        "gancho_3s": {"nota": gancho, "motivo": "cold open",
                      "evidencia": "The vine holds.", "flags": []},
        "reviravolta": {"nota": reviravolta, "motivo": "twist at the end",
                        "evidencia": "The vine is tied.", "flags": []},
        "loop_aberto": {"nota": loop, "motivo": "one thread open",
                        "evidencia": "The vine waits.", "flags": []},
        "autenticidade_youtube": {
            "nota": autenticidade, "motivo": "own skeleton",
            "evidencia": "The vine holds.",
            "flags": list(flags_autenticidade or []),
        },
    }


# --- juiz de episodio ---------------------------------------------------------

def test_passa_com_notas_altas():
    fake = Fake(json.dumps(resposta()))
    rel = juizes_llm.julgar_episodio(roteiro_minimo(), completar=fake)
    assert rel["ok"], rel["problemas"]
    por = {n["nome"]: n for n in rel["notas"]}
    assert {"gancho_3s", "reviravolta", "loop_aberto", "autenticidade_youtube",
            "escolhas_criativas"} <= set(por)
    assert por["gancho_3s"]["nota"] == 8
    assert por["reviravolta"]["nota"] == 7
    assert por["loop_aberto"]["nota"] == 8
    assert por["autenticidade_youtube"]["nota"] == 8
    assert por["autenticidade_youtube"]["evidencia"] == "The vine holds."
    assert "JUIZES_LLM_JSON" in fake.prompts[0]


@pytest.mark.parametrize("campo,nota", [
    ("gancho_3s", 6),
    ("reviravolta", 5),
    ("loop_aberto", 6),
])
def test_nota_abaixo_do_limiar_reprova(campo, nota):
    dados = resposta()
    dados[campo]["nota"] = nota
    rel = juizes_llm.julgar_episodio(roteiro_minimo(),
                                     completar=Fake(json.dumps(dados)))
    assert not rel["ok"]
    por = {n["nome"]: n for n in rel["notas"]}
    assert por[campo]["ok"] is False
    assert any(p.startswith(campo) for p in rel["problemas"])


def test_flag_template_reprova_mesmo_com_nota_alta():
    fake = Fake(json.dumps(resposta(autenticidade=9,
                                    flags_autenticidade=["template"])))
    rel = juizes_llm.julgar_episodio(roteiro_minimo(), completar=fake)
    assert not rel["ok"]
    assert any("template" in p for p in rel["problemas"])


def test_cliche_de_ia_reprova_mesmo_com_nota_10_e_flags_vazias():
    falas = [
        "The vine holds. Little did they know the truck was parked uphill.",
        "The vine is tied.",
    ]
    fake = Fake(json.dumps(resposta(autenticidade=10)))
    rel = juizes_llm.julgar_episodio(roteiro_minimo(falas=falas), completar=fake)
    assert not rel["ok"]
    assert any("cliche" in p for p in rel["problemas"])


def test_cadencia_uniforme_reprova_mesmo_com_nota_10():
    falas = [
        "The vine holds the road tonight. The truck waits below the trees. "
        "The dark counts every step.",
        "The vine is tied.",
    ]
    rel = juizes_llm.julgar_episodio(roteiro_minimo(falas=falas),
                                     completar=Fake(json.dumps(resposta(
                                         autenticidade=10))))
    assert not rel["ok"]
    assert any("cadencia" in p for p in rel["problemas"])


def test_escolhas_ausentes_reprovam_sem_chamar_o_modelo():
    roteiro = roteiro_minimo()
    del roteiro["escolhas_criativas"]
    fake = Fake(json.dumps(resposta()))
    rel = juizes_llm.julgar_episodio(roteiro, completar=fake)
    assert not rel["ok"]
    assert fake.prompts == []
    assert any("escolhas_criativas" in p for p in rel["problemas"])


def test_cta_formula_reprova():
    roteiro = roteiro_minimo()
    roteiro["escolhas_criativas"] = escolhas(cta="Follow for part two.")
    fake = Fake(json.dumps(resposta()))
    rel = juizes_llm.julgar_episodio(roteiro, completar=fake)
    assert not rel["ok"]
    assert any("cta formula" in p for p in rel["problemas"])
    assert fake.prompts == []


def test_tipo_gancho_igual_ao_anterior_reprova():
    anterior = roteiro_minimo(16, tipo="question")
    atual = roteiro_minimo(17, tipo="question")
    direto = juizes_llm.checar_escolhas_criativas(atual, anterior)
    assert not direto["ok"]
    assert any("tipo_gancho repetido" in p for p in direto["problemas"])
    fake = Fake(json.dumps(resposta()))
    rel = juizes_llm.julgar_episodio(atual, anterior, completar=fake)
    assert not rel["ok"]
    assert fake.prompts == []


def test_json_invalido_nao_levanta():
    rel = juizes_llm.julgar_episodio(roteiro_minimo(),
                                     completar=Fake("isso nao e json"))
    assert not rel["ok"]
    assert "resposta LLM ilegivel" in rel["problemas"]


def test_json_em_cerca_markdown_e_aceito():
    texto = "```json\n" + json.dumps(resposta()) + "\n```"
    rel = juizes_llm.julgar_episodio(roteiro_minimo(), completar=Fake(texto))
    assert rel["ok"], rel["problemas"]


# --- juiz de arco -------------------------------------------------------------

@pytest.mark.parametrize("nota,esperado", [(8, True), (6, False)])
def test_julgar_arco_conforme_nota(nota, esperado):
    fake = Fake(json.dumps({"coerencia_arco": {
        "nota": nota, "motivo": "arco", "evidencia": "the vine", "flags": []}}))
    rel = juizes_llm.julgar_arco([roteiro_minimo()], canon="arc text",
                                 completar=fake)
    assert rel["ok"] is esperado
    assert "COERENCIA_ARCO" in fake.prompts[0]


# --- reescrita guiada ---------------------------------------------------------

def test_reescrever_guiado_devolve_cenas_parseadas():
    original = roteiro_minimo()
    novo = {"cenas": [{"fala": "The vine holds.", "imagens": ["x", "y"]},
                      {"fala": "The vine is tied."}]}
    fake = Fake(json.dumps(novo))
    saida = juizes_llm.reescrever_guiado(original, ["gancho fraco"],
                                         completar=fake)
    assert [c["fala"] for c in saida["cenas"]] == ["The vine holds.",
                                                   "The vine is tied."]
    assert "REESCRITA_GUIADA" in fake.prompts[0]
    # id, episodio e escolhas sobrevivem quando a reescrita derruba
    assert saida["id"] == original["id"]
    assert saida["episodio"] == original["episodio"]
    assert saida["escolhas_criativas"] == original["escolhas_criativas"]
    # imagem da cena que a reescrita nao mandou sobrevive
    assert saida["cenas"][1]["imagens"] == original["cenas"][1]["imagens"]


@pytest.mark.parametrize("ruim", [
    "isso nao e json",
    json.dumps({"titulo": "sem cenas"}),
    json.dumps({"cenas": [{"fala": "  "}]}),
])
def test_reescrever_guiado_json_ruim_devolve_original(ruim):
    original = roteiro_minimo()
    assert juizes_llm.reescrever_guiado(original, ["x"],
                                        completar=Fake(ruim)) is original


# --- fabrica com juizes LLM ---------------------------------------------------

def _ficha_do_plano(numero):
    return juizes._indice_plano(juizes.carregar_plano())[numero]


def _roteiro_autorado_17():
    return fabrica_roteiros.roteiro(17, _ficha_do_plano(17))


def test_fabrica_reescreve_uma_vez_e_aceita(tmp_path, monkeypatch):
    contagem = {"julgamentos": 0, "reescritas": 0}
    autorado = json.dumps(_roteiro_autorado_17(), ensure_ascii=False)

    def completar(mensagens):
        prompt = mensagens[-1]["content"]
        if juizes_llm.MARCADOR_ARCO in prompt:
            return json.dumps({"coerencia_arco": {
                "nota": 9, "motivo": "arco", "evidencia": "the vine",
                "flags": []}})
        if juizes_llm.MARCADOR_REESCRITA in prompt:
            contagem["reescritas"] += 1
            return autorado
        contagem["julgamentos"] += 1
        if contagem["julgamentos"] == 1:
            return json.dumps(resposta(gancho=4))
        return json.dumps(resposta())

    monkeypatch.setattr(llm, "completar", completar)
    rel = fabrica.escrever_lote(de=17, ate=17, dry_run=True,
                                semente_anterior=fabrica.SEMENTE_E16,
                                diretorio_alertas=str(tmp_path),
                                com_juizes_llm=True)
    assert rel["ok"], [e["problemas"] for e in rel["episodios"]]
    assert contagem == {"julgamentos": 2, "reescritas": 1}
    assert rel["chamou_llm"] is True
    assert rel["alertas"] == []
    episodio = rel["episodios"][0]
    assert episodio["ok"] and episodio["roteiro"]["aprovado_pelos_gates"] is True
    assert episodio["reescritas_llm"] == 1


def test_fabrica_alerta_apos_duas_reescritas(tmp_path, monkeypatch):
    monkeypatch.setenv(fabrica.VARIAVEL_MENCAO_SLACK, "U999")
    contagem = {"julgamentos": 0, "reescritas": 0}
    autorado = json.dumps(_roteiro_autorado_17(), ensure_ascii=False)

    def completar(mensagens):
        prompt = mensagens[-1]["content"]
        if juizes_llm.MARCADOR_REESCRITA in prompt:
            contagem["reescritas"] += 1
            return autorado
        contagem["julgamentos"] += 1
        return json.dumps(resposta(gancho=3))

    monkeypatch.setattr(llm, "completar", completar)
    rel = fabrica.escrever_lote(de=17, ate=17, dry_run=True,
                                semente_anterior=fabrica.SEMENTE_E16,
                                diretorio_alertas=str(tmp_path),
                                com_juizes_llm=True)
    assert rel["ok"] is False
    assert contagem == {"julgamentos": 3, "reescritas": 2}
    assert rel["episodios"][0]["ok"] is False
    assert len(rel["alertas"]) == 1
    dado = json.loads(open(rel["alertas"][0], encoding="utf-8").read())
    assert dado["texto"].startswith("<@U999>")
    assert "juizes LLM" in dado["texto"] and "2 reescritas" in dado["texto"]
    assert dado["enviado"] is False


def test_fabrica_alerta_quando_o_arco_llm_reprova(tmp_path, monkeypatch):
    def completar(mensagens):
        prompt = mensagens[-1]["content"]
        if juizes_llm.MARCADOR_ARCO in prompt:
            return json.dumps({"coerencia_arco": {
                "nota": 4, "motivo": "repetitivo", "evidencia": "the vine",
                "flags": []}})
        return json.dumps(resposta())

    monkeypatch.setattr(llm, "completar", completar)
    rel = fabrica.escrever_lote(de=17, ate=17, dry_run=True,
                                semente_anterior=fabrica.SEMENTE_E16,
                                diretorio_alertas=str(tmp_path),
                                com_juizes_llm=True)
    assert rel["ok"] is False
    assert rel["episodios"][0]["ok"] is True
    assert rel["arco_llm"]["ok"] is False
    assert len(rel["alertas"]) == 1
    assert rel["alertas"][0].endswith("slack-s01-arco.json")


def test_fabrica_sem_flag_nao_chama_o_modelo(tmp_path, monkeypatch):
    def proibido(mensagens):
        raise AssertionError("sem flag a fabrica nao pode chamar llm.completar")

    monkeypatch.setattr(llm, "completar", proibido)
    rel = fabrica.escrever_lote(de=17, ate=17, dry_run=True,
                                semente_anterior=fabrica.SEMENTE_E16,
                                diretorio_alertas=str(tmp_path),
                                com_juizes_llm=False)
    assert rel["ok"], [e["problemas"] for e in rel["episodios"]]
    assert rel["chamou_llm"] is False
    assert rel["alertas"] == []


def test_flag_ligado_por_env(monkeypatch):
    assert fabrica._juizes_llm_ligados(None) is False
    monkeypatch.setenv(fabrica.VARIAVEL_JUIZES_LLM, "sim")
    assert fabrica._juizes_llm_ligados(None) is True
    assert fabrica._juizes_llm_ligados(False) is False


# --- gerador: escolhas criativas e E16 ---------------------------------------

def test_roteiro_traz_escolhas_criativas_da_persona():
    roteiro = fabrica_roteiros.roteiro(17, FICHA_17)
    criativas = roteiro["escolhas_criativas"]
    assert criativas["persona"] == "caminhoneiro-das-fitas"
    for chave in juizes_llm.CHAVES_ESCOLHAS:
        assert str(criativas.get(chave) or "").strip()
    assert criativas["cta"] is None
    assert criativas["tipo_gancho"] == "question"
    assert criativas["opiniao"] == fabrica_roteiros.PERSONA_NARRADOR["opiniao"]
    assert criativas["memoria"] == fabrica_roteiros.PERSONA_NARRADOR["memoria"]
    r16 = fabrica_roteiros.roteiro(16, _ficha_do_plano(16))
    assert r16["escolhas_criativas"]["tipo_gancho"] != criativas["tipo_gancho"]


def test_e16_liga_no_gancho_do_e15_e_no_e17():
    ficha16 = _ficha_do_plano(16)
    r16 = fabrica_roteiros.roteiro(16, ficha16)
    r17 = fabrica_roteiros.roteiro(17, FICHA_17)
    rel16 = juizes.julgar_episodio(r16, GANCHO_E15, ficha16,
                                     ct=fabrica_roteiros.CONTRATO_DO_CORPUS)
    assert rel16["ok"], rel16["problemas"]
    assert juizes.julgar_ligacao(r16, r17)["ok"]


def test_gancho_fraco_reprova_no_criterio_gancho():
    fake = Fake(json.dumps(resposta(gancho=3)))
    resultado = juizes_llm.julgar_episodio(roteiro_minimo(), completar=fake)
    assert not resultado['ok']
    assert any('gancho_3s' in problema for problema in resultado['problemas'])
