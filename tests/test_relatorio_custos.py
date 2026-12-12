"""Regressao offline de scripts/relatorio_custos.py (fixtures proprias)."""
import importlib.util
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "relatorio_custos.py"
FIXTURE = ROOT / "tests" / "fixtures" / "relatorio_custos" / "cenarios"


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("relatorio_custos_teste", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


MODULO = _carregar_modulo()


def _ep(relatorio, slug):
    return next(e for e in relatorio["episodios"] if e["slug"] == slug)


def test_relatorio_completo_dos_fixtures():
    rel = MODULO.gerar_relatorio(FIXTURE)
    resumo = rel["resumo"]

    assert rel["schema"] == 1
    assert rel["somente_leitura"] is True
    assert resumo["episodios"] == 6
    assert resumo["aprovados"] == 1
    assert resumo["reprovados"] == 1
    assert resumo["sem_verificacao"] == 4
    assert resumo["verificacao_invalida"] == 0
    assert resumo["tentativas_com_recibo_sem_manifesto"] == 2
    assert [r["slug"] for r in resumo["reprovacoes"]] == ["avulso-2026-12-02-reprovado"]
    assert resumo["reprovacoes"][0]["falhas"] == ["ocupacao_palco"]


def test_recibos_vencent_manifesto_do_mesmo_provedor():
    rel = MODULO.gerar_relatorio(FIXTURE)
    aprovado = _ep(rel, "avulso-2026-12-01-aprovado")

    assert aprovado["aprovado"] is True
    assert aprovado["aprovacao"]["sha_confere"] is True
    # Manifesto tem 99 de Runware e 88 de M4: os recibos vencem os dois.
    assert aprovado["custos"]["real_usd"] == 0.05
    assert aprovado["custos"]["estimado_usd"] == 0.2
    runware = aprovado["custos"]["por_provedor"]["runware"]
    minimax = aprovado["custos"]["por_provedor"]["minimax"]
    assert runware["fonte"] == "recibos"
    assert minimax["fonte"] == "recibos"
    assert aprovado["custos"]["real_usd"] != 99.05
    assert aprovado["custos"]["estimado_usd"] != 88.2


def test_dedupe_por_id_dentro_do_episodio():
    rel = MODULO.gerar_relatorio(FIXTURE)
    aprovado = _ep(rel, "avulso-2026-12-01-aprovado")

    assert aprovado["tentativas"] == 3  # r1 repetido conta uma vez + m1 + m2
    assert aprovado["custos"]["por_provedor"]["runware"]["tentativas"] == 1
    assert aprovado["custos"]["por_provedor"]["runware"]["real_usd"] == 0.05


def test_runware_legado_sobrevive_sem_recibo_e_nao_dobra():
    rel = MODULO.gerar_relatorio(FIXTURE)
    legado = _ep(rel, "s01e01-legado")

    assert legado["aprovacao"]["status"] == "sem_verificacao"
    assert legado["custos"]["real_usd"] == 1.0
    assert legado["custos"]["estimado_usd"] == 1.7  # 1.2 Runware + 0.5 M4
    assert set(legado["custos"]["por_provedor"]) == {"runware", "minimax"}
    assert legado["custos"]["por_provedor"]["minimax"]["fonte"] == "manifesto"


def test_desconhecido_nao_vira_zero():
    rel = MODULO.gerar_relatorio(FIXTURE)
    desconhecido = _ep(rel, "avulso-2026-12-05-desconhecido")

    assert desconhecido["custos"]["real_usd"] is None
    assert desconhecido["custos"]["estimado_usd"] is None
    assert desconhecido["custos"]["desconhecido"] is True
    assert desconhecido["custos"]["por_provedor"]["minimax"]["desconhecido"] is True
    assert rel["resumo"]["episodios_com_custo_desconhecido"] == 1
    assert rel["resumo"]["provedores_desconhecidos"] == 1


def test_tentativas_com_recibo_sem_manifesto_e_sidecar_legado():
    rel = MODULO.gerar_relatorio(FIXTURE)
    orfao = _ep(rel, ".avulso-2026-12-03-staging-abc")
    sidecar = _ep(rel, ".avulso-2026-12-04-staging-def")

    assert orfao["sem_manifesto"] is True
    assert orfao["tem_recibos"] is True
    assert orfao["custos"]["real_usd"] == 0.03
    assert sidecar["sem_manifesto"] is True
    assert sidecar["tentativa_legada"] is True
    assert sidecar["custos"]["real_usd"] == 0.4
    assert sum(1 for e in rel["episodios"]
               if e["slug"].endswith("staging-def")) == 1


def test_truncamentos_taxa_de_correcao_e_tempos():
    rel = MODULO.gerar_relatorio(FIXTURE)
    aprovado = _ep(rel, "avulso-2026-12-01-aprovado")

    assert aprovado["truncamentos"] == 1
    assert aprovado["m4"] == {
        "chamadas": 2, "correcoes": 1, "taxa_correcao": 0.5,
        "truncamentos": 1, "fonte": "recibos",
    }
    assert aprovado["tempos"]["por_etapa"] == {
        "imagens": 12.0, "geracao": 30.0, "correcao": 20.0, "render": 42.5,
    }
    assert aprovado["tempos"]["por_provedor"] == {
        "runware": 12.0, "minimax": 50.0, "remotion_m4": 42.5,
    }
    resumo = rel["resumo"]
    assert resumo["truncamentos"] == 1
    assert resumo["m4"] == {"chamadas": 4, "correcoes": 1, "taxa_correcao": 0.25}


def test_recibos_sem_custo_nao_perdem_manifesto_nem_tentativas(tmp_path):
    out = tmp_path / "out"
    ep = out / "s01e01-fallback"
    ep.mkdir(parents=True)
    (ep / "manifesto.json").write_text(json.dumps({
        "renderer": "ffmpeg",
        "custo_runware": {"real_usd": 2.0},
        "custo_m4_usd": 1.0,
        "m4_usage": [{"etapa": "geracao", "elapsed_sec": 9.0,
                      "estimated_cost_usd": 1.0, "finish_reason": "stop"}],
    }), encoding="utf-8")
    recibos = [
        {"schema": 1, "id": "rw", "etapa": "imagens", "provedor": "runware",
         "duracao_s": 6.0, "custo_real_usd": None, "custo_estimado_usd": None,
         "custo_desconhecido": True, "status": "ok"},
        {"schema": 1, "id": "mm", "etapa": "geracao", "provedor": "minimax",
         "duracao_s": 5.0, "custo_real_usd": None, "custo_estimado_usd": None,
         "custo_desconhecido": True, "status": "falha"},
    ]
    (ep / "gastos.jsonl").write_text(
        "\n".join(json.dumps(r) for r in recibos) + "\n", encoding="utf-8")

    rel = MODULO.gerar_relatorio(out)
    episodio = _ep(rel, "s01e01-fallback")
    runware = episodio["custos"]["por_provedor"]["runware"]
    minimax = episodio["custos"]["por_provedor"]["minimax"]

    assert episodio["custos"]["real_usd"] == 2.0
    assert episodio["custos"]["estimado_usd"] == 1.0
    assert runware["fonte"] == "manifesto"
    assert runware["real_usd"] == 2.0
    assert runware["tentativas"] == 1
    assert minimax["fonte"] == "manifesto"
    assert minimax["estimado_usd"] == 1.0
    assert minimax["tentativas"] == 1


def _recibo_real(
    id_, etapa, *, tentativa=1, provedor="minimax", duracao_s=None,
    real_usd=None, estimado_usd=None, status="ok", finish_reason=None,
    motivo=None, episodio="s01e01-real",
):
    """Recibo no formato de `src/dramamuse/gastos.py` (9bb4c7c)."""
    return {
        "schema": 1,
        "id": id_,
        "ts": "2026-12-06T10:00:00Z",
        "episodio": episodio,
        "etapa": etapa,
        "tentativa": tentativa,
        "provedor": provedor,
        "modelo": "MiniMax-M4",
        "duracao_s": duracao_s,
        "unidades": {},
        "custo_real_usd": real_usd,
        "custo_estimado_usd": estimado_usd,
        "custo_desconhecido": real_usd is None and estimado_usd is None,
        "status": status,
        "finish_reason": finish_reason,
        "motivo": motivo,
    }


def _gravar_recibos(ep, recibos):
    (ep / "gastos.jsonl").write_text(
        "\n".join(json.dumps(r) for r in recibos) + "\n", encoding="utf-8")


def test_minimax_imagem_fora_do_m4_e_custo_m4_legado_preservado(tmp_path):
    ep = tmp_path / "out" / "s01e01-imagens"
    ep.mkdir(parents=True)
    (ep / "manifesto.json").write_text(json.dumps({
        "renderer": "ffmpeg",
        "custo_m4_usd": 1.0,
        "m4_usage": [
            {"etapa": "plano_visual", "elapsed_sec": 7.0,
             "estimated_cost_usd": 0.6, "finish_reason": "stop"},
            {"etapa": "plano_visual_correcao", "elapsed_sec": 3.0,
             "estimated_cost_usd": 0.4, "finish_reason": "stop"},
        ],
        "render_duracao_s": 5.0,
    }), encoding="utf-8")
    _gravar_recibos(ep, [
        _recibo_real("img1", "imagens", duracao_s=4.0, real_usd=0.2,
                     estimado_usd=0.2, status="truncado",
                     finish_reason="length", episodio="s01e01-imagens"),
        _recibo_real("img2", "imagens", duracao_s=2.0, real_usd=0.1,
                     estimado_usd=0.1, episodio="s01e01-imagens"),
    ])

    episodio = _ep(MODULO.gerar_relatorio(tmp_path / "out"), "s01e01-imagens")
    por_provedor = episodio["custos"]["por_provedor"]

    # Sem recibo de texto M4, o custo_m4_usd legado continua valendo.
    assert por_provedor["minimax"]["fonte"] == "manifesto"
    assert por_provedor["minimax"]["estimado_usd"] == 1.0
    assert por_provedor["minimax_imagem"]["fonte"] == "recibos"
    assert por_provedor["minimax_imagem"]["real_usd"] == 0.3
    assert por_provedor["minimax_imagem"]["tentativas"] == 2
    assert episodio["custos"]["estimado_usd"] == 1.3
    assert episodio["truncamentos"] == 0
    assert episodio["m4"] == {
        "chamadas": 2, "correcoes": 1, "taxa_correcao": 0.5,
        "truncamentos": 0, "fonte": "manifesto",
    }
    assert episodio["tempos"]["por_provedor"] == {
        "minimax_imagem": 6.0, "minimax": 10.0, "ffmpeg": 5.0,
    }


def test_recibos_reais_id_por_post_e_atualizacao_por_id(tmp_path):
    ep = tmp_path / "out" / "s01e01-real"
    ep.mkdir(parents=True)
    _gravar_recibos(ep, [
        # POST do plano: o parser atualiza o status reaproveitando o id.
        _recibo_real("p1", "plano_visual", duracao_s=10.0, estimado_usd=0.5),
        _recibo_real("p1", "plano_visual", duracao_s=10.0, estimado_usd=0.5,
                     status="falha", motivo="plano_invalido"),
        # Correcao do plano: tentativa 2 com outro id (outro POST).
        _recibo_real("p2", "plano_visual", tentativa=2, duracao_s=6.0,
                     estimado_usd=0.4),
        # Dois POSTs da mesma etapa/tentativa: cada um tem id proprio.
        _recibo_real("g1", "geracao", duracao_s=5.0, estimado_usd=0.3,
                     status="truncado", finish_reason="length",
                     motivo="truncado"),
        _recibo_real("g1b", "geracao", duracao_s=2.0, estimado_usd=0.1,
                     status="falha", motivo="tsx_invalido"),
        _recibo_real("g2", "correcao", tentativa=2, duracao_s=4.0,
                     estimado_usd=0.2),
    ])

    episodio = _ep(MODULO.gerar_relatorio(tmp_path / "out"), "s01e01-real")
    minimax = episodio["custos"]["por_provedor"]["minimax"]

    assert episodio["tentativas"] == 5
    assert minimax["tentativas"] == 5
    assert minimax["estimado_usd"] == 1.5
    assert episodio["m4"] == {
        "chamadas": 5, "correcoes": 2, "taxa_correcao": 0.4,
        "truncamentos": 1, "fonte": "recibos",
    }
    assert episodio["truncamentos"] == 1
    assert episodio["tempos"]["por_provedor"] == {"minimax": 27.0}
    assert episodio["tempos"]["por_etapa"] == {
        "plano_visual": 16.0, "geracao": 7.0, "correcao": 4.0,
    }


def test_prechecagem_comparada_com_ocupacao_palco_sem_ffmpeg():
    rel = MODULO.gerar_relatorio(FIXTURE)
    aprovado = _ep(rel, "avulso-2026-12-01-aprovado")
    reprovado = _ep(rel, "avulso-2026-12-02-reprovado")

    assert aprovado["prechecagem"]["mp4_ocupacao"] == 0.35
    assert aprovado["prechecagem"]["diferenca"] == -0.01
    assert aprovado["prechecagem"]["concordam"] is True
    assert reprovado["prechecagem"]["prechecagem_abaixo_limiar"] is True
    assert reprovado["prechecagem"]["mp4_abaixo_limiar"] is True
    assert rel["resumo"]["prechecagem"] == {
        "comparados": 2, "concordam": 2, "divergem": 0,
        "sem_mp4": 0, "sem_prechecagem": 4,
    }


def test_custo_por_aprovado_inclui_falhas_no_numerador():
    rel = MODULO.gerar_relatorio(FIXTURE)
    resumo = rel["resumo"]

    assert resumo["custo_real_usd"] == 6.48
    assert resumo["custo_estimado_usd"] == 7.88
    assert resumo["custo_por_aprovado"] == {
        "aprovados": 1,
        "real_usd": 6.48,
        "estimado_usd": 7.88,
        "numerador_inclui_falhas": True,
        "valores_desconhecidos_nao_somados": True,
    }
    assert resumo["custo_dos_aprovados_usd"] == {
        "real_usd": 0.05, "estimado_usd": 0.2,
    }


def test_erros_visiveis_e_sem_payload_bruto():
    rel = MODULO.gerar_relatorio(FIXTURE)
    texto = json.dumps(rel, ensure_ascii=False)
    desconhecido = _ep(rel, "avulso-2026-12-05-desconhecido")

    assert any(erro["arquivo"] == "gastos.jsonl" for erro in desconhecido["erros"])
    assert rel["resumo"]["total_erros"] >= 1
    assert "SEGREDO-QUE-NAO-PODE-VAZAR" not in texto
    assert "texto livre que nao deve aparecer" not in texto
    assert '"prompt"' not in texto


def test_sha_do_short_invalido_reprova_aprovacao(tmp_path):
    copia = tmp_path / "out"
    shutil.copytree(FIXTURE, copia)
    alvo = copia / "avulso-2026-12-01-aprovado"
    (alvo / "short.mp4").write_bytes(b"outros bytes")

    rel = MODULO.gerar_relatorio(copia)
    aprovado = _ep(rel, "avulso-2026-12-01-aprovado")

    assert aprovado["aprovado"] is False
    assert aprovado["aprovacao"]["status"] == "verificacao_invalida"
    assert aprovado["aprovacao"]["sha_declarado_valido"] is True
    assert aprovado["aprovacao"]["sha_confere"] is False
    assert rel["resumo"]["aprovados"] == 0
    assert rel["resumo"]["verificacao_invalida"] == 1


def test_filtro_de_datas_pelo_slug_avulso():
    rel = MODULO.gerar_relatorio(
        FIXTURE, desde=MODULO.date(2026, 12, 3), ate=MODULO.date(2026, 12, 4))
    slugs = sorted(e["slug"] for e in rel["episodios"])

    assert slugs == [
        ".avulso-2026-12-03-staging-abc",
        ".avulso-2026-12-04-staging-def",
    ]
    assert rel["filtro_datas"]["ignorados_fora_do_filtro"] == 4
    assert rel["resumo"]["aprovados"] == 0
    assert rel["resumo"]["custo_por_aprovado"]["real_usd"] is None
    assert rel["resumo"]["custo_real_usd"] == 0.43


def test_cli_json_no_stdout_e_saida_opcional(tmp_path, capsys):
    saida = tmp_path / "relatorio.json"
    codigo = MODULO.main([str(FIXTURE), "--saida", str(saida)])

    assert codigo == 0
    impresso = json.loads(capsys.readouterr().out)
    gravado = json.loads(saida.read_text(encoding="utf-8"))
    assert impresso["resumo"] == gravado["resumo"]
    assert impresso["episodios"] == gravado["episodios"]


def test_cli_out_inexistente_retorna_2(tmp_path, capsys):
    codigo = MODULO.main([str(tmp_path / "nao-existe")])

    assert codigo == 2
    assert "inexistente" in capsys.readouterr().err
