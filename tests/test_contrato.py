import pytest

from dramamuse.contrato import CONTRATO, EN_FOLCLORE, PT_40S, perfil, perfil_ativo


def test_perfil_pt_continua_o_contrato_de_40s():
    assert CONTRATO is PT_40S
    assert (PT_40S.cenas, PT_40S.palavras, PT_40S.duracao_s, PT_40S.tomadas) == (
        (5, 7), (90, 140), (38.0, 42.0), None)


def test_perfil_en_folclore_tem_meta_flexivel_de_duracao():
    assert EN_FOLCLORE.duracao_s == (61.0, 65.0)
    assert EN_FOLCLORE.duracao_alvo_s == 63.0
    assert EN_FOLCLORE.regras.referencia_duracao_s == 60.0
    assert EN_FOLCLORE.regras.referencia_palavras_por_s == (4.5, 4.8)
    assert EN_FOLCLORE.palavras_por_s is None
    assert EN_FOLCLORE.palavras_que_cabem() is None
    assert EN_FOLCLORE.checar_duracao_estimada(280) is None
    assert (EN_FOLCLORE.cenas, EN_FOLCLORE.palavras) == ((6, 8), (270, 290))
    assert EN_FOLCLORE.palavras_alvo == 280
    assert EN_FOLCLORE.palavras is EN_FOLCLORE.regras.palavras
    assert (EN_FOLCLORE.tomadas, EN_FOLCLORE.imagens) == ((12, 30), (12, 16))
    assert (EN_FOLCLORE.tomada_s, EN_FOLCLORE.tomada_media_max_s) == ((1.8, 6.0), 4.5)
    assert EN_FOLCLORE.ajuste_ritmo_max_pct == 0
    assert EN_FOLCLORE.regras.duracao_flexivel is True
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


@pytest.mark.parametrize("duracao", [55.0, 70.0, 104.467, 130.0])
def test_duracao_en_medida_fora_da_meta_nao_reprova_historia(duracao):
    c = EN_FOLCLORE.checar_duracao(duracao)
    assert c.ok
    assert "orientativa" in c.esperado
    assert "sem bloqueio" in c.valor


@pytest.mark.parametrize("duracao", [0.0, -1.0, float("nan"), float("inf")])
def test_audio_sem_duracao_valida_continua_reprovado(duracao):
    assert not EN_FOLCLORE.checar_duracao(duracao).ok


def test_meta_flexivel_nao_altera_perfil_pt():
    assert not PT_40S.checar_duracao(70).ok


def test_meta_orientativa_vem_do_formato_sem_mudar_perfis_rigidos():
    from dramamuse.verificar import _meta_do_roteiro

    def meta(nome):
        return _meta_do_roteiro({"roteiro_template": {"template": nome}})

    medida = EN_FOLCLORE.checar_duracao(99.73, meta=meta("top5"))
    assert medida.ok and "90-100s" in medida.esperado
    assert "fora da meta" not in medida.valor
    assert "fora da meta" in EN_FOLCLORE.checar_duracao(101, meta=meta("duelo")).valor
    assert not PT_40S.checar_duracao(99, meta=meta("top5")).ok
    assert EN_FOLCLORE.checar_duracao(64, meta=meta("antigo")) == EN_FOLCLORE.checar_duracao(64)
