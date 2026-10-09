"""Reservas duraveis por request de uma geracao, sem estimar moeda."""
from __future__ import annotations

import contextlib
import contextvars
import fcntl
import functools
import hashlib
import inspect
import json
import os
import tempfile
import uuid
from pathlib import Path

_ATUAL = contextvars.ContextVar("orcamento", default=None)


class OrcamentoEsgotado(RuntimeError):
    pass


def limite_requests() -> int:
    valor = os.getenv("DRAMAMUSE_MAX_REQUESTS", "100")
    try:
        numero = int(valor)
    except ValueError:
        raise ValueError("DRAMAMUSE_MAX_REQUESTS exige inteiro positivo") from None
    if numero <= 0:
        raise ValueError("DRAMAMUSE_MAX_REQUESTS exige inteiro positivo")
    return numero


def preflight(dry_run: bool = False) -> None:
    from .utils import sem_bearer
    limite_requests()
    if dry_run:
        return
    ausentes = [nome for nome in ("MINIMAX_API_KEY", "TYPESAFE_API_KEY")
                if not sem_bearer(os.getenv(nome, ""))]
    if not sem_bearer(os.getenv("META_API_KEY", "") or os.getenv("MUSE", "")):
        ausentes.append("META_API_KEY")
    if ausentes:
        raise RuntimeError("Preflight: configuracao ausente " + ", ".join(ausentes))


class Orcamento:
    def __init__(self, destino: Path, limite: int):
        chave = hashlib.sha256(str(destino.resolve()).encode()).hexdigest()
        self.pasta = destino.resolve().parent / ".budgets" / chave
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.limite = limite
        self.lock = self.pasta / "lock"
        self.arquivo = self.pasta / "run.json"

    @contextlib.contextmanager
    def estado(self):
        with self.lock.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.arquivo.exists():
                dados = json.loads(self.arquivo.read_text())
                if (dados.get("schema") != 1 or not isinstance(dados.get("limite"), int)
                        or isinstance(dados.get("limite"), bool) or dados["limite"] <= 0
                        or not isinstance(dados.get("run_id"), str)
                        or not isinstance(dados.get("concluido"), bool) or not isinstance(dados.get("reservas"), dict)
                        or any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in dados["reservas"].values())):
                    raise RuntimeError("Journal de orçamento invalido; reserva recusada")
                if dados.get("concluido"):
                    dados = self.novo()
            else:
                dados = self.novo()
            yield dados

    def novo(self):
        return {"schema": 1, "run_id": uuid.uuid4().hex, "limite": self.limite,
                "reservas": {}, "concluido": False}

    def gravar(self, dados):
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=self.pasta, delete=False) as f:
                tmp = f.name
                json.dump(dados, f, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.arquivo)
            fd = os.open(self.pasta, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)

    def reservar(self, servico):
        with self.estado() as dados:
            limite = min(self.limite, dados["limite"])
            if sum(dados["reservas"].values()) >= limite:
                raise OrcamentoEsgotado(f"Orcamento esgotado: {limite} requests reservados")
            dados["reservas"][servico] = dados["reservas"].get(servico, 0) + 1
            self.gravar(dados)


@contextlib.contextmanager
def execucao(destino, limite=None):
    if _ATUAL.get() is not None:
        yield _ATUAL.get()
        return
    limite = limite_requests() if limite is None else limite
    if not isinstance(limite, int) or isinstance(limite, bool) or limite <= 0:
        raise ValueError("limite exige inteiro positivo")
    dono = Orcamento(Path(destino), limite)
    token = _ATUAL.set(dono)
    try:
        yield dono
    finally:
        _ATUAL.reset(token)


def reservar(servico: str):
    dono = _ATUAL.get()
    if dono is not None:
        dono.reservar(servico)


def contagens():
    dono = _ATUAL.get()
    if dono is None:
        return {}
    with dono.estado() as dados:
        return dict(dados["reservas"])


def concluir():
    dono = _ATUAL.get()
    if dono is not None:
        with dono.estado() as dados:
            dados["concluido"] = True
            dono.gravar(dados)


def geracao(funcao):
    assinatura = inspect.signature(funcao)
    @functools.wraps(funcao)
    def executar(*args, **kwargs):
        from .utils import slugify
        valores = assinatura.bind(*args, **kwargs)
        valores.apply_defaults()
        dry_run = valores.arguments["dry_run"]
        preflight(dry_run)
        if dry_run:
            return funcao(*args, **kwargs)
        from .contrato import perfil_ativo
        tema = valores.arguments["tema"]
        if perfil_ativo().tomadas:
            prep = valores.arguments["prep"]
            if prep is None:
                from .temporada import preparar_geracao
                prep = preparar_geracao()
                valores.arguments["prep"] = prep
            tema = prep.tema
        destino = Path(valores.arguments["out_dir"]) / slugify(tema)
        with execucao(destino):
            resultado = funcao(*valores.args, **valores.kwargs)
            concluir()
            return resultado
    return executar
