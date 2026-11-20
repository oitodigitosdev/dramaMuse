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


def test_job_gera_verifica_e_so_entao_agenda():
    texto = JOB.read_text(encoding="utf-8")
    assert '"$DRAMAMUSE" --modelar --tema "$EP" --out out' in texto
    assert '"$DRAMAMUSE" --verificar "$PASTA"' in texto
    assert texto.rindex('agendar "$EP"') > texto.index('"$DRAMAMUSE" --verificar "$PASTA"')
    assert '"$PY" -m dramamuse.auto_agendar "out/$1"' in texto
    assert 'export DRAMAMUSE_AUTO_AGENDAR="${DRAMAMUSE_AUTO_AGENDAR:-1}"' in texto
    assert 'preparar_geracao' not in texto
    assert 'DRAMAMUSE_TEMPORADA' not in texto
    assert '--publicar' not in texto


def test_lock_compartilhado_e_exportacao_capa():
    texto = JOB.read_text(encoding="utf-8")
    assert "exec 9>/tmp/dramamuse.lock\nif ! flock -w 900 9; then" in texto
    assert 'export DRAMAMUSE_CAPA="${DRAMAMUSE_CAPA:-1}"' in texto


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


@pytest.fixture
def job_isolado(tmp_path):
    dados = tmp_path / "dados"
    temporada = tmp_path / "temporada"
    binario = tmp_path / "app" / ".venv" / "bin"
    for pasta in (dados, temporada, binario):
        pasta.mkdir(parents=True)
    (temporada / "s01e20.md").write_text("Status: feito\n", encoding="utf-8")
    (temporada / "s01e21.md").write_text("Status: proximo\n", encoding="utf-8")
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
        "        raise AssertionError('rede proibida no teste do wrapper')\n"
        "sys.addaudithook(sem_rede)\n"
        "utils.carregar_dotenv = lambda: None\n"
        "if sys.argv[1:3] == ['-m', 'dramamuse.auto_agendar']:\n"
        "    Path('chamada-agenda.json').write_text(json.dumps({\n"
        "        'argv': sys.argv[3:],\n"
        "        'ligado': os.environ.get('DRAMAMUSE_AUTO_AGENDAR'),\n"
        "    }))\n"
        "    sys.exit(0)\n"
        "if sys.argv[1:2] == ['-c']:\n"
        "    codigo = sys.argv[2]\n"
        "    sys.argv = ['-c'] + sys.argv[3:]\n"
        "    exec(compile(codigo, '<aviso-wrapper>', 'exec'))\n"
        "    sys.exit(int(os.environ.get('AVISO_PY_RC', '0')))\n"
        "sys.argv = ['-'] + sys.argv[2:]\n"
        "exec(compile(sys.stdin.read(), '<seletor-wrapper>', 'exec'))\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    cli = binario / "dramamuse"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "marca = 'chamada-gerar.json' if '--modelar' in argv else 'chamada-cli.json'\n"
        "Path(marca).write_text(json.dumps({\n"
        "    'argv': argv, 'capa': os.environ.get('DRAMAMUSE_CAPA'),\n"
        "}))\n"
        "if '--verificar' in argv:\n"
        "    sys.exit(int(os.environ.get('VERIFICAR_RC', '0')))\n"
        "ep = argv[argv.index('--tema') + 1]\n"
        "pasta = Path('out') / ep\n"
        "pasta.mkdir(parents=True, exist_ok=True)\n"
        "(pasta / 'temporada.json').write_text(json.dumps({'id': ep}))\n"
        "(pasta / 'short.mp4').write_bytes(b'video')\n"
        "sys.exit(int(os.environ.get('GERAR_RC', '0')))\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    texto = JOB.read_text(encoding="utf-8")
    assert texto.count("APP=/projetos/dramaMuse-prod\n") == 1
    assert texto.count("exec 9>/tmp/dramamuse.lock\n") == 1
    texto = texto.replace("APP=/projetos/dramaMuse-prod\n", f'APP="{binario.parents[1]}"\n')
    texto = texto.replace("exec 9>/tmp/dramamuse.lock\n", f'exec 9>"{tmp_path / "job.lock"}"\n')
    ambiente = {
        "PATH": os.defpath,
        "PYTHONPATH": str(ROOT / "src"),
        "DRAMAMUSE_DADOS": str(dados),
        "DRAMAMUSE_TEMPORADA": str(temporada),
        "DRAMAMUSE_PERFIL": "en_folclore",
        # o aviso externo (avisar.sh real) tem teste proprio em test_auto_agendar
        "DRAMAMUSE_AVISO": "0",
        "DRAMAMUSE_AVISAR": str(avisar),
    }

    def rodar(turno="noite", **variaveis):
        return subprocess.run(
            ["sh", "-c", texto, "job", turno], cwd=tmp_path,
            env={**ambiente, **variaveis}, capture_output=True, text=True, timeout=10,
        )

    return dados, temporada, rodar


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
    assert re.search(rf"^SELECIONADO avulso-\d{{4}}-\d{{2}}-\d{{2}}-{turno}$",
                     resultado.stdout, re.MULTILINE)
    assert "dry-run: sem geracao" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()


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


@pytest.mark.parametrize("resumo", ["agendado", "no_ar", "publicado"])
def test_job_nao_refaz_nada_com_publicacao_ja_agendada(job_isolado, resumo):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    pasta.mkdir(parents=True)
    (pasta / "publicacao.json").write_text(json.dumps(_journal_publicado(resumo)),
                                           encoding="utf-8")
    result = rodar()
    assert result.returncode == 0, result.stderr
    assert "JA_AGENDADO" in result.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "chamada-gerar.json").exists()
    assert not (dados / "chamada-agenda.json").exists()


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
