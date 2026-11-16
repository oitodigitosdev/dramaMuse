"""Reservas duraveis por request de uma geracao, sem estimar moeda."""
from __future__ import annotations

import copy
import contextlib
import contextvars
import fcntl
import functools
import hashlib
import inspect
import json
import math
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


def preflight(dry_run: bool = False, cache_roteiro: bool = False, cache_julgamento: bool = False, avulso: bool = False) -> None:
    from .llm import tem_chave_roteiro
    from .utils import sem_bearer
    limite_requests()
    timeout = float(os.getenv("DRAMAMUSE_RENDER_TIMEOUT_S", "1200"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("DRAMAMUSE_RENDER_TIMEOUT_S exige numero positivo finito")
    if dry_run:
        return
    necessarios: tuple[str, ...] = ("MINIMAX_API_KEY",) if cache_julgamento else ("MINIMAX_API_KEY", "TYPESAFE_API_KEY")
    if sem_bearer(os.getenv("RUNWARE_API_KEY", "")):
        necessarios = tuple(nome for nome in necessarios if nome != "MINIMAX_API_KEY")
    if avulso:
        necessarios = tuple(nome for nome in necessarios if nome != "MINIMAX_API_KEY") + ("RUNWARE_API_KEY",)
    ausentes = [nome for nome in necessarios
                if not sem_bearer(os.getenv(nome, ""))]
    if not cache_roteiro and not tem_chave_roteiro():
        # qualquer um dos dois providers do roteiro basta (OpenCode Go ou Command Code)
        ausentes += ["COMMANDCODE_API_KEY", "OPENCODE_GO_API_KEY"]
    if ausentes:
        raise RuntimeError("Preflight: " + ", ".join(nome + " ausente" for nome in ausentes))


class Orcamento:
    def __init__(self, destino: Path, limite: int):
        chave = hashlib.sha256(str(destino.resolve()).encode()).hexdigest()
        self.destino = destino.resolve()
        self.pasta = destino.resolve().parent / ".budgets" / chave
        self.limite = limite
        self.lock = self.pasta / "lock"
        self.arquivo = self.pasta / "run.json"

    @contextlib.contextmanager
    def estado(self):
        self.pasta.mkdir(parents=True, exist_ok=True)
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
        if _ATUAL.get().destino != Path(destino).resolve():
            raise RuntimeError("Outro episodio nao pode reutilizar o escopo de orçamento")
        yield _ATUAL.get()
        return
    limite = limite_requests() if limite is None else limite
    if not isinstance(limite, int) or isinstance(limite, bool) or limite <= 0:
        raise ValueError("limite exige inteiro positivo")
    dono = Orcamento(Path(destino), limite)
    dono.pasta.mkdir(parents=True, exist_ok=True)
    with (dono.pasta / "execution.lock").open("a") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Geracao do episodio ja esta em execucao") from None
        token = _ATUAL.set(dono)
        try:
            yield dono
        finally:
            _ATUAL.reset(token)


@contextlib.contextmanager
def operacao(destino, dry_run=False):
    limite_requests()
    if dry_run or _ATUAL.get() is not None:
        yield _ATUAL.get()
        return
    with execucao(destino) as dono:
        yield dono
        concluir()


def ativo(destino=None):
    dono = _ATUAL.get()
    return dono is not None and (destino is None or dono.destino == Path(destino).resolve())


def reservar(servico: str):
    dono = _ATUAL.get()
    if dono is not None:
        dono.reservar(servico)


def contagens():
    dono = _ATUAL.get()
    if dono is None or not dono.arquivo.exists():
        return {}
    with dono.estado() as dados:
        return dict(dados["reservas"])


def concluir():
    dono = _ATUAL.get()
    if dono is not None and dono.arquivo.exists():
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
        roteiro_avulso = valores.arguments.get("roteiro_avulso")
        teto_usd = valores.arguments.get("teto_usd")
        if teto_usd is not None:
            from .estilo_xilogravura import CUSTO_ESTIMADO_USD
            if roteiro_avulso is None or not math.isfinite(teto_usd) or teto_usd < 0:
                raise ValueError("--teto-usd exige avulso e valor finito nao negativo")
            quantidade = sum(len(c.get("imagens") or []) for c in roteiro_avulso.get("cenas", []))
            destino = Path(valores.arguments["out_dir"]) / slugify(valores.arguments["tema"])
            retomada = (destino / "recuperacao.json").is_file()
            if not dry_run and not retomada and quantidade * CUSTO_ESTIMADO_USD > teto_usd + 1e-12:
                raise ValueError("lote de imagens excede --teto-usd estimado")
        from . import temas
        temas.jev_offline(dry_run)
        from .contrato import perfil_ativo
        ct = perfil_ativo()
        tema = valores.arguments["tema"]
        preflight(dry_run, cache_roteiro=True, cache_julgamento=True, avulso=roteiro_avulso is not None)
        if not dry_run and ct.tomadas and roteiro_avulso is None:
            prep = valores.arguments["prep"]
            if prep is None:
                from .temporada import preparar_geracao
                prep = preparar_geracao()
                valores.arguments["prep"] = prep
            tema = prep.tema
        inicial = Path(valores.arguments["out_dir"]) / slugify(tema)
        cache = valores.arguments["reaproveitar"] and (inicial / "roteiro.json").is_file()
        julgamento_cache = False
        if cache and not dry_run:
            from .pipeline import _exigir_jev_para_reaproveitar, _normalizar_roteiro, _exigir_duracao_estimada
            with (inicial / "roteiro.json").open(encoding="utf-8") as f:
                dados_cache = json.load(f)
            _exigir_jev_para_reaproveitar(str(inicial), dados_cache, dry_run=False, somente_cache=True)
            efetivo = _normalizar_roteiro(copy.deepcopy(dados_cache), valores.arguments["tema"])
            _exigir_jev_para_reaproveitar(str(inicial), efetivo, dry_run=False, somente_cache=True)
            _exigir_duracao_estimada(efetivo, ct, "roteiro reaproveitado")
            julgamento_cache = temas.recibo_jev_valido(efetivo.get("jev"), efetivo, False)
        preflight(dry_run, cache_roteiro=cache or roteiro_avulso is not None, cache_julgamento=julgamento_cache, avulso=roteiro_avulso is not None)
        if dry_run:
            return funcao(*args, **kwargs)
        destino = Path(valores.arguments["out_dir"]) / slugify(tema)
        with execucao(destino):
            resultado = funcao(*valores.args, **valores.kwargs)
            concluir()
            return resultado
    return executar
