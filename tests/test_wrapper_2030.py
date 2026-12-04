"""Contrato dos wrappers vivos: job de dois turnos, alias 2030 e coleta."""
import fcntl
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest


ROOT = Path(__file__).resolve().parents[1]
JOB = ROOT / "scripts" / "dramamuse-job-en.sh"
WRAPPER = ROOT / "scripts" / "dramamuse-job-2030-en.sh"
COLETA = ROOT / "scripts" / "dramamuse-coleta.sh"
CRON = ROOT / "scripts" / "cron-dramamuse.txt"
FUSO = ZoneInfo("America/Sao_Paulo")


def id_do_dia(turno: str) -> str:
    return f"avulso-{datetime.now(FUSO).date().isoformat()}-{turno}"


def test_referencia_executavel_e_sintaxe_sh():
    for script in (JOB, WRAPPER, COLETA):
        assert os.access(script, os.X_OK), script
        resultado = subprocess.run(["sh", "-n", str(script)],
                                   capture_output=True, text=True)
        assert resultado.returncode == 0, resultado.stderr


def _chamadas(dados: Path) -> list[dict]:
    """Uma linha por binario falso chamado, na ordem em que o job chamou."""
    caminho = dados / "chamadas.jsonl"
    if not caminho.exists():
        return []
    return [json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines()]


def _tipos(dados: Path) -> list[str]:
    tipos = []
    for chamada in _chamadas(dados):
        argv = chamada["argv"]
        if "--modelar" in argv:
            tipos.append("gerar")
        elif "--verificar" in argv:
            tipos.append("verificar")
        elif "dramamuse.auto_agendar" in argv:
            tipos.append("agendar")
        elif "dramamuse.pendentes" in argv:
            tipos.append("pendentes")
        else:
            tipos.append("outro")
    return tipos


def test_job_gera_verifica_e_so_entao_agenda(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    ep = json.loads((dados / "chamada-gerar.json").read_text())["argv"][2]
    assert _tipos(dados) == ["outro", "gerar", "verificar", "agendar", "pendentes"]
    gerar, verificar, agenda, pendente = _chamadas(dados)[-4:]
    assert gerar["argv"] == ["--modelar", "--tema", ep, "--out", "out"]
    assert verificar["argv"] == ["--verificar", f"out/{ep}"]
    assert agenda["argv"] == ["-m", "dramamuse.auto_agendar", f"out/{ep}"]
    assert pendente["argv"] == ["-m", "dramamuse.pendentes", "out", "--exceto", ep]


def test_verificar_reprovado_para_a_fila_antes_da_agenda(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar(VERIFICAR_RC="1")
    assert resultado.returncode == 1, resultado.stderr + resultado.stdout
    assert _tipos(dados)[:3] == ["outro", "gerar", "verificar"]
    assert "agendar" not in _tipos(dados)
    # O pendentes roda mesmo depois do episodio do turno reprovar.
    assert _tipos(dados)[-1] == "pendentes"


def test_journal_corrompido_vira_uma_linha_falha_sem_traceback(job_isolado):
    """`publicacao.json` ilegível: rc 1 com uma linha `FALHA: ... publicacao.json ...`."""
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "publicacao.json").write_text("{", encoding="utf-8")
    resultado = rodar()
    assert resultado.returncode == 1, resultado.stderr + resultado.stdout
    assert "Traceback" not in resultado.stdout + resultado.stderr
    linhas = [linha for linha in resultado.stdout.splitlines() if linha.strip()]
    assert len(linhas) == 1, linhas
    assert linhas[0].startswith("FALHA " + id_do_dia("noite") + "\tFALHA: "), linhas
    assert f"{id_do_dia('noite')}/publicacao.json" in linhas[0], linhas
    assert "confira o arquivo à mão" in linhas[0], linhas
    assert _tipos(dados) == ["outro", "pendentes"]
    assert not (dados / "chamada-gerar.json").exists()
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-agenda.json").exists()


@pytest.mark.parametrize("estado", ["gerar", "reverificar", "agendar", "nada", "falha"])
def test_job_nunca_publica_direto(job_isolado, estado):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    if estado == "reverificar":
        (pasta / "short.mp4").write_bytes(b"video")
    elif estado in ("agendar", "nada", "falha"):
        resumo = {"agendar": "preparado", "nada": "agendado", "falha": "incerto"}[estado]
        (pasta / "publicacao.json").write_text(json.dumps(_journal_publicado(resumo)),
                                               encoding="utf-8")
    resultado = rodar()
    assert not [c for c in _chamadas(dados) if "--publicar" in c["argv"]]
    assert resultado.returncode == (1 if estado == "falha" else 0), (
        resultado.stderr + resultado.stdout)


@pytest.mark.parametrize("estado", ["gerar", "reverificar", "agendar", "nada", "falha"])
def test_job_sempre_chama_o_pendentes_depois_do_episodio_do_turno(job_isolado, estado):
    """Qualquer resultado do episodio do turno ainda tenta um pendente aprovado."""
    dados, _, rodar = job_isolado
    ep = id_do_dia("noite")
    pasta = dados / "out" / ep
    if estado != "gerar":
        pasta.mkdir(parents=True)
    if estado == "reverificar":
        (pasta / "short.mp4").write_bytes(b"video")
    elif estado in ("agendar", "nada", "falha"):
        resumo = {"agendar": "preparado", "nada": "agendado", "falha": "incerto"}[estado]
        (pasta / "publicacao.json").write_text(json.dumps(_journal_publicado(resumo)),
                                               encoding="utf-8")
    resultado = rodar()
    assert _tipos(dados)[-1] == "pendentes", resultado.stdout + resultado.stderr
    chamada = json.loads((dados / "chamada-pendentes.json").read_text())
    assert chamada["argv"] == ["-m", "dramamuse.pendentes", "out", "--exceto", ep]


def test_falha_do_pendentes_nao_muda_o_rc_do_turno(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar(PENDENTES_RC="7")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert _tipos(dados)[-1] == "pendentes"


def test_falha_do_pendentes_nao_mascara_o_rc_do_verificar(job_isolado):
    _, _, rodar = job_isolado
    resultado = rodar(VERIFICAR_RC="3", PENDENTES_RC="7")
    assert resultado.returncode == 3, resultado.stdout + resultado.stderr


def test_falha_do_agendamento_preserva_o_rc_e_chama_o_pendentes(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar(AGENDA_RC="2", PENDENTES_RC="7")
    assert resultado.returncode == 2, resultado.stdout + resultado.stderr
    assert _tipos(dados)[-2:] == ["agendar", "pendentes"]


def test_dry_run_nao_chama_o_pendentes_no_ramo_gerar(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar(DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert not (dados / "chamada-pendentes.json").exists()
    assert "pendentes" not in _tipos(dados)


@pytest.mark.parametrize("valor, esperado", [(None, "1"), ("0", "0")])
def test_agenda_ligada_por_padrao(job_isolado, valor, esperado):
    dados, _, rodar = job_isolado
    resultado = rodar(**({} if valor is None else {"DRAMAMUSE_AUTO_AGENDAR": valor}))
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    agenda = json.loads((dados / "chamada-agenda.json").read_text())
    assert agenda["ligado"] == esperado


def test_capa_ligada_por_padrao(job_isolado):
    dados, _, rodar = job_isolado
    assert rodar().returncode == 0
    assert json.loads((dados / "chamada-gerar.json").read_text())["capa"] == "1"


def test_lock_do_job_compartilhado_com_o_deploy(job_isolado):
    dados, _, rodar = job_isolado
    with open(rodar.lock, "w", encoding="utf-8") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resultado = rodar()
    assert resultado.returncode == 1, resultado.stderr + resultado.stdout
    assert "lock de job/deploy ocupado" in resultado.stdout
    assert not (dados / "chamada-gerar.json").exists()
    assert not (dados / "chamada-cli.json").exists()


def test_deploy_trava_o_mesmo_lock_do_job(tmp_path):
    """Com /tmp/dramamuse.lock preso, o deploy recusa antes de clonar: mesmo arquivo do job."""
    try:
        trava = open("/tmp/dramamuse.lock", "a", encoding="utf-8")
    except PermissionError:
        pytest.skip("/tmp/dramamuse.lock pertence a outro usuario nesta maquina")
    with trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pytest.skip("lock do job em uso nesta maquina")
        resultado = subprocess.run(
            ["sh", str(ROOT / "scripts" / "deploy.sh")], cwd=tmp_path,
            env={"PATH": os.defpath, "HOME": str(tmp_path),
                 "DRAMAMUSE_PROD": str(tmp_path / "prod"), "DRAMAMUSE_WRAPPERS": ""},
            capture_output=True, text=True, timeout=10,
        )
    assert resultado.returncode == 1, resultado.stdout
    assert "job/deploy lock busy" in resultado.stderr


def _arvore(pasta: Path) -> dict[str, bytes]:
    return {str(p.relative_to(pasta)): p.read_bytes()
            for p in pasta.rglob("*") if p.is_file()}


def test_job_completo_nao_toca_na_temporada(job_isolado):
    dados, temporada, rodar = job_isolado
    antes = _arvore(temporada)
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    assert _arvore(temporada) == antes
    # Nada da temporada e necessario: com a pasta ausente o turno da manha roda igual.
    segunda = rodar("manha", DRAMAMUSE_TEMPORADA=str(temporada.parent / "sem-temporada"))
    assert segunda.returncode == 0, segunda.stderr + segunda.stdout
    gerar = json.loads((dados / "chamada-gerar.json").read_text())
    assert gerar["argv"][2] == id_do_dia("manha")


def test_2030_delega_para_o_turno_da_noite():
    linhas = WRAPPER.read_text(encoding="utf-8").strip().splitlines()
    assert len(linhas) == 2, linhas
    assert linhas[0] == "#!/bin/sh"
    assert linhas[1] == 'exec "$(dirname "$0")/dramamuse-job-en.sh" noite'


def test_cron_documenta_coleta_e_dois_turnos():
    texto = CRON.read_text(encoding="utf-8")
    linhas = [linha for linha in texto.splitlines()
              if linha.strip() and not linha.startswith("#")]
    assert len(linhas) == 3, linhas
    assert linhas[0].startswith("40 7 * * * ") and "dramamuse-coleta.sh" in linhas[0]
    assert linhas[1].startswith("30 8 * * * ") and "dramamuse-job-en.sh manha" in linhas[1]
    assert linhas[2].startswith("0 21 * * * ")
    assert "preflight-job-2030.py" in linhas[2]
    assert "dramamuse-job-2030-en.sh" in linhas[2]
    for linha in linhas:
        assert "DRAMAMUSE_DADOS=/projetos/dramaMuse-dados" in linha
        assert "DRAMAMUSE_PERFIL=en_folclore" in linha
    assert "/projetos/dramaMuse-dados/out/job.log" in texto
    assert "/projetos/dramaMuse-dados/out/coleta.log" in texto


@pytest.mark.parametrize("turno", ["", "tarde", "MANHA", "noite ", "manha,noite"])
def test_turno_invalido_sai_1(job_isolado, turno):
    dados, _, rodar = job_isolado
    resultado = rodar(turno)
    assert resultado.returncode == 1
    assert "FALHA: turno invalido" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()


def test_recusa_perfil_diferente_antes_de_ler_dados(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar(DRAMAMUSE_PERFIL="pt", DRAMAMUSE_DADOS=str(dados / "ausente"))
    assert resultado.returncode == 1
    assert "este job so roda en_folclore" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()


@pytest.mark.parametrize("turno", ["manha", "noite"])
def test_dry_run_mostra_o_id_com_o_sufixo_do_turno(job_isolado, turno):
    dados, temporada, rodar = job_isolado
    import shutil
    shutil.rmtree(temporada)
    resultado = rodar(turno, DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stderr
    assert re.search(rf"^GERAR avulso-\d{{4}}-\d{{2}}-\d{{2}}-{turno}\t", resultado.stdout,
                     re.MULTILINE)
    assert "dry-run: sem geracao" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()


@pytest.mark.parametrize("origem", ["ja_gerado", "preparado"])
def test_dry_run_nao_agenda_no_ramo_agendar(job_isolado, origem):
    from test_publicar import _pasta_verificada

    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    if origem == "ja_gerado":
        _pasta_verificada(pasta)
    else:
        (pasta / "publicacao.json").write_text(
            json.dumps(_journal_publicado("preparado")), encoding="utf-8")
    resultado = rodar(DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    assert "dry-run: sem geracao" in resultado.stdout
    assert "agendar" not in _tipos(dados)
    assert not (dados / "chamada-agenda.json").exists()
    assert not (dados / "chamada-gerar.json").exists()
    assert not (dados / "chamada-cli.json").exists()


def test_dry_run_nao_verifica_nem_agenda_no_ramo_reverificar(job_isolado):
    """DRAMAMUSE_EN_DRY=1 no REVERIFICAR: nem --verificar, nem agendar.

    O ramo AGENDAR já tem teste (`test_dry_run_nao_agenda_no_ramo_agendar`); este
    cobre o único ramo em que o turno chamaria o `--verificar` e, aprovado,
    `agendar` no mesmo processo.
    """
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "short.mp4").write_bytes(b"video")
    resultado = rodar(DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    assert "REVERIFICAR" in resultado.stdout
    assert "dry-run: sem geracao" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-agenda.json").exists()


@pytest.mark.parametrize("capa", [None, "0"])
def test_geracao_usa_modelar_e_o_id_do_turno(job_isolado, capa):
    dados, _, rodar = job_isolado
    resultado = rodar(GERAR_RC="97", **({} if capa is None else {"DRAMAMUSE_CAPA": capa}))
    assert resultado.returncode == 97, resultado.stderr
    chamada = json.loads((dados / "chamada-gerar.json").read_text())
    assert chamada["argv"][:2] == ["--modelar", "--tema"]
    assert re.fullmatch(r"avulso-\d{4}-\d{2}-\d{2}-noite", chamada["argv"][2])
    assert chamada["argv"][3:] == ["--out", "out"]
    assert chamada["capa"] == ("1" if capa is None else capa)
    assert "FALHA: geracao avulsa" in resultado.stdout


def test_job_completo_verifica_e_agenda(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    ep = json.loads((dados / "chamada-gerar.json").read_text())["argv"][2]
    verificar = json.loads((dados / "chamada-cli.json").read_text())
    assert verificar["argv"] == ["--verificar", f"out/{ep}"]
    assert "APROVADO:" in resultado.stdout
    agenda = json.loads((dados / "chamada-agenda.json").read_text())
    assert agenda == {"argv": [f"out/{ep}"], "ligado": "1"}


def test_verificar_reprovado_depois_de_gerar_avisa_e_sai_com_o_codigo(job_isolado, tmp_path):
    dados, _, rodar = job_isolado
    resultado = rodar(VERIFICAR_RC="3", DRAMAMUSE_AVISO="1")
    assert resultado.returncode == 3, resultado.stderr + resultado.stdout
    assert "FALHA: --verificar reprovou" in resultado.stdout
    assert "APROVADO:" not in resultado.stdout
    assert not (dados / "chamada-agenda.json").exists()
    ep = json.loads((dados / "chamada-gerar.json").read_text())["argv"][2]
    avisos = (tmp_path / "aviso.log").read_text(encoding="utf-8")
    assert "dramamuse-avisos" in avisos
    assert ep in avisos and "nada agendado" in avisos


def test_falha_do_aviso_nao_mascara_o_codigo_do_verificar(job_isolado):
    _, _, rodar = job_isolado
    resultado = rodar(VERIFICAR_RC="2", DRAMAMUSE_AVISO="1", AVISO_PY_RC="9")
    assert resultado.returncode == 2, resultado.stderr + resultado.stdout
    assert "FALHA: --verificar reprovou" in resultado.stdout


def test_job_nao_regenera_artefato_ja_verificado(job_isolado):
    from test_publicar import _pasta_verificada
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    _pasta_verificada(pasta)
    antes = (pasta / "short.mp4").read_bytes()
    result = rodar()
    assert result.returncode == 0, result.stderr
    assert "JA_GERADO" in result.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()
    assert (pasta / "short.mp4").read_bytes() == antes
    agenda = json.loads((dados / "chamada-agenda.json").read_text())
    assert agenda == {"argv": [f"out/{id_do_dia('noite')}"], "ligado": "1"}


def test_job_nao_regenera_com_publicacao_pendente(job_isolado):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "publicacao.json").write_text('{"posts":{"youtube":"pendente"}}')
    result = rodar()
    assert result.returncode == 1
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()


def _journal_publicado(resumo: str) -> dict:
    """`publicacao.json` schema 2 minimo que o `Journal` valida e o estado le."""
    from dramamuse import artifacts

    intencao = {"legacy": False, "draft": False,
                "schedule": "2026-10-25T21:00:00-03:00",
                "destinations": {"youtube": "yt1"},
                "templates": {"youtube": {"text": "post"}}}
    return {"schema_version": 2, "revisao": 0, "resumo": resumo,
            "operacoes": [{"intencao": intencao,
                           "intencao_sha256": artifacts.digest(intencao),
                           "destinos": {"youtube": {
                               "canal": "yt1",
                               "estado": {"tipo": "preparado"},
                               "tentativas": []}}}]}


@pytest.mark.parametrize(("resumo", "saida"), [
    ("agendado", "JA_AGENDADO"), ("no_ar", "JA_AGENDADO"), ("retirado", "JA_RETIRADO")])
def test_job_nao_refaz_nada_com_publicacao_ja_agendada(job_isolado, resumo, saida):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "publicacao.json").write_text(json.dumps(_journal_publicado(resumo)),
                                           encoding="utf-8")
    result = rodar()
    assert result.returncode == 0, result.stderr
    assert saida in result.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()
    assert not (dados / "chamada-agenda.json").exists()


def _jsonl(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    return [json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines()]


def test_job_retoma_quando_o_host_falhou_depois_do_prepare(job_isolado):
    from test_auto_agendar import episodio_avulso

    dados, _, rodar = job_isolado
    pasta = Path(episodio_avulso(dados / "out", id_do_dia("noite")))
    video = (pasta / "short.mp4").read_bytes()

    primeira = rodar(AGENDA_REAL="1", FAKES_HOST="falha-uma-vez")
    assert primeira.returncode == 1, primeira.stderr + primeira.stdout
    assert "FALHA auto agendar:" in primeira.stdout
    assert json.loads((pasta / "publicacao.json").read_text())["resumo"] == "preparado"
    assert _jsonl(dados / "posts.jsonl") == []

    segunda = rodar(AGENDA_REAL="1", FAKES_HOST="falha-uma-vez")
    assert segunda.returncode == 0, segunda.stderr + segunda.stdout
    assert "AGENDADO" in segunda.stdout
    assert not (dados / "chamada-gerar.json").exists()
    assert (pasta / "short.mp4").read_bytes() == video

    posts = _jsonl(dados / "posts.jsonl")
    assert sorted(post["servico"] for post in posts) == ["instagram", "tiktok", "youtube"]
    assert len(_jsonl(dados / "uploads.jsonl")) == 1
    assert json.loads((pasta / "publicacao.json").read_text())["resumo"] == "agendado"


def test_job_retoma_recusa_explicita_do_buffer_e_cria_uma_vez_por_canal(job_isolado):
    from test_auto_agendar import episodio_avulso

    dados, _, rodar = job_isolado
    pasta = Path(episodio_avulso(dados / "out", id_do_dia("noite")))

    primeira = rodar(AGENDA_REAL="1", FAKES_RECUSAR="youtube")
    assert primeira.returncode == 1, primeira.stderr + primeira.stdout
    journal = json.loads((pasta / "publicacao.json").read_text())
    assert journal["resumo"] == "preparado"
    destino = journal["operacoes"][0]["destinos"]["youtube"]
    assert destino["estado"] == {"tipo": "preparado"}
    assert "recusou o video" in destino["tentativas"][-1]["recusa"]
    assert _jsonl(dados / "posts.jsonl") == []

    segunda = rodar(AGENDA_REAL="1", FAKES_RECUSAR="youtube")
    assert segunda.returncode == 0, segunda.stderr + segunda.stdout
    posts = _jsonl(dados / "posts.jsonl")
    assert sorted(post["servico"] for post in posts) == ["instagram", "tiktok", "youtube"]
    assert len(_jsonl(dados / "uploads.jsonl")) == 1
    assert json.loads((pasta / "publicacao.json").read_text())["resumo"] == "agendado"


@pytest.fixture
def coleta_isolada(tmp_path):
    dados = tmp_path / "dados"
    binario = tmp_path / "app" / ".venv" / "bin"
    for pasta in (dados, binario):
        pasta.mkdir(parents=True)
    log = tmp_path / "coleta.json"
    cli = binario / "dramamuse"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        f"Path({str(log)!r}).write_text(json.dumps({{\n"
        "    'argv': sys.argv[1:], 'cwd': os.getcwd(),\n"
        "}))\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    texto = COLETA.read_text(encoding="utf-8")
    assert texto.count("APP=/projetos/dramaMuse-prod\n") == 1
    assert texto.count("/tmp/dramamuse-coleta.lock") == 1
    texto = texto.replace("APP=/projetos/dramaMuse-prod\n", f'APP="{binario.parents[1]}"\n')
    lock = tmp_path / "coleta.lock"
    texto = texto.replace("/tmp/dramamuse-coleta.lock", str(lock))
    ambiente = {"PATH": os.defpath, "DRAMAMUSE_DADOS": str(dados)}

    def rodar():
        return subprocess.run(["sh", "-c", texto], cwd=tmp_path, env=ambiente,
                              capture_output=True, text=True, timeout=10)

    return dados, lock, log, rodar


def test_coleta_roda_no_dados_com_o_limite(coleta_isolada):
    dados, _, log, rodar = coleta_isolada
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr
    chamada = json.loads(log.read_text())
    assert chamada["argv"] == ["--coletar-virais", "--limite", "6"]
    assert chamada["cwd"] == str(dados)


def test_coleta_com_lock_ocupado_sai_0_sem_rodar(coleta_isolada):
    _, lock, log, rodar = coleta_isolada
    with open(lock, "w", encoding="utf-8") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resultado = rodar()
    assert resultado.returncode == 0
    assert "AVISO: coleta ja em andamento" in resultado.stdout
    assert not log.exists()


def test_video_pronto_com_verificacao_vencida_reverifica_sem_regerar(job_isolado):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "short.mp4").write_bytes(b"video")
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr + resultado.stdout
    assert "REVERIFICADO" in resultado.stdout
    assert not (dados / "chamada-gerar.json").exists()
    assert json.loads((dados / "chamada-agenda.json").read_text())["argv"] == [
        f"out/{id_do_dia('noite')}"]


def test_video_pronto_que_reprova_volta_a_gerar(job_isolado):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "short.mp4").write_bytes(b"video")
    resultado = rodar(VERIFICAR_RC="1")
    assert (dados / "chamada-gerar.json").exists(), resultado.stdout
