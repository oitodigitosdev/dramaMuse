"""Cache persistente de dependencias do render no PC (offline).

Dois niveis: o contrato de `render_pc` (cache miss/hit, symlink para
`<deps>/node_modules`, limpeza so do workspace efemero) com SSH/rsync
substituidos, e `script_preparar_deps_pc` rodando no `/bin/bash` de verdade,
com `HOME` temporario e `systemd-run`/`npm` de mentira no `PATH`.
"""
from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from dramamuse import remotion_executor as rex

LOCK = "abc123"


def _comando_remoto(cmd: list[str]) -> str:
    """O comando que seguiria para o shell do PC (o `_script_isolado` embrulha)."""
    return shlex.split(cmd[-1])[-1]


def _pc_falso(monkeypatch, tmp_path, saida, *, carimbo="", probe="headless\n"):
    """Substitui SSH e rsync no caminho do PC, guardando os comandos remotos."""
    work = tmp_path / "ws"
    work.mkdir()
    chamadas: list[list[str]] = []

    def fake_rodar(cmd, **kwargs):
        if cmd[0] == "ssh":
            cmd = [*cmd[:-1], _comando_remoto(cmd)]
        chamadas.append(list(cmd))
        if cmd[0] == "ssh":
            comando = cmd[-1]
            if comando == "nproc":
                return SimpleNamespace(returncode=0, stdout="8\n", stderr="")
            # `script_navegador_pc` tambem comeca com `if [ -x`; o probe decide.
            if comando.endswith(rex.PC_BROWSER_PROBE):
                return SimpleNamespace(returncode=0, stdout=probe, stderr="")
            if comando.startswith("if [ -x "):
                return SimpleNamespace(returncode=0, stdout=carimbo, stderr="")
            if comando.startswith("test -s "):
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if "remotion render" in comando:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if cmd[0] == "rsync" and cmd[-1] == str(saida):
            saida.write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    monkeypatch.setattr(rex, "_sha256_package_lock", lambda: LOCK)
    monkeypatch.delenv(rex.PC_BROWSER_ENV, raising=False)
    return work, chamadas


def _workspace_da_tentativa(chamadas: list[list[str]]) -> str:
    envio = next(c for c in chamadas if c[0] == "rsync" and "--relative" in c)
    return envio[-1].split(":", 1)[1].rstrip("/")


def _deps_sh() -> str:
    return f"{rex.PC_DEPS_DIR_SH}/{shlex.quote(LOCK)}"


def test_render_pc_cache_miss_de_deps_instala_e_limpa_so_o_workspace(tmp_path, monkeypatch):
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _pc_falso(monkeypatch, tmp_path, saida, carimbo="")
    deps_sh = _deps_sh()

    assert rex.render_pc(work, saida, 60) == 4
    ws_sh = f'{rex.PC_WORKSPACE_SH}/{_workspace_da_tentativa(chamadas).rsplit("/", 1)[-1]}'

    preparos = [c[-1] for c in chamadas if c[0] == "ssh" and "flock -x 9" in c[-1]]
    assert len(preparos) == 1
    preparo = preparos[0]
    assert deps_sh in preparo
    assert f"9>{deps_sh}.lock" in preparo
    assert "npm ci" in preparo
    assert rex.SYSTEMD_RUN_PC in preparo
    # o npm ci roda dentro do comando de slice; o cp sai do workspace efemero
    assert f"cp {ws_sh}/package.json {ws_sh}/package-lock.json" in preparo

    vinculos = [c[-1] for c in chamadas if c[0] == "ssh" and c[-1].startswith("ln -sfn ")]
    assert vinculos == [f"ln -sfn {deps_sh}/node_modules {ws_sh}/node_modules"]

    sondas = [c[-1] for c in chamadas
              if c[0] == "ssh" and c[-1].endswith(rex.PC_BROWSER_PROBE)]
    assert len(sondas) == 1
    assert deps_sh in sondas[0]
    assert ws_sh not in sondas[0]

    limpezas = [c[-1] for c in chamadas
                if c[0] == "ssh" and c[-1].startswith("rm -rf -- ")]
    assert limpezas == [f"rm -rf -- {ws_sh}"]
    assert all(rex.PC_DEPS_DIR_SH not in comando for comando in limpezas)


def test_render_pc_cache_hit_de_deps_pula_npm_ci_e_limpa_so_o_workspace(tmp_path, monkeypatch):
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _pc_falso(monkeypatch, tmp_path, saida, carimbo=LOCK)
    deps_sh = _deps_sh()

    assert rex.render_pc(work, saida, 60) == 4
    ws_sh = f'{rex.PC_WORKSPACE_SH}/{_workspace_da_tentativa(chamadas).rsplit("/", 1)[-1]}'

    assert not [c for c in chamadas
                if c[0] == "ssh" and ("npm ci" in c[-1] or "flock -x 9" in c[-1])]

    vinculos = [c[-1] for c in chamadas if c[0] == "ssh" and c[-1].startswith("ln -sfn ")]
    assert vinculos == [f"ln -sfn {deps_sh}/node_modules {ws_sh}/node_modules"]

    limpezas = [c[-1] for c in chamadas
                if c[0] == "ssh" and c[-1].startswith("rm -rf -- ")]
    assert limpezas == [f"rm -rf -- {ws_sh}"]
    assert all(rex.PC_DEPS_DIR_SH not in comando for comando in limpezas)


# --- script de shell de verdade (sem rede, sem node) -----------------------

# `systemd-run` de mentira: consome as opcoes e roda o `/bin/bash -c` do fim.
SYSTEMD_RUN_FALSO = """#!/bin/sh
while [ "$#" -gt 0 ]; do
  case "$1" in
    /bin/bash) shift; exec /bin/bash "$@";;
    *) shift;;
  esac
done
exit 1
"""

# `npm ci` de mentira: registra a chamada e monta o node_modules que o carimbo
# e o navegador do cache esperam encontrar.
NPM_FALSO = """#!/bin/sh
printf '%s\\n' "$*" >> {marcador}
mkdir -p node_modules/.bin
printf '#!/bin/sh\\n' > node_modules/.bin/remotion
chmod +x node_modules/.bin/remotion
alvo=node_modules/.remotion/chrome-headless-shell/linux64/chrome-headless-shell-linux64
mkdir -p "$alvo"
printf 'binario' > "$alvo/chrome-headless-shell"
"""


def _pc_real(tmp_path, *, npm_falha: bool = False):
    """HOME temporario, workspace efemero e binarios falsos de systemd-run/npm."""
    home = tmp_path / "home"
    home.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "package.json").write_text("{}", encoding="utf-8")
    (ws / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marcador = tmp_path / "npm-chamadas.txt"
    npm = bin_dir / "npm"
    script = NPM_FALSO.format(marcador=marcador)
    if npm_falha:
        script += "exit 1\n"
    npm.write_text(script, encoding="utf-8")
    npm.chmod(0o755)
    systemd_run = bin_dir / "systemd-run"
    systemd_run.write_text(SYSTEMD_RUN_FALSO, encoding="utf-8")
    systemd_run.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(home)}
    return home, ws, marcador, env


def _rodar(script: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", "-c", script], env=env,
        capture_output=True, text=True, timeout=60,
    )


def _deps_do_home(home: Path) -> Path:
    return home / ".cache" / "dramamuse-remotion" / "deps" / LOCK


def test_script_preparar_deps_pc_publica_cache_atomico_e_so_reinstala_no_miss(tmp_path):
    home, ws, marcador, env = _pc_real(tmp_path)
    deps_sh = _deps_sh()
    deps = _deps_do_home(home)

    preparo = rex.script_preparar_deps_pc(deps_sh, shlex.quote(str(ws)), LOCK)
    proc = _rodar(preparo, env)
    assert proc.returncode == 0, proc.stderr

    assert (deps / rex.PC_HEADLESS_BIN_REL).is_file()
    assert (deps / "node_modules" / ".bin" / "remotion").is_file()
    assert (deps / rex.CARIMBO_REL).read_text(encoding="utf-8") == LOCK
    assert (deps / "package.json").is_file()
    assert marcador.read_text(encoding="utf-8").splitlines() == ["ci --no-audit --no-fund"]
    # troca atomica: nenhum diretorio temporario sobrou no cache
    assert list(deps.parent.glob("*.tmp.*")) == []

    # o symlink que `render_pc` cria le o node_modules do cache pelo workspace
    vinculo = ws / "node_modules"
    _rodar(f"ln -sfn {deps_sh}/node_modules {shlex.quote(str(ws))}/node_modules", env)
    assert (vinculo / ".bin" / "remotion").is_file()

    # limpar o workspace efemero nao leva o cache nem o chrome-headless-shell
    subprocess.run(["rm", "-rf", "--", str(ws)], env=env, check=True, timeout=60)
    assert not ws.exists()
    assert (deps / rex.PC_HEADLESS_BIN_REL).is_file()
    assert (deps / "node_modules" / ".bin" / "remotion").is_file()
    assert (deps / rex.CARIMBO_REL).read_text(encoding="utf-8") == LOCK

    # segunda tentativa com carimbo igual: nem chega a chamar o npm
    ws2 = tmp_path / "ws2"
    ws2.mkdir()
    (ws2 / "package.json").write_text("{}", encoding="utf-8")
    (ws2 / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    preparo2 = rex.script_preparar_deps_pc(deps_sh, shlex.quote(str(ws2)), LOCK)
    proc2 = _rodar(preparo2, env)
    assert proc2.returncode == 0, proc2.stderr
    assert marcador.read_text(encoding="utf-8").splitlines() == ["ci --no-audit --no-fund"]
    assert (deps / rex.CARIMBO_REL).read_text(encoding="utf-8") == LOCK
    assert list(deps.parent.glob("*.tmp.*")) == []


def test_script_preparar_deps_pc_nao_publica_cache_quando_npm_falha(tmp_path):
    home, ws, marcador, env = _pc_real(tmp_path, npm_falha=True)
    deps = _deps_do_home(home)

    preparo = rex.script_preparar_deps_pc(_deps_sh(), shlex.quote(str(ws)), LOCK)
    proc = _rodar(preparo, env)

    assert proc.returncode != 0
    assert marcador.read_text(encoding="utf-8").splitlines() == ["ci --no-audit --no-fund"]
    # sem carimbo e sem diretorio publicado: a proxima tentativa tenta de novo
    assert not deps.exists()
    assert list(deps.parent.glob("*.tmp.*")) == []


# --- fronteira E0: props de kit conhecido antes de qualquer sonda ---------

def _kit(work: Path, nome: str, props: dict) -> None:
    pasta = work / "public" / nome
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "props.json").write_text(json.dumps(props), encoding="utf-8")


def _cenas_com_marcas(pares, duracao: float) -> dict:
    cenas, palavras = [], []
    for i, (tipo, texto) in enumerate(pares):
        ini = duracao * i / len(pares)
        fim = duracao * (i + 1) / len(pares)
        cenas.append({"tipo": tipo, "inicio_s": round(ini, 3),
                      "fim_s": round(fim, 3)})
        nomes = texto.split()
        for j, nome in enumerate(nomes):
            palavras.append({
                "palavra": nome,
                "inicio_s": round(ini + (fim - ini) * j / len(nomes), 3),
                "fim_s": round(ini + (fim - ini) * (j + 1) / len(nomes) - 0.05, 3),
            })
    return {"cenas": cenas, "palavras": palavras}


def _props_ficha(duracao: float, *, ultima: str | None = None,
                 pergunta: str = "Would you have survived?") -> dict:
    props = _cenas_com_marcas([
        ("abertura", "Fire coils around your boots. Would you survive this?"),
        ("ficha", "It is the Fire Snake of the cane fields."),
        ("sinais", "It hunts by heat. Blue footprints glow."),
        ("regra", "Leave both boots behind. Never step off the cold stones."),
        ("pergunta", ultima or "At the gate you jump. Would you have survived?"),
    ], duracao)
    props.update({"titulo": "The Fire Snake",
                  "regra": "Never step off the cold stones.",
                  "pergunta": pergunta})
    return props


def _props_atlas(duracao: float, *, abertura: str) -> dict:
    props = _cenas_com_marcas([
        ("abertura", abertura),
        ("sinal", "A whistle spins in the dust."),
        ("lenda", "You hear your brother calling from the porch."),
        ("lenda", "He calls back and nothing comes out."),
        ("lenda", "His voice begs you closer."),
        ("ordem", "Throw the rope. DO NOT ANSWER WITH YOUR NAME."),
        ("fecho", "The rope tightens."),
    ], duracao)
    props.update({"duracao_s": duracao, "pais": "Brazil",
                  "sinal": "a whistle in the dust",
                  "ordem": "DO NOT ANSWER WITH YOUR NAME"})
    return props


def test_executar_render_recusa_kit_invalido_antes_de_sondar_ou_apagar(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    _kit(work, "ficha", _props_ficha(138.2))  # replica T3B: fora de 55-75s
    saida = tmp_path / "raw.mp4"
    saida.write_bytes(b"antigo")
    sondas: list[str] = []

    def sonda(*_a, **_k):
        sondas.append("sonda")
        return False

    with pytest.raises(ValueError, match="props antes do render"):
        rex.executar_render(work, saida, pc_ligado_fn=sonda, instabox_fn=sonda)

    assert sondas == []
    assert saida.read_bytes() == b"antigo"


def test_executar_render_kit_valido_segue_para_o_executor(tmp_path, monkeypatch):
    work = tmp_path / "ws"
    work.mkdir()
    _kit(work, "ficha", _props_ficha(65.0))
    saida = tmp_path / "raw.mp4"

    def local(work_dir, saida_, _timeout):
        saida_.write_bytes(b"mp4")
        return 2

    monkeypatch.setitem(rex._EXECUTORES, "local", local)
    meta = rex.executar_render(
        work, saida, env={}, pc_ligado_fn=lambda: False,
        instabox_fn=lambda: False)
    assert meta["render_executor"] == "local"
    assert saida.read_bytes() == b"mp4"


def test_executar_render_recusa_t3c_e_t4c_replicas_antes_de_sondar(tmp_path):
    # T3C: duracao na faixa, pergunta do cartao fora da ultima cena.
    work = tmp_path / "ws-t3c"
    work.mkdir()
    _kit(work, "ficha", _props_ficha(
        61.5, ultima="Tie one tight knot. THE ROPE TIGHTENS.",
        pergunta="Would you untie the knot?"))
    sondas: list[str] = []

    def sonda(*_a, **_k):
        sondas.append("sonda")
        return False

    with pytest.raises(ValueError, match="ultima cena"):
        rex.executar_render(work, tmp_path / "raw.mp4",
                            pc_ligado_fn=sonda, instabox_fn=sonda)
    # T4C: ordem so na fala de ordem, nunca na abertura.
    work = tmp_path / "ws-t4c"
    work.mkdir()
    _kit(work, "atlas", _props_atlas(
        71.6, abertura="Fire coils around your boots. Would you survive this?"))
    with pytest.raises(ValueError, match="abertura"):
        rex.executar_render(work, tmp_path / "raw.mp4",
                            pc_ligado_fn=sonda, instabox_fn=sonda)
    assert sondas == []


def test_executar_render_props_explicitas_ausentes_recusa(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    saida = tmp_path / "raw.mp4"
    saida.write_bytes(b"antigo")
    sondas: list[str] = []

    def sonda(*_a, **_k):
        sondas.append("sonda")
        return False

    with pytest.raises(ValueError, match="props explicitas ausentes"):
        rex.executar_render(work, saida, props="public/ficha/props.json",
                            pc_ligado_fn=sonda, instabox_fn=sonda)
    assert sondas == []
    assert saida.read_bytes() == b"antigo"


def test_executar_render_sem_kit_conhecido_mantem_caminho_t1(tmp_path, monkeypatch):
    work = tmp_path / "ws"
    work.mkdir()
    saida = tmp_path / "raw.mp4"

    def local(work_dir, saida_, _timeout):
        saida_.write_bytes(b"mp4")
        return 2

    monkeypatch.setitem(rex._EXECUTORES, "local", local)
    meta = rex.executar_render(
        work, saida, env={}, pc_ligado_fn=lambda: False,
        instabox_fn=lambda: False)
    assert meta["render_executor"] == "local"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
