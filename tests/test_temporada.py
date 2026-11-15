"""A S01 do segundo cerebro escolhe so o proximo e recusa lacuna ou pulo."""
import json

import pytest

from dramamuse import llm
from dramamuse.temporada import (
    CAMINHO_PADRAO,
    Recusa,
    avaliar_saida,
    escolher,
    classificar_status,
    ler_temporada,
    linha_diario,
    pode_gerar,
    preparar_geracao,
    relatorio,
)


def _arquivo(n, status, corpo=""):
    return (
        "---\ntipo: episodio\natualizado: 2026-10-02\n---\n"
        f"# S01E{n:02d}\n\nStatus: {status}\n\n{corpo}\n"
    )


def _montar(tmp_path, status_12="proximo. Rascunho.",
            status_13="nao-produzido. Sem roteiro. Sem artefato.",
            status_11="na fila. Rev3. Não está no ar.",
            corpo_11="Fecho: Don't come looking for me. If this recording asks you to open a gate, check which side you're standing on.",
            corpo_12="## Esboço\n\nGancho para o 13: o gravador liga sozinho e a frase corta no meio."):
    for n in range(1, 10):
        (tmp_path / f"s01e{n:02d}.md").write_text(
            _arquivo(n, "nao-produzido. Sem roteiro. Sem artefato.\n\nLacuna, não inventar."),
            encoding="utf-8")
    (tmp_path / "s01e10.md").write_text(
        _arquivo(10, "avaliação, não publicado.", "Corte em avaliação. Não publicar."),
        encoding="utf-8")
    (tmp_path / "s01e11.md").write_text(
        _arquivo(11, status_11, corpo_11), encoding="utf-8")
    (tmp_path / "s01e12.md").write_text(
        _arquivo(12, status_12, corpo_12), encoding="utf-8")
    for n in range(13, 31):
        st = status_13 if n == 13 else "nao-produzido. Sem roteiro. Sem artefato."
        (tmp_path / f"s01e{n:02d}.md").write_text(
            _arquivo(n, st, "Lacuna, não inventar."), encoding="utf-8")
    (tmp_path / "README.md").write_text("nao e episodio\n", encoding="utf-8")


def test_caminho_padrao_e_o_clone_da_vps():
    assert CAMINHO_PADRAO == (
        "/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01"
    )


def test_classifica_avaliacao_fila_proximo_e_feito():
    assert classificar_status("avaliação, não publicado.") == "em_andamento"
    assert classificar_status("na fila. Rev3. Não está no ar.") == "em_andamento"
    assert classificar_status("em andamento.") == "em_andamento"
    assert classificar_status("proximo. Rascunho, não produzido.") == "nao_produzido"
    assert classificar_status("Próximo. Rascunho.") == "proximo"
    assert classificar_status("nao-produzido. Sem roteiro.") == "nao_produzido"
    assert classificar_status("feito.") == "feito"


# Frases reais de s01e11.md e s01e12.md em 2026-10-04. O parser velho recusa.
_STATUS_E11_NO_AR = (
    "no ar. Rev3. Buffer enviou os três, sem erro. "
    "YouTube 2026-10-02 17:45 BRT, TikTok 2026-10-02 20:59 BRT, "
    "Instagram 2026-10-03 06:19 BRT."
)
_STATUS_E12_NO_AR = (
    "no ar. Buffer enviou os três, sem erro. "
    "YouTube 2026-10-03 18:30 BRT, TikTok 2026-10-03 21:01 BRT, "
    "Instagram 2026-10-04 08:02 BRT."
)


def test_frase_real_no_ar_e_terminal_e_nao_vira_proximo():
    """No ar ja foi publicado: nao gera, nao publica, nao e o proximo."""
    assert classificar_status(_STATUS_E11_NO_AR) == "no_ar"
    assert classificar_status(_STATUS_E12_NO_AR) == "no_ar"
    assert classificar_status("No ar.") == "no_ar"
    assert classificar_status("já está no ar desde ontem.") == "no_ar"
    # Negacao nao e a classe terminal. Espera continua em andamento.
    assert classificar_status("na fila. Rev3. Não está no ar.") == "em_andamento"
    with pytest.raises(Recusa, match="ilegivel"):
        classificar_status("Não está no ar.")
    assert classificar_status("proximo. Rascunho, não produzido.") == "nao_produzido"
    with pytest.raises(Recusa, match="ilegivel"):
        classificar_status("revisar depois")


def test_no_ar_nao_e_escolhido_e_conta_como_anterior_publicado(tmp_path):
    _montar(
        tmp_path,
        status_11=_STATUS_E11_NO_AR,
        status_12=_STATUS_E12_NO_AR,
        status_13="proximo. Rascunho.",
    )
    eps = ler_temporada(str(tmp_path))
    por = {e.id: e.classe for e in eps}
    assert por["s01e11"] == "no_ar"
    assert por["s01e12"] == "no_ar"
    escolhido = escolher(eps)
    assert escolhido.id == "s01e13"
    assert escolhido.id not in ("s01e11", "s01e12")
    for eid in ("s01e11", "s01e12"):
        ep = next(e for e in eps if e.id == eid)
        with pytest.raises(Recusa, match="no ar"):
            pode_gerar(ep)


def test_so_no_ar_nao_inventa_proximo(tmp_path):
    _montar(tmp_path, status_11=_STATUS_E11_NO_AR, status_12=_STATUS_E12_NO_AR)
    eps = ler_temporada(str(tmp_path))
    with pytest.raises(Recusa, match="nenhum arquivo com status proximo"):
        escolher(eps)


def test_seleciona_s01e12_e_le_o_mapa(tmp_path):
    _montar(tmp_path)
    eps = ler_temporada(str(tmp_path))
    por = {e.id: e.classe for e in eps}
    assert por["s01e01"] == "nao_produzido"
    assert por["s01e10"] == "em_andamento"
    assert por["s01e11"] == "em_andamento"
    assert por["s01e12"] == "proximo"
    assert por["s01e13"] == "nao_produzido"
    assert "feito" not in por.values()
    escolhido = escolher(eps)
    assert escolhido.id == "s01e12"
    assert escolhido.id != "s01e11"
    assert escolhido.id != "s01e10"


def test_recusa_se_e12_e_nao_produzido(tmp_path):
    _montar(tmp_path, status_12="nao-produzido. Sem roteiro. Sem artefato.")
    with pytest.raises(Recusa, match="nao-produzido"):
        escolher(ler_temporada(str(tmp_path)))


def test_recusa_pular_para_e13_enquanto_e12_nao_esta_feito(tmp_path):
    _montar(tmp_path,
            status_12="nao-produzido. Sem roteiro. Sem artefato.",
            status_13="proximo. Rascunho.")
    with pytest.raises(Recusa, match="s01e13"):
        escolhido = escolher(ler_temporada(str(tmp_path)))
        raise AssertionError(escolhido.id)


def test_dois_proximos_recusam_antes_de_filtrar_anteriores(tmp_path):
    _montar(tmp_path, status_13="proximo. Rascunho.")
    with pytest.raises(Recusa, match="mais de um.*proximo"):
        escolher(ler_temporada(str(tmp_path)))
    (tmp_path / "s01e11.md").unlink()
    with pytest.raises(Recusa, match="mais de um.*proximo"):
        escolher(ler_temporada(str(tmp_path)))


def test_pasta_ausente_falha_fechada(tmp_path):
    with pytest.raises(Recusa, match="nao inventa episodio"):
        ler_temporada(str(tmp_path / "nao-existe"))


def test_pode_gerar_recusa_e11_e_lacuna():
    from dramamuse.temporada import Episodio
    fila = Episodio(1, 11, "s01e11", "na fila", "em_andamento", "", "x")
    with pytest.raises(Recusa, match="nao publico outra copia"):
        pode_gerar(fila)
    lacuna = Episodio(1, 13, "s01e13", "nao-produzido", "nao_produzido", "", "x")
    with pytest.raises(Recusa, match="nao-produzido"):
        pode_gerar(lacuna)


def test_prompt_traz_continuidade_esboco_e_gancho(tmp_path):
    _montar(tmp_path)
    prep = preparar_geracao(str(tmp_path))
    assert prep.episodio.id == "s01e12"
    assert prep.anterior.id == "s01e11"
    assert prep.anterior.classe == "em_andamento"
    assert "Don't come looking for me" in prep.contexto
    assert "Esboço" in prep.contexto or "gravador liga sozinho" in prep.contexto
    assert "end-hook" in llm._prompt_usuario_en("s01e12", _ct(), prep.contexto)
    assert "Don't come looking for me" in llm._prompt_usuario_en(
        "s01e12", _ct(), prep.contexto)
    assert prep.recibo()["publicado"] is False
    assert prep.recibo()["id"] == "s01e12"


def _ct():
    from dramamuse.contrato import EN_FOLCLORE
    return EN_FOLCLORE


def test_gerar_roteiro_en_embute_o_esboco_sem_rede(monkeypatch, tmp_path):
    _montar(tmp_path)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(tmp_path))
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    vistos = []

    def falso(base, model, chave, mensagens, **k):
        vistos.append(mensagens[1]["content"])
        return "{}"

    monkeypatch.setattr(llm, "_chamar_llm", falso)
    monkeypatch.setattr(llm, "_normalizar", lambda dados, tema: dados or {"titulo": "t"})
    llm.gerar_roteiro("ignorado", dry_run=False)
    assert "gravador liga sozinho" in vistos[0]
    assert "Don't come looking for me" in vistos[0]
    assert "s01e11=em_andamento" in vistos[0]
    assert "s01e12=proximo" in vistos[0]
    assert "Keep the end-hook" in vistos[0]


def test_relatorio_e_saida_nao_publicam(tmp_path):
    _montar(tmp_path)
    rel = relatorio(str(tmp_path))
    assert rel["ok"] is True and rel["pode_gerar"] is True
    assert rel["id"] == "s01e12" and rel["publicou"] is False
    assert rel["gerou"] is False
    pasta = tmp_path / "out" / "s01e12-season-outline"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({
        "id": "s01e12", "publicado": False,
    }), encoding="utf-8")
    (pasta / "roteiro.json").write_text("{}", encoding="utf-8")
    from test_publicar import _pasta_verificada
    _pasta_verificada(pasta)
    saida = avaliar_saida(str(pasta), "s01e12")
    assert saida["terminou"] is True and saida["publicou"] is False
    assert saida["id_certo"] is True
    ruim = tmp_path / "vazio"
    ruim.mkdir()
    assert avaliar_saida(str(ruim), "s01e12")["terminou"] is False
    linha = linha_diario(rel)
    assert "s01e12" in linha and "publicou=nao" in linha


def test_relatorio_recusa_pulo(tmp_path):
    _montar(tmp_path,
            status_12="nao-produzido. Sem roteiro. Sem artefato.",
            status_13="proximo. Rascunho.")
    rel = relatorio(str(tmp_path))
    assert rel["pode_gerar"] is False
    assert rel["id"] is None
    assert "s01e13" in rel["erro"]


def test_retrato_fixo_no_ar_nao_seleciona_e11_nem_e12(tmp_path):
    """E11 e E12 no ar nao sao o proximo. Retrato fixo da S01 em 2026-10-04 (frases
    reais), sem ler o clone vivo do segundo cerebro: o cerebro muda todo dia."""
    _montar(tmp_path, status_11=_STATUS_E11_NO_AR, status_12=_STATUS_E12_NO_AR)
    eps = ler_temporada(str(tmp_path))
    classes = {e.id: e.classe for e in eps}
    assert classes["s01e10"] == "em_andamento"
    assert classes["s01e11"] == "no_ar"
    assert classes["s01e12"] == "no_ar"
    assert classes["s01e13"] == "nao_produzido"
    frases = {e.id: e.status_linha for e in eps}
    assert frases["s01e11"].startswith("no ar.")
    assert frases["s01e12"].startswith("no ar.")
    assert "Buffer enviou os três" in frases["s01e11"]
    assert "Buffer enviou os três" in frases["s01e12"]
    with pytest.raises(Recusa, match="nenhum arquivo com status proximo"):
        escolher(eps)


def test_lote_en_gera_um_so_e_ignora_a_fila(monkeypatch, tmp_path):
    _montar(tmp_path)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(tmp_path))
    from dramamuse import pipeline
    chamadas = []

    def falso(tema, out_dir, voz=None, bgm=None, dry_run=False,
              duracao_max_teste=None, reaproveitar=False, prep=None):
        chamadas.append(prep)
        return {"pasta": str(tmp_path / "out" / "ep")}

    monkeypatch.setattr(pipeline, "rodar_tema", falso)
    temas = tmp_path / "temas.txt"
    temas.write_text("um tema\noutro tema\n", encoding="utf-8")
    res = pipeline.rodar_lote(str(temas), str(tmp_path / "out"), dry_run=True, limite=5)
    assert len(res) == 1
    assert len(chamadas) == 1
    assert chamadas[0].episodio.id == "s01e12"


def test_lote_en_sem_pasta_nao_gera(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(tmp_path / "ausente"))
    from dramamuse.pipeline import rodar_lote
    temas = tmp_path / "temas.txt"
    temas.write_text("um\ndois\n", encoding="utf-8")
    with pytest.raises(Recusa, match="nao inventa episodio"):
        rodar_lote(str(temas), str(tmp_path / "out"), dry_run=True)
    assert not (tmp_path / "out").exists()


def test_script_de_check_nao_publica():
    import pathlib
    texto = pathlib.Path("scripts/checar_s01.py").read_text(encoding="utf-8")
    assert "--publicar" not in texto
    assert "publicar_episodio" not in texto
    job = pathlib.Path("scripts/job_s01_cerebro.sh").read_text(encoding="utf-8")
    assert "--publicar" not in job
    assert "s01e11" in job.lower()
    assert "nao publica" in job.lower()


@pytest.mark.parametrize("status,esperado", [
    ("proximo.", "proximo"),
    ("Próximo. Rascunho.", "proximo"),
    ("proximo, avaliação.", "em_andamento"),
    ("na fila, proximo.", "em_andamento"),
    ("proximo. Em andamento.", "em_andamento"),
    ("proximo; aguardando aprovação.", "em_andamento"),
    ("proximo. Em avaliação, não publicado.", "em_andamento"),
    ("nao-produzido.", "nao_produzido"),
    ("não produzido.", "nao_produzido"),
    ("proximo. Rascunho, não produzido.", "nao_produzido"),
    ("nao-produzido. Aguardando aprovação.", "em_andamento"),
    ("não produzido; aguardando julgamento e aprovação de Marcos.", "nao_produzido"),
    ("não produzido; aguardando julgamento e aprovação.", "nao_produzido"),
    ("Não produzido; aguardando julgamento e aprovação de Jarvis.", "nao_produzido"),
    ("feito.", "feito"),
    ("concluído.", "feito"),
    ("publicado.", "em_andamento"),
    ("No ar. Não é próximo.", "no_ar"),
    ("está no ar. Próximo episódio amanhã.", "no_ar"),
])
def test_classificar_status_declaracoes_restritas(status, esperado):
    assert classificar_status(status) == esperado


@pytest.mark.parametrize("status", [
    "nao-produzido. Nao e proximo; aguardando aprovacao.",
    "Não é próximo.",
    "Não será o próximo.",
    "próximo não autorizado",
    "próximo; aguardando julgamento e aprovação de Marcos.",
    "feito. aguardando julgamento e aprovação.",
    "aguardando julgamento e aprovação de Marcos.",
    "não produzido; aguardando julgamento e aprovação para gerar.",
    "aguardando aprovação para o próximo",
    "o próximo episódio precisa de aprovação",
    "rascunho. proximo.",
    "nao feito.",
    "não concluído.",
    "não publicado.",
    "não está no ar.",
    "não está no ar mas já está no ar",
    "não continua no ar.",
    "não segue no ar.",
    "não é verdade que está no ar.",
    "no ar não confirmado.",
    "feito. proximo.",
    "feito. nao-produzido.",
    "proximo. Não autorizado.",
    "proximo. Sem aprovação.",
    "proximo. Não gerar de novo.",
    "Próximo; nao gerar de novo; Rascunho.",
    "na fila. proximo. Não gerar de novo.",
    "proximo⛔",
    "❌ feito",
])
def test_classificar_status_recusa_negacao_mencao_e_conflito(status):
    with pytest.raises(Recusa, match="ilegivel"):
        classificar_status(status)


def test_nota_de_julgamento_no_futuro_nao_trava_o_proximo(tmp_path):
    (tmp_path / "s01e20.md").write_text(_arquivo(20, "no ar."), encoding="utf-8")
    (tmp_path / "s01e21.md").write_text(_arquivo(21, "proximo"), encoding="utf-8")
    (tmp_path / "s01e31.md").write_text(
        _arquivo(31, "não produzido; aguardando julgamento e aprovação de Marcos."),
        encoding="utf-8",
    )
    rel = relatorio(str(tmp_path))
    assert rel["ok"] is True
    assert rel["id"] == "s01e21"
    assert rel["pode_gerar"] is True
    assert rel["erro"] is None


@pytest.mark.parametrize("status,esperado", [
    ("feito. Não gerar de novo.", "feito"),
    ("em andamento. Na fila. Nao gerar de novo.", "em_andamento"),
    ("nao-produzido. Não gerar de novo.", "nao_produzido"),
    ("no ar. Não gerar de novo.", "no_ar"),
])
def test_classificar_status_preserva_nao_gerar_de_novo_nos_nao_geraveis(status, esperado):
    assert classificar_status(status) == esperado


@pytest.mark.parametrize("status", [
    "proximo.\nStatus: nao-produzido.",
    "proximo.\nStatus: proximo.",
    "proximo.\nStatus:",
    "",
])
def test_ler_temporada_exige_uma_unica_declaracao_status(tmp_path, status):
    (tmp_path / "s01e13.md").write_text(_arquivo(13, status), encoding="utf-8")
    with pytest.raises(Recusa, match="Status|ilegivel"):
        ler_temporada(str(tmp_path))


@pytest.mark.parametrize("anterior", ["feito.", "em andamento.", "no ar."])
def test_anterior_afirmativo_continua_permitido(tmp_path, anterior):
    (tmp_path / "s01e12.md").write_text(_arquivo(12, anterior), encoding="utf-8")
    (tmp_path / "s01e13.md").write_text(_arquivo(13, "proximo."), encoding="utf-8")
    rel = relatorio(str(tmp_path))
    assert rel["ok"] is True
    assert rel["id"] == "s01e13"
    assert rel["anterior"] == "s01e12"


@pytest.mark.parametrize("anterior", [
    None, "nao-produzido.", "proximo.", "nao feito.", "❌ feito",
])
def test_anterior_ausente_negado_ou_nao_pronto_recusa(tmp_path, anterior):
    if anterior is not None:
        (tmp_path / "s01e12.md").write_text(_arquivo(12, anterior), encoding="utf-8")
    (tmp_path / "s01e13.md").write_text(_arquivo(13, "proximo."), encoding="utf-8")
    rel = relatorio(str(tmp_path))
    assert rel["ok"] is False
    assert rel["pode_gerar"] is False
    assert rel["id"] is None


@pytest.mark.parametrize("status,positivo", [
    ("nao-produzido. Nao e proximo; aguardando aprovacao.", False),
    ("Não é próximo.", False),
    ("Não será o próximo.", False),
    ("próximo não autorizado", False),
    ("aguardando aprovação para o próximo", False),
    ("proximo, avaliação.", False),
    ("na fila, proximo.", False),
    ("proximo. Em andamento.", False),
    ("proximo; aguardando aprovação.", False),
    ("nao-produzido.", False),
    ("proximo. Rascunho, não produzido.", False),
    ("no ar. Próximo episódio amanhã.", False),
    ("proximo.\nStatus: nao-produzido.", False),
    ("proximo⛔", False),
    ("proximo. Não gerar de novo.", False),
    ("proximo. Rascunho.", True),
])
def test_checar_s01_cli_literal_sem_geracao(tmp_path, status, positivo):
    import os
    from pathlib import Path
    import subprocess
    import sys

    (tmp_path / "s01e11.md").write_text(_arquivo(11, _STATUS_E11_NO_AR), encoding="utf-8")
    (tmp_path / "s01e12.md").write_text(_arquivo(12, _STATUS_E12_NO_AR), encoding="utf-8")
    (tmp_path / "s01e13.md").write_text(_arquivo(13, status), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    repo = Path(__file__).resolve().parents[1]
    run = subprocess.run(
        [sys.executable, str(repo / "scripts/checar_s01.py"), "--pasta", str(tmp_path)],
        cwd=repo, env={"PATH": os.defpath, "PYTHONPATH": str(repo / "src")},
        capture_output=True, text=True, timeout=10,
    )
    assert run.stderr == ""
    assert run.returncode == (0 if positivo else 1)
    rel = json.loads(run.stdout)
    assert {k: rel[k] for k in ("ok", "pode_gerar", "id", "gerou", "publicou", "terminou")} == {
        "ok": positivo, "pode_gerar": positivo, "id": "s01e13" if positivo else None,
        "gerou": False, "publicou": False, "terminou": False,
    }
    if positivo:
        assert rel["anterior"] == "s01e12"
        assert rel["mapa"] == [
            {"id": "s01e11", "classe": "no_ar"},
            {"id": "s01e12", "classe": "no_ar"},
            {"id": "s01e13", "classe": "proximo"},
        ]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


# Frase real de s01e13.md em 2026-10-08 (agendado no Buffer para as 18:00 BRT).
_STATUS_E13_AGENDADO = (
    'agendado. Gerado e verificado em 2026-10-06 20:41 BRT (job 20:30); '
    '"pode ir para o ar" do Jarvis em 2026-10-08 12:55 BRT; agendado no Buffer '
    'para 2026-10-08 18:00 BRT nas 3 redes (ver Agendamento).'
)


def test_agendado_e_estado_valido_de_nao_gerar():
    assert classificar_status(_STATUS_E13_AGENDADO) == "agendado"
    assert classificar_status("Agendado.") == "agendado"
    assert classificar_status("agendado para 2026-10-09 18:00 BRT.") == "agendado"
    assert classificar_status("já agendado no Buffer.") == "agendado"
    for ambiguo in ("não agendado.", "agendar depois", "agendadoX."):
        with pytest.raises(Recusa, match="ilegivel"):
            classificar_status(ambiguo)


def test_agendado_nao_e_escolhido_e_conta_como_anterior(tmp_path):
    _montar(tmp_path, status_11=_STATUS_E11_NO_AR, status_12=_STATUS_E12_NO_AR,
            status_13=_STATUS_E13_AGENDADO)
    (tmp_path / "s01e14.md").write_text("# s01e14\n\nStatus: proximo. Rascunho.\n", encoding="utf-8")
    eps = ler_temporada(str(tmp_path))
    por = {e.id: e.classe for e in eps}
    assert por["s01e13"] == "agendado"
    assert escolher(eps).id == "s01e14"
    with pytest.raises(Recusa, match="agendado"):
        pode_gerar(next(e for e in eps if e.id == "s01e13"))


def test_temporada_real_de_hoje_no_ar_agendado_sem_proximo_recusa_limpa(tmp_path):
    """E11/E12 no ar, E13 agendado, resto nao-produzido: le tudo e so diz que nao ha proximo."""
    _montar(tmp_path, status_11=_STATUS_E11_NO_AR, status_12=_STATUS_E12_NO_AR,
            status_13=_STATUS_E13_AGENDADO)
    eps = ler_temporada(str(tmp_path))
    assert {e.id: e.classe for e in eps}["s01e13"] == "agendado"
    with pytest.raises(Recusa, match="nenhum arquivo com status proximo"):
        escolher(eps)


def _escreve_episodio(pasta, nome, status):
    (pasta / nome).write_text(
        f"---\ntipo: episodio\natualizado: 2026-10-12\n---\n# {nome[:-3]}\n\n"
        f"Status: {status}\n\nEsboço sintético de teste, sem história real.\n",
        encoding="utf-8")


def _escreve_sem_status(pasta, nome):
    (pasta / nome).write_text(
        f"---\ntipo: episodio\n---\n# {nome[:-3]}\n\nSem linha de Status.\n",
        encoding="utf-8")


def _estado_real_de_hoje(tmp_path):
    """Retrato do cérebro desde 2026-10-09: e11/e12 no ar, e13 agendado, resto nao-produzido."""
    _montar(tmp_path, status_11=_STATUS_E11_NO_AR, status_12=_STATUS_E12_NO_AR,
            status_13=_STATUS_E13_AGENDADO)


def _repo():
    from pathlib import Path
    return Path(__file__).resolve().parents[1]


def _rodar_check(repo, *args, env_extra=None):
    import os
    import subprocess
    import sys

    env = {"PATH": os.defpath, "PYTHONPATH": str(repo / "src")}
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(repo / "scripts/checar_s01.py"), *args],
        cwd=repo, env=env, capture_output=True, text=True, timeout=30,
    )


def test_verificacao_aceita_sem_proximo_como_estado_legitimo(tmp_path):
    """Cerebro legivel sem nenhum proximo: ok, estado sem_proximo, fixture aprovada."""
    _estado_real_de_hoje(tmp_path)
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path))
    assert run.returncode == 0, run.stdout
    rel = json.loads(run.stdout)
    assert rel["ok"] is True
    assert rel["pode_gerar"] is False
    assert rel["estado"] == "sem_proximo"
    assert rel["fonte"] == "cerebro"
    assert rel["erro"] is None
    assert rel["id"] is None and "anterior" not in rel
    assert [item["id"] for item in rel["mapa"]] == [f"s01e{n:02d}" for n in range(1, 31)]
    classes = {item["id"]: item["classe"] for item in rel["mapa"]}
    assert classes["s01e10"] == "em_andamento"
    assert classes["s01e11"] == "no_ar" and classes["s01e12"] == "no_ar"
    assert classes["s01e13"] == "agendado"
    assert classes["s01e14"] == "nao_produzido" and classes["s01e30"] == "nao_produzido"
    assert rel["fixture"]["ok"] is True and rel["fixture"]["pode_gerar"] is True
    assert rel["fixture"]["id"] == "s01e02"
    assert rel["fixture"]["pasta"].endswith("tests/fixtures/s01-teste")


def test_verificacao_sem_pasta_cai_na_fixture(tmp_path):
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path / "ausente"))
    assert run.returncode == 0, run.stdout
    rel = json.loads(run.stdout)
    assert rel["ok"] is True and rel["pode_gerar"] is True
    assert rel["fonte"] == "fixture"
    assert rel["id"] == "s01e02" and rel["anterior"] == "s01e01"
    assert rel["mapa"] == [
        {"id": "s01e01", "classe": "feito"},
        {"id": "s01e02", "classe": "proximo"},
    ]
    assert rel["pasta"].endswith("tests/fixtures/s01-teste")
    assert rel["publicou"] is False and rel["gerou"] is False


def test_verificacao_pasta_sem_snneNN_cai_na_fixture(tmp_path):
    (tmp_path / "README.md").write_text("não é episódio\n", encoding="utf-8")
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path))
    assert run.returncode == 0, run.stdout
    rel = json.loads(run.stdout)
    assert rel["fonte"] == "fixture" and rel["ok"] is True
    assert rel["id"] == "s01e02"


def test_verificacao_com_proximo_valido_e_o_de_sempre_mais_fonte(tmp_path):
    _montar(tmp_path)
    sem = json.loads(_rodar_check(_repo(), "--pasta", str(tmp_path)).stdout)
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path))
    assert run.returncode == 0, run.stdout
    rel = json.loads(run.stdout)
    assert rel["fonte"] == "cerebro"
    assert "estado" not in rel and "fixture" not in rel
    assert {k: v for k, v in rel.items() if k != "fonte"} == sem


_CASOS_DEFEITO = [
    ("status ilegivel", {"s01e11.md": "feito.", "s01e12.md": "revisar depois"},
     "ilegivel"),
    ("dois proximos", {"s01e11.md": "feito.", "s01e12.md": "proximo. Rascunho.",
                       "s01e13.md": "proximo. Rascunho."}, "mais de um"),
    ("pulo apos nao-produzido", {"s01e11.md": "feito.",
                                 "s01e12.md": "nao-produzido. Sem roteiro.",
                                 "s01e13.md": "proximo. Rascunho."}, "Recuso pular"),
    ("numero repetido", {"s01e11.md": "feito.", "s01e12.md": "proximo. Rascunho.",
                         "s01e13.md": "nao-produzido.", "s1e13.md": "nao-produzido."},
     "repetido"),
]


@pytest.mark.parametrize("caso,arquivos,trecho", _CASOS_DEFEITO,
                         ids=[c[0] for c in _CASOS_DEFEITO])
def test_verificacao_nao_esconde_defeito_real(tmp_path, caso, arquivos, trecho):
    for nome, status in arquivos.items():
        _escreve_episodio(tmp_path, nome, status)
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path))
    assert run.returncode == 1, run.stdout
    rel = json.loads(run.stdout)
    assert rel["ok"] is False and rel["pode_gerar"] is False
    assert rel["fonte"] == "cerebro"
    assert "estado" not in rel and "fixture" not in rel
    assert trecho in rel["erro"]


def test_verificacao_defeito_sem_linha_status(tmp_path):
    _escreve_episodio(tmp_path, "s01e11.md", "feito.")
    _escreve_sem_status(tmp_path, "s01e12.md")
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path))
    assert run.returncode == 1, run.stdout
    rel = json.loads(run.stdout)
    assert rel["ok"] is False
    assert "Status" in rel["erro"]


def test_sem_verificacao_sem_proximo_continua_falhando(tmp_path):
    _estado_real_de_hoje(tmp_path)
    run = _rodar_check(_repo(), "--pasta", str(tmp_path))
    assert run.returncode == 1
    rel = json.loads(run.stdout)
    assert rel["ok"] is False and rel["pode_gerar"] is False
    assert "nenhum arquivo com status proximo" in rel["erro"]
    assert not ({"fonte", "estado", "fixture"} & set(rel))


def test_verificacao_fixture_trocavel_por_env(tmp_path):
    alt = tmp_path / "fixture-alt"
    alt.mkdir()
    _escreve_episodio(alt, "s01e01.md", "feito.")
    _escreve_episodio(alt, "s01e02.md", "feito.")
    _escreve_episodio(alt, "s01e03.md", "proximo. Rascunho.")
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path / "ausente"),
                       env_extra={"DRAMAMUSE_S01_FIXTURE": str(alt)})
    assert run.returncode == 0, run.stdout
    rel = json.loads(run.stdout)
    assert rel["fonte"] == "fixture" and rel["id"] == "s01e03"
    assert rel["pasta"] == str(alt)


def test_verificacao_ok_exige_fixture_aprovada(tmp_path):
    ruim = tmp_path / "fixture-ruim"
    ruim.mkdir()
    _escreve_episodio(ruim, "s01e01.md", "proximo. Rascunho.")
    _estado_real_de_hoje(tmp_path)
    run = _rodar_check(_repo(), "--verificacao", "--pasta", str(tmp_path),
                       env_extra={"DRAMAMUSE_S01_FIXTURE": str(ruim)})
    assert run.returncode == 1, run.stdout
    rel = json.loads(run.stdout)
    assert rel["ok"] is False
    assert rel["estado"] == "sem_proximo"
    assert rel["fixture"]["pode_gerar"] is False
    assert "fixture" in rel["erro"]


def test_verificacao_e_incompativel_com_gerar(tmp_path):
    run = _rodar_check(_repo(), "--verificacao", "--gerar", "--pasta", str(tmp_path))
    assert run.returncode == 2
    assert "--verificacao" in run.stderr and "--gerar" in run.stderr


# --- contexto: biblia, plano do episodio e resumo do que ja saiu -------------------

def _temporada_com_contexto(pasta):
    (pasta / "README.md").write_text(
        "# Biblia de teste\n\nBIBLE-MARKER: o coletor e as fitas da estrada.\n",
        encoding="utf-8")
    (pasta / "s01e10.md").write_text(_arquivo(10, "avaliação, não publicado."),
                                     encoding="utf-8")
    (pasta / "s01e11.md").write_text(
        "---\ntipo: episodio\n---\n# S01E11 — Don't Open the Corral Gate\n\n"
        "Status: no ar. Rev3.\n\n"
        "Criatura no arquivo: lobisomem. Local: Vale do Jequitinhonha, Minas Gerais.\n",
        encoding="utf-8")
    (pasta / "s01e12.md").write_text(
        "---\ntipo: episodio\n---\n# S01E12 — The Forest Took It Back\n\n"
        "Status: no ar.\n\n"
        "Gancho para o 13, sem entregar quem fala nem qual criatura: o gravador "
        "liga sozinho numa fita.\n\n"
        "Criatura: curupira. Local: perto de Santarém, Pará, cabine na BR-163.\n",
        encoding="utf-8")
    narracao = "Never take a tape from a dying woman. Come back tomorrow."
    (pasta / "s01e13.md").write_text(
        "---\ntipo: episodio\n---\n"
        "# S01E13 — Who Inherits the Whistle / Quem herda o assobio\n\n"
        "Status: agendado.\n\nE13-BODY-MARKER.\n\n"
        "## Roteiro EN — teste\n\n"
        "### Cena 1\n\n| Never take a tape from a dying woman. | PT |\n\n"
        "### Cena 2\n\n| Come back tomorrow. | PT |\n\n"
        "## Estado estruturado EN\n\n```json\n"
        + json.dumps({"creature": "matinta_perera",
                      "location": "Soure, Marajo Island, Para",
                      "narration": narracao})
        + "\n```\n",
        encoding="utf-8")
    (pasta / "s01e14.md").write_text(
        "---\ntipo: episodio\n---\n# S01E14\n\nStatus: proximo. Rascunho.\n\n"
        "DRAFT-OUTLINE-MARKER: continua do fim do E13.\n", encoding="utf-8")


def test_contexto_traz_biblia_plano_e_o_que_ja_saiu(monkeypatch, tmp_path):
    pasta = tmp_path / "s01"
    pasta.mkdir()
    _temporada_com_contexto(pasta)
    plano = tmp_path / "S01-teste.json"
    plano.write_text(json.dumps({
        "id": "S01",
        "episodios": [{
            "n": 14, "id": "S01E14", "criatura": "saci",
            "estrutura": "radio_transcript",
            "local": "Serra da Canastra, Minas Gerais (cheese farm)",
            "premissa": "A farm's walkie-talkie log during a power cut.",
            "continuidade": "objeto:gravador", "status": "pendente",
        }],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_PLANO_TEMPORADA", str(plano))
    prep = preparar_geracao(str(pasta))
    ctx = prep.contexto
    assert prep.episodio.id == "s01e14" and prep.anterior.id == "s01e13"
    assert "SEASON BIBLE" in ctx and "BIBLE-MARKER" in ctx
    assert "EPISODE PLAN" in ctx
    assert '"criatura": "saci"' in ctx and '"status": "pendente"' in ctx
    assert "AIRED SO FAR" in ctx
    assert ("- s01e11 (no_ar): Don't Open the Corral Gate — creature: lobisomem; "
            "place: Vale do Jequitinhonha, Minas Gerais") in ctx
    assert ("- s01e12 (no_ar): The Forest Took It Back — creature: curupira; "
            "place: perto de Santarém, Pará, cabine na BR-163") in ctx
    assert ("- s01e13 (agendado): Who Inherits the Whistle — creature: matinta_perera; "
            "place: Soure, Marajo Island, Para") in ctx
    assert ("approved script (hook and ending): Never take a tape from a dying woman. "
            "Come back tomorrow.") in ctx
    assert "- s01e10 (em_andamento): do not repeat" in ctx
    assert "CONTINUITY FACTS" in ctx and "E13-BODY-MARKER" in ctx
    assert "DRAFT OUTLINE" in ctx and "DRAFT-OUTLINE-MARKER" in ctx


def test_contexto_avisa_biblia_e_plano_ausentes_sem_falhar(monkeypatch, tmp_path):
    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "s01e13.md").write_text(
        "---\ntipo: episodio\n---\n# S01E13\n\nStatus: agendado.\n\nx\n",
        encoding="utf-8")
    (pasta / "s01e14.md").write_text(
        "---\ntipo: episodio\n---\n# S01E14\n\nStatus: proximo. Rascunho.\n\ny\n",
        encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_PLANO_TEMPORADA", str(tmp_path / "sem-plano.json"))
    prep = preparar_geracao(str(pasta))
    assert "SEASON BIBLE: unavailable" in prep.contexto
    assert "EPISODE PLAN: unavailable" in prep.contexto
    assert str(tmp_path / "sem-plano.json") in prep.contexto


def test_resumo_do_episodio_respeita_o_teto(tmp_path):
    from dramamuse import temporada
    pasta = tmp_path / "s01"
    pasta.mkdir()
    falas = [" ".join(["word"] * 40) for _ in range(7)]
    corpo = "\n".join(
        f"### Cena {i}\n\n| {fala} | pt |\n" for i, fala in enumerate(falas, 1))
    (pasta / "s01e13.md").write_text(
        "---\ntipo: episodio\n---\n# S01E13 — A Long One\n\nStatus: agendado.\n\n"
        "## Roteiro EN — teste\n\n" + corpo + "\n", encoding="utf-8")
    ep = next(e for e in temporada.ler_temporada(str(pasta)) if e.id == "s01e13")
    resumo = temporada._resumo_episodio(ep)
    assert resumo.startswith("- s01e13 (agendado): A Long One")
    assert len(resumo) <= temporada.TETO_RESUMO_EPISODIO == 1500
    assert " [...] " in resumo

# --- paleta visual fixa da temporada (OIT-80) --------------------------------

def test_extrair_paleta_le_a_biblia_depois_o_canon_e_cai_no_padrao():
    from dramamuse import temporada

    assert temporada.extrair_paleta("") == temporada.PALETA_TEMPORADA_PADRAO
    assert temporada.extrair_paleta("# Biblia\n- Paleta fixa: amber (#D9822B), slate\n") == (
        "amber (#D9822B), slate")
    assert temporada.extrair_paleta(
        "# Biblia sem paleta\n", "**Visual palette:** amber, slate, grain") == (
            "amber, slate, grain")
    assert temporada.extrair_paleta(
        "Paleta fixa: `amber (#D9822B)`\n", "Visual palette: outra") == "amber (#D9822B)"


def test_extrair_paleta_ignora_prosa_que_so_cita_paleta():
    from dramamuse import temporada

    texto = "A mesma paleta aparece em todas as cenas, sem virar linha."
    assert temporada.extrair_paleta(texto) == temporada.PALETA_TEMPORADA_PADRAO


def test_contexto_traz_a_paleta_da_pasta_antes_do_canon(tmp_path):
    from dramamuse import temporada

    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "README.md").write_text(
        "# Biblia\n- uma fita, uma lenda\n"
        "- Paleta fixa: amber (#D9822B), slate (#1A2228), crimson (#B8292F)\n",
        encoding="utf-8")
    (pasta / "canon.md").write_text(
        "# Canone\n\nGancho final do E11:\n\n> Something was whistling.\n",
        encoding="utf-8")
    (pasta / "s01e11.md").write_text("Status: feito\n\n# S01E11\n", encoding="utf-8")
    (pasta / "s01e12.md").write_text("Status: proximo\n\n# S01E12\n", encoding="utf-8")

    eps = temporada.ler_temporada(str(pasta))
    texto = temporada.contexto(eps, temporada.escolher(eps))

    assert "SEASON VISUAL PALETTE" in texto
    assert "amber (#D9822B), slate (#1A2228), crimson (#B8292F)" in texto
    assert texto.index("SEASON VISUAL PALETTE") < texto.index("CHARACTERS AND ARCS")
    assert texto.rstrip().endswith("Something was whistling.")


def test_contexto_sem_linha_de_paleta_usa_a_padrao(tmp_path):
    from dramamuse import temporada

    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "README.md").write_text("# Biblia\n", encoding="utf-8")
    (pasta / "s01e11.md").write_text("Status: feito\n\n# S01E11\n", encoding="utf-8")
    (pasta / "s01e12.md").write_text("Status: proximo\n\n# S01E12\n", encoding="utf-8")

    eps = temporada.ler_temporada(str(pasta))
    texto = temporada.contexto(eps, temporada.escolher(eps))

    assert temporada.PALETA_TEMPORADA_PADRAO in texto


def test_aplicar_paleta_prompt_anexa_uma_vez_e_aceita_paleta_custom():
    from dramamuse import imagens, temporada

    prompt = "wide shot of a night cab"
    com_paleta = imagens.aplicar_paleta_prompt(prompt)
    assert com_paleta == f"{prompt}. {temporada.PALETA_TEMPORADA_PADRAO}"
    assert imagens.aplicar_paleta_prompt(com_paleta) == com_paleta

    assert imagens.aplicar_paleta_prompt(
        "close of a cassette", "amber (#D9822B), grain") == (
            "close of a cassette. amber (#D9822B), grain")
    assert imagens.aplicar_paleta_prompt("") == ""
    assert imagens.aplicar_paleta_prompt("ja tem #D9822B no texto") == "ja tem #D9822B no texto"


def test_prompt_com_paleta_so_muda_o_en_folclore():
    from dramamuse import imagens, temporada

    assert imagens.prompt_com_paleta("wide shot", "pt_40s") == "wide shot"
    assert imagens.prompt_com_paleta("wide shot", "en_folclore") == (
        f"wide shot. {temporada.PALETA_TEMPORADA_PADRAO}")
