"""Contrato do wrapper vivo, com temporada e comandos isolados em tmp_path."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts/dramamuse-job-2030-en.sh"


def test_referencia_executavel_e_sintaxe_sh():
    assert os.access(WRAPPER, os.X_OK)
    resultado = subprocess.run(["sh", "-n", str(WRAPPER)], capture_output=True, text=True)
    assert resultado.returncode == 0, resultado.stderr


def test_job_gera_verifica_e_so_entao_agenda():
    texto = WRAPPER.read_text()
    assert '"$DRAMAMUSE" --tema "$EP" --out out' in texto
    assert '"$DRAMAMUSE" --verificar "$PASTA"' in texto
    assert texto.index('agendar "$EP"') > texto.index('"$DRAMAMUSE" --verificar "$PASTA"')
    assert '"$PY" -m dramamuse.auto_agendar "out/$1"' in texto
    assert 'export DRAMAMUSE_AUTO_AGENDAR="${DRAMAMUSE_AUTO_AGENDAR:-1}"' in texto
    assert 'preparar_geracao' not in texto
    assert 'DRAMAMUSE_TEMPORADA' not in texto
    assert '--publicar' not in texto


def test_lock_compartilhado_e_exportacao_capa():
    texto = WRAPPER.read_text(encoding="utf-8")
    assert "exec 9>/tmp/dramamuse.lock\nif ! flock -w 900 9; then" in texto
    assert 'export DRAMAMUSE_CAPA="${DRAMAMUSE_CAPA:-1}"' in texto


@pytest.fixture
def job_isolado(tmp_path):
    dados = tmp_path / "dados"
    temporada = tmp_path / "temporada"
    binario = tmp_path / "app" / ".venv" / "bin"
    for pasta in (dados, temporada, binario):
        pasta.mkdir(parents=True)
    (temporada / "s01e20.md").write_text("Status: feito\n", encoding="utf-8")
    (temporada / "s01e21.md").write_text("Status: proximo\n", encoding="utf-8")
    python = binario / "python"
    python.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "from dramamuse import utils, avulsos\n"
        "avulsos.tema_do_dia = lambda: 'avulso-2000-01-01'\n"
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
        "exec(compile(sys.stdin.read(), '<seletor-wrapper>', 'exec'))\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    cli = binario / "dramamuse"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path('chamada-cli.json').write_text(json.dumps({\n"
        "    'argv': sys.argv[1:], 'capa': os.environ.get('DRAMAMUSE_CAPA'),\n"
        "}))\n"
        "sys.exit(97)\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    texto = WRAPPER.read_text(encoding="utf-8")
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
    }

    def rodar(**variaveis):
        return subprocess.run(
            ["sh", "-c", texto], cwd=tmp_path, env={**ambiente, **variaveis},
            capture_output=True, text=True, timeout=10,
        )

    return dados, temporada, rodar


def test_recusa_perfil_diferente_antes_de_ler_dados(job_isolado):
    dados, _, rodar = job_isolado
    resultado = rodar(DRAMAMUSE_PERFIL="pt", DRAMAMUSE_DADOS=str(dados / "ausente"))
    assert resultado.returncode == 1
    assert "este job so roda en_folclore" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()


def test_dry_run_nao_consulta_temporada(job_isolado):
    dados, temporada, rodar = job_isolado
    import shutil
    shutil.rmtree(temporada)
    resultado = rodar(DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stderr
    assert "SELECIONADO avulso-" in resultado.stdout
    assert "dry-run: sem geracao" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()


@pytest.mark.parametrize("capa", [None, "0"])
def test_geracao_independente_propaga_falha(job_isolado, capa):
    dados, _, rodar = job_isolado
    resultado = rodar(**({} if capa is None else {"DRAMAMUSE_CAPA": capa}))
    assert resultado.returncode == 97, resultado.stderr
    chamada = json.loads((dados / "chamada-cli.json").read_text())
    assert chamada['argv'][0] == '--tema'
    assert chamada['argv'][1].startswith('avulso-')
    assert chamada['argv'][2:] == ['--out', 'out']
    assert chamada['capa'] == ('1' if capa is None else capa)
    assert 'FALHA: geracao avulsa' in resultado.stdout


def test_job_nao_regenera_artefato_ja_verificado(job_isolado):
    from test_publicar import _pasta_verificada
    dados, _, rodar = job_isolado
    pasta = dados/'out'/'avulso-2000-01-01'
    pasta.mkdir(parents=True)
    _pasta_verificada(pasta)
    antes = (pasta/'short.mp4').read_bytes()
    result = rodar()
    assert result.returncode == 0, result.stderr
    assert 'JA_GERADO' in result.stdout
    assert not (dados/'chamada-cli.json').exists()
    assert (pasta/'short.mp4').read_bytes() == antes
    agenda = json.loads((dados/'chamada-agenda.json').read_text())
    assert agenda == {'argv': ['out/avulso-2000-01-01'], 'ligado': '1'}


def test_job_nao_regenera_com_publicacao_pendente(job_isolado):
    dados, _, rodar = job_isolado
    pasta = dados/'out'/'avulso-2000-01-01'
    pasta.mkdir(parents=True)
    (pasta/'publicacao.json').write_text('{"posts":{"youtube":"pendente"}}')
    result = rodar()
    assert result.returncode == 1
    assert not (dados/'chamada-cli.json').exists()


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


@pytest.mark.parametrize("resumo", ["agendado", "publicado"])
def test_job_nao_refaz_nada_com_publicacao_ja_agendada(job_isolado, resumo):
    dados, _, rodar = job_isolado
    pasta = dados/'out'/'avulso-2000-01-01'
    pasta.mkdir(parents=True)
    (pasta/'publicacao.json').write_text(json.dumps(_journal_publicado(resumo)),
                                         encoding="utf-8")
    result = rodar()
    assert result.returncode == 0, result.stderr
    assert 'JA_AGENDADO' in result.stdout
    assert not (dados/'chamada-cli.json').exists()
    assert not (dados/'chamada-agenda.json').exists()
