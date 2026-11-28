"""Testes do modelo da publicação: recibo vigente, retirada segura e terminal.

Inclui o CONTRAEXEMPLO do journal `preparado` + recibo re-verificado (deploy):
a retomada documentada ("journal preparado sem envio retoma") fica travada para
sempre porque `publicar.py` amarra a intenção ao sha256 do arquivo
`verificacao.json`, e toda re-verificação grava outro arquivo.
"""
from __future__ import annotations

import inspect
import json
import textwrap

import pytest

from dramamuse import artifacts, publicar
from dramamuse.journal_publicacao import Journal
from tests.formal.modelo_publicacao import EstadoBuffer
from tests.formal.modelo_publicacao_recibo import (
    S1,
    BufferEspiao,
    Violacao,
    _instalar_ambiente_modelo,
    _pasta_aprovada,
    _reverificar,
    checar_adulteracoes,
    checar_retiradas,
)


def _mutante(modulo, nome: str, trocas: list[tuple[str, str]]):
    fonte = textwrap.dedent(inspect.getsource(getattr(modulo, nome)))
    for antigo, novo in trocas:
        assert fonte.count(antigo) == 1, (
            f"forma de {modulo.__name__}.{nome} mudou; sincronize a mutação: {antigo!r}")
        fonte = fonte.replace(antigo, novo)
    namespace = dict(modulo.__dict__)
    exec(compile(fonte, f"<{nome}-mutante>", "exec"), namespace)
    return namespace[nome]


def test_v1_nenhuma_mutacao_remota_sem_recibo_aprovado(tmp_path):
    resultados = checar_adulteracoes(tmp_path)
    assert len(resultados) == 11 * 3
    # Controle positivo: pasta intacta publica (`createPost`) e agenda rascunho
    # (`editPost` com horário); pasta re-verificada sem journal também publica.
    for chave in ("intacta/agendado", "intacta/rascunho",
                  "reverificado/agendado", "reverificado/rascunho"):
        buf, erro = resultados[chave]
        assert erro is None, (chave, erro)
        assert len(buf.criacoes) == 1, chave
        assert buf.edicoes == [], chave
    buf_edit, erro_edit = resultados["intacta/agendar_rascunho"]
    assert erro_edit is None, ("intacta/agendar_rascunho", erro_edit)
    assert buf_edit.criacoes == []
    assert len(buf_edit.edicoes) == 1
    assert buf_edit.edicoes[0]["wire"]["dueAt"] == S1
    assert buf_edit.edicoes[0]["wire"]["saveToDraft"] is False
    permitidas = {
        "intacta/agendado",
        "intacta/rascunho",
        "intacta/agendar_rascunho",
        "reverificado/agendado",
        "reverificado/rascunho",
    }
    for chave, (buf, erro) in resultados.items():
        if chave in permitidas:
            continue
        assert erro is not None, f"{chave}: deveria ter sido bloqueada"
        assert buf.criacoes == [], f"{chave}: mutou o Buffer com recibo inválido"
        assert buf.edicoes == [], f"{chave}: editPost rodou com recibo inválido"
    print(f"\nV1: {len(resultados)} (adulteração × entrada) sem create/edit com recibo inválido")


def test_v2_v3_retirada_nunca_apaga_fora_do_horario_e_e_terminal(tmp_path):
    vistos = checar_retiradas(tmp_path)
    assert len(vistos) == 9 * 3
    apagou_sent = [chave for chave in vistos
                   if ("remoto_sent" in chave or "remoto_sending" in chave)
                   and any(a["apagou"] for a in vistos[chave].apagadas)]
    assert apagou_sent == []
    passado = [chave for chave in vistos if "passado" in chave
               and any(a["apagou"] for a in vistos[chave].apagadas)]
    assert passado == []
    sem_horario = [chave for chave in vistos if "sem_horario" in chave
                   and any(a["apagou"] for a in vistos[chave].apagadas)]
    assert sem_horario == []
    no_ar = [chave for chave in vistos if "no_ar" in chave
             and any(a["apagou"] for a in vistos[chave].apagadas)]
    assert no_ar == []
    assert any(a["apagou"] for a in vistos["confirmado_agendado/ok"].apagadas)
    print(f"\nV2/V3: {len(vistos)} (estado × desfecho), nenhum delete fora do horário")


def test_mutacao_sem_conferir_inventario_publica_video_alterado(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "_conferir_vinculo", _mutante(
        artifacts, "_conferir_vinculo",
        [("    if (inventory(pasta) != receipt[\"inventory\"] or inventory(bundle) != receipt[\"inventory\"]\n"
          "            or contract(pasta) != receipt[\"contract\"]):\n"
          "        raise ValueError(\"artifact or effective contract changed\")\n",
          "    if contract(pasta) != receipt[\"contract\"]:\n"
          "        raise ValueError(\"artifact or effective contract changed\")\n")]))
    with pytest.raises(Violacao) as erro:
        checar_adulteracoes(tmp_path)
    assert erro.value.invariante == "V1"
    assert "short_mp4/agendado" in str(erro.value)
    print("\n" + str(erro.value))


def _mutante_de_publicar(nome: str, trocas: list[tuple[str, str]]):
    """Mutante que continua enxergando os patches de `publicar` (GraphQL falso).

    `_mutante` copia o `__dict__` do módulo; a chamada direta a `_graphql` no
    corpo do mutante usaria a função REAL (rede). Delega ao atributo vivo.
    """
    mutante = _mutante(publicar, nome, trocas)
    # O installer do modelo troca estas funções em `publicar`; o mutante tem um
    # __dict__ copiado e precisa ver o atributo vivo, não a forma original.
    for chave in ("_graphql", "_host_verified", "_canais_da_conta", "canais_do_perfil",
                  "criar_post", "consultar_post", "editar_post"):
        mutante.__globals__[chave] = (
            lambda vivo: lambda *a, **k: getattr(publicar, vivo)(*a, **k))(chave)
    return mutante


def test_mutacao_retirada_sem_guarda_de_sent_apaga_post_no_ar(tmp_path, monkeypatch):
    monkeypatch.setattr(publicar, "retirar_publicacao", _mutante_de_publicar(
        "retirar_publicacao",
        [("                if observed.get(\"status\") in {\"sent\", \"sending\"}:\n"
          "                    raise RuntimeError(f\"retirada bloqueada: post em {service} ja foi enviado \"\n"
          "                                       f\"({observed.get('status')})\")\n", "")]))
    with pytest.raises(Violacao) as erro:
        checar_retiradas(tmp_path)
    assert erro.value.invariante == "V2"
    assert "sent=True" in str(erro.value)
    print("\n" + str(erro.value))


def test_mutacao_retirada_sem_guarda_de_no_ar_apaga_post_no_ar(tmp_path, monkeypatch):
    monkeypatch.setattr(publicar, "_recusar_retirada_depois_do_horario", _mutante(
        publicar, "_recusar_retirada_depois_do_horario",
        [("        if post and post.get(\"estado_editorial\") == \"no_ar\":\n"
          "            raise RuntimeError(f\"publicacao em {service} ja esta no ar; retirada bloqueada\")\n",
          "")]))
    with pytest.raises(Violacao) as erro:
        checar_retiradas(tmp_path)
    assert erro.value.invariante == "V2"
    assert "no_ar=True" in str(erro.value)
    print("\n" + str(erro.value))


def test_mutacao_delete_sem_gravar_retirado_perde_a_terminalidade(tmp_path, monkeypatch):
    monkeypatch.setattr(publicar, "retirar_publicacao", _mutante_de_publicar(
        "retirar_publicacao",
        [("                if resposta.get(\"id\") != post_id:\n"
          "                    journal.uncertain(service, \"deletePost sem conclusao\", post_id=post_id)\n"
          "                    raise RuntimeError(\"retirada incompleta: deletePost nao confirmou o mesmo \"\n"
          "                                       \"post; estado incerto preservado\")\n"
          "                journal.retired(service, post_id, motivo)\n",
          "                if resposta.get(\"id\") != post_id:\n"
          "                    journal.uncertain(service, \"deletePost sem conclusao\", post_id=post_id)\n"
          "                    raise RuntimeError(\"retirada incompleta: deletePost nao confirmou o mesmo \"\n"
          "                                       \"post; estado incerto preservado\")\n")]))
    with pytest.raises(Violacao) as erro:
        checar_retiradas(tmp_path)
    assert erro.value.invariante == "V3"
    assert "não 'retirado'" in str(erro.value)
    print("\n" + str(erro.value))


def test_mutacao_wire_agendado_sem_dueat_vira_addtoqueue(tmp_path, monkeypatch):
    monkeypatch.setattr(publicar, "montar_input", _mutante(
        publicar, "montar_input",
        [("    if agendar:\n"
          "        entrada[\"dueAt\"] = agendar\n", "")]))
    with pytest.raises(Violacao) as erro:
        checar_adulteracoes(tmp_path)
    assert erro.value.invariante == "V4"
    assert "dueAt=None" in str(erro.value)
    print("\n" + str(erro.value))


# --- CONTRAEXEMPLO (publicação): preparado + re-verificação ------------------
@pytest.mark.xfail(
    strict=True,
    reason=(
        "contraexemplo: publicar_episodio(preparado) -> host falha -> journal fica "
        "preparado (nada foi enviado); uma re-verificação legítima (mesmo inventário, "
        "mesmo short.mp4, tentativa nova, ex. deploy que muda a política) grava outro "
        "verificacao.json; a retomada morre em 'intencao de publicacao mudou' para "
        "sempre. Causa: publicar._montar_intencao (l. 456) amarra "
        "receipt_sha256 = sha do arquivo e _validate_active_binding (l. 390-396, "
        "chamada em l. 475) recusa antes do ramo que re-prepara `preparado` (l. 482)."),
)
def test_preparado_retoma_depois_de_reverificacao_sem_mudar_o_video(tmp_path):
    pasta = tmp_path / "ep"
    _pasta_aprovada(pasta)
    hosts = {"n": 0}

    def host_falha_uma_vez(path, sha):
        hosts["n"] += 1
        if hosts["n"] == 1:
            raise RuntimeError("host fora do ar (modelo)")
        return publicar.HostedMedia(sha, "v1", "https://offline.invalid/v.mp4")

    espiao = BufferEspiao(EstadoBuffer.vazio(("youtube",)), str(pasta))
    with _instalar_ambiente_modelo(pasta, espiao):
        original_host = publicar._host_verified
        publicar._host_verified = host_falha_uma_vez
        try:
            with pytest.raises(RuntimeError, match="host fora do ar"):
                publicar.publicar_episodio(
                    str(pasta), servicos=["youtube"], agendar=S1)
        finally:
            publicar._host_verified = original_host
    assert json.loads((pasta / "publicacao.json").read_text())["resumo"] == "preparado"
    assert espiao.criacoes == []

    _reverificar(pasta)
    assert Journal(str(pasta)).data["resumo"] == "preparado"

    with _instalar_ambiente_modelo(pasta, espiao):
        publicar.publicar_episodio(str(pasta), servicos=["youtube"], agendar=S1)
    assert len(espiao.criacoes) == 1, "retomada do preparado não publicou"
