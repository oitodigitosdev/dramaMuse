"""Auto agendar: proximo horario livre, um episodio por horario, sem duplicar — offline.

Nenhum teste abre socket: o Buffer e o Cloudinary sao os falsos de
`test_publicar` (`_graphql` e `_host_verified` trocados), o LLM nunca e chamado e
o `avisar.sh` e um script de fixture que so anota o que recebeu. A temporada, os
dados e as pastas de saida sao sempre `tmp_path`.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

import pytest

from dramamuse import auto_agendar, aviso, publicar
from test_publicar import BufferFalso, _pasta_verificada, _refresh_receipt

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "dramamuse-job-en.sh"
FUSO = publicar.FUSO_PADRAO

# 2026-10-24 10:00 BRT: o slot da manha passou e o da noite (21:00) ainda nao.
AGORA = datetime(2026, 10, 24, 10, 0, tzinfo=FUSO)
MANHA_HOJE = "2026-10-24T08:30:00-03:00"
HOJE = "2026-10-24T21:00:00-03:00"
AMANHA = "2026-10-25T08:30:00-03:00"
NOITE_AMANHA = "2026-10-25T21:00:00-03:00"
DEPOIS = "2026-10-26T08:30:00-03:00"


@pytest.fixture(autouse=True)
def _relogio_antes_das_datas_fixas(monkeypatch):
    from datetime import timezone
    monkeypatch.setattr(publicar, "_agora",
                        lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))


def episodio(out: Path, nome: str, ok: bool = True,
             renderer: str = "remotion_m4") -> str:
    """Pasta de saida verificada (recibo de verdade) dentro de `out/`."""
    pasta = out / nome
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": nome.split("-")[0]}),
                                         encoding="utf-8")
    return _pasta_verificada(pasta, ok=ok, renderer=renderer)


def episodio_avulso(out: Path, nome: str, ok: bool = True,
                    renderer: str = "remotion_m4") -> str:
    """Pasta avulsa verificada: sem temporada.json, id no roteiro.json.

    `_pasta_verificada` regrava o roteiro.json; como o recibo cobre o sha desse
    arquivo, o id avulso e mesclado depois e o snapshot do recibo e refeito.
    """
    pasta = out / nome
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "roteiro.json").write_text(json.dumps({"avulso": True, "id": nome}),
                                        encoding="utf-8")
    caminho = _pasta_verificada(pasta, ok=ok, renderer=renderer)
    roteiro = json.loads(Path(pasta, "roteiro.json").read_text(encoding="utf-8"))
    roteiro.update({"avulso": True, "id": nome})
    Path(pasta, "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    _refresh_receipt(pasta)
    return caminho


def journal_legado(pasta: str, due_at: str | None) -> None:
    """`publicacao.json` no formato antigo (posts), como o Buffer deixou."""
    Path(pasta, "publicacao.json").write_text(json.dumps(
        {"posts": {"youtube": {"id": "p1", "canal": "yt1", "dueAt": due_at}}}),
        encoding="utf-8")


class BufferAgenda(BufferFalso):
    """O Buffer falso de `test_publicar` respondendo `scheduled` com o `dueAt`."""

    def graphql(self, token, query, variaveis=None):
        dado = super().graphql(token, query, variaveis)
        criado = dado.get("createPost")
        post = criado.get("post") if isinstance(criado, dict) else None
        if isinstance(post, dict):
            entrada = (variaveis or {}).get("input", {})
            post.update(status=getattr(self, "status", "scheduled"),
                        dueAt=entrada.get("dueAt"))
        return dado


@pytest.fixture(autouse=True)
def sem_avisar_de_verdade(monkeypatch, tmp_path):
    # Nunca cair no script externo padrao; testes de envio optam pelo fake.
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(tmp_path / "aviso-desativado.sh"))
    monkeypatch.delenv(aviso.VARIAVEL, raising=False)
    monkeypatch.delenv(aviso.VARIAVEL_CANAL, raising=False)
    monkeypatch.delenv(auto_agendar.VARIAVEL, raising=False)
    monkeypatch.delenv(auto_agendar.VARIAVEL_SLOTS, raising=False)


@pytest.fixture(autouse=True)
def agenda_ligada_por_padrao(monkeypatch, sem_avisar_de_verdade):
    """Os testes de agendamento medem o caminho ligado; sem a env o modulo desliga."""
    monkeypatch.setenv(auto_agendar.VARIAVEL, "1")
    # O caminho historico dos testes e publicar direto; a espera remotion tem
    # testes proprios, que ajustam o minimo explicitamente.
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")


@pytest.fixture(autouse=True)
def verificacao_aprovada(monkeypatch):
    """As pastas falsas nao tem midia real: o portao do --verificar e stubado.

    O verificar de verdade (midia + juizes cegos) e coberto em
    `test_verificar.py`; aqui o que se mede e o caminho do agendamento.
    """
    monkeypatch.setattr(auto_agendar, "_verificar_episodio",
                        lambda pasta: {"ok": True, "motivos": []})


@pytest.fixture
def buffer(monkeypatch):
    """Buffer e host falsos, com os IDs exatos do perfil en_folclore."""
    falso = BufferAgenda()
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


# --- os horarios do canal -----------------------------------------------------

def test_slots_padrao_sao_manha_e_noite():
    assert auto_agendar.slots() == [time(8, 30), time(21, 0)]


def test_slot_da_manha_conta_no_mesmo_dia(tmp_path):
    cedo = datetime(2026, 10, 24, 6, 0, tzinfo=FUSO)
    quando = auto_agendar.proximo_slot_livre(out=str(tmp_path), agora=cedo)
    assert quando.isoformat() == MANHA_HOJE


def test_slot_do_dia_conta_quando_ainda_ha_margem(tmp_path):
    quando = auto_agendar.proximo_slot_livre(out=str(tmp_path), agora=AGORA)
    assert quando.isoformat() == HOJE
    assert quando.hour == 21


def test_manha_a_menos_de_30_min_vai_para_a_noite(tmp_path):
    perto = datetime(2026, 10, 24, 8, 10, tzinfo=FUSO)
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path),
                                           agora=perto).isoformat() == HOJE


def test_slot_da_noite_passado_vai_para_a_manha(tmp_path):
    tarde = datetime(2026, 10, 24, 21, 10, tzinfo=FUSO)
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path),
                                           agora=tarde).isoformat() == AMANHA


def test_dois_slots_do_dia_ocupados_vao_para_a_manha_de_amanha(tmp_path):
    journal_legado(episodio(tmp_path, "s01e21-gerado"), MANHA_HOJE)
    journal_legado(episodio(tmp_path, "s01e22-gerado"), HOJE)
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path),
                                           agora=AGORA).isoformat() == AMANHA


def test_pula_horarios_ocupados_e_nunca_dois_no_mesmo_horario(tmp_path):
    pares = [("s01e21-gerado", MANHA_HOJE), ("s01e22-gerado", HOJE),
             ("s01e23-gerado", AMANHA), ("s01e24-gerado", NOITE_AMANHA)]
    for nome, quando in pares:
        journal_legado(episodio(tmp_path, nome), quando)
    ocupados = auto_agendar.horarios_ocupados(str(tmp_path))
    assert sorted(h.isoformat() for h in ocupados) == [
        MANHA_HOJE, HOJE, AMANHA, NOITE_AMANHA]
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path),
                                           agora=AGORA).isoformat() == DEPOIS


def test_journal_ilegivel_bloqueia_a_agenda(tmp_path):
    pasta = episodio(tmp_path, "s01e21-gerado")
    Path(pasta, "publicacao.json").write_text("{nao e json", encoding="utf-8")
    with pytest.raises(auto_agendar.RecusaAgenda, match="ilegivel"):
        auto_agendar.proximo_slot_livre(out=str(tmp_path), agora=AGORA)


def test_agenda_nova_ainda_sem_pasta_out_nao_bloqueia(tmp_path):
    """Primeiro uso: a pasta de dados nem existe; nao e erro de leitura."""
    assert auto_agendar.horarios_ocupados(str(tmp_path / "ainda-nao-existe")) == {}


def test_erro_de_acesso_na_agenda_bloqueia(tmp_path, monkeypatch):
    """Falha de leitura (permissao) nao pode parecer agenda vazia."""
    out = tmp_path / "out"
    out.mkdir()

    def listdir_sem_permissao(_caminho):
        raise PermissionError("sem permissao")

    monkeypatch.setattr(auto_agendar.os, "listdir", listdir_sem_permissao)
    with pytest.raises(auto_agendar.RecusaAgenda, match="acesso"):
        auto_agendar.proximo_slot_livre(out=str(out), agora=AGORA)


def test_reserva_ativa_sem_fuso_bloqueia_e_aponta_o_registro(tmp_path):
    pasta = episodio(tmp_path, "s01e21-gerado")
    journal_legado(pasta, "2026-10-24T21:00:00")  # sem fuso

    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.proximo_slot_livre(out=str(tmp_path), agora=AGORA)


def test_reserva_ativa_invalida_bloqueia(tmp_path):
    pasta = episodio(tmp_path, "s01e21-gerado")
    journal_legado(pasta, "amanha as 21h")

    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.proximo_slot_livre(out=str(tmp_path), agora=AGORA)


def test_rascunho_sem_data_nao_ocupa_horario(tmp_path):
    pasta = tmp_path / "s01e21-gerado"
    pasta.mkdir()
    Path(pasta, "publicacao.json").write_text(json.dumps({"operacoes": [{
        "intencao": {"schedule": None},
        "destinos": {"youtube": {"estado": {"tipo": "preparado"}}}}]}),
        encoding="utf-8")

    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {}
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path),
                                           agora=AGORA).isoformat() == HOJE


def test_retirada_concluida_nao_ocupa_horario(tmp_path):
    pasta = tmp_path / "s01e21-gerado"
    pasta.mkdir()
    Path(pasta, "publicacao.json").write_text(json.dumps({"operacoes": [{
        "intencao": {"schedule": HOJE},
        "destinos": {"youtube": {"estado": {"tipo": "retirado"}}}}]}),
        encoding="utf-8")

    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {}


def test_slots_por_env_respeitam_a_ordem_cronologica(tmp_path, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_SLOTS, "21:00,08:30")
    cedo = datetime(2026, 10, 24, 6, 0, tzinfo=FUSO)
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path),
                                           agora=cedo).isoformat() == MANHA_HOJE


def test_slot_por_env_com_um_horario_so(tmp_path, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_SLOTS, "09:00")
    # as 10:00 o unico slot (09:00) ja passou: o proximo livre e amanha
    assert auto_agendar.proximo_slot_livre(out=str(tmp_path), agora=AGORA).isoformat() == \
        "2026-10-25T09:00:00-03:00"


def test_minimo_liberacoes_padrao_e_zero_desliga(monkeypatch):
    monkeypatch.delenv(auto_agendar.VARIAVEL_MIN, raising=False)
    assert auto_agendar.minimo_liberacoes() == 3
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")
    assert auto_agendar.minimo_liberacoes() == 0
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "5")
    assert auto_agendar.minimo_liberacoes() == 5
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "abc")
    assert auto_agendar.minimo_liberacoes() == 3


@pytest.mark.parametrize("valor", ["24:00", "08:60", "8:30", "08:30,", "nove"])
def test_slots_invalidos_recusam(monkeypatch, valor):
    monkeypatch.setenv(auto_agendar.VARIAVEL_SLOTS, valor)
    with pytest.raises(auto_agendar.RecusaAgenda, match="DRAMAMUSE_AUTO_AGENDAR_SLOTS"):
        auto_agendar.slots()


# --- agendamento de verdade (Buffer falso) -----------------------------------

def test_agenda_no_horario_livre_e_o_segundo_do_dia_nao_vai_para_amanha(tmp_path, buffer):
    out = tmp_path / "out"
    primeiro = episodio(out, "s01e21-gerado")
    segundo = episodio(out, "s01e22-gerado")

    rel = auto_agendar.agendar(primeiro, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    assert json.loads(Path(primeiro, "publicacao.json").read_text())["resumo"] == "agendado"

    rel2 = auto_agendar.agendar(segundo, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel2["ok"] is False and rel2["agendar"] is None
    assert rel2["motivo"] == auto_agendar.MOTIVO_DIA_OCUPADO
    assert [p["dueAt"] for p in buffer.posts] == [HOJE] and buffer.uploads == 1
    assert not Path(segundo, "publicacao.json").exists()

    amanha = datetime(2026, 10, 25, 6, 0, tzinfo=FUSO)
    rel3 = auto_agendar.agendar(segundo, agora=amanha, canais=["youtube"], out=str(out))
    assert rel3["ok"] is True and rel3["agendar"] == AMANHA
    assert [p["dueAt"] for p in buffer.posts] == [HOJE, AMANHA]
    # o journal do primeiro continua no horario dele: nada foi duplicado
    assert auto_agendar.horarios_ocupados(str(out))[
        datetime.fromisoformat(HOJE)] == ["s01e21"]


def _host_fora(monkeypatch):
    monkeypatch.setattr(publicar, "_host_verified",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("Cloudinary indisponivel (fake)")))


def _host_ok(monkeypatch, buffer):
    monkeypatch.setattr(publicar, "_host_verified",
                        lambda path, sha: publicar.HostedMedia(
                            sha, "version-1", buffer.subir(path)))


def test_journal_preparado_sem_envio_retoma_no_horario_congelado(tmp_path, buffer, monkeypatch):
    """Host falhou depois do prepare: a rodada seguinte retoma, sem novo upload."""
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    _host_fora(monkeypatch)
    with pytest.raises(RuntimeError, match="Cloudinary indisponivel"):
        publicar.publicar_episodio(pasta, servicos=["youtube"], agendar=HOJE)
    assert json.loads(Path(pasta, "publicacao.json").read_text())["resumo"] == "preparado"
    assert buffer.posts == [] and buffer.uploads == 0

    _host_ok(monkeypatch, buffer)
    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    assert buffer.uploads == 1
    journal = json.loads(Path(pasta, "publicacao.json").read_text())
    assert journal["resumo"] == "agendado"
    assert journal["operacoes"][0]["intencao"]["schedule"] == HOJE


def test_journal_preparado_com_horario_passado_vai_para_o_proximo_slot(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    _host_fora(monkeypatch)
    with pytest.raises(RuntimeError, match="Cloudinary indisponivel"):
        publicar.publicar_episodio(pasta, servicos=["youtube"], agendar=MANHA_HOJE)
    assert json.loads(Path(pasta, "publicacao.json").read_text())["resumo"] == "preparado"

    _host_ok(monkeypatch, buffer)
    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    journal = json.loads(Path(pasta, "publicacao.json").read_text())
    assert journal["resumo"] == "agendado"
    assert journal["operacoes"][0]["intencao"]["schedule"] == HOJE


def test_publicacao_tentativa_legada_ainda_recusa_mesmo_sem_resumo(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    Path(pasta, "publicacao-tentativa.json").write_text("{}", encoding="utf-8")

    with pytest.raises(auto_agendar.RecusaAgenda, match="historico de publicacao"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert buffer.posts == [] and buffer.uploads == 0


def test_cli_nao_imprime_agendado_sem_observacao_conclusiva(tmp_path, buffer, capsys):
    buffer.status = "error"
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")

    assert auto_agendar.main([pasta, "--out", str(out)]) == 1
    saida = capsys.readouterr().out
    assert "AGENDADO" not in saida
    assert "FALHA auto agendar:" in saida
    journal = json.loads(Path(pasta, "publicacao.json").read_text())
    assert journal["resumo"] == "incerto"
    assert journal["operacoes"][0]["destinos"]["youtube"]["estado"]["post_id"] == "p-youtube"
    assert len(buffer.posts) == 1

    assert auto_agendar.main([pasta, "--out", str(out)]) == 1
    assert len(buffer.posts) == 1


def test_dois_agendadores_nao_escolhem_o_mesmo_horario(tmp_path, buffer):
    import threading

    out = tmp_path / "out"
    pastas = [episodio(out, "s01e21-gerado"), episodio(out, "s01e22-gerado")]
    barreira = threading.Barrier(len(pastas))
    resultados, erros = {}, []

    def agendar(nome, pasta):
        try:
            barreira.wait(5)
            resultados[nome] = auto_agendar.agendar(
                pasta, agora=AGORA, canais=["youtube"], out=str(out))
        except Exception as exc:  # aparece no assert, nunca some
            erros.append(exc)

    threads = [threading.Thread(target=agendar, args=(nome, pasta))
               for nome, pasta in zip("ab", pastas, strict=True)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    assert erros == []
    assert sorted(rel["ok"] for rel in resultados.values()) == [False, True]
    vencedor = next(rel for rel in resultados.values() if rel["ok"])
    bloqueado = next(rel for rel in resultados.values() if not rel["ok"])
    assert vencedor["agendar"] == HOJE
    assert bloqueado["motivo"] == auto_agendar.MOTIVO_DIA_OCUPADO
    assert [post["dueAt"] for post in buffer.posts] == [HOJE]


def test_journal_ja_agendado_nao_e_reagendado(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    antes = Path(pasta, "publicacao.json").read_text(encoding="utf-8")
    with pytest.raises(auto_agendar.RecusaAgenda, match="historico de publicacao"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert Path(pasta, "publicacao.json").read_text(encoding="utf-8") == antes
    assert len(buffer.posts) == 1


@pytest.mark.parametrize("numero", [11, 12, 13, 14, 15, 16, 20])
def test_e11_a_e16_e_e20_nunca_sao_agendados(tmp_path, numero):
    out = tmp_path / "out"
    pasta = episodio(out, f"s01e{numero:02d}-gerado")
    chamou = []

    def publicar_falso(*args, **kwargs):
        chamou.append(args)
        return []

    with pytest.raises(auto_agendar.RecusaAgenda, match="congelados"):
        auto_agendar.agendar(pasta, agora=AGORA, publicar_fn=publicar_falso,
                             out=str(out))
    assert chamou == []


@pytest.mark.parametrize("episodio_id", ["s01e11", "s01e16", "s01e20"])
def test_cli_dry_run_tambem_recusa_congelado(tmp_path, capsys, episodio_id):
    out = tmp_path / "out"
    assert auto_agendar.main(["--episodio", episodio_id, "--out", str(out),
                              "--dry-run"]) == 1
    saida = capsys.readouterr().out
    assert "FALHA auto agendar:" in saida and "congelados" in saida
    assert "AGENDARIA" not in saida


def test_sem_verificacao_aprovada_nao_agenda(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", ok=False)
    with pytest.raises(RuntimeError, match="verification required"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert buffer.posts == [] and buffer.uploads == 0
    assert not Path(pasta, "publicacao.json").exists()


def test_verificacao_reprovada_nao_agenda_e_avisa(tmp_path, buffer, monkeypatch):
    log = tmp_path / "aviso.log"
    script = tmp_path / "avisar.sh"
    script.write_text(f'#!/bin/sh\nprintf "%s\\t%s\\n" "$1" "$(cat)" >> "{log}"\n',
                      encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(script))
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    motivo = "aprovacao_juizes: sem registro de aprovacao de s01e21"
    monkeypatch.setattr(auto_agendar, "_verificar_episodio",
                        lambda _pasta: {"ok": False, "motivos": [motivo]})

    with pytest.raises(auto_agendar.RecusaAgenda, match="--verificar reprovou"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert buffer.posts == [] and buffer.uploads == 0
    assert not Path(pasta, "publicacao.json").exists()
    avisos = log.read_text(encoding="utf-8")
    assert "dramamuse-avisos" in avisos
    assert "sem registro de aprovacao" in avisos
    assert "nada agendado" in avisos


def test_env_antiga_nao_permite_agendar_reprovado(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    variavel_antiga = "DRAMAMUSE_SEM_TRAVA_JUIZES"
    monkeypatch.setenv(variavel_antiga, "1")
    monkeypatch.setattr(auto_agendar, "_verificar_episodio",
                        lambda _: {"ok": False, "motivos": ["sem juizes"]})
    with pytest.raises(auto_agendar.RecusaAgenda, match="sem juizes"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert not buffer.posts and not buffer.uploads


def test_desligado_por_env_nao_toca_em_nada(tmp_path, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    monkeypatch.setenv(auto_agendar.VARIAVEL, "0")
    assert auto_agendar.ligado() is False
    chamou = []
    rel = auto_agendar.agendar(pasta, agora=AGORA,
                               publicar_fn=lambda *a, **k: chamou.append(a) or [],
                               out=str(out))
    assert rel["ok"] is False and rel["motivo"] == "desligado" and chamou == []
    assert not Path(pasta, "publicacao.json").exists()
    monkeypatch.delenv(auto_agendar.VARIAVEL)
    assert auto_agendar.ligado() is False


@pytest.mark.parametrize("valor", ["1", "true", "sim", "yes", "on", " TRUE ", "Sim"])
def test_ligado_so_com_valor_explicito_de_ligar(monkeypatch, valor):
    monkeypatch.setenv(auto_agendar.VARIAVEL, valor)
    assert auto_agendar.ligado() is True


@pytest.mark.parametrize("valor", ["", "0", "false", "nao", "no", "off", "talvez", "2"])
def test_valor_estranho_desliga(monkeypatch, valor):
    monkeypatch.setenv(auto_agendar.VARIAVEL, valor)
    assert auto_agendar.ligado() is False


def test_variavel_ausente_desliga(monkeypatch):
    monkeypatch.delenv(auto_agendar.VARIAVEL, raising=False)
    assert auto_agendar.ligado() is False


def test_variavel_ausente_nao_chama_buffer_nem_cloudinary(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    monkeypatch.delenv(auto_agendar.VARIAVEL, raising=False)
    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is False and rel["motivo"] == "desligado"
    assert buffer.posts == [] and buffer.uploads == 0
    assert not Path(pasta, "publicacao.json").exists()


def test_valor_estranho_nao_agenda(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    monkeypatch.setenv(auto_agendar.VARIAVEL, "talvez")
    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is False and rel["motivo"] == "desligado"
    assert buffer.posts == [] and buffer.uploads == 0
    assert not Path(pasta, "publicacao.json").exists()


# --- episodio avulso (sem temporada.json) -------------------------------------

def test_avulso_agenda_no_slot_de_hoje(tmp_path, buffer):
    out = tmp_path / "out"
    nome = "avulso-2026-10-24"
    pasta = episodio_avulso(out, nome)

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["id"] == nome
    assert rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    assert json.loads(Path(pasta, "publicacao.json").read_text())["resumo"] == "agendado"


def test_avulso_sem_numero_nao_e_recusado_como_congelado(tmp_path, buffer):
    out = tmp_path / "out"
    nome = "avulso-2026-10-25"
    pasta = episodio_avulso(out, nome)
    # A faixa congelada recusaria um id sem numero; o avulso nao passa por ela.
    with pytest.raises(auto_agendar.RecusaAgenda, match="sem numero de episodio"):
        auto_agendar._conferir_congelado(nome)

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["id"] == nome


def test_pasta_sem_temporada_nem_roteiro_avulso_e_recusada(tmp_path):
    out = tmp_path / "out"
    pasta = out / "sem-identidade"
    pasta.mkdir(parents=True)
    (pasta / "roteiro.json").write_text(json.dumps({"metadados": {}}), encoding="utf-8")

    with pytest.raises(auto_agendar.RecusaAgenda, match="sem id de episodio"):
        auto_agendar.agendar(str(pasta), agora=AGORA, out=str(out))


def test_cli_dry_run_de_avulso_imprime_o_id(tmp_path, capsys):
    out = tmp_path / "out"
    nome = "avulso-2026-10-24"
    pasta = episodio_avulso(out, nome)

    assert auto_agendar.main([pasta, "--dry-run", "--out", str(out)]) == 0

    assert f"AGENDARIA {nome} " in capsys.readouterr().out
    assert not Path(pasta, "publicacao.json").exists()


# --- CLI / dry-run ------------------------------------------------------------

def test_cli_dry_run_indica_dia_ocupado_sem_efeitos(tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    ocupante = episodio(out, "s01e21-gerado")
    journal_legado(ocupante, datetime.now(FUSO).isoformat())

    def proibido(*args, **kwargs):
        raise AssertionError("dry-run nao pode chamar o Buffer")

    monkeypatch.setattr(publicar, "publicar_episodio", proibido)
    antes = sorted(p.name for p in out.iterdir())
    journal_antes = Path(ocupante, "publicacao.json").read_text(encoding="utf-8")

    assert auto_agendar.main(["--episodio", "s01e22", "--out", str(out),
                              "--dry-run"]) == 0
    saida = capsys.readouterr().out
    assert (f"NAO_AGENDADO s01e22 {auto_agendar.MOTIVO_DIA_OCUPADO}: "
            "nada agendado") in saida
    assert "AGENDARIA" not in saida
    assert sorted(p.name for p in out.iterdir()) == antes
    assert Path(ocupante, "publicacao.json").read_text(encoding="utf-8") == \
        journal_antes


def test_cli_dry_run_nao_publica_nem_cria_journal(tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")

    def proibido(*args, **kwargs):
        raise AssertionError("dry-run nao pode chamar o Buffer")

    monkeypatch.setattr(publicar, "publicar_episodio", proibido)
    assert auto_agendar.main(["--episodio", "s01e28", "--out", str(out),
                              "--dry-run"]) == 0
    saida = capsys.readouterr().out
    esperado = auto_agendar.proximo_slot_livre(out=str(out)).isoformat()
    assert f"AGENDARIA s01e28 {esperado}" in saida
    assert not Path(pasta, "publicacao.json").exists()


def test_cli_dry_run_alinha_com_agendamento_real_apos_a_margem(
        tmp_path, buffer, monkeypatch, capsys):
    out = tmp_path / "out"
    amanha = episodio(out, "s01e21-gerado")
    journal_legado(amanha, AMANHA)
    momento = datetime(2026, 10, 24, 20, 40, tzinfo=FUSO)

    class Relogio(datetime):
        @classmethod
        def now(cls, tz=None):
            return momento if tz is None else momento.astimezone(tz)

    monkeypatch.setattr(auto_agendar, "datetime", Relogio)
    assert auto_agendar.main(["--episodio", "s01e22", "--out", str(out),
                              "--dry-run"]) == 0
    assert f"AGENDARIA s01e22 {DEPOIS}" in capsys.readouterr().out

    certa = episodio(out, "s01e22-novo")
    rel = auto_agendar.agendar(certa, agora=momento, canais=["youtube"],
                               out=str(out))
    assert rel["ok"] is True
    assert rel["agendar"] == DEPOIS


def test_cli_agenda_e_imprime_o_horario(tmp_path, buffer, capsys, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    monkeypatch.setattr(auto_agendar, "proximo_horario",
                        lambda **kwargs: HOJE)
    assert auto_agendar.main([pasta, "--out", str(out)]) == 0
    saida = capsys.readouterr().out
    assert f"AGENDADO s01e21 {HOJE}" in saida
    assert "youtube" in saida and "agendado" in saida


def test_cli_recusa_sem_pasta():
    assert auto_agendar.main([]) == 1


def test_cli_carrega_o_env_como_a_cli(tmp_path, buffer, monkeypatch):
    """O job roda com cwd em DRAMAMUSE_DADOS: as chaves vem do .env do projeto."""
    from dramamuse import utils

    chamadas = []
    monkeypatch.setattr(utils, "carregar_dotenv",
                        lambda *args, **kwargs: chamadas.append(args))
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    monkeypatch.setattr(auto_agendar, "proximo_horario", lambda **kwargs: HOJE)
    assert auto_agendar.main([pasta, "--out", str(out)]) == 0
    assert len(chamadas) == 1


def test_cli_falha_vira_codigo_1(tmp_path, capsys):
    pasta = episodio(tmp_path, "s01e11-antigo")
    assert auto_agendar.main([pasta, "--out", str(tmp_path)]) == 1
    assert "FALHA auto agendar:" in capsys.readouterr().out


# --- aviso externo ------------------------------------------------------------

def test_aviso_fala_com_o_avisar_sh_e_nao_derruba_nada(tmp_path, monkeypatch):
    log = tmp_path / "aviso.log"
    script = tmp_path / "avisar.sh"
    script.write_text(f'#!/bin/sh\nprintf "%s\\t%s\\n" "$1" "$(cat)" >> "{log}"\n',
                      encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(script))
    assert aviso.enviar("FALHA no gate do s01e28") is True
    assert log.read_text(encoding="utf-8") == \
        "dramamuse-avisos\tFALHA no gate do s01e28\n"
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(tmp_path / "nao-existe.sh"))
    assert aviso.enviar("qualquer") is False
    monkeypatch.setenv(aviso.VARIAVEL, "0")
    assert aviso.enviar("qualquer") is False


# --- o job: verificar reprovado / gate reprovado bloqueiam o agendamento -----

def _wrapper(tmp_path, temporada: Path):
    """Wrapper real com python, dramamuse e avisar.sh falsos em tmp_path."""
    dados = tmp_path / "dados"
    dados.mkdir(parents=True, exist_ok=True)
    binario = tmp_path / "app" / ".venv" / "bin"
    binario.mkdir(parents=True, exist_ok=True)
    marcador_cli = tmp_path / "cli.json"
    marcador_agenda = tmp_path / "agenda.json"
    marcador_dry = tmp_path / "agenda-dry.json"
    log_aviso = tmp_path / "aviso.log"

    avisar = tmp_path / "avisar.sh"
    avisar.write_text(f'#!/bin/sh\nprintf "%s\\t%s\\n" "$1" "$(cat)" >> "{log_aviso}"\n',
                      encoding="utf-8")
    avisar.chmod(0o755)

    python = binario / "python"
    python.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "from dramamuse import utils\n"
        "def sem_rede(evento, args):\n"
        "    if evento.startswith('socket.'):\n"
        "        raise AssertionError('rede proibida no teste do job')\n"
        "sys.addaudithook(sem_rede)\n"
        "utils.carregar_dotenv = lambda: None\n"
        "argv = sys.argv[1:]\n"
        "if argv[:2] == ['-m', 'dramamuse.auto_agendar']:\n"
        "    if '--dry-run' in argv:\n"
        "        Path(os.environ['AGENDA_DRY']).write_text(json.dumps(argv))\n"
        "        print(os.environ.get('AGENDA_DRY_SAIDA',\n"
        "              'AGENDARIA s01e21 2026-10-25T21:00:00-03:00'))\n"
        "        sys.exit(0)\n"
        "    Path(os.environ['AGENDA_MARCA']).write_text(json.dumps(argv))\n"
        "    print(os.environ.get('AGENDA_SAIDA', 'AGENDADO s01e21 2026-10-25T21:00:00-03:00'))\n"
        "    sys.exit(int(os.environ.get('AGENDA_RC', '0')))\n"
        "if argv[:2] == ['-m', 'dramamuse.pendentes']:\n"
        "    Path(os.environ['PENDENTES_MARCA']).write_text(json.dumps(argv))\n"
        "    sys.exit(int(os.environ.get('PENDENTES_RC', '0')))\n"
        "if argv[:2] == ['-m', 'dramamuse.turno']:\n"
        "    import runpy\n"
        "    sys.argv = ['dramamuse.turno'] + argv[2:]\n"
        "    runpy.run_module('dramamuse.turno', run_name='__main__')\n"
        "if argv[:1] == ['-c']:\n"
        "    sys.argv = argv[:1] + argv[2:]\n"
        "    exec(compile(argv[1], '<aviso-wrapper>', 'exec'))\n"
        "    sys.exit(0)\n"
        "if argv[:1] == ['-']:\n"
        "    sys.argv = ['-'] + argv[1:]\n"
        "exec(compile(sys.stdin.read(), '<seletor-wrapper>', 'exec'))\n",
        encoding="utf-8")
    python.chmod(0o755)

    cli = binario / "dramamuse"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "Path(os.environ['CLI_MARCA']).write_text(json.dumps(argv))\n"
        "if '--verificar' in argv:\n"
        "    sys.exit(int(os.environ.get('VERIFICAR_RC', '0')))\n"
        "pasta = Path('out') / 's01e21-gerado'\n"
        "pasta.mkdir(parents=True, exist_ok=True)\n"
        "(pasta / 'temporada.json').write_text(json.dumps({'id': 's01e21'}))\n"
        "(pasta / 'short.mp4').write_bytes(b'video')\n"
        "if os.environ.get('GERAR_PUBLICACAO') == '1':\n"
        "    (pasta / 'publicacao.json').write_text(json.dumps({'posts': {}}))\n"
        "sys.exit(int(os.environ.get('GERAR_RC', '0')))\n",
        encoding="utf-8")
    cli.chmod(0o755)

    texto = WRAPPER.read_text(encoding="utf-8")
    texto = texto.replace("APP=/projetos/dramaMuse-prod\n", f'APP="{tmp_path / "app"}"\n')
    texto = texto.replace("exec 9>/tmp/dramamuse.lock\n", f'exec 9>"{tmp_path / "job.lock"}"\n')
    ambiente = {
        "PATH": os.defpath,
        "PYTHONPATH": str(ROOT / "src"),
        "DRAMAMUSE_DADOS": str(dados),
        "DRAMAMUSE_TEMPORADA": str(temporada),
        "DRAMAMUSE_PERFIL": "en_folclore",
        "DRAMAMUSE_ROTEIROS": str(tmp_path / "roteiros-vazio"),
        "DRAMAMUSE_AVISAR": str(avisar),
        "CLI_MARCA": str(marcador_cli),
        "AGENDA_MARCA": str(marcador_agenda),
        "AGENDA_DRY": str(marcador_dry),
        "PENDENTES_MARCA": str(tmp_path / "pendentes.json"),
    }

    def rodar(**variaveis):
        return subprocess.run(["sh", "-c", texto, "job", "noite"], cwd=tmp_path,
                              env={**ambiente, **variaveis}, capture_output=True,
                              text=True, timeout=120)

    return rodar, dados, marcador_cli, marcador_agenda, marcador_dry, log_aviso


@pytest.fixture
def temporada_proxima(tmp_path):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e20.md").write_text("Status: feito\n", encoding="utf-8")
    (pasta / "s01e21.md").write_text("Status: proximo\n", encoding="utf-8")
    return pasta


def test_job_reprovado_nao_agenda_e_avisa(tmp_path, temporada_proxima):
    rodar, dados, cli, agenda, _, log = _wrapper(tmp_path, temporada_proxima)
    resultado = rodar(VERIFICAR_RC="3")
    assert resultado.returncode == 3, resultado.stderr
    assert "FALHA: --verificar reprovou" in resultado.stdout
    assert not agenda.exists()
    avisos = log.read_text(encoding="utf-8")
    assert "dramamuse-avisos" in avisos
    assert "avulso-" in avisos and "nada agendado" in avisos


def test_job_aprovado_agenda_o_episodio_do_turno(tmp_path, temporada_proxima):
    rodar, dados, _, agenda, dry, log = _wrapper(tmp_path, temporada_proxima)
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr
    assert agenda.exists() and not dry.exists()
    argv = json.loads(agenda.read_text())
    assert argv[:2] == ['-m', 'dramamuse.auto_agendar']
    assert argv[2].startswith('out/avulso-')
    assert 'AGENDADO' in resultado.stdout
    assert not log.exists()


def test_job_propaga_falha_do_agendamento(tmp_path, temporada_proxima):
    rodar, _, _, agenda, _, _ = _wrapper(tmp_path, temporada_proxima)
    resultado = rodar(AGENDA_RC="1", AGENDA_SAIDA="FALHA auto agendar: buffer")
    assert resultado.returncode == 1
    assert agenda.exists()
    assert 'FALHA auto agendar' in resultado.stdout


def test_dry_run_avulso_nao_chama_agenda(tmp_path, temporada_proxima):
    rodar, dados, cli, agenda, dry, _ = _wrapper(tmp_path, temporada_proxima)
    resultado = rodar(DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stderr
    assert 'GERAR avulso-' in resultado.stdout
    assert not agenda.exists() and not cli.exists() and not dry.exists()


# --- espera pelo Marcos: fallback ffmpeg e liberacoes remotion ------------------

def _aviso_fake(tmp_path, monkeypatch):
    log = tmp_path / "aviso.log"
    script = tmp_path / "avisar.sh"
    script.write_text(f'#!/bin/sh\nprintf "%s\\t%s\\n" "$1" "$(cat)" >> "{log}"\n',
                      encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(script))
    return log


def test_ffmpeg_aprovado_espera_marcos_e_avisa_uma_vez(tmp_path, buffer, monkeypatch):
    log = _aviso_fake(tmp_path, monkeypatch)
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="ffmpeg")

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is False and rel["esperando"] is True
    assert rel["motivo"] == "fallback_ffmpeg"
    assert buffer.posts == [] and buffer.uploads == 0
    espera = json.loads(Path(pasta, "espera_marcos.json").read_text())
    assert espera["motivo"] == "fallback_ffmpeg"
    assert espera["desde"] == AGORA.isoformat()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    aviso_texto = log.read_text(encoding="utf-8")
    assert "s01e21" in aviso_texto and "fallback_ffmpeg" in aviso_texto
    assert str(Path(pasta).resolve() / "short.mp4") in aviso_texto
    assert str(Path(pasta).resolve() / "prova.jpg") in aviso_texto

    segunda = auto_agendar.agendar(
        pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert segunda["esperando"] is True and segunda["aviso"] is False
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    assert buffer.posts == [] and buffer.uploads == 0


def _liberacoes(out: Path, seguidas: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "liberacoes.json").write_text(
        json.dumps({"seguidas": seguidas, "historico": []}), encoding="utf-8")


def test_remotion_espera_ate_o_minimo_e_depois_agenda(tmp_path, buffer, monkeypatch):
    monkeypatch.delenv(auto_agendar.VARIAVEL_MIN, raising=False)
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    _liberacoes(out, 2)

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["esperando"] is True and rel["motivo"] == "liberacoes_pendentes"
    assert rel["liberacoes_seguidas"] == 2 and rel["minimo"] == 3
    assert buffer.posts == [] and buffer.uploads == 0
    assert Path(pasta, "espera_marcos.json").exists()

    _liberacoes(out, 3)
    rel2 = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel2["ok"] is True and rel2["agendar"] == HOJE
    assert not Path(pasta, "espera_marcos.json").exists()
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]


def test_minimo_zero_agenda_remotion_mas_ffmpeg_continua_esperando(
        tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")
    out = tmp_path / "out"
    remotion = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    ffmpeg = episodio(out, "s01e22-gerado", renderer="ffmpeg")

    rel = auto_agendar.agendar(remotion, agora=AGORA, canais=["youtube"],
                               out=str(out))
    assert rel["ok"] is True and rel["agendar"] == HOJE

    rel2 = auto_agendar.agendar(ffmpeg, agora=AGORA, canais=["youtube"],
                                out=str(out))
    assert rel2["esperando"] is True and rel2["motivo"] == "fallback_ffmpeg"
    assert len(buffer.posts) == 1


def _liberacoes_t2(out: Path, seguidas: int, m4: int = 0) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "liberacoes.json").write_text(json.dumps({
        "seguidas": m4, "historico": [],
        "por_renderer": {"remotion_t2": {"seguidas": seguidas}}}), encoding="utf-8")


def test_t2_espera_minimo_proprio_e_agenda_apos_tres_liberacoes(
        tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_t2")

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["esperando"] is True and rel["motivo"] == "liberacoes_pendentes"
    assert rel["liberacoes_seguidas"] == 0 and rel["minimo"] == 3
    assert buffer.posts == [] and buffer.uploads == 0
    assert Path(pasta, "espera_marcos.json").exists()

    for indice, numero in enumerate((22, 23, 24), start=1):
        ep = episodio(out, f"s01e{numero}-gerado", renderer="remotion_t2")
        dia = AGORA + timedelta(days=indice)
        assert auto_agendar.liberar(
            ep, agora=dia, canais=["youtube"], out=str(out))["ok"] is True

    dados = auto_agendar.ler_liberacoes(str(out))
    assert dados["seguidas"] == 0
    assert dados["por_renderer"]["remotion_t2"]["seguidas"] == 3

    quarto = episodio(out, "s01e25-gerado", renderer="remotion_t2")
    rel4 = auto_agendar.agendar(quarto, agora=AGORA + timedelta(days=4),
                                canais=["youtube"], out=str(out))
    assert rel4["ok"] is True
    assert not Path(quarto, "espera_marcos.json").exists()


def test_t2_minimo_zero_agenda(tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_t2")

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]


def test_liberacoes_remotion_m4_nao_liberam_t2(tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_t2")
    _liberacoes(out, 3)  # contador do remotion_m4 cheio

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["esperando"] is True and rel["motivo"] == "liberacoes_pendentes"
    assert rel["liberacoes_seguidas"] == 0
    assert buffer.posts == []


def test_recusar_t2_zera_so_o_contador_do_t2(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_t2")
    _liberacoes_t2(out, 3, m4=2)

    auto_agendar.recusar(pasta, motivo="gancho fraco", out=str(out))

    dados = json.loads(Path(out, "liberacoes.json").read_text())
    assert dados["seguidas"] == 2
    assert dados["por_renderer"]["remotion_t2"]["seguidas"] == 0
    assert dados["historico"][-1]["acao"] == "recusado"
    assert dados["historico"][-1]["renderer"] == "remotion_t2"


def test_arquivo_antigo_sem_por_renderer_continua_funcionando(tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    out = tmp_path / "out"
    _liberacoes(out, 3)
    m4 = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    t2 = episodio(out, "s01e22-gerado", renderer="remotion_t2")

    dados = auto_agendar.ler_liberacoes(str(out))
    assert dados["seguidas"] == 3 and dados["por_renderer"] == {}

    assert auto_agendar.agendar(
        m4, agora=AGORA, canais=["youtube"], out=str(out))["ok"] is True
    assert auto_agendar.agendar(
        t2, agora=AGORA, canais=["youtube"], out=str(out))["motivo"] == \
        "liberacoes_pendentes"

    (out / "liberacoes.json").write_text(json.dumps({
        "seguidas": 3, "historico": [], "por_renderer": ["lixo"]}), encoding="utf-8")
    assert auto_agendar.ler_liberacoes(str(out))["por_renderer"] == {}


def test_liberar_remotion_publica_remove_espera_e_incrementa(tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_m4")

    assert auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"],
                                out=str(out))["esperando"] is True
    assert Path(pasta, "espera_marcos.json").exists()

    rel = auto_agendar.liberar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert not Path(pasta, "espera_marcos.json").exists()
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    dados = json.loads(Path(out, "liberacoes.json").read_text())
    assert dados["seguidas"] == 1
    assert dados["historico"][-1]["acao"] == "liberado"
    assert dados["historico"][-1]["id"] == "s01e21"


def test_liberar_ffmpeg_agenda_mas_nao_conta(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="ffmpeg")
    assert auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"],
                                out=str(out))["esperando"] is True

    rel = auto_agendar.liberar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert rel["ok"] is True
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    assert not Path(pasta, "espera_marcos.json").exists()
    dados = auto_agendar.ler_liberacoes(str(out))
    assert dados["seguidas"] == 0


def test_recusar_zera_contador_grava_recusa_e_nao_publica(tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    assert auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"],
                                out=str(out))["esperando"] is True
    _liberacoes(out, 5)

    rel = auto_agendar.recusar(pasta, motivo="nao gostei do gancho", out=str(out))

    assert rel["id"] == "s01e21"
    assert json.loads(Path(pasta, "recusado_marcos.json").read_text())["motivo"] == \
        "nao gostei do gancho"
    assert not Path(pasta, "espera_marcos.json").exists()
    assert buffer.posts == [] and buffer.uploads == 0
    dados = json.loads(Path(out, "liberacoes.json").read_text())
    assert dados["seguidas"] == 0
    assert dados["historico"][-1]["acao"] == "recusado"


def test_recusar_recusa_com_agendamento_confirmado(tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    assert auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"],
                                out=str(out))["ok"] is True
    _liberacoes(out, 5)

    with pytest.raises(auto_agendar.RecusaAgenda, match="historico de publicacao"):
        auto_agendar.recusar(pasta, motivo="tarde demais", out=str(out))

    assert not Path(pasta, "recusado_marcos.json").exists()
    assert auto_agendar.ler_liberacoes(str(out))["seguidas"] == 5
    assert auto_agendar.ler_liberacoes(str(out))["historico"] == []


def test_recusar_recusa_com_envio_parcial(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    buffer.falhar.add("instagram")

    with pytest.raises(RuntimeError, match="Buffer recusou"):
        publicar.publicar_episodio(pasta, servicos=["youtube", "instagram"],
                                   agendar=HOJE)
    assert publicar.estado_publicacao(pasta) == "parcial"

    with pytest.raises(auto_agendar.RecusaAgenda, match="historico de publicacao"):
        auto_agendar.recusar(pasta, motivo="desisti", out=str(out))
    assert not Path(pasta, "recusado_marcos.json").exists()
    assert not (out / "liberacoes.json").exists()


def test_recusar_recusa_com_estado_incerto(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    buffer.status = "error"

    with pytest.raises(RuntimeError, match="resultado incerto"):
        publicar.publicar_episodio(pasta, servicos=["youtube"], agendar=HOJE)
    assert publicar.estado_publicacao(pasta) == "incerto"

    with pytest.raises(auto_agendar.RecusaAgenda, match="historico de publicacao"):
        auto_agendar.recusar(pasta, motivo="desisti", out=str(out))
    assert not Path(pasta, "recusado_marcos.json").exists()


def test_recusar_confere_historico_depois_de_liberacao_concluida(tmp_path, buffer):
    """A recusa espera a trava; a liberacao termina antes e o journal ja existe."""
    import threading

    out = tmp_path / "out"
    out.mkdir()
    pasta = episodio(out, "s01e21-gerado")
    resultado: list[BaseException] = []

    def recusar_enquanto_espera():
        try:
            auto_agendar.recusar(pasta, motivo="atrasada", out=str(out))
        except BaseException as exc:  # aparece no assert, nunca some
            resultado.append(exc)

    with auto_agendar._trava_agenda(str(out)):
        thread = threading.Thread(target=recusar_enquanto_espera)
        thread.start()
        # A liberacao termina (journal agendado) enquanto a recusa aguarda a trava.
        publicar.publicar_episodio(pasta, servicos=["youtube"], agendar=HOJE)
    thread.join(30)

    assert len(resultado) == 1
    assert isinstance(resultado[0], auto_agendar.RecusaAgenda)
    assert "historico de publicacao" in str(resultado[0])
    assert not Path(pasta, "recusado_marcos.json").exists()


def test_verificacao_reprovada_nao_cria_espera(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="ffmpeg")
    monkeypatch.setattr(auto_agendar, "_verificar_episodio",
                        lambda _pasta: {"ok": False, "motivos": ["sem juizes"]})

    with pytest.raises(auto_agendar.RecusaAgenda, match="sem juizes"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))

    assert not Path(pasta, "espera_marcos.json").exists()
    assert buffer.posts == [] and buffer.uploads == 0


def test_cli_liberar_e_recusar(tmp_path, buffer, monkeypatch, capsys):
    import sys

    from dramamuse import cli

    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    out = tmp_path / "out"
    remotion = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    ffmpeg = episodio(out, "s01e22-gerado", renderer="ffmpeg")
    for pasta in (remotion, ffmpeg):
        assert auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"],
                                    out=str(out))["esperando"] is True

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--liberar", "--episodio", remotion,
                                      "--out", str(out)])
    cli.main()
    assert "AGENDADO s01e21" in capsys.readouterr().out
    assert auto_agendar.ler_liberacoes(str(out))["seguidas"] == 1

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--recusar", "--episodio", ffmpeg,
                                      "--motivo", "slideshow", "--out", str(out)])
    cli.main()
    assert "RECUSADO s01e22 (slideshow)" in capsys.readouterr().out
    assert auto_agendar.ler_liberacoes(str(out))["seguidas"] == 0
    assert not Path(ffmpeg, "espera_marcos.json").exists()
    assert Path(ffmpeg, "recusado_marcos.json").exists()


def test_job_trata_espera_como_sucesso_do_turno(tmp_path, temporada_proxima):
    rodar, _, _, agenda, _, _ = _wrapper(tmp_path, temporada_proxima)
    resultado = rodar(AGENDA_RC="3",
                      AGENDA_SAIDA="ESPERA_MARCOS avulso-2026-12-04-noite fallback_ffmpeg")
    assert resultado.returncode == 0, resultado.stderr
    assert agenda.exists()
    assert "ESPERA_MARCOS" in resultado.stdout


@pytest.mark.parametrize("valor_env", [None, "0"])
def test_liberar_funciona_com_auto_agendar_desligado_ou_ausente(
        tmp_path, buffer, monkeypatch, capsys, valor_env):
    from dramamuse import cli

    if valor_env is None:
        monkeypatch.delenv(auto_agendar.VARIAVEL, raising=False)
    else:
        monkeypatch.setenv(auto_agendar.VARIAVEL, valor_env)
    assert auto_agendar.ligado() is False
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(auto_agendar, "proximo_horario", lambda **kwargs: HOJE)
    out = tmp_path / "out"
    ep1 = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    ep2 = episodio(out, "s01e22-gerado", renderer="remotion_m4")

    rel = auto_agendar.liberar(ep1, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is True and rel["liberado"] is True and rel["agendar"] == HOJE
    assert auto_agendar.ler_liberacoes(str(out))["seguidas"] == 1

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--liberar", "--episodio", ep2,
                                      "--out", str(out)])
    cli.main()
    assert f"AGENDADO s01e22 {HOJE}" in capsys.readouterr().out
    assert auto_agendar.ler_liberacoes(str(out))["seguidas"] == 2


def test_cli_liberar_e_recusar_sem_out_usam_pasta_pai_em_outro_cwd(
        tmp_path, buffer, monkeypatch, capsys):
    from dramamuse import cli

    monkeypatch.delenv(auto_agendar.VARIAVEL, raising=False)
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    dados_real = tmp_path / "dados-real" / "out"
    outro_cwd = tmp_path / "outro-cwd"
    outro_cwd.mkdir()
    monkeypatch.chdir(outro_cwd)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path / "outro-dados"))

    ocupado = episodio(dados_real, "s01e21-gerado", renderer="remotion_m4")
    journal_legado(ocupado, HOJE)
    ep_liberar = episodio(dados_real, "s01e22-gerado", renderer="remotion_m4")
    ep_recusar = episodio(dados_real, "s01e23-gerado", renderer="ffmpeg")

    real_quando = auto_agendar._quando_agendar

    def quando_agora(pasta, *, out, agora, ocupados=None):
        return real_quando(pasta, out=out, agora=AGORA, ocupados=ocupados)

    monkeypatch.setattr(auto_agendar, "_quando_agendar", quando_agora)

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--liberar", "--episodio", ep_liberar])
    cli.main()
    saida = capsys.readouterr().out
    assert f"AGENDADO s01e22 {AMANHA}" in saida
    assert auto_agendar.ler_liberacoes(str(dados_real))["seguidas"] == 1
    assert not (outro_cwd / "out").exists()

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--recusar", "--episodio", ep_recusar,
                                      "--motivo", "fora do padrao"])
    cli.main()
    assert "RECUSADO s01e23 (fora do padrao)" in capsys.readouterr().out
    assert auto_agendar.ler_liberacoes(str(dados_real))["seguidas"] == 0
    assert Path(ep_recusar, "recusado_marcos.json").exists()
    assert not (outro_cwd / "out").exists()


def test_recusado_bloqueia_agendar_e_turno_mas_liberar_permite(tmp_path, buffer):
    from dramamuse import turno

    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    auto_agendar.recusar(pasta, motivo="gancho fraco", out=str(out))
    assert Path(pasta, "recusado_marcos.json").exists()

    with pytest.raises(auto_agendar.RecusaAgenda, match="recusado"):
        auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert buffer.posts == [] and buffer.uploads == 0

    decisao = turno.decidir(Path(pasta))
    assert decisao.acao is turno.Acao.NADA

    rel = auto_agendar.liberar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert not Path(pasta, "recusado_marcos.json").exists()
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]


def test_espera_reenvia_aviso_quando_primeiro_envio_falha(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado", renderer="ffmpeg")
    falha = tmp_path / "avisar-falha.sh"
    falha.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    falha.chmod(0o755)
    monkeypatch.setenv(aviso.VARIAVEL_SCRIPT, str(falha))

    primeiro = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert primeiro["esperando"] is True and primeiro["aviso"] is False
    espera1 = json.loads(Path(pasta, "espera_marcos.json").read_text(encoding="utf-8"))
    assert espera1["avisado"] is False
    assert espera1["desde"] == AGORA.isoformat()

    log = _aviso_fake(tmp_path, monkeypatch)
    depois = datetime(2026, 10, 24, 18, 0, tzinfo=FUSO)
    segundo = auto_agendar.agendar(pasta, agora=depois, canais=["youtube"], out=str(out))
    assert segundo["esperando"] is True and segundo["aviso"] is True
    espera2 = json.loads(Path(pasta, "espera_marcos.json").read_text(encoding="utf-8"))
    assert espera2["avisado"] is True
    assert espera2["desde"] == AGORA.isoformat()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1

    terceiro = auto_agendar.agendar(pasta, agora=depois, canais=["youtube"], out=str(out))
    assert terceiro["esperando"] is True and terceiro["aviso"] is False
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_liberar_pega_trava_uma_vez_e_serializa_contador(tmp_path, buffer, monkeypatch):
    import contextlib
    import threading

    out = tmp_path / "out"
    pastas = [episodio(out, "s01e21-gerado", renderer="remotion_m4"),
              episodio(out, "s01e22-gerado", renderer="remotion_m4")]
    aquisicoes = []
    trava_real = auto_agendar._trava_agenda

    @contextlib.contextmanager
    def contar_trava(alvo):
        aquisicoes.append(alvo)
        with trava_real(alvo):
            yield

    monkeypatch.setattr(auto_agendar, "_trava_agenda", contar_trava)

    barreira = threading.Barrier(len(pastas))
    erros = []

    def rodar(pasta):
        try:
            barreira.wait(5)
            auto_agendar.liberar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
        except Exception as exc:
            erros.append(exc)

    threads = [threading.Thread(target=rodar, args=(p,)) for p in pastas]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)

    assert erros == []
    assert len(aquisicoes) == 2
    assert auto_agendar.ler_liberacoes(str(out))["seguidas"] == 1
    assert [post["dueAt"] for post in buffer.posts] == [HOJE]


def test_agendar_evita_verified_duplicado_com_recibo_vigente_e_cai_no_fallback(tmp_path, monkeypatch):
    from dramamuse import artifacts

    out = tmp_path / "out"
    p1 = episodio(out, "s01e21-gerado")
    p2 = episodio(out, "s01e22-gerado")
    chamadas, verified_real = [], artifacts.verified
    monkeypatch.setattr(artifacts, "verified", lambda alvo: (chamadas.append(alvo), verified_real(alvo))[1])
    pub = lambda p, servicos=None, agendar=None: [{"servico": "youtube", "dueAt": agendar}]

    # 1) Retorno completo do verificar(): pula artifacts.verified() redundante.
    recibo = json.loads(Path(p1, "verificacao.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(auto_agendar, "_verificar_episodio", lambda _p: recibo)
    rel1 = auto_agendar.agendar(p1, agora=AGORA, canais=["youtube"], publicar_fn=pub, out=str(out))
    assert rel1["ok"] is True and chamadas == []

    # 2) Retorno parcial (stub) ou attempt divergente: ainda chama artifacts.verified().
    monkeypatch.setattr(auto_agendar, "_verificar_episodio", lambda _p: {"ok": True, "motivos": []})
    rel2 = auto_agendar.agendar(p2, agora=AGORA, canais=["youtube"], publicar_fn=pub, out=str(out))
    assert rel2["ok"] is True and len(chamadas) == 1



def test_agendar_le_journals_uma_vez_sob_a_trava(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    chamadas = []
    original = auto_agendar.horarios_ocupados

    def contar(*args, **kwargs):
        chamadas.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(auto_agendar, "horarios_ocupados", contar)

    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"],
                               out=str(out))

    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert len(chamadas) == 1
    assert chamadas[0][1].get("ignorar") == pasta


def test_rotacao_publica_cada_avulso_uma_vez_no_proximo_horario(
        tmp_path, buffer, monkeypatch):
    from collections import Counter
    from dramamuse.roteiros import registro as roteiros
    from dramamuse.templates import registro as videos

    out = tmp_path / "out"
    renderers = dict(dossie="remotion_m4", animado="remotion_t2", ficha="remotion_t3",
                     atlas="remotion_t4", roleta="remotion_t5")
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIRO", raising=False)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", ",".join(renderers))
    monkeypatch.setenv("DRAMAMUSE_ROTEIROS_ROTACAO", "sobreviva,top5,duelo,pesadelo")
    escolhidos = Counter()
    formatos = set()
    pares = set()
    for i in range(20):
        turno = "manha" if i % 2 == 0 else "noite"
        nome = f"avulso-2026-10-{10 + i // 2:02d}-{turno}"
        pasta = str(out / nome)
        video = videos.escolher(str(out), pasta)
        escolha = roteiros.escolher(str(out), pasta, video)
        assert roteiros.escolher(str(out), pasta, video) == escolha
        assert videos.escolher(str(out), pasta) == video
        formato = roteiros.validar_escolha(escolha, template_video=video)
        escolhidos[video] += 1
        formatos.add("r5" if video == "atlas" else formato["template"])
        pares.add((video, formato["template"]))
        episodio_avulso(out, nome, renderer=renderers[video])
        agora = AGORA + timedelta(days=i)
        rel = auto_agendar.agendar(pasta, agora=agora, canais=["youtube"], out=str(out))
        assert rel["ok"] and rel["id"] == nome
        assert buffer.posts[-1]["dueAt"] == rel["agendar"]
    assert escolhidos == dict.fromkeys(renderers, 4)
    assert formatos == {"sobreviva", "top5", "duelo", "pesadelo", "r5"}
    assert pares == {(video, formato) for video in renderers
                     for formato in roteiros.compativeis(video) if formato != "espelho"}
    assert len({post["dueAt"] for post in buffer.posts}) == len(buffer.posts) == 20


@pytest.mark.parametrize("renderer", ["remotion_t3", "remotion_t4", "remotion_t5"])
def test_template_novo_nao_herda_liberacoes_do_dossie(tmp_path, buffer, monkeypatch, renderer):
    out = tmp_path / "out"
    pasta = episodio_avulso(out, "avulso-2026-10-24", renderer=renderer)
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    (out / "liberacoes.json").write_text(json.dumps({"seguidas": 10}))
    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["esperando"] and rel["liberacoes_seguidas"] == 0
    assert not buffer.posts and not buffer.uploads


def test_autorizacao_integrada_dos_cinco_renderers_intercalados(
        tmp_path, buffer, monkeypatch):
    """Tres liberacoes manuais por template, quarto automatico e recusa isolada.

    Os cinco renderers dividem o mesmo `out` e se intercalam em cada rodada:
    cada episodio espera antes da liberacao manual, o contador so avanca para o
    proprio template, o quarto inedito agenda sem espera e a recusa zera apenas
    o contador do template recusado.
    """
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    renderers = ["remotion_m4", "remotion_t2", "remotion_t3",
                 "remotion_t4", "remotion_t5"]
    out = tmp_path / "out"
    dia = 0

    for rodada in range(3):
        for renderer in renderers:
            dia += 1
            agora = AGORA + timedelta(days=dia)
            pasta = episodio_avulso(
                out, f"avulso-{renderer}-r{rodada}", renderer=renderer)
            posts_antes = len(buffer.posts)
            rel = auto_agendar.agendar(pasta, agora=agora, canais=["youtube"],
                                       out=str(out))
            assert rel["ok"] is False and rel["esperando"] is True
            assert rel["motivo"] == "liberacoes_pendentes"
            assert rel["liberacoes_seguidas"] == rodada and rel["minimo"] == 3
            assert Path(pasta, "espera_marcos.json").exists()
            assert len(buffer.posts) == posts_antes

            liberado = auto_agendar.liberar(pasta, agora=agora,
                                            canais=["youtube"], out=str(out))
            assert liberado["ok"] is True and liberado["liberado"] is True
            assert not Path(pasta, "espera_marcos.json").exists()
            assert len(buffer.posts) == posts_antes + 1
            dados = auto_agendar.ler_liberacoes(str(out))
            assert auto_agendar._seguidas_de(dados, renderer) == rodada + 1
        dados = auto_agendar.ler_liberacoes(str(out))
        for renderer in renderers:
            assert auto_agendar._seguidas_de(dados, renderer) == rodada + 1

    for renderer in renderers:
        dia += 1
        quarto = episodio_avulso(
            out, f"avulso-{renderer}-quarto", renderer=renderer)
        posts_antes = len(buffer.posts)
        rel = auto_agendar.agendar(quarto, agora=AGORA + timedelta(days=dia),
                                   canais=["youtube"], out=str(out))
        assert rel["ok"] is True and not rel.get("esperando")
        assert rel["agendar"] is not None
        assert not Path(quarto, "espera_marcos.json").exists()
        assert len(buffer.posts) == posts_antes + 1
        journal = json.loads(Path(quarto, "publicacao.json").read_text())
        assert journal["resumo"] == "agendado"

    esperados = {renderer: 3 for renderer in renderers}
    for renderer in renderers:
        pasta = episodio_avulso(
            out, f"avulso-{renderer}-recusado", renderer=renderer)
        posts_antes = len(buffer.posts)
        auto_agendar.recusar(pasta, motivo=f"recusa {renderer}", out=str(out))
        assert Path(pasta, "recusado_marcos.json").exists()
        assert len(buffer.posts) == posts_antes
        esperados[renderer] = 0
        dados = auto_agendar.ler_liberacoes(str(out))
        for outro in renderers:
            assert auto_agendar._seguidas_de(dados, outro) == esperados[outro]


@pytest.mark.parametrize("renderer", ["remotion_t2", "remotion_t5"])
def test_qa_visual_inconclusivo_exige_revisao_apos_liberacoes(tmp_path, monkeypatch, renderer):
    from dramamuse import auto_agendar as agenda

    monkeypatch.setattr(agenda, "_seguidas_de", lambda *_: 3)
    monkeypatch.setattr(agenda, "minimo_liberacoes", lambda: 3)
    for aprovado in (False, True):
        (tmp_path / "manifesto.json").write_text(json.dumps({
            "renderer": renderer, "metricas": {"estilo_aprovado": aprovado}}))
        espera = agenda._estado_espera(str(tmp_path), str(tmp_path))
        assert espera == (None if aprovado else ("revisao_visual", 3, 3))


# --- um episodio distinto por dia civil de Sao Paulo --------------------------

def test_dois_turnos_do_dia_nao_agendam_dois_episodios(tmp_path, buffer):
    out = tmp_path / "out"
    manha = episodio_avulso(out, "avulso-2026-10-24-manha")
    noite = episodio_avulso(out, "avulso-2026-10-24-noite")

    cedo = datetime(2026, 10, 24, 6, 0, tzinfo=FUSO)
    rel1 = auto_agendar.agendar(manha, agora=cedo, canais=["youtube"], out=str(out))
    assert rel1["ok"] is True and rel1["agendar"] == MANHA_HOJE

    tarde = datetime(2026, 10, 24, 18, 0, tzinfo=FUSO)
    rel2 = auto_agendar.agendar(noite, agora=tarde, canais=["youtube"], out=str(out))
    assert rel2["ok"] is False
    assert rel2["motivo"] == auto_agendar.MOTIVO_DIA_OCUPADO
    assert rel2["agendar"] is None
    assert [p["dueAt"] for p in buffer.posts] == [MANHA_HOJE]
    assert buffer.uploads == 1
    assert not Path(noite, "publicacao.json").exists()
    # A API generica de slots continua escolhendo o proximo horario livre.
    assert auto_agendar.proximo_slot_livre(out=str(out), agora=tarde).isoformat() == HOJE


def test_dia_ocupado_na_liberacao_nao_conta_nem_apaga_espera(
        tmp_path, buffer, monkeypatch):
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")
    out = tmp_path / "out"
    primeiro = episodio(out, "s01e21-gerado", renderer="remotion_m4")
    assert auto_agendar.agendar(
        primeiro, agora=AGORA, canais=["youtube"], out=str(out))["ok"] is True

    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "3")
    esperado = episodio(out, "s01e22-gerado", renderer="remotion_m4")
    espera_rel = auto_agendar.agendar(
        esperado, agora=AGORA, canais=["youtube"], out=str(out))
    assert espera_rel["esperando"] is True
    assert espera_rel["motivo"] == "liberacoes_pendentes"
    assert Path(esperado, "espera_marcos.json").exists()
    antes = Path(esperado, "espera_marcos.json").read_text(encoding="utf-8")

    rel = auto_agendar.liberar(esperado, agora=AGORA, canais=["youtube"],
                               out=str(out))
    assert rel["ok"] is False and rel["motivo"] == auto_agendar.MOTIVO_DIA_OCUPADO
    assert not rel.get("liberado")
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]
    assert buffer.uploads == 1
    assert Path(esperado, "espera_marcos.json").read_text(encoding="utf-8") == antes
    dados = auto_agendar.ler_liberacoes(str(out))
    assert dados["seguidas"] == 0 and dados["historico"] == []
    assert not Path(esperado, "publicacao.json").exists()


def test_dia_civil_de_sao_paulo_conta_horario_utc_do_mesmo_dia(tmp_path, buffer):
    from datetime import timezone

    out = tmp_path / "out"
    ocupado = episodio(out, "s01e21-gerado")
    # 2026-10-25T00:00Z = 2026-10-24 21:00 em Sao Paulo.
    journal_legado(ocupado, "2026-10-25T00:00:00+00:00")
    novo = episodio(out, "s01e22-gerado")
    # 01:00Z do dia 25 ainda e 22:00 do dia 24 em Sao Paulo.
    agora = datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc)

    rel = auto_agendar.agendar(novo, agora=agora, canais=["youtube"], out=str(out))

    assert rel["ok"] is False and rel["motivo"] == auto_agendar.MOTIVO_DIA_OCUPADO
    assert buffer.posts == [] and buffer.uploads == 0


def test_horario_utc_de_amanha_em_sao_paulo_nao_ocupa_hoje(tmp_path, buffer):
    from datetime import timezone

    out = tmp_path / "out"
    amanha = episodio(out, "s01e21-gerado")
    # 2026-10-25T03:30Z = 2026-10-25 00:30 em Sao Paulo (dia seguinte).
    journal_legado(amanha, "2026-10-25T03:30:00+00:00")
    novo = episodio(out, "s01e22-gerado")
    agora = datetime(2026, 10, 24, 13, 0, tzinfo=timezone.utc)  # 10:00 SP

    rel = auto_agendar.agendar(novo, agora=agora, canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE]


def test_retirada_do_episodio_libera_o_dia_para_outro(tmp_path, buffer):
    out = tmp_path / "out"
    primeiro = episodio(out, "s01e21-gerado")
    segundo = episodio(out, "s01e22-gerado")
    assert auto_agendar.agendar(
        primeiro, agora=AGORA, canais=["youtube"], out=str(out))["ok"] is True
    assert auto_agendar.agendar(
        segundo, agora=AGORA, canais=["youtube"], out=str(out))["motivo"] == \
        auto_agendar.MOTIVO_DIA_OCUPADO

    Path(primeiro, "publicacao.json").write_text(json.dumps({"operacoes": [{
        "intencao": {"schedule": HOJE},
        "destinos": {"youtube": {"estado": {"tipo": "retirado"}}}}]}),
        encoding="utf-8")

    rel = auto_agendar.agendar(segundo, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is True and rel["agendar"] == HOJE
    assert [p["dueAt"] for p in buffer.posts] == [HOJE, HOJE]


def test_historico_ilegivel_no_dia_bloqueia_antes_do_upload(tmp_path, buffer):
    out = tmp_path / "out"
    estragado = out / "s01e21-gerado"
    estragado.mkdir(parents=True)
    (estragado / "temporada.json").write_text(json.dumps({"id": "s01e21"}),
                                             encoding="utf-8")
    Path(estragado, "publicacao.json").write_text("{nao e json", encoding="utf-8")
    novo = episodio(out, "s01e22-gerado")

    with pytest.raises(auto_agendar.RecusaAgenda, match="ilegivel"):
        auto_agendar.agendar(novo, agora=AGORA, canais=["youtube"], out=str(out))
    assert buffer.posts == [] and buffer.uploads == 0
    assert not Path(novo, "publicacao.json").exists()


def test_retomada_do_mesmo_id_preparado_nao_e_bloqueada_pelo_proprio_journal(
        tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = episodio(out, "s01e21-gerado")
    _host_fora(monkeypatch)
    with pytest.raises(RuntimeError, match="Cloudinary indisponivel"):
        publicar.publicar_episodio(pasta, servicos=["youtube"], agendar=HOJE)
    assert auto_agendar.horarios_ocupados(str(out), ignorar=pasta) == {}

    _host_ok(monkeypatch, buffer)
    rel = auto_agendar.agendar(pasta, agora=AGORA, canais=["youtube"], out=str(out))
    assert rel["ok"] is True and rel["agendar"] == HOJE
