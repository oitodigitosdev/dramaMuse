import pytest

from dramamuse.contrato import EN_FOLCLORE
from dramamuse import temas


def test_roteiro_fora_da_faixa_nao_reprova_por_palavras():
    roteiro = {"cenas": [{"fala": "A dead woman knocks beneath the floor."} for _ in range(8)],
               "metadados": {"titulo_post": "A dead woman knocks"}}
    assert not [c for c in EN_FOLCLORE.checar_roteiro(roteiro) if c.nome == "palavras" and not c.ok]


def test_rubrica_de_qualidade_exige_gancho_e_nao_tamanho():
    pergunta = temas._perguntas_qualidade_roteiro()["qualidade"]["instructions"].lower()
    assert "weak hook" in pergunta
    assert "word count" in pergunta
    assert "do not reject" in pergunta


def test_jev_reprova_gancho_fraco_mesmo_com_nota_geral_alta(monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'teste')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *args: {
        'qualidade': {'type': 'score', 'score': 9},
        'gancho': {'type': 'score', 'score': 2},
    })
    nota, motivo = temas.julgar_roteiro({'cenas': [{'fala': 'It was an ordinary day.'}]})
    assert nota < 8
    assert 'hook' in motivo.lower()
    assert 'gancho' not in motivo.lower()


def test_motivo_en_gancho_e_qualidade_combinados_e_feedback_qualidade(monkeypatch):
    from dramamuse import llm
    from dramamuse.contrato import PT_40S

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'teste')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *args: {
        'qualidade': {
            'type': 'score',
            'score': 4,
            'legend': {'4': 'average: correct but predictable horror', '9': 'exceptional'},
        },
        'gancho': {
            'type': 'score',
            'score': 2,
            'legend': {'2': 'generic with no tension', '9': 'exceptional hook'},
        },
    })
    nota, motivo = temas.julgar_roteiro({'cenas': [{'fala': 'It was an ordinary day.'}]})
    assert nota < 8
    assert 'predictable horror' in motivo
    assert 'generic with no tension' in motivo
    assert 'hook 2.2/10' in motivo

    texto_en = llm.feedback_qualidade(nota, motivo, EN_FOLCLORE)
    assert 'predictable horror' in texto_en
    assert 'generic with no tension' in texto_en
    assert 'abaixo do corte' not in texto_en

    vazio_en = llm.feedback_qualidade(6.5, '', EN_FOLCLORE)
    assert 'Reason: below cut.' in vazio_en
    assert 'abaixo do corte' not in vazio_en

    vazio_pt = llm.feedback_qualidade(6.5, '', PT_40S)
    assert 'Motivo: abaixo do corte.' in vazio_pt


def test_feedback_qualidade_orienta_payoff_fraco_sem_mudar_nota_ou_tentativas():
    from dramamuse import llm, pipeline
    from dramamuse.contrato import PT_40S

    texto_en = llm.feedback_qualidade(
        7.2, 'acceptable: one mystery, payoff still loose', EN_FOLCLORE)
    assert '7.2/10 (minimum 8)' in texto_en
    assert 'Reason: acceptable: one mystery, payoff still loose.' in texto_en
    assert 'Concrete fix for a weak payoff' in texto_en
    assert 'Concrete fix for a weak closing' in texto_en
    assert 'last spoken line' in texto_en
    assert 'complete JSON only' in texto_en

    texto_pt = llm.feedback_qualidade(
        6.8, 'fechamento fraco e payoff solto', PT_40S)
    assert '6.8/10 a este roteiro (minimo 8)' in texto_pt
    assert 'Orientacao concreta para payoff fraco' in texto_pt
    assert 'Orientacao concreta para fechamento fraco' in texto_pt
    assert 'ultima fala' in texto_pt
    assert 'JSON completo' in texto_pt

    sem = llm.feedback_qualidade(6.5, 'generic with no tension', EN_FOLCLORE)
    assert 'Concrete fix for a weak payoff' not in sem
    assert pipeline.MAX_CORRECOES == 2


def test_ep01_fora_da_faixa_segue_ao_jev(monkeypatch):
    import json
    from pathlib import Path
    from dramamuse import pipeline

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'teste')
    roteiro = json.loads((Path(__file__).parent / 'fixtures/oit142/roteiro.json').read_text())
    assert sum(len(c['fala'].split()) for c in roteiro['cenas']) == 253
    pipeline._normalizar_roteiro(roteiro, 'ep01')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *args: {
        'qualidade': {'type': 'score', 'score': 9},
        'gancho': {'type': 'score', 'score': 9},
    })
    nota, _ = temas.julgar_roteiro(roteiro)
    assert temas.passa_corte(nota)



@pytest.mark.parametrize('gancho', [
    {'type': 'noul', 'score': 9},
    {'type': 'score', 'score': 9, 'legend': {'0': 'bad', '100': 'excellent'}},
])
def test_jev_recusa_tipo_ou_escala_incompativel_no_gancho(monkeypatch, gancho):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *args: {
        'qualidade': {'type': 'score', 'score': 9}, 'gancho': gancho})
    with pytest.raises(RuntimeError, match='resposta Jev invalida') as falha:
        temas.julgar_roteiro({'cenas': [{'fala': 'A shadow moved.'}]})
    assert 'gancho' in str(falha.value.__cause__)


@pytest.mark.parametrize('qualidade', [
    {'score': 85},
    {'type': 'score', 'score': 85, 'legend': {'0': 'bad', '100': 'excellent'}},
    {'type': 'noul', 'noul': 0.85},
    8.5,
])
def test_jev_recusa_tipo_ou_escala_incompativel_na_qualidade(monkeypatch, qualidade):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *args: {
        'qualidade': qualidade, 'gancho': {'type': 'score', 'score': 9}})
    with pytest.raises(RuntimeError, match='resposta Jev invalida') as falha:
        temas.julgar_roteiro({'cenas': [{'fala': 'A shadow moved.'}]})
    assert 'qualidade' in str(falha.value.__cause__)


def test_jev_aprova_qualidade_score_valido_na_escala(monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *args: {
        'qualidade': {'type': 'score', 'score': 8},
        'gancho': {'type': 'score', 'score': 8},
    })
    nota, _ = temas.julgar_roteiro({'cenas': [{'fala': 'A shadow moved.'}]})
    assert temas.passa_corte(nota)


def test_autora_en_usa_a_rubrica_sem_estrutura_mecanica_paralela():
    from dataclasses import replace
    from dramamuse import llm_prompt
    contrato = replace(EN_FOLCLORE, regras=replace(EN_FOLCLORE.regras, rubrica='RUBRICA COMPARTILHADA'))
    pedido = llm_prompt._prompt_usuario_en('Synthetic', contrato)
    assert contrato.regras.rubrica in pedido
    texto = (llm_prompt.SYSTEM_EN + pedido).lower()
    for regra_antiga in ('mid-video rehook', '15-20s', 'semantically echo',
                         'last sentence shares with the first'):
        assert regra_antiga not in texto
    assert 'no ai cliches' in texto
