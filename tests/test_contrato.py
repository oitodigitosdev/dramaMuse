import pytest

from dramamuse.contrato import CONTRATO, EN_FOLCLORE, PT_40S, perfil, perfil_ativo


def test_perfil_pt_continua_o_contrato_de_40s():
    assert CONTRATO is PT_40S
    assert (PT_40S.cenas, PT_40S.palavras, PT_40S.duracao_s, PT_40S.tomadas) == (
        (5, 7), (90, 140), (38.0, 42.0), None)


def test_perfil_en_folclore_61_a_95s_com_tomadas_e_sem_rate():
    assert EN_FOLCLORE.duracao_s == (61.0, 95.0)
    assert (EN_FOLCLORE.cenas, EN_FOLCLORE.palavras) == ((6, 8), (106, 230))
    assert EN_FOLCLORE.palavras_alvo == 127
    assert EN_FOLCLORE.palavras_que_cabem() == (106, 157)
    assert (EN_FOLCLORE.tomadas, EN_FOLCLORE.imagens) == ((12, 22), (12, 16))
    assert (EN_FOLCLORE.tomada_s, EN_FOLCLORE.tomada_media_max_s) == ((1.8, 6.0), 4.5)
    assert EN_FOLCLORE.ajuste_ritmo_max_pct == 0
    assert EN_FOLCLORE.servicos == ("youtube", "instagram", "tiktok")


def test_perfil_ativo_vem_do_ambiente(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    assert perfil_ativo() is PT_40S
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    assert perfil_ativo() is EN_FOLCLORE
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en")
    with pytest.raises(ValueError, match="perfil desconhecido: 'en'"):
        perfil_ativo()
    assert perfil("pt_40s") is PT_40S
