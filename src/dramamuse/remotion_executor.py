"""Escolha de quem roda o passo pesado `npx remotion render`.

Ordem, no mesmo espirito do seletor da CI (`.github/workflows/offline.yml`):

1. PC `omarchy-marcos` quando ligado (porta 8765 responde), mesmo em uso;
2. Instabox efemera, opcional: so entra com `DRAMAMUSE_REMOTION_INSTABOX=1`
   explicito (desde 10/12/2026 o padrao e desligado, para reservar a unica
   sandbox gratis a outros projetos); `DRAMAMUSE_REMOTION_EXECUTOR=instabox`
   continua forcando-a manualmente;
3. a propria VPS, com `nice -n 15`.

No PC o passo pesado roda dentro de `systemd-run --user` na slice
`agentes-render.slice` (filha de `agentes.slice`, com teto de memoria) e com
`nice -n 15`: o render nao pode travar o desktop do dono. Sem `systemd-run
--user` o PC falha e a fila segue para o proximo executor.

A chamada ao MiniMax-M4, o `tsc`, a preparacao de assets e o mix final ficam
sempre na VPS. So o passo pesado (`npx remotion render`) sai: os `remotion
still` da revisao visual continuam na VPS. A VPS e o PC mantem as dependencias
em cache por sha256 do `package-lock.json` (no PC em
`~/.cache/dramamuse-remotion/deps/<lock_sha256>`, vinculado por symlink ao
workspace efemero de cada tentativa); a sandbox do Instabox e efemera.
O render recebe um ambiente filtrado na VPS e nos executores remotos.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable, Mapping

from .utils import redigir

EXECUTORES = ("pc", "instabox", "local")
PC_HOST = ("100.90.133.1", 8765)
PC_USUARIO_HOST = "marcos@100.90.133.1"
PC_CHAVE = "/root/.ssh/id_ed25519_omarchy"
# `~` e expandido pelo rsync; no shell remoto o caminho vai como "$HOME/...".
PC_WORKSPACE = "~/.cache/dramamuse-remotion"
PC_WORKSPACE_SH = '"$HOME/.cache/dramamuse-remotion"'
PC_DEPS_DIR_SH = f"{PC_WORKSPACE_SH}/deps"
PC_BROWSER_ENV = "DRAMAMUSE_REMOTION_PC_BROWSER"
PC_BROWSER_PROBE = (
    "command -v chromium || command -v google-chrome-stable || "
    "command -v chromium-browser || true"
)
# Chrome Headless Shell que o proprio Remotion baixa. No PC (Node 26) a
# extracao interna do Remotion quebra e deixa so ABOUT/LICENSE; o zip bom e a
# extracao manual (unzip) colocam o binario aqui. O render com ele e ~3x mais
# rapido que com o chromium do sistema (90 frames: 9 s contra 26 s).
HEADLESS = "headless"
PC_HEADLESS_CACHE_REL = "node_modules/.remotion/chrome-headless-shell"
PC_HEADLESS_ZIP_REL = f"{PC_HEADLESS_CACHE_REL}/chrome-headless-shell-linux64.zip"
PC_HEADLESS_DIR_REL = f"{PC_HEADLESS_CACHE_REL}/linux64"
PC_HEADLESS_BIN_REL = (
    f"{PC_HEADLESS_DIR_REL}/chrome-headless-shell-linux64/chrome-headless-shell"
)
PC_BROWSER_ENSURE = "npx --no-install remotion browser ensure"
# Trabalho pesado no PC (render, `remotion browser ensure`, `npm ci`) roda num
# scope proprio da slice de usuario `agentes-render.slice`, filha de
# `agentes.slice` (que tem teto de memoria no PC), e com prioridade baixa: o
# desktop do dono nao pode travar. Sem `systemd-run --user` o render no PC
# falha e o executor segue para o proximo da lista (instabox so se ligado, senao local).
SLICE_RENDER = "agentes-render.slice"
SYSTEMD_RUN_PC = (
    f"systemd-run --user --scope --quiet --collect --no-ask-password --slice={SLICE_RENDER}"
)
PROBE_SLICE_PC = f"{SYSTEMD_RUN_PC} true"
NICE_PC = "nice -n 15"
# Teto de concorrencia do render no PC, mesmo com muitos nucleos.
PC_CONCORRENCIA_MAX = 4
INSTABOX_WORKSPACE = "dramamuse-remotion"
TIMEOUT_SSH_S = 900
TIMEOUT_NPM_S = 600
KIT_LOCK = Path(__file__).resolve().parent / "remotion_kit/package-lock.json"

# O carimbo mora dentro de node_modules e some junto das dependências.
CARIMBO_REL = "node_modules/.dramamuse-lock.sha256"
REMOTION_BIN_REL = "node_modules/.bin/remotion"
LINHAS_DE_ERRO = 40
WORKSPACE_RENDER = ("package.json", "package-lock.json", "tsconfig.json", "src", "public")
AMBIENTE_RENDER = (
    "PATH", "HOME", "LANG", "LC_*", "TMPDIR",
    "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
    "NODE_ENV", "NODE_OPTIONS", "NODE_PATH", "NODE_EXTRA_CA_CERTS",
    "npm_config_cache", "npm_config_offline", "npm_config_prefer_offline",
    "npm_config_prefer_online",
    "DRAMAMUSE_REMOTION_DIR", "DRAMAMUSE_REMOTION_EXECUTOR",
    "DRAMAMUSE_REMOTION_INSTABOX", "DRAMAMUSE_REMOTION_TIMEOUT_S",
    "DRAMAMUSE_REMOTION_PC_BROWSER", "DRAMAMUSE_REMOTION_CRF",
    "DRAMAMUSE_REMOTION_CONCURRENCY",
)


# --- seletor ---------------------------------------------------------------

def pc_ligado(
    host: str | None = None, porta: int | None = None, timeout: float = 3.0,
) -> bool:
    """O PC esta ligado se a porta responde, igual ao `pc_ligado` do seletor da CI.

    Qualquer resposta serve (inclusive `ocupado` ou vazia); so recusa/timeout
    contam como PC fora. `PC_HOST` e lido agora, entao os testes podem troca-lo.
    """
    host = PC_HOST[0] if host is None else host
    porta = PC_HOST[1] if porta is None else porta
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            return True
    except OSError:
        return False


def instabox_disponivel() -> bool:
    return shutil.which("instabox") is not None


def instabox_habilitado(env: Mapping[str, str] | None = None) -> bool:
    """So liga a sandbox com `DRAMAMUSE_REMOTION_INSTABOX=1` explicito.

    Desde 10/12/2026 o padrao e desligado: a unica sandbox gratis do Instabox
    fica reservada a outros projetos. O `DRAMAMUSE_REMOTION_EXECUTOR=instabox`
    continua forcando-a para uso manual.
    """
    env = os.environ if env is None else env
    return str(env.get("DRAMAMUSE_REMOTION_INSTABOX") or "").strip() == "1"


def escolher_executores(
    pc_ligado: bool,
    instabox_disponivel: bool,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Lista de executores em ordem de tentativa (o local sempre e o ultimo).

    `DRAMAMUSE_REMOTION_EXECUTOR` (`auto`/`pc`/`instabox`/`local`) forca um so;
    o Instabox so entra na lista automatica com `DRAMAMUSE_REMOTION_INSTABOX=1`
    explicito (padrao desligado desde 10/12/2026).
    """
    env = os.environ if env is None else env
    forcado = str(env.get("DRAMAMUSE_REMOTION_EXECUTOR") or "auto").strip().lower()
    if forcado in EXECUTORES:
        return [forcado]
    lista: list[str] = []
    if pc_ligado:
        lista.append("pc")
    if instabox_disponivel and instabox_habilitado(env):
        lista.append("instabox")
    lista.append("local")
    return lista


def timeout_render_s(env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    try:
        return max(60, int(env.get("DRAMAMUSE_REMOTION_TIMEOUT_S", "1800")))
    except (TypeError, ValueError):
        return 1800


def ambiente_render(env: Mapping[str, str] | None = None) -> dict[str, str]:
    origem = os.environ if env is None else env
    return {k: v for k, v in origem.items()
            if any(fnmatchcase(k, permitido) for permitido in AMBIENTE_RENDER)}


def _script_isolado(comando: str) -> str:
    """Reconstrói o ambiente a partir da lista permitida no próprio host."""
    permitidos = "|".join(AMBIENTE_RENDER)
    filtro = (
        'vars=(); for nome in $(compgen -e); do '
        f'case "$nome" in {permitidos}) vars+=("$nome=${{!nome}}");; esac; done; '
        'exec /usr/bin/env -i "${vars[@]}" /bin/bash -c "$1"'
    )
    return f"BASH_ENV= /bin/bash -c {shlex.quote(filtro)} -- {shlex.quote(comando)}"


# --- auxiliares de processo ------------------------------------------------

def _como_texto(valor: Any) -> str:
    if isinstance(valor, bytes):
        return valor.decode("utf-8", "replace")
    return str(valor)


def _ultimas_linhas(*textos: Any, limite: int = LINHAS_DE_ERRO) -> str:
    """Junta stdout+stderr e devolve as ultimas ~`limite` linhas."""
    linhas: list[str] = []
    for texto in textos:
        if not texto:
            continue
        linhas.extend(_como_texto(texto).rstrip().splitlines())
    if not linhas:
        return ""
    if len(linhas) > limite:
        omitidas = len(linhas) - limite
        return f"[... {omitidas} linhas omitidas]\n" + "\n".join(linhas[-limite:])
    return "\n".join(linhas)


def _comando_para_log(cmd: Any) -> str:
    if cmd is None:
        return ""
    if isinstance(cmd, (list, tuple)):
        return shlex.join([str(a) for a in cmd])
    return str(cmd)


def _mensagem_falha(o_que: str, cmd: Any, codigo: int, *saidas: Any) -> str:
    """Erro de comando com o codigo, o comando (sem segredos) e a saida."""
    comando = _comando_para_log(cmd)
    msg = f"{o_que} falhou ({codigo})"
    if comando:
        msg += f": {comando}"
    saida = _ultimas_linhas(*(redigir(_como_texto(s)) for s in saidas if s))
    if saida:
        msg += "\n" + saida
    return redigir(msg)


def rodar_comando(
    cmd: list[str],
    *,
    timeout: int,
    o_que: str,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Captura e redige a saída antes de devolvê-la ao chamador."""
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, env=dict(env) if env is not None else ambiente_render(),
            check=False, capture_output=True, text=True, errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        msg = _mensagem_falha(o_que, exc.cmd or cmd, -1, exc.stdout, exc.stderr)
        raise RuntimeError(f"{msg}\n[excedeu {timeout}s]") from None
    except OSError as exc:
        raise RuntimeError(
            redigir(f"{o_que} nao pode ser executado ({_comando_para_log(cmd)}): {exc}")
        ) from None
    proc.stdout = redigir(proc.stdout)
    proc.stderr = redigir(proc.stderr)
    if check and proc.returncode != 0:
        raise RuntimeError(
            _mensagem_falha(o_que, cmd, proc.returncode, proc.stdout, proc.stderr)
        )
    return proc


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _sha256_package_lock() -> str:
    return _sha256(KIT_LOCK)


# --- carimbo do lock (helper unico dos tres executores) ----------------------

def caminho_carimbo(work_dir: Path) -> Path:
    return Path(work_dir) / CARIMBO_REL


def kit_instalado(work_dir: Path, lock: str) -> bool:
    """Carimbo confere E existe `node_modules/.bin/remotion` (workspace local)."""
    raiz = Path(work_dir)
    carimbo = caminho_carimbo(raiz)
    if not (raiz / REMOTION_BIN_REL).is_file() or not carimbo.is_file():
        return False
    try:
        return carimbo.read_text(encoding="utf-8").strip() == lock
    except OSError:
        return False


def gravar_carimbo(work_dir: Path, lock: str) -> None:
    carimbo = caminho_carimbo(work_dir)
    carimbo.parent.mkdir(parents=True, exist_ok=True)
    carimbo.write_text(lock, encoding="utf-8")


def script_carimbo_remoto(raiz: str) -> str:
    """Shell: so imprime o carimbo quando o binario do remotion existe."""
    return (
        f"if [ -x {raiz}/{REMOTION_BIN_REL} ]; then "
        f"cat {raiz}/{CARIMBO_REL} 2>/dev/null; fi"
    )


def script_instalar(raiz: str, lock: str) -> str:
    """Shell: `npm ci` e grava o carimbo dentro de node_modules (so se deu certo)."""
    return (
        f"cd {raiz} && npm ci --no-audit --no-fund && "
        f"mkdir -p node_modules && printf '%s' {shlex.quote(lock)} > {CARIMBO_REL}"
    )


def comando_em_slice(comando: str) -> str:
    """Shell: roda `comando` num scope da slice dos agentes, com `nice`."""
    return f"{SYSTEMD_RUN_PC} {NICE_PC} /bin/bash -c {shlex.quote(comando)}"


def script_instalar_pc(raiz: str, lock: str) -> str:
    """Shell: como `script_instalar`, mas o `npm ci` do PC roda na slice."""
    return (
        f"cd {raiz} && {comando_em_slice('npm ci --no-audit --no-fund')} && "
        f"mkdir -p node_modules && printf '%s' {shlex.quote(lock)} > {CARIMBO_REL}"
    )


def script_preparar_deps_pc(deps_sh: str, ws_sh: str, lock: str) -> str:
    """Shell: popula o cache persistente de deps do PC com flock e troca atomica."""
    lock_q = shlex.quote(lock)
    checar = script_carimbo_remoto(deps_sh)
    instalar = comando_em_slice("npm ci --no-audit --no-fund")
    return (
        f"mkdir -p {PC_DEPS_DIR_SH} && "
        f"(flock -x 9 && "
        f'if [ "$({checar})" != {lock_q} ]; then '
        f"tmp_dir={deps_sh}.tmp.$$; "
        f'rm -rf -- "$tmp_dir" && mkdir -p "$tmp_dir" && '
        f'cp {ws_sh}/package.json {ws_sh}/package-lock.json "$tmp_dir/" && '
        f'(cd "$tmp_dir" && {instalar} && mkdir -p node_modules && '
        f"printf '%s' {lock_q} > {CARIMBO_REL}); "
        f"rc=$?; "
        f'if [ "$rc" -ne 0 ]; then rm -rf -- "$tmp_dir"; exit "$rc"; fi; '
        f'rm -rf -- {deps_sh} && mv "$tmp_dir" {deps_sh}; '
        f"fi) 9>{deps_sh}.lock"
    )


def _cmd_render(
    concorrencia: int, saida: str, browser_executable: str | None = None,
    entry: str = "src/index.ts", composicao: str = "DramaMuseEpisode",
    props: str | None = None,
) -> list[str]:
    """Comando do render; `entry`/`composicao`/`props` trocam o kit (T2).

    Os padroes sao exatamente o render do T1, entao nenhum chamador antigo
    muda de comportamento.
    """
    crf = os.getenv("DRAMAMUSE_REMOTION_CRF", "23").strip() or "23"
    cmd = [
        "npx", "--no-install", "remotion", "render",
        entry, composicao, saida,
        f"--concurrency={concorrencia}", "--log=error",
        "--codec=h264", "--pixel-format=yuv420p", f"--crf={crf}",
    ]
    if composicao == "PilotoRecortes":
        cmd.extend(["--max-rate=3900k", "--buffer-size=5000k"])
    if props:
        cmd.append(f"--props={props}")
    # So o PC precisa disto: quando o Chrome Headless Shell do Remotion nao
    # esta utilizavel, o Chromium do sistema (ou `DRAMAMUSE_REMOTION_PC_BROWSER`)
    # entra como fallback.
    if browser_executable:
        cmd.append(f"--browser-executable={browser_executable}")
    return cmd


def _exigir_arquivo(caminho: Path) -> None:
    if not caminho.is_file() or not caminho.stat().st_size:
        raise RuntimeError(f"render Remotion nao devolveu {caminho.name}")


# --- PC ligado -------------------------------------------------------------

def _ssh_pc() -> list[str]:
    return [
        "ssh", "-a", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
        "-o", "IdentitiesOnly=yes", "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3", "-i", PC_CHAVE,
    ]


def _ambiente_ssh(env: Mapping[str, str] | None = None) -> dict[str, str]:
    origem = os.environ if env is None else env
    resultado = ambiente_render(origem)
    if "SSH_AUTH_SOCK" in origem:
        resultado["SSH_AUTH_SOCK"] = origem["SSH_AUTH_SOCK"]
    return resultado


def _pc(
    comando: str, env: dict[str, str], *, timeout: int, o_que: str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return rodar_comando(
        [*_ssh_pc(), PC_USUARIO_HOST, _script_isolado(comando)],
        timeout=timeout, env=env, o_que=o_que, check=check,
    )


def script_navegador_pc(raiz: str) -> str:
    """Shell unico do PC: imprime `headless` ou o navegador do sistema.

    1. binario do Chrome Headless Shell ja no lugar -> `headless`, sem flag;
    2. senao, `remotion browser ensure` (falha ignorada, na slice dos agentes)
       e, se o zip existir e o binario nao, extrai com `unzip -oq`
       (`bsdtar -xf` como alternativa) e garante `chmod +x`;
    3. so se ainda nao houver binario, o navegador do sistema (`command -v`).
    """
    binario = f"{raiz}/{PC_HEADLESS_BIN_REL}"
    zip_ = f"{raiz}/{PC_HEADLESS_ZIP_REL}"
    destino = f"{raiz}/{PC_HEADLESS_DIR_REL}"
    ensure = comando_em_slice(f"cd {raiz} && {PC_BROWSER_ENSURE}")
    return "; ".join((
        f"if [ -x {binario} ]; then echo {HEADLESS}; exit 0; fi",
        f"({ensure}) >/dev/null 2>&1 || true",
        f"if [ ! -x {binario} ] && [ -f {zip_} ]; then mkdir -p {destino}; "
        f"if command -v unzip >/dev/null 2>&1; then "
        f"unzip -oq {zip_} -d {destino} >/dev/null 2>&1 || true; "
        f"elif command -v bsdtar >/dev/null 2>&1; then "
        f"bsdtar -xf {zip_} -C {destino} >/dev/null 2>&1 || true; fi; "
        f"[ -f {binario} ] && chmod +x {binario} 2>/dev/null; fi",
        f"if [ -x {binario} ]; then echo {HEADLESS}; exit 0; fi",
        PC_BROWSER_PROBE,
    ))


def navegador_pc(env: Mapping[str, str] | None = None, *, raiz: str = PC_WORKSPACE_SH) -> str:
    """Navegador do PC para o Remotion, num unico round-trip de ssh.

    Devolve `headless` quando o Chrome Headless Shell do Remotion esta
    utilizavel (baixado e/ou extraido do zip), o caminho do navegador do
    sistema quando so ele existe, e `""` quando nao ha nenhum. A env
    `DRAMAMUSE_REMOTION_PC_BROWSER` sobrescreve a descoberta inteira.
    """
    env = os.environ if env is None else env
    forcado = str(env.get(PC_BROWSER_ENV) or "").strip()
    if forcado:
        return forcado
    proc = _pc(
        script_navegador_pc(raiz), _ambiente_ssh(env),
        timeout=TIMEOUT_SSH_S, o_que="descobrir navegador no PC",
    )
    linhas = [linha.strip() for linha in proc.stdout.splitlines() if linha.strip()]
    # O script imprime `headless` ou `command -v` (sempre caminho absoluto).
    if linhas and linhas[0] == HEADLESS:
        return HEADLESS
    if linhas and linhas[0].startswith("/"):
        return linhas[0]
    return ""


def _mp4_no_pc(ws_sh: str, nome: str, env: dict[str, str]) -> bool:
    """Confere no remoto se o mp4 saiu com conteudo antes do rsync."""
    proc = _pc(
        f"cd {ws_sh} && test -s out/{shlex.quote(nome)}",
        env, timeout=TIMEOUT_SSH_S, o_que="checar o mp4 no PC", check=False,
    )
    return proc.returncode == 0


def render_pc(
    work_dir: Path, saida: Path, timeout_s: int, *,
    entry: str = "src/index.ts", composicao: str = "DramaMuseEpisode",
    props: str | None = None,
) -> int:
    """Renderiza no PC ligado e devolve o mp4; retorna a concorrencia usada."""
    env = _ambiente_ssh()
    tentativa = uuid.uuid4().hex
    ws, ws_sh = f"{PC_WORKSPACE}/{tentativa}", f"{PC_WORKSPACE_SH}/{tentativa}"
    try:
        return _render_pc(work_dir, saida, timeout_s, env, ws, ws_sh,
                          entry=entry, composicao=composicao, props=props)
    finally:
        try:
            _pc(f"rm -rf -- {ws_sh}", env, timeout=30, o_que="limpar workspace do PC")
        except RuntimeError as exc:
            print(f"Aviso: limpeza do workspace do PC falhou ({exc})", flush=True)


def _exigir_slice_pc(env: dict[str, str]) -> None:
    """Testa `systemd-run --user` no PC; sem isso o render poderia travar o desktop."""
    proc = _pc(
        PROBE_SLICE_PC, env, timeout=30,
        o_que="testar systemd-run --user no PC", check=False,
    )
    if proc.returncode == 0:
        return
    msg = (
        "systemd-run --user nao funciona no PC "
        f"({PROBE_SLICE_PC} falhou ({proc.returncode})): sem a slice "
        f"{SLICE_RENDER} o render poderia travar o desktop"
    )
    saida = _ultimas_linhas(proc.stdout, proc.stderr)
    if saida:
        msg += "\n" + saida
    raise RuntimeError(redigir(msg))


def _render_pc(
    work_dir: Path, saida: Path, timeout_s: int, env: dict[str, str], ws: str, ws_sh: str,
    *, entry: str = "src/index.ts", composicao: str = "DramaMuseEpisode",
    props: str | None = None,
) -> int:
    _exigir_slice_pc(env)
    rsync = ["rsync", "-a", "-e", shlex.join(_ssh_pc())]
    _pc(f"mkdir -p {ws_sh}", env, timeout=TIMEOUT_SSH_S,
        o_que="criar workspace no PC")
    rodar_comando(
        [*rsync, "--relative", "--exclude", ".*",
         *(f"{work_dir}/./{entrada}" for entrada in WORKSPACE_RENDER),
         f"{PC_USUARIO_HOST}:{ws}/"],
        timeout=TIMEOUT_SSH_S, env=env, o_que="rsync do workspace para o PC",
    )
    nproc = _pc("nproc", env, timeout=TIMEOUT_SSH_S, o_que="ler nproc do PC").stdout.strip()
    conc = min(PC_CONCORRENCIA_MAX, max(2, int(nproc or 2) // 2))

    lock = _sha256_package_lock()
    deps_sh = f"{PC_DEPS_DIR_SH}/{shlex.quote(lock)}"
    carimbo = _pc(
        script_carimbo_remoto(deps_sh),
        env, timeout=TIMEOUT_SSH_S, o_que="ler carimbo do lock no PC",
    ).stdout.strip()
    if carimbo != lock:
        _pc(script_preparar_deps_pc(deps_sh, ws_sh, lock), env,
            timeout=TIMEOUT_NPM_S, o_que="npm ci no PC")
    _pc(
        f"ln -sfn {deps_sh}/node_modules {ws_sh}/node_modules",
        env, timeout=TIMEOUT_SSH_S, o_que="vincular node_modules no PC",
    )

    # Saida relativa: o comando ja roda com `cd` no workspace remoto;
    # navegador fica no cache persistente `deps_sh/node_modules/.remotion`.
    browser = navegador_pc(env, raiz=deps_sh)
    # `headless` = binario proprio do Remotion ja utilizavel: sem flag.
    if browser == HEADLESS:
        browser = ""
    cmd = shlex.join(_cmd_render(
        conc, f"out/{saida.name}", browser or None,
        entry=entry, composicao=composicao, props=props))
    dentro = f"cd {ws_sh} && mkdir -p out && timeout -k 10s {timeout_s}s {cmd}"
    render = _pc(
        comando_em_slice(dentro), env,
        timeout=timeout_s + 15, o_que="render Remotion no PC",
    )
    remoto_mp4 = f"{ws}/out/{saida.name}"
    if not _mp4_no_pc(ws_sh, saida.name, env):
        saida_render = _ultimas_linhas(render.stdout, render.stderr)
        msg = f"render no PC terminou sem gerar o mp4 ({remoto_mp4})"
        if saida_render:
            msg += "\n" + saida_render
        raise RuntimeError(redigir(msg))
    rodar_comando(
        [*rsync, f"{PC_USUARIO_HOST}:{remoto_mp4}", str(saida)],
        timeout=TIMEOUT_SSH_S, env=env, o_que="rsync do mp4 do PC",
    )
    _exigir_arquivo(saida)
    return conc


# --- Instabox efemera ------------------------------------------------------

def _ib(
    nome: str, comando: str, env: dict[str, str], *, timeout: int, o_que: str,
) -> subprocess.CompletedProcess[str]:
    # `--timeout` do exec e limitado a 600 s; o render usa `_ib_render`.
    limite = min(timeout, 600)
    return rodar_comando(
        ["instabox", "exec", nome, "--timeout", str(limite), "--", _script_isolado(comando)],
        timeout=limite + 60, env=env, o_que=o_que,
    )


def _ib_render(
    nome: str, comando: str, env: dict[str, str], *, timeout_s: int,
) -> None:
    """Render na sandbox: `exec` trava em 600s, entao roda como job e espera.

    `instabox exec --timeout` e limitado a 600 s; `exec --background` nao tem
    limite e `jobs wait` acompanha o job ate o fim (ou ate `timeout_s`).
    Falha traz o codigo, o comando e as ultimas linhas do log do job.
    """
    saida = rodar_comando(
        ["instabox", "exec", "--background", nome, "--json", "--", _script_isolado(comando)],
        timeout=120, env=env, o_que="iniciar render na sandbox",
    ).stdout
    try:
        job = str(json.loads(saida).get("jobId") or "")
    except (TypeError, ValueError):
        job = saida.strip().split()[0] if saida.strip() else ""
    if not job:
        raise RuntimeError(redigir(
            f"instabox exec --background nao devolveu jobId: {comando}\n"
            f"{_ultimas_linhas(saida)}"
        ))
    espera = rodar_comando(
        ["instabox", "jobs", "wait", nome, job, "--timeout", f"{timeout_s}s"],
        timeout=timeout_s + 120, env=env, o_que="render Remotion na sandbox",
        check=False,
    )
    if espera.returncode == 0:
        return
    log = _log_do_job(nome, job, env)
    detalhe = _ultimas_linhas(espera.stdout, espera.stderr)
    msg = f"render Remotion na sandbox falhou ({espera.returncode}): {comando}"
    for trecho in (detalhe, log):
        if trecho and trecho not in msg:
            msg += "\n" + trecho
    raise RuntimeError(redigir(msg))


def _log_do_job(nome: str, job: str, env: dict[str, str]) -> str:
    """Le a saida propria do job em segundo plano; nunca mascara o erro original."""
    try:
        proc = rodar_comando(
            ["instabox", "jobs", "logs", nome, job], timeout=TIMEOUT_SSH_S,
            env=env, o_que="ler log do job na sandbox", check=False,
        )
    except RuntimeError:
        return ""
    return _ultimas_linhas(proc.stdout, proc.stderr)


def _criar_sandbox(nome: str, env: dict[str, str]) -> None:
    # Sem --auto-suspend: no plano free o valor 0 e recusado e o padrao de 30m
    # nunca chega (o render usa CPU); a sandbox sai no finally de qualquer jeito.
    base = ["instabox", "create", "--name", nome, "--no-wait"]
    try:
        rodar_comando([*base, "--vcpus", "8", "--mem-mib", "16384"], timeout=60, env=env,
               o_que="criacao da sandbox Instabox")
    except RuntimeError:
        rodar_comando(base, timeout=60, env=env, o_que="criacao da sandbox Instabox")
    rodar_comando(["instabox", "wait", nome], timeout=900, env=env,
           o_que="aguardar a sandbox Instabox")


GARANTIR_FERRAMENTAS = (
    "for t in node npm ffmpeg; do command -v \"$t\" >/dev/null || echo \"$t\"; done"
)


def render_instabox(
    work_dir: Path, saida: Path, timeout_s: int, *,
    entry: str = "src/index.ts", composicao: str = "DramaMuseEpisode",
    props: str | None = None,
) -> int:
    """Renderiza numa sandbox efemera; a sandbox e apagada mesmo com erro."""
    env = ambiente_render()
    for nome_var in ("INSTABOX_API_KEY", "INSTABOX_API_URL", "INSTABOX_SERVER"):
        if nome_var in os.environ:
            env[nome_var] = os.environ[nome_var]
    nome = f"dramamuse-render-{uuid.uuid4().hex}"
    try:
        _criar_sandbox(nome, env)
        with tempfile.TemporaryDirectory(prefix="dramamuse-instabox-") as tmp:
            stage = Path(tmp) / "ws"
            stage.mkdir()
            for entrada in WORKSPACE_RENDER:
                fonte = work_dir / entrada
                if fonte.is_dir():
                    shutil.copytree(fonte, stage / entrada, ignore=shutil.ignore_patterns(".*"))
                else:
                    shutil.copy2(fonte, stage / entrada)
            rodar_comando(["instabox", "push", nome, str(stage), INSTABOX_WORKSPACE],
                   timeout=TIMEOUT_SSH_S, env=env, o_que="envio do workspace ao Instabox")

        faltando = _ib(nome, GARANTIR_FERRAMENTAS, env, timeout=TIMEOUT_SSH_S,
                       o_que="checar node/npm/ffmpeg na sandbox").stdout.strip()
        if faltando:
            _ib(
                nome,
                "(sudo apt-get update -y && sudo apt-get install -y ffmpeg npm) || "
                "(curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && "
                "sudo apt-get install -y nodejs ffmpeg)",
                env, timeout=TIMEOUT_NPM_S, o_que="instalar node/npm/ffmpeg na sandbox",
            )

        nproc = _ib(nome, "nproc", env, timeout=TIMEOUT_SSH_S,
                    o_que="ler nproc da sandbox").stdout.strip()
        conc = max(2, int(nproc or 2) // 2)

        raiz = shlex.quote(INSTABOX_WORKSPACE)
        lock = _sha256_package_lock()
        carimbo = _ib(nome, script_carimbo_remoto(raiz), env,
                      timeout=TIMEOUT_SSH_S, o_que="ler carimbo do lock na sandbox").stdout.strip()
        if carimbo != lock:
            _ib(nome, script_instalar(raiz, lock), env,
                timeout=TIMEOUT_NPM_S, o_que="npm ci na sandbox")

        cmd = " ".join(shlex.quote(a) for a in _cmd_render(
            conc, f"out/{saida.name}",
            entry=entry, composicao=composicao, props=props))
        _ib_render(nome, f"cd {raiz} && mkdir -p out && {cmd}",
                   env, timeout_s=timeout_s)
        rodar_comando(["instabox", "pull", nome, f"{INSTABOX_WORKSPACE}/out/{saida.name}",
                str(saida)], timeout=TIMEOUT_SSH_S, env=env,
               o_que="trazer o mp4 da sandbox")
        _exigir_arquivo(saida)
        return conc
    finally:
        apagar = ["instabox", "rm", nome, "--yes"]
        try:
            rodar_comando(apagar, timeout=120, env=env, o_que="remocao da sandbox Instabox")
        except RuntimeError:
            try:
                rodar_comando([*apagar, "--no-wait"], timeout=30, env=env,
                       o_que="solicitar remocao da sandbox Instabox")
            except RuntimeError as exc:
                print(f"Aviso: sandbox Instabox {nome} nao removida ({exc})", flush=True)


# --- VPS local -------------------------------------------------------------

def render_local(
    work_dir: Path, saida: Path, timeout_s: int, *,
    entry: str = "src/index.ts", composicao: str = "DramaMuseEpisode",
    props: str | None = None, preparar_deps: bool = False,
) -> int:
    """Renderiza na VPS com prioridade baixa (o caminho de antes).

    `preparar_deps` (T2) instala o `node_modules` no workspace quando o
    carimbo do lock nao confere. O T1 ja prepara o workspace antes e deixa o
    padrao `False`, entao o caminho do T1 nao muda.
    """
    if preparar_deps:
        lock = _sha256_package_lock()
        if not kit_instalado(work_dir, lock):
            rodar_comando(
                ["npm", "ci", "--no-audit", "--no-fund"], cwd=str(work_dir),
                timeout=TIMEOUT_NPM_S, o_que="npm ci no workspace do render",
            )
            gravar_carimbo(work_dir, lock)
    bruto = os.getenv("DRAMAMUSE_REMOTION_CONCURRENCY", "2").strip() or "2"
    try:
        conc = max(1, int(bruto))
    except ValueError:
        conc = 2
    saida = saida.resolve()
    cmd = _cmd_render(conc, str(saida), entry=entry, composicao=composicao, props=props)
    if shutil.which("nice"):
        cmd = ["nice", "-n", "15", *cmd]
    cmd = ["timeout", "-k", "10s", f"{timeout_s}s", *cmd]
    rodar_comando(cmd, cwd=str(work_dir), timeout=timeout_s + 15,
           o_que="render Remotion local")
    _exigir_arquivo(saida)
    return conc


# --- orquestracao ----------------------------------------------------------

KITS_PROPS_CONHECIDOS = ("ficha", "atlas", "piloto")


def _validar_kits_conhecidos(work_dir: Path, props_explicito: str | None = None) -> None:
    """Fronteira E0: props de kit conhecido valido antes de sonda/render.

    So os caminhos reais `public/{ficha,atlas,piloto}/props.json` que
    existirem; o template vai explicito pela pasta (em `piloto`, a validacao
    pura discrimina roleta de T2). Ausencia de kit mantem o caminho T1,
    exceto quando o `props` explicito requisita um caminho conhecido e o
    arquivo falta: ai recusa antes de sondar.
    """
    base = Path(work_dir)
    if props_explicito:
        alvo = Path(props_explicito)
        relativo: Path | None = alvo
        if alvo.is_absolute():
            try:
                relativo = alvo.relative_to(base.resolve())
            except ValueError:
                relativo = None
        if (relativo is not None
                and tuple(relativo.parts) in {
                    ("public", nome, "props.json")
                    for nome in KITS_PROPS_CONHECIDOS}
                and not (base / relativo).is_file()):
            raise ValueError(
                f"props antes do render: props explicitas ausentes: {relativo}")
    caminhos = [(nome, base / "public" / nome / "props.json")
                for nome in KITS_PROPS_CONHECIDOS]
    presentes = [(nome, caminho) for nome, caminho in caminhos if caminho.is_file()]
    if not presentes:
        return
    from .templates.props_validacao import validar_props_antes_do_render

    for nome, caminho in presentes:
        try:
            props = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"props antes do render: {caminho} invalido: {exc}") from None
        faixa = None
        if nome in ("ficha", "atlas"):
            from .templates import ilustrado
            piloto = ilustrado.PILOTOS[nome]
            faixa = (float(piloto.MIN_DURACAO_S), float(piloto.MAX_DURACAO_S))
        validar_props_antes_do_render(
            props, template=nome, faixa_s=faixa,
            raiz_public=base / "public")


_EXECUTORES: dict[str, Callable[[Path, Path, int], int]] = {
    "pc": render_pc,
    "instabox": render_instabox,
    "local": render_local,
}


def executar_render(
    work_dir: Path,
    saida: Path,
    *,
    timeout_s: int | None = None,
    env: Mapping[str, str] | None = None,
    pc_ligado_fn: Callable[[], bool] | None = None,
    instabox_fn: Callable[[], bool] | None = None,
    entry: str = "src/index.ts",
    composicao: str = "DramaMuseEpisode",
    props: str | None = None,
    preparar_deps: bool = False,
) -> dict[str, Any]:
    """Tenta os executores em ordem; falha remota cai no proximo, local por ultimo.

    `entry`/`composicao`/`props`/`preparar_deps` servem ao kit do T2
    (`src/piloto/index.ts`, `PilotoRecortes`); os padroes sao o T1 e nao mudam
    o render do dossie. Devolve `render_executor`, `render_duracao_s` e
    `render_concurrency`.
    """
    _validar_kits_conhecidos(Path(work_dir), props)
    env = os.environ if env is None else env
    limite = timeout_s if timeout_s is not None else timeout_render_s(env)
    ligado = (pc_ligado_fn or pc_ligado)()
    tem_instabox = (instabox_fn or instabox_disponivel)()
    lista = escolher_executores(ligado, tem_instabox, env)

    erros: list[str] = []
    for i, nome in enumerate(lista):
        t0 = time.monotonic()
        try:
            saida.unlink(missing_ok=True)
            # Kwargs só quando fogem do T1: fakes/monkeypatches antigos com a
            # assinatura de três argumentos seguem funcionando.
            extra: dict[str, Any] = {}
            if entry != "src/index.ts":
                extra["entry"] = entry
            if composicao != "DramaMuseEpisode":
                extra["composicao"] = composicao
            if props is not None:
                extra["props"] = props
            if nome == "local" and preparar_deps:
                extra["preparar_deps"] = True
            conc = _EXECUTORES[nome](work_dir, saida, limite, **extra)
        except Exception as exc:  # noqa: BLE001 - qualquer falha passa a vez
            motivo = redigir(str(exc))
            erros.append(f"{nome}: {motivo}")
            proximo = lista[i + 1] if i + 1 < len(lista) else "nenhum"
            print(f"Aviso: render Remotion no executor {nome} falhou ({motivo}); "
                  f"proximo={proximo}", flush=True)
            continue
        return {
            "render_executor": nome,
            "render_duracao_s": round(time.monotonic() - t0, 2),
            "render_concurrency": conc,
        }
    raise RuntimeError("render Remotion falhou em todos os executores: " + "; ".join(erros))
