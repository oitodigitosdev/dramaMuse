"""Gancho dos 5 primeiros segundos: E12/E13 reais passam, E14 real falha.

Falas reais dos episodios como fixture; as regras e os limites vivem em
`abertura.py` (REGRAS_GANCHO e checar_abertura), usados pelo contexto da geracao
e pelo --verificar do perfil en_folclore.
"""
from dramamuse.abertura import (
    MAX_PALAVRAS_FRASE,
    MAX_PALAVRAS_GANCHO_TELA,
    REGRAS_GANCHO,
    checar_abertura,
)


def _e11():
    """E11 real: 1a frase boa; a cena 2 vira exposicao ("I live in ...")."""
    return {"cenas": [
        {"fala": "My godfather is calling from the corral. I buried him before "
                 "sunset. Now he wants me to open the gate."},
        {"fala": "I live in Brazil's Jequitinhonha Valley. On certain Fridays..."},
    ]}


def _e12():
    """E12 real: transgressao em 1a pessoa e prova estranha concreta na cena 2."""
    return {"cenas": [
        {"fala": "The tape knew what I was stealing."},
        {"fala": "my voice said, Yellow cup beneath your seat. It was there."},
    ]}


def _e13():
    """E13 real: regra proibida em 1a pessoa e gancho_tela de 6 palavras."""
    return {
        "cenas": [
            {"fala": "Never take a tape from a dying woman."},
            {"fala": "Ferry queue. Last night..."},
        ],
        "gancho_tela": {"texto": "NEVER TAKE A DYING WOMAN'S TAPE"},
    }


def _e14():
    """E14 real: abre com cenario antes de qualquer conflito."""
    return {"cenas": [
        {"fala": "Power cut on a Canastra cheese farm. The radio log starts: ..."},
    ]}


def test_e12_real_passa():
    assert checar_abertura(_e12()) == []


def test_e13_real_passa():
    assert checar_abertura(_e13()) == []


def test_e11_passa_a_regra_da_primeira_frase_e_aponta_a_cena_2_expositiva():
    problemas = checar_abertura(_e11())
    assert not any("1a frase com" in p for p in problemas)
    assert any("cena 2" in p and "'I live in'" in p for p in problemas)


def test_e14_real_falha_por_cenario():
    problemas = checar_abertura(_e14())
    assert problemas and "cenario/moldura ('Power cut')" in problemas[0]


def test_prefixo_de_cenario_ou_moldura_falha():
    for fala in ("On a rainy night, the bus stopped. Then it moved.",
                 "In the cab, the radio crackled. Nothing else.",
                 "It was almost dawn. The road was empty.",
                 "Diary entry, day four. The crossing was late.",
                 "Tape one starts here. Listen closely."):
        problemas = checar_abertura({"cenas": [{"fala": fala}, {"fala": "x y z."}]})
        assert any("cenario" in p for p in problemas), fala


def test_primeira_frase_longa_falha():
    fala = ("The old trucker stopped his rig at the wooden bridge tonight. "
            "Then he waited.")
    problemas = checar_abertura({"cenas": [{"fala": fala}]})
    assert MAX_PALAVRAS_FRASE == 10
    assert any("com 11 palavras" in p for p in problemas)


def test_gancho_tela_longo_falha():
    roteiro = _e13()
    roteiro["gancho_tela"] = {"texto": "This on screen hook has seven words"}
    problemas = checar_abertura(roteiro)
    assert MAX_PALAVRAS_GANCHO_TELA == 6
    assert any("gancho_tela com 7 palavras" in p for p in problemas)


def test_frase_sem_pontuacao_curta_parece_titulo():
    problemas = checar_abertura({"cenas": [{"fala": "Corral Gate"}]})
    assert any("parece titulo" in p for p in problemas)


def test_primeira_frase_igual_ao_titulo_falha():
    roteiro = {"titulo": "Corral Gate",
               "cenas": [{"fala": "Corral Gate. I closed it behind me."}]}
    assert any("repete o titulo" in p for p in checar_abertura(roteiro))


def test_verificar_mede_abertura():
    from dramamuse.verificar import _checar_abertura
    ok = _checar_abertura(_e13())
    assert ok.nome == "abertura" and ok.ok is True
    ruim = _checar_abertura(_e14())
    assert ruim.ok is False and "Power cut" in ruim.valor


def test_contexto_leva_o_bloco_hook_rules(temporada_en):
    from dramamuse.temporada import preparar_geracao
    contexto = preparar_geracao().contexto
    assert "HOOK RULES (first 5 seconds):" in contexto
    assert REGRAS_GANCHO in contexto


def test_contexto_pede_o_campo_gancho_tela(temporada_en):
    from dramamuse.temporada import preparar_geracao
    contexto = preparar_geracao().contexto
    assert '"gancho_tela": "<on-screen hook text, max 6 words, uppercase>"' in contexto


def test_exigir_gancho_tela_nao_muda_o_padrao_do_verificar():
    roteiro = {"cenas": [{"fala": "The tape knew what I was stealing."},
                         {"fala": "my voice said, the yellow cup was there."}]}
    assert checar_abertura(roteiro) == []
    assert checar_abertura(roteiro, exigir_gancho_tela=True) == [
        "gancho_tela ausente: falta o texto na tela (max 6 palavras)"]


def test_exigir_gancho_tela_string_sem_normalizar_tambem_falha():
    roteiro = {"cenas": [{"fala": "The tape knew what I was stealing."}],
               "gancho_tela": "NEVER TAKE A TAPE"}
    assert checar_abertura(roteiro) == []
    assert checar_abertura(roteiro, exigir_gancho_tela=True) == [
        "gancho_tela ausente: falta o texto na tela (max 6 palavras)"]


def test_exigir_gancho_tela_aceita_o_texto_normalizado():
    assert checar_abertura(_e13(), exigir_gancho_tela=True) == []
