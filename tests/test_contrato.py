import pytest

from dramamuse.contrato import CONTRATO, EN_FOLCLORE, PT_40S, perfil, perfil_ativo


def test_perfil_pt_continua_o_contrato_de_40s():
    assert CONTRATO is PT_40S
    assert (PT_40S.cenas, PT_40S.palavras, PT_40S.duracao_s, PT_40S.tomadas) == (
        (5, 7), (90, 140), (38.0, 42.0), None)


def test_perfil_en_folclore_longo_com_tomadas_e_sem_rate():
    # v2.4 (05/11/2026): os roteiros aprovados (237-259 palavras) mandam no formato;
    # a voz medida em 05/11 da 2,30-2,42 palavras/s, entao o episodio sai ~1:45-1:50.
    assert EN_FOLCLORE.duracao_s == (90.0, 120.0)
    assert (EN_FOLCLORE.cenas, EN_FOLCLORE.palavras) == ((6, 8), (230, 260))
    assert EN_FOLCLORE.palavras_alvo == 245
    assert EN_FOLCLORE.palavras_que_cabem() == (218, 276)
    assert (EN_FOLCLORE.tomadas, EN_FOLCLORE.imagens) == ((20, 44), (12, 16))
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
