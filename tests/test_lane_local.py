"""Comportamento offline da lane local. Nao chama provedor nem le segredo real."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import marshal
import os
import shlex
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


def test_argv_do_job_nao_carrega_segredo_nem_hermes_nem_codex(tmp_path):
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
    assert not any(destino.endswith("/.codex") or "/.codex/" in destino for destino in destinos)
    assert str(Path.home() / ".codex") not in texto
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
    assert lane.PIN_SHA == "30fe25109013dc48e6c0f645b54da29f0049ff03"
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
    assert lane.PIN_SHA == "30fe25109013dc48e6c0f645b54da29f0049ff03"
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


def _fp(valor):
    dados = json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(dados.encode()).hexdigest()


@pytest.fixture(scope="session")
def pin_real(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("pin-real")
    pin = raiz / "pin"
    arquivo = subprocess.run(
        ["git", "-C", str(RAIZ_REPO), "archive", lane.PIN_SHA],
        capture_output=True, check=True,
    )
    pin.mkdir()
    subprocess.run(["tar", "-x", "-C", str(pin)], input=arquivo.stdout, check=True)
    _escrever(pin / ".pin-sha", lane.PIN_SHA + "\n")
    (pin / ".venv").mkdir()
    _escrever(pin / ".env", "")
    return pin


def _lane_pin(tmp_path: Path, pin_real: Path):
    cfg = _pronto(tmp_path)
    if cfg.pin.exists():
        shutil.rmtree(cfg.pin)
    shutil.copytree(pin_real, cfg.pin, copy_function=os.link)
    return replace_cfg(cfg)


def replace_cfg(cfg):
    return lane.Config(
        raiz=cfg.raiz,
        repo=RAIZ_REPO,
        bin_destino=cfg.bin_destino,
        uv=cfg.uv,
        wrapper_fonte=cfg.wrapper_fonte,
        rootfs_fonte=cfg.rootfs_fonte,
        temporada_fonte=cfg.temporada_fonte,
        auth=cfg.auth,
        pin_sha=lane.PIN_SHA,
    )


def _manifesto_lane(cfg, episodio="s01e21", code="observado-hoje"):
    cfg.manifesto_path.write_text(json.dumps({
        "schema": lane.SCHEMA,
        "fase": "pronto",
        "initial_episode": episodio,
        "code_sha": code,
    }), encoding="utf-8")


def _falas():
    return [" ".join(f"c{cena}w{n}" for n in range(30)) for cena in range(8)]


def _roteiro(falas, estilos):
    return {
        "titulo": "s01e21 season outline",
        "narracao": " ".join(falas),
        "metadados": {"titulo_post": "E21 outline"},
        "cenas": [
            {
                "fala": fala,
                "estilo_voz": estilos[i],
                "imagens": [
                    {"descricao": "room", "personagens": ""},
                    {"descricao": "door", "personagens": ""},
                ],
            }
            for i, fala in enumerate(falas)
        ],
    }


def _ffmpeg6() -> list[str]:
    proc = subprocess.run(["/usr/bin/ffmpeg", "-version"], capture_output=True, text=True, check=False)
    linha = (proc.stdout or "").splitlines()
    if not linha or "6.1.1" not in linha[0] or "n9." in linha[0]:
        pytest.skip("ffmpeg 6.1.1 do rootfs ausente neste processo")
    return ["/usr/bin/ffmpeg", "/usr/bin/ffprobe"]


def _audio(pasta: Path, durs: list[float]) -> None:
    ffmpeg, ffprobe = _ffmpeg6()
    pasta.mkdir(parents=True, exist_ok=True)
    wavs = []
    for indice, dur in enumerate(durs, 1):
        wav = pasta / f"fala-{indice:02d}.wav"
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i",
             f"sine=frequency=440:sample_rate=24000:duration={dur}",
             "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
            check=True,
        )
        wavs.append(wav)
    lista = pasta / "concat.txt"
    lista.write_text("".join(f"file '{wav}'\n" for wav in wavs), encoding="utf-8")
    subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lista),
         "-c:a", "libmp3lame", "-ar", "24000", "-ac", "1", str(pasta / "narracao.mp3")],
        check=True,
    )
    lista.unlink()


def _durs_medidos(pasta: Path) -> list[float]:
    _, ffprobe = _ffmpeg6()
    durs = []
    for indice in range(1, 9):
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json",
             str(pasta / f"fala-{indice:02d}.wav")],
            capture_output=True, text=True, check=True,
        )
        durs.append(float(json.loads(proc.stdout)["format"]["duration"]))
    return durs


def _saida_tts(falas, durs):
    marcas = []
    sentencas = []
    cursor = 0.0
    for fala, dur in zip(falas, durs, strict=True):
        palavras = fala.split()
        passo = dur / len(palavras)
        bloco = []
        for indice, palavra in enumerate(palavras):
            inicio = cursor + indice * passo
            fim = cursor + (indice + 1) * passo
            item = {
                "word": palavra,
                "start_ms": int(inicio * 1000),
                "end_ms": max(int(fim * 1000), int(inicio * 1000) + 1),
            }
            marcas.append(item)
            bloco.append(dict(item))
        sentencas.append({
            "inicio": cursor,
            "fim": cursor + dur,
            "origem_tempos": "teste",
            "palavras": bloco,
        })
        cursor += dur
    return {
        "audio": "narracao.mp3",
        "marcas": marcas,
        "sentencas": sentencas,
        "durs": durs,
        "ritmo": 0,
        "duracao_base": sum(durs),
        "provedor_tts": "gemini",
        "sinteses_tts": 1,
    }


def _recovery(pasta, *, concluidas, esgotada, hash_roteiro, hash_tts, saida=None, tentativas=None):
    corpo = {
        "schema": 1,
        "policy": "recuperacao-por-etapa-v1",
        "tentativas": tentativas or {"tts": 0, "imagens": 0, "legendas": 0, "render": 0},
        "teto": {"tts": 2, "imagens": 2, "legendas": 2, "render": 2},
        "concluidas": concluidas,
        "esgotada": esgotada,
        "ultimo_erro": None,
        "saidas": {},
        "hash_roteiro": hash_roteiro,
        "hash_insumos": {"tts": hash_tts, "imagens": "0" * 64},
    }
    if saida is not None:
        corpo["saidas"]["tts"] = saida
    (pasta / "recuperacao.json").write_text(json.dumps(corpo), encoding="utf-8")


def _budget(dados: Path, slug: str, reservas: dict, run_id: str) -> Path:
    path = lane._budget_path(dados, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "concluido": False,
        "limite": 100,
        "reservas": reservas,
        "run_id": run_id,
        "schema": 1,
    }, sort_keys=True), encoding="utf-8")
    return path


def _par_voz(tmp_path, pin_real, *, falas=None, hash_vozes=None, durs=None):
    dest = _lane_pin(tmp_path / "dest", pin_real)
    orig = _lane_pin(tmp_path / "orig", pin_real)
    falas = falas or _falas()
    estilos_d = [f"dest-{i}" for i in range(8)]
    estilos_o = [f"orig-{i}" for i in range(8)]
    slug = "s01e21-season-outline"
    for cfg, estilos in ((dest, estilos_d), (orig, estilos_o)):
        _manifesto_lane(cfg, code="7d40a51e11f5" if cfg is dest else "b3a1aeaf810e")
        pasta = cfg.dados / "out" / slug
        pasta.mkdir(parents=True)
        (pasta / "roteiro.json").write_text(
            json.dumps(_roteiro(falas, estilos)), encoding="utf-8",
        )
    pasta_o = orig.dados / "out" / slug
    _audio(pasta_o, durs or [12.0] * 8)
    medidos = _durs_medidos(pasta_o)
    saida = _saida_tts(falas, medidos)
    hash_falas = _fp(falas)
    estilos = [f"dest-{i}" for i in range(8)]
    vozes = hash_vozes if hash_vozes is not None else None
    hash_tts = _fp([falas, estilos, vozes, None, "en_folclore", False])
    _recovery(
        dest.dados / "out" / slug, concluidas=[], esgotada=None,
        hash_roteiro=hash_falas, hash_tts=hash_tts,
    )
    _recovery(
        pasta_o, concluidas=["tts"], esgotada="imagens",
        hash_roteiro=hash_falas, hash_tts=_fp([falas, [f"orig-{i}" for i in range(8)], None, None, "en_folclore", False]),
        saida=saida, tentativas={"tts": 0, "imagens": 2, "legendas": 0, "render": 0},
    )
    _budget(dest.dados, slug, {"jev": 3, "llm": 1, "tts_gemini": 16}, "run-destino")
    _budget(orig.dados, slug, {"tts_gemini": 8, "runware": 78}, "run-origem")
    return dest, orig, slug


def _bytes_arvore(pasta: Path) -> dict[str, bytes]:
    return {
        caminho.relative_to(pasta).as_posix(): caminho.read_bytes()
        for caminho in sorted(pasta.rglob("*"))
        if caminho.is_file() and not caminho.is_symlink()
    }


def test_adocao_valida_preserva_origem_e_orcamento(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    antes_o = _bytes_arvore(orig.dados / "out" / slug)
    antes_b = (lane._budget_path(dest.dados, slug)).read_bytes()
    antes_bo = (lane._budget_path(orig.dados, slug)).read_bytes()
    cfg = replace_cfg(dest)
    cfg = lane.Config(**{**cfg.__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    saida = capsys.readouterr().out
    assert "ADOCAO_VOZ_OK" in saida
    assert "VOZ_REAPROVEITADA sim" in saida
    prova = json.loads(next((dest.raiz / "state" / "provas").glob("*.json")).read_text())
    assert prova["novas_sinteses_gemini"] == 0
    assert prova["resumo"]["estilos_iguais"] is False
    assert prova["origem"]["commit_geracao_comprovado"] is None
    assert prova["sinteses_tts_historico_origem"] == 1
    rec = json.loads((dest.dados / "out" / slug / "recuperacao.json").read_text())
    assert rec["esgotada"] is None
    assert rec["tentativas"]["imagens"] == 0
    assert rec["tentativas"]["tts"] == 0
    assert rec["saidas"]["tts"]["sinteses_tts"] == 1
    assert rec["saidas"]["tts"]["adocao_voz"]["vozes_reaproveitadas"] is True
    assert rec["hash_insumos"]["tts"] == prova["hash_insumos_tts_destino"]
    assert _bytes_arvore(orig.dados / "out" / slug) == antes_o
    assert lane._budget_path(dest.dados, slug).read_bytes() == antes_b
    assert lane._budget_path(orig.dados, slug).read_bytes() == antes_bo
    budget = json.loads(antes_b)
    assert budget["reservas"]["tts_gemini"] == 16
    assert sum(budget["reservas"].values()) == 20
    assert budget["limite"] == 100
    ponteiro = json.loads((dest.raiz / "state" / "adocao.json").read_text())
    assert ponteiro["estado"] == "aplicada"
    backups = list((dest.raiz / "state" / "adocoes").glob("*/anterior"))
    assert len(backups) == 1
    de_novo = _bytes_arvore(dest.dados / "out" / slug)
    assert lane.adotar_voz(cfg) == 0
    assert _bytes_arvore(dest.dados / "out" / slug) == de_novo
    assert list((dest.raiz / "state" / "adocoes").glob("*/anterior")) == backups
    journal = lane._budget_path(dest.dados, slug)
    gasto = json.loads(journal.read_text())
    gasto["reservas"]["runware"] = 4
    journal.write_text(json.dumps(gasto, sort_keys=True), encoding="utf-8")
    assert lane.adotar_voz(cfg) == 0
    assert json.loads(journal.read_text())["reservas"]["runware"] == 4


@pytest.mark.parametrize("ponto", ["antes_backup", "depois_backup", "antes_promover", "depois_promover"])
def test_crash_de_rename_nao_fica_aplicada(tmp_path, pin_real, ponto):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})

    def injecao(nome):
        if nome == ponto:
            raise RuntimeError(ponto)

    with pytest.raises(RuntimeError):
        lane.adotar_voz(cfg, injecao=injecao)
    ponteiro = json.loads((dest.raiz / "state" / "adocao.json").read_text())
    assert ponteiro["estado"] == "preparada"
    executar, chamadas = _executar_gate("SELECIONADO s01e21 proximo\nAGENDARIA s01e21 x\n")
    assert lane.doctor(cfg, executar_cmd=executar) == 1
    assert chamadas == []
    assert lane.adotar_voz(cfg) == 0
    assert json.loads((dest.raiz / "state" / "adocao.json").read_text())["estado"] == "aplicada"
    assert len(list((dest.raiz / "state" / "adocoes").glob("*/anterior"))) == 1
    rec = json.loads((dest.dados / "out" / slug / "recuperacao.json").read_text())
    assert "tts" in rec["concluidas"]


def test_outra_origem_depois_da_adocao_recusa(tmp_path, pin_real):
    dest, orig, _slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    outra = _lane_pin(tmp_path / "outra", pin_real)
    _manifesto_lane(outra)
    with pytest.raises(lane.ErroLane) as exc:
        lane.adotar_voz(lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": outra.raiz}))
    assert exc.value.linha == "ADOCAO_OUTRA_FONTE"


@pytest.mark.parametrize("ajuste,codigo", [
    ("tts_aberta", "ORIGEM_TTS_INCOMPLETA"),
    ("esgotada_tts", "ORIGEM_ESGOTADA_TTS"),
    ("duracao", "DURACAO_FORA"),
    ("mp3", "AUDIO_INVALIDO"),
    ("cena", "AUDIO_INVALIDO"),
    ("basename", "BASENAME"),
    ("symlink", "SYMLINK"),
    ("nan", "DURACAO_FORA"),
    ("timestamp", "MARCA_INVALIDA"),
    ("falas", "FALAS_DIFERENTES"),
    ("ordem", "FALAS_DIFERENTES"),
    ("episodio", "EPISODIO_DIFERENTE"),
    ("esgotado", "DESTINO_ESGOTADO"),
    ("publicado", "PUBLICADO"),
    ("render", "DESTINO_RENDERIZADO"),
    ("vozes_lista", "HASH_INSUMOS"),
])
def test_recusas_nao_alteram_destino(tmp_path, pin_real, ajuste, codigo):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    pasta_d = dest.dados / "out" / slug
    pasta_o = orig.dados / "out" / slug
    antes = _bytes_arvore(pasta_d)
    if ajuste == "tts_aberta":
        rec = json.loads((pasta_o / "recuperacao.json").read_text())
        rec["concluidas"] = []
        (pasta_o / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
    elif ajuste == "esgotada_tts":
        rec = json.loads((pasta_o / "recuperacao.json").read_text())
        rec["esgotada"] = "tts"
        (pasta_o / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
    elif ajuste == "duracao":
        rec = json.loads((pasta_o / "recuperacao.json").read_text())
        rec["saidas"]["tts"]["durs"] = [1.0] * 8
        rec["saidas"]["tts"]["duracao_base"] = 8.0
        (pasta_o / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
    elif ajuste == "mp3":
        (pasta_o / "narracao.mp3").write_bytes(b"nao-audio")
    elif ajuste == "cena":
        (pasta_o / "fala-08.wav").unlink()
    elif ajuste == "basename":
        rec = json.loads((pasta_o / "recuperacao.json").read_text())
        rec["saidas"]["tts"]["audio"] = "../narracao.mp3"
        (pasta_o / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
    elif ajuste == "symlink":
        alvo = pasta_o / "fala-01.wav"
        dados = alvo.read_bytes()
        alvo.unlink()
        real = pasta_o / "fala-real.wav"
        real.write_bytes(dados)
        alvo.symlink_to(real.name)
    elif ajuste == "nan":
        rec = json.loads((pasta_o / "recuperacao.json").read_text())
        rec["saidas"]["tts"]["durs"][0] = float("nan")
        (pasta_o / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
    elif ajuste == "timestamp":
        rec = json.loads((pasta_o / "recuperacao.json").read_text())
        rec["saidas"]["tts"]["marcas"][-1]["end_ms"] = 999999999
        (pasta_o / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
    elif ajuste == "falas":
        roteiro = json.loads((pasta_o / "roteiro.json").read_text())
        roteiro["cenas"][0]["fala"] = "outra fala " + roteiro["cenas"][0]["fala"]
        (pasta_o / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    elif ajuste == "ordem":
        roteiro = json.loads((pasta_o / "roteiro.json").read_text())
        roteiro["cenas"][0], roteiro["cenas"][1] = roteiro["cenas"][1], roteiro["cenas"][0]
        (pasta_o / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    elif ajuste == "episodio":
        _manifesto_lane(orig, episodio="s01e20")
    elif ajuste == "esgotado":
        rec = json.loads((pasta_d / "recuperacao.json").read_text())
        rec["esgotada"] = "imagens"
        (pasta_d / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
        antes = _bytes_arvore(pasta_d)
    elif ajuste == "publicado":
        (pasta_d / "publicacao.json").write_text("{}", encoding="utf-8")
        antes = _bytes_arvore(pasta_d)
    elif ajuste == "render":
        (pasta_d / "short.mp4").write_bytes(b"video")
        antes = _bytes_arvore(pasta_d)
    elif ajuste == "vozes_lista":
        falas = _falas()
        estilos = [f"dest-{i}" for i in range(8)]
        rec = json.loads((pasta_d / "recuperacao.json").read_text())
        rec["hash_insumos"]["tts"] = _fp([falas, estilos, [None] * 8, None, "en_folclore", False])
        (pasta_d / "recuperacao.json").write_text(json.dumps(rec), encoding="utf-8")
        antes = _bytes_arvore(pasta_d)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    with pytest.raises(lane.ErroLane) as exc:
        lane.adotar_voz(cfg)
    assert codigo in exc.value.linha
    assert _bytes_arvore(pasta_d) == antes


def test_origem_igual_recusa(tmp_path, pin_real):
    dest, _orig, _slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": dest.raiz})
    with pytest.raises(lane.ErroLane) as exc:
        lane.adotar_voz(cfg)
    assert exc.value.linha == "ORIGEM_IGUAL_DESTINO"


def test_lock_da_origem_recusa_sem_mutar(tmp_path, pin_real):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    antes = _bytes_arvore(dest.dados / "out" / slug)
    lock = orig.raiz / lane.LOCK_NOME
    segurador = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl, os, time, sys\n"
         f"fd = os.open({str(lock)!r}, os.O_CREAT | os.O_RDWR, 0o600)\n"
         "fcntl.flock(fd, fcntl.LOCK_EX)\n"
         "print('HELD', flush=True)\n"
         "time.sleep(30)\n"],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        assert segurador.stdout.readline().strip() == "HELD"
        cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
        with pytest.raises(lane.ErroLane) as exc:
            lane.adotar_voz(cfg)
    finally:
        segurador.terminate()
        segurador.wait(timeout=5)
    assert exc.value.linha == "LOCK_OCUPADO"
    assert _bytes_arvore(dest.dados / "out" / slug) == antes


def test_metadata_nao_invalida_e_fala_recusa_antes_do_wrapper(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    capsys.readouterr()
    roteiro = json.loads((dest.dados / "out" / slug / "roteiro.json").read_text())
    roteiro["titulo"] = "titulo novo que nao e fala"
    (dest.dados / "out" / slug / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    executar, chamadas = _executar_gate("SELECIONADO s01e21 proximo\nAGENDARIA s01e21 x\n")
    rc_meta = lane.doctor(cfg, executar_cmd=executar)
    assert rc_meta in (0, 2)
    assert chamadas
    assert "ADOCAO_INVALIDA" not in capsys.readouterr().out
    roteiro["cenas"][0]["estilo_voz"] = "estilo-trocado"
    (dest.dados / "out" / slug / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    executar, chamadas = _executar_gate("SELECIONADO s01e21 proximo\nAGENDARIA s01e21 x\n")
    assert lane.doctor(cfg, executar_cmd=executar) == 1
    assert chamadas == []
    assert "ADOCAO_INVALIDA" in capsys.readouterr().out
    roteiro["cenas"][0]["estilo_voz"] = "dest-0"
    roteiro["cenas"][0]["voz_personagem"] = "Kore"
    (dest.dados / "out" / slug / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    executar, chamadas = _executar_gate("SELECIONADO s01e21 proximo\nAGENDARIA s01e21 x\n")
    assert lane.doctor(cfg, executar_cmd=executar) == 1
    assert chamadas == []
    assert "ADOCAO_INVALIDA" in capsys.readouterr().out
    roteiro["cenas"][0].pop("voz_personagem")
    roteiro["cenas"][0]["fala"] = "fala trocada " + roteiro["cenas"][0]["fala"]
    (dest.dados / "out" / slug / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    executar, chamadas = _executar_gate("SELECIONADO s01e21 proximo\nAGENDARIA s01e21 x\n")
    assert lane.doctor(cfg, executar_cmd=executar) == 1
    assert chamadas == []
    assert "ADOCAO_INVALIDA" in capsys.readouterr().out


def test_audio_alterado_bloqueia_antes_do_provider(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    (dest.dados / "out" / slug / "narracao.mp3").write_bytes(b"trocado")
    executar, chamadas = _executar_gate("x")
    assert lane.run(cfg, executar_cmd=executar) == 1
    assert chamadas == []
    saida = capsys.readouterr().out
    assert "ADOCAO_CORROMPIDA" in saida
    assert "RUN_NAO_COMECOU" in saida


def _carimbar_verificacao(cfg, pasta: Path, video: bytes) -> None:
    # O verificador real roda com o pin somente leitura e sem bytecode.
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


def test_run_com_voz_exige_verificar_novo(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    _escrever(dest.env_file, ENV_GATE, 0o600)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    pasta = dest.dados / "out" / slug
    (pasta / "verificacao.json").write_text(json.dumps({"ok": True, "state": "approved"}), encoding="utf-8")
    chamadas = []

    def executar(argv, timeout):
        chamadas.append(list(argv))
        if "dramamuse-lane-doctor.py" in " ".join(argv):
            return _proc(0, _estrutura("1"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")
        if "--verificar" in argv:
            return _proc(1, "REPROVADO\n")
        (pasta / "short.mp4").write_bytes(b"video-certo")
        (pasta / "manifesto.json").write_text(json.dumps({"perfil": "en_folclore"}), encoding="utf-8")
        (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21", "publicado": False}), encoding="utf-8")
        return _proc(0, _linha_agenda())

    assert lane.run(cfg, executar_cmd=executar) == 1
    assert any("--verificar" in argv and "--unshare-net" in argv for argv in chamadas)
    assert "VERIFICACAO_APOS_ADOCAO" in capsys.readouterr().out
    real = dest.raiz / "recibo-real.json"
    assert not real.exists() or json.loads(real.read_text()).get("estado") != "concluido"
    assert (dest.raiz / "state" / "provas" / "verificar-pos-adocao.rc").read_text().strip() == "1"


def test_run_com_voz_conclui_so_depois_do_verificar(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    _escrever(dest.env_file, ENV_GATE, 0o600)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    pasta = dest.dados / "out" / slug
    video = b"video-certo"

    def executar(argv, timeout):
        if "dramamuse-lane-doctor.py" in " ".join(argv):
            return _proc(0, _estrutura("1"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")
        if "--verificar" in argv:
            assert "--unshare-net" in argv
            _carimbar_verificacao(cfg, pasta, video)
            return _proc(0, "OK\n")
        (pasta / "short.mp4").write_bytes(video)
        (pasta / "manifesto.json").write_text(json.dumps({"perfil": "en_folclore"}), encoding="utf-8")
        (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21", "publicado": False}), encoding="utf-8")
        return _proc(0, _linha_agenda())

    assert lane.run(cfg, executar_cmd=executar) == 0
    recibo = json.loads((dest.raiz / "recibo-real.json").read_text())
    assert recibo["estado"] == "concluido"
    assert recibo["voz_reaproveitada"] is True
    assert recibo["geracao_integral_nova"] is False
    saida = capsys.readouterr().out
    assert "VOZ_REAPROVEITADA sim" in saida
    assert "GERACAO_INTEGRAL_NOVA nao" in saida
    manifesto = json.loads((pasta / "manifesto.json").read_text())
    assert manifesto["adocao_voz"]["novas_sinteses_gemini"] == 0
    assert (dest.raiz / "state" / "provas" / "verificar-pos-adocao.rc").read_text().strip() == "0"


def test_gasto_gemini_recusa_conclusao(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    _escrever(dest.env_file, ENV_GATE, 0o600)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    pasta = dest.dados / "out" / slug
    journal = lane._budget_path(dest.dados, slug)

    def executar(argv, timeout):
        if "dramamuse-lane-doctor.py" in " ".join(argv):
            return _proc(0, _estrutura("1"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")
        if "--verificar" in argv:
            return _proc(0, "OK\n")
        corpo = json.loads(journal.read_text())
        corpo["reservas"]["tts_gemini"] = 17
        journal.write_text(json.dumps(corpo), encoding="utf-8")
        (pasta / "short.mp4").write_bytes(b"video-certo")
        (pasta / "manifesto.json").write_text(json.dumps({"perfil": "en_folclore", "adocao_voz": {"ja": True}}), encoding="utf-8")
        (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21", "publicado": False}), encoding="utf-8")
        return _proc(0, _linha_agenda())

    assert lane.run(cfg, executar_cmd=executar) == 1
    assert "VOZ_ADOTADA_GASTO_GEMINI" in capsys.readouterr().out
    real = dest.raiz / "recibo-real.json"
    assert not real.exists() or json.loads(real.read_text()).get("estado") != "concluido"


def test_retomada_do_pin_pula_tts(tmp_path, pin_real, monkeypatch):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    pasta = dest.dados / "out" / slug
    rec = lane.carregar_pin_modulo(cfg.pin, "recuperacao")
    def boom():
        raise AssertionError("tts chamado")
    saida = rec.executar(str(pasta), "tts", boom)
    assert "durs" in saida
    assert saida["adocao_voz"]["novas_sinteses_gemini"] == 0
    jev_antes = json.loads((pasta / "roteiro.json").read_text()).get("jev")
    chamadas = []

    def imagens():
        chamadas.append("imagens")
        return {"imagens": 16}

    assert rec.executar(str(pasta), "imagens", imagens)["imagens"] == 16
    assert chamadas == ["imagens"]
    assert json.loads((pasta / "roteiro.json").read_text()).get("jev") == jev_antes
    assert rec.pode_pular(str(pasta), "render") is False


@pytest.mark.parametrize("corrupcao", ["json", "symlink", "ausente", "tts_aberta", "prova_fora", "run_id", "limite", "fechado"])
def test_adocao_recusa_estado_corrompido_antes_do_wrapper(tmp_path, pin_real, corrupcao):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    ponteiro = dest.raiz / "state" / "adocao.json"
    if corrupcao == "json":
        ponteiro.write_text("{")
    elif corrupcao == "symlink":
        ponteiro.unlink()
        ponteiro.symlink_to(tmp_path / "ausente.json")
    elif corrupcao == "ausente":
        ponteiro.unlink()
    elif corrupcao == "tts_aberta":
        arquivo = dest.dados / "out" / slug / "recuperacao.json"
        dados = json.loads(arquivo.read_text())
        dados["concluidas"] = []
        arquivo.write_text(json.dumps(dados))
    elif corrupcao == "prova_fora":
        dados = json.loads(ponteiro.read_text())
        copia = tmp_path / "prova-fora.json"
        copia.write_bytes(Path(dados["prova"]).read_bytes())
        dados["prova"] = str(copia)
        ponteiro.write_text(json.dumps(dados))
    else:
        arquivo = lane._budget_path(dest.dados, slug)
        dados = json.loads(arquivo.read_text())
        dados[{"run_id": "run_id", "limite": "limite", "fechado": "concluido"}[corrupcao]] = {
            "run_id": "outro-run", "limite": 200, "fechado": True,
        }[corrupcao]
        arquivo.write_text(json.dumps(dados))
    assert lane._recusa_adocao(cfg, "s01e21") is not None


def test_insumos_python_do_rootfs_com_link_absoluto(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    python = cfg.venv / "bin" / "python"
    python.parent.mkdir(parents=True)
    alvo = "/opt/python/teste/bin/python3.13"
    python.symlink_to(alvo)
    _escrever(cfg.rootfs / alvo.lstrip("/"), "python de teste", 0o755)
    esperado = {"falas": ["a"], "estilos": None, "vozes": None, "perfil": "en_folclore"}
    monkeypatch.setattr(lane.subprocess, "run", lambda *a, **k: _proc(0, json.dumps(esperado)))
    assert lane._insumos_sandbox(cfg, {"cenas": []}, "tema") == esperado


def test_import_falho_do_pin_nao_deixa_modulo_parcial(tmp_path):
    pin = tmp_path / "pin"
    _escrever(pin / "src/dramamuse/__init__.py", "")
    _escrever(pin / "src/dramamuse/pipeline.py", "raise ModuleNotFoundError('dependencia de teste ausente')\n")
    for _ in range(2):
        with pytest.raises(ModuleNotFoundError, match="dependencia de teste ausente"):
            lane.carregar_pin_modulo(pin, "pipeline")


def test_snapshot_dos_juizes_usa_a_temporada_montada(tmp_path):
    cfg = _cfg(tmp_path)
    argv = lane.argv_sandbox(cfg, ["/bin/true"])
    indice = argv.index("RV_CEREBRO")
    assert argv[indice - 1] == "--setenv"
    assert argv[indice + 1] == lane.TEMPORADA_CANON


@pytest.mark.parametrize("aprovado", [True, False])
def test_status_distingue_episodio_aprovado_de_nova_geracao(tmp_path, monkeypatch, capsys, aprovado):
    cfg = _cfg(tmp_path)
    _escrever(cfg.provas / "estrutura.stdout", "TEM_CHAVE_ROTEIRO=1\n")
    _escrever(cfg.env_file, "\n".join(l for l in ENV_GATE.splitlines() if not l.startswith("COMMANDCODE_API_KEY=")), 0o600)
    pasta = cfg.dados / "out" / "s01e21-season-outline"
    pasta.mkdir(parents=True)
    _escrever(cfg.recibo_path, json.dumps({"modo": "ja_gerado", "rc": 0, "linhas": []}))
    _escrever(cfg.raiz / "recibo-real.json", json.dumps({
        "estado": "ja_gerado", "rc": 0, "real": True, "video": str(pasta / "short.mp4"),
        "verificacao": "aprovado", "voz_reaproveitada": True,
    }))
    monkeypatch.setattr(lane, "ler_disco", lambda *a: lane.Disco(initial_episode="s01e21"))
    monkeypatch.setattr(lane, "_avaliar_pasta", lambda *a: {"terminou": aprovado, "publicou": False, "id": "s01e21"})
    assert lane.status(cfg) == 0
    saida = capsys.readouterr().out
    assert "PENDENTE ROTEIRO" not in saida
    assert "JOB_REAL nao" in saida
    assert ("EPISODIO_APROVADO sim" if aprovado else "EPISODIO_APROVADO nao") in saida


def test_episodio_canonico_preserva_backup_do_pipeline(tmp_path):
    dados = tmp_path / "dados"
    slug = "s01e21-season-outline"
    for nome in (slug, slug + ".anterior-20261107-155220", slug + ".anterior-20261107-155220-2"):
        for arquivo in ("roteiro.json", "recuperacao.json"):
            _escrever(dados / "out" / nome / arquivo, "{}")
    assert lane._episodio_unico(dados, slug) == dados / "out" / slug
    for arquivo in ("roteiro.json", "recuperacao.json"):
        _escrever(dados / "out" / (slug + "-copia") / arquivo, "{}")
    with pytest.raises(lane.ErroLane, match="EPISODIO_AMBIGUO"):
        lane._episodio_unico(dados, slug)


@pytest.mark.parametrize("saida,rc,aceito", [('{"terminou":true,"id":"s01e21","publicou":false}', 0, True), ('[]', 0, False), ('', 1, False)])
def test_avaliacao_final_usa_runtime_quando_host_nao_tem_dependencia(tmp_path, monkeypatch, saida, rc, aceito):
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(lane, "pin_integro", lambda _cfg: True)
    def ausente(*args):
        raise ModuleNotFoundError("PIL")
    monkeypatch.setattr(lane, "carregar_pin_modulo", ausente)
    chamadas = []
    def executar(argv, timeout):
        chamadas.append(argv)
        return _proc(rc, saida)
    monkeypatch.setattr(lane, "executar", executar)
    pasta = cfg.dados / "out" / "s01e21-season-outline"
    if aceito:
        assert lane._avaliar_pasta(cfg, pasta, "s01e21")["terminou"] is True
    else:
        with pytest.raises(lane.ErroLane):
            lane._avaliar_pasta(cfg, pasta, "s01e21")
    assert "--unshare-net" in chamadas[0]
    assert lane.DADOS_CANON + "/out/s01e21-season-outline" in chamadas[0]


def test_sentenca_recusa_palavra_fora_do_audio():
    sentenca = {"inicio": 0.0, "fim": 10.0, "palavras": [
        {"word": "night", "start_ms": 0, "end_ms": 9999999},
    ]}
    with pytest.raises(lane.ErroLane, match="MARCA_INVALIDA"):
        lane._validar_sentencas([sentenca], ["night"], 10.0)


def test_gasto_gemini_mesmo_com_wrapper_falho(tmp_path, pin_real, capsys):
    dest, orig, slug = _par_voz(tmp_path, pin_real)
    _escrever(dest.env_file, ENV_GATE, 0o600)
    cfg = lane.Config(**{**replace_cfg(dest).__dict__, "origem_voz": orig.raiz})
    assert lane.adotar_voz(cfg) == 0
    def executar(argv, timeout):
        if "dramamuse-lane-doctor.py" in " ".join(argv):
            return _proc(0, _estrutura("1"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 data\n")
        arquivo = lane._budget_path(dest.dados, slug)
        dados = json.loads(arquivo.read_text())
        dados["reservas"]["tts_gemini"] += 1
        arquivo.write_text(json.dumps(dados))
        return _proc(1, "FALHA\n")
    assert lane.run(cfg, executar_cmd=executar) == 1
    assert "VOZ_ADOTADA_GASTO_GEMINI" in capsys.readouterr().out


def test_launcher_aponta_para_copia_com_recibo(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.raiz.mkdir(exist_ok=True)
    lane.instalar_launcher(cfg, RAIZ_REPO / "scripts" / "dramamuse_lane.py")
    texto = cfg.bin_destino.read_text(encoding="utf-8")
    assert "dramamuse_lane.py" in texto
    assert f"export DRAMAMUSE_LANE_RAIZ={shlex.quote(str(cfg.raiz.resolve()))}" in texto
    assert f"export DRAMAMUSE_LANE_BIN={shlex.quote(str(cfg.bin_destino.resolve()))}" in texto
    assert stat.S_IMODE(cfg.bin_destino.stat().st_mode) & 0o111
    recibo = json.loads((cfg.raiz / "recibo-versao.json").read_text(encoding="utf-8"))
    assert recibo["pin"] == lane.PIN_SHA
    assert recibo["wrapper_sha256"] == lane.WRAPPER_SHA256
    assert SEGREDO not in json.dumps(recibo)


def test_bin_padrao_segue_o_nome_da_raiz(tmp_path, monkeypatch):
    """Erro real: preparar --raiz validacao-2 sobrescrevia dramamuse-lane."""
    monkeypatch.delenv("DRAMAMUSE_LANE_BIN", raising=False)
    monkeypatch.delenv("DRAMAMUSE_LANE_RAIZ", raising=False)
    raiz = tmp_path / "dramamuse-lane-validacao-2"
    raiz.mkdir()
    cfg, _ = lane.config_de([
        "preparar", "--raiz", str(raiz), "--repo", str(RAIZ_REPO),
    ])
    assert cfg.bin_destino == Path.home() / ".local/bin" / "dramamuse-lane-validacao-2"
    assert cfg.bin_destino.name != "dramamuse-lane"


def test_raiz_explicito_vence_bin_do_launcher(tmp_path, monkeypatch):
    """Bugbot #143: wrapper exporta BIN; --raiz ainda deve apontar o bin novo."""
    monkeypatch.setenv(
        "DRAMAMUSE_LANE_BIN", str(Path.home() / ".local/bin" / "dramamuse-lane"))
    monkeypatch.setenv(
        "DRAMAMUSE_LANE_RAIZ", str(Path.home() / ".local/share" / "dramamuse-lane"))
    raiz = tmp_path / "dramamuse-lane-validacao-2"
    raiz.mkdir()
    cfg, _ = lane.config_de([
        "preparar", "--raiz", str(raiz), "--repo", str(RAIZ_REPO),
    ])
    assert cfg.raiz == raiz
    assert cfg.bin_destino == Path.home() / ".local/bin" / "dramamuse-lane-validacao-2"


def sh_quote(path: Path) -> str:
    return "'" + str(path).replace("'", "'\"'\"'") + "'"
