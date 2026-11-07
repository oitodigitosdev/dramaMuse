#!/usr/bin/env python3
"""Lane local do job EN. O app executado e o pin da VPS, nao este arquivo.

Estado, rootfs, venv, temporada e env ficam em ~/.local/share/dramamuse-lane.
Segredos so entram pelo arquivo privado montado em dados/.env. Nenhum valor
vai para argv, recibo ou stdout.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

SCHEMA = 1
PIN_SHA = "30fe25109013dc48e6c0f645b54da29f0049ff03"
WRAPPER_SHA256 = "89f10e74ff9dc41a02d30731bb836c3a7dc3edc0d6d7a4881b04a42f399e5ac7"
FIXTURE_WRAPPER = (
    Path(__file__).resolve().parents[1]
    / "tests" / "fixtures" / "lane-local" / f"{WRAPPER_SHA256}.sh"
)
LOCK_NOME = "lane.lock"
ADOCACAO_POLICY = "adocao-voz-v1"
ADOCACAO_SCHEMA = 1
ADOCAO_SCHEMA = 1
ADOCAO_POLICY = "adocao-voz-v1"
PERFIL_LANE = "en_folclore"
TOLERANCIA_MP3_S = 0.08
TOLERANCIA_WAV_S = 0.02
CHAVES_TTS = frozenset({
    "audio", "marcas", "sentencas", "durs", "ritmo", "duracao_base",
    "provedor_tts", "sinteses_tts",
})
NOMES_AUDIO = ("narracao.mp3",) + tuple(f"fala-{i:02d}.wav" for i in range(1, 9))
_NOME_ENV = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PIN_PACOTE = "dramamuse_lane_pin"
PYTHON_EXATO = "3.13.13"
FFMPEG_PREFIXO = "6.1.1"
UV_ESPERADO = "0.13.7"
EPISODIO_DA_PROVA = "s01e21"
PTH_CONTEUDO = "/projetos/dramaMuse-prod/src\n"
PASTA_SFX_CANON = "/projetos/dramaMuse-prod/assets/sfx"
APP_CANON = "/projetos/dramaMuse-prod"
DADOS_CANON = "/projetos/dramaMuse-dados"
TEMPORADA_CANON = (
    "/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01"
)
WRAPPER_CANON = "/root/hermes-work/dramamuse-job-2030-en.sh"
HOME_CANON = "/root"
AUTH_CANON = "/root/.commandcode/auth.json"

NOMES_PERMITIDOS = frozenset({
    "RUNWARE_API_KEY",
    "RUNWARE_MODEL",
    "RUNWARE_FALLBACK_MODEL",
    "RUNWARE_BASE",
    "GEMINI_API_KEY",
    "TYPESAFE_API_KEY",
    "TYPESAFE_BASE",
    "TYPESAFE_MODELO",
    "TYPESAFE_MODELO_VISUAL",
    "OPENCODE_GO_API_KEY",
    "COMMANDCODE_API_KEY",
    "COMMAND_CODE_API_KEY",
    "XAI_API_KEY",
    "MINIMAX_API_KEY",
    "MINIMAX_BASE",
    "MINIMAX_BASE_URL",
    "MINIMAX_MODEL",
    "MINIMAX_IMAGE_MODEL",
    "PIXABAY_API_KEY",
    "DRAMAMUSE_LLM_EFFORT",
    "DRAMAMUSE_LLM_MAX_TOKENS",
    "DRAMAMUSE_LLM_BASE",
    "DRAMAMUSE_LLM_MODEL",
    "DRAMAMUSE_VOZES_PERSONAGEM",
    "DRAMAMUSE_RENDER_TIMEOUT_S",
    "DRAMAMUSE_TESSERACT",
    "DRAMAMUSE_GATE_CAPA_MODELO",
})
NOMES_OBRIGATORIOS = ("RUNWARE_API_KEY", "GEMINI_API_KEY", "TYPESAFE_API_KEY")
NOMES_ROTEIRO = frozenset({
    "OPENCODE_GO_API_KEY",
    "COMMANDCODE_API_KEY",
    "COMMAND_CODE_API_KEY",
    "XAI_API_KEY",
})
PREFIXOS_PROIBIDOS = (
    "BUFFER_", "CLOUDINARY_", "SLACK_", "TELEGRAM_", "META_",
    "AWS_", "S3_", "DRAMAMUSE_S3_",
)
EXATOS_PROIBIDOS = frozenset({
    "META", "CLOUDINARY_URL", "DRAMAMUSE_HOST", "DRAMAMUSE_SLACK_WEBHOOK",
    "DRAMAMUSE_AVISO", "DRAMAMUSE_AVISAR", "DRAMAMUSE_AVISO_CANAL",
    "DRAMAMUSE_AUTO_AGENDAR", "DRAMAMUSE_AUTO_AGENDAR_HORA",
    "DRAMAMUSE_AUTO_PROXIMO", "DRAMAMUSE_SEM_TRAVA_JUIZES",
    "DRAMAMUSE_EN_DRY",
})
SETENV_FIXO = (
    ("PATH", "/projetos/dramaMuse-prod/.venv/bin:/usr/bin:/bin"),
    ("HOME", HOME_CANON),
    ("PYTHONDONTWRITEBYTECODE", "1"),
    ("PYTHONNOUSERSITE", "1"),
    ("DRAMAMUSE_AUTO_AGENDAR", "0"),
    ("DRAMAMUSE_AVISO", "0"),
    ("DRAMAMUSE_AUTO_PROXIMO", "0"),
    ("DRAMAMUSE_PERFIL", "en_folclore"),
    ("DRAMAMUSE_MAX_REQUESTS", "100"),
    ("DRAMAMUSE_DADOS", DADOS_CANON),
    ("DRAMAMUSE_TEMPORADA", TEMPORADA_CANON),
    ("RV_CEREBRO", TEMPORADA_CANON),
    ("LANG", "C.UTF-8"),
    ("LC_ALL", "C.UTF-8"),
)
CANONICOS = {
    "app": APP_CANON,
    "dados": DADOS_CANON,
    "temporada": TEMPORADA_CANON,
    "wrapper": WRAPPER_CANON,
    "home": HOME_CANON,
    "lock": "/tmp/dramamuse.lock",
    "sfx": PASTA_SFX_CANON,
}
ENV_TEMPLATE = """\
# Lane local. Um nome por linha. Valores so neste arquivo, modo 0600.
# A ferramenta nao imprime valores e nao aceita nome fora da allowlist.
# Obrigatorios para um job real:
# RUNWARE_API_KEY=
# GEMINI_API_KEY=
# TYPESAFE_API_KEY=
# Roteiro, um destes (ou o auth.json ja presente no PC, montado so como arquivo):
# COMMANDCODE_API_KEY=
# COMMAND_CODE_API_KEY=
# OPENCODE_GO_API_KEY=
# XAI_API_KEY=
"""
COMANDO_VENV = [
    "sh", "-c",
    "uv venv --python " + PYTHON_EXATO + " " + APP_CANON + "/.venv && "
    "uv sync --frozen --no-install-project",
]
DOCTOR_PY = """\
import os
import shutil
import subprocess
import sys

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.path.insert(0, "/projetos/dramaMuse-prod/src")
from dramamuse.utils import carregar_dotenv
carregar_dotenv("/projetos/dramaMuse-dados/.env")
from dramamuse.llm import tem_chave_roteiro
from dramamuse.render import PASTA_SFX

print("PASTA_SFX=" + str(PASTA_SFX))
print("PYTHON=" + sys.version.split()[0])
print("TEM_CHAVE_ROTEIRO=" + ("1" if tem_chave_roteiro() else "0"))
print("CURL=" + ("1" if shutil.which("curl") else "0"))
print("GIT=" + ("1" if shutil.which("git") else "0"))
print("FFMPEG=" + (shutil.which("ffmpeg") or ""))
proc = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True)
linha = (proc.stdout or "").splitlines()
partes = linha[0].split() if linha else []
print("FFMPEG_VERSAO=" + (partes[2] if len(partes) >= 3 else ""))
"""
_STATUS = re.compile(r"^Status:\s*(\S+)", re.IGNORECASE)
_LINHA_SEGREDO = re.compile(
    r"(API_KEY|SECRET|TOKEN|PASSWORD|apiKey)\s*[=:]\s*\S+", re.IGNORECASE
)


class Fase(str, Enum):
    VAZIO = "vazio"
    ROOTFS = "rootfs"
    PYTHON = "python"
    PIN = "pin"
    VENV = "venv"
    PRONTO = "pronto"


class Acao(str, Enum):
    ADOTAR_ROOTFS = "adotar_rootfs"
    INSTALAR_PYTHON = "instalar_python"
    EXPORTAR_PIN = "exportar_pin"
    CRIAR_VENV = "criar_venv"
    COPIAR_TEMPORADA = "copiar_temporada"
    COPIAR_WRAPPER = "copiar_wrapper"
    GRAVAR_ENV = "gravar_env"
    GRAVAR_MASCARA = "gravar_mascara"
    CRIAR_HOME = "criar_home"
    CRIAR_DADOS = "criar_dados"


class ErroLane(Exception):
    def __init__(self, linha: str, codigo: int = 1) -> None:
        self.linha = linha
        self.codigo = codigo
        super().__init__(linha)


@dataclass(frozen=True)
class Config:
    raiz: Path
    repo: Path
    bin_destino: Path
    uv: Path
    wrapper_fonte: Path
    rootfs_fonte: Path
    temporada_fonte: Path
    auth: Path
    pin_sha: str
    origem_voz: Path | None = None

    @property
    def rootfs(self) -> Path:
        return self.raiz / "rootfs"

    @property
    def pin(self) -> Path:
        return self.raiz / "pin"

    @property
    def venv(self) -> Path:
        return self.raiz / "venv"

    @property
    def dados(self) -> Path:
        return self.raiz / "dados"

    @property
    def temporada(self) -> Path:
        return self.raiz / "temporada"

    @property
    def home(self) -> Path:
        return self.raiz / "home"

    @property
    def env_file(self) -> Path:
        return self.raiz / "env"

    @property
    def mascara(self) -> Path:
        return self.raiz / "mascara-env"

    @property
    def wrapper(self) -> Path:
        return self.raiz / "wrapper.sh"

    @property
    def doctor_py(self) -> Path:
        return self.raiz / "doctor.py"

    @property
    def nao_exec(self) -> Path:
        return self.raiz / "nao-executavel"

    @property
    def provas(self) -> Path:
        return self.raiz / "provas"

    @property
    def manifesto_path(self) -> Path:
        return self.raiz / "manifesto.json"

    @property
    def recibo_path(self) -> Path:
        return self.raiz / "ultimo-recibo.json"


@dataclass(frozen=True)
class Disco:
    rootfs_ok: bool = False
    python_ok: bool = False
    pin_ok: bool = False
    venv_ok: bool = False
    temporada_ok: bool = False
    wrapper_ok: bool = False
    env_ok: bool = False
    mascara_ok: bool = False
    home_ok: bool = False
    dados_ok: bool = False
    ffmpeg_version: str = ""
    uv_version: str = ""
    uv_lock_sha256: str = ""
    season_sha256: str = ""
    initial_episode: str = ""


@dataclass(frozen=True)
class LeituraEnv:
    presentes: tuple[str, ...]
    vazios: tuple[str, ...]
    proibidos: tuple[str, ...]
    desconhecidos: tuple[str, ...]
    invalidos: tuple[str, ...]


@dataclass(frozen=True)
class Manifesto:
    fase: Fase
    code_sha: str
    wrapper_sha256: str
    uv_lock_sha256: str
    python_version: str
    ffmpeg_version: str
    uv_version: str
    season_sha256: str
    initial_episode: str
    configured_environment_names: tuple[str, ...]
    auth_montado: bool
    raiz: str


@dataclass(frozen=True)
class Recibo:
    rc: int
    modo: str
    video: str | None
    short_sha256: str | None
    verificacao: str | None
    agendar_desligado: bool
    linhas: tuple[str, ...]
    nomes_ausentes: tuple[str, ...]
    nomes_proibidos: tuple[str, ...]
    real: bool
    estado: str
    voz_reaproveitada: bool = False
    geracao_integral_nova: bool | None = None
    adocao_id: str | None = None


def sha256_arquivo(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_arvore(pasta: Path) -> str:
    digest = hashlib.sha256()
    for caminho in sorted(pasta.rglob("*")):
        if ".git" in caminho.parts or caminho.name == ".season-sha":
            continue
        if not caminho.is_file() or caminho.is_symlink():
            continue
        relativo = caminho.relative_to(pasta).as_posix()
        digest.update(f"file {relativo}\0".encode())
        digest.update(caminho.read_bytes())
    return digest.hexdigest()


def filtrar_texto(texto: str) -> str:
    linhas = []
    for linha in (texto or "").splitlines():
        if _LINHA_SEGREDO.search(linha):
            linhas.append("[linha omitida]")
        else:
            linhas.append(linha)
    return "\n".join(linhas[-80:])


def classificar_nome(nome: str) -> str:
    if nome in EXATOS_PROIBIDOS or nome.startswith(PREFIXOS_PROIBIDOS):
        return "proibido"
    if nome in NOMES_PERMITIDOS:
        return "permitido"
    return "desconhecido"


def ler_env(path: Path) -> LeituraEnv:
    """Mesma linha que utils.carregar_dotenv aceita. O resto recusa.

    carregar_dotenv faz setdefault na primeira atribuicao e nao tira `export`.
    Nome duplicado, `export` e nome fora do identificador divergem do runtime.
    """
    presentes: list[str] = []
    vazios: list[str] = []
    proibidos: list[str] = []
    desconhecidos: list[str] = []
    invalidos: list[str] = []
    if not path.is_file():
        return LeituraEnv((), (), (), (), ())
    texto = path.read_text(encoding="utf-8", errors="replace")
    vistos: set[str] = set()
    for bruta in texto.splitlines():
        linha = bruta.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        nome, valor = linha.split("=", 1)
        nome = nome.strip()
        if not _NOME_ENV.fullmatch(nome) or nome in vistos:
            invalidos.append(nome or linha.split("=", 1)[0].strip() or "=")
            continue
        vistos.add(nome)
        classe = classificar_nome(nome)
        if classe == "proibido":
            proibidos.append(nome)
            continue
        if classe == "desconhecido":
            desconhecidos.append(nome)
            continue
        if valor.strip().strip("'\"") == "":
            vazios.append(nome)
        else:
            presentes.append(nome)
    return LeituraEnv(
        tuple(presentes), tuple(vazios), tuple(proibidos),
        tuple(desconhecidos), tuple(invalidos),
    )


def nomes_ausentes(leitura: LeituraEnv, tem_chave: bool) -> tuple[str, ...]:
    ausentes = [nome for nome in NOMES_OBRIGATORIOS if nome not in leitura.presentes]
    if not (set(leitura.presentes) & NOMES_ROTEIRO) and not tem_chave:
        ausentes.append("ROTEIRO")
    return tuple(ausentes)


def episodio_proximo(pasta: Path) -> str | None:
    if not pasta.is_dir():
        return None
    achados = []
    for arquivo in sorted(pasta.glob("s01e*.md")):
        for linha in arquivo.read_text(encoding="utf-8", errors="replace").splitlines():
            casou = _STATUS.match(linha.strip())
            if not casou:
                continue
            if casou.group(1).lower() == "proximo":
                achados.append(arquivo.stem.lower())
            break
    if len(achados) != 1:
        return None
    return achados[0]


def _sem_bytecode(funcao):
    anterior = os.environ.get("PYTHONDONTWRITEBYTECODE")
    anterior_bytecode = sys.dont_write_bytecode
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    try:
        return funcao()
    finally:
        sys.dont_write_bytecode = anterior_bytecode
        if anterior is None:
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
        else:
            os.environ["PYTHONDONTWRITEBYTECODE"] = anterior


def carregar_congelados(pin: Path):
    caminho = pin / "src" / "dramamuse" / "congelados.py"
    if not caminho.is_file():
        raise ErroLane("PIN_SEM_CONGELADOS", 1)
    spec = importlib.util.spec_from_file_location(
        "dramamuse_pin_congelados", caminho
    )
    if spec is None or spec.loader is None:
        raise ErroLane("PIN_SEM_CONGELADOS", 1)

    def carregar():
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    return _sem_bytecode(carregar)


def carregar_pin_modulo(pin: Path, nome: str):
    base = pin / "src" / "dramamuse"
    pacote = _PIN_PACOTE + "_" + hashlib.sha256(str(pin.resolve()).encode()).hexdigest()[:12]
    init = base / "__init__.py"
    if not init.is_file() or not (base / f"{nome}.py").is_file():
        raise ErroLane("PIN_SEM_MODULO", 1)

    def carregar():
        if pacote not in sys.modules:
            spec_pacote = importlib.util.spec_from_file_location(
                pacote, init, submodule_search_locations=[str(base)],
            )
            if spec_pacote is None or spec_pacote.loader is None:
                raise ErroLane("PIN_SEM_MODULO", 1)
            modulo_pacote = importlib.util.module_from_spec(spec_pacote)
            modulo_pacote.__path__ = [str(base)]
            sys.modules[pacote] = modulo_pacote
            try:
                spec_pacote.loader.exec_module(modulo_pacote)
            except BaseException:
                sys.modules.pop(pacote, None)
                raise
        qualificado = f"{pacote}.{nome}"
        if qualificado in sys.modules:
            return sys.modules[qualificado]
        spec = importlib.util.spec_from_file_location(
            qualificado, base / f"{nome}.py",
        )
        if spec is None or spec.loader is None:
            raise ErroLane("PIN_SEM_MODULO", 1)
        modulo = importlib.util.module_from_spec(spec)
        modulo.__package__ = pacote
        sys.modules[qualificado] = modulo
        try:
            spec.loader.exec_module(modulo)
        except BaseException:
            sys.modules.pop(qualificado, None)
            raise
        return modulo

    return _sem_bytecode(carregar)


def _blob_git(dados: bytes) -> str:
    prefixo = f"blob {len(dados)}\0".encode()
    return hashlib.sha1(prefixo + dados).hexdigest()


def _arvore_git(repo: Path, sha: str) -> dict[str, tuple[str, str]] | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "-z", sha],
        capture_output=True, check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return None
    arvore: dict[str, tuple[str, str]] = {}
    for item in proc.stdout.split(b"\0"):
        if not item:
            continue
        meta, caminho = item.split(b"\t", 1)
        partes = meta.decode().split()
        if len(partes) != 3 or partes[1] != "blob":
            return None
        arvore[caminho.decode()] = (partes[0], partes[2])
    return arvore or None


def pin_integro(cfg: Config) -> bool:
    return _pin_integro(cfg)


def _extra_conhecido(relativo: str, arvore: dict[str, tuple[str, str]]) -> bool:
    if relativo == ".pin-sha":
        return True
    if relativo == ".env" and relativo not in arvore:
        return True
    return relativo == ".venv" or relativo.startswith(".venv/")


def _pin_integro(cfg: Config) -> bool:
    arvore = _arvore_git(cfg.repo, cfg.pin_sha)
    if arvore is None or not cfg.pin.is_dir():
        return False
    vistos: set[str] = set()
    for caminho in cfg.pin.rglob("*"):
        if caminho.is_dir() and not caminho.is_symlink():
            continue
        relativo = caminho.relative_to(cfg.pin).as_posix()
        if _extra_conhecido(relativo, arvore):
            if caminho.is_symlink():
                return False
            if relativo == ".venv" or relativo.startswith(".venv/"):
                if not caminho.is_dir() and not (cfg.pin / ".venv").is_dir():
                    return False
            elif not caminho.is_file():
                return False
            continue
        esperado = arvore.get(relativo)
        if esperado is None:
            return False
        modo, blob = esperado
        if caminho.is_symlink():
            if modo != "120000":
                return False
            if _blob_git(os.readlink(caminho).encode()) != blob:
                return False
        elif not caminho.is_file():
            return False
        else:
            executavel = bool(caminho.stat().st_mode & stat.S_IXUSR)
            if modo == "100755" and not executavel:
                return False
            if modo == "100644" and executavel:
                return False
            if modo not in ("100644", "100755"):
                return False
            if _blob_git(caminho.read_bytes()) != blob:
                return False
        vistos.add(relativo)
    return vistos == set(arvore)


def wrapper_padrao() -> Path:
    vivo = Path("/tmp/dramamuse-local-lane-design/wrapper-vivo.sh")
    if vivo.is_file():
        return vivo
    return FIXTURE_WRAPPER


def _sob_lock(cfg: Config, corpo: Callable[[], int]) -> int:
    # O flock do wrapper vive em /tmp do tmpfs do bwrap. Dois runs no mesmo
    # host nao se veem. O lock da raiz fica no host e nao e o da VPS.
    cfg.raiz.mkdir(parents=True, exist_ok=True)
    fd = os.open(cfg.raiz / LOCK_NOME, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise ErroLane("LOCK_OCUPADO", 1) from None
    try:
        return corpo()
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def congelado_no_pin(pin: Path, episodio: str) -> bool:
    return bool(carregar_congelados(pin).eh_congelado(episodio))


def plano_de(disco: Disco) -> tuple[Acao, ...]:
    acoes = []
    if not disco.rootfs_ok:
        acoes.append(Acao.ADOTAR_ROOTFS)
    if not disco.python_ok:
        acoes.append(Acao.INSTALAR_PYTHON)
    if not disco.pin_ok:
        acoes.append(Acao.EXPORTAR_PIN)
    if not disco.venv_ok:
        acoes.append(Acao.CRIAR_VENV)
    if not disco.temporada_ok:
        acoes.append(Acao.COPIAR_TEMPORADA)
    if not disco.wrapper_ok:
        acoes.append(Acao.COPIAR_WRAPPER)
    if not disco.env_ok:
        acoes.append(Acao.GRAVAR_ENV)
    if not disco.mascara_ok:
        acoes.append(Acao.GRAVAR_MASCARA)
    if not disco.home_ok:
        acoes.append(Acao.CRIAR_HOME)
    if not disco.dados_ok:
        acoes.append(Acao.CRIAR_DADOS)
    return tuple(acoes)


def fase_de(disco: Disco) -> Fase:
    if not disco.rootfs_ok:
        return Fase.VAZIO
    if not disco.python_ok:
        return Fase.ROOTFS
    if not disco.pin_ok:
        return Fase.PYTHON
    if not disco.venv_ok:
        return Fase.PIN
    if not (
        disco.temporada_ok and disco.wrapper_ok and disco.env_ok
        and disco.mascara_ok and disco.home_ok and disco.dados_ok
    ):
        return Fase.VENV
    return Fase.PRONTO


def prefixo_ns() -> list[str]:
    return ["unshare", "--user", "--map-auto", "--map-root-user", "--mount", "--"]


def _pares(argv: list[str], flag: str) -> list[tuple[str, ...]]:
    pares = []
    indice = 0
    while indice < len(argv):
        if argv[indice] == flag:
            pares.append(tuple(argv[indice:indice + 3]))
            indice += 3
            continue
        indice += 1
    return pares


def pares_bind(argv: list[str]) -> list[tuple[str, str, str]]:
    saida = []
    for flag in ("--ro-bind", "--bind", "--ro-bind-try"):
        for bruto in _pares(argv, flag):
            if len(bruto) == 3:
                saida.append((bruto[0], bruto[1], bruto[2]))
    return saida


def pares_setenv(argv: list[str]) -> list[tuple[str, str]]:
    saida = []
    for bruto in _pares(argv, "--setenv"):
        if len(bruto) == 3:
            saida.append((bruto[1], bruto[2]))
    return saida


def argv_sandbox(
    cfg: Config,
    comando: list[str],
    *,
    dry: bool = False,
) -> list[str]:
    argv = prefixo_ns() + [
        "bwrap",
        "--die-with-parent",
        "--ro-bind", str(cfg.rootfs), "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--ro-bind", str(cfg.pin), APP_CANON,
        "--ro-bind", str(cfg.venv), APP_CANON + "/.venv",
        "--bind", str(cfg.dados), DADOS_CANON,
        "--ro-bind", str(cfg.pin / "musica"), DADOS_CANON + "/musica",
        "--ro-bind", str(cfg.env_file), DADOS_CANON + "/.env",
        "--ro-bind", str(cfg.mascara), APP_CANON + "/.env",
        "--bind", str(cfg.home), HOME_CANON,
        "--ro-bind", str(cfg.temporada), TEMPORADA_CANON,
        "--ro-bind", str(cfg.wrapper), WRAPPER_CANON,
        "--tmpfs", "/tmp",
        "--chdir", DADOS_CANON,
        "--clearenv",
    ]
    if cfg.auth.is_file():
        argv += ["--ro-bind", str(cfg.auth), AUTH_CANON]
    for destino in ("/usr/bin/curl", "/usr/bin/git", "/bin/curl", "/bin/git"):
        argv += ["--ro-bind-try", str(cfg.nao_exec), destino]
    for chave, valor in SETENV_FIXO:
        argv += ["--setenv", chave, valor]
    if dry:
        argv += ["--setenv", "DRAMAMUSE_EN_DRY", "1"]
    argv += ["--", *comando]
    return argv


def argv_bootstrap(cfg: Config, comando: list[str], *, pin_ro: bool) -> list[str]:
    argv = prefixo_ns() + [
        "bwrap",
        "--die-with-parent",
        "--bind", str(cfg.rootfs), "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf",
        "--ro-bind", str(cfg.uv), "/usr/bin/uv",
        "--tmpfs", "/tmp",
        "--clearenv",
        "--setenv", "PATH", "/usr/bin:/bin",
        "--setenv", "HOME", "/root",
        "--setenv", "UV_PYTHON_INSTALL_DIR", "/opt/python",
        "--setenv", "UV_CACHE_DIR", "/tmp/uv-cache",
        "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "LC_ALL", "C.UTF-8",
    ]
    if pin_ro:
        argv += [
            "--ro-bind", str(cfg.pin), APP_CANON,
            "--bind", str(cfg.venv), APP_CANON + "/.venv",
            "--chdir", APP_CANON,
            "--setenv", "UV_PROJECT_ENVIRONMENT", APP_CANON + "/.venv",
        ]
    argv += ["--", *comando]
    return argv


def campo(texto: str, nome: str) -> str | None:
    prefixo = nome + "="
    for linha in (texto or "").splitlines():
        if linha.startswith(prefixo):
            return linha[len(prefixo):].strip()
    return None


def indice_mp4(dados: Path) -> dict[str, str]:
    indice = {}
    raiz = dados / "out"
    if not raiz.is_dir():
        return indice
    for caminho in raiz.rglob("short.mp4"):
        if caminho.is_file():
            indice[caminho.relative_to(dados).as_posix()] = sha256_arquivo(caminho)
    return indice


def publicacoes(dados: Path) -> tuple[str, ...]:
    raiz = dados / "out"
    if not raiz.is_dir():
        return ()
    nomes = ("publicacao.json", "publicacao-tentativa.json")
    achados = [
        caminho.relative_to(dados).as_posix()
        for caminho in raiz.rglob("*")
        if caminho.name in nomes and caminho.is_file()
    ]
    return tuple(sorted(achados))


def linhas_relevantes(texto: str) -> tuple[str, ...]:
    prefixos = (
        "SELECIONADO ", "AGENDARIA ", "JA_GERADO ", "AUTO_PROXIMO_DRY ",
        "PULADO ", "PUBLICACAO_", "PASTA_SFX=", "PYTHON=",
        "TEM_CHAVE_ROTEIRO=", "CURL=", "GIT=", "FFMPEG", "PENDENTE ",
        "RECUSO_", "ESTRUTURA_", "AGENDAR_DESLIGADO", "DRY_SEM_GASTO",
        "GATE_OK", "JOB_REAL ", "RUN_NAO_COMECOU", "CREDENCIAIS_AUSENTES",
    )
    linhas = []
    for linha in (texto or "").splitlines():
        miolo = linha.split(" ", 1)[-1] if linha[:1].isdigit() else linha
        if linha.startswith(prefixos) or miolo.startswith(prefixos):
            linhas.append(miolo if miolo.startswith(prefixos) else linha)
    return tuple(linhas)


def fechar_doctor(
    saida_estrutura: str,
    saida_job: str,
    rc_job: int,
    leitura: LeituraEnv,
    mp4_antes: dict[str, str],
    mp4_depois: dict[str, str],
    pubs_depois: tuple[str, ...],
    episodio: str,
) -> Recibo:
    linhas = []
    if campo(saida_estrutura, "PASTA_SFX") != PASTA_SFX_CANON:
        linhas.append("ESTRUTURA_FALHOU PASTA_SFX")
        return _recibo(1, "estrutura", linhas, leitura, ())
    if campo(saida_estrutura, "PYTHON") != PYTHON_EXATO:
        linhas.append("ESTRUTURA_FALHOU PYTHON")
        return _recibo(1, "estrutura", linhas, leitura, ())
    versao_ffmpeg = campo(saida_estrutura, "FFMPEG_VERSAO") or ""
    if not versao_ffmpeg.startswith(FFMPEG_PREFIXO):
        linhas.append("ESTRUTURA_FALHOU FFMPEG")
        return _recibo(1, "estrutura", linhas, leitura, ())
    if campo(saida_estrutura, "CURL") != "0" or campo(saida_estrutura, "GIT") != "0":
        linhas.append("ESTRUTURA_FALHOU PATH")
        return _recibo(1, "estrutura", linhas, leitura, ())
    if mp4_antes != mp4_depois:
        linhas.append("GASTO_INDEVIDO short.mp4")
        return _recibo(1, "gasto", linhas, leitura, ())
    if pubs_depois:
        linhas.append("PUBLICACAO_PRESENTE " + pubs_depois[0])
        return _recibo(1, "gasto", linhas, leitura, ())
    if rc_job != 0:
        linhas.append("ESTRUTURA_FALHOU JOB")
        return _recibo(1, "estrutura", linhas, leitura, ())
    texto = saida_job or ""
    selecionou = f"SELECIONADO {episodio} " in texto
    agendaria = f"AGENDARIA {episodio} " in texto
    ja_gerado = f"JA_GERADO {episodio} " in texto
    if not ((selecionou and agendaria) or ja_gerado):
        linhas.append("ESTRUTURA_FALHOU SELETOR")
        return _recibo(1, "estrutura", linhas, leitura, ())
    linhas.append("ESTRUTURA_OK")
    linhas.append("DRY_SEM_GASTO")
    linhas.extend(linhas_relevantes(saida_estrutura))
    linhas.extend(linhas_relevantes(saida_job))
    tem_chave = campo(saida_estrutura, "TEM_CHAVE_ROTEIRO") == "1"
    ausentes = nomes_ausentes(leitura, tem_chave)
    for nome in ausentes:
        linhas.append(f"PENDENTE {nome}")
    if ausentes:
        linhas.append("CREDENCIAIS_AUSENTES")
        linhas.append("JOB_REAL nao")
        return _recibo(2, "dry_pendente", linhas, leitura, ausentes)
    linhas.append("GATE_OK")
    linhas.append("JOB_REAL nao")
    modo = "ja_gerado" if ja_gerado and not selecionou else "gate_ok"
    return _recibo(0, modo, linhas, leitura, ())


def _recibo(
    rc: int,
    modo: str,
    linhas: list[str],
    leitura: LeituraEnv,
    ausentes: tuple[str, ...],
    *,
    video: str | None = None,
    short_sha256: str | None = None,
    verificacao: str | None = None,
    agendar_desligado: bool = False,
    real: bool = False,
    estado: str = "",
) -> Recibo:
    return Recibo(
        rc=rc,
        modo=modo,
        video=video,
        short_sha256=short_sha256,
        verificacao=verificacao,
        agendar_desligado=agendar_desligado,
        linhas=tuple(linhas),
        nomes_ausentes=ausentes,
        nomes_proibidos=leitura.proibidos + leitura.desconhecidos + leitura.invalidos,
        real=real,
        estado=estado or modo,
    )


def executar(argv: list[str], *, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, text=True, capture_output=True, timeout=timeout, check=False,
    )


def _falha_proc(prefixo: str, proc: subprocess.CompletedProcess[str]) -> ErroLane:
    detalhe = filtrar_texto((proc.stderr or "") + "\n" + (proc.stdout or ""))
    return ErroLane(f"{prefixo} rc={proc.returncode} {detalhe}".strip(), 1)


def _python_bin(rootfs: Path) -> Path | None:
    achados = sorted((rootfs / "opt" / "python").glob(
        "cpython-3.13.13-*/bin/python3.13"
    ))
    return achados[0] if achados else None


def _venv_pth(venv: Path) -> Path:
    return venv / "lib" / "python3.13" / "site-packages" / "dramamuse-pin.pth"


def _venv_shim(venv: Path) -> Path:
    return venv / "bin" / "dramamuse"


def venv_integro(pin: Path, venv: Path) -> bool:
    pth = _venv_pth(venv)
    shim = _venv_shim(venv)
    if not pth.is_file() or pth.read_text(encoding="utf-8") != PTH_CONTEUDO:
        return False
    if not shim.is_file() or "dramamuse.cli" not in shim.read_text(encoding="utf-8"):
        return False
    # O alvo do link e /opt/python dentro do rootfs, nao um caminho do host.
    if not (venv / "bin" / "python").is_symlink() and not (venv / "bin" / "python").exists():
        return False
    if any(pin.rglob("*.egg-info")) or any(pin.rglob("*.egg-link")):
        return False
    site = venv / "lib" / "python3.13" / "site-packages" / "dramamuse"
    if site.exists():
        return False
    return True


def ler_disco(cfg: Config) -> Disco:
    ffmpeg = ""
    stamp_root = cfg.rootfs / ".dramamuse-lane-rootfs"
    if stamp_root.is_file():
        ffmpeg = stamp_root.read_text(encoding="utf-8").strip()
    stamp_py = cfg.rootfs / "opt" / "python" / ".dramamuse-lane-python"
    python_ok = (
        stamp_py.is_file()
        and stamp_py.read_text(encoding="utf-8").strip() == PYTHON_EXATO
        and _python_bin(cfg.rootfs) is not None
    )
    pin_ok = pin_integro(cfg)
    uv_lock = ""
    lock = cfg.pin / "uv.lock"
    if lock.is_file():
        uv_lock = sha256_arquivo(lock)
    stamp_uv = cfg.venv / ".dramamuse-lane-uv"
    uv_version = stamp_uv.read_text(encoding="utf-8").strip() if stamp_uv.is_file() else ""
    season = ""
    episodio = ""
    stamp_season = cfg.temporada / ".season-sha"
    if stamp_season.is_file() and cfg.temporada.is_dir():
        calculado = hash_arvore(cfg.temporada)
        if stamp_season.read_text(encoding="utf-8").strip() == calculado:
            season = calculado
            episodio = episodio_proximo(cfg.temporada) or ""
    wrapper_ok = cfg.wrapper.is_file() and sha256_arquivo(cfg.wrapper) == WRAPPER_SHA256
    env_ok = cfg.env_file.is_file() and stat.S_IMODE(cfg.env_file.stat().st_mode) == 0o600
    return Disco(
        rootfs_ok=ffmpeg.startswith(FFMPEG_PREFIXO) and (cfg.rootfs / "usr" / "bin" / "ffmpeg").exists(),
        python_ok=python_ok,
        pin_ok=pin_ok,
        venv_ok=venv_integro(cfg.pin, cfg.venv) and uv_version == UV_ESPERADO,
        temporada_ok=bool(season) and bool(episodio),
        wrapper_ok=wrapper_ok,
        env_ok=env_ok,
        mascara_ok=cfg.mascara.is_file(),
        home_ok=cfg.home.is_dir(),
        dados_ok=(cfg.dados / "out").is_dir(),
        ffmpeg_version=ffmpeg,
        uv_version=uv_version,
        uv_lock_sha256=uv_lock,
        season_sha256=season,
        initial_episode=episodio,
    )


def indice_out(dados: Path) -> dict[str, str]:
    raiz = dados / "out"
    if not raiz.exists():
        return {}
    indice = {}
    for caminho in raiz.rglob("*"):
        if caminho.is_file() and not caminho.is_symlink():
            indice[caminho.relative_to(raiz).as_posix()] = sha256_arquivo(caminho)
    return indice


def preservar_out(antes: dict[str, str], depois: dict[str, str]) -> bool:
    return all(depois.get(chave) == valor for chave, valor in antes.items())


def _modo_privado(path: Path) -> None:
    os.chmod(path, 0o600)


def gravar_env(cfg: Config) -> None:
    if cfg.env_file.exists():
        _modo_privado(cfg.env_file)
        print("ENV_REUSADO")
        return
    cfg.env_file.write_text(ENV_TEMPLATE, encoding="utf-8")
    _modo_privado(cfg.env_file)
    print("ENV_TEMPLATE")


def gravar_mascara(cfg: Config) -> None:
    cfg.mascara.write_text("", encoding="utf-8")
    print("MASCARA_ENV")


def criar_home(cfg: Config) -> None:
    cfg.home.mkdir(parents=True, exist_ok=True)
    print("HOME_PRIVADO")


def criar_dados(cfg: Config) -> None:
    (cfg.dados / "out").mkdir(parents=True, exist_ok=True)
    temas = cfg.dados / "temas-en-nao-usar.txt"
    if not temas.exists():
        temas.write_text("", encoding="utf-8")
    print("DADOS_OK")


def copiar_wrapper(cfg: Config) -> None:
    if not cfg.wrapper_fonte.is_file():
        raise ErroLane(f"WRAPPER_AUSENTE {cfg.wrapper_fonte}", 1)
    digest = sha256_arquivo(cfg.wrapper_fonte)
    if digest != WRAPPER_SHA256:
        raise ErroLane(f"WRAPPER_SHA {digest}", 1)
    cfg.wrapper.write_bytes(cfg.wrapper_fonte.read_bytes())
    cfg.wrapper.chmod(0o755)
    print("WRAPPER_COPIADO")


def copiar_temporada(cfg: Config) -> None:
    if not cfg.temporada_fonte.is_dir():
        raise ErroLane(f"TEMPORADA_AUSENTE {cfg.temporada_fonte}", 1)
    destino = cfg.temporada
    if (destino / ".season-sha").is_file():
        if hash_arvore(destino) == (destino / ".season-sha").read_text(encoding="utf-8").strip():
            print("TEMPORADA_REUSADA")
            return
    if destino.exists():
        shutil.rmtree(destino)

    def ignorar(diretorio: str, nomes: list[str]) -> set[str]:
        base = Path(diretorio)
        return {nome for nome in nomes if nome == ".git" or (base / nome).is_symlink()}

    shutil.copytree(cfg.temporada_fonte, destino, ignore=ignorar, symlinks=False)
    digest = hash_arvore(destino)
    (destino / ".season-sha").write_text(digest + "\n", encoding="utf-8")
    episodio = episodio_proximo(destino)
    print(f"TEMPORADA_COPIADA {episodio or 'SEM_PROXIMO'}")


def exportar_pin(cfg: Config) -> None:
    if pin_integro(cfg):
        print("PIN_REUSADO")
        return
    if cfg.pin.exists():
        print("PIN_REEXPORTA")
        shutil.rmtree(cfg.pin)
    cfg.pin.mkdir(parents=True)
    arquivo = subprocess.run(
        ["git", "-C", str(cfg.repo), "archive", cfg.pin_sha],
        capture_output=True, check=False,
    )
    if arquivo.returncode != 0:
        raise ErroLane("PIN_ARCHIVE_FALHOU", 1)
    extraido = subprocess.run(
        ["tar", "-x", "-C", str(cfg.pin)],
        input=arquivo.stdout, capture_output=True, check=False,
    )
    if extraido.returncode != 0:
        raise ErroLane("PIN_TAR_FALHOU", 1)
    (cfg.pin / ".pin-sha").write_text(cfg.pin_sha + "\n", encoding="utf-8")
    if not pin_integro(cfg):
        raise ErroLane("PIN_REEXPORTA_FALHOU", 1)
    print("PIN_EXPORTADO")


def adotar_rootfs(cfg: Config) -> None:
    if not cfg.rootfs_fonte.is_dir():
        raise ErroLane(
            "ROOTFS_AUSENTE "
            + str(cfg.rootfs_fonte)
            + " copia no namespace ou, se a copia falhar, mova com o mesmo unshare",
            1,
        )
    destino = cfg.rootfs
    stamp = destino / ".dramamuse-lane-rootfs"
    if stamp.is_file() and stamp.read_text(encoding="utf-8").strip().startswith(FFMPEG_PREFIXO):
        print("ROOTFS_REUSADO")
        return
    if destino.exists():
        proc = executar(
            prefixo_ns() + ["rm", "-rf", str(destino)], timeout=600,
        )
        if proc.returncode != 0:
            raise _falha_proc("ROOTFS_LIMPAR", proc)
    destino.parent.mkdir(parents=True, exist_ok=True)
    print("ADOTANDO_ROOTFS")
    proc = executar(
        prefixo_ns() + ["cp", "-a", str(cfg.rootfs_fonte), str(destino)],
        timeout=900,
    )
    if proc.returncode != 0:
        raise _falha_proc("ROOTFS_COPIA", proc)
    versao = _medir_ffmpeg(cfg)
    stamp.write_text(versao + "\n", encoding="utf-8")
    print(f"ROOTFS_ADOTADO {versao}")


def _medir_ffmpeg(cfg: Config) -> str:
    proc = executar(prefixo_ns() + [
        "bwrap", "--die-with-parent",
        "--ro-bind", str(cfg.rootfs), "/",
        "--dev", "/dev", "--proc", "/proc",
        "--clearenv", "--setenv", "PATH", "/usr/bin:/bin",
        "--", "ffmpeg", "-version",
    ], timeout=60)
    if proc.returncode != 0:
        raise _falha_proc("FFMPEG", proc)
    partes = (proc.stdout or "").splitlines()[0].split()
    versao = partes[2] if len(partes) >= 3 else ""
    if not versao.startswith(FFMPEG_PREFIXO):
        raise ErroLane(f"FFMPEG_VERSAO {versao}", 1)
    return versao


def instalar_python(cfg: Config) -> None:
    stamp = cfg.rootfs / "opt" / "python" / ".dramamuse-lane-python"
    if (
        stamp.is_file()
        and stamp.read_text(encoding="utf-8").strip() == PYTHON_EXATO
        and _python_bin(cfg.rootfs) is not None
    ):
        print("PYTHON_REUSADO")
        return
    if not cfg.uv.is_file():
        raise ErroLane(f"UV_AUSENTE {cfg.uv}", 1)
    print("INSTALANDO_PYTHON")
    proc = executar(argv_bootstrap(
        cfg, ["uv", "python", "install", PYTHON_EXATO], pin_ro=False,
    ), timeout=900)
    if proc.returncode != 0:
        raise _falha_proc("PYTHON_INSTALL", proc)
    binario = _python_bin(cfg.rootfs)
    if binario is None:
        raise ErroLane("PYTHON_BIN_AUSENTE", 1)
    relativo = binario.relative_to(cfg.rootfs).as_posix()
    prova = executar(prefixo_ns() + [
        "bwrap", "--die-with-parent",
        "--ro-bind", str(cfg.rootfs), "/",
        "--dev", "/dev", "--proc", "/proc",
        "--clearenv", "--setenv", "PATH", "/usr/bin:/bin",
        "--", "/" + relativo, "--version",
    ], timeout=60)
    if prova.returncode != 0 or PYTHON_EXATO not in (prova.stdout or ""):
        raise _falha_proc("PYTHON_VERSAO", prova)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(PYTHON_EXATO + "\n", encoding="utf-8")
    uv_proc = executar(argv_bootstrap(cfg, ["uv", "--version"], pin_ro=False), timeout=60)
    texto = (uv_proc.stdout or "").strip()
    if uv_proc.returncode != 0 or UV_ESPERADO not in texto:
        raise ErroLane(f"UV_VERSAO {texto}", 1)
    print(f"PYTHON_OK {PYTHON_EXATO} UV {texto}")


def ponto_venv(cfg: Config) -> None:
    # O pin entra só leitura. O bwrap só cobre um caminho que já existe.
    (cfg.pin / ".venv").mkdir(exist_ok=True)
    env_pin = cfg.pin / ".env"
    if not env_pin.exists():
        env_pin.write_text("", encoding="utf-8")


def garantir_montagens(cfg: Config) -> None:
    ponto_venv(cfg)
    (cfg.dados / "musica").mkdir(parents=True, exist_ok=True)
    for relativo in (
        "projetos/dramaMuse-prod",
        "projetos/dramaMuse-dados",
    ):
        (cfg.rootfs / relativo).mkdir(parents=True, exist_ok=True)
    temporada = cfg.home / "hermes-work" / "segundo-cerebro" / "projetos" / "canais" / "arquivo-sombrio" / "s01"
    temporada.mkdir(parents=True, exist_ok=True)
    wrapper = cfg.home / "hermes-work" / "dramamuse-job-2030-en.sh"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    if not wrapper.exists():
        wrapper.write_text("", encoding="utf-8")
    doctor = cfg.rootfs / "opt" / "dramamuse-lane-doctor.py"
    doctor.parent.mkdir(parents=True, exist_ok=True)
    doctor.write_text(DOCTOR_PY, encoding="utf-8")
    auth = cfg.home / ".commandcode" / "auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    if not auth.exists():
        auth.write_text("", encoding="utf-8")
    env_dados = cfg.dados / ".env"
    if not env_dados.exists():
        env_dados.write_text("", encoding="utf-8")


def criar_venv(cfg: Config) -> None:
    if venv_integro(cfg.pin, cfg.venv):
        stamp = cfg.venv / ".dramamuse-lane-uv"
        if not stamp.is_file():
            stamp.write_text(UV_ESPERADO + "\n", encoding="utf-8")
        if stamp.read_text(encoding="utf-8").strip() == UV_ESPERADO:
            print("VENV_REUSADO")
            return
    sentinelas = [
        cfg.pin / "src" / "dramamuse" / "cli.py",
        cfg.pin / "src" / "dramamuse" / "congelados.py",
        cfg.pin / "uv.lock",
    ]
    antes = {caminho.name: sha256_arquivo(caminho) for caminho in sentinelas}
    if cfg.venv.exists():
        shutil.rmtree(cfg.venv)
    cfg.venv.mkdir(parents=True)
    garantir_montagens(cfg)
    print("CRIANDO_VENV")
    proc = executar(argv_bootstrap(cfg, COMANDO_VENV, pin_ro=True), timeout=900)
    if proc.returncode != 0:
        raise _falha_proc("VENV", proc)
    depois = {caminho.name: sha256_arquivo(caminho) for caminho in sentinelas}
    if antes != depois:
        raise ErroLane("PIN_ALTERADO_PELO_VENV", 1)
    if any(cfg.pin.rglob("*.egg-info")):
        raise ErroLane("EGG_INFO_NO_PIN", 1)
    site = _venv_pth(cfg.venv).parent
    site.mkdir(parents=True, exist_ok=True)
    _venv_pth(cfg.venv).write_text(PTH_CONTEUDO, encoding="utf-8")
    shim = _venv_shim(cfg.venv)
    shim.write_text(
        "#!/projetos/dramaMuse-prod/.venv/bin/python\n"
        "import sys\n"
        "from dramamuse.cli import main\n"
        "if __name__ == '__main__':\n"
        "    sys.exit(main())\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    (cfg.venv / ".dramamuse-lane-uv").write_text(UV_ESPERADO + "\n", encoding="utf-8")
    if not venv_integro(cfg.pin, cfg.venv):
        raise ErroLane("VENV_INTEGRO_FALHOU", 1)
    print("VENV_OK")


def repo_padrao(script: Path | None = None) -> Path:
    ambiente = os.environ.get("DRAMAMUSE_LANE_REPO")
    if ambiente:
        return Path(ambiente)
    origem = (script or Path(__file__)).resolve()
    candidato = origem.parents[1]
    if (candidato / "pyproject.toml").is_file() and (candidato / "src" / "dramamuse").is_dir():
        return candidato
    recibo = Path.home() / ".local" / "share" / "dramamuse-lane" / "recibo-versao.json"
    if recibo.is_file():
        dados = json.loads(recibo.read_text(encoding="utf-8"))
        repo = Path(str(dados.get("repo", "")))
        if (repo / "pyproject.toml").is_file():
            return repo
    return candidato


def bin_padrao(raiz: Path) -> Path:
    """Launcher em `~/.local/bin/<nome-da-raiz>`; cada lane tem o seu.

    Sem isso, `preparar --raiz …/dramamuse-lane-validacao-2` sobrescrevia
    `~/.local/bin/dramamuse-lane` (a lane principal) porque o default era fixo.
    """
    return Path.home() / ".local/bin" / raiz.name


def instalar_launcher(cfg: Config, script: Path | None = None) -> None:
    origem = (script or Path(__file__)).resolve()
    copia = cfg.raiz / "bin" / "dramamuse_lane.py"
    copia.parent.mkdir(parents=True, exist_ok=True)
    texto = origem.read_bytes()
    if not copia.exists() or copia.read_bytes() != texto:
        copia.write_bytes(texto)
    copia.chmod(0o755)
    recibo = {
        "schema": SCHEMA,
        "script_sha256": hashlib.sha256(texto).hexdigest(),
        "pin": PIN_SHA,
        "wrapper_sha256": WRAPPER_SHA256,
        "python": PYTHON_EXATO,
        "uv": UV_ESPERADO,
        "repo": str(cfg.repo),
        "origem": str(origem),
    }
    (cfg.raiz / "recibo-versao.json").write_text(
        json.dumps(recibo, indent=2) + "\n", encoding="utf-8"
    )
    cfg.bin_destino.parent.mkdir(parents=True, exist_ok=True)
    # Exporta RAIZ/BIN no launcher: senao o binario aponta para a copia certa
    # mas o script ainda le a raiz padrao (~/.local/share/dramamuse-lane).
    cfg.bin_destino.write_text(
        "#!/bin/sh\n"
        f"export DRAMAMUSE_LANE_RAIZ={shlex.quote(str(cfg.raiz.resolve()))}\n"
        f"export DRAMAMUSE_LANE_BIN={shlex.quote(str(cfg.bin_destino.resolve()))}\n"
        "exec python3 "
        + shlex.quote(str(copia.resolve()))
        + ' "$@"\n',
        encoding="utf-8",
    )
    cfg.bin_destino.chmod(0o755)
    print(f"LAUNCHER {cfg.bin_destino}")


def _manifesto_de(cfg: Config, disco: Disco, leitura: LeituraEnv) -> Manifesto:
    return Manifesto(
        fase=fase_de(disco),
        code_sha=cfg.pin_sha,
        wrapper_sha256=WRAPPER_SHA256,
        uv_lock_sha256=disco.uv_lock_sha256,
        python_version=PYTHON_EXATO if disco.python_ok else "",
        ffmpeg_version=disco.ffmpeg_version,
        uv_version=disco.uv_version,
        season_sha256=disco.season_sha256,
        initial_episode=disco.initial_episode,
        configured_environment_names=tuple(sorted(leitura.presentes)),
        auth_montado=cfg.auth.is_file(),
        raiz=str(cfg.raiz),
    )


def gravar_manifesto(cfg: Config, manifesto: Manifesto) -> None:
    corpo = {
        "schema": SCHEMA,
        "fase": manifesto.fase.value,
        "code_sha": manifesto.code_sha,
        "wrapper_sha256": manifesto.wrapper_sha256,
        "uv_lock_sha256": manifesto.uv_lock_sha256,
        "python_version": manifesto.python_version,
        "ffmpeg_version": manifesto.ffmpeg_version,
        "uv_version": manifesto.uv_version,
        "season_sha256": manifesto.season_sha256,
        "initial_episode": manifesto.initial_episode,
        "configured_environment_names": list(manifesto.configured_environment_names),
        "auth_montado": manifesto.auth_montado,
        "raiz": manifesto.raiz,
        "paths": CANONICOS,
    }
    cfg.manifesto_path.write_text(json.dumps(corpo, indent=2) + "\n", encoding="utf-8")


def ler_manifesto(path: Path) -> Manifesto | None:
    if not path.is_file():
        return None
    bruto = json.loads(path.read_text(encoding="utf-8"))
    if bruto.get("schema") != SCHEMA:
        raise ErroLane("MANIFESTO_SCHEMA", 1)
    return Manifesto(
        fase=Fase(bruto["fase"]),
        code_sha=bruto["code_sha"],
        wrapper_sha256=bruto["wrapper_sha256"],
        uv_lock_sha256=bruto.get("uv_lock_sha256", ""),
        python_version=bruto.get("python_version", ""),
        ffmpeg_version=bruto.get("ffmpeg_version", ""),
        uv_version=bruto.get("uv_version", ""),
        season_sha256=bruto.get("season_sha256", ""),
        initial_episode=bruto.get("initial_episode", ""),
        configured_environment_names=tuple(bruto.get("configured_environment_names") or ()),
        auth_montado=bool(bruto.get("auth_montado")),
        raiz=bruto.get("raiz", ""),
    )


def gravar_recibo(cfg: Config, recibo: Recibo) -> None:
    corpo = {
        "schema": SCHEMA,
        "rc": recibo.rc,
        "modo": recibo.modo,
        "video": recibo.video,
        "short_sha256": recibo.short_sha256,
        "verificacao": recibo.verificacao,
        "agendar_desligado": recibo.agendar_desligado,
        "linhas": list(recibo.linhas),
        "nomes_ausentes": list(recibo.nomes_ausentes),
        "nomes_proibidos": list(recibo.nomes_proibidos),
        "real": recibo.real,
        "estado": recibo.estado,
        "voz_reaproveitada": recibo.voz_reaproveitada,
        "geracao_integral_nova": recibo.geracao_integral_nova,
        "adocao_id": recibo.adocao_id,
    }
    cfg.provas.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(corpo, indent=2) + "\n"
    cfg.recibo_path.write_text(texto, encoding="utf-8")
    (cfg.provas / "ultimo-recibo.json").write_text(texto, encoding="utf-8")
    if recibo.real:
        (cfg.raiz / "recibo-real.json").write_text(texto, encoding="utf-8")


def _imprimir_recibo(recibo: Recibo) -> None:
    for linha in recibo.linhas:
        print(linha)


def _acoes() -> dict[Acao, Callable[[Config], None]]:
    return {
        Acao.ADOTAR_ROOTFS: adotar_rootfs,
        Acao.INSTALAR_PYTHON: instalar_python,
        Acao.EXPORTAR_PIN: exportar_pin,
        Acao.CRIAR_VENV: criar_venv,
        Acao.COPIAR_TEMPORADA: copiar_temporada,
        Acao.COPIAR_WRAPPER: copiar_wrapper,
        Acao.GRAVAR_ENV: gravar_env,
        Acao.GRAVAR_MASCARA: gravar_mascara,
        Acao.CRIAR_HOME: criar_home,
        Acao.CRIAR_DADOS: criar_dados,
    }


def preparar(cfg: Config) -> int:
    return _sob_lock(cfg, lambda: _preparar(cfg))


def _preparar(cfg: Config) -> int:
    cfg.raiz.mkdir(parents=True, exist_ok=True)
    cfg.nao_exec.write_text("", encoding="utf-8")
    cfg.nao_exec.chmod(0o644)
    instalar_launcher(cfg)
    antes = indice_out(cfg.dados)
    for acao in plano_de(ler_disco(cfg)):
        funcao = _acoes()[acao]
        funcao(cfg)
    disco = ler_disco(cfg)
    if not preservar_out(antes, indice_out(cfg.dados)):
        raise ErroLane("OUT_ALTERADO", 1)
    garantir_montagens(cfg)
    print("OUT_PRESERVADO")
    leitura = ler_env(cfg.env_file) if cfg.env_file.is_file() else LeituraEnv((), (), (), (), ())
    if leitura.proibidos or leitura.desconhecidos or leitura.invalidos:
        for nome in leitura.proibidos + leitura.desconhecidos + leitura.invalidos:
            print(f"RECUSO_ENV {nome}")
        raise ErroLane("ENV_RECUSADO", 2)
    gravar_manifesto(cfg, _manifesto_de(cfg, disco, leitura))
    if fase_de(disco) is not Fase.PRONTO:
        raise ErroLane(f"ESTRUTURA_INCOMPLETA {fase_de(disco).value}", 1)
    print("PREPARAR_OK")
    print(f"FASE {Fase.PRONTO.value}")
    print(f"EPISODIO_INICIAL {disco.initial_episode}")
    return 0


def _recusar_env(cfg: Config, leitura: LeituraEnv) -> int:
    for nome in leitura.proibidos:
        print(f"RECUSO_ENV {nome} proibido")
    for nome in leitura.desconhecidos:
        print(f"RECUSO_ENV {nome} desconhecido")
    for nome in leitura.invalidos:
        print(f"RECUSO_ENV {nome} invalido")
    recibo = Recibo(
        rc=2, modo="recusado", video=None, short_sha256=None, verificacao=None,
        agendar_desligado=False, linhas=tuple(
            f"RECUSO_ENV {nome}" for nome in (
                leitura.proibidos + leitura.desconhecidos + leitura.invalidos
            )
        ),
        nomes_ausentes=(),
        nomes_proibidos=leitura.proibidos + leitura.desconhecidos + leitura.invalidos,
        real=False,
        estado="recusado",
    )
    if cfg.raiz.is_dir():
        gravar_recibo(cfg, recibo)
    _imprimir_recibo(recibo)
    print("JOB_REAL nao")
    return 2


def doctor(cfg: Config, *, executar_cmd=executar) -> int:
    return _sob_lock(cfg, lambda: _doctor(cfg, executar_cmd=executar_cmd))


def _doctor(cfg: Config, *, executar_cmd=executar) -> int:
    leitura = ler_env(cfg.env_file) if cfg.env_file.is_file() else LeituraEnv((), (), (), (), ())
    if leitura.proibidos or leitura.desconhecidos or leitura.invalidos:
        return _recusar_env(cfg, leitura)
    if not pin_integro(cfg):
        print("PIN_DIVERGENTE")
        print("JOB_REAL nao")
        return 1
    disco = ler_disco(cfg)
    if fase_de(disco) is not Fase.PRONTO:
        print(f"ESTRUTURA_INCOMPLETA {fase_de(disco).value}")
        print("JOB_REAL nao")
        return 1
    episodio = disco.initial_episode
    if congelado_no_pin(cfg.pin, episodio):
        print(f"RECUSO_CONGELADO {episodio}")
        print("JOB_REAL nao")
        return 1
    recusa = _recusa_adocao(cfg, episodio)
    if recusa:
        print(recusa)
        print("JOB_REAL nao")
        return 1
    garantir_montagens(cfg)
    cfg.doctor_py.write_text(DOCTOR_PY, encoding="utf-8")
    cfg.provas.mkdir(parents=True, exist_ok=True)
    antes = indice_mp4(cfg.dados)
    argv_est = argv_sandbox(
        cfg,
        ["/projetos/dramaMuse-prod/.venv/bin/python", "/opt/dramamuse-lane-doctor.py"],
    )
    (cfg.provas / "argv-estrutura.txt").write_text("\n".join(argv_est) + "\n", encoding="utf-8")
    estrutura = executar_cmd(argv_est, timeout=180)
    (cfg.provas / "estrutura.stdout").write_text(filtrar_texto(estrutura.stdout), encoding="utf-8")
    (cfg.provas / "estrutura.stderr").write_text(filtrar_texto(estrutura.stderr), encoding="utf-8")
    if estrutura.returncode != 0:
        print("ESTRUTURA_FALHOU PROCESSO")
        print(filtrar_texto(estrutura.stderr or estrutura.stdout))
        print("JOB_REAL nao")
        return 1
    argv_job = argv_sandbox(
        cfg, ["/bin/sh", WRAPPER_CANON], dry=True,
    )
    (cfg.provas / "argv-dry.txt").write_text("\n".join(argv_job) + "\n", encoding="utf-8")
    job = executar_cmd(argv_job, timeout=180)
    (cfg.provas / "dry.stdout").write_text(filtrar_texto(job.stdout), encoding="utf-8")
    (cfg.provas / "dry.stderr").write_text(filtrar_texto(job.stderr), encoding="utf-8")
    recibo = fechar_doctor(
        estrutura.stdout or "",
        job.stdout or "",
        job.returncode,
        leitura,
        antes,
        indice_mp4(cfg.dados),
        publicacoes(cfg.dados),
        episodio,
    )
    gravar_manifesto(cfg, _manifesto_de(cfg, disco, leitura))
    gravar_recibo(cfg, recibo)
    _imprimir_recibo(recibo)
    if recibo.rc == 1 and job.returncode != 0:
        print(filtrar_texto(job.stderr or ""))
    return recibo.rc


def _extrair_linha(texto: str, trecho: str) -> str | None:
    for linha in (texto or "").splitlines():
        if trecho in linha:
            return linha
    return None


def pastas_do_id(dados: Path, episodio: str) -> list[Path]:
    raiz = dados / "out"
    if not raiz.is_dir():
        return []
    achados = []
    for recibo in sorted(raiz.glob("*/temporada.json")):
        if recibo.is_symlink() or not recibo.is_file():
            continue
        try:
            data = json.loads(recibo.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            continue
        if isinstance(data, dict) and data.get("id") == episodio:
            achados.append(recibo.parent)
    return achados


def _journals(pasta: Path) -> tuple[str, ...]:
    return tuple(
        nome for nome in ("publicacao.json", "publicacao-tentativa.json")
        if (pasta / nome).exists()
    )


def _avaliar_pasta(cfg: Config, pasta: Path, episodio: str) -> dict:
    if not pin_integro(cfg):
        raise ErroLane("PIN_DIVERGENTE", 1)
    try:
        return _sem_bytecode(
            lambda: carregar_pin_modulo(cfg.pin, "temporada").avaliar_saida(str(pasta), episodio)
        )
    except (ModuleNotFoundError, ImportError):
        relativo = pasta.resolve().relative_to(cfg.dados.resolve())
        script = (
            "import json,sys; from dramamuse.temporada import avaliar_saida; "
            "json.dump(avaliar_saida(sys.argv[1],sys.argv[2]),sys.stdout)"
        )
        argv = argv_sandbox(cfg, [APP_CANON + "/.venv/bin/python", "-c", script,
                                  str(Path(DADOS_CANON) / relativo), episodio])
        argv.insert(argv.index("bwrap") + 1, "--unshare-net")
        proc = executar(argv, timeout=180)
        try:
            rel = json.loads(proc.stdout) if proc.returncode == 0 else None
        except json.JSONDecodeError:
            rel = None
        if not isinstance(rel, dict):
            raise ErroLane("AVALIACAO_PIN_FALHOU", 1) from None
        return rel


def fechar_run(
    cfg: Config,
    episodio: str,
    rc_job: int,
    saida: str,
    pubs_antes: tuple[str, ...],
    leitura: LeituraEnv,
) -> Recibo:
    novos = [item for item in publicacoes(cfg.dados) if item not in pubs_antes]
    base = list(linhas_relevantes(saida))
    if rc_job != 0:
        base.append(f"JOB_RC {rc_job}")
        base.append("JOB_REAL nao")
        return _recibo(rc_job, "falhou", base, leitura, (), real=True, estado="falhou")
    if novos:
        base.append("PUBLICACAO_PRESENTE " + novos[0])
        base.append("JOB_REAL nao")
        return _recibo(1, "recusado", base, leitura, (), real=True, estado="recusado")
    linha_ja = _extrair_linha(saida, f"JA_GERADO {episodio} ")
    linha_agenda = _extrair_linha(
        saida, f"AGENDAR_DESLIGADO {episodio} DRAMAMUSE_AUTO_AGENDAR=0"
    )
    if linha_ja and linha_agenda:
        base.append("RECIBO_INVALIDO ja_gerado_com_agenda")
        base.append("JOB_REAL nao")
        return _recibo(1, "recusado", base, leitura, (), real=True, estado="recusado")
    if linha_ja:
        return _fechar_saida(
            cfg, episodio, leitura, base, linha_ja, agenda=None, modo="ja_gerado",
        )
    if linha_agenda is None:
        base.append("SEM_LINHA_AGENDA")
        base.append("JOB_REAL nao")
        return _recibo(1, "recusado", base, leitura, (), real=True, estado="recusado")
    return _fechar_saida(
        cfg, episodio, leitura, base, linha_agenda, agenda=linha_agenda,
        modo="concluido",
    )


def _fechar_saida(
    cfg: Config,
    episodio: str,
    leitura: LeituraEnv,
    base: list[str],
    linha_real: str,
    *,
    agenda: str | None,
    modo: str,
) -> Recibo:
    pastas = pastas_do_id(cfg.dados, episodio)
    if len(pastas) != 1:
        base.append("SEM_EPISODIO" if not pastas else "EPISODIO_AMBIGUO")
        base.append("JOB_REAL nao")
        return _recibo(1, "recusado", base, leitura, (), real=True, estado="recusado")
    pasta = pastas[0]
    video = pasta / "short.mp4"
    journals = _journals(pasta)
    if journals or not video.is_file() or video.is_symlink():
        base.append(
            "PUBLICACAO_PRESENTE " + journals[0] if journals else "SEM_VIDEO"
        )
        base.append("JOB_REAL nao")
        return _recibo(1, "recusado", base, leitura, (), real=True, estado="recusado")
    try:
        rel = _avaliar_pasta(cfg, pasta, episodio)
    except ErroLane:
        raise
    if not rel.get("terminou") or rel.get("id") != episodio or rel.get("publicou"):
        base.append("AVALIACAO_FALHOU " + str(rel.get("erro") or rel.get("id")))
        base.append("JOB_REAL nao")
        return _recibo(1, "recusado", base, leitura, (), real=True, estado="recusado")
    sha = sha256_arquivo(video)
    if modo == "concluido":
        base.append(agenda or linha_real)
        base.append("JOB_REAL sim")
        return _recibo(
            0, "concluido", base, leitura, (),
            video=str(video), short_sha256=sha, verificacao="aprovado",
            agendar_desligado=True, real=True, estado="concluido",
        )
    base.append(linha_real)
    base.append("GASTO nao")
    base.append("JOB_REAL nao")
    return _recibo(
        0, "ja_gerado", base, leitura, (),
        video=str(video), short_sha256=sha, verificacao="aprovado",
        agendar_desligado=False, real=True, estado="ja_gerado",
    )


def run(cfg: Config, *, executar_cmd=executar) -> int:
    return _sob_lock(cfg, lambda: _run(cfg, executar_cmd=executar_cmd))


def _run(cfg: Config, *, executar_cmd=executar) -> int:
    rc = _doctor(cfg, executar_cmd=executar_cmd)
    if rc != 0:
        print("RUN_NAO_COMECOU")
        return rc
    disco = ler_disco(cfg)
    episodio = disco.initial_episode
    pubs_antes = publicacoes(cfg.dados)
    garantir_montagens(cfg)
    prova = _adocao_aplicada(cfg)
    budget_antes = None
    if prova is not None:
        budget_antes = _ler_budget(_budget_path(cfg.dados, _slug_episodio(cfg, episodio)))
        _gravar_json_atomico(_provas_adocao(cfg) / "gemini-antes.json", budget_antes)
    argv_job = argv_sandbox(cfg, ["/bin/sh", WRAPPER_CANON], dry=False)
    cfg.provas.mkdir(parents=True, exist_ok=True)
    (cfg.provas / "argv-run.txt").write_text("\n".join(argv_job) + "\n", encoding="utf-8")
    job = executar_cmd(argv_job, timeout=7200)
    (cfg.provas / "run.stdout").write_text(filtrar_texto(job.stdout), encoding="utf-8")
    (cfg.provas / "run.stderr").write_text(filtrar_texto(job.stderr), encoding="utf-8")
    leitura = ler_env(cfg.env_file) if cfg.env_file.is_file() else LeituraEnv((), (), (), (), ())
    rc_final = job.returncode
    saida_final = job.stdout or ""
    if prova is not None and job.returncode == 0:
        slug = _slug_episodio(cfg, episodio)
        pasta = _episodio_unico(cfg.dados, slug)
        resumo = prova.get("resumo")
        if not isinstance(resumo, dict):
            raise ErroLane("ADOCAO_CORROMPIDA", 1)
        if _anotar_manifesto_episodio(cfg, pasta, resumo):
            ver = _reverificar_offline(cfg, slug, executar_cmd)
            if ver.returncode != 0:
                rc_final = 1
                saida_final += "\nVERIFICACAO_APOS_ADOCAO\n"
    gasto_gemini = False
    if prova is not None:
        budget_depois = _ler_budget(_budget_path(cfg.dados, _slug_episodio(cfg, episodio)))
        _gravar_json_atomico(_provas_adocao(cfg) / "gemini-depois.json", budget_depois)
        gasto_gemini = budget_antes is None or _budget_mudou_gemini(budget_antes, budget_depois)
    recibo = fechar_run(
        cfg, episodio, rc_final, saida_final, pubs_antes, leitura,
    )
    if rc_final != job.returncode:
        recibo = replace(recibo, linhas=recibo.linhas + ("VERIFICACAO_APOS_ADOCAO",))
    if prova is not None:
        recibo = _fechar_com_voz(recibo, prova, gasto=gasto_gemini)
    gravar_recibo(cfg, recibo)
    _imprimir_recibo(recibo)
    if job.returncode != 0:
        print(filtrar_texto(job.stderr or ""))
    return recibo.rc


def status(cfg: Config) -> int:
    disco = ler_disco(cfg) if cfg.raiz.is_dir() else Disco()
    fase = fase_de(disco)
    print(f"FASE {fase.value}")
    print(f"PIN {PIN_SHA}")
    if disco.initial_episode:
        print(f"EPISODIO_INICIAL {disco.initial_episode}")
    if disco.ffmpeg_version:
        print(f"FFMPEG {disco.ffmpeg_version}")
    if disco.python_ok:
        print(f"PYTHON {PYTHON_EXATO}")
    if disco.uv_version:
        print(f"UV {disco.uv_version}")
    print(f"AUTH_ARQUIVO {'sim' if cfg.auth.is_file() else 'nao'}")
    real = None
    caminho_real = cfg.raiz / "recibo-real.json"
    if caminho_real.is_file():
        real = json.loads(caminho_real.read_text(encoding="utf-8"))
    concluido = (
        isinstance(real, dict)
        and real.get("real") is True
        and real.get("estado") == "concluido"
        and real.get("rc") == 0
        and real.get("agendar_desligado") is True
        and real.get("verificacao") == "aprovado"
    )
    print("JOB_REAL sim" if concluido else "JOB_REAL nao")
    aprovado = False
    if isinstance(real, dict) and real.get("verificacao") == "aprovado" and real.get("video"):
        pasta = Path(str(real["video"])).parent
        if pasta.resolve().is_relative_to((cfg.dados / "out").resolve()):
            try:
                rel = _avaliar_pasta(cfg, pasta, disco.initial_episode)
                aprovado = bool(rel.get("terminou") and not rel.get("publicou")
                                and rel.get("id") == disco.initial_episode)
            except (ErroLane, OSError):
                pass
    print("EPISODIO_APROVADO sim" if aprovado else "EPISODIO_APROVADO nao")
    if isinstance(real, dict):
        print(f"ESTADO_REAL {real.get('estado')} rc={real.get('rc')}")
    recibo = None
    if cfg.recibo_path.is_file():
        recibo = json.loads(cfg.recibo_path.read_text(encoding="utf-8"))
    tem_chave = any(
        str(linha).startswith("TEM_CHAVE_ROTEIRO=1")
        for linha in (recibo or {}).get("linhas") or []
    )
    estrutura = cfg.provas / "estrutura.stdout"
    if not tem_chave and estrutura.is_file():
        tem_chave = campo(estrutura.read_text(encoding="utf-8"), "TEM_CHAVE_ROTEIRO") == "1"
    if cfg.env_file.is_file():
        leitura = ler_env(cfg.env_file)
        for nome in leitura.proibidos + leitura.desconhecidos:
            print(f"RECUSO_ENV {nome}")
        for nome in NOMES_OBRIGATORIOS:
            if nome not in leitura.presentes:
                print(f"PENDENTE {nome}")
        if not (set(leitura.presentes) & NOMES_ROTEIRO) and not tem_chave:
            print("PENDENTE ROTEIRO")
    else:
        for nome in NOMES_OBRIGATORIOS:
            print(f"PENDENTE {nome}")
        if not tem_chave:
            print("PENDENTE ROTEIRO")
    if tem_chave:
        print("TEM_CHAVE_ROTEIRO 1")
    if recibo is not None:
        print(f"ULTIMO_RECIBO {recibo.get('modo')} rc={recibo.get('rc')}")
        if recibo.get("voz_reaproveitada") is True:
            print("VOZ_REAPROVEITADA sim")
            print("GERACAO_INTEGRAL_NOVA nao")
            if recibo.get("adocao_id"):
                print(f"ADOCAO {recibo.get('adocao_id')}")
    return 0


def _curto(dados: Path) -> Path | None:
    raiz = dados / "out"
    if not raiz.is_dir():
        return None
    videos = [caminho for caminho in raiz.rglob("short.mp4") if caminho.is_file()]
    if not videos:
        return None
    return max(videos, key=lambda caminho: caminho.stat().st_mtime)


def abrir(cfg: Config) -> int:
    video = _curto(cfg.dados)
    if video is None:
        print("SEM_VIDEO")
        return 2
    proc = subprocess.run(["xdg-open", str(video)], check=False)
    print(f"ABRIR {video}")
    return proc.returncode


def _fingerprint(valor) -> str:
    dados = json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(dados.encode("utf-8")).hexdigest()


def _diretorio_estado(cfg: Config) -> Path:
    return cfg.raiz / "state"


def _caminho_intencao(cfg: Config) -> Path:
    return _diretorio_estado(cfg) / "adocao.json"


def _provas_adocao(cfg: Config) -> Path:
    return _diretorio_estado(cfg) / "provas"


def _ler_json(path: Path) -> dict | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        bruto = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return bruto if isinstance(bruto, dict) else None


def _gravar_json_atomico(path: Path, corpo: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    texto = json.dumps(corpo, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with tmp.open("w", encoding="utf-8") as arquivo:
        arquivo.write(texto)
        arquivo.flush()
        os.fsync(arquivo.fileno())
    os.replace(tmp, path)


def _finito(valor) -> bool:
    return type(valor) in (int, float) and not isinstance(valor, bool) and math.isfinite(valor)


def _slug_episodio(cfg: Config, episodio: str) -> str:
    utils = carregar_pin_modulo(cfg.pin, "utils")
    return utils.slugify(f"{episodio} season outline")


def _episodio_unico(dados: Path, slug: str) -> Path:
    raiz = dados / "out"
    if not raiz.is_dir() or raiz.is_symlink():
        raise ErroLane("EPISODIO_AUSENTE", 1)
    canonico = raiz / slug
    achados = []
    for entrada in raiz.iterdir():
        if entrada.name.startswith("."):
            continue
        if re.fullmatch(re.escape(slug) + r"\.anterior-\d{8}-\d{6}(?:-\d+)?", entrada.name):
            continue
        if entrada.is_symlink() or not entrada.is_dir():
            continue
        if (entrada / "roteiro.json").is_file() and (entrada / "recuperacao.json").is_file():
            achados.append(entrada)
    if achados != [canonico]:
        raise ErroLane("EPISODIO_AMBIGUO" if len(achados) != 1 else "EPISODIO_AUSENTE", 1)
    return canonico


def _sob_out(dados: Path, alvo: Path) -> None:
    base = (dados / "out").resolve()
    atual = alvo
    if atual.is_symlink():
        raise ErroLane(f"SYMLINK {atual.name}", 1)
    try:
        atual.resolve().relative_to(base)
    except ValueError as exc:
        raise ErroLane("CAMINHO_FORA", 1) from exc
    cursor = atual
    while cursor != base:
        if cursor.is_symlink():
            raise ErroLane(f"SYMLINK {cursor.name}", 1)
        cursor = cursor.parent


def _hash_pasta(pasta: Path) -> dict[str, str]:
    indice = {}
    for caminho in sorted(pasta.rglob("*")):
        if caminho.is_symlink():
            raise ErroLane(f"SYMLINK {caminho.name}", 1)
        if caminho.is_dir():
            continue
        if not caminho.is_file():
            raise ErroLane(f"TIPO {caminho.name}", 1)
        relativo = caminho.relative_to(pasta).as_posix()
        if ".." in relativo.split("/"):
            raise ErroLane("CAMINHO_FORA", 1)
        indice[relativo] = sha256_arquivo(caminho)
    return indice


def _copiar_pasta(origem: Path, destino: Path) -> None:
    if destino.exists():
        raise ErroLane("CANDIDATA_EXISTE", 1)
    destino.mkdir(parents=True)
    for caminho in sorted(origem.rglob("*")):
        relativo = caminho.relative_to(origem)
        alvo = destino / relativo
        if caminho.is_symlink():
            raise ErroLane(f"SYMLINK {relativo.as_posix()}", 1)
        if caminho.is_dir():
            alvo.mkdir(parents=True, exist_ok=True)
            continue
        if not caminho.is_file():
            raise ErroLane(f"TIPO {relativo.as_posix()}", 1)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(caminho, alvo, follow_symlinks=False)


def _chave_budget(slug: str) -> str:
    destino = f"{DADOS_CANON}/out/{slug}"
    return hashlib.sha256(destino.encode()).hexdigest()


def _budget_path(dados: Path, slug: str) -> Path:
    return dados / "out" / ".budgets" / _chave_budget(slug) / "run.json"


def _ler_budget(path: Path) -> dict:
    bruto = _ler_json(path)
    if bruto is None or path.is_symlink():
        raise ErroLane("ORCAMENTO", 1)
    reservas = bruto.get("reservas")
    if (bruto.get("schema") != 1 or not isinstance(bruto.get("run_id"), str)
            or type(bruto.get("limite")) is not int or bruto.get("limite") <= 0
            or type(bruto.get("concluido")) is not bool
            or not isinstance(reservas, dict)
            or any(type(n) is not int or n < 0 for n in reservas.values())):
        raise ErroLane("ORCAMENTO", 1)
    return bruto


def _hashes_budgets(dados: Path) -> dict[str, str]:
    raiz = dados / "out" / ".budgets"
    if not raiz.exists():
        return {}
    if raiz.is_symlink():
        raise ErroLane("SYMLINK .budgets", 1)
    indice = {}
    for caminho in sorted(raiz.rglob("*")):
        if caminho.is_symlink():
            raise ErroLane(f"SYMLINK {caminho.name}", 1)
        if caminho.is_file():
            indice[caminho.relative_to(raiz).as_posix()] = sha256_arquivo(caminho)
    return indice


def _ffmpeg_local_ok() -> bool:
    binario = Path("/usr/bin/ffmpeg")
    sonda = Path("/usr/bin/ffprobe")
    if not binario.is_file() or binario.is_symlink() or not sonda.is_file() or sonda.is_symlink():
        return False
    proc = subprocess.run(
        [str(binario), "-version"], capture_output=True, text=True, check=False,
    )
    linha = (proc.stdout or "").splitlines()
    if not linha:
        return False
    texto = linha[0]
    return texto.split()[2:3] == [FFMPEG_PREFIXO] or (
        FFMPEG_PREFIXO in texto and "n9." not in texto
    )


def _exec_ffmpeg(cfg: Config, argv: list[str], montagem: Path) -> subprocess.CompletedProcess[str]:
    if _ffmpeg_local_ok():
        return subprocess.run(argv, capture_output=True, text=True, check=False)
    binario = cfg.rootfs / "usr" / "bin" / "ffmpeg"
    if not binario.is_file() or binario.is_symlink() or binario.stat().st_size < 1000:
        raise ErroLane("FFMPEG_ROOTFS", 1)
    if not montagem.is_dir() or montagem.is_symlink():
        raise ErroLane("CAMINHO_FORA", 1)
    comando = prefixo_ns() + [
        "bwrap", "--die-with-parent", "--unshare-net",
        "--ro-bind", str(cfg.rootfs), "/",
        "--dev", "/dev", "--proc", "/proc",
        "--ro-bind", str(montagem), "/mnt",
        "--clearenv", "--setenv", "PATH", "/usr/bin:/bin",
        "--", *argv,
    ]
    return executar(comando, timeout=120)


def _medir_arquivo(cfg: Config, pasta: Path, nome: str) -> dict:
    if nome != Path(nome).name or nome not in NOMES_AUDIO:
        raise ErroLane(f"BASENAME {nome}", 1)
    alvo = pasta / nome
    if alvo.is_symlink():
        raise ErroLane(f"SYMLINK {nome}", 1)
    if not alvo.is_file():
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    _sob_out(pasta.parent.parent, alvo)
    if _ffmpeg_local_ok():
        argv_probe = [
            "/usr/bin/ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
            str(alvo),
        ]
        argv_decode = ["/usr/bin/ffmpeg", "-nostdin", "-v", "error", "-i", str(alvo), "-f", "null", "-"]
        montagem = pasta
    else:
        argv_probe = [
            "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
            f"/mnt/{nome}",
        ]
        argv_decode = ["ffmpeg", "-nostdin", "-v", "error", "-i", f"/mnt/{nome}", "-f", "null", "-"]
        montagem = pasta
    sonda = _exec_ffmpeg(cfg, argv_probe, montagem)
    if sonda.returncode != 0:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    try:
        bruto = json.loads(sonda.stdout or "")
    except json.JSONDecodeError as exc:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1) from exc
    streams = [item for item in bruto.get("streams") or [] if item.get("codec_type", "audio") == "audio"]
    if len(streams) != 1:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    stream = streams[0]
    try:
        duracao = float((bruto.get("format") or {}).get("duration"))
    except (TypeError, ValueError) as exc:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1) from exc
    if not math.isfinite(duracao) or duracao <= 0:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    decode = _exec_ffmpeg(cfg, argv_decode, montagem)
    if decode.returncode != 0:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    return {
        "basename": nome,
        "sha256": sha256_arquivo(alvo),
        "tamanho": alvo.stat().st_size,
        "duracao_s": duracao,
        "codec": stream.get("codec_name"),
        "sample_rate": int(stream.get("sample_rate") or 0),
        "canais": int(stream.get("channels") or 0),
    }


def _midia_aceitavel(medido: dict, nome: str) -> None:
    if medido["sample_rate"] != 24000 or medido["canais"] != 1:
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    if nome.endswith(".wav") and medido["codec"] != "pcm_s16le":
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
    if nome.endswith(".mp3") and medido["codec"] != "mp3":
        raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)


def _palavras_marca(marca: dict) -> str:
    if set(marca) != {"word", "start_ms", "end_ms"}:
        raise ErroLane("MARCA_INVALIDA", 1)
    if not isinstance(marca.get("word"), str) or marca["word"] == "":
        raise ErroLane("MARCA_INVALIDA", 1)
    if not _finito(marca["start_ms"]) or not _finito(marca["end_ms"]):
        raise ErroLane("MARCA_INVALIDA", 1)
    if marca["start_ms"] < 0 or marca["end_ms"] < marca["start_ms"]:
        raise ErroLane("MARCA_INVALIDA", 1)
    return marca["word"]


def _validar_marcas(marcas, falas: list[str], duracao_s: float) -> None:
    if not isinstance(marcas, list) or not marcas:
        raise ErroLane("MARCA_INVALIDA", 1)
    palavras = []
    anterior = -1.0
    for marca in marcas:
        if not isinstance(marca, dict):
            raise ErroLane("MARCA_INVALIDA", 1)
        palavras.append(_palavras_marca(marca))
        if marca["start_ms"] < anterior:
            raise ErroLane("MARCA_INVALIDA", 1)
        anterior = marca["start_ms"]
        if marca["end_ms"] / 1000 > duracao_s + TOLERANCIA_MP3_S:
            raise ErroLane("MARCA_INVALIDA", 1)
    esperadas = [parte for fala in falas for parte in fala.split()]
    if palavras != esperadas:
        raise ErroLane("MARCA_INVALIDA", 1)


def _validar_sentencas(sentencas, falas: list[str], duracao_s: float) -> None:
    if not isinstance(sentencas, list) or len(sentencas) != len(falas):
        raise ErroLane("MARCA_INVALIDA", 1)
    anterior = -1.0
    for sentenca, fala in zip(sentencas, falas, strict=True):
        if not isinstance(sentenca, dict):
            raise ErroLane("MARCA_INVALIDA", 1)
        if not _finito(sentenca.get("inicio")) or not _finito(sentenca.get("fim")):
            raise ErroLane("MARCA_INVALIDA", 1)
        if sentenca["inicio"] < anterior or sentenca["fim"] < sentenca["inicio"]:
            raise ErroLane("MARCA_INVALIDA", 1)
        if sentenca["fim"] > duracao_s + TOLERANCIA_MP3_S:
            raise ErroLane("MARCA_INVALIDA", 1)
        anterior = sentenca["inicio"]
        palavras = sentenca.get("palavras")
        if not isinstance(palavras, list):
            raise ErroLane("MARCA_INVALIDA", 1)
        _validar_marcas(palavras, [fala], duracao_s)
        textos = []
        for palavra in palavras:
            if not isinstance(palavra, dict):
                raise ErroLane("MARCA_INVALIDA", 1)
            textos.append(_palavras_marca(palavra))
            if (palavra["start_ms"] / 1000 < sentenca["inicio"] - TOLERANCIA_MP3_S
                    or palavra["end_ms"] / 1000 > sentenca["fim"] + TOLERANCIA_MP3_S):
                raise ErroLane("MARCA_INVALIDA", 1)
        if textos != fala.split():
            raise ErroLane("MARCA_INVALIDA", 1)


def _manifesto_lane(path: Path) -> dict:
    bruto = _ler_json(path)
    if bruto is None or bruto.get("schema") != SCHEMA:
        raise ErroLane("MANIFESTO_ORIGEM", 1)
    if bruto.get("fase") not in {item.value for item in Fase}:
        raise ErroLane("MANIFESTO_ORIGEM", 1)
    episodio = bruto.get("initial_episode")
    if not isinstance(episodio, str) or not episodio:
        raise ErroLane("MANIFESTO_ORIGEM", 1)
    return bruto


def _falas_cruas(roteiro: dict) -> list[str]:
    cenas = roteiro.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        raise ErroLane("CENA_AUSENTE", 1)
    falas = []
    for cena in cenas:
        if not isinstance(cena, dict) or not isinstance(cena.get("fala"), str) or cena["fala"] == "":
            raise ErroLane("CENA_AUSENTE", 1)
        falas.append(cena["fala"])
    return falas


def _estilos_crus(roteiro: dict) -> list:
    return [cena.get("estilo_voz") if isinstance(cena, dict) else None for cena in roteiro.get("cenas") or []]


def _com_perfil(funcao):
    anterior = os.environ.get("DRAMAMUSE_PERFIL")
    os.environ["DRAMAMUSE_PERFIL"] = PERFIL_LANE
    try:
        return _sem_bytecode(funcao)
    finally:
        if anterior is None:
            os.environ.pop("DRAMAMUSE_PERFIL", None)
        else:
            os.environ["DRAMAMUSE_PERFIL"] = anterior


def _insumos_efetivos(cfg: Config, roteiro: dict, tema: str) -> dict:
    def calcular():
        pipeline = carregar_pin_modulo(cfg.pin, "pipeline")
        normalizado = pipeline._normalizar_roteiro(json.loads(json.dumps(roteiro)), tema)
        contrato = pipeline.perfil_ativo()
        if contrato.nome != PERFIL_LANE:
            raise ErroLane("PERFIL_DIFERENTE", 1)
        vozes = pipeline.vozes_personagem(normalizado, contrato)
        falas = [cena["fala"] for cena in normalizado["cenas"]]
        estilos = [cena.get("estilo_voz") for cena in normalizado["cenas"]] if contrato.tomadas else None
        return {
            "falas": falas,
            "estilos": estilos,
            "vozes": vozes,
            "perfil": contrato.nome,
        }

    try:
        return _com_perfil(calcular)
    except (ModuleNotFoundError, ImportError):
        return _insumos_sandbox(cfg, roteiro, tema)


def _insumos_sandbox(cfg: Config, roteiro: dict, tema: str) -> dict:
    python = cfg.venv / "bin" / "python"
    disponivel = python.is_file()
    if python.is_symlink():
        alvo = Path(os.readlink(python))
        disponivel = (
            alvo.is_absolute() and ".." not in alvo.parts
            and alvo.is_relative_to("/opt/python")
            and (cfg.rootfs / str(alvo).lstrip("/")).is_file()
        )
    if not disponivel:
        raise ErroLane("PIN_SEM_MODULO", 1)
    script = (
        "import json, os, sys\n"
        "os.environ['DRAMAMUSE_PERFIL'] = 'en_folclore'\n"
        "os.environ['PYTHONDONTWRITEBYTECODE'] = '1'\n"
        "sys.path.insert(0, '/projetos/dramaMuse-prod/src')\n"
        "from dramamuse.pipeline import _normalizar_roteiro, vozes_personagem, perfil_ativo\n"
        "roteiro = json.load(sys.stdin)\n"
        "normalizado = _normalizar_roteiro(roteiro, sys.argv[1])\n"
        "contrato = perfil_ativo()\n"
        "vozes = vozes_personagem(normalizado, contrato)\n"
        "falas = [cena['fala'] for cena in normalizado['cenas']]\n"
        "estilos = [cena.get('estilo_voz') for cena in normalizado['cenas']] if contrato.tomadas else None\n"
        "json.dump({'falas': falas, 'estilos': estilos, 'vozes': vozes, 'perfil': contrato.nome}, sys.stdout)\n"
    )
    comando = argv_sandbox(cfg, ["/projetos/dramaMuse-prod/.venv/bin/python", "-c", script, tema])
    indice = comando.index("bwrap")
    comando.insert(indice + 1, "--unshare-net")
    proc = subprocess.run(
        comando, input=json.dumps(roteiro), text=True, capture_output=True, check=False,
    )
    if proc.returncode != 0:
        raise ErroLane("HASH_INSUMOS", 1)
    try:
        saida = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ErroLane("HASH_INSUMOS", 1) from exc
    if saida.get("perfil") != PERFIL_LANE:
        raise ErroLane("PERFIL_DIFERENTE", 1)
    return saida


def _validar_saida_tts(cfg: Config, pasta: Path, saida: dict, falas: list[str]) -> dict:
    if not isinstance(saida, dict) or set(saida) != CHAVES_TTS:
        raise ErroLane("ORIGEM_TTS_INCOMPLETA", 1)
    if saida.get("audio") != "narracao.mp3":
        raise ErroLane("BASENAME", 1)
    if saida.get("provedor_tts") != "gemini" or saida.get("sinteses_tts") != 1:
        raise ErroLane("ORIGEM_TTS_INCOMPLETA", 1)
    durs = saida.get("durs")
    if not isinstance(durs, list) or len(durs) != 8 or any(not _finito(item) or item <= 0 for item in durs):
        raise ErroLane("DURACAO_FORA", 1)
    total = sum(durs)
    if not 90 <= total <= 120:
        raise ErroLane("DURACAO_FORA", 1)
    if not _finito(saida.get("duracao_base")) or abs(saida["duracao_base"] - total) > TOLERANCIA_WAV_S:
        raise ErroLane("DURACAO_FORA", 1)
    medidos = {nome: _medir_arquivo(cfg, pasta, nome) for nome in NOMES_AUDIO}
    for medido in medidos.values():
        _midia_aceitavel(medido, medido["basename"])
    if abs(medidos["narracao.mp3"]["duracao_s"] - total) > TOLERANCIA_MP3_S:
        raise ErroLane("DURACAO_FORA", 1)
    for indice, nome in enumerate(NOMES_AUDIO[1:]):
        if abs(medidos[nome]["duracao_s"] - durs[indice]) > TOLERANCIA_WAV_S:
            raise ErroLane("DURACAO_FORA", 1)
    _validar_marcas(saida.get("marcas"), falas, medidos["narracao.mp3"]["duracao_s"])
    _validar_sentencas(saida.get("sentencas"), falas, medidos["narracao.mp3"]["duracao_s"])
    if [p for s in saida["sentencas"] for p in s["palavras"]] != saida["marcas"]:
        raise ErroLane("MARCA_INVALIDA", 1)
    return medidos


def _plano_voz(destino: Config, origem: Config) -> dict:
    if destino.raiz.is_symlink() or origem.raiz.is_symlink():
        raise ErroLane("RAIZ_SYMLINK", 1)
    if destino.raiz.resolve() == origem.raiz.resolve():
        raise ErroLane("ORIGEM_IGUAL_DESTINO", 1)
    if not pin_integro(destino):
        raise ErroLane("PIN_DIVERGENTE", 1)
    disco = ler_disco(destino)
    if not disco.initial_episode:
        raise ErroLane("EPISODIO_AUSENTE", 1)
    episodio = disco.initial_episode
    if congelado_no_pin(destino.pin, episodio):
        raise ErroLane(f"RECUSO_CONGELADO {episodio}", 1)
    manifesto_destino = _manifesto_lane(destino.manifesto_path)
    manifesto_origem = _manifesto_lane(origem.manifesto_path)
    if manifesto_destino.get("initial_episode") != episodio or manifesto_origem.get("initial_episode") != episodio:
        raise ErroLane("EPISODIO_DIFERENTE", 1)
    if disco.initial_episode != episodio_proximo(origem.temporada):
        raise ErroLane("EPISODIO_DIFERENTE", 1)
    slug = _slug_episodio(destino, episodio)
    pasta_destino = _episodio_unico(destino.dados, slug)
    pasta_origem = _episodio_unico(origem.dados, slug)
    _sob_out(destino.dados, pasta_destino)
    _sob_out(origem.dados, pasta_origem)
    if publicacoes(destino.dados) or _journals(pasta_destino):
        raise ErroLane("PUBLICADO", 1)
    if (pasta_destino / "short.mp4").exists():
        raise ErroLane("DESTINO_RENDERIZADO", 1)
    rec_destino = _ler_json(pasta_destino / "recuperacao.json")
    rec_origem = _ler_json(pasta_origem / "recuperacao.json")
    if rec_destino is None or rec_origem is None:
        raise ErroLane("ORIGEM_TTS_INCOMPLETA", 1)
    if rec_destino.get("esgotada") is not None:
        raise ErroLane("DESTINO_ESGOTADO", 1)
    if "render" in (rec_destino.get("concluidas") or []):
        raise ErroLane("DESTINO_RENDERIZADO", 1)
    if rec_origem.get("esgotada") not in (None, "imagens"):
        raise ErroLane("ORIGEM_ESGOTADA_TTS", 1)
    if rec_origem.get("esgotada") == "imagens" and "tts" not in (rec_origem.get("concluidas") or []):
        raise ErroLane("ORIGEM_TTS_INCOMPLETA", 1)
    if "tts" not in (rec_origem.get("concluidas") or []):
        raise ErroLane("ORIGEM_TTS_INCOMPLETA", 1)
    roteiro_destino = _ler_json(pasta_destino / "roteiro.json")
    roteiro_origem = _ler_json(pasta_origem / "roteiro.json")
    if roteiro_destino is None or roteiro_origem is None:
        raise ErroLane("CENA_AUSENTE", 1)
    tema = f"{episodio} season outline"
    falas_destino = _falas_cruas(roteiro_destino)
    falas_origem = _falas_cruas(roteiro_origem)
    if falas_destino != falas_origem:
        raise ErroLane("FALAS_DIFERENTES", 1)
    efetivo_destino = _insumos_efetivos(destino, roteiro_destino, tema)
    if efetivo_destino["falas"] != falas_destino:
        raise ErroLane("FALAS_DIFERENTES", 1)
    if len(efetivo_destino["falas"]) != 8:
        raise ErroLane("CENA_AUSENTE", 1)
    if efetivo_destino["vozes"] is not None:
        raise ErroLane("VOZES_NONE", 1)
    hash_falas = _fingerprint(efetivo_destino["falas"])
    hash_tts = _fingerprint([
        efetivo_destino["falas"], efetivo_destino["estilos"], None, None, PERFIL_LANE, False,
    ])
    if rec_destino.get("hash_roteiro") != hash_falas:
        raise ErroLane("HASH_ROTEIRO", 1)
    if (rec_destino.get("hash_insumos") or {}).get("tts") != hash_tts:
        raise ErroLane("HASH_INSUMOS", 1)
    saida = (rec_origem.get("saidas") or {}).get("tts")
    medidos = _validar_saida_tts(destino, pasta_origem, saida, efetivo_destino["falas"])
    budget = _ler_budget(_budget_path(destino.dados, slug))
    operation_id = _fingerprint({
        "origem": str(origem.raiz.resolve()),
        "episodio": episodio,
        "arquivos": {nome: medidos[nome]["sha256"] for nome in NOMES_AUDIO},
        "falas_hash": hash_falas,
        "hash_insumos_tts": hash_tts,
        "run_id": budget["run_id"],
    })
    return {
        "episodio": episodio,
        "slug": slug,
        "tema": tema,
        "pasta_destino": pasta_destino,
        "pasta_origem": pasta_origem,
        "falas": efetivo_destino["falas"],
        "estilos_destino": efetivo_destino["estilos"],
        "estilos_origem": _estilos_crus(roteiro_origem),
        "hash_falas": hash_falas,
        "hash_tts": hash_tts,
        "saida": saida,
        "medidos": medidos,
        "budget": budget,
        "operation_id": operation_id,
        "commit_observado": manifesto_origem.get("code_sha"),
        "hashes_destino": _hash_pasta(pasta_destino),
        "hashes_origem": _hash_pasta(pasta_origem),
        "budgets_destino": _hashes_budgets(destino.dados),
        "budgets_origem": _hashes_budgets(origem.dados),
        "manifesto_origem": sha256_arquivo(origem.manifesto_path),
        "rec_destino": rec_destino,
        "rec_origem": rec_origem,
    }


def _resumo_minimo(plano: dict, prova: str) -> dict:
    estilos_iguais = plano["estilos_destino"] == plano["estilos_origem"]
    corpo = {
        "schema": ADOCAO_SCHEMA,
        "policy": ADOCAO_POLICY,
        "operation_id": plano["operation_id"],
        "origem_episodio": plano["episodio"],
        "falas_hash": plano["hash_falas"],
        "audio_sha256": plano["medidos"]["narracao.mp3"]["sha256"],
        "duracao_s": plano["saida"]["duracao_base"],
        "novas_sinteses_gemini": 0,
        "vozes_reaproveitadas": True,
        "sinteses_tts_historico_origem": 1,
        "interpretacao_sinteses_tts": (
            "sinteses_tts da saida e metadado historico da fonte; "
            "o consumo do destino continua no journal"
        ),
        "prova": prova,
        "digest_estilos_origem": _fingerprint(plano["estilos_origem"]),
        "digest_estilos_destino": _fingerprint(plano["estilos_destino"]),
    }
    if not estilos_iguais:
        corpo["estilos_iguais"] = False
    return corpo


def _prova_completa(destino: Config, origem: Config, plano: dict, backup: str) -> dict:
    prova = _provas_adocao(destino) / f"{plano['operation_id']}.json"
    resumo = _resumo_minimo(plano, str(prova))
    return {
        "schema": ADOCAO_SCHEMA,
        "policy": ADOCAO_POLICY,
        "estado": "aplicada",
        "operation_id": plano["operation_id"],
        "episodio": plano["episodio"],
        "perfil": PERFIL_LANE,
        "falas_hash": plano["hash_falas"],
        "hash_insumos_tts_destino": plano["hash_tts"],
        "novas_sinteses_gemini": 0,
        "vozes_reaproveitadas": True,
        "geracao_integral_nova": False,
        "origem": {
            "raiz": str(origem.raiz),
            "episodio": plano["episodio"],
            "commit_observado": plano["commit_observado"],
            "commit_geracao_comprovado": None,
            "manifesto_sha256": plano["manifesto_origem"],
            "hashes": plano["hashes_origem"],
        },
        "arquivos": plano["medidos"],
        "journals_antes": {
            "budget": plano["budget"],
            "budgets_destino": plano["budgets_destino"],
            "budgets_origem": plano["budgets_origem"],
            "tentativas": plano["rec_destino"].get("tentativas"),
            "teto": plano["rec_destino"].get("teto"),
            "esgotada": plano["rec_destino"].get("esgotada"),
        },
        "resumo": resumo,
        "backup": backup,
        "sinteses_tts_historico_origem": 1,
    }


def _intencao_de(plano: dict, candidata: Path, backup: Path, hashes_candidata: dict) -> dict:
    return {
        "schema": ADOCAO_SCHEMA,
        "policy": ADOCAO_POLICY,
        "estado": "preparada",
        "operation_id": plano["operation_id"],
        "episodio": plano["episodio"],
        "perfil": PERFIL_LANE,
        "candidata": str(candidata),
        "backup": str(backup),
        "canonical": str(plano["pasta_destino"]),
        "hashes_candidata": hashes_candidata,
        "hashes_antes": plano["hashes_destino"],
        "hashes_origem": plano["hashes_origem"],
        "budgets_destino": plano["budgets_destino"],
        "budgets_origem": plano["budgets_origem"],
        "falas_hash": plano["hash_falas"],
        "hash_insumos_tts_destino": plano["hash_tts"],
        "run_id": plano["budget"]["run_id"],
        "plano": _plano_json(plano),
    }


def _plano_json(plano: dict) -> dict:
    corpo = {}
    for chave, valor in plano.items():
        if isinstance(valor, Path):
            corpo[chave] = str(valor)
        else:
            corpo[chave] = valor
    return json.loads(json.dumps(corpo))


def _plano_vivo(bruto: dict) -> dict:
    plano = json.loads(json.dumps(bruto))
    plano["pasta_destino"] = Path(plano["pasta_destino"])
    plano["pasta_origem"] = Path(plano["pasta_origem"])
    return plano


def _candidata_de(pasta: Path) -> Path:
    return pasta.parent / f".{pasta.name}.adocao-candidata"


def _backup_de(cfg: Config, operation_id: str) -> Path:
    return _diretorio_estado(cfg) / "adocoes" / operation_id / "anterior"


def _marcar_candidata(cfg: Config, candidata: Path, saida: dict) -> None:
    rec = carregar_pin_modulo(cfg.pin, "recuperacao")
    estado = rec.carregar(str(candidata))
    if estado.get("esgotada") is not None:
        raise ErroLane("DESTINO_ESGOTADO", 1)
    rec.marcar_ok(str(candidata), "tts", saida)
    gravado = rec.carregar(str(candidata))
    if "tts" not in gravado.get("concluidas", []):
        raise ErroLane("ADOCAO_CORROMPIDA", 1)
    if gravado.get("saidas", {}).get("tts", {}).get("adocao_voz", {}).get("novas_sinteses_gemini") != 0:
        raise ErroLane("ADOCAO_CORROMPIDA", 1)


def _preparar_candidata(destino: Config, origem: Config, plano: dict, candidata: Path) -> dict:
    _copiar_pasta(plano["pasta_destino"], candidata)
    for nome in NOMES_AUDIO:
        fonte = plano["pasta_origem"] / nome
        if fonte.is_symlink() or not fonte.is_file():
            raise ErroLane(f"AUDIO_INVALIDO {nome}", 1)
        shutil.copy2(fonte, candidata / nome, follow_symlinks=False)
    prova = str(_provas_adocao(destino) / f"{plano['operation_id']}.json")
    saida = json.loads(json.dumps(plano["saida"]))
    saida["adocao_voz"] = _resumo_minimo(plano, prova)
    _marcar_candidata(destino, candidata, saida)
    hashes = _hash_pasta(candidata)
    rec = _ler_json(candidata / "recuperacao.json") or {}
    if rec.get("hash_roteiro") != plano["hash_falas"]:
        raise ErroLane("HASH_ROTEIRO", 1)
    if (rec.get("hash_insumos") or {}).get("tts") != plano["hash_tts"]:
        raise ErroLane("HASH_INSUMOS", 1)
    if rec.get("tentativas") != plano["rec_destino"].get("tentativas"):
        raise ErroLane("ORCAMENTO", 1)
    if rec.get("teto") != plano["rec_destino"].get("teto"):
        raise ErroLane("ORCAMENTO", 1)
    if rec.get("esgotada") is not None:
        raise ErroLane("DESTINO_ESGOTADO", 1)
    if _hashes_budgets(destino.dados) != plano["budgets_destino"]:
        raise ErroLane("ORCAMENTO", 1)
    if _hashes_budgets(origem.dados) != plano["budgets_origem"]:
        raise ErroLane("ORCAMENTO", 1)
    if _hash_pasta(plano["pasta_origem"]) != plano["hashes_origem"]:
        raise ErroLane("ORIGEM_ALTERADA", 1)
    return hashes


def _ponto(injecao: Callable[[str], None] | None, nome: str) -> None:
    if injecao is not None:
        injecao(nome)


def _promover(intencao: dict, injecao: Callable[[str], None] | None) -> None:
    canonical = Path(intencao["canonical"])
    candidata = Path(intencao["candidata"])
    backup = Path(intencao["backup"])
    backup.parent.mkdir(parents=True, exist_ok=True)
    if canonical.exists() and not backup.exists() and candidata.exists():
        _ponto(injecao, "antes_backup")
        os.rename(canonical, backup)
        _ponto(injecao, "depois_backup")
    if not canonical.exists() and backup.exists() and candidata.exists():
        _ponto(injecao, "antes_promover")
        try:
            os.rename(candidata, canonical)
        except OSError:
            if not canonical.exists() and backup.exists():
                os.rename(backup, canonical)
            raise
        _ponto(injecao, "depois_promover")
    if not canonical.exists():
        raise ErroLane("ADOCAO_INCOMPLETA", 1)


def _finalizar(destino: Config, origem: Config, plano: dict, backup: Path) -> None:
    corpo = _prova_completa(destino, origem, plano, str(backup))
    _gravar_json_atomico(_provas_adocao(destino) / f"{plano['operation_id']}.json", corpo)
    ponteiro = _ler_json(_caminho_intencao(destino)) or {}
    ponteiro["estado"] = "aplicada"
    ponteiro["prova"] = str(_provas_adocao(destino) / f"{plano['operation_id']}.json")
    _gravar_json_atomico(_caminho_intencao(destino), ponteiro)


def _origem_intacta(origem: Config, plano: dict) -> None:
    if _hash_pasta(plano["pasta_origem"]) != plano["hashes_origem"]:
        raise ErroLane("ORIGEM_ALTERADA", 1)
    if _hashes_budgets(origem.dados) != plano["budgets_origem"]:
        raise ErroLane("ORCAMENTO", 1)
    if _hashes_budgets(Path(plano["pasta_destino"]).parent.parent) != plano["budgets_destino"]:
        raise ErroLane("ORCAMENTO", 1)


def _conferir_aplicada(destino: Config, origem: Config, plano: dict) -> bool:
    ponteiro = _ler_json(_caminho_intencao(destino))
    if not ponteiro or ponteiro.get("estado") != "aplicada":
        return False
    if ponteiro.get("operation_id") != plano["operation_id"]:
        raise ErroLane("ADOCAO_OUTRA_FONTE", 1)
    prova = _ler_json(_provas_adocao(destino) / f"{plano['operation_id']}.json")
    if prova is None:
        raise ErroLane("ADOCAO_CORROMPIDA", 1)
    pasta = plano["pasta_destino"]
    if _hash_pasta(pasta).get("narracao.mp3") != plano["medidos"]["narracao.mp3"]["sha256"]:
        raise ErroLane("ADOCAO_CORROMPIDA", 1)
    for nome in NOMES_AUDIO:
        if _hash_pasta(pasta).get(nome) != plano["medidos"][nome]["sha256"]:
            raise ErroLane("ADOCAO_CORROMPIDA", 1)
    _origem_intacta(origem, plano)
    if _hashes_budgets(destino.dados) != plano["budgets_destino"]:
        raise ErroLane("ORCAMENTO", 1)
    return True


def _imprimir_ok(plano: dict) -> None:
    print("ADOCAO_VOZ_OK")
    print(f"ADOCAO {plano['operation_id']}")
    print(f"DURACAO {plano['saida']['duracao_base']:.6f}")
    print("VOZ_REAPROVEITADA sim")


def _reconciliar(destino: Config, origem: Config, plano: dict, injecao) -> bool:
    ponteiro = _ler_json(_caminho_intencao(destino))
    if ponteiro is None:
        return False
    if ponteiro.get("estado") == "aplicada":
        if ponteiro.get("operation_id") != plano["operation_id"]:
            raise ErroLane("ADOCAO_OUTRA_FONTE", 1)
        if not _conferir_aplicada(destino, origem, plano):
            raise ErroLane("ADOCAO_CORROMPIDA", 1)
        _imprimir_ok(plano)
        return True
    if ponteiro.get("estado") != "preparada" or ponteiro.get("operation_id") != plano["operation_id"]:
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    _origem_intacta(origem, plano)
    candidata = Path(ponteiro["candidata"])
    canonical = Path(ponteiro["canonical"])
    backup = Path(ponteiro["backup"])
    if candidata.exists() and _hash_pasta(candidata) != ponteiro.get("hashes_candidata"):
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    if canonical.exists() and not backup.exists():
        if _hash_pasta(canonical) not in (ponteiro.get("hashes_antes"), ponteiro.get("hashes_candidata")):
            raise ErroLane("ADOCAO_INCOMPLETA", 1)
    if backup.exists() and _hash_pasta(backup) != ponteiro.get("hashes_antes"):
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    _promover(ponteiro, injecao)
    if _hash_pasta(canonical) != ponteiro.get("hashes_candidata"):
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    _finalizar(destino, origem, plano, backup)
    _origem_intacta(origem, plano)
    _imprimir_ok(plano)
    return True


def _ja_aplicada(destino: Config, origem: Config) -> bool:
    ponteiro = _ler_json(_caminho_intencao(destino))
    if not ponteiro or ponteiro.get("estado") != "aplicada":
        return False
    prova = _ler_json(Path(str(ponteiro.get("prova") or "")))
    if prova is None:
        raise ErroLane("ADOCAO_CORROMPIDA", 1)
    if str((prova.get("origem") or {}).get("raiz")) != str(origem.raiz):
        raise ErroLane("ADOCAO_OUTRA_FONTE", 1)
    episodio = prova.get("episodio")
    recusa = _recusa_adocao(destino, str(episodio or ""))
    if recusa:
        raise ErroLane(recusa, 1)
    origem_hashes = (prova.get("origem") or {}).get("hashes")
    pasta = _episodio_unico(origem.dados, _slug_episodio(destino, str(episodio)))
    if _hash_pasta(pasta) != origem_hashes:
        raise ErroLane("ORIGEM_ALTERADA", 1)
    journals = prova.get("journals_antes") or {}
    if _hashes_budgets(origem.dados) != journals.get("budgets_origem"):
        raise ErroLane("ORCAMENTO", 1)
    print("ADOCAO_VOZ_OK")
    print(f"ADOCAO {prova.get('operation_id')}")
    print(f"DURACAO {prova.get('resumo', {}).get('duracao_s'):.6f}")
    print("VOZ_REAPROVEITADA sim")
    return True


def _adotar_sob_lock(destino: Config, origem: Config, injecao) -> int:
    if _ja_aplicada(destino, origem):
        return 0
    ponteiro = _ler_json(_caminho_intencao(destino))
    if ponteiro and ponteiro.get("estado") == "preparada":
        bruto = ponteiro.get("plano")
        if not isinstance(bruto, dict):
            raise ErroLane("ADOCAO_INCOMPLETA", 1)
        if _reconciliar(destino, origem, _plano_vivo(bruto), injecao):
            return 0
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    candidata_solta = None
    disco = ler_disco(destino)
    if disco.initial_episode:
        try:
            slug = _slug_episodio(destino, disco.initial_episode)
            candidata_solta = _candidata_de(destino.dados / "out" / slug)
        except ErroLane:
            candidata_solta = None
    if candidata_solta is not None and candidata_solta.exists():
        shutil.rmtree(candidata_solta)
    plano = _plano_voz(destino, origem)
    if _ler_json(_caminho_intencao(destino)) is not None:
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    candidata = _candidata_de(plano["pasta_destino"])
    if candidata.exists():
        shutil.rmtree(candidata)
    backup = _backup_de(destino, plano["operation_id"])
    if backup.exists():
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    hashes = _preparar_candidata(destino, origem, plano, candidata)
    intencao = _intencao_de(plano, candidata, backup, hashes)
    _gravar_json_atomico(_caminho_intencao(destino), intencao)
    _promover(intencao, injecao)
    if _hash_pasta(plano["pasta_destino"]) != hashes:
        raise ErroLane("ADOCAO_INCOMPLETA", 1)
    _finalizar(destino, origem, plano, backup)
    _origem_intacta(origem, plano)
    if _ler_budget(_budget_path(destino.dados, plano["slug"])) != plano["budget"]:
        raise ErroLane("ORCAMENTO", 1)
    _imprimir_ok(plano)
    return 0


def adotar_voz(cfg: Config, *, injecao: Callable[[str], None] | None = None) -> int:
    origem_raiz = cfg.origem_voz
    if origem_raiz is None:
        raise ErroLane("ORIGEM_AUSENTE", 1)
    origem = replace(cfg, raiz=origem_raiz, origem_voz=None)
    with _locks_raizes([cfg.raiz, origem.raiz]):
        return _adotar_sob_lock(cfg, origem, injecao)


@contextlib.contextmanager
def _locks_raizes(raizes: list[Path]):
    ordenadas = sorted({str(raiz): raiz for raiz in raizes}.values(), key=lambda item: str(item))
    fds = []
    try:
        for raiz in ordenadas:
            if raiz.is_symlink():
                raise ErroLane("RAIZ_SYMLINK", 1)
            if not raiz.is_dir():
                raise ErroLane(f"RAIZ_AUSENTE {raiz}", 1)
            fd = os.open(raiz / LOCK_NOME, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise ErroLane("LOCK_OCUPADO", 1) from None
            fds.append(fd)
        yield
    finally:
        for fd in reversed(fds):
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _recusa_adocao(cfg: Config, episodio: str) -> str | None:
    ponteiro = _ler_json(_caminho_intencao(cfg))
    if ponteiro is None:
        caminho = _caminho_intencao(cfg)
        pasta = cfg.dados / "out" / _slug_episodio(cfg, episodio)
        rec = _ler_json(pasta / "recuperacao.json") or {}
        saida = (rec.get("saidas") or {}).get("tts") or {}
        if (caminho.exists() or caminho.is_symlink()
                or any(_provas_adocao(cfg).glob("*.json"))
                or (isinstance(saida, dict) and "adocao_voz" in saida)):
            return "ADOCAO_CORROMPIDA"
        return None
    if ponteiro.get("estado") == "preparada":
        return "ADOCAO_INCOMPLETA"
    if ponteiro.get("estado") != "aplicada" or ponteiro.get("episodio") != episodio:
        return "ADOCAO_CORROMPIDA"
    operation_id = ponteiro.get("operation_id")
    if not isinstance(operation_id, str) or not re.fullmatch(r"[0-9a-f]{64}", operation_id):
        return "ADOCAO_CORROMPIDA"
    caminho_prova = _provas_adocao(cfg) / f"{operation_id}.json"
    if (ponteiro.get("schema") != ADOCAO_SCHEMA or ponteiro.get("policy") != ADOCAO_POLICY
            or ponteiro.get("prova") != str(caminho_prova)
            or _diretorio_estado(cfg).is_symlink() or _provas_adocao(cfg).is_symlink()):
        return "ADOCAO_CORROMPIDA"
    prova = _ler_json(caminho_prova)
    if (prova is None or prova.get("operation_id") != operation_id
            or prova.get("schema") != ADOCAO_SCHEMA or prova.get("policy") != ADOCAO_POLICY
            or prova.get("estado") != "aplicada"
            or (prova.get("resumo") or {}).get("operation_id") != operation_id):
        return "ADOCAO_CORROMPIDA"
    try:
        slug = _slug_episodio(cfg, episodio)
        pasta = _episodio_unico(cfg.dados, slug)
        rec = _ler_json(pasta / "recuperacao.json")
        roteiro = _ler_json(pasta / "roteiro.json")
        if rec is None or roteiro is None or rec.get("esgotada") is not None:
            return "ADOCAO_CORROMPIDA"
        if "tts" not in (rec.get("concluidas") or []):
            return "ADOCAO_CORROMPIDA"
        budget = _ler_budget(_budget_path(cfg.dados, slug))
        anterior = (prova.get("journals_antes") or {}).get("budget") or {}
        reservas = budget["reservas"]
        anteriores = anterior.get("reservas") or {}
        if (budget["run_id"] != anterior.get("run_id")
                or budget["limite"] != anterior.get("limite")
                or any(reservas.get(k, 0) < n for k, n in anteriores.items())
                or reservas.get("tts_gemini", 0) != anteriores.get("tts_gemini", 0)
                or sum(reservas.values()) > budget["limite"]):
            return "ADOCAO_ORCAMENTO"
        if budget["concluido"]:
            rel = _avaliar_pasta(cfg, pasta, episodio)
            if not rel.get("terminou") or rel.get("id") != episodio or rel.get("publicou"):
                return "ADOCAO_ORCAMENTO"
        efetivo = _insumos_efetivos(cfg, roteiro, f"{episodio} season outline")
        hash_tts = _fingerprint([
            efetivo["falas"], efetivo["estilos"], efetivo["vozes"], None, PERFIL_LANE, False,
        ])
        if efetivo["vozes"] is not None or hash_tts != prova.get("hash_insumos_tts_destino"):
            return "ADOCAO_INVALIDA"
        if _fingerprint(efetivo["falas"]) != prova.get("falas_hash"):
            return "ADOCAO_INVALIDA"
        if rec.get("hash_roteiro") != prova.get("falas_hash"):
            return "ADOCAO_INVALIDA"
        if (rec.get("hash_insumos") or {}).get("tts") != prova.get("hash_insumos_tts_destino"):
            return "ADOCAO_INVALIDA"
        saida = (rec.get("saidas") or {}).get("tts")
        if not isinstance(saida, dict) or (saida.get("adocao_voz") or {}).get("operation_id") != prova.get("operation_id"):
            return "ADOCAO_CORROMPIDA"
        if any(chave not in saida for chave in CHAVES_TTS):
            return "ADOCAO_CORROMPIDA"
        medidos = _validar_saida_tts(cfg, pasta, {chave: saida[chave] for chave in CHAVES_TTS}, efetivo["falas"])
        arquivos = prova.get("arquivos") or {}
        for nome in NOMES_AUDIO:
            if medidos[nome]["sha256"] != (arquivos.get(nome) or {}).get("sha256"):
                return "ADOCAO_CORROMPIDA"
    except ErroLane as exc:
        if exc.linha.startswith("HASH") or exc.linha.startswith("FALAS") or exc.linha.startswith("VOZES"):
            return "ADOCAO_INVALIDA"
        return "ADOCAO_CORROMPIDA"
    return None


def _adocao_aplicada(cfg: Config) -> dict | None:
    ponteiro = _ler_json(_caminho_intencao(cfg))
    if not ponteiro or ponteiro.get("estado") != "aplicada":
        return None
    prova = _ler_json(_provas_adocao(cfg) / f"{ponteiro['operation_id']}.json")
    return prova


def _anotar_manifesto_episodio(cfg: Config, pasta: Path, resumo: dict) -> bool:
    manifesto = carregar_pin_modulo(cfg.pin, "manifesto")
    atual = manifesto.ler(str(pasta))
    if not atual:
        raise ErroLane("MANIFESTO_EPISODIO_AUSENTE", 1)
    if atual.get("adocao_voz") == resumo:
        return False
    manifesto.atualizar(str(pasta), adocao_voz=resumo)
    return True


def _reverificar_offline(cfg: Config, slug: str, executar_cmd) -> subprocess.CompletedProcess[str]:
    argv = argv_sandbox(
        cfg,
        ["/projetos/dramaMuse-prod/.venv/bin/dramamuse", "--verificar", f"out/{slug}"],
    )
    indice = argv.index("bwrap")
    argv.insert(indice + 1, "--unshare-net")
    cfg.provas.mkdir(parents=True, exist_ok=True)
    (cfg.provas / "argv-verificar-pos-adocao.txt").write_text("\n".join(argv) + "\n", encoding="utf-8")
    proc = executar_cmd(argv, timeout=1800)
    provas = _provas_adocao(cfg)
    provas.mkdir(parents=True, exist_ok=True)
    (provas / "verificar-pos-adocao.stdout").write_text(filtrar_texto(proc.stdout or ""), encoding="utf-8")
    (provas / "verificar-pos-adocao.stderr").write_text(filtrar_texto(proc.stderr or ""), encoding="utf-8")
    (provas / "verificar-pos-adocao.rc").write_text(str(proc.returncode) + "\n", encoding="utf-8")
    return proc


def _budget_mudou_gemini(antes: dict, depois: dict) -> bool:
    gemini_antes = int((antes.get("reservas") or {}).get("tts_gemini") or 0)
    gemini_depois = int((depois.get("reservas") or {}).get("tts_gemini") or 0)
    return (
        gemini_depois != gemini_antes
        or depois.get("run_id") != antes.get("run_id")
        or depois.get("limite") != antes.get("limite")
    )


def _fechar_com_voz(recibo: Recibo, prova: dict, *, gasto: bool) -> Recibo:
    linhas = list(recibo.linhas)
    linhas.append("VOZ_REAPROVEITADA sim")
    linhas.append(f"ADOCAO {prova.get('operation_id')}")
    linhas.append("GERACAO_INTEGRAL_NOVA nao")
    if gasto:
        linhas.append("VOZ_ADOTADA_GASTO_GEMINI")
        linhas.append("JOB_REAL nao")
        return replace(
            recibo, rc=1, modo="recusado", estado="recusado", linhas=tuple(linhas),
            agendar_desligado=False, verificacao=None, voz_reaproveitada=True,
            geracao_integral_nova=False, adocao_id=str(prova.get("operation_id")),
        )
    return replace(
        recibo, linhas=tuple(linhas), voz_reaproveitada=True,
        geracao_integral_nova=False, adocao_id=str(prova.get("operation_id")),
    )

def config_de(argv: list[str] | None = None) -> tuple[Config, list[str]]:
    parser = argparse.ArgumentParser(prog="dramamuse-lane")
    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument("--raiz", type=Path, default=None)
    comum.add_argument("--repo", type=Path, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    preparar_cmd = sub.add_parser("preparar", parents=[comum])
    preparar_cmd.add_argument("--rootfs-existente", type=Path, default=None)
    sub.add_parser("doctor", parents=[comum])
    sub.add_parser("run", parents=[comum])
    sub.add_parser("status", parents=[comum])
    sub.add_parser("abrir", parents=[comum])
    adotar_cmd = sub.add_parser("adotar-voz", parents=[comum])
    adotar_cmd.add_argument("--origem", type=Path, required=True)
    args = parser.parse_args(argv)
    raiz = args.raiz or Path(
        os.environ.get("DRAMAMUSE_LANE_RAIZ", str(Path.home() / ".local/share/dramamuse-lane"))
    )
    repo = args.repo or repo_padrao()
    rootfs = getattr(args, "rootfs_existente", None) or Path(os.environ.get(
        "DRAMAMUSE_LANE_ROOTFS", "/tmp/dramamuse-local-lane-prototype/rootfs"
    ))
    # --raiz explicito vence DRAMAMUSE_LANE_BIN do launcher (Bugbot #143):
    # senao `dramamuse-lane preparar --raiz …/validacao-2` reescrevia o
    # proprio bin da lane que chamou e exportava a RAIZ errada.
    bin_env = (os.environ.get("DRAMAMUSE_LANE_BIN") or "").strip()
    if args.raiz is not None:
        bin_destino = bin_padrao(raiz)
    elif bin_env:
        bin_destino = Path(bin_env)
    else:
        bin_destino = bin_padrao(raiz)
    cfg = Config(
        raiz=raiz,
        repo=repo,
        bin_destino=bin_destino,
        uv=Path(os.environ.get(
            "DRAMAMUSE_LANE_UV",
            "/home/marcos/.local/share/mise/installs/uv/0.13.7/"
            "uv-x86_64-unknown-linux-gnu/uv",
        )),
        wrapper_fonte=Path(os.environ.get(
            "DRAMAMUSE_LANE_WRAPPER",
            str(wrapper_padrao()),
        )),
        rootfs_fonte=rootfs,
        temporada_fonte=Path(os.environ.get(
            "DRAMAMUSE_LANE_TEMPORADA",
            str(Path.home() / "segundo-cerebro/projetos/canais/arquivo-sombrio/s01"),
        )),
        auth=Path(os.environ.get(
            "DRAMAMUSE_LANE_AUTH",
            str(Path.home() / ".commandcode" / "auth.json"),
        )),
        pin_sha=PIN_SHA,
        origem_voz=getattr(args, "origem", None),
    )
    return cfg, [args.cmd]


def main(argv: list[str] | None = None) -> int:
    try:
        cfg, cmds = config_de(argv)
        comando = cmds[0]
        if comando == "preparar":
            return preparar(cfg)
        if comando == "doctor":
            return doctor(cfg)
        if comando == "run":
            return run(cfg)
        if comando == "status":
            return status(cfg)
        if comando == "abrir":
            return abrir(cfg)
        if comando == "adotar-voz":
            return adotar_voz(cfg)
        raise ErroLane("COMANDO", 1)
    except ErroLane as exc:
        print(exc.linha, file=sys.stderr)
        return exc.codigo


if __name__ == "__main__":
    sys.exit(main())
