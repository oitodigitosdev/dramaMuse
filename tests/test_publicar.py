import hashlib
import json
from pathlib import Path

import pytest

from dramamuse import publicar
from dramamuse.publicar import metadata_para, montar_input, publicar_episodio, texto_do_post

@pytest.fixture(autouse=True)
def _relogio_fixo_antes_das_datas_dos_testes(monkeypatch):
    """Datas fixas do arquivo (2026) ficam no futuro deste relogio controlado."""
    from datetime import datetime, timezone
    monkeypatch.setattr(publicar, "_agora",
                        lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))


META = {
    "titulo_post": "O MORTO MANDOU ÁUDIO NO GRUPO DO TRABALHO 😱 você ouviria?",
    "descricao": "Três dias depois do velório, o Rafael voltou a falar no grupo.",
    "hashtags": ["#terror", "#mistério", "#shortsterror"],
}


def test_texto_do_post_junta_descricao_e_hashtags():
    texto = texto_do_post(META)
    assert META["descricao"] in texto
    assert texto.endswith("#terror #mistério #shortsterror")


def test_metadata_youtube_leva_titulo_e_categoria():
    meta = metadata_para("youtube", META)
    assert meta["title"] == META["titulo_post"]
    assert meta["categoryId"] == "24"
    assert meta["isAiGenerated"] is True
    assert meta["madeForKids"] is False


def test_metadata_instagram_e_reel_sem_primeiro_comentario():
    meta = metadata_para("instagram", META)
    assert meta["type"] == "reel"
    assert meta["shouldShareToFeed"] is True
    assert "firstComment" not in meta


def test_metadata_tiktok_divulga_ia():
    meta = metadata_para("tiktok", META)
    assert meta["isAiGenerated"] is True


def test_montar_input_agendado_usa_custom_scheduled():
    entrada = montar_input("youtube", "canal1", META, "https://x/y.mp4",
                           agendar="2026-09-24T21:00:00-03:00")
    assert entrada["mode"] == "customScheduled"
    assert entrada["dueAt"] == "2026-09-24T21:00:00-03:00"
    assert entrada["assets"][0]["video"]["url"] == "https://x/y.mp4"
    assert entrada["metadata"] == {"youtube": metadata_para("youtube", META)}
    assert "saveToDraft" not in entrada


def test_montar_input_rascunho_nao_agenda():
    entrada = montar_input("instagram", "canal2", META, "https://x/y.mp4", rascunho=True)
    assert entrada["mode"] == "addToQueue"
    assert entrada["saveToDraft"] is True
    assert "dueAt" not in entrada
    assert entrada["assets"][0]["video"]["metadata"]["thumbnailOffset"] == 1500


def test_montar_input_recusa_fila_fora_de_rascunho():
    with pytest.raises(ValueError, match="addToQueue"):
        montar_input("youtube", "canal1", META, "https://x/y.mp4")
    with pytest.raises(ValueError, match="addToQueue"):
        montar_input("youtube", "canal1", META, "https://x/y.mp4", agendar="")


def _pasta_verificada(tmp_path, ok=True, perfil="en_folclore", renderer="remotion_m4"):
    (tmp_path / "short.mp4").write_bytes(b"video")
    (tmp_path / "roteiro.json").write_text(json.dumps({"metadados": META}))
    from dramamuse import artifacts
    (tmp_path / "manifesto.json").write_text(json.dumps(
        {"perfil": perfil, "trilha": None, "renderer": renderer}))
    artifacts.record_render_rights(tmp_path, None)
    attempt = artifacts.invalidate(tmp_path, "in_progress")
    bundle, identity = artifacts.snapshot(tmp_path)
    artifacts.atomic_json(tmp_path / "verificacao.json", {**identity,
        "schema": 2, "attempt": attempt, "policy": artifacts.POLICY, "state": "approved" if ok else "rejected",
        "ok": ok, "perfil": perfil, "short_sha256": hashlib.sha256(b"video").hexdigest(),
        "checagens": [{"nome": "duracao", "ok": ok, "valor": "33.2s", "esperado": "38 a 42s"}]})
    return str(tmp_path)


def test_publicar_recusa_sem_verificacao(tmp_path):
    (tmp_path / "short.mp4").write_bytes(b"video")
    with pytest.raises(RuntimeError, match="verification required"):
        publicar_episodio(str(tmp_path))


def test_publicar_recusa_reprovado(tmp_path):
    with pytest.raises(RuntimeError, match="verification required"):
        publicar_episodio(_pasta_verificada(tmp_path, ok=False))


def test_publicar_recusa_video_alterado_depois(tmp_path):
    pasta = _pasta_verificada(tmp_path)
    (tmp_path / "short.mp4").write_bytes(b"outro render")
    with pytest.raises(RuntimeError, match="artifact or effective contract changed"):
        publicar_episodio(pasta)


def test_publicar_aprovado_segue_para_o_buffer(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("BUFFER_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="explicit Buffer token"):
        publicar_episodio(_pasta_verificada(tmp_path))


CANAIS = [
    {"id": "yt1", "service": "youtube", "name": "Canal YT", "isDisconnected": False, "isLocked": False},
    {"id": "ig1", "service": "instagram", "name": "canal.ig", "isDisconnected": False, "isLocked": False},
    {"id": "tt1", "service": "tiktok", "name": "canal.tt", "isDisconnected": False, "isLocked": False},
    {"id": "yt2", "service": "youtube", "name": "Outro projeto", "isDisconnected": False, "isLocked": False},
]


class BufferFalso:
    """Responde organizations, channels e createPost como o GraphQL do Buffer."""

    def __init__(self, orgs=("org1",), canais=CANAIS, falhar=()):
        self.orgs, self.canais, self.falhar = list(orgs), canais, set(falhar)
        self.posts, self.uploads = [], 0

    def graphql(self, token, query, variaveis=None):
        if "organizations" in query:
            return {"account": {"organizations": [{"id": o} for o in self.orgs]}}
        if "channels" in query:
            return {"channels": self.canais}
        entrada = variaveis["input"]
        servico = next(iter(entrada["metadata"]))
        if servico in self.falhar:
            return {"createPost": {"message": f"{servico} recusou"}}
        self.posts.append(entrada)
        status = "draft" if entrada.get("saveToDraft") else "scheduled"
        return {"createPost": {"post": {"id": f"p-{servico}", "text": "", "status": status,
                                        "dueAt": entrada.get("dueAt")}}}

    def subir(self, caminho):
        self.uploads += 1
        return "https://cdn/x.mp4"


@pytest.fixture
def buffer(monkeypatch):
    from dramamuse import publicar
    falso = BufferFalso()
    monkeypatch.setattr(publicar, "_graphql", falso.graphql)
    monkeypatch.setattr(publicar, "_host_verified", lambda path, sha: publicar.HostedMedia(sha, "version-1", falso.subir(path)))
    for k, v in {"DRAMAMUSE_PERFIL": "en_folclore", "BUFFER_API_KEY": "fake",
                 "BUFFER_CHANNEL_YOUTUBE": "yt1", "BUFFER_CHANNEL_INSTAGRAM": "ig1",
                 "BUFFER_CHANNEL_TIKTOK": "tt1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BUFFER_ORG", raising=False)
    return falso


def test_publica_nas_3_plataformas_pelos_ids_configurados(tmp_path, buffer, capsys):
    res = publicar_episodio(_pasta_verificada(tmp_path), rascunho=True)
    assert [(p["channelId"], next(iter(p["metadata"]))) for p in buffer.posts] == [
        ("yt1", "youtube"), ("ig1", "instagram"), ("tt1", "tiktok")]
    assert [(p["mode"], p["saveToDraft"], "dueAt" in p) for p in buffer.posts] == [
        ("addToQueue", True, False)] * 3
    assert [r["id"] for r in res] == ["p-youtube", "p-instagram", "p-tiktok"]
    assert buffer.uploads == 1
    gravado = json.loads((tmp_path / "publicacao.json").read_text())
    assert set(gravado["posts"]) == {"youtube", "instagram", "tiktok"}


@pytest.mark.parametrize("ajuste, erro", [
    ({"BUFFER_CHANNEL_TIKTOK": None}, "explicit Buffer token"),
    ({"BUFFER_CHANNEL_INSTAGRAM": "ig9"}, "unique organization"),
    ({"BUFFER_CHANNEL_TIKTOK": "yt2"}, r"BUFFER_CHANNEL_TIKTOK=\*\*\* e um canal youtube, nao tiktok"),
    ({"DRAMAMUSE_PERFIL": None}, "DRAMAMUSE_PERFIL ausente"),
    ({"DRAMAMUSE_PERFIL": "pt_40s"}, "verificado como en_folclore, perfil ativo pt_40s"),
])
def test_configuracao_errada_falha_antes_de_subir_o_video(tmp_path, buffer, monkeypatch, ajuste, erro):
    for k, v in ajuste.items():
        if v is None:
            monkeypatch.delenv(k)
        else:
            monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError, match=erro):
        publicar_episodio(_pasta_verificada(tmp_path))
    assert buffer.posts == [] and buffer.uploads == 0


def test_canal_desconectado_falha(tmp_path, buffer):
    buffer.canais = [dict(c, isDisconnected=c["id"] == "ig1") for c in CANAIS]
    with pytest.raises(RuntimeError, match=r"BUFFER_CHANNEL_INSTAGRAM=\*\*\* \(canal.ig\) desconectado"):
        publicar_episodio(_pasta_verificada(tmp_path))
    assert buffer.posts == []


def test_varias_orgs_exigem_buffer_org_listada(tmp_path, buffer, monkeypatch):
    buffer.orgs = ["org1", "org2"]
    with pytest.raises(RuntimeError, match="unique organization"):
        publicar_episodio(_pasta_verificada(tmp_path))
    monkeypatch.setenv("BUFFER_ORG", "org3")
    with pytest.raises(RuntimeError, match="unique organization"):
        publicar_episodio(_pasta_verificada(tmp_path))
    monkeypatch.setenv("BUFFER_ORG", "org2")
    assert len(publicar_episodio(_pasta_verificada(tmp_path))) == 3


def test_servico_fora_do_perfil_falha(tmp_path, buffer):
    with pytest.raises(RuntimeError, match="servicos fora do perfil en_folclore: facebook"):
        publicar_episodio(_pasta_verificada(tmp_path), servicos=["youtube", "facebook"])


# --- journal preparado + recibo novo (re-verificacao/deploy) ------------------
S_CONGELADO = "2099-01-01T21:00:00-03:00"


def _preparado(pasta, buffer, monkeypatch):
    """Host falhou depois do prepare: journal `preparado`, nada enviado ao Buffer."""

    def host_fora(caminho, sha):
        raise RuntimeError("host fora do ar (offline)")

    monkeypatch.setattr(publicar, "_host_verified", host_fora)
    with pytest.raises(RuntimeError, match="host fora do ar"):
        publicar_episodio(pasta, servicos=["youtube"], agendar=S_CONGELADO)
    assert json.loads((Path(pasta) / "publicacao.json").read_text())["resumo"] == "preparado"
    assert buffer.posts == [] and buffer.uploads == 0
    monkeypatch.setattr(publicar, "_host_verified",
                        lambda caminho, sha: publicar.HostedMedia(sha, "version-1",
                                                                  buffer.subir(caminho)))


def test_preparado_retoma_recibo_novo_no_horario_congelado(tmp_path, buffer, monkeypatch):
    """Re-verificacao legitima (tentativa nova) re-vincula e agenda uma vez."""
    pasta = _pasta_verificada(tmp_path)
    _preparado(pasta, buffer, monkeypatch)
    _refresh_receipt(tmp_path)

    publicar_episodio(pasta, servicos=["youtube"])  # sem horario: mantem o congelado
    publicar_episodio(pasta, servicos=["youtube"])  # retomada: nao cria de novo

    assert [p["dueAt"] for p in buffer.posts] == [S_CONGELADO]
    assert len(buffer.posts) == 1 and buffer.uploads == 1
    journal = json.loads((Path(pasta) / "publicacao.json").read_text())
    assert journal["resumo"] == "agendado"
    operacao = journal["operacoes"][0]
    assert operacao["intencao"]["schedule"] == S_CONGELADO
    anterior = operacao["intencoes_anteriores"][0]
    assert anterior["intencao"]["receipt_sha256"] != operacao["intencao"]["receipt_sha256"]
    assert anterior["intencao"]["short_sha256"] == operacao["intencao"]["short_sha256"]
    assert anterior["motivo"]


def test_preparado_recusa_recibo_novo_com_outro_short_mp4(tmp_path, buffer, monkeypatch):
    """Video diferente nunca publica sob a intencao antiga (nem com recibo aprovado)."""
    pasta = _pasta_verificada(tmp_path)
    _preparado(pasta, buffer, monkeypatch)
    (tmp_path / "short.mp4").write_bytes(b"outro render")
    _refresh_receipt(tmp_path)  # recibo novo aprova o video novo

    with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
        publicar_episodio(pasta, servicos=["youtube"])

    assert buffer.posts == [] and buffer.uploads == 0
    assert json.loads((Path(pasta) / "publicacao.json").read_text())["resumo"] == "preparado"


def test_preparado_recusa_recibo_novo_reprovado(tmp_path, buffer, monkeypatch):
    from dramamuse import artifacts

    pasta = _pasta_verificada(tmp_path)
    _preparado(pasta, buffer, monkeypatch)
    _refresh_receipt(tmp_path)
    recibo = json.loads((tmp_path / "verificacao.json").read_text())
    artifacts.atomic_json(tmp_path / "verificacao.json", {**recibo, "state": "rejected", "ok": False})

    with pytest.raises(RuntimeError, match="verification required"):
        publicar_episodio(pasta, servicos=["youtube"])

    assert buffer.posts == [] and buffer.uploads == 0
    assert json.loads((Path(pasta) / "publicacao.json").read_text())["resumo"] == "preparado"


def test_preparado_nao_revincula_destino_ja_enviado(tmp_path, buffer, monkeypatch):
    """`confirmado`, `incerto` ou misto (enviado + preparado) recusam o recibo novo."""
    pastas = {}
    for nome in ("confirmado", "incerto", "misto"):
        (tmp_path / nome).mkdir()
        pastas[nome] = _pasta_verificada(tmp_path / nome)
    confirmada, incerta, misto = (pastas["confirmado"], pastas["incerto"], pastas["misto"])
    publicar_episodio(confirmada, servicos=["youtube"], agendar=S_CONGELADO)
    original = publicar.criar_post
    monkeypatch.setattr(publicar, "criar_post",
                        lambda *a: (_ for _ in ()).throw(TimeoutError("resposta perdida")))
    with pytest.raises(RuntimeError, match="incerto"):
        publicar_episodio(incerta, servicos=["youtube"], agendar=S_CONGELADO)
    monkeypatch.setattr(publicar, "criar_post", original)
    buffer.falhar = {"instagram"}
    with pytest.raises(RuntimeError, match="Buffer recusou"):
        publicar_episodio(misto, servicos=["youtube", "instagram"], agendar=S_CONGELADO)
    buffer.falhar = set()
    for caminho in (tmp_path / "confirmado", tmp_path / "incerto", tmp_path / "misto"):
        _refresh_receipt(caminho)

    antes = [next(iter(p["metadata"])) for p in buffer.posts]
    assert antes == ["youtube", "youtube"]  # um post da pasta confirmada, um do misto
    for pasta in (confirmada, incerta, misto):
        servicos = ["youtube", "instagram"] if pasta == misto else ["youtube"]
        with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
            publicar_episodio(pasta, servicos=servicos)
    assert [next(iter(p["metadata"])) for p in buffer.posts] == antes
    assert not any("instagram" in p["metadata"] for p in buffer.posts)
    journal = json.loads((Path(misto) / "publicacao.json").read_text())
    assert journal["resumo"] == "parcial"
    assert "intencoes_anteriores" not in journal["operacoes"][0]


def test_turno_preparado_agenda_depois_de_deploy_com_politica_nova(tmp_path, buffer, monkeypatch):
    """Simula o deploy: `verifier_policy` nova, re-verificacao e o turno agenda."""
    from datetime import datetime

    from dramamuse import artifacts, auto_agendar, turno

    out = tmp_path / "out"
    pasta = out / "s01e21-gerado"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21"}), encoding="utf-8")
    _pasta_verificada(pasta)
    _preparado(str(pasta), buffer, monkeypatch)
    assert publicar.estado_publicacao(str(pasta)) == "preparado"
    assert turno.por_resumo("preparado").acao is turno.Acao.AGENDAR

    politica = artifacts.verifier_policy()
    nova = {**politica, "source": {**politica["source"], "verificar.py": "0" * 64}}
    monkeypatch.setattr(artifacts, "verifier_policy", lambda: nova)
    _refresh_receipt(pasta)
    monkeypatch.setattr(auto_agendar, "_verificar_episodio",
                        lambda caminho: {"ok": True, "motivos": []})
    monkeypatch.setenv(auto_agendar.VARIAVEL, "1")
    monkeypatch.setenv(auto_agendar.VARIAVEL_MIN, "0")

    rel = auto_agendar.agendar(
        str(pasta), agora=datetime(2098, 12, 31, 10, 0, tzinfo=publicar.FUSO_PADRAO),
        canais=["youtube"], out=str(out))

    assert rel["ok"] is True and rel["agendar"] == S_CONGELADO
    assert [p["dueAt"] for p in buffer.posts] == [S_CONGELADO]
    journal = json.loads((pasta / "publicacao.json").read_text())
    assert journal["resumo"] == "agendado"
    operacao = journal["operacoes"][0]
    assert operacao["intencao"]["bundle_id"] != operacao["intencoes_anteriores"][0]["intencao"]["bundle_id"]


def test_preparado_recusa_recibo_novo_quando_roteiro_muda(tmp_path, buffer, monkeypatch):
    """Mesmo short.mp4 mas roteiro.json alterado (titulo/descricao): recusa sem upload nem post."""
    pasta = _pasta_verificada(tmp_path)
    _preparado(pasta, buffer, monkeypatch)
    roteiro_path = tmp_path / "roteiro.json"
    roteiro = json.loads(roteiro_path.read_text(encoding="utf-8"))
    roteiro["metadados"]["titulo_post"] = "Outro titulo alterado"
    roteiro["metadados"]["descricao"] = "Outra descricao alterada."
    roteiro_path.write_text(json.dumps(roteiro), encoding="utf-8")
    _refresh_receipt(tmp_path)

    with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
        publicar_episodio(pasta, servicos=["youtube"])

    assert buffer.posts == [] and buffer.uploads == 0
    journal = json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))
    assert journal["resumo"] == "preparado"
    assert "intencoes_anteriores" not in journal["operacoes"][0]


def test_preparado_sem_inventory_sha256_usa_fallback_bundle_id(tmp_path, buffer, monkeypatch):
    """Journal antigo sem `inventory_sha256`: bundle_id diferente recusa; igual re-vincula."""
    from dramamuse import artifacts

    def _remover_inventory_sha(caminho: Path) -> None:
        jpath = caminho / "publicacao.json"
        dados = json.loads(jpath.read_text(encoding="utf-8"))
        op = dados["operacoes"][0]
        op["intencao"].pop("inventory_sha256", None)
        op["intencao_sha256"] = artifacts.digest(op["intencao"])
        artifacts.atomic_json(jpath, dados)

    # (a) Pos-deploy com bundle_id diferente: recusa sem upload nem post.
    dir_deploy = tmp_path / "pos_deploy"
    dir_deploy.mkdir()
    pasta_deploy = _pasta_verificada(dir_deploy)
    _preparado(pasta_deploy, buffer, monkeypatch)
    _remover_inventory_sha(dir_deploy)

    politica_orig = artifacts.verifier_policy()
    politica_nova = {**politica_orig, "source": {**politica_orig["source"], "verificar.py": "0" * 64}}
    monkeypatch.setattr(artifacts, "verifier_policy", lambda: politica_nova)
    _refresh_receipt(dir_deploy)

    with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
        publicar_episodio(pasta_deploy, servicos=["youtube"])
    assert buffer.posts == [] and buffer.uploads == 0
    journal_deploy = json.loads((dir_deploy / "publicacao.json").read_text(encoding="utf-8"))
    assert journal_deploy["resumo"] == "preparado"
    assert "intencoes_anteriores" not in journal_deploy["operacoes"][0]

    # (b) Mesmo bundle_id (re-verificacao sem mudar politica): re-vincula e agenda.
    monkeypatch.setattr(artifacts, "verifier_policy", lambda: politica_orig)
    dir_mesmo = tmp_path / "mesmo_bundle"
    dir_mesmo.mkdir()
    pasta_mesmo = _pasta_verificada(dir_mesmo)
    _preparado(pasta_mesmo, buffer, monkeypatch)
    _remover_inventory_sha(dir_mesmo)
    _refresh_receipt(dir_mesmo)

    publicar_episodio(pasta_mesmo, servicos=["youtube"])
    assert [p["dueAt"] for p in buffer.posts] == [S_CONGELADO]
    assert len(buffer.posts) == 1 and buffer.uploads == 1
    journal_mesmo = json.loads((dir_mesmo / "publicacao.json").read_text(encoding="utf-8"))
    assert journal_mesmo["resumo"] == "agendado"
    assert len(journal_mesmo["operacoes"][0]["intencoes_anteriores"]) == 1


def test_preparado_reconcilia_upgrade_jev_v1_para_v2_e_recusa_outras_mudancas(
        tmp_path, buffer, monkeypatch):
    """Journal PREPARADO com recibo v1 pode re-vincular quando so `roteiro.json['jev']`
    sobe para v2 valido; qualquer outro campo do roteiro, outro artefato ou destino
    ja tentado continua recusando."""
    from dramamuse import temas
    from dramamuse.contrato import perfil

    def _montar_preparado_v1(nome: str) -> Path:
        pasta = tmp_path / nome
        pasta.mkdir()
        _pasta_verificada(pasta)
        roteiro_path = pasta / "roteiro.json"
        roteiro = json.loads(roteiro_path.read_text(encoding="utf-8"))
        ct = perfil(json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))["perfil"])
        atual = temas.MAPEAMENTO_NOTA_JEV
        monkeypatch.setattr(temas, "MAPEAMENTO_NOTA_JEV", temas.MAPEAMENTO_NOTA_JEV_ANTERIOR)
        try:
            v1 = temas.vinculo_jev(roteiro, False, contrato=ct)
        finally:
            monkeypatch.setattr(temas, "MAPEAMENTO_NOTA_JEV", atual)
        v1.pop("mapeamento", None)
        roteiro["jev"] = {"nota": 8.5, "motivo": "v1", "tentativa": 1,
                          "corte": 8.0, "aprovado": True, "vinculo": v1}
        roteiro_path.write_text(json.dumps(roteiro), encoding="utf-8")
        _refresh_receipt(pasta)
        _preparado(str(pasta), buffer, monkeypatch)
        return pasta

    def _subir_para_v2(pasta: Path) -> None:
        roteiro_path = pasta / "roteiro.json"
        roteiro = json.loads(roteiro_path.read_text(encoding="utf-8"))
        ct = perfil(json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))["perfil"])
        roteiro["jev"] = {"nota": 8.5, "motivo": "v2", "tentativa": 1,
                          "corte": 8.0, "aprovado": True,
                          "vinculo": temas.vinculo_jev(roteiro, False, contrato=ct)}
        roteiro_path.write_text(json.dumps(roteiro), encoding="utf-8")

    # (a) So `jev` muda (v1 -> v2): re-vincula e agenda normalmente.
    pasta_ok = _montar_preparado_v1("upgrade_ok")
    _subir_para_v2(pasta_ok)
    _refresh_receipt(pasta_ok)
    publicar_episodio(str(pasta_ok), servicos=["youtube"])
    assert len(buffer.posts) == 1 and buffer.uploads == 1
    j_ok = json.loads((pasta_ok / "publicacao.json").read_text(encoding="utf-8"))
    assert j_ok["resumo"] == "agendado"
    assert len(j_ok["operacoes"][0]["intencoes_anteriores"]) == 1

    # (b) Muda `jev` E muda conteudo de `roteiro.json`: recusa.
    buffer.posts.clear()
    buffer.uploads = 0
    pasta_rot = _montar_preparado_v1("mudou_roteiro")
    rot_path = pasta_rot / "roteiro.json"
    rot = json.loads(rot_path.read_text(encoding="utf-8"))
    rot["metadados"]["titulo_post"] = "Titulo alterado junto"
    rot_path.write_text(json.dumps(rot), encoding="utf-8")
    _subir_para_v2(pasta_rot)
    _refresh_receipt(pasta_rot)
    with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
        publicar_episodio(str(pasta_rot), servicos=["youtube"])
    assert buffer.posts == [] and buffer.uploads == 0

    # (c) Muda `jev` E muda outro artefato (`post.md`): recusa.
    pasta_art = _montar_preparado_v1("mudou_artefato")
    _subir_para_v2(pasta_art)
    (pasta_art / "post.md").write_text("post alterado", encoding="utf-8")
    _refresh_receipt(pasta_art)
    with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
        publicar_episodio(str(pasta_art), servicos=["youtube"])
    assert buffer.posts == [] and buffer.uploads == 0

    # (d) Destino ja confirmado (nao mais PREPARADO): recusa mesmo so mudando `jev`.
    pasta_env = _montar_preparado_v1("ja_enviado")
    jpath = pasta_env / "publicacao.json"
    jdata = json.loads(jpath.read_text(encoding="utf-8"))
    jdata["operacoes"][0]["destinos"]["youtube"]["estado"] = {
        "tipo": "confirmado",
        "post": {"id": "p1", "canal": "yt-id", "dueAt": S_CONGELADO, "estado_editorial": "agendado"},
    }
    jpath.write_text(json.dumps(jdata), encoding="utf-8")
    _subir_para_v2(pasta_env)
    _refresh_receipt(pasta_env)
    with pytest.raises(RuntimeError, match="intencao de publicacao mudou"):
        publicar_episodio(str(pasta_env), servicos=["youtube"])
    assert buffer.posts == [] and buffer.uploads == 0


def test_recusa_explicita_do_buffer_volta_a_preparado_e_retoma(tmp_path, buffer):
    pasta = _pasta_verificada(tmp_path)
    buffer.falhar = {"instagram"}
    with pytest.raises(RuntimeError, match="Buffer recusou"):
        publicar_episodio(pasta)
    assert [next(iter(p["metadata"])) for p in buffer.posts] == ["youtube"]
    gravado = json.loads((tmp_path / "publicacao.json").read_text())
    destino = gravado["operacoes"][0]["destinos"]["instagram"]
    assert destino["estado"] == {"tipo": "preparado"}
    assert "instagram recusou" in destino["tentativas"][-1]["recusa"]
    buffer.falhar = set()
    publicar_episodio(pasta)
    assert [next(iter(p["metadata"])) for p in buffer.posts] == [
        "youtube", "instagram", "tiktok"]
    assert json.loads((tmp_path / "publicacao.json").read_text())["resumo"] == "agendado"


def test_servicos_repetidos_criam_um_post_por_canal(tmp_path, buffer):
    pasta = _pasta_verificada(tmp_path)
    resultado = publicar_episodio(pasta, servicos=["youtube", "youtube"])
    assert [(p["channelId"], next(iter(p["metadata"]))) for p in buffer.posts] == [
        ("yt1", "youtube")]
    assert resultado[0]["id"] == "p-youtube"
    assert resultado[0]["estado_editorial"] == "agendado"
    assert resultado[0]["dueAt"] == buffer.posts[0]["dueAt"]
    assert json.loads((tmp_path / "publicacao.json").read_text())["posts"]["youtube"]["canal"] == "yt1"


def test_troca_de_canal_com_mesmo_video_recusa_sem_publicar_nem_subir(tmp_path, buffer, monkeypatch):
    pasta = _pasta_verificada(tmp_path)
    publicar_episodio(pasta, servicos=["youtube"])
    monkeypatch.setenv("BUFFER_CHANNEL_YOUTUBE", "yt2")
    with pytest.raises(RuntimeError, match="intencao"):
        publicar_episodio(pasta, servicos=["youtube", "instagram"])
    assert [p["channelId"] for p in buffer.posts] == ["yt1"]
    assert buffer.uploads == 1
    assert json.loads((tmp_path / "publicacao.json").read_text())["posts"]["youtube"]["canal"] == "yt1"


def test_publicar_pasta_vazia_nao_chama_o_gerador(tmp_path, monkeypatch):
    from dramamuse import cli

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)

    def gerador(*a, **k):
        raise AssertionError("gerador chamado no publicar")

    monkeypatch.setattr(cli, "rodar_lote", gerador)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--publicar", "--episodio", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code not in (0, None)


def test_cli_publicar_episodio_pronto_nao_gera(tmp_path, monkeypatch, capsys):
    from dramamuse import cli, publicar, verificar

    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)

    def gerador(*a, **k):
        raise AssertionError("gerador chamado no publicar")

    monkeypatch.setattr(cli, "rodar_lote", gerador)
    (tmp_path / "short.mp4").write_bytes(b"video")
    monkeypatch.setattr(verificar, "verificar", lambda pasta: {"ok": True, "motivos": []})

    def publica(pasta, **k):
        raise RuntimeError(f"{pasta}: publicacao incompleta (tiktok: Buffer: recusou)")

    monkeypatch.setattr(publicar, "publicar_episodio", publica)
    monkeypatch.setattr(
        "sys.argv", ["dramamuse", "--publicar", "--episodio", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code not in (0, None)
    assert "FALHA publicar:" in capsys.readouterr().out


def test_cli_en_gera_no_dry_run_e_sem_guard_na_geracao_real(monkeypatch):
    from dramamuse import cli
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    chamadas = []
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: chamadas.append((a, k)) or [])

    # dry-run: a geracao EN existe (placeholders)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--dry-run"])
    cli.main()
    assert len(chamadas) == 1 and chamadas[0][1]["dry_run"] is True

    # sem --dry-run: o guard "geracao real ainda nao existe" saiu (M5); o pedido
    # chega ao rodar_lote - o proximo portao e a chave do roteiro (GEMINI_API_KEY)
    chamadas.clear()
    monkeypatch.setattr("sys.argv", ["dramamuse", "--temas", "temas.txt", "--out", "out"])
    cli.main()
    assert len(chamadas) == 1 and chamadas[0][1]["dry_run"] is False


# --- horario padrao 18:00 Sao Paulo (Marcos, 2026-10-08) ---

@pytest.mark.parametrize("agora, esperado", [
    ("2026-10-08T13:15:00-03:00", "2026-10-08T18:00:00-03:00"),  # antes das 18h: hoje
    ("2026-10-08T17:29:00-03:00", "2026-10-08T18:00:00-03:00"),  # 31 min de folga: hoje
    ("2026-10-08T17:30:00-03:00", "2026-10-08T18:00:00-03:00"),  # exatamente 30 min de folga: hoje
    ("2026-10-08T17:31:00-03:00", "2026-10-09T18:00:00-03:00"),  # sem folga: amanha
    ("2026-10-08T22:00:00-03:00", "2026-10-09T18:00:00-03:00"),  # depois das 18h: amanha
    ("2026-10-09T00:30:00+00:00", "2026-10-09T18:00:00-03:00"),  # UTC (relogio da VPS) vira Sao Paulo
    ("2026-01-15T10:00:00-03:00", "2026-01-15T18:00:00-03:00"),  # janeiro: Brasil sem horario de verao
    ("2026-07-15T10:00:00-03:00", "2026-07-15T18:00:00-03:00"),  # julho: mesmo offset -03
    ("2026-01-16T02:50:00+00:00", "2026-01-16T18:00:00-03:00"),  # 23:50 BRT do dia 15: vira o dia em UTC
    ("2026-07-16T00:10:00+00:00", "2026-07-16T18:00:00-03:00"),  # 21:10 BRT do dia 15 (UTC ja e dia 16)
])
def test_proximo_horario_padrao_18h_sao_paulo(agora, esperado):
    from datetime import datetime
    from dramamuse.publicar import proximo_horario_padrao
    assert proximo_horario_padrao(datetime.fromisoformat(agora)) == esperado


def test_publicar_sem_agendar_usa_18h_em_todas_as_redes(tmp_path, buffer, monkeypatch):
    from dramamuse import publicar
    monkeypatch.setattr(publicar, "proximo_horario_padrao", lambda agora=None: "2026-10-08T18:00:00-03:00")
    publicar_episodio(_pasta_verificada(tmp_path))
    assert [(next(iter(p["metadata"])), p["mode"], p["dueAt"]) for p in buffer.posts] == [
        ("youtube", "customScheduled", "2026-10-08T18:00:00-03:00"),
        ("instagram", "customScheduled", "2026-10-08T18:00:00-03:00"),
        ("tiktok", "customScheduled", "2026-10-08T18:00:00-03:00")]


@pytest.mark.parametrize("agora, esperado", [
    ("2026-01-15T10:00:00-03:00", "2026-01-15T18:00:00-03:00"),  # janeiro, sem horario de verao
    ("2026-07-16T00:10:00+00:00", "2026-07-16T18:00:00-03:00"),  # 21:10 BRT do dia 15 (UTC ja virou)
])
def test_publicar_sem_agendar_mesmo_instante_18h_brt(tmp_path, buffer, monkeypatch, agora, esperado):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from dramamuse import publicar
    real = publicar.proximo_horario_padrao
    monkeypatch.setattr(publicar, "proximo_horario_padrao",
                        lambda _agora=None: real(datetime.fromisoformat(agora)))
    publicar_episodio(_pasta_verificada(tmp_path))
    assert len(buffer.posts) == 3
    assert {p["mode"] for p in buffer.posts} == {"customScheduled"}
    assert {p["dueAt"] for p in buffer.posts} == {esperado}
    assert (datetime.fromisoformat(esperado)
            .astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%H:%M")) == "18:00"


def test_agendar_explicito_e_rascunho_nao_usam_o_padrao(tmp_path, buffer, monkeypatch):
    from dramamuse import publicar
    def nao_chamar(agora=None):
        raise AssertionError("nao devia usar o horario padrao")
    monkeypatch.setattr(publicar, "proximo_horario_padrao", nao_chamar)
    publicar_episodio(_pasta_verificada(tmp_path), agendar="2026-10-10T09:00:00-03:00")
    assert {p["dueAt"] for p in buffer.posts} == {"2026-10-10T09:00:00-03:00"}


def _relogio(monkeypatch, iso):
    from datetime import datetime, timezone
    quando = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    monkeypatch.setattr(publicar, "_agora", lambda: quando)


def test_envio_com_horario_passado_recusa_antes_de_hospedar_ou_criar(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-02T12:00:00Z")
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(_pasta_verificada(tmp_path), agendar="2026-01-01T18:00:00-03:00")
    assert buffer.posts == [] and buffer.uploads == 0
    assert not (tmp_path / "publicacao.json").exists()


def test_envio_com_horario_igual_a_agora_recusa(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-02T12:00:00Z")
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(_pasta_verificada(tmp_path), agendar="2026-01-02T09:00:00-03:00")
    assert buffer.posts == [] and buffer.uploads == 0


def test_envio_com_horario_futuro_em_fuso_equivalente_aceita(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-02T12:00:00Z")
    publicar_episodio(_pasta_verificada(tmp_path), servicos=["youtube"],
                      agendar="2026-01-02T12:01:00Z")
    assert [p["dueAt"] for p in buffer.posts] == ["2026-01-02T12:01:00Z"]
    assert buffer.uploads == 1


def test_horario_vence_durante_upload_recusa_antes_de_criar(tmp_path, buffer, monkeypatch):
    from datetime import datetime, timezone
    estado = {"agora": datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(publicar, "_agora", lambda: estado["agora"])

    def upload_demorado(caminho, sha):
        # O upload atravessa o horario do agendamento.
        estado["agora"] = datetime(2026, 1, 2, 12, 2, tzinfo=timezone.utc)
        return publicar.HostedMedia(sha, "version-1", buffer.subir(caminho))

    monkeypatch.setattr(publicar, "_host_verified", upload_demorado)
    pasta = _pasta_verificada(tmp_path)
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(pasta, servicos=["youtube"], agendar="2026-01-02T12:01:00Z")
    assert buffer.uploads == 1 and buffer.posts == []
    estado_youtube = json.loads((Path(pasta) / "publicacao.json").read_text())[
        "operacoes"][0]["destinos"]["youtube"]["estado"]
    assert estado_youtube["tipo"] == "preparado"


def test_retomada_pendente_com_horario_passado_recusa_antes_de_hospedar(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-01T10:00:00Z")
    pasta = _pasta_verificada(tmp_path)

    def host_fora(caminho, sha):
        raise RuntimeError("host fora do ar (offline)")

    monkeypatch.setattr(publicar, "_host_verified", host_fora)
    with pytest.raises(RuntimeError, match="host fora do ar"):
        publicar_episodio(pasta, servicos=["youtube"], agendar="2026-01-01T12:00:00-03:00")
    assert json.loads((Path(pasta) / "publicacao.json").read_text())["resumo"] == "preparado"

    _relogio(monkeypatch, "2026-01-02T10:00:00Z")
    monkeypatch.setattr(publicar, "_host_verified",
                        lambda caminho, sha: publicar.HostedMedia(sha, "version-1",
                                                                  buffer.subir(caminho)))
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(pasta, servicos=["youtube"])
    assert buffer.uploads == 0 and buffer.posts == []


def test_agendar_rascunho_com_horario_passado_recusa_antes_de_editar(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-01T10:00:00Z")
    pasta, remote = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    assert remote["status"] == "draft"

    _relogio(monkeypatch, "2026-01-02T10:00:00Z")
    monkeypatch.setattr(publicar, "editar_post",
                        lambda *a: pytest.fail("mutacao antes de validar horario"))
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar.agendar_rascunho(pasta, ["youtube"], "2026-01-02T06:00:00-03:00")
    estado = json.loads((Path(pasta) / "publicacao.json").read_text())["operacoes"][0][
        "destinos"]["youtube"]["estado"]
    assert estado["tipo"] == "confirmado" and estado["post"]["estado_editorial"] == "rascunho"


def test_retomada_confirmada_com_horario_ja_passado_nao_reenvia(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-01T10:00:00Z")
    pasta = _pasta_verificada(tmp_path)
    publicar_episodio(pasta, servicos=["youtube"], agendar="2026-01-01T12:00:00-03:00")
    assert len(buffer.posts) == 1 and buffer.uploads == 1

    _relogio(monkeypatch, "2026-01-02T10:00:00Z")
    res = publicar_episodio(pasta, servicos=["youtube"])
    assert res[0]["id"] == "p-youtube"
    assert len(buffer.posts) == 1 and buffer.uploads == 1


def test_agendar_rascunho_reconcilia_envio_ja_agendado_mesmo_com_horario_passado(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-01T10:00:00Z")
    pasta, remote = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    horario = "2026-01-01T18:00:00-03:00"

    def queda_apos_edit(token, wire):
        remote.update(status="scheduled", dueAt=wire["dueAt"])
        raise SystemExit(9)

    monkeypatch.setattr(publicar, "editar_post", queda_apos_edit)
    with pytest.raises(SystemExit):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    _relogio(monkeypatch, "2026-01-02T10:00:00Z")
    monkeypatch.setattr(publicar, "editar_post",
                        lambda *a: pytest.fail("nao deve reeditar post ja agendado"))
    res = publicar.agendar_rascunho(pasta, ["youtube"], horario)
    assert res[0]["id"] == "p-youtube" and res[0]["estado_editorial"] == "agendado"
    assert len(buffer.posts) == 1


def _parcial_vencida(tmp_path, buffer, monkeypatch, quando="2026-01-02T12:05:00Z"):
    """Publica a 1a rede e deixa o horario vencer antes das demais (sem tentativa nelas)."""
    from datetime import datetime, timedelta

    # Comeca um minuto antes do agendamento: a primeira rede ainda cabe no horario.
    instante = datetime.fromisoformat(quando.replace("Z", "+00:00")) - timedelta(minutes=1)
    relogio = {"agora": instante}
    monkeypatch.setattr(publicar, "_agora", lambda: relogio["agora"])
    real = publicar.criar_post

    def criar_e_expirar(token, entrada):
        post = real(token, entrada)
        relogio["agora"] = instante + timedelta(minutes=1)
        return post

    monkeypatch.setattr(publicar, "criar_post", criar_e_expirar)
    pasta = _pasta_verificada(tmp_path)
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(pasta, agendar=quando)
    journal = json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))
    assert journal["resumo"] == "parcial"
    op = journal["operacoes"][0]
    assert op["destinos"]["youtube"]["estado"]["tipo"] == "confirmado"
    for servico in ("instagram", "tiktok"):
        assert op["destinos"][servico]["estado"]["tipo"] == "preparado"
        assert not op["destinos"][servico]["tentativas"]
    return pasta, relogio


def test_parcial_vencida_reprograma_so_pendentes_e_retoma_sem_duplicar(tmp_path, buffer, monkeypatch):
    pasta, _ = _parcial_vencida(tmp_path, buffer, monkeypatch)
    jpath = Path(pasta) / "publicacao.json"
    antes = json.loads(jpath.read_text(encoding="utf-8"))
    op_antes = antes["operacoes"][0]
    confirmado_antes = json.loads(json.dumps(op_antes["destinos"]["youtube"]))
    intencao_antes = op_antes["intencao"]
    novo = "2026-01-02T12:30:00Z"

    publicar_episodio(pasta, agendar=novo)

    depois = json.loads(jpath.read_text(encoding="utf-8"))
    op = depois["operacoes"][0]
    assert depois["resumo"] == "agendado"
    assert op["intencao"]["schedule"] == novo
    for servico in ("instagram", "tiktok"):
        dest = op["destinos"][servico]
        assert dest["estado"]["tipo"] == "confirmado"
        assert dest["wire"]["dueAt"] == novo
    # Rede confirmada: wire, ID e estado intocados; midia/recibo/destinos preservados.
    assert op["destinos"]["youtube"] == confirmado_antes
    assert op["intencao"]["bundle_id"] == intencao_antes["bundle_id"]
    assert op["intencao"]["receipt_sha256"] == intencao_antes["receipt_sha256"]
    assert op["intencao"]["short_sha256"] == intencao_antes["short_sha256"]
    assert depois["short_sha256"] == antes["short_sha256"]
    assert op["intencoes_anteriores"][0]["intencao"] == intencao_antes
    assert op["intencoes_anteriores"][0]["intencao_sha256"] == op_antes["intencao_sha256"]
    assert op["intencoes_anteriores"][0]["motivo"]
    assert [next(iter(p["metadata"])) for p in buffer.posts] == [
        "youtube", "instagram", "tiktok"]
    assert buffer.uploads == 1

    # Retomada depois de tudo confirmado: nao cria de novo, nem repetindo o horario.
    publicar_episodio(pasta)
    publicar_episodio(pasta, agendar=novo)
    assert len(buffer.posts) == 3 and buffer.uploads == 1


def test_parcial_vencida_sem_horario_novo_recusa_antes_de_reenviar(tmp_path, buffer, monkeypatch):
    pasta, _ = _parcial_vencida(tmp_path, buffer, monkeypatch)
    jpath = Path(pasta) / "publicacao.json"
    antes = jpath.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(pasta)
    assert len(buffer.posts) == 1 and buffer.uploads == 1
    assert jpath.read_text(encoding="utf-8") == antes


def test_parcial_vencida_recusa_novo_horario_passado_sem_alterar_journal(tmp_path, buffer, monkeypatch):
    pasta, _ = _parcial_vencida(tmp_path, buffer, monkeypatch)
    jpath = Path(pasta) / "publicacao.json"
    antes = jpath.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="passou|futuro"):
        publicar_episodio(pasta, agendar="2026-01-02T12:00:00Z")
    assert len(buffer.posts) == 1
    assert jpath.read_text(encoding="utf-8") == antes


def test_parcial_com_rede_incerta_recusa_reprogramar(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-02T12:00:00Z")
    pasta = _pasta_verificada(tmp_path)
    original = publicar.criar_post

    def criar_com_incerto(token, entrada):
        if next(iter(entrada["metadata"])) == "instagram":
            raise TimeoutError("resposta perdida")
        return original(token, entrada)

    monkeypatch.setattr(publicar, "criar_post", criar_com_incerto)
    with pytest.raises(RuntimeError, match="incerto"):
        publicar_episodio(pasta, agendar="2026-01-02T12:05:00Z")
    jpath = Path(pasta) / "publicacao.json"
    antes = json.loads(jpath.read_text(encoding="utf-8"))
    assert antes["resumo"] == "incerto"
    posts = len(buffer.posts)

    with pytest.raises(RuntimeError, match="intencao mudou|incerto"):
        publicar_episodio(pasta, agendar="2026-01-02T12:30:00Z")
    assert len(buffer.posts) == posts
    depois = json.loads(jpath.read_text(encoding="utf-8"))
    assert depois["operacoes"][0]["intencao"] == antes["operacoes"][0]["intencao"]
    assert "intencoes_anteriores" not in depois["operacoes"][0]


def test_parcial_com_rede_tentada_recusa_reprogramar(tmp_path, buffer, monkeypatch):
    _relogio(monkeypatch, "2026-01-02T12:00:00Z")
    pasta = _pasta_verificada(tmp_path)
    buffer.falhar = {"instagram"}
    with pytest.raises(RuntimeError, match="Buffer recusou"):
        publicar_episodio(pasta, agendar="2026-01-02T12:05:00Z")
    assert [next(iter(p["metadata"])) for p in buffer.posts] == ["youtube"]
    jpath = Path(pasta) / "publicacao.json"
    antes = json.loads(jpath.read_text(encoding="utf-8"))
    op = antes["operacoes"][0]
    assert op["destinos"]["instagram"]["tentativas"]

    with pytest.raises(RuntimeError, match="intencao mudou"):
        publicar_episodio(pasta, agendar="2026-01-02T12:30:00Z")
    assert [next(iter(p["metadata"])) for p in buffer.posts] == ["youtube"]
    depois = json.loads(jpath.read_text(encoding="utf-8"))
    assert depois["operacoes"][0]["intencao"] == op["intencao"]
    assert "intencoes_anteriores" not in depois["operacoes"][0]


def test_parcial_com_rede_retirada_recusa_reprogramar(tmp_path, buffer, monkeypatch):
    pasta, _ = _parcial_vencida(tmp_path, buffer, monkeypatch)
    jpath = Path(pasta) / "publicacao.json"
    dados = json.loads(jpath.read_text(encoding="utf-8"))
    dados["operacoes"][0]["destinos"]["tiktok"]["estado"] = {
        "tipo": "retirado", "post_id": "p-tiktok", "retirado_em": "2026-01-02T12:06:00Z",
        "motivo": "teste"}
    jpath.write_text(json.dumps(dados), encoding="utf-8")

    with pytest.raises(RuntimeError, match="retirada"):
        publicar_episodio(pasta, agendar="2026-01-02T12:30:00Z")
    assert len(buffer.posts) == 1
    assert json.loads(jpath.read_text(encoding="utf-8"))["operacoes"][0]["intencao"] == \
        dados["operacoes"][0]["intencao"]


def test_thumbnail_ms_vale_no_instagram_e_tiktok_youtube_sem_capa():
    agendado = "2026-10-08T18:00:00-03:00"
    for servico in ("instagram", "tiktok"):
        entrada = montar_input(servico, "c", META, "https://x/y.mp4",
                               agendar=agendado, thumbnail_ms=77250)
        assert entrada["assets"][0]["video"]["metadata"] == {"thumbnailOffset": 77250}
        assert "thumbnailUrl" not in entrada["assets"][0]["video"]
    yt = montar_input("youtube", "c", META, "https://x/y.mp4",
                      agendar=agendado, thumbnail_ms=77250)
    assert "thumbnailOffset" not in yt["assets"][0]["video"]["metadata"]


@pytest.mark.parametrize("servico", ["instagram", "tiktok"])
def test_thumbnail_zero_mira_o_frame_0(servico):
    entrada = montar_input(servico, "c", META, "https://x/y.mp4",
                           agendar="2026-10-08T18:00:00-03:00", thumbnail_ms=0)
    assert entrada["assets"][0]["video"]["metadata"] == {"thumbnailOffset": 0}


def test_publicar_usa_offset_zero_da_capa_no_frame_0(tmp_path, buffer):
    pasta = _pasta_verificada(tmp_path)
    sha = hashlib.sha256(b"video").hexdigest()
    (tmp_path / "capa.json").write_text(json.dumps(
        {"offset_ms": 0, "short_sha256": sha, "segundos": 0}))
    _refresh_receipt(tmp_path)
    publicar_episodio(pasta, rascunho=True)
    offsets = {next(iter(p["metadata"])): p["assets"][0]["video"]["metadata"].get("thumbnailOffset")
               for p in buffer.posts}
    assert offsets == {"youtube": None, "instagram": 0, "tiktok": 0}


def test_publicar_usa_offset_da_cartela_so_com_capa_json_do_mesmo_video(tmp_path, buffer, capsys):
    pasta = _pasta_verificada(tmp_path)
    sha = hashlib.sha256(b"video").hexdigest()
    (tmp_path / "capa.json").write_text(json.dumps({"offset_ms": 77250, "short_sha256": sha}))
    _refresh_receipt(tmp_path)
    publicar_episodio(pasta, rascunho=True)
    offsets = {next(iter(p["metadata"])): p["assets"][0]["video"]["metadata"].get("thumbnailOffset")
               for p in buffer.posts}
    assert offsets == {"youtube": None, "instagram": 77250, "tiktok": 77250}


def test_capa_json_de_outro_video_cai_no_offset_padrao(tmp_path, buffer):
    pasta = _pasta_verificada(tmp_path)
    (tmp_path / "capa.json").write_text(json.dumps({"offset_ms": 77250, "short_sha256": "velho"}))
    _refresh_receipt(tmp_path)
    publicar_episodio(pasta, rascunho=True)
    assert {p["assets"][0]["video"]["metadata"].get("thumbnailOffset") for p in buffer.posts
            if "youtube" not in p["metadata"]} == {1500}
def test_texto_do_post_leva_credito_da_trilha_entre_descricao_e_hashtags():
    texto = texto_do_post({**META, "credito": "🎵 Inner Sanctum — Kevin MacLeod (incompetech.com)"})
    assert texto == (f"{META['descricao']}\n\n🎵 Inner Sanctum — Kevin MacLeod (incompetech.com)\n\n"
                     "#terror #mistério #shortsterror")
    assert "🎵 Faixa — Autor" in texto_do_post({**META, "credito": "Faixa — Autor"})
    assert "🎵" not in texto_do_post(META)


def test_legacy_sidecar_fallback_does_not_prove_rights(tmp_path):
    from dramamuse.publicar import credito_do_episodio
    (tmp_path / "manifesto.json").write_text(json.dumps({"trilha": "track.mp3", "credito": "partial"}))
    (tmp_path / "post.md").write_text("🎵 Author only")
    with pytest.raises(RuntimeError, match="missing"):
        credito_do_episodio(str(tmp_path))


def _refresh_receipt(tmp_path):
    """Re-verificacao legitima: tentativa e bundle novos, com a midia do disco."""
    from dramamuse import artifacts
    old = json.loads((tmp_path / "verificacao.json").read_text())
    artifacts.record_render_rights(tmp_path, None)
    attempt = artifacts.invalidate(tmp_path, "in_progress")
    bundle, identity = artifacts.snapshot(tmp_path)
    artifacts.atomic_json(tmp_path / "verificacao.json", {
        **old, **identity, "attempt": attempt,
        "short_sha256": hashlib.sha256((tmp_path / "short.mp4").read_bytes()).hexdigest()})


def _episodio_offline(tmp_path, monkeypatch):
    """Pasta verificada + Buffer e Cloudinary fake, sem rede."""
    pasta = _pasta_verificada(tmp_path)
    corpo = (tmp_path / "short.mp4").read_bytes()
    from test_host_cloudinary import resposta, transporte, upload_bytes
    registros = transporte(monkeypatch, upload=resposta(upload_bytes(bytes=len(corpo))),
                           download=resposta(corpo))
    falso = BufferFalso()
    monkeypatch.setattr(publicar, "_graphql", falso.graphql)
    for k, v in {"DRAMAMUSE_PERFIL": "en_folclore", "BUFFER_API_KEY": "fake",
                 "BUFFER_CHANNEL_YOUTUBE": "yt1", "BUFFER_CHANNEL_INSTAGRAM": "ig1",
                 "BUFFER_CHANNEL_TIKTOK": "tt1", "CLOUDINARY_CLOUD_NAME": "offline-cloud",
                 "CLOUDINARY_API_KEY": "fake-key", "CLOUDINARY_API_SECRET": "fake-secret"}.items():
        monkeypatch.setenv(k, v)
    for k in ("BUFFER_ORG", "DRAMAMUSE_HOST", "DRAMAMUSE_MAX_REQUESTS"):
        monkeypatch.delenv(k, raising=False)
    return pasta, falso, registros


def test_cli_publicar_abre_escopo_de_custo_para_o_host(tmp_path, monkeypatch):
    from dramamuse import cli
    from test_host_cloudinary import SECURE_URL
    pasta, falso, registros = _episodio_offline(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("sys.argv", ["dramamuse", "--publicar", "--episodio", pasta, "--rascunho"])
    cli.main()
    assert [r[0] for r in registros] == ["POST", "GET"]
    assert registros[0][1].endswith("/video/upload")
    assert len(falso.posts) == 3
    assert {p["assets"][0]["video"]["url"] for p in falso.posts} == {SECURE_URL}
    chave = hashlib.sha256(str(Path(pasta).resolve()).encode()).hexdigest()
    run = json.loads((tmp_path.parent / ".budgets" / chave / "run.json").read_text())
    assert run["limite"] == 100
    assert run["reservas"] == {"cloudinary": 2}
    assert run["concluido"] is True


def test_publicar_sem_escopo_de_custo_continua_fechado(tmp_path, monkeypatch):
    pasta, falso, registros = _episodio_offline(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="orcamento"):
        publicar_episodio(pasta, rascunho=True)
    assert registros == [] and falso.posts == []


def test_modelado_verificado_publica_pelo_perfil_do_canal(tmp_path, buffer):
    res = publicar_episodio(_pasta_verificada(tmp_path, perfil="en_modelado"), rascunho=True)
    assert [r["id"] for r in res] == ["p-youtube", "p-instagram", "p-tiktok"]


def _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch):
    pasta = _pasta_verificada(tmp_path)
    publicar_episodio(pasta, servicos=["youtube"], rascunho=True)
    journal_data = json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))
    op = journal_data["operacoes"][0]
    remote = {
        "id": "p-youtube",
        "channelId": "yt1",
        "channelService": "youtube",
        "status": "draft",
        "text": op["intencao"]["templates"]["youtube"]["text"],
        "assets": [{"source": op["hosted"]["url"], "type": "video"}],
    }
    monkeypatch.setattr(publicar, "consultar_post", lambda *a: dict(remote))
    return pasta, remote


def test_queda_entre_attempting_edit_e_edit_post_retoma_draft_com_um_unico_post(tmp_path, buffer, monkeypatch):
    pasta, remote = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    horario = "2026-10-10T18:00:00-03:00"

    def queda_antes_edit(token, wire):
        salvo = json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))
        assert salvo["operacoes"][0]["destinos"]["youtube"]["estado"]["tipo"] == "tentando"
        raise SystemExit(9)

    monkeypatch.setattr(publicar, "editar_post", queda_antes_edit)
    with pytest.raises(SystemExit):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    from dramamuse.journal_publicacao import Journal
    recarregado = Journal(pasta)
    dest = recarregado.operation["destinos"]["youtube"]
    assert dest["estado"]["tipo"] == "incerto"
    assert dest["estado"]["post_id"] == "p-youtube"
    assert dest["agendamento"]["dueAt"] == horario

    editados = []

    def edit_ok(token, wire):
        editados.append(wire)
        remote.update(status="scheduled", dueAt=wire["dueAt"])
        return dict(remote)

    monkeypatch.setattr(publicar, "editar_post", edit_ok)
    res = publicar.agendar_rascunho(pasta, ["youtube"], horario)
    assert res[0]["id"] == "p-youtube"
    assert res[0]["estado_editorial"] == "agendado"
    assert len(editados) == 1
    assert len(buffer.posts) == 1
    assert json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))["resumo"] == "agendado"


def test_queda_apos_edit_remoto_antes_de_confirmar_retoma_scheduled_sem_reeditar(tmp_path, buffer, monkeypatch):
    pasta, remote = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    horario = "2026-10-10T18:00:00-03:00"

    def queda_apos_edit(token, wire):
        remote.update(status="scheduled", dueAt=wire["dueAt"])
        raise SystemExit(9)

    monkeypatch.setattr(publicar, "editar_post", queda_apos_edit)
    with pytest.raises(SystemExit):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    from dramamuse.journal_publicacao import Journal
    assert Journal(pasta).operation["destinos"]["youtube"]["estado"]["tipo"] == "incerto"

    monkeypatch.setattr(publicar, "editar_post", lambda *a: pytest.fail("nao deve reeditar post ja agendado"))
    res = publicar.agendar_rascunho(pasta, ["youtube"], horario)
    assert res[0]["id"] == "p-youtube"
    assert res[0]["estado_editorial"] == "agendado"
    assert len(buffer.posts) == 1
    assert json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))["resumo"] == "agendado"


def test_queda_entre_attempting_edit_e_edit_post_retoma_mesmo_instante_em_utc(tmp_path, buffer, monkeypatch):
    pasta, remote = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    horario_brt = "2026-10-10T18:00:00-03:00"
    horario_utc = "2026-10-10T21:00:00Z"

    monkeypatch.setattr(publicar, "editar_post", lambda *a: (_ for _ in ()).throw(SystemExit(9)))
    with pytest.raises(SystemExit):
        publicar.agendar_rascunho(pasta, ["youtube"], horario_brt)

    from dramamuse.journal_publicacao import Journal
    assert Journal(pasta).operation["destinos"]["youtube"]["estado"]["tipo"] == "incerto"

    editados = []

    def edit_ok(token, wire):
        editados.append(wire)
        remote.update(status="scheduled", dueAt=horario_utc)
        return dict(remote)

    monkeypatch.setattr(publicar, "editar_post", edit_ok)
    res = publicar.agendar_rascunho(pasta, ["youtube"], horario_utc)
    assert res[0]["id"] == "p-youtube"
    assert res[0]["estado_editorial"] == "agendado"
    assert len(editados) == 1
    assert editados[0]["dueAt"] == horario_brt
    assert len(buffer.posts) == 1
    assert Journal(pasta).observation("youtube").post_id == "p-youtube"
    assert json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))["resumo"] == "agendado"


def test_incerto_de_edit_com_outro_horario_ou_falha_remota_continua_recusado(tmp_path, buffer, monkeypatch):
    pasta, remote = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    horario = "2026-10-10T18:00:00-03:00"
    outro = "2026-10-11T18:00:00-03:00"

    monkeypatch.setattr(publicar, "editar_post", lambda *a: (_ for _ in ()).throw(SystemExit(9)))
    with pytest.raises(SystemExit):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    monkeypatch.setattr(publicar, "editar_post", lambda *a: pytest.fail("edit nao deve ser chamado"))
    with pytest.raises(RuntimeError, match="intencao de agendamento mudou"):
        publicar.agendar_rascunho(pasta, ["youtube"], outro)

    remote["status"] = "sent"
    with pytest.raises(RuntimeError, match="nao e rascunho"):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    def consulta_falha(*a):
        raise TimeoutError("consulta falhou")

    monkeypatch.setattr(publicar, "consultar_post", consulta_falha)
    with pytest.raises(TimeoutError):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    salvo = json.loads((Path(pasta) / "publicacao.json").read_text(encoding="utf-8"))
    assert salvo["operacoes"][0]["destinos"]["youtube"]["estado"]["tipo"] == "incerto"


def test_journal_adulterado_com_post_nao_dict_em_edit_recusa_com_runtime_error(tmp_path, buffer, monkeypatch):
    pasta, _ = _preparar_edicao_rascunho_falsa(tmp_path, buffer, monkeypatch)
    horario = "2026-10-10T18:00:00-03:00"

    monkeypatch.setattr(publicar, "editar_post", lambda *a: (_ for _ in ()).throw(SystemExit(9)))
    with pytest.raises(SystemExit):
        publicar.agendar_rascunho(pasta, ["youtube"], horario)

    from dramamuse.journal_publicacao import Journal
    Journal(pasta)  # transita tentando -> incerto no disco
    arq = Path(pasta) / "publicacao.json"
    dados = json.loads(arq.read_text(encoding="utf-8"))
    dados["operacoes"][0]["destinos"]["youtube"]["tentativas"][-1]["anterior"]["post"] = ["p-youtube"]
    arq.write_text(json.dumps(dados), encoding="utf-8")

    with pytest.raises(RuntimeError, match="vinculacao historica causal completa"):
        Journal(pasta).observation("youtube")


def test_incerto_de_create_ou_delete_continua_recusado_em_agendar_rascunho(tmp_path, buffer, monkeypatch):
    (tmp_path / "c").mkdir()
    pasta_create = _pasta_verificada(tmp_path / "c")
    orig_graphql = buffer.graphql

    def graphql_create_incerto(token, query, variaveis=None):
        res = orig_graphql(token, query, variaveis)
        if "createPost" in query:
            res["createPost"]["post"]["status"] = "error"
        return res

    monkeypatch.setattr(publicar, "_graphql", graphql_create_incerto)
    with pytest.raises(RuntimeError, match="incerto"):
        publicar_episodio(pasta_create, servicos=["youtube"], rascunho=True)
    with pytest.raises(RuntimeError, match="incerto exige reconciliacao"):
        publicar.agendar_rascunho(pasta_create, ["youtube"], "2026-10-10T18:00:00-03:00")

    monkeypatch.setattr(publicar, "_graphql", orig_graphql)
    (tmp_path / "d").mkdir()
    pasta_del, remote = _preparar_edicao_rascunho_falsa(tmp_path / "d", buffer, monkeypatch)
    monkeypatch.setattr(publicar, "editar_post", lambda token, wire: {**remote, "status": "scheduled", "dueAt": wire["dueAt"]})
    publicar.agendar_rascunho(pasta_del, ["youtube"], "2099-01-01T18:00:00-03:00")

    def graphql_delete_erro(token, query, variaveis=None):
        if "deletePost" in query:
            raise TimeoutError("delete perdeu resposta")
        return orig_graphql(token, query, variaveis)

    monkeypatch.setattr(publicar, "_graphql", graphql_delete_erro)
    with pytest.raises(RuntimeError, match="deletePost sem conclusao"):
        publicar.retirar_publicacao(pasta_del, "teste")
    with pytest.raises(RuntimeError, match="incerto exige reconciliacao"):
        publicar.agendar_rascunho(pasta_del, ["youtube"], "2099-01-01T18:00:00-03:00")
