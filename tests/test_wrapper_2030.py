"""Contrato do wrapper vivo, com temporada e comandos isolados em tmp_path."""
import json
import os
import shlex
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


def test_comandos_geram_e_verificam_e_o_agendamento_nao_usa_a_cli():
    """Gerar e verificar sao as unicas chamadas da CLI; a agenda vai pelo modulo."""
    comandos = [
        shlex.split(linha) for linha in WRAPPER.read_text(encoding="utf-8").splitlines()
        if linha.startswith('"$DRAMAMUSE" ')
    ]
    assert comandos == [
        ["$DRAMAMUSE", "--temas", "$DADOS/temas-en-nao-usar.txt", "--out", "out", "--limite", "1"],
        ["$DRAMAMUSE", "--verificar", "$PASTA"],
    ]
    assert all("--publicar" not in comando for comando in comandos)
    assert '"$PY" -m dramamuse.auto_agendar "$PASTA"' in WRAPPER.read_text(encoding="utf-8")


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
        "import sys\n"
        "from dramamuse import utils\n"
        "def sem_rede(evento, args):\n"
        "    if evento.startswith('socket.'):\n"
        "        raise AssertionError('rede proibida no teste do wrapper')\n"
        "sys.addaudithook(sem_rede)\n"
        "utils.carregar_dotenv = lambda: None\n"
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


@pytest.mark.parametrize("marcador", ["PUBLICACAO_INCERTO", "JA_GERADO"])
def test_episodio_existente_nao_chama_geracao(job_isolado, marcador):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / "episodio-fixture"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21"}), encoding="utf-8")
    if marcador == "PUBLICACAO_INCERTO":
        (pasta / "publicacao.json").write_text(
            json.dumps({"posts": {"youtube": "post-fixture"}}), encoding="utf-8",
        )
    else:
        from test_publicar import _pasta_verificada
        _pasta_verificada(pasta)
    antes = {p.name: p.read_bytes() for p in pasta.iterdir()}
    resultado = rodar()
    assert resultado.returncode == (1 if marcador == "PUBLICACAO_INCERTO" else 0), resultado.stderr
    assert f"{marcador} s01e21 out/episodio-fixture" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert antes == {p.name: p.read_bytes() for p in pasta.iterdir()}


@pytest.mark.parametrize("status", ["no ar", "agendado"])
def test_pulado_nao_inventa_proximo(job_isolado, status):
    dados, temporada, rodar = job_isolado
    (temporada / "s01e21.md").write_text(f"Status: {status}\n", encoding="utf-8")
    resultado = rodar()
    assert resultado.returncode == 0, resultado.stderr
    assert "PULADO s01e21=no_ar NADA_A_GERAR" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (dados / "out").exists()


def test_seletor_usa_preparar_geracao_real_sem_gerar(job_isolado, monkeypatch):
    from dramamuse.temporada import preparar_geracao

    dados, temporada, rodar = job_isolado
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    preparo = preparar_geracao(str(temporada))
    assert preparo.episodio.id == "s01e21"
    assert preparo.anterior.id == "s01e20"
    resultado = rodar(DRAMAMUSE_EN_DRY="1")
    assert resultado.returncode == 0, resultado.stderr
    assert "SELECIONADO s01e21 proximo anterior=s01e20:feito perfil=en_folclore" in resultado.stdout
    assert "dry-run: sem geracao" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()


@pytest.mark.parametrize("capa", [None, "0"])
def test_geracao_exporta_capa_e_propaga_falha_sem_publicar(job_isolado, capa):
    dados, _, rodar = job_isolado
    resultado = rodar(**({} if capa is None else {"DRAMAMUSE_CAPA": capa}))
    assert resultado.returncode == 97, resultado.stderr
    chamada = json.loads((dados / "chamada-cli.json").read_text(encoding="utf-8"))
    assert chamada == {
        "argv": ["--temas", str(dados / "temas-en-nao-usar.txt"), "--out", "out", "--limite", "1"],
        "capa": "1" if capa is None else capa,
    }
    assert "FALHA: geracao EN s01e21 saiu com codigo 97" in resultado.stdout
    assert not (dados / "out").exists()


@pytest.mark.parametrize("video", [False, True])
def test_relatorio_legado_nao_vira_ja_gerado(job_isolado, video):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / "episodio-fixture"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21"}))
    (pasta / "roteiro.json").write_text("{}")
    (pasta / "verificacao.json").write_text('{"ok": true, "short_sha256": "old"}')
    if video:
        (pasta / "short.mp4").write_bytes(b"corrupted")
    result = rodar(DRAMAMUSE_EN_DRY="1")
    assert result.returncode == 0, result.stderr
    assert "JA_GERADO" not in result.stdout
    assert "SELECIONADO s01e21" in result.stdout
    assert not (dados / "chamada-cli.json").exists()
