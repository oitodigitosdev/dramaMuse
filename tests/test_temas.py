import builtins
import io
import json
import os
import socket
import sys
from collections import Counter

import pytest
import requests

from dramamuse.temas import (_nota_score, abastecer, combinar, maior_similaridade,
                             similaridade)

RESPOSTAS_BOAS = {
    "nicho": {"type": "choice", "choice": "caso_estranho"},
    "gancho": {"type": "score", "score": 2.0},
    "open_loop": {"type": "score", "score": 2.0},
    "monetizacao": {"type": "noul", "noul": 0.95},
    "repete_historico": {"type": "noul", "noul": 0.05},
    "viabilidade": {"type": "noul", "noul": 0.9},
}


def test_similaridade_pegta_repeticao_de_premissa():
    assert similaridade("a babá ouviu a criança no interfone às 3h",
                        "a babá ouviu a criança no interfone as tres da manha") > 0.8
    assert similaridade("o porteiro recebeu encomenda para o 402 lacrado",
                        "a foto da formatura tinha um aluno a mais") < 0.3


def test_maior_similaridade_aponta_o_culpado():
    ratio, alvo = maior_similaridade("o cachorro latia para a janela fechada",
                                     ["tema de futebol", "o cachorro latia para a janela do quarto"])
    assert ratio > 0.7
    assert "cachorro" in alvo


def test_combinar_aceita_tema_bom():
    nota, motivos = combinar(RESPOSTAS_BOAS)
    assert not motivos
    assert nota > 0.8


def test_combinar_rejeita_fora_do_nicho_e_repetido():
    respostas = dict(RESPOSTAS_BOAS, nicho={"choice": "fora_do_nicho"},
                     repete_historico={"noul": 0.95})
    nota, motivos = combinar(respostas)
    assert any("nicho" in m for m in motivos)
    assert any("repete" in m for m in motivos)
    assert nota < 0.8
    assert nota < combinar(RESPOSTAS_BOAS)[0]


def test_combinar_rejeita_monetizacao():
    respostas = dict(RESPOSTAS_BOAS, monetizacao={"noul": 0.1})
    _, motivos = combinar(respostas)
    assert motivos == ["monetizacao=0.10"]


def test_nota_score_normaliza_escalas():
    assert _nota_score({"score": 2.0}, 3) == 1.0
    assert _nota_score({"score": 0}, 3) == 0.0
    assert _nota_score({"score": 1.0}, 3) == 0.5
    assert abs(_nota_score({"score": 1.43}, 3) - 0.715) < 1e-9
    assert _nota_score(None, 3) == 0.0


def test_abastecer_grava_na_fila_sem_dependencias_externas(tmp_path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("META_API_KEY", raising=False)
    monkeypatch.delenv("MUSE", raising=False)
    fila = tmp_path / "temas.txt"
    fila.write_text("tema ja existente na fila\n", encoding="utf-8")
    aceitos = abastecer(2, temas_txt=str(fila),
                        historico_txt=str(tmp_path / "sem_historico.txt"), dry_run=True)
    assert len(aceitos) == 2
    linhas = fila.read_text(encoding="utf-8").splitlines()
    assert linhas[0] == "tema ja existente na fila"
    assert linhas[1:] == aceitos
    assert not os.environ.get("TYPESAFE_API_KEY")


def test_prompt_e_juiz_de_temas_usam_o_formato_do_contrato():
    from dramamuse.temas import PROMPT_SISTEMA, _perguntas
    assert "38-42s, 5-7 cenas, ~120 palavras de narracao" in PROMPT_SISTEMA
    viab = _perguntas()["viabilidade"]["instructions"]
    assert "38-42s, 5-7 cenas, ~120 palavras de narracao" in viab
    assert viab.startswith("The theme fits a short of")
    # Jev instructions/criteria are English
    assert _perguntas()["nicho"]["instructions"].startswith("Which niche")
    assert "Everyday supernatural" in _perguntas()["nicho"]["criteria"]["relato_sobrenatural"]


def test_abastecer_dry_run_com_chave_nao_chama_jev(tmp_path, monkeypatch):
    from dramamuse import temas
    chamadas = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.delenv("META_API_KEY", raising=False)
    monkeypatch.delenv("MUSE", raising=False)
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a) or {})
    fila = tmp_path / "temas.txt"
    fila.write_text("", encoding="utf-8")
    aceitos = temas.abastecer(1, temas_txt=str(fila),
                              historico_txt=str(tmp_path / "h.txt"), dry_run=True)
    assert aceitos and chamadas == []


TEMA_NOVO = "O vigia encontrou uma porta no corredor vazio que desaparecia toda vez que ele piscava"
TEMA_USADO = "A professora ouviu o nome do aluno morto sendo chamado na lista da turma"
RECUSAS_OFFLINE = [
    (flag, False, "DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada")
    for flag in ("1", "true", "yes", "on", "  TRUE  ")
] + [
    (flag, dry_run, "DRAMAMUSE_EN_DRY invalido; execucao recusada")
    for flag in ("maybe", "2") for dry_run in (False, True)
]


@pytest.fixture
def observar_abastecer(tmp_path, monkeypatch):
    from dramamuse import cli, temas

    fila = tmp_path / "temas.txt"
    historico = tmp_path / "temas_historico.txt"
    fila.write_text("tema existente na fila\n", encoding="utf-8")
    historico.write_text(TEMA_USADO + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    efeitos = Counter(dict.fromkeys(
        ("historico", "candidatos", "dedup", "avaliacao", "transporte", "io", "socket"), 0))
    payloads = []
    dotenv = []
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: dotenv.append("neutralizado"))

    def bloquear_socket(*args, **kwargs):
        efeitos["socket"] += 1
        raise AssertionError("teste de abastecer tentou acessar a rede")

    monkeypatch.setattr(socket.socket, "connect", bloquear_socket)
    monkeypatch.setattr(socket.socket, "connect_ex", bloquear_socket)
    monkeypatch.setattr(socket, "create_connection", bloquear_socket)

    def observar(entrada, candidatos, dry_run):
        def transporte(url, **kwargs):
            efeitos["transporte"] += 1
            payloads.append({"url": url, "body": kwargs["json"]})
            resposta = requests.Response()
            resposta.status_code = 200
            dados = ({"answers": RESPOSTAS_BOAS} if url.endswith("/systemone") else
                     {"choices": [{"message": {"content": json.dumps({"temas": candidatos})}}]})
            resposta._content = json.dumps(dados).encode()
            return resposta

        def contar(nome, funcao):
            def chamada(*args, **kwargs):
                efeitos[nome] += 1
                return funcao(*args, **kwargs)
            return chamada

        caminhos = {str(fila), str(historico), fila.name, historico.name}

        def contar_io(funcao):
            def chamada(caminho, *args, **kwargs):
                if isinstance(caminho, (str, os.PathLike)) and os.fspath(caminho) in caminhos:
                    efeitos["io"] += 1
                return funcao(caminho, *args, **kwargs)
            return chamada

        with monkeypatch.context() as m:
            m.setattr(temas.requests, "post", transporte)
            m.setattr(temas, "ler_historico", contar("historico", temas.ler_historico))
            # Uma resposta vazia da fonte tambem deve ser recusada antes de chamar a fonte.
            fonte = temas.gerar_candidatos if candidatos else lambda *a, **k: []
            m.setattr(temas, "gerar_candidatos", contar("candidatos", fonte))
            m.setattr(temas, "maior_similaridade", contar("dedup", temas.maior_similaridade))
            m.setattr(temas, "avaliar", contar("avaliacao", temas.avaliar))
            m.setattr(builtins, "open", contar_io(builtins.open))
            m.setattr(io, "open", contar_io(io.open))
            m.setattr(os.path, "exists", contar_io(os.path.exists))
            if entrada == "api":
                return temas.abastecer(1, str(fila), str(historico), dry_run=dry_run)
            m.setattr(sys, "argv", ["dramamuse", "--abastecer-temas", "1",
                                    "--temas", str(fila)] + (["--dry-run"] if dry_run else []))
            return cli.main()

    return observar, fila, historico, efeitos, payloads, dotenv


def _sem_efeito_do_cli_legado(erro, efeitos, payloads, dotenv):
    assert "forma legada removida" in str(erro.value)
    assert dict(efeitos) == {"historico": 0, "candidatos": 0, "dedup": 0,
                             "avaliacao": 0, "transporte": 0, "io": 0, "socket": 0}
    assert payloads == []
    assert dotenv == ["neutralizado"]


@pytest.mark.parametrize("entrada", ["api", "cli"])
@pytest.mark.parametrize("cenario", ["elegivel", "duplicados", "vazio"])
@pytest.mark.parametrize("flag,dry_run,mensagem", RECUSAS_OFFLINE)
def test_abastecer_recusa_offline_antes_de_qualquer_efeito(
        observar_abastecer, monkeypatch, entrada, cenario, flag, dry_run, mensagem):
    observar, fila, historico, efeitos, payloads, dotenv = observar_abastecer
    monkeypatch.setenv("DRAMAMUSE_EN_DRY", flag)
    monkeypatch.setenv("META_API_KEY", "sentinela-fake-sem-credencial")
    monkeypatch.setenv("TYPESAFE_API_KEY", "sentinela-fake-sem-credencial")
    candidatos = {"elegivel": [TEMA_NOVO], "duplicados": [TEMA_USADO], "vazio": []}[cenario]
    if cenario == "vazio":
        fila.unlink()
        historico.unlink()
    antes = {p.name: p.read_bytes() for p in fila.parent.iterdir() if p.is_file()}
    if entrada == "cli":
        with pytest.raises(SystemExit) as erro:
            observar(entrada, candidatos, dry_run)
        _sem_efeito_do_cli_legado(erro, efeitos, payloads, dotenv)
        assert {p.name: p.read_bytes() for p in fila.parent.iterdir() if p.is_file()} == antes
        return
    with pytest.raises(RuntimeError) as erro:
        observar(entrada, candidatos, dry_run)
    assert str(erro.value) == mensagem
    assert dict(efeitos) == {"historico": 0, "candidatos": 0, "dedup": 0,
                             "avaliacao": 0, "transporte": 0, "io": 0, "socket": 0}
    assert payloads == []
    assert dotenv == []
    assert {p.name: p.read_bytes() for p in fila.parent.iterdir() if p.is_file()} == antes


@pytest.mark.parametrize("entrada", ["api", "cli"])
@pytest.mark.parametrize("flag", [None, "", "0", "false", "no", "off", "  FALSE  "])
def test_abastecer_flag_falsy_preserva_execucao_real_com_transporte_fake(
        observar_abastecer, monkeypatch, capsys, entrada, flag):
    observar, fila, historico, efeitos, payloads, dotenv = observar_abastecer
    if flag is None:
        monkeypatch.delenv("DRAMAMUSE_EN_DRY", raising=False)
    else:
        monkeypatch.setenv("DRAMAMUSE_EN_DRY", flag)
    monkeypatch.setenv("META_API_KEY", "sentinela-fake-sem-credencial")
    monkeypatch.setenv("TYPESAFE_API_KEY", "sentinela-fake-sem-credencial")
    historico_antes = historico.read_bytes()
    if entrada == "cli":
        with pytest.raises(SystemExit) as erro:
            observar(entrada, [TEMA_NOVO], False)
        _sem_efeito_do_cli_legado(erro, efeitos, payloads, dotenv)
        assert fila.read_text(encoding="utf-8") == "tema existente na fila\n"
        assert historico.read_bytes() == historico_antes
        return
    resultado = observar(entrada, [TEMA_NOVO], False)
    assert resultado == ([TEMA_NOVO] if entrada == "api" else None)
    assert fila.read_text(encoding="utf-8") == "tema existente na fila\n" + TEMA_NOVO + "\n"
    assert historico.read_bytes() == historico_antes
    assert efeitos["transporte"] == 2 and efeitos["socket"] == 0
    assert efeitos["historico"] == efeitos["candidatos"] == efeitos["dedup"] == efeitos["avaliacao"] == 1
    assert efeitos["io"] > 0
    assert payloads[0]["url"].endswith("/chat/completions")
    assert "Gere 6 temas novos" in payloads[0]["body"]["messages"][1]["content"]
    assert payloads[1]["body"]["state"] == {
        "theme": TEMA_NOVO, "themes_already_used": [TEMA_USADO, "tema existente na fila"]}
    saida = capsys.readouterr().out
    assert "Abastecido (Jev (TypeSafe)): 1 tema(s) na fila de 1 candidatos." in saida
    assert ("Concluido." in saida) == (entrada == "cli")
    assert dotenv == (["neutralizado"] if entrada == "cli" else [])


@pytest.mark.parametrize("entrada", ["api", "cli"])
@pytest.mark.parametrize("flag", ["1", "true", "yes", "on", "  TRUE  "])
def test_abastecer_truthy_com_dry_run_preserva_simulacao(
        observar_abastecer, monkeypatch, capsys, entrada, flag):
    observar, fila, historico, efeitos, payloads, dotenv = observar_abastecer
    monkeypatch.setenv("DRAMAMUSE_EN_DRY", flag)
    monkeypatch.setenv("META_API_KEY", "sentinela-fake-sem-credencial")
    monkeypatch.setenv("TYPESAFE_API_KEY", "sentinela-fake-sem-credencial")
    historico_antes = historico.read_bytes()
    if entrada == "cli":
        with pytest.raises(SystemExit) as erro:
            observar(entrada, [TEMA_NOVO], True)
        _sem_efeito_do_cli_legado(erro, efeitos, payloads, dotenv)
        assert fila.read_text(encoding="utf-8") == "tema existente na fila\n"
        assert historico.read_bytes() == historico_antes
        return
    resultado = observar(entrada, [TEMA_NOVO], True)
    tema_modelo = ("O cachorro do casal latia para a janela fechada do quarto às 3h "
                   "e hoje a janela abriu sozinha antes do latido")
    assert resultado == ([tema_modelo] if entrada == "api" else None)
    assert fila.read_text(encoding="utf-8") == "tema existente na fila\n" + tema_modelo + "\n"
    assert historico.read_bytes() == historico_antes
    assert efeitos["historico"] == efeitos["candidatos"] == 1
    assert efeitos["dedup"] == efeitos["avaliacao"] == 3
    assert efeitos["io"] > 0
    assert efeitos["transporte"] == efeitos["socket"] == 0 and payloads == []
    assert "  + [0.75] " + tema_modelo in capsys.readouterr().out
    assert dotenv == (["neutralizado"] if entrada == "cli" else [])


# --- CLI: geracao diaria e formas legadas -----------------------------------

ABASTECER_REMOVIDO = (
    "forma legada removida: --abastecer-temas nao existe mais; a fila temas.txt "
    "acabou e o app so gera o proximo capitulo (en_folclore, um video por dia)."
)
FILA_REMOVIDA = (
    "forma legada removida: a fila temas.txt acabou e o app so gera o proximo "
    "capitulo (en_folclore, um video por dia)."
)


def test_cli_geracao_sem_perfil_usa_en_folclore(monkeypatch):
    from dramamuse import cli
    # o CLI escreve no ambiente do processo: restaura no fim para nao vazar ao proximo teste
    anterior = os.environ.pop("DRAMAMUSE_PERFIL", None)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    chamadas = []
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: chamadas.append(
                            (a, k, os.environ.get("DRAMAMUSE_ALERTA"))) or [])
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--out", "out", "--dry-run"])
    try:
        cli.main()
        assert os.environ["DRAMAMUSE_PERFIL"] == "en_folclore"
        assert "DRAMAMUSE_ALERTA" not in os.environ  # nao vaza para o proximo teste
    finally:
        if anterior is None:
            os.environ.pop("DRAMAMUSE_PERFIL", None)
        else:
            os.environ["DRAMAMUSE_PERFIL"] = anterior
    assert len(chamadas) == 1 and chamadas[0][1]["dry_run"] is True
    assert chamadas[0][2] == "out"


def test_cli_geracao_com_pt_40s_e_forma_legada(monkeypatch):
    from dramamuse import cli
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: pytest.fail("forma legada nao pode gerar"))
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--out", "out"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert str(erro.value) == FILA_REMOVIDA


def test_cli_abastecer_temas_sai_antes_de_chamar_a_api(monkeypatch):
    from dramamuse import cli, temas
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(temas, "abastecer",
                        lambda *a, **k: pytest.fail("temas.abastecer foi chamado"))
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--abastecer-temas", "5"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert str(erro.value) == ABASTECER_REMOVIDO


def test_cli_publicar_e_verificar_nao_mudam_o_perfil(monkeypatch):
    from dramamuse import cli, verificar
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ALERTA", raising=False)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(cli, "_publicar_ja_verificado", lambda args: None)
    monkeypatch.setattr(verificar, "verificar",
                        lambda pasta: {"ok": True, "checagens": [], "prova": ""})

    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--publicar", "--episodio", "x"])
    cli.main()
    assert "DRAMAMUSE_PERFIL" not in os.environ

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--verificar", "x"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 0
    assert "DRAMAMUSE_PERFIL" not in os.environ
