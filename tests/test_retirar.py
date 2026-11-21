"""Retirada de episodio agendado no Buffer: journal `retirado`, sem rede.

O Buffer falso e o de `test_publicar` (`_graphql` trocado), com o `deletePost`
respondendo `DeletePostSuccess` ou `VoidMutationError`. Nenhum teste abre socket.
"""
import json
from datetime import datetime

import pytest

from dramamuse import auto_agendar, cli, publicar
from test_publicar import BufferFalso, _pasta_verificada

FUSO = publicar.FUSO_PADRAO
FUTURO = "2099-12-01T21:00:00-03:00"
PASSADO = "2020-01-01T21:00:00-03:00"
MOTIVO = "saiu do ar por decisao editorial"


class BufferRetirada(BufferFalso):
    """BufferFalso + deletePost; anota cada ID apagado e permite recusar."""

    def __init__(self):
        super().__init__()
        self.deletes = []
        self.recusar_delete = set()
        self.falhar_delete = False

    def graphql(self, token, query, variaveis=None):
        if "deletePost" in query:
            post_id = variaveis["input"]["id"]
            self.deletes.append(post_id)
            if self.falhar_delete:
                raise ConnectionError("rede caiu no deletePost")
            servico = post_id.removeprefix("p-")
            if servico in self.recusar_delete:
                return {"deletePost": {"message": f"{servico} nao pode ser apagado"}}
            return {"deletePost": {"id": post_id}}
        return super().graphql(token, query, variaveis)


@pytest.fixture
def buffer(monkeypatch):
    falso = BufferRetirada()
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


def _agendado(out, nome="avulso-2026-11-21-manha", quando=FUTURO):
    """Pasta verificada com os 3 posts confirmados no Buffer falso."""
    pasta = out / nome
    pasta.mkdir(parents=True, exist_ok=True)
    _pasta_verificada(pasta)
    publicar.publicar_episodio(str(pasta), agendar=quando)
    return pasta


def _journal(pasta):
    return json.loads((pasta / "publicacao.json").read_text(encoding="utf-8"))


# --- feliz caminho -------------------------------------------------------------

def test_retira_os_tres_destinos_e_libera_o_horario(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    assert set(auto_agendar.horarios_ocupados(str(out))) == {datetime.fromisoformat(FUTURO)}

    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    # o journal em disco e gravado com sort_keys: destinos em ordem alfabetica
    assert [r["servico"] for r in retirados] == ["instagram", "tiktok", "youtube"]
    assert [r["post_id"] for r in retirados] == ["p-instagram", "p-tiktok", "p-youtube"]
    assert sorted(buffer.deletes) == ["p-instagram", "p-tiktok", "p-youtube"]
    gravado = _journal(pasta)
    assert gravado["resumo"] == "retirado"
    for servico in ("youtube", "instagram", "tiktok"):
        estado = gravado["operacoes"][0]["destinos"][servico]["estado"]
        assert estado["tipo"] == "retirado"
        assert estado["post_id"] == f"p-{servico}"
        assert estado["motivo"] == MOTIVO
        assert estado["retirado_em"]
    assert publicar.estado_publicacao(str(pasta)) == "retirado"
    assert auto_agendar.horarios_ocupados(str(out)) == {}
    from dramamuse.journal_publicacao import Journal
    assert Journal(str(pasta)).pending() is False


def test_retira_mesmo_com_a_politica_do_verificador_mudada(tmp_path, buffer, monkeypatch):
    # 21/11: o deploy mudou a politica do verificador e o avulso-2026-11-21-manha
    # deixou de ter recibo vigente; retirar apaga pelo ID e nao pode exigir o recibo.
    out = tmp_path / "out"
    pasta = _agendado(out)
    from dramamuse import artifacts
    monkeypatch.setattr(artifacts, "verifier_policy", lambda: {"mudou": True})
    with pytest.raises(RuntimeError, match="verifier policy changed"):
        artifacts.verified(str(pasta))

    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert len(retirados) == 3
    assert _journal(pasta)["resumo"] == "retirado"


def test_retirar_recusa_canal_do_ambiente_diferente_do_journal(tmp_path, buffer, monkeypatch):
    pasta = _agendado(tmp_path / "out")
    monkeypatch.setenv("BUFFER_CHANNEL_TIKTOK", "outro-canal")
    with pytest.raises(RuntimeError, match="destino de publicacao mudou"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []


def test_mistura_retirado_e_confirmado_e_parcial_e_nao_pendente(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    from dramamuse.journal_publicacao import Journal

    journal = Journal(str(pasta))
    journal.retired("instagram", "p-instagram", MOTIVO)

    assert _journal(pasta)["resumo"] == "parcial"
    assert journal.pending() is False
    assert auto_agendar.horarios_ocupados(str(out))  # os outros dois ainda ocupam


def test_segunda_retirada_nao_chama_delete_post_de_novo(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    publicar.retirar_publicacao(str(pasta), MOTIVO)
    antes = (pasta / "publicacao.json").read_text(encoding="utf-8")

    assert publicar.retirar_publicacao(str(pasta), MOTIVO) == []

    assert len(buffer.deletes) == 3
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes


# --- recusas antes de apagar ---------------------------------------------------

def test_horario_passado_recusa_sem_chamar_a_api(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out, quando=PASSADO)
    buffer.deletes.clear()

    with pytest.raises(RuntimeError, match="ja passou"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert buffer.deletes == []
    assert publicar.estado_publicacao(str(pasta)) == "agendado"


@pytest.mark.parametrize("tipo", ["incerto", "preparado"])
def test_destino_pendente_exige_reconciliacao(tmp_path, buffer, tipo):
    out = tmp_path / "out"
    pasta = _agendado(out)
    caminho = pasta / "publicacao.json"
    dado = _journal(pasta)
    dado["operacoes"][0]["destinos"]["instagram"]["estado"] = (
        {"tipo": "incerto", "motivo": "sem prova"} if tipo == "incerto"
        else {"tipo": "preparado"})
    caminho.write_text(json.dumps(dado), encoding="utf-8")
    buffer.deletes.clear()

    with pytest.raises(RuntimeError, match="reconciliacao"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert buffer.deletes == []
    assert _journal(pasta)["operacoes"][0]["destinos"]["youtube"]["estado"]["tipo"] == "confirmado"


@pytest.mark.parametrize("conteudo", [None, {"posts": {"youtube": {"id": "p1"}}}])
def test_journal_ausente_ou_legado_recusa(tmp_path, buffer, conteudo):
    pasta = tmp_path / "out" / "avulso-2026-11-21-manha"
    pasta.mkdir(parents=True)
    if conteudo is not None:
        (pasta / "publicacao.json").write_text(json.dumps(conteudo), encoding="utf-8")

    with pytest.raises(RuntimeError, match="legado"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert buffer.deletes == []


def test_retirada_exige_motivo(tmp_path):
    with pytest.raises(RuntimeError, match="motivo"):
        publicar.retirar_publicacao(str(tmp_path), "   ")


# --- falhas no deletePost ------------------------------------------------------

def test_recusa_explicita_do_buffer_nao_muda_o_destino_e_sobe(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.recusar_delete = {"instagram"}  # primeiro destino do journal (sort_keys)

    with pytest.raises(RuntimeError, match="nao pode ser apagado"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    destinos = _journal(pasta)["operacoes"][0]["destinos"]
    assert [destinos[s]["estado"]["tipo"] for s in ("youtube", "instagram", "tiktok")] == [
        "confirmado", "confirmado", "confirmado"]
    assert buffer.deletes == ["p-instagram"]

    buffer.recusar_delete = set()
    assert [r["servico"] for r in publicar.retirar_publicacao(str(pasta), MOTIVO)] == [
        "instagram", "tiktok", "youtube"]


def test_falha_de_rede_vira_incerto(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.falhar_delete = True

    with pytest.raises(RuntimeError, match="deletePost sem conclusao"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    estado = _journal(pasta)["operacoes"][0]["destinos"]["instagram"]["estado"]
    assert estado["tipo"] == "incerto"
    assert estado["post_id"] == "p-instagram"
    assert publicar.estado_publicacao(str(pasta)) == "incerto"


# --- CLI -----------------------------------------------------------------------

def test_cli_retirar_imprime_cada_destino(tmp_path, buffer, monkeypatch, capsys):
    out = tmp_path / "out"
    pasta = _agendado(out)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--retirar", "--episodio", str(pasta),
                                     "--motivo", MOTIVO])

    cli.main()

    saida = capsys.readouterr().out
    for servico in ("youtube", "instagram", "tiktok"):
        assert f"RETIRADO {pasta.name} {servico} p-{servico}" in saida
    assert publicar.estado_publicacao(str(pasta)) == "retirado"


def test_cli_retirar_horario_passado_sai_1(tmp_path, buffer, monkeypatch, capsys):
    out = tmp_path / "out"
    pasta = _agendado(out, quando=PASSADO)
    buffer.deletes.clear()
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--retirar", "--episodio", str(pasta),
                                     "--motivo", MOTIVO])

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert erro.value.code == 1
    assert "FALHA retirar:" in capsys.readouterr().out
    assert buffer.deletes == []


def test_cli_retirar_sem_motivo_nao_chama_a_api(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.deletes.clear()
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--retirar", "--episodio", str(pasta)])

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert erro.value.code not in (0, None)
    assert buffer.deletes == []


# --- job diario ----------------------------------------------------------------

def test_wrapper_com_journal_retirado_imprime_ja_retirado(tmp_path):
    from test_auto_agendar import _wrapper
    from test_wrapper_2030 import _journal_publicado, id_do_dia

    rodar, dados, cli_marca, agenda, _, _ = _wrapper(tmp_path, tmp_path / "temporada")
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "publicacao.json").write_text(
        json.dumps(_journal_publicado("retirado")), encoding="utf-8")

    resultado = rodar()

    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    assert "JA_RETIRADO: nada a fazer" in resultado.stdout
    assert not agenda.exists()
    assert not cli_marca.exists()
