"""Direcao editorial dos pilotos R1-R5 e do T1 no prompt, sem rede.

Os pilotos usam `_prompt_usuario_en(..., formato=...)` no fluxo real de
`llm.gerar_roteiro`; o T1 usa o prompt sem formato. Aqui medimos o texto e o
fluxo de mensagens (system + user) com `completar` interceptado.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from dramamuse import llm, llm_prompt
from dramamuse.contrato import EN_FOLCLORE
from dramamuse.roteiros import registro

ESCOLHAS = {
    "r1_would_you": {
        "template": "sobreviva", "versao": 1,
        "variantes": {"gancho": "would_you", "fecho": "pergunta"},
    },
    "r5_atlas": {
        "template": "sobreviva", "versao": 1,
        "variantes": {"gancho": "atlas", "fecho": "ordem"},
    },
    "r2_afirmacao": {
        "template": "top5", "versao": 1, "variantes": {"gancho": "afirmacao"},
    },
    "r2_pergunta": {
        "template": "top5", "versao": 1, "variantes": {"gancho": "pergunta"},
    },
    "r3_duelo": {"template": "duelo", "versao": 1, "variantes": {}},
    "r4_pesadelo": {
        "template": "pesadelo", "versao": 1,
        "variantes": {"abertura": "serie", "pessoa": "segunda", "ritmo": "rapido"},
    },
}


def _prompt(escolha: dict) -> str:
    formato = registro.formato_para_prompt(escolha)
    return llm_prompt._prompt_usuario_en("El Silbon", EN_FOLCLORE, formato=formato)


class _Parar(Exception):
    """Interrompe o fluxo antes da primeira resposta do modelo."""


@pytest.fixture()
def perfil_en(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("DRAMAMUSE_GANCHO_SOBREVIVENCIA", raising=False)
    monkeypatch.setattr(
        llm, "_config_llm",
        lambda: SimpleNamespace(chave="stub"))


def _capturar(monkeypatch):
    mensagens: list[list[dict]] = []

    def capturar(mensagens_enviadas):
        mensagens.append(mensagens_enviadas)
        raise _Parar

    monkeypatch.setattr(llm, "completar", capturar)
    return mensagens


def test_t1_tem_motor_de_retencao_e_coesao():
    prompt = llm_prompt._prompt_avulso("A ferry at midnight", EN_FOLCLORE)
    assert "T1 STORY ENGINE" in prompt
    assert "Every 6-8s" in prompt
    assert "COHESION" in prompt
    assert "no new entity or ability after the midpoint" in prompt
    assert "Pontianak" not in prompt


def test_t1_abre_no_errado_e_nao_em_pergunta_retorica():
    prompt = llm_prompt._prompt_avulso("A ferry at midnight", EN_FOLCLORE)
    assert "at most 10 words" in prompt
    assert "never open with a generic warning" in prompt
    assert "a rhetorical question" in prompt
    assert "no backstory and no establishing shot" in prompt


def test_gancho_de_sobrevivencia_continua_trocando_por_ambiente(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_GANCHO_SOBREVIVENCIA", "1")
    prompt = llm_prompt._prompt_avulso("El Silbon", EN_FOLCLORE)
    assert llm_prompt.REGRAS_GANCHO_SOBREVIVENCIA_EN in prompt
    assert llm_prompt.REGRAS_GANCHO_EN not in prompt


@pytest.mark.parametrize("nome", sorted(ESCOLHAS), ids=sorted(ESCOLHAS))
def test_pilotos_nao_vazam_batidas_em_portugues(nome):
    prompt = _prompt(ESCOLHAS[nome])
    for trecho in ("como caca", "aparencia em 2-3", "fecho: pergunta",
                   "criatura na tela", "protecao ritual"):
        assert trecho not in prompt, (nome, trecho)


@pytest.mark.parametrize("nome", sorted(ESCOLHAS), ids=sorted(ESCOLHAS))
def test_pilotos_medem_o_banda_de_palavras_e_flexibilizam_os_segundos(nome):
    prompt = _prompt(ESCOLHAS[nome])
    assert "replacing the generic duration" in prompt
    assert "word band is the enforced pre-render proxy" in prompt
    assert "seconds stay flexible" in prompt


@pytest.mark.parametrize("nome", sorted(ESCOLHAS), ids=sorted(ESCOLHAS))
def test_pilotos_tem_regra_de_coesao(nome):
    prompt = _prompt(ESCOLHAS[nome])
    assert "COHESION" in prompt
    assert "state the rule before it is used" in prompt.lower()
    assert "no new entity or ability after the midpoint" in prompt
    assert "never make the first spoken sentence a restatement of the title" in prompt


@pytest.mark.parametrize("nome", sorted(ESCOLHAS), ids=sorted(ESCOLHAS))
def test_pilotos_nao_pedem_loop_mecanico(nome):
    prompt = _prompt(ESCOLHAS[nome])
    assert "loop_fim_inicio" not in prompt
    assert "rehook (actual spoken line)" not in prompt


def test_t1_continua_com_loop_e_rehook_explicitos():
    prompt = llm_prompt._prompt_avulso("A ferry at midnight", EN_FOLCLORE)
    assert "loop_fim_inicio" in prompt
    assert "rehook (actual spoken line)" in prompt


def test_r1_would_you_coloca_a_pergunta_depois_da_ameaca():
    prompt = _prompt(ESCOLHAS["r1_would_you"])
    assert "Would you survive this?" in prompt
    assert "in sentences 2-3, never as sentence 1" in prompt
    assert "One of the monsters has escaped" in prompt
    assert "name the creature and the place by the third sentence" in prompt


def test_r5_atlas_permite_pais_mas_nao_prefixo_de_cenario():
    prompt = _prompt(ESCOLHAS["r5_atlas"])
    assert "In <country>, <signal>." in prompt
    assert "do not start with 'In the'" in prompt
    assert "local opening gate rejects a scenery prefix" in prompt
    assert "exact survival order in CAPS" in prompt
    assert "those belong only to the other variant" in prompt


def test_r5_atlas_pede_os_campos_proprios():
    prompt = _prompt(ESCOLHAS["r5_atlas"])
    assert "pais, sinal and ordem" in prompt
    assert "gancho=atlas" in prompt
    assert "fecho=ordem" in prompt


def test_r2_lista_vem_depois_da_ameaca_concreta():
    prompt = _prompt(ESCOLHAS["r2_afirmacao"])
    assert "Five Brazilian legends" in prompt
    assert "come after that first concrete statement, never as sentence 1" in prompt
    assert "rising fear order" in prompt
    assert "Which one would you not survive?" in prompt


@pytest.mark.parametrize("nome", ["r2_afirmacao", "r2_pergunta"])
def test_r2_nao_abre_na_pergunta(nome):
    prompt = _prompt(ESCOLHAS[nome])
    assert "never as sentence 1" in prompt


def test_r2_usa_sete_cenas_e_r3_usa_oito():
    assert "exactly seven" in _prompt(ESCOLHAS["r2_afirmacao"])
    assert "exactly eight" in _prompt(ESCOLHAS["r3_duelo"])


def test_sobreviva_espalha_as_batidas_pelas_cenas():
    for nome in ("r1_would_you", "r5_atlas"):
        assert "spread the five beats across the scene count" in _prompt(ESCOLHAS[nome])


def test_r3_nomeia_os_lutadores_antes_da_pergunta():
    prompt = _prompt(ESCOLHAS["r3_duelo"])
    assert "Sentence 2 names both fighters and asks 'Who wins?'" in prompt
    assert "Never open on the question" in prompt
    assert "exploit a weakness already stated" in prompt
    assert "duelo with x and y" in prompt


def test_r4_serie_coloca_a_pergunta_no_lugar_certo():
    prompt = _prompt(ESCOLHAS["r4_pesadelo"])
    assert "Who is it tonight?" in prompt
    assert "inside the first 95 characters, never as sentence 1" in prompt
    assert "In <place>, you learn one rule" in prompt
    assert "'a backland town'" in prompt


def test_fluxo_real_do_piloto_usa_system_e_prompt_do_formato(monkeypatch, perfil_en):
    mensagens = _capturar(monkeypatch)
    with pytest.raises(_Parar):
        llm.gerar_roteiro("El Silbon", roteiro_template=ESCOLHAS["r5_atlas"])
    sistema, usuario = mensagens[0][0]["content"], mensagens[0][1]["content"]
    assert sistema == llm_prompt.SYSTEM_EN_PILOTO
    assert "FORMAT R1 Você Sobreviveria?" in usuario
    assert "OPENING (sobreviva)" in usuario
    assert "gancho=atlas" in usuario


def test_fluxo_real_do_t1_usa_o_prompt_sem_formato(monkeypatch, perfil_en):
    mensagens = _capturar(monkeypatch)
    espelho = {"template": "espelho", "versao": 1, "variantes": {}}
    with pytest.raises(_Parar):
        llm.gerar_roteiro("A ferry at midnight", roteiro_template=espelho)
    sistema, usuario = mensagens[0][0]["content"], mensagens[0][1]["content"]
    assert sistema == llm_prompt.SYSTEM_EN
    assert "T1 STORY ENGINE" in usuario
    assert "Pontianak" not in usuario


def test_system_do_piloto_nao_pede_abertura_generica():
    sistema = llm_prompt.SYSTEM_EN_PILOTO
    assert "at most ten words" in sistema
    assert "come after a concrete statement" in sistema
    assert "no new entity after the midpoint" in sistema


_CONTRADICOES_FRAME_ZERO = (
    "creature on screen",
    "five creatures in frame 0",
    "both creatures in frame 0",
    "the creature visible",
    "mosaic",
    "two creatures",
    "creature visible",
    "Put the creature named",
    "Put one named fighter",
    "holds the creature",
)


@pytest.mark.parametrize("nome", sorted(ESCOLHAS), ids=sorted(ESCOLHAS))
def test_pilotos_trocam_criatura_no_frame_zero_por_pista_fisica_nomeada(nome):
    prompt = _prompt(ESCOLHAS[nome])
    for trecho in _CONTRADICOES_FRAME_ZERO:
        assert trecho not in prompt, (nome, trecho)
    assert "concrete physical clue" in prompt
    assert "Fire Snake tracks" in prompt
    assert "use the exact creature name" in prompt
    assert "no visible body" in prompt
    assert "Show each creature only after its spoken presentation" in prompt


def test_catalogo_nao_pede_mosaico_nem_criaturas_visiveis_no_frame_zero():
    for template in registro.CATALOGO:
        if template.id == "espelho":
            continue
        texto = " ".join(template.batidas).casefold()
        for trecho in ("criatura na tela", "mosaico", "duas criaturas",
                       "criatura visivel", "criaturas no frame 0"):
            assert trecho not in texto, (template.id, trecho)
        assert "pista fisica concreta" in texto
        assert "apresentacao falada" in texto


def test_roleta_aguarda_o_giro_antes_de_mostrar_a_criatura():
    formato = registro.formato_para_prompt(
        ESCOLHAS["r1_would_you"], template_video="roleta")
    prompt = llm_prompt._prompt_usuario_en(
        "El Silbon", EN_FOLCLORE, template_video="roleta", formato=formato)
    assert "Wait for the wheel spin before showing the creature" in prompt
    assert "only the named creature's concrete physical clue" in prompt
    assert "after its spoken presentation" in prompt
    assert "creature on screen" not in prompt


def test_t1_usa_pista_fisica_e_nao_criatura_visivel_no_frame_zero():
    prompt = llm_prompt._prompt_avulso("A ferry at midnight", EN_FOLCLORE)
    assert "threat visible in frame 0" not in prompt
    assert "concrete physical clue" in prompt
    assert "show the creature body only after its spoken presentation" in prompt


@pytest.mark.parametrize("nome", sorted(ESCOLHAS), ids=sorted(ESCOLHAS))
def test_fluxo_real_usa_prompt_do_formato_e_pista_nomeada(
        nome, monkeypatch, perfil_en):
    mensagens = _capturar(monkeypatch)
    with pytest.raises(_Parar):
        llm.gerar_roteiro("El Silbon", roteiro_template=ESCOLHAS[nome])
    sistema, usuario = mensagens[0][0]["content"], mensagens[0][1]["content"]
    formato = registro.formato_para_prompt(ESCOLHAS[nome])
    assert sistema == llm_prompt.SYSTEM_EN_PILOTO
    assert f"FORMAT {formato['nome']} ({formato['template']} v{formato['versao']})" in usuario
    assert llm_prompt._REGRA_PISTA_QUADRO_ZERO in usuario
    assert "Fire Snake tracks" in usuario


def test_fluxo_real_da_roleta_usa_a_espera_pelo_giro(monkeypatch, perfil_en):
    mensagens = _capturar(monkeypatch)
    with pytest.raises(_Parar):
        llm.gerar_roteiro(
            "El Silbon", roteiro_template=ESCOLHAS["r1_would_you"],
            template_video="roleta")
    sistema, usuario = mensagens[0][0]["content"], mensagens[0][1]["content"]
    assert sistema == llm_prompt.SYSTEM_EN_PILOTO
    assert "Wait for the wheel spin before showing the creature" in usuario
    assert llm_prompt._REGRA_PISTA_QUADRO_ZERO in usuario
