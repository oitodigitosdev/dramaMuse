"""Pendentes: no maximo um avulso aprovado por turno, sem rede — offline.

O Buffer e o Cloudinary sao os falsos de `test_auto_agendar`/`test_publicar`
(`_graphql` e `_host_verified` trocados) e o `--verificar` e stubado como la:
as pastas falsas nao tem midia real. O que se mede aqui e a escolha dos
candidatos, a reverificacao e o limite de um agendamento por turno.
"""
import hashlib
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from dramamuse import artifacts, auto_agendar, aviso, pendentes, publicar
from test_auto_agendar import BufferAgenda, episodio_avulso
from test_wrapper_2030 import _journal_publicado

FUSO = publicar.FUSO_PADRAO
DIA = date(2026, 12, 4)
AGORA = datetime(2026, 12, 4, 10, 0, tzinfo=FUSO)
HOJE = "2026-12-04T21:00:00-03:00"
NOME = "avulso-2026-12-03-noite"


@pytest.fixture(autouse=True)
def ambiente(monkeypatch, tmp_path):
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(tmp_path / "aviso-desativado.sh"))
    monkeypatch.delenv(aviso.VARIAVEL, raising=False)
    monkeypatch.delenv(aviso.VARIAVEL_CANAL, raising=False)
    monkeypatch.delenv(auto_agendar.VARIAVEL, raising=False)
    monkeypatch.delenv(auto_agendar.VARIAVEL_SLOTS, raising=False)
    monkeypatch.delenv(pendentes.VARIAVEL_DIAS, raising=False)
    monkeypatch.delenv(pendentes.VARIAVEL_MAX_VERIFICAR, raising=False)
    monkeypatch.delenv(pendentes.VARIAVEL_DRY, raising=False)
    monkeypatch.setenv(auto_agendar.VARIAVEL, "1")
    # Caminho historico: publicar direto; a espera remotion tem testes proprios.
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")


@pytest.fixture
def buffer(monkeypatch):
    """Buffer e host falsos, com os IDs exatos do perfil en_folclore."""
    falso = BufferAgenda()
    # Relogio do envio fixo: HOJE (dez/2026) precisa continuar no futuro.
    monkeypatch.setattr(publicar, "_agora", lambda: AGORA)
    monkeypatch.setattr(publicar, "_graphql", falso.graphql)
    monkeypatch.setattr(publicar, "_host_verified",
                        lambda path, sha: publicar.HostedMedia(
                            sha, "version-1", falso.subir(path)))
    for chave, valor in {"DRAMAMUSE_PERFIL": "en_folclore", "BUFFER_API_KEY": "fake",
                         "BUFFER_CHANNEL_YOUTUBE": "yt1",
                         "BUFFER_CHANNEL_INSTAGRAM": "ig1",
                         "BUFFER_CHANNEL_TIKTOK": "tt1"}.items():
        monkeypatch.setenv(chave, valor)
    monkeypatch.delenv("BUFFER_ORG", raising=False)
    return falso


@pytest.fixture
def verificadores(monkeypatch):
    """Registra as duas verificacoes: a do pendentes e a de dentro do agendar."""
    no_pendentes, no_agendar = [], []

    def pendente(pasta):
        no_pendentes.append(Path(pasta).name)
        return {"ok": True, "motivos": []}

    def agenda(pasta):
        no_agendar.append(Path(pasta).name)
        return {"ok": True, "motivos": []}

    monkeypatch.setattr(pendentes, "_verificar_episodio", pendente)
    monkeypatch.setattr(auto_agendar, "_verificar_episodio", agenda)
    return no_pendentes, no_agendar


def _aprovar(pasta: Path) -> dict:
    """Simula o verificador corrigido: recibo aprovado novo para os bytes atuais."""
    artifacts.record_render_rights(pasta, None)
    attempt = artifacts.invalidate(pasta, "in_progress")
    identity = artifacts.snapshot(pasta)[1]
    artifacts.atomic_json(pasta / "verificacao.json", {
        **identity, "schema": 2, "attempt": attempt, "policy": artifacts.POLICY,
        "state": "approved", "ok": True, "perfil": "en_folclore",
        "short_sha256": hashlib.sha256((pasta / "short.mp4").read_bytes()).hexdigest(),
        "checagens": []})
    return {"ok": True, "motivos": []}


def _processar(out: Path, **kwargs):
    return pendentes.processar(str(out), hoje=DIA, agora=AGORA, **kwargs)


# --- candidatos ---------------------------------------------------------------

def test_candidatos_exigem_short_sem_journal_e_dentro_da_janela(tmp_path):
    out = tmp_path / "out"
    episodio_avulso(out, NOME)
    episodio_avulso(out, "avulso-2026-12-02-manha")
    episodio_avulso(out, "avulso-2026-11-27-noite")  # 7 dias: ainda conta
    episodio_avulso(out, "avulso-2026-11-26-noite")  # 8 dias: fora
    (out / "avulso-2026-12-01-noite").mkdir()  # sem short.mp4: nao e candidato
    (out / ".staging").mkdir()
    (out / "sem-nome-avulso").mkdir()
    (out / "sem-nome-avulso" / "short.mp4").write_bytes(b"video")

    nomes = [pasta.name for pasta in pendentes.candidatos(out, hoje=DIA)]

    assert nomes == [NOME, "avulso-2026-12-02-manha", "avulso-2026-11-27-noite"]


def test_candidatos_ordenam_noite_antes_da_manha_no_mesmo_dia(tmp_path):
    out = tmp_path / "out"
    for nome in ("avulso-2026-12-03-manha", "avulso-2026-12-02-noite",
                 "avulso-2026-12-03-noite"):
        episodio_avulso(out, nome)

    assert [p.name for p in pendentes.candidatos(out, hoje=DIA)] == [
        "avulso-2026-12-03-noite", "avulso-2026-12-03-manha",
        "avulso-2026-12-02-noite"]


def test_exceto_congelado_e_fora_da_janela_nao_entram(tmp_path, monkeypatch):
    out = tmp_path / "out"
    episodio_avulso(out, NOME)
    episodio_avulso(out, "avulso-2026-11-30-noite")  # 4 dias

    assert [p.name for p in pendentes.candidatos(out, exceto=NOME, hoje=DIA)] == [
        "avulso-2026-11-30-noite"]
    assert pendentes.candidatos(out, exceto=f"out/{NOME}", hoje=DIA)[0].name == \
        "avulso-2026-11-30-noite"

    monkeypatch.setattr(pendentes.congelados, "eh_congelado", lambda ep: True)
    assert pendentes.candidatos(out, hoje=DIA) == []

    monkeypatch.setattr(pendentes.congelados, "eh_congelado", lambda ep: False)
    monkeypatch.setenv(pendentes.VARIAVEL_DIAS, "3")
    assert pendentes.candidatos(out, exceto=NOME, hoje=DIA) == []


def test_journal_ilegivel_pula_o_candidato(tmp_path):
    pasta = Path(episodio_avulso(tmp_path / "out", NOME))
    (pasta / "publicacao.json").write_text("{nao e json", encoding="utf-8")
    assert pendentes.candidatos(tmp_path / "out", hoje=DIA) == []


def test_espera_e_recusa_nao_sao_candidatos_e_liberam_o_proximo(
        tmp_path, buffer, verificadores):
    out = tmp_path / "out"
    em_espera = Path(episodio_avulso(out, NOME))
    recusado = Path(episodio_avulso(out, "avulso-2026-12-02-manha"))
    livre = Path(episodio_avulso(out, "avulso-2026-12-01-noite"))
    (em_espera / "espera_marcos.json").write_text("{}", encoding="utf-8")
    (recusado / "recusado_marcos.json").write_text("{}", encoding="utf-8")

    nomes = [pasta.name for pasta in pendentes.candidatos(out, hoje=DIA)]
    resultados = _processar(out)

    assert nomes == ["avulso-2026-12-01-noite"]
    assert resultados == [pendentes.Resultado("avulso-2026-12-01-noite",
                                              "agendado", HOJE)]
    assert [post["dueAt"] for post in buffer.posts] == [HOJE] * 3
    assert not (em_espera / "publicacao.json").exists()
    assert not (recusado / "publicacao.json").exists()
    assert (livre / "publicacao.json").exists()


def test_pendentes_para_depois_de_segurar_um_episodio_por_turno(
        tmp_path, buffer, monkeypatch, verificadores):
    from dramamuse import aviso
    from test_publicar import _refresh_receipt

    log = tmp_path / "aviso.log"
    script = tmp_path / "avisar.sh"
    script.write_text(f'#!/bin/sh\nprintf "%s\\t%s\\n" "$1" "$(cat)" >> "{log}"\n',
                      encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(script))
    out = tmp_path / "out"
    nomes = ["avulso-2026-12-03-manha", "avulso-2026-12-02-noite",
             "avulso-2026-12-02-manha"]
    pastas = []
    for nome in nomes:
        pasta = Path(episodio_avulso(out, nome))
        manifesto = json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))
        manifesto.pop("renderer", None)
        (pasta / "manifesto.json").write_text(json.dumps(manifesto), encoding="utf-8")
        _refresh_receipt(pasta)
        pastas.append(pasta)

    res1 = _processar(out)

    assert [(r.id, r.estado, r.detalhe) for r in res1] == [
        (nomes[0], "pulado", "fallback_ffmpeg")]
    assert (pastas[0] / "espera_marcos.json").exists()
    assert not (pastas[1] / "espera_marcos.json").exists()
    assert not (pastas[2] / "espera_marcos.json").exists()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    assert buffer.posts == []

    res2 = _processar(out)

    assert [(r.id, r.estado, r.detalhe) for r in res2] == [
        (nomes[1], "pulado", "fallback_ffmpeg")]
    assert (pastas[1] / "espera_marcos.json").exists()
    assert not (pastas[2] / "espera_marcos.json").exists()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    assert buffer.posts == []


# --- agendamento --------------------------------------------------------------

def test_pendente_ja_aprovado_sem_journal_e_agendado(tmp_path, buffer, verificadores):
    no_pendentes, no_agendar = verificadores
    out = tmp_path / "out"
    pasta = Path(episodio_avulso(out, NOME))

    resultados = _processar(out)

    assert resultados == [pendentes.Resultado(NOME, "agendado", HOJE)]
    assert no_pendentes == []  # recibo vigente: nao re-verifica
    assert no_agendar == [NOME]
    assert [post["dueAt"] for post in buffer.posts] == [HOJE] * 3
    assert json.loads((pasta / "publicacao.json").read_text())["resumo"] == "agendado"


def test_reprovado_que_passa_ao_reverificar_e_agendado(tmp_path, buffer, monkeypatch,
                                                       verificadores):
    out = tmp_path / "out"
    pasta = Path(episodio_avulso(out, NOME, ok=False))
    assert json.loads((pasta / "verificacao.json").read_text())["ok"] is False
    chamadas = []

    def aprovar(caminho):
        chamadas.append(Path(caminho).name)
        return _aprovar(Path(caminho))

    monkeypatch.setattr(pendentes, "_verificar_episodio", aprovar)
    monkeypatch.setattr(auto_agendar, "_verificar_episodio", aprovar)

    resultados = _processar(out)

    assert resultados == [pendentes.Resultado(NOME, "agendado", HOJE)]
    assert chamadas == [NOME, NOME]  # pendentes reverifica e o agendar confere o recibo novo
    assert [post["dueAt"] for post in buffer.posts] == [HOJE] * 3


def test_reprovado_que_continua_reprovado_nao_agenda(tmp_path, buffer, monkeypatch,
                                                     verificadores):
    _, no_agendar = verificadores
    out = tmp_path / "out"
    pasta = Path(episodio_avulso(out, NOME, ok=False))
    monkeypatch.setattr(
        pendentes, "_verificar_episodio",
        lambda _pasta: {"ok": False, "motivos": ["recibo Jev ausente", "capa fora"]})

    resultados = _processar(out)

    assert [r.estado for r in resultados] == ["reprovado"]
    assert "recibo Jev ausente" in resultados[0].detalhe
    assert no_agendar == [] and buffer.posts == []
    assert not (pasta / "publicacao.json").exists()


@pytest.mark.parametrize("resumo", ["preparado", "agendado", "no_ar", "retirado", "incerto"])
def test_com_journal_em_qualquer_estado_nao_mexe(tmp_path, buffer, verificadores,
                                                 resumo):
    no_pendentes, _ = verificadores
    out = tmp_path / "out"
    pasta = Path(episodio_avulso(out, NOME))
    (pasta / "publicacao.json").write_text(json.dumps(_journal_publicado(resumo)),
                                          encoding="utf-8")

    assert _processar(out) == []
    assert no_pendentes == [] and buffer.posts == []


def test_publicacao_tentativa_legada_tambem_pula(tmp_path, buffer, verificadores):
    no_pendentes, _ = verificadores
    out = tmp_path / "out"
    pasta = Path(episodio_avulso(out, NOME))
    (pasta / "publicacao-tentativa.json").write_text("{}", encoding="utf-8")

    assert _processar(out) == []
    assert no_pendentes == [] and buffer.posts == []


def test_dia_ocupado_interrompe_sem_percorrer_pendentes_mais_antigos(
        tmp_path, buffer, verificadores):
    from test_auto_agendar import episodio, journal_legado

    _, no_agendar = verificadores
    out = tmp_path / "out"
    ocupante = episodio(out, "s01e21-gerado")
    journal_legado(ocupante, HOJE)
    novo = Path(episodio_avulso(out, NOME))
    antigo = Path(episodio_avulso(out, "avulso-2026-12-02-manha"))

    resultados = _processar(out)

    assert [(r.id, r.estado, r.detalhe) for r in resultados] == [
        (NOME, "pulado", auto_agendar.MOTIVO_DIA_OCUPADO)]
    assert no_agendar == [NOME]
    assert buffer.posts == [] and buffer.uploads == 0
    assert not (novo / "publicacao.json").exists()
    assert not (antigo / "publicacao.json").exists()


def test_no_maximo_um_pendente_agendado_do_mais_recente_para_o_mais_antigo(
        tmp_path, buffer, monkeypatch, verificadores):
    """O mais novo reprova, o seguinte agenda; o mais antigo fica para outro turno."""
    out = tmp_path / "out"
    novo = Path(episodio_avulso(out, NOME, ok=False))
    meio = Path(episodio_avulso(out, "avulso-2026-12-02-manha"))
    velho = Path(episodio_avulso(out, "avulso-2026-12-01-noite"))
    monkeypatch.setattr(pendentes, "_verificar_episodio",
                        lambda pasta: {"ok": False, "motivos": ["reprovado"]})

    resultados = _processar(out)

    assert [(r.id, r.estado) for r in resultados] == [
        (NOME, "reprovado"), ("avulso-2026-12-02-manha", "agendado")]
    assert json.loads((meio / "publicacao.json").read_text())["resumo"] == "agendado"
    assert not (novo / "publicacao.json").exists()
    assert not (velho / "publicacao.json").exists()
    assert [post["dueAt"] for post in buffer.posts] == [HOJE] * 3


def test_pendente_reprovado_nao_bloqueia_o_proximo_aprovado(tmp_path, buffer, monkeypatch,
                                                            verificadores):
    out = tmp_path / "out"
    novo = Path(episodio_avulso(out, "avulso-2026-12-03-manha", ok=False))
    velho = Path(episodio_avulso(out, "avulso-2026-12-02-noite"))
    monkeypatch.setattr(pendentes, "_verificar_episodio",
                        lambda pasta: ({"ok": False, "motivos": ["reprovado"]}
                                       if Path(pasta).name == novo.name
                                       else {"ok": True, "motivos": []}))

    resultados = _processar(out)

    assert [(r.id, r.estado) for r in resultados] == [
        ("avulso-2026-12-03-manha", "reprovado"),
        ("avulso-2026-12-02-noite", "agendado")]
    assert json.loads((velho / "publicacao.json").read_text())["resumo"] == "agendado"
    assert not (novo / "publicacao.json").exists()


def test_erro_ao_verificar_registra_falha_e_agenda_o_proximo(tmp_path, buffer,
                                                             verificadores):
    out = tmp_path / "out"
    corrompido = Path(episodio_avulso(out, NOME, ok=False))
    antigo = Path(episodio_avulso(out, "avulso-2026-12-02-noite"))
    verificados = []

    def verificar_com_erro(pasta):
        verificados.append(Path(pasta).name)
        raise ValueError("short.mp4 corrompido (fake)")

    resultados = _processar(out, verificar_fn=verificar_com_erro)

    assert [(r.id, r.estado) for r in resultados] == [
        (NOME, "falha"), ("avulso-2026-12-02-noite", "agendado")]
    assert "short.mp4 corrompido" in resultados[0].detalhe
    assert verificados == [NOME]
    assert not (corrompido / "publicacao.json").exists()
    assert json.loads((antigo / "publicacao.json").read_text())["resumo"] == "agendado"
    assert [post["dueAt"] for post in buffer.posts] == [HOJE] * 3


def test_teto_de_reverificacoes_por_turno_para_apos_n_sem_cache(tmp_path, monkeypatch,
                                                                verificadores):
    out = tmp_path / "out"
    # 1 aprovado em cache (recusado na agenda: nao conta no teto) + 4 sem cache
    Path(episodio_avulso(out, "avulso-2026-12-04-manha"))
    for nome in ("avulso-2026-12-03-noite", "avulso-2026-12-03-manha",
                 "avulso-2026-12-02-noite", "avulso-2026-12-02-manha"):
        Path(episodio_avulso(out, nome, ok=False))
    monkeypatch.setenv(pendentes.VARIAVEL_MAX_VERIFICAR, "2")
    verificados = []

    def verificar_reprovado(pasta):
        verificados.append(Path(pasta).name)
        return {"ok": False, "motivos": ["reprovado"]}

    def recusar_primeiro(pasta, **kwargs):
        raise auto_agendar.RecusaAgenda("congelado (fake)")

    resultados = _processar(out, verificar_fn=verificar_reprovado,
                            agendar_fn=recusar_primeiro)

    assert verificados == ["avulso-2026-12-03-noite", "avulso-2026-12-03-manha"]
    assert [(r.id, r.estado) for r in resultados] == [
        ("avulso-2026-12-04-manha", "pulado"),
        ("avulso-2026-12-03-noite", "reprovado"),
        ("avulso-2026-12-03-manha", "reprovado")]


def test_teto_de_reverificacoes_padrao_e_tres(tmp_path, verificadores):
    out = tmp_path / "out"
    for nome in ("avulso-2026-12-03-noite", "avulso-2026-12-03-manha",
                 "avulso-2026-12-02-noite", "avulso-2026-12-02-manha"):
        Path(episodio_avulso(out, nome, ok=False))
    verificados = []

    def verificar_reprovado(pasta):
        verificados.append(Path(pasta).name)
        return {"ok": False, "motivos": ["reprovado"]}

    resultados = _processar(out, verificar_fn=verificar_reprovado)

    assert len(verificados) == 3
    assert [r.id for r in resultados] == [
        "avulso-2026-12-03-noite", "avulso-2026-12-03-manha",
        "avulso-2026-12-02-noite"]


def test_excecoes_redigem_segredos_no_detalhe_e_na_cli(tmp_path, monkeypatch,
                                                      verificadores, sem_dotenv, capsys):
    segredo = "tok-secreto-pendentes-999"
    monkeypatch.setenv("BUFFER_API_KEY", segredo)
    out = tmp_path / "out"
    Path(episodio_avulso(out, NOME, ok=False))
    Path(episodio_avulso(out, "avulso-2026-12-02-noite"))

    def verificar_vaza(_pasta):
        raise RuntimeError(f"Bearer {segredo} falhou")

    def agendar_vaza(_pasta, **kwargs):
        raise RuntimeError(f"api_key={segredo} indisponivel")

    resultados = _processar(out, verificar_fn=verificar_vaza, agendar_fn=agendar_vaza)

    assert len(resultados) == 2
    for res in resultados:
        assert res.estado == "falha"
        assert segredo not in res.detalhe
        assert "***" in res.detalhe

    monkeypatch.setattr(pendentes, "processar",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError(f"erro com {segredo}")))
    assert pendentes.main([str(out)]) == 0
    saida = capsys.readouterr().out
    assert segredo not in saida
    assert "***" in saida


def test_erro_ao_agendar_nao_levanta_e_nao_agenda_o_proximo(tmp_path, verificadores):
    no_pendentes, _ = verificadores
    out = tmp_path / "out"
    Path(episodio_avulso(out, NOME))
    Path(episodio_avulso(out, "avulso-2026-12-02-noite"))
    chamadas = []

    def falhar(pasta, **kwargs):
        chamadas.append(Path(pasta).name)
        raise RuntimeError("Cloudinary indisponivel (fake)")

    resultados = _processar(out, agendar_fn=falhar)

    assert [(r.id, r.estado) for r in resultados] == [(NOME, "falha")]
    assert "Cloudinary indisponivel" in resultados[0].detalhe
    assert chamadas == [NOME]  # para no primeiro erro e espera o proximo turno
    assert no_pendentes == []


def test_desligado_por_env_nao_verifica_nem_agenda(tmp_path, buffer, verificadores,
                                                   monkeypatch):
    no_pendentes, _ = verificadores
    out = tmp_path / "out"
    Path(episodio_avulso(out, NOME))
    monkeypatch.setenv(auto_agendar.VARIAVEL, "0")

    assert _processar(out) == []
    assert no_pendentes == [] and buffer.posts == []

    monkeypatch.delenv(auto_agendar.VARIAVEL)
    assert _processar(out) == []
    assert no_pendentes == [] and buffer.posts == []


def test_dry_run_nao_verifica_nem_agenda(tmp_path, buffer, verificadores, monkeypatch):
    no_pendentes, _ = verificadores
    out = tmp_path / "out"
    Path(episodio_avulso(out, NOME))
    monkeypatch.setenv(auto_agendar.VARIAVEL, "1")
    monkeypatch.setenv(pendentes.VARIAVEL_DRY, "1")

    assert _processar(out) == []
    assert no_pendentes == [] and buffer.posts == []


# --- CLI ----------------------------------------------------------------------

@pytest.fixture
def sem_dotenv(monkeypatch):
    from dramamuse import utils
    monkeypatch.setattr(utils, "carregar_dotenv", lambda *args, **kwargs: None)


@pytest.fixture
def relogio_fixo(monkeypatch):
    monkeypatch.setattr(pendentes, "_hoje", lambda: DIA)
    monkeypatch.setattr(pendentes, "_agora", lambda: AGORA)


def test_cli_agenda_e_imprime_a_linha_pendente(tmp_path, buffer, verificadores, sem_dotenv,
                                               relogio_fixo, capsys):
    out = tmp_path / "out"
    Path(episodio_avulso(out, NOME))

    assert pendentes.main([str(out), "--exceto", "avulso-2026-12-04-noite"]) == 0

    assert f"PENDENTE: {NOME} agendado {HOJE}" in capsys.readouterr().out
    assert [post["dueAt"] for post in buffer.posts] == [HOJE] * 3


def test_cli_respeita_o_exceto(tmp_path, buffer, verificadores, sem_dotenv,
                               relogio_fixo, capsys):
    out = tmp_path / "out"
    Path(episodio_avulso(out, NOME))
    # Prova que sem --exceto o candidato esta dentro da janela do relogio fixo.
    assert [p.name for p in pendentes.candidatos(out)] == [NOME]

    assert pendentes.main([str(out), "--exceto", NOME]) == 0

    assert capsys.readouterr().out == ""
    assert buffer.posts == []


def test_cli_falha_inesperada_nao_muda_o_rc(tmp_path, monkeypatch, sem_dotenv, capsys):
    def explodir(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pendentes, "processar", explodir)

    assert pendentes.main([str(tmp_path / "out")]) == 0
    saida = capsys.readouterr().out
    assert saida.startswith("PENDENTE: falha ao procurar pendentes:")
    assert "boom" in saida
