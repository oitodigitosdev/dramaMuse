import json

import pytest

from dramamuse import juizes, juizo_roteiro, verificar


def test_ligacao_recusada_inclui_gancho_nas_duas_falhas():
    gancho = "The silver mirror swallowed the trucker."
    resultado = juizes.julgar_ligacao(
        {"gancho_proximo": gancho},
        {"abre_do_anterior": "An empty road.", "cenas": [{"fala": "Dogs barked."}]})
    assert resultado["ok"] is False
    for prefixo in ("abre_do_anterior ignora o gancho anterior (",
                    "primeira fala nao retoma o gancho anterior ("):
        assert any(prefixo in problema and f'gancho="{gancho}"' in problema
                   for problema in resultado["problemas"])


# --- registro de aprovacao dos 3 juizes cegos --------------------------------

@pytest.fixture
def cerebro(tmp_path, monkeypatch):
    raiz = tmp_path / "cerebro"
    s01 = raiz / "projetos" / "canais" / "arquivo-sombrio" / "s01"
    s01.mkdir(parents=True)
    monkeypatch.setenv(juizo_roteiro.VARIAVEL_CEREBRO, str(raiz))
    monkeypatch.delenv(verificar.VARIAVEL_SEM_TRAVA_JUIZES, raising=False)
    return s01


def _registro(s01, **mudancas):
    pasta = s01 / juizo_roteiro.PASTA_JUIZES
    pasta.mkdir(exist_ok=True)
    dado = {"modelos": ["grok-4.7", "gpt-6.1-sol", "deepseek-v4.1-flash"],
            "notas": [9.0, 8.5, 8.5], "media": 8.67,
            "contradicoes_canone": 0, "veredito": "aprovado"}
    dado.update(mudancas)
    (pasta / "s01e21.json").write_text(json.dumps(dado), encoding="utf-8")


def _tabela(s01, linha="| s01e21 | 9 | 8.5 | 8.5 | 8.67 | 0 | aprovado |"):
    (s01 / juizo_roteiro.ARQUIVO_JUIZES).write_text(
        "# juizes cegos\n\n"
        "3 juizes cegos (a=grok-4.7, b=gpt-6.1-sol, c=deepseek-v4.1-flash).\n\n"
        "| episodio | juiz_a | juiz_b | juiz_c | media | contradicoes | veredito |\n"
        "|---|---|---|---|---|---|---|\n"
        f"{linha}\n",
        encoding="utf-8")


def test_sem_registro_de_aprovacao_reprova(cerebro):
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is False
    assert "sem registro de aprovacao" in motivo


def test_rv_cerebro_inexistente_cai_na_temporada_montada(tmp_path, monkeypatch):
    """Erro real do remux E21 na lane: RV_CEREBRO=path da VPS ausente no PC."""
    fantasma = tmp_path / "projetos" / "hermes-work" / "segundo-cerebro"
    assert not fantasma.exists()
    # Basename `temporada`, como em ~/.local/share/dramamuse-lane-*/temporada.
    s01 = tmp_path / "dramamuse-lane-validacao-2" / "temporada"
    s01.mkdir(parents=True)
    monkeypatch.setenv(juizo_roteiro.VARIAVEL_CEREBRO, str(fantasma))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(s01))
    _registro(s01)
    assert juizo_roteiro.pasta_s01() == str(s01)
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is True, motivo


def test_dois_modelos_reprovam(cerebro):
    _registro(cerebro, modelos=["grok-4.7", "gpt-6.1-sol"])
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is False
    assert "2 modelos" in motivo and "3 distintos" in motivo


def test_media_8_4_reprova(cerebro):
    _registro(cerebro, notas=[8.4, 8.4, 8.4], media=8.4)
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is False
    assert "8.40" in motivo and "8.5" in motivo


def test_contradicao_de_canone_reprova(cerebro):
    _registro(cerebro, contradicoes_canone=1)
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is False
    assert "1 contradicao" in motivo and "esperado 0" in motivo


def test_tres_modelos_media_8_5_e_sem_contradicao_aprovam(cerebro):
    _registro(cerebro)
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is True
    assert "3 modelos distintos" in motivo and "0 contradicoes" in motivo


def test_tabela_da_temporada_tambem_aprova_e_reprova_dois_juizes(cerebro):
    _tabela(cerebro)
    assert juizo_roteiro.aprovacao_juizes("S01E21")[0] is True
    _tabela(cerebro, linha="| s01e21 | 9 | 8.5 |  | 8.67 | 0 | aprovado |")
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is False
    assert "3 modelos distintos" in motivo


def test_json_por_episodio_vence_a_tabela(cerebro):
    _tabela(cerebro)
    _registro(cerebro, modelos=["grok-4.7", "gpt-6.1-sol"])
    ok, motivo = juizo_roteiro.aprovacao_juizes("s01e21")
    assert ok is False and "2 modelos" in motivo


def test_verificar_trava_episodio_identificavel_sem_registro(cerebro, tmp_path):
    check = verificar._checar_aprovacao_juizes(str(tmp_path), {"id": "s01e21"})
    assert check is not None
    assert check.ok is False and "sem registro" in check.valor


def test_env_antiga_nao_desliga_trava_dos_juizes(cerebro, tmp_path, monkeypatch):
    monkeypatch.setenv(verificar.VARIAVEL_SEM_TRAVA_JUIZES, "1")
    check = verificar._checar_aprovacao_juizes(str(tmp_path), {"id": "s01e21"})
    assert check is not None and check.ok is False
    assert "sem registro" in check.valor


def test_verificar_nao_aplica_trava_sem_id_de_episodio(tmp_path):
    assert verificar._checar_aprovacao_juizes(str(tmp_path), {}) is None


def test_aprovar_do_roteiro_continua_como_pre_filtro(monkeypatch):
    ok = {"ok": True, "notas": [], "problemas": []}

    def julgar(*args, **kwargs):
        return ok, ok, ok

    monkeypatch.setattr(juizo_roteiro, "julgar", julgar)
    rel = juizo_roteiro.aprovar({"cenas": [{"fala": "x"}]},
                                anterior_texto="", anterior_roteiro=None,
                                seguinte=None, aceitos=[], ficha={}, numero=17)
    assert rel["pass"] is True
    assert rel["pre_filtro"] is True


def test_tabela_sem_identificar_modelos_reprova(cerebro):
    _tabela(cerebro)
    arquivo = cerebro / juizo_roteiro.ARQUIVO_JUIZES
    arquivo.write_text("\n".join(linha for linha in arquivo.read_text().splitlines()
                                 if "a=grok" not in linha))
    assert juizo_roteiro.aprovacao_juizes("s01e21")[0] is False


def test_media_arredondada_nao_eleva_nota_abaixo_do_piso(cerebro):
    _registro(cerebro, notas=[8.49, 8.49, 8.49], media=8.5)
    assert juizo_roteiro.aprovacao_juizes("s01e21")[0] is False


@pytest.mark.parametrize("valor", ["0 ou 1", "0.5", "nenhuma (0)"])
def test_contradicoes_ambiguas_nao_aprovam(cerebro, valor):
    _registro(cerebro, contradicoes_canone=valor)
    assert juizo_roteiro.aprovacao_juizes("s01e21")[0] is False


def test_canal_en_sem_id_nao_pula_trava(tmp_path):
    check = verificar._checar_aprovacao_juizes(str(tmp_path), {}, obrigatoria=True)
    assert check is not None and check.ok is False
    assert "sem id" in check.valor


def test_tabela_aceita_numeros_formatados_como_o_checar_juizes(cerebro):
    _tabela(cerebro, linha="| s01e21 | **9** | `8.5` | 8.5 | **8.67** | **0** | aprovado |")
    assert juizo_roteiro.aprovacao_juizes("s01e21")[0] is True


def test_tabela_com_registros_duplicados_reprova(cerebro):
    linha = "| s01e21 | 9 | 8.5 | 8.5 | 8.67 | 0 | aprovado |"
    _tabela(cerebro, linha=linha + "\n" + linha)
    assert juizo_roteiro.aprovacao_juizes("s01e21")[0] is False
