"""Comportamento offline da lane local. Nao chama provedor nem le segredo real."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import marshal
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SEGREDO = "supersegredo-lane-nao-usar"
RAIZ_REPO = Path(__file__).resolve().parents[1]
VIVO = Path("/tmp/dramamuse-local-lane-design/wrapper-vivo.sh")
ENV_GATE = (
    f"RUNWARE_API_KEY={SEGREDO}\nGEMINI_API_KEY={SEGREDO}\n"
    f"TYPESAFE_API_KEY={SEGREDO}\nCOMMANDCODE_API_KEY={SEGREDO}\n"
)


def carregar():
    caminho = RAIZ_REPO / "scripts" / "dramamuse_lane.py"
    spec = importlib.util.spec_from_file_location("dramamuse_lane", caminho)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["dramamuse_lane"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


lane = carregar()


def _cfg(tmp_path: Path, **troca) -> object:
    raiz = tmp_path / "estado"
    raiz.mkdir(exist_ok=True)
    base = dict(
        raiz=raiz,
        repo=RAIZ_REPO,
        bin_destino=tmp_path / "bin" / "dramamuse-lane",
        uv=tmp_path / "uv",
        wrapper_fonte=VIVO,
        rootfs_fonte=tmp_path / "rootfs-fonte-ausente",
        temporada_fonte=tmp_path / "temporada-fonte",
        auth=tmp_path / "auth-ausente.json",
        pin_sha=lane.PIN_SHA,
    )
    base.update(troca)
    return lane.Config(**base)


def _escrever(path: Path, texto: str = "", modo: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(texto, encoding="utf-8")
    os.chmod(path, modo)


def _repo_pin(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo-pin"
    shutil.copytree(
        RAIZ_REPO / "src" / "dramamuse",
        repo / "src" / "dramamuse",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    subprocess.run(["git", "init", "-q", "--object-format=sha1"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "lane@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "lane"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "pin de teste"],
        cwd=repo, check=True,
    )
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    return repo, sha


def _extrair_pin(repo: Path, sha: str, pin: Path) -> None:
    arquivo = subprocess.run(
        ["git", "-C", str(repo), "archive", sha],
        capture_output=True, check=True,
    )
    pin.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-x", "-C", str(pin)], input=arquivo.stdout, check=True)
    _escrever(pin / ".pin-sha", sha + "\n")
    (pin / ".venv").mkdir(exist_ok=True)
    _escrever(pin / ".env", "")


def _pronto(tmp_path: Path, *, episodio: str = "s01e21", env: str = "", auth: Path | None = None):
    repo, sha = _repo_pin(tmp_path)
    cfg = _cfg(
        tmp_path,
        auth=auth or (tmp_path / "auth-ausente.json"),
        repo=repo,
        pin_sha=sha,
        wrapper_fonte=lane.FIXTURE_WRAPPER,
    )
    _escrever(cfg.rootfs / ".dramamuse-lane-rootfs", "6.1.1-3ubuntu5\n")
    _escrever(cfg.rootfs / "usr" / "bin" / "ffmpeg", "")
    _escrever(cfg.rootfs / "opt" / "python" / ".dramamuse-lane-python", "3.13.13\n")
    _escrever(
        cfg.rootfs / "opt" / "python" / "cpython-3.13.13-linux-x86_64-gnu" / "bin" / "python3.13",
        "",
    )
    _extrair_pin(repo, sha, cfg.pin)
    _escrever(cfg.venv / ".dramamuse-lane-uv", lane.UV_ESPERADO + "\n")
    _escrever(cfg.venv / "lib" / "python3.13" / "site-packages" / "dramamuse-pin.pth", lane.PTH_CONTEUDO)
    _escrever(
        cfg.venv / "bin" / "dramamuse",
        "#!/projetos/dramaMuse-prod/.venv/bin/python\nfrom dramamuse.cli import main\n",
        0o755,
    )
    _escrever(cfg.venv / "bin" / "python", "", 0o755)
    episodio_md = cfg.temporada / f"{episodio}.md"
    _escrever(episodio_md, "Status: proximo\n")
    digest = lane.hash_arvore(cfg.temporada)
    _escrever(cfg.temporada / ".season-sha", digest + "\n")
    cfg.wrapper.write_bytes(lane.FIXTURE_WRAPPER.read_bytes())
    cfg.wrapper.chmod(0o755)
    _escrever(cfg.env_file, env, 0o600)
    _escrever(cfg.mascara, "")
    cfg.home.mkdir(parents=True, exist_ok=True)
    (cfg.dados / "out").mkdir(parents=True, exist_ok=True)
    cfg.nao_exec.write_text("", encoding="utf-8")
    return cfg


def _proc(rc: int, stdout: str, stderr: str = ""):
    return type("Proc", (), {"returncode": rc, "stdout": stdout, "stderr": stderr})()


def _estrutura(tem_chave: str = "0") -> str:
    return (
        "PASTA_SFX=/projetos/dramaMuse-prod/assets/sfx\n"
        "PYTHON=3.13.13\n"
        f"TEM_CHAVE_ROTEIRO={tem_chave}\n"
        "CURL=0\n"
        "GIT=0\n"
        "FFMPEG=/usr/bin/ffmpeg\n"
        "FFMPEG_VERSAO=6.1.1-3ubuntu5\n"
    )


def test_allowlist_recusa_publicacao_e_desconhecido_sem_valor(tmp_path):
    env = tmp_path / "env"
    env.write_text(
        f"BUFFER_API_KEY={SEGREDO}\nMETA_TOKEN={SEGREDO}\nFOO=bar\n"
        f"GEMINI_API_KEY={SEGREDO}\n# RUNWARE_API_KEY=\n",
        encoding="utf-8",
    )
    leitura = lane.ler_env(env)
    assert "BUFFER_API_KEY" in leitura.proibidos
    assert "META_TOKEN" in leitura.proibidos
    assert "FOO" in leitura.desconhecidos
    assert "GEMINI_API_KEY" in leitura.presentes
    assert "RUNWARE_API_KEY" not in leitura.presentes
    assert SEGREDO not in repr(leitura)


def test_argv_do_job_nao_carrega_segredo_nem_hermes(tmp_path):
    auth = tmp_path / "auth.json"
    auth.write_text("{nao-lido}", encoding="utf-8")
    os.chmod(auth, 0o600)
    cfg = _cfg(tmp_path, auth=auth)
    cfg.env_file.write_text(f"GEMINI_API_KEY={SEGREDO}\n", encoding="utf-8")
    argv = lane.argv_sandbox(cfg, ["/bin/sh", lane.WRAPPER_CANON], dry=True)
    texto = "\n".join(argv)
    assert SEGREDO not in texto
    assert "--clearenv" in argv
    assert "--publicar" not in texto
    setenv = dict(lane.pares_setenv(argv))
    assert setenv["DRAMAMUSE_AUTO_AGENDAR"] == "0"
    assert setenv["DRAMAMUSE_AVISO"] == "0"
    assert setenv["DRAMAMUSE_AUTO_PROXIMO"] == "0"
    assert setenv["DRAMAMUSE_PERFIL"] == "en_folclore"
    assert setenv["DRAMAMUSE_MAX_REQUESTS"] == "100"
    assert setenv["DRAMAMUSE_EN_DRY"] == "1"
    assert "GEMINI_API_KEY" not in setenv
    assert "BUFFER_API_KEY" not in setenv
    binds = lane.pares_bind(argv)
    assert ("--ro-bind", str(cfg.pin / "musica"), lane.DADOS_CANON + "/musica") in binds
    destinos = {destino for _flag, _origem, destino in binds}
    origens = [origem for _flag, origem, _destino in binds]
    assert "/" in destinos
    assert lane.APP_CANON in destinos
    assert lane.APP_CANON + "/.venv" in destinos
    assert lane.DADOS_CANON in destinos
    assert lane.DADOS_CANON + "/.env" in destinos
    assert lane.APP_CANON + "/.env" in destinos
    assert lane.TEMPORADA_CANON in destinos
    assert lane.WRAPPER_CANON in destinos
    assert lane.HOME_CANON in destinos
    assert "--tmpfs" in argv and "/tmp" in argv
    assert str(auth) in origens
    assert lane.AUTH_CANON in destinos
    assert str(auth.parent) not in origens
    assert not any(destino.endswith("/.hermes") or "/.hermes/" in destino for destino in destinos)
    assert str(Path.home() / ".hermes") not in texto
    seco = lane.argv_sandbox(cfg, ["/bin/sh", lane.WRAPPER_CANON], dry=False)
    assert "DRAMAMUSE_EN_DRY" not in dict(lane.pares_setenv(seco))
    assert "/usr/bin/uv" not in "\n".join(seco)


def _comando(argv: list[str]) -> list[str]:
    for indice in range(len(argv) - 1, -1, -1):
        if argv[indice] == "--":
            return argv[indice + 1:]
    raise AssertionError("argv sem comando")


def test_bootstrap_monta_pin_somente_leitura_sem_editable(tmp_path):
    cfg = _cfg(tmp_path)
    argv = lane.argv_bootstrap(cfg, lane.COMANDO_VENV, pin_ro=True)
    texto = "\n".join(argv)
    assert "--no-install-project" in texto
    assert "editable" not in texto
    assert "--frozen" in texto
    binds = {(origem, destino) for flag, origem, destino in lane.pares_bind(argv) if flag == "--ro-bind"}
    assert (str(cfg.pin), lane.APP_CANON) in binds
    assert "/usr/bin/uv" in texto
    assert SEGREDO not in texto


def test_pin_e_congelados_e11_a_e16(tmp_path):
    assert lane.PIN_SHA == "7d40a51e11f5a2f1536b3bd13467fa2cddb1e3f9"
    for numero in range(11, 17):
        assert lane.congelado_no_pin(RAIZ_REPO, f"s01e{numero:02d}")
    assert not lane.congelado_no_pin(RAIZ_REPO, "s01e21")
    assert not lane.congelado_no_pin(RAIZ_REPO, "s01e10")
    pin = tmp_path / "pin"
    stub = pin / "src" / "dramamuse" / "congelados.py"
    stub.parent.mkdir(parents=True)
    stub.write_text(
        "def eh_congelado(ep):\n    return True\n",
        encoding="utf-8",
    )
    assert lane.congelado_no_pin(pin, "s01e21")


def test_plano_cheio_nao_repete_e_preserva_out():
    disco = lane.Disco(
        rootfs_ok=True, python_ok=True, pin_ok=True, venv_ok=True,
        temporada_ok=True, wrapper_ok=True, env_ok=True, mascara_ok=True,
        home_ok=True, dados_ok=True, initial_episode="s01e21",
    )
    assert lane.plano_de(disco) == ()
    assert lane.fase_de(disco) is lane.Fase.PRONTO
    vazio = lane.Disco()
    assert lane.plano_de(vazio)[0] is lane.Acao.ADOTAR_ROOTFS
    assert lane.preservar_out({"a": "1"}, {"a": "1", "b": "2"})
    assert not lane.preservar_out({"a": "1"}, {})


def test_doctor_vazio_prova_dry_e_sai_2_sem_job(tmp_path, capsys):
    cfg = _pronto(tmp_path, env="# vazio\n")
    chamadas = []

    def executar(argv, timeout):
        chamadas.append(argv)
        if "dramamuse-lane-doctor.py" in " ".join(argv):
            return _proc(0, _estrutura("0"))
        return _proc(0, "SELECIONADO s01e21 proximo anterior=s01e20:no_ar\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")

    rc = lane.doctor(cfg, executar_cmd=executar)
    saida = capsys.readouterr().out
    assert rc == 2
    assert "SELECIONADO s01e21" in saida
    assert "AGENDARIA s01e21" in saida
    assert "DRY_SEM_GASTO" in saida
    assert "CREDENCIAIS_AUSENTES" in saida
    assert "JOB_REAL nao" in saida
    for nome in ("RUNWARE_API_KEY", "GEMINI_API_KEY", "TYPESAFE_API_KEY", "ROTEIRO"):
        assert f"PENDENTE {nome}" in saida
    drys = [argv for argv in chamadas if _comando(argv)[:2] == ["/bin/sh", lane.WRAPPER_CANON]]
    assert drys and all("DRAMAMUSE_EN_DRY" in argv for argv in drys)
    rc_run = lane.run(cfg, executar_cmd=executar)
    assert rc_run == 2
    assert "RUN_NAO_COMECOU" in capsys.readouterr().out
    reais = [
        argv for argv in chamadas
        if _comando(argv)[:2] == ["/bin/sh", lane.WRAPPER_CANON] and "DRAMAMUSE_EN_DRY" not in argv
    ]
    assert reais == []


def test_env_proibido_nao_entra_no_sandbox(tmp_path, capsys):
    cfg = _cfg(tmp_path)
    cfg.env_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.env_file.write_text(f"BUFFER_API_KEY={SEGREDO}\nDESCONHECIDO=1\n", encoding="utf-8")
    os.chmod(cfg.env_file, 0o600)

    def boom(*_args, **_kwargs):
        raise AssertionError("sandbox")

    assert lane.doctor(cfg, executar_cmd=boom) == 2
    assert lane.run(cfg, executar_cmd=boom) == 2
    saida = capsys.readouterr().out
    assert "BUFFER_API_KEY" in saida
    assert "DESCONHECIDO" in saida
    assert SEGREDO not in saida
    assert "RUN_NAO_COMECOU" in saida
    assert "JOB_REAL nao" in saida


def test_congelado_recusado_antes_do_wrapper(tmp_path, capsys):
    cfg = _pronto(tmp_path, episodio="s01e14", env="# vazio\n")

    def boom(*_args, **_kwargs):
        raise AssertionError("sandbox")

    assert lane.doctor(cfg, executar_cmd=boom) == 1
    assert "RECUSO_CONGELADO s01e14" in capsys.readouterr().out


def _executar_gate(saida_run: str, rc_run: int = 0):
    chamadas = []

    def executar(argv, timeout):
        chamadas.append(list(argv))
        texto = "\n".join(argv)
        assert SEGREDO not in texto
        if "dramamuse-lane-doctor.py" in texto:
            return _proc(0, _estrutura("0"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")
        return _proc(rc_run, saida_run)

    return executar, chamadas


def _aprovar(cfg, nome: str, episodio: str, video: bytes) -> Path:
    pasta = cfg.dados / "out" / nome
    pasta.mkdir(parents=True)
    (pasta / "short.mp4").write_bytes(video)
    (pasta / "roteiro.json").write_text("{}", encoding="utf-8")
    (pasta / "manifesto.json").write_text(
        json.dumps({"perfil": "en_folclore", "trilha": None}),
        encoding="utf-8",
    )
    (pasta / "temporada.json").write_text(
        json.dumps({"id": episodio, "publicado": False}),
        encoding="utf-8",
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "dont_write_bytecode", True)
        art = lane.carregar_pin_modulo(cfg.pin, "artifacts")
        art.record_render_rights(pasta, None)
        attempt = art.invalidate(pasta, "in_progress")
        _bundle, identity = art.snapshot(pasta)
        art.atomic_json(pasta / "verificacao.json", {
            **identity,
            "schema": 2,
            "attempt": attempt,
            "policy": art.POLICY,
            "state": "approved",
            "ok": True,
            "perfil": "en_folclore",
            "short_sha256": hashlib.sha256(video).hexdigest(),
            "checagens": [],
        })
    return pasta


def test_ja_gerado_sem_gasto_quando_gate_passa(tmp_path, capsys):
    cfg = _pronto(tmp_path, env=ENV_GATE)
    pasta = _aprovar(cfg, "s01e21", "s01e21", b"video-certo")
    executar, chamadas = _executar_gate("JA_GERADO s01e21 out/s01e21\n")
    rc = lane.run(cfg, executar_cmd=executar)
    saida = capsys.readouterr().out
    assert rc == 0
    assert "JA_GERADO" in saida
    assert "GASTO nao" in saida
    reais = [
        argv for argv in chamadas
        if _comando(argv)[:2] == ["/bin/sh", lane.WRAPPER_CANON] and "DRAMAMUSE_EN_DRY" not in argv
    ]
    assert len(reais) == 1
    recibo = json.loads(cfg.recibo_path.read_text(encoding="utf-8"))
    assert recibo["modo"] == "ja_gerado"
    assert recibo["estado"] == "ja_gerado"
    assert recibo["agendar_desligado"] is False
    assert recibo["real"] is True
    assert recibo["verificacao"] == "aprovado"
    assert recibo["short_sha256"] == hashlib.sha256(b"video-certo").hexdigest()
    assert recibo["video"] == str(pasta / "short.mp4")
    assert SEGREDO not in json.dumps(recibo)


def test_mp4_novo_no_dry_nao_passa(tmp_path):
    leitura = lane.LeituraEnv((), (), (), (), ())
    antes = {}
    depois = {"out/ep/short.mp4": "abc"}
    recibo = lane.fechar_doctor(
        _estrutura(),
        "SELECIONADO s01e21 proximo\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n",
        0, leitura, antes, depois, (), "s01e21",
    )
    assert recibo.rc == 1
    assert recibo.modo == "gasto"


def test_preparar_repetido_nao_apaga_out_nem_copia_rootfs(tmp_path, capsys):
    cfg = _pronto(tmp_path)
    video = cfg.dados / "out" / "ep" / "short.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"intacto")
    rc = lane.preparar(cfg)
    saida = capsys.readouterr().out
    assert rc == 0
    assert video.read_bytes() == b"intacto"
    assert "OUT_PRESERVADO" in saida
    assert "PREPARAR_OK" in saida
    assert "EPISODIO_INICIAL s01e21" in saida
    assert "PIN_REEXPORTA" not in saida
    assert lane.pin_integro(cfg) is True
    assert cfg.rootfs_fonte.exists() is False
    manifesto = json.loads(cfg.manifesto_path.read_text(encoding="utf-8"))
    assert manifesto["code_sha"] == cfg.pin_sha
    assert manifesto["code_sha"] != lane.PIN_SHA
    assert lane.PIN_SHA == "7d40a51e11f5a2f1536b3bd13467fa2cddb1e3f9"
    assert manifesto["fase"] == "pronto"
    assert manifesto["initial_episode"] == "s01e21"
    assert SEGREDO not in json.dumps(manifesto)


def test_status_e_abrir_sem_api(tmp_path, capsys, monkeypatch):
    cfg = _cfg(tmp_path)
    assert lane.main(["status", "--raiz", str(cfg.raiz)]) == 0
    saida = capsys.readouterr().out
    assert "FASE vazio" in saida
    assert "JOB_REAL nao" in saida
    assert "PENDENTE RUNWARE_API_KEY" in saida
    assert lane.main(["abrir", "--raiz", str(cfg.raiz)]) == 2
    assert "SEM_VIDEO" in capsys.readouterr().out
    video = cfg.dados / "out" / "ep" / "short.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    binario = tmp_path / "binarios"
    binario.mkdir()
    marcador = tmp_path / "aberto"
    launcher = binario / "xdg-open"
    launcher.write_text(
        "#!/bin/sh\nprintf '%s' \"$1\" > " + sh_quote(marcador) + "\n",
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    monkeypatch.setenv("PATH", str(binario))
    assert lane.main(["abrir", "--raiz", str(cfg.raiz)]) == 0
    assert marcador.read_text(encoding="utf-8") == str(video)


def test_fixture_wrapper_sha_sempre():
    assert lane.FIXTURE_WRAPPER.is_file()
    assert lane.sha256_arquivo(lane.FIXTURE_WRAPPER) == lane.WRAPPER_SHA256


def test_wrapper_vivo_confere_quando_presente():
    if not VIVO.is_file():
        pytest.skip("wrapper vivo ausente neste ambiente")
    assert lane.sha256_arquivo(VIVO) == lane.WRAPPER_SHA256


def test_env_recusa_export_duplicata_e_casa_com_dotenv(tmp_path):
    invalido = tmp_path / "invalido"
    invalido.write_text(
        "export GEMINI_API_KEY=abc\nGEMINI_API_KEY=\nGEMINI_API_KEY=abc\n",
        encoding="utf-8",
    )
    leitura = lane.ler_env(invalido)
    assert "GEMINI_API_KEY" not in leitura.presentes
    assert leitura.invalidos
    cfg = _cfg(tmp_path)
    cfg.env_file.write_text(invalido.read_text(encoding="utf-8"), encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise AssertionError("sandbox")

    assert lane.doctor(cfg, executar_cmd=boom) == 2
    valido = tmp_path / "valido"
    valido.write_text('GEMINI_API_KEY="abc"\nRUNWARE_API_KEY=\n# nota\n', encoding="utf-8")
    leitura = lane.ler_env(valido)
    ambiente = {}
    for bruta in valido.read_text(encoding="utf-8").splitlines():
        linha = bruta.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        ambiente.setdefault(chave.strip(), valor.strip().strip("'\""))
    assert leitura.presentes == ("GEMINI_API_KEY",)
    assert ambiente["GEMINI_API_KEY"] == "abc"
    assert "RUNWARE_API_KEY" in leitura.vazios
    assert ambiente["RUNWARE_API_KEY"] == ""


def test_doctor_carrega_dotenv_antes_da_chave():
    corpo = lane.DOCTOR_PY
    assert corpo.index("carregar_dotenv") < corpo.index("tem_chave_roteiro")


def test_lock_segundo_processo_falha_sem_sandbox(tmp_path):
    cfg = _cfg(tmp_path)
    lock = cfg.raiz / lane.LOCK_NOME
    segurador = subprocess.Popen(
        [
            sys.executable, "-c",
            "import fcntl, os, time, sys\n"
            f"fd = os.open({str(lock)!r}, os.O_CREAT | os.O_RDWR, 0o600)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "print('HELD', flush=True)\n"
            "time.sleep(30)\n",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert segurador.stdout.readline().strip() == "HELD"
        proc = subprocess.run(
            [
                sys.executable, str(RAIZ_REPO / "scripts" / "dramamuse_lane.py"),
                "doctor", "--raiz", str(cfg.raiz), "--repo", str(RAIZ_REPO),
            ],
            capture_output=True, text=True,
        )
    finally:
        segurador.terminate()
        segurador.wait(timeout=5)
    assert proc.returncode == 1
    assert "LOCK_OCUPADO" in proc.stderr
    assert "bwrap" not in proc.stdout
    assert not cfg.provas.exists()


def test_pin_alterado_falha_antes_do_import(tmp_path, capsys, monkeypatch):
    cfg = _pronto(tmp_path, env="# vazio\n")
    alvo = cfg.pin / "src" / "dramamuse" / "cli.py"
    alvo.write_text(alvo.read_text(encoding="utf-8") + "\n# adulterado\n", encoding="utf-8")
    chamadas = []
    monkeypatch.setattr(
        lane, "carregar_congelados",
        lambda *_args, **_kwargs: chamadas.append("import") or None,
    )

    def boom(*_args, **_kwargs):
        raise AssertionError("sandbox")

    assert lane.doctor(cfg, executar_cmd=boom) == 1
    assert "PIN_DIVERGENTE" in capsys.readouterr().out
    assert chamadas == []
    (cfg.pin / "extra.py").write_text("x", encoding="utf-8")
    assert lane.pin_integro(cfg) is False
    alvo.write_text("restaurado depois\n", encoding="utf-8")
    cache = cfg.pin / "src" / "dramamuse" / "__pycache__"
    cache.mkdir()
    (cache / "congelados.cpython-313.pyc").write_bytes(b"pyc")
    # o arquivo adulterado continua divergente; pycache nao e o motivo
    assert lane.pin_integro(cfg) is False


@pytest.mark.parametrize("alteracao", ["modo", "conteudo"])
def test_pin_revalida_apos_mudanca_mesmo_com_mtime_futuro(tmp_path, alteracao):
    cfg = _pronto(tmp_path)
    marcador = cfg.pin / ".pin-sha"
    estado = marcador.stat()
    os.utime(marcador, ns=(estado.st_atime_ns, estado.st_mtime_ns + 10**12))
    assert lane.pin_integro(cfg) is True
    alvo = cfg.pin / "src" / "dramamuse" / "congelados.py"
    if alteracao == "modo":
        alvo.chmod(alvo.stat().st_mode | stat.S_IXUSR)
    else:
        alvo.write_text("raise RuntimeError('fonte adulterada')\n", encoding="utf-8")
    assert lane.pin_integro(cfg) is False


def test_bytecode_alheio_recusa_antes_de_importar(tmp_path, capsys):
    cfg = _pronto(tmp_path, env="# vazio\n")
    assert lane.pin_integro(cfg) is True
    alvo = cfg.pin / "src" / "dramamuse" / "congelados.py"
    cache = Path(importlib.util.cache_from_source(str(alvo)))
    cache.parent.mkdir(exist_ok=True)
    estado = alvo.stat()
    cabecalho = (
        importlib.util.MAGIC_NUMBER + bytes(4)
        + int(estado.st_mtime).to_bytes(4, "little")
        + estado.st_size.to_bytes(4, "little")
    )
    codigo = compile("raise RuntimeError('bytecode alheio executado')", str(alvo), "exec")
    cache.write_bytes(cabecalho + marshal.dumps(codigo))

    def executar(argv, timeout):
        raise AssertionError("sandbox nao deveria comecar")

    assert lane.doctor(cfg, executar_cmd=executar) == 1
    assert "PIN_DIVERGENTE" in capsys.readouterr().out


def test_preparar_reexporta_pin_adulterado_e_preserva_out(tmp_path, capsys):
    cfg = _pronto(tmp_path)
    video = cfg.dados / "out" / "ep" / "short.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"intacto")
    (cfg.pin / "src" / "dramamuse" / "cli.py").write_text("adulterado\n", encoding="utf-8")
    assert lane.preparar(cfg) == 0
    saida = capsys.readouterr().out
    assert "PIN_REEXPORTA" in saida
    assert video.read_bytes() == b"intacto"
    assert lane.pin_integro(cfg) is True
    assert "adulterado" not in (cfg.pin / "src" / "dramamuse" / "cli.py").read_text(encoding="utf-8")


def test_run_nao_repara_pin(tmp_path, capsys):
    cfg = _pronto(tmp_path, env=ENV_GATE)
    (cfg.pin / "src" / "dramamuse" / "cli.py").write_text("adulterado\n", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise AssertionError("sandbox")

    assert lane.run(cfg, executar_cmd=boom) == 1
    saida = capsys.readouterr().out
    assert "PIN_DIVERGENTE" in saida
    assert "PIN_REEXPORTA" not in saida
    assert "RUN_NAO_COMECOU" in saida
    assert (cfg.pin / "src" / "dramamuse" / "cli.py").read_text(encoding="utf-8") == "adulterado\n"


def _linha_agenda() -> str:
    return "2026-11-06T21:00:00-03:00 AGENDAR_DESLIGADO s01e21 DRAMAMUSE_AUTO_AGENDAR=0: nada agendado\n"


def test_run_concluido_usa_id_e_linha_real(tmp_path, capsys):
    cfg = _pronto(tmp_path, env=ENV_GATE)
    pasta = _aprovar(cfg, "s01e21", "s01e21", b"video-certo")
    decoy = cfg.dados / "out" / "outro" / "short.mp4"
    decoy.parent.mkdir(parents=True)
    decoy.write_bytes(b"mais-novo")
    os.utime(decoy, (2_000_000_000, 2_000_000_000))
    executar, _chamadas = _executar_gate(_linha_agenda())
    assert lane.run(cfg, executar_cmd=executar) == 0
    recibo = json.loads((cfg.raiz / "recibo-real.json").read_text(encoding="utf-8"))
    assert recibo["estado"] == "concluido"
    assert recibo["agendar_desligado"] is True
    assert recibo["verificacao"] == "aprovado"
    assert recibo["short_sha256"] == hashlib.sha256(b"video-certo").hexdigest()
    assert recibo["video"] == str(pasta / "short.mp4")
    assert any("AGENDAR_DESLIGADO s01e21 DRAMAMUSE_AUTO_AGENDAR=0" in linha for linha in recibo["linhas"])
    assert "JOB_REAL sim" in capsys.readouterr().out
    assert lane.status(cfg) == 0
    assert "JOB_REAL sim" in capsys.readouterr().out
    executar_dry, _ = _executar_gate("")
    assert lane.doctor(cfg, executar_cmd=executar_dry) == 0
    assert json.loads((cfg.raiz / "recibo-real.json").read_text(encoding="utf-8"))["estado"] == "concluido"
    assert lane.status(cfg) == 0
    assert "JOB_REAL sim" in capsys.readouterr().out


def test_run_recusa_journal_sha_rc_e_linha_ausente(tmp_path, capsys):
    cfg = _pronto(tmp_path, env=ENV_GATE)
    pasta = _aprovar(cfg, "s01e21", "s01e21", b"video-certo")

    def com_journal(argv, timeout):
        texto = "\n".join(argv)
        assert SEGREDO not in texto
        if "dramamuse-lane-doctor.py" in texto:
            return _proc(0, _estrutura("0"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")
        (pasta / "publicacao.json").write_text("{}", encoding="utf-8")
        return _proc(0, _linha_agenda())

    assert lane.run(cfg, executar_cmd=com_journal) == 1
    recibo = json.loads(cfg.recibo_path.read_text(encoding="utf-8"))
    assert recibo["agendar_desligado"] is False
    assert recibo["estado"] == "recusado"
    assert recibo["verificacao"] is None
    (pasta / "publicacao.json").unlink()
    (pasta / "short.mp4").write_bytes(b"bytes-trocados")
    executar, _ = _executar_gate(_linha_agenda())
    assert lane.run(cfg, executar_cmd=executar) == 1
    assert json.loads(cfg.recibo_path.read_text(encoding="utf-8"))["agendar_desligado"] is False
    (pasta / "short.mp4").write_bytes(b"video-certo")
    executar, _ = _executar_gate(_linha_agenda(), rc_run=1)
    assert lane.run(cfg, executar_cmd=executar) == 1
    falha = json.loads(cfg.recibo_path.read_text(encoding="utf-8"))
    assert falha["estado"] == "falhou"
    assert falha["agendar_desligado"] is False
    executar, _ = _executar_gate("SELECIONADO s01e21\n")
    assert lane.run(cfg, executar_cmd=executar) == 1
    assert "SEM_LINHA_AGENDA" in capsys.readouterr().out
    (pasta / "temporada.json").write_text(
        json.dumps({"id": "s01e20", "publicado": False}), encoding="utf-8",
    )
    executar, _ = _executar_gate(_linha_agenda())
    assert lane.run(cfg, executar_cmd=executar) == 1
    assert lane.status(cfg) == 0
    assert "JOB_REAL nao" in capsys.readouterr().out


def test_launcher_aponta_para_copia_com_recibo(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.raiz.mkdir(exist_ok=True)
    lane.instalar_launcher(cfg, RAIZ_REPO / "scripts" / "dramamuse_lane.py")
    texto = cfg.bin_destino.read_text(encoding="utf-8")
    assert "dramamuse_lane.py" in texto
    assert stat.S_IMODE(cfg.bin_destino.stat().st_mode) & 0o111
    recibo = json.loads((cfg.raiz / "recibo-versao.json").read_text(encoding="utf-8"))
    assert recibo["pin"] == lane.PIN_SHA
    assert recibo["wrapper_sha256"] == lane.WRAPPER_SHA256
    assert SEGREDO not in json.dumps(recibo)


def sh_quote(path: Path) -> str:
    return "'" + str(path).replace("'", "'\"'\"'") + "'"
