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


def _montar(tmp_path, status_12="proximo. Rascunho, não produzido.",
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
    assert classificar_status("proximo. Rascunho, não produzido.") == "proximo"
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
    # No main, proximo ainda ganha de nao-produzido. Nao afrouxar isso.
    assert classificar_status("proximo. Rascunho, não produzido.") == "proximo"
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


def test_dois_proximos_nao_iniciam_o_segundo(tmp_path):
    _montar(tmp_path, status_13="proximo. Rascunho.")
    assert escolher(ler_temporada(str(tmp_path))).id == "s01e12"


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
    monkeypatch.setenv("META_API_KEY", "fake")
    vistos = []

    def falso(base, model, chave, mensagens):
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
