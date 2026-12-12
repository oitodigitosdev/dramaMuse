"""Retirada de episodio agendado no Buffer: journal `retirado`, sem rede.

O Buffer falso e o de `test_publicar` (`_graphql` trocado), com query `Post` e
`deletePost` respondendo `DeletePostSuccess` ou `VoidMutationError`. Nenhum teste
abre socket.
"""
import json
import multiprocessing
import threading
import time
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
import requests

from dramamuse import auto_agendar, cli, publicar
from test_publicar import BufferFalso, CANAIS, _pasta_verificada

FUSO = publicar.FUSO_PADRAO
FUTURO = "2099-12-01T21:00:00-03:00"
PASSADO = "2020-01-01T21:00:00-03:00"
MOTIVO = "saiu do ar por decisao editorial"


def _raise_http_401():
    resp = requests.Response()
    resp.status_code = 401
    raise requests.HTTPError("401 Client Error: Unauthorized", response=resp)


class BufferRetirada(BufferFalso):
    """BufferFalso + query Post + deletePost; anota consultas e exclusoes."""

    def __init__(self):
        super().__init__()
        self.remotos = {}
        self.queries = []
        self.deletes = []
        self.recusar_delete = set()
        self.falhar_delete = False
        self.falhar_consulta = set()
        self.not_found_graphql = set()
        self.erro_void_not_found = set()
        self.http_401_em = set()
        self.ao_deletar = None

    def graphql(self, token, query, variaveis=None):
        if "organizations" in query and "organizations" in self.http_401_em:
            _raise_http_401()
        if "channels" in query and "channels" in self.http_401_em:
            _raise_http_401()
        if "post(input:" in query:
            post_id = variaveis["input"]["id"]
            self.queries.append(post_id)
            if "post" in self.http_401_em:
                _raise_http_401()
            servico = post_id.removeprefix("p-")
            if self.falhar_consulta is True or (
                    isinstance(self.falhar_consulta, set) and servico in self.falhar_consulta):
                raise ConnectionError("rede caiu no consultar_post")
            if post_id in self.not_found_graphql:
                raise publicar.BufferPostNaoEncontrado("Buffer GraphQL: [{'message': 'Post not found'}]")
            return {"post": dict(self.remotos[post_id]) if post_id in self.remotos else None}
        if "deletePost" in query:
            post_id = variaveis["input"]["id"]
            self.deletes.append(post_id)
            if self.ao_deletar is not None:
                self.ao_deletar(post_id)
            if "deletePost" in self.http_401_em:
                _raise_http_401()
            servico = post_id.removeprefix("p-")
            if self.falhar_delete is True or (
                    isinstance(self.falhar_delete, set) and servico in self.falhar_delete):
                raise ConnectionError("rede caiu no deletePost")
            if servico in self.recusar_delete:
                return {"deletePost": {"message": f"{servico} nao pode ser apagado"}}
            if servico in self.erro_void_not_found:
                return {"deletePost": {"message": "Post not found"}}
            self.remotos.pop(post_id, None)
            return {"deletePost": {"id": post_id}}
        dado = super().graphql(token, query, variaveis)
        if "createPost" in query and isinstance(dado.get("createPost"), dict) and "post" in dado["createPost"]:
            entrada = variaveis["input"]
            servico = next(iter(entrada["metadata"]))
            post = dado["createPost"]["post"]
            self.remotos[post["id"]] = {
                "id": post["id"],
                "channelId": entrada["channelId"],
                "channelService": servico,
                "status": post["status"],
                "dueAt": post.get("dueAt"),
            }
        return dado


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


def _agendado(out, nome="avulso-2026-11-21-manha", quando=FUTURO, perfil="en_folclore", rascunho=False):
    """Pasta verificada com os 3 posts confirmados no Buffer falso."""
    pasta = out / nome
    pasta.mkdir(parents=True, exist_ok=True)
    _pasta_verificada(pasta, perfil=perfil)
    if rascunho:
        publicar.publicar_episodio(str(pasta), rascunho=True)
    else:
        # Historico: cria com o relogio uma hora antes do alvo, sem olhar o
        # relogio real; a retirada depois usa o relogio real e ve o horario.
        alvo = datetime.fromisoformat(quando.replace("Z", "+00:00"))
        with patch.object(publicar, "_agora", lambda: alvo - timedelta(hours=1)):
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
    assert buffer.queries == ["p-instagram", "p-tiktok", "p-youtube"]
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


@pytest.mark.parametrize("conteudo", [None, "{quebrado"])
def test_verificacao_json_ausente_ou_quebrado_retira_normalmente(tmp_path, buffer, monkeypatch, capsys, conteudo):
    out = tmp_path / "out"
    pasta = _agendado(out)
    recibo = pasta / "verificacao.json"
    if conteudo is None:
        recibo.unlink()
    else:
        recibo.write_text(conteudo, encoding="utf-8")

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--retirar", "--episodio", str(pasta),
                                     "--motivo", MOTIVO])
    cli.main()

    assert _journal(pasta)["resumo"] == "retirado"
    assert "RETIRADO" in capsys.readouterr().out


def test_retira_modelado_sem_verificacao_json(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out, perfil="en_modelado")
    (pasta / "verificacao.json").unlink()

    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert len(retirados) == 3
    assert _journal(pasta)["resumo"] == "retirado"


def test_canal_desconectado_nao_impede_retirar(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.canais = [dict(c, isDisconnected=(c["id"] == "ig1")) for c in CANAIS]

    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert len(retirados) == 3
    assert _journal(pasta)["resumo"] == "retirado"


def test_retirar_recusa_canal_do_ambiente_diferente_do_journal(tmp_path, buffer, monkeypatch):
    pasta = _agendado(tmp_path / "out")
    monkeypatch.setenv("BUFFER_CHANNEL_TIKTOK", "outro-canal")
    with pytest.raises(RuntimeError, match="destino de publicacao mudou"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []


def test_mistura_retirado_e_confirmado_e_parcial_e_pendente(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    from dramamuse.journal_publicacao import Journal

    journal = Journal(str(pasta))
    journal.retired("instagram", "p-instagram", MOTIVO)

    assert _journal(pasta)["resumo"] == "parcial"
    assert journal.pending() is True
    assert auto_agendar.horarios_ocupados(str(out))  # os outros dois ainda ocupam


def test_summary_retirado_mais_preparado_e_parcial_e_nao_reagenda(tmp_path, buffer, monkeypatch):
    from dramamuse.journal_publicacao import Journal

    monkeypatch.setenv("DRAMAMUSE_AUTO_AGENDAR", "1")
    out = tmp_path / "out"
    pasta = out / "avulso-2026-11-21-manha"
    pasta.mkdir(parents=True)
    _pasta_verificada(pasta)
    (pasta / "roteiro.json").write_text(json.dumps({
        "avulso": True, "id": "avulso-2026-11-21-manha",
        "metadados": {"titulo_post": "Titulo", "descricao": "Desc", "hashtags": ["#a"]},
    }), encoding="utf-8")
    from test_publicar import _refresh_receipt
    _refresh_receipt(pasta)

    journal = Journal(str(pasta))
    intention = {
        "organization": "org1",
        "bundle_id": "b1",
        "short_sha256": "a" * 64,
        "perfil": "en_folclore",
        "receipt_sha256": "b" * 64,
        "destinations": {"youtube": "yt1", "instagram": "ig1", "tiktok": "tt1"},
        "schedule": FUTURO,
        "draft": False,
        "templates": {s: {"text": "x"} for s in ("youtube", "instagram", "tiktok")},
    }
    journal.prepare(intention)
    journal.attempting("instagram", {"text": "x"}, action="create")
    journal.confirmed(
        "instagram",
        {"id": "p-instagram", "canal": "ig1", "estado_editorial": "agendado", "dueAt": FUTURO},
    )
    journal.retired("instagram", "p-instagram", MOTIVO)

    gravado = _journal(pasta)
    assert gravado["resumo"] == "parcial"
    assert publicar.estado_publicacao(str(pasta)) == "parcial"
    assert Journal(str(pasta)).pending() is True
    with pytest.raises(auto_agendar.RecusaAgenda, match="historico"):
        auto_agendar.agendar(str(pasta), out=str(out))


def test_segunda_retirada_nao_chama_delete_post_de_novo(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    publicar.retirar_publicacao(str(pasta), MOTIVO)
    antes = (pasta / "publicacao.json").read_text(encoding="utf-8")

    assert publicar.retirar_publicacao(str(pasta), MOTIVO) == []

    assert len(buffer.deletes) == 3
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes


# --- recusa de republicacao ----------------------------------------------------

def test_publicar_depois_de_retirar_recusa(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    publicar.retirar_publicacao(str(pasta), MOTIVO)
    antes = (pasta / "publicacao.json").read_text(encoding="utf-8")
    posts_antes = len(buffer.posts)

    with pytest.raises(RuntimeError, match="publicacao retirada"):
        publicar.publicar_episodio(str(pasta), agendar=FUTURO)
    with pytest.raises(RuntimeError, match="publicacao retirada"):
        publicar.publicar_episodio(str(pasta), agendar="2099-12-02T21:00:00-03:00")

    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes
    assert len(buffer.posts) == posts_antes


def test_publicar_depois_de_retirada_parcial_recusa(tmp_path, buffer):
    from dramamuse.journal_publicacao import Journal

    out = tmp_path / "out"
    pasta = _agendado(out)
    Journal(str(pasta)).retired("instagram", "p-instagram", MOTIVO)

    with pytest.raises(RuntimeError, match="publicacao retirada"):
        publicar.publicar_episodio(str(pasta), servicos=["youtube"], agendar=FUTURO)


def test_agendar_rascunho_retirado_recusa_dizendo_retirado(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out, rascunho=True)
    publicar.retirar_publicacao(str(pasta), MOTIVO)

    with pytest.raises(RuntimeError, match="retirado") as exc_pub:
        publicar.publicar_episodio(str(pasta), agendar=FUTURO)
    assert "incerto" not in str(exc_pub.value)

    with pytest.raises(RuntimeError, match="retirado") as exc_draft:
        publicar.agendar_rascunho(str(pasta), ["youtube"], FUTURO)
    assert "incerto" not in str(exc_draft.value)


# --- recusas antes de apagar ---------------------------------------------------

def test_horario_passado_recusa_sem_chamar_a_api(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out, quando=PASSADO)
    buffer.deletes.clear()

    with pytest.raises(RuntimeError, match="ja passou"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert buffer.deletes == []
    assert publicar.estado_publicacao(str(pasta)) == "agendado"


def test_post_no_ar_sem_dueat_recusa(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out, rascunho=True)
    caminho = pasta / "publicacao.json"
    dado = _journal(pasta)
    dado["operacoes"][0]["destinos"]["instagram"]["estado"]["post"]["estado_editorial"] = "no_ar"
    dado["operacoes"][0]["destinos"]["instagram"]["estado"]["post"]["dueAt"] = None
    caminho.write_text(json.dumps(dado), encoding="utf-8")
    buffer.deletes.clear()

    with pytest.raises(RuntimeError, match="no ar"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert buffer.deletes == []
    assert buffer.queries == []


def test_rascunho_agendado_com_agendamento_dueat_passado_recusa(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out, rascunho=True)
    caminho = pasta / "publicacao.json"
    dado = _journal(pasta)
    dado["operacoes"][0]["destinos"]["youtube"]["agendamento"] = {
        "dueAt": PASSADO, "post_id": "p-youtube", "wire_sha256": "a" * 64,
    }
    caminho.write_text(json.dumps(dado), encoding="utf-8")

    with pytest.raises(RuntimeError, match="ja passou"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []


def test_nao_rascunho_sem_horario_verificavel_falha_fechado(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    caminho = pasta / "publicacao.json"
    dado = _journal(pasta)
    op = dado["operacoes"][0]
    op["intencao"]["schedule"] = None
    op["intencao_sha256"] = __import__("dramamuse.artifacts", fromlist=["digest"]).digest(op["intencao"])
    op["destinos"]["instagram"]["estado"]["post"]["dueAt"] = None
    caminho.write_text(json.dumps(dado), encoding="utf-8")

    with pytest.raises(RuntimeError, match="ausente ou nao verificavel"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []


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


def test_token_org_errado_e_401_recusam_sem_mutar(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = _agendado(out)
    antes = (pasta / "publicacao.json").read_text(encoding="utf-8")

    # 1) Org remota diferente da do journal (sem BUFFER_ORG)
    buffer.orgs = ["org-errada"]
    with pytest.raises(RuntimeError, match="organizacao"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.queries == [] and buffer.deletes == []
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes
    buffer.orgs = ["org1"]

    # 2) Token nao enxerga os canais da org
    buffer.canais = []
    with pytest.raises(RuntimeError, match="unique organization"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.queries == [] and buffer.deletes == []
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes
    buffer.canais = CANAIS

    # 3) HTTP 401 na validacao inicial (organizations) nao muta o journal
    buffer.http_401_em = {"organizations"}
    with pytest.raises(RuntimeError, match="401"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.queries == [] and buffer.deletes == []
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes

    # 4) HTTP 401 no consultar_post antes de qualquer deletePost nao marca incerto
    buffer.http_401_em = {"post"}
    with pytest.raises(RuntimeError, match="401"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes


def test_post_canal_divergente_no_journal_recusa(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    caminho = pasta / "publicacao.json"
    dado = _journal(pasta)
    dado["operacoes"][0]["destinos"]["instagram"]["estado"]["post"]["canal"] = "ig-outro"
    caminho.write_text(json.dumps(dado), encoding="utf-8")

    with pytest.raises(RuntimeError, match="canal"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []


def test_consultar_post_sent_ou_canal_divergente_recusa_antes_de_deletar(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    antes = (pasta / "publicacao.json").read_text(encoding="utf-8")

    buffer.remotos["p-instagram"]["status"] = "sent"
    with pytest.raises(RuntimeError, match="sent"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes

    buffer.remotos["p-instagram"]["status"] = "scheduled"
    buffer.remotos["p-instagram"]["channelId"] = "ig-errado"
    with pytest.raises(RuntimeError, match="canal remoto"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes


# --- ausencia remota e retomada de falhas --------------------------------------

def test_post_ja_ausente_no_buffer_marca_retirado_e_segue(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.remotos.pop("p-instagram")  # consulta devolve post: None
    buffer.not_found_graphql = {"p-tiktok"}  # consulta devolve GraphQL Post not found

    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert [r["servico"] for r in retirados] == ["instagram", "tiktok", "youtube"]
    assert buffer.deletes == ["p-youtube"]
    assert _journal(pasta)["resumo"] == "retirado"


def test_erro_rede_na_consulta_nao_marca_retirado_nem_incerto(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.falhar_consulta = {"instagram"}

    with pytest.raises(RuntimeError, match="rede caiu no consultar_post"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert buffer.deletes == []
    assert _journal(pasta)["operacoes"][0]["destinos"]["instagram"]["estado"]["tipo"] == "confirmado"


def test_falha_no_segundo_canal_grava_tentando_e_retoma_presente_ou_ausente(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    estados_no_delete = []

    def observar_disco(post_id):
        if post_id == "p-tiktok":
            estados_no_delete.append(
                _journal(pasta)["operacoes"][0]["destinos"]["tiktok"]["estado"]["tipo"]
            )

    buffer.ao_deletar = observar_disco
    buffer.falhar_delete = {"tiktok"}

    with pytest.raises(RuntimeError, match="deletePost sem conclusao"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert estados_no_delete == ["tentando"]
    destinos = _journal(pasta)["operacoes"][0]["destinos"]
    assert destinos["instagram"]["estado"]["tipo"] == "retirado"
    assert destinos["tiktok"]["estado"]["tipo"] == "incerto"
    assert destinos["tiktok"]["estado"]["post_id"] == "p-tiktok"
    assert destinos["tiktok"]["tentativas"][-1]["acao"] == "delete"
    assert destinos["youtube"]["estado"]["tipo"] == "confirmado"

    # Retomada com erro de rede na consulta mantem tiktok incerto e nao apaga youtube
    buffer.falhar_delete = False
    buffer.falhar_consulta = {"tiktok"}
    with pytest.raises(RuntimeError, match="rede caiu"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert _journal(pasta)["operacoes"][0]["destinos"]["tiktok"]["estado"]["tipo"] == "incerto"
    assert _journal(pasta)["operacoes"][0]["destinos"]["youtube"]["estado"]["tipo"] == "confirmado"

    # Retomada quando tiktok ja sumiu remotamente: marca retirado e segue para youtube
    buffer.falhar_consulta = set()
    buffer.remotos.pop("p-tiktok")
    buffer.deletes.clear()
    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert [r["servico"] for r in retirados] == ["tiktok", "youtube"]
    assert buffer.deletes == ["p-youtube"]
    assert _journal(pasta)["resumo"] == "retirado"


def test_retomada_de_incerto_quando_post_ainda_esta_agendado_apaga(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.falhar_delete = {"tiktok"}

    with pytest.raises(RuntimeError, match="deletePost sem conclusao"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)

    buffer.falhar_delete = False
    buffer.deletes.clear()
    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert [r["servico"] for r in retirados] == ["tiktok", "youtube"]
    assert buffer.deletes == ["p-tiktok", "p-youtube"]
    assert _journal(pasta)["resumo"] == "retirado"


def test_void_mutation_not_found_reconciliado_pela_consulta(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    buffer.erro_void_not_found = {"instagram"}

    def apagar_antes_do_void(post_id):
        if post_id == "p-instagram":
            buffer.remotos.pop("p-instagram", None)

    buffer.ao_deletar = apagar_antes_do_void
    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert [r["servico"] for r in retirados] == ["instagram", "tiktok", "youtube"]
    assert _journal(pasta)["resumo"] == "retirado"


def test_journal_v2_com_intencao_legacy_recusa(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    caminho = pasta / "publicacao.json"
    dado = _journal(pasta)
    op = dado["operacoes"][0]
    op["intencao"]["legacy"] = True
    op["intencao_sha256"] = __import__("dramamuse.artifacts", fromlist=["digest"]).digest(op["intencao"])
    caminho.write_text(json.dumps(dado), encoding="utf-8")

    with pytest.raises(RuntimeError, match="legad"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert buffer.deletes == []


def test_graphql_real_not_found_vs_http_401(tmp_path, monkeypatch):
    out = tmp_path / "out"
    pasta = out / "avulso-2026-11-21-manha"
    pasta.mkdir(parents=True)
    _pasta_verificada(pasta)
    for k, v in {"DRAMAMUSE_PERFIL": "en_folclore", "BUFFER_API_KEY": "fake",
                 "BUFFER_CHANNEL_YOUTUBE": "yt1",
                 "BUFFER_CHANNEL_INSTAGRAM": "ig1",
                 "BUFFER_CHANNEL_TIKTOK": "tt1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BUFFER_ORG", raising=False)
    monkeypatch.setattr(publicar, "_host_verified",
                        lambda path, sha: publicar.HostedMedia(sha, "v1", "https://cdn/x.mp4"))

    falso = BufferRetirada()
    with monkeypatch.context() as m:
        m.setattr(publicar, "_graphql", falso.graphql)
        publicar.publicar_episodio(str(pasta), agendar=FUTURO)

    def resp_json(status, payload):
        r = requests.Response()
        r.status_code = status
        r._content = json.dumps(payload).encode("utf-8")
        r.headers["Content-Type"] = "application/json"
        return r

    # 1) HTTP 401 no _graphql real recusa sem mutar o journal
    monkeypatch.setattr(publicar, "executar_http",
                        lambda *a, **k: resp_json(401, {"error": "unauthorized"}))
    antes = (pasta / "publicacao.json").read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="401"):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert (pasta / "publicacao.json").read_text(encoding="utf-8") == antes

    # 2) GraphQL 200 com Post not found na query marca retirado em todos
    def fake_http(fn, url, **kwargs):
        query = kwargs["json"]["query"]
        if "organizations" in query:
            return resp_json(200, {"data": {"account": {"organizations": [{"id": "org1"}]}}})
        if "channels" in query:
            return resp_json(200, {"data": {"channels": CANAIS}})
        if "post(input:" in query:
            return resp_json(200, {"data": {"post": None}, "errors": [{"message": "Post not found"}]})
        pytest.fail(f"nao deveria chamar deletePost: {query}")

    monkeypatch.setattr(publicar, "executar_http", fake_http)
    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert len(retirados) == 3
    assert _journal(pasta)["resumo"] == "retirado"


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


# --- lock da agenda ------------------------------------------------------------

def test_lock_da_agenda_tomado_faz_retirar_esperar(tmp_path, buffer):
    out = tmp_path / "out"
    pasta = _agendado(out)
    ctx = multiprocessing.get_context("fork")
    entrou, soltar = ctx.Event(), ctx.Event()

    def segurar_agenda():
        with auto_agendar._trava_agenda(str(out)):
            entrou.set()
            assert soltar.wait(10)

    detentor = ctx.Process(target=segurar_agenda)
    detentor.start()
    assert entrou.wait(5)

    erros = []
    resultado = []

    def rodar_retirada():
        try:
            resultado.append(publicar.retirar_publicacao(str(pasta), MOTIVO))
        except Exception as exc:
            erros.append(exc)

    thread = threading.Thread(target=rodar_retirada)
    thread.start()
    time.sleep(0.15)
    assert buffer.queries == [] and buffer.deletes == []
    assert _journal(pasta)["resumo"] == "agendado"

    soltar.set()
    detentor.join(10)
    thread.join(10)
    assert detentor.exitcode == 0
    assert erros == []
    assert len(resultado[0]) == 3
    assert _journal(pasta)["resumo"] == "retirado"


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


def test_queda_depois_de_gravar_tentando_delete_retoma_a_retirada(tmp_path, buffer, monkeypatch):
    out = tmp_path / "out"
    pasta = _agendado(out)
    original = buffer.graphql

    def cai_no_delete(token, query, variaveis=None):
        if "deletePost" in query:
            raise KeyboardInterrupt("processo morto no meio do deletePost")
        return original(token, query, variaveis)

    monkeypatch.setattr(publicar, "_graphql", cai_no_delete)
    with pytest.raises(KeyboardInterrupt):
        publicar.retirar_publicacao(str(pasta), MOTIVO)
    assert _journal(pasta)["operacoes"][0]["destinos"]["instagram"]["estado"]["tipo"] == "tentando"

    monkeypatch.setattr(publicar, "_graphql", original)
    retirados = publicar.retirar_publicacao(str(pasta), MOTIVO)

    assert [r["servico"] for r in retirados] == ["instagram", "tiktok", "youtube"]
    assert _journal(pasta)["resumo"] == "retirado"
