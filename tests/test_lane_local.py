"""Comportamento offline da lane local. Nao chama provedor nem le segredo real."""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

import pytest

SEGREDO = "supersegredo-lane-nao-usar"
RAIZ_REPO = Path(__file__).resolve().parents[1]
VIVO = Path("/tmp/dramamuse-local-lane-design/wrapper-vivo.sh")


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
    )
    base.update(troca)
    return lane.Config(**base)


def _escrever(path: Path, texto: str = "", modo: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(texto, encoding="utf-8")
    os.chmod(path, modo)


def _pronto(tmp_path: Path, *, episodio: str = "s01e21", env: str = "", auth: Path | None = None):
    if not VIVO.is_file():
        pytest.skip("wrapper vivo ausente neste ambiente")
    cfg = _cfg(tmp_path, auth=auth or (tmp_path / "auth-ausente.json"))
    _escrever(cfg.rootfs / ".dramamuse-lane-rootfs", "6.1.1-3ubuntu5\n")
    _escrever(cfg.rootfs / "usr" / "bin" / "ffmpeg", "")
    _escrever(cfg.rootfs / "opt" / "python" / ".dramamuse-lane-python", "3.13.13\n")
    _escrever(
        cfg.rootfs / "opt" / "python" / "cpython-3.13.13-linux-x86_64-gnu" / "bin" / "python3.13",
        "",
    )
    origem = RAIZ_REPO / "src" / "dramamuse" / "congelados.py"
    destino = cfg.pin / "src" / "dramamuse" / "congelados.py"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(origem.read_bytes())
    _escrever(cfg.pin / "src" / "dramamuse" / "cli.py", "")
    _escrever(cfg.pin / ".pin-sha", lane.PIN_SHA + "\n")
    _escrever(cfg.venv / ".dramamuse-lane-uv", lane.UV_ESPERADO + "\n")
    _escrever(cfg.venv / "lib" / "python3.13" / "site-packages" / "dramamuse-pin.pth", lane.PTH_CONTEUDO)
    _escrever(
        cfg.venv / "bin" / "dramamuse",
        "#!/projetos/dramaMuse-prod/.venv/bin/python\nfrom dramamuse.cli import main\n",
        0o755,
    )
    _escrever(cfg.venv / "bin" / "python", "", 0o755)
    episodio_md = cfg.temporada / f"{episodio}.md"
    _escrever(episodio_md, f"Status: proximo\n")
    digest = lane.hash_arvore(cfg.temporada)
    _escrever(cfg.temporada / ".season-sha", digest + "\n")
    cfg.wrapper.write_bytes(VIVO.read_bytes())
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
    assert lane.PIN_SHA == "e31a4d8000c968082259e91361fe122909b1805c"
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


def test_ja_gerado_sem_gasto_quando_gate_passa(tmp_path, capsys):
    env = (
        f"RUNWARE_API_KEY={SEGREDO}\nGEMINI_API_KEY={SEGREDO}\n"
        f"TYPESAFE_API_KEY={SEGREDO}\nCOMMANDCODE_API_KEY={SEGREDO}\n"
    )
    cfg = _pronto(tmp_path, env=env)
    chamadas = []

    def executar(argv, timeout):
        chamadas.append(list(argv))
        texto = "\n".join(argv)
        assert SEGREDO not in texto
        if "dramamuse-lane-doctor.py" in texto:
            return _proc(0, _estrutura("0"))
        if "DRAMAMUSE_EN_DRY" in argv:
            return _proc(0, "SELECIONADO s01e21 proximo x\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n")
        return _proc(0, "JA_GERADO s01e21 out/s01e21\n")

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
    assert recibo["agendar_desligado"] is True
    assert SEGREDO not in json.dumps(recibo)


def test_mp4_novo_no_dry_nao_passa(tmp_path):
    leitura = lane.LeituraEnv((), (), (), ())
    antes = {}
    depois = {"out/ep/short.mp4": "abc"}
    recibo = lane.fechar_doctor(_estrutura(), "SELECIONADO s01e21 proximo\nAGENDARIA s01e21 2026-11-07T21:00:00-03:00\n", 0, leitura, antes, depois, (), "s01e21")
    assert recibo.rc == 1
    assert recibo.modo == "gasto"


def test_preparar_repetido_nao_apaga_out_nem_copia_rootfs(tmp_path, capsys, monkeypatch):
    cfg = _pronto(tmp_path)
    video = cfg.dados / "out" / "ep" / "short.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"intacto")
    monkeypatch.setenv("DRAMAMUSE_LANE_RAIZ", str(cfg.raiz))
    monkeypatch.setenv("DRAMAMUSE_LANE_BIN", str(cfg.bin_destino))
    monkeypatch.setenv("DRAMAMUSE_LANE_ROOTFS", str(tmp_path / "fonte-ausente"))
    monkeypatch.setenv("DRAMAMUSE_LANE_REPO", str(RAIZ_REPO))
    monkeypatch.setenv("DRAMAMUSE_LANE_WRAPPER", str(VIVO))
    monkeypatch.setenv("DRAMAMUSE_LANE_TEMPORADA", str(tmp_path / "fonte-temporada-ausente"))
    monkeypatch.setenv("DRAMAMUSE_LANE_AUTH", str(tmp_path / "auth-ausente.json"))
    rc = lane.main(["preparar", "--raiz", str(cfg.raiz)])
    saida = capsys.readouterr().out
    assert rc == 0
    assert video.read_bytes() == b"intacto"
    assert "OUT_PRESERVADO" in saida
    assert "PREPARAR_OK" in saida
    assert "EPISODIO_INICIAL s01e21" in saida
    assert (tmp_path / "fonte-ausente").exists() is False
    manifesto = json.loads(cfg.manifesto_path.read_text(encoding="utf-8"))
    assert manifesto["code_sha"] == lane.PIN_SHA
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


def test_wrapper_vivo_confere_quando_presente():
    if not VIVO.is_file():
        pytest.skip("wrapper vivo ausente neste ambiente")
    assert lane.sha256_arquivo(VIVO) == lane.WRAPPER_SHA256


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
