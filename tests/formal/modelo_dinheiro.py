"""Modelo do dinheiro: o gasto pago sobrevive a queda, adoção e insumo novo.

O BFS cobre sidecar, adoção de staging órfão e invalidação de imagens,
dirigindo as funções reais de `dramamuse.recuperacao` (`registrar_imagem`,
`origem_imagem`, `atualizar_insumos`, `preservar`, `travar_staging`,
`carregar/salvar`) e a decisão real de retomada de
`pipeline._carregar_checkpoint_staging`, sem `recuperacao.executar` (que só
aparece no contraexemplo do TTS em `test_modelo_dinheiro.py`).

O que é espelhado — e conferido contra o fonte — é a restauração do ledger em
`pipeline.rodar_tema` (linhas indicadas em `RESTAURO_CITACOES`): o dict que
`_imagens` passa a `minimax.gerar_imagem` e a `rec.registrar_imagem(custo=...)`.

Fora do escopo deste BFS:
- o ramo `roteiro_avulso` da leitura do ledger (`pipeline.py:847-856`);
- o campo `estimado_usd` (o passo pago do modelo só acumula `real_usd`);
- a janela de queda entre `gerar_imagem` e `registrar_imagem`.

Invariantes (o que o BFS procura em todo estado alcançável):

- D1: todo PNG com recibo válido no staging tem a cobrança no ledger que a
  rodada seguinte lê (`estado["custo_runware"]`); nenhuma mídia paga fica
  "de graça" para o teto depois de queda/adoção.
- D2: o total do ledger é exatamente a soma das entradas por imagem (uma
  imagem não é cobrada duas vezes nem cobrada fora do mapa).
- D3: nenhuma imagem é gerada de novo para o mesmo (hash dos insumos, nome)
  enquanto o recibo dela vale (`pipeline.py:1324-1329`).
- D4: imagem de insumo antigo não sobrevive à invalidação (`atualizar_insumos`):
  recibo presente ⇒ hash gravado é o hash corrente.
"""
from __future__ import annotations

import copy
import json
import math
import os
import shutil
import tempfile
from collections import deque
from dataclasses import dataclass

from dramamuse import pipeline
from dramamuse import recuperacao as rec

MAX_EVENTOS = 4
MAX_ESTADOS = 400
MAX_EXPANSOES = 800
MIN_ESTADOS = 40
IMAGENS = ("imagem-01.png", "imagem-02.png")
CUSTO_POR_IMAGEM = 0.01

# Trechos de `pipeline.rodar_tema` que o modelo espelha (comparados com espaços
# em branco normalizados). Se mudarem, o teste falha e manda sincronizar o
# modelo em vez de verificar uma forma antiga.
RESTAURO_CITACOES = (
    "anterior = estado_anterior.get(\"custo_runware\")\n"
    "if anterior is None:\n"
    "    relatorio_staging = staging + \".custo-runware.json\"",
    "extras[\"custo_runware\"][\"teto_usd\"] = (\n"
    "    min(anterior_teto, teto_usd) if anterior_teto is not None and teto_usd is not None\n"
    "    else anterior_teto if anterior_teto is not None else teto_usd)",
    "for campo in (\"real_usd\", \"estimado_usd\", \"maior_custo_usd\"):\n"
    "    valor = anterior.get(campo, 0.0)\n"
    "    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor < 0:",
    "extras[\"custo_runware\"][\"imagens\"] = anterior[\"imagens\"]",
)


class Violacao(AssertionError):
    def __init__(self, invariante: str, detalhe: str, passos: tuple[str, ...]):
        self.invariante = invariante
        self.detalhe = detalhe
        trace = "\n".join(f"  {i}. {p}" for i, p in enumerate(passos, 1))
        self.contraexemplo = f"{invariante}: {detalhe}\npassos:\n{trace}"
        super().__init__(self.contraexemplo)


@dataclass(frozen=True)
class Snapshot:
    disco: tuple[tuple[str, bytes], ...]
    mtimes: tuple[tuple[str, int], ...]
    staging_nome: str | None
    roteiro: tuple[str, ...]
    custo: tuple[tuple[str, object], ...]
    hash_por_nome: tuple[tuple[str, str], ...]
    cobrancas: tuple[tuple[str, str, float], ...]
    passos: tuple[str, ...]


def _custo_novo(teto: float | None) -> dict:
    return {"teto_usd": teto, "real_usd": 0.0, "estimado_usd": 0.0, "imagens": {}}


def restaurar_custo(estado_anterior: dict | None, staging: str,
                    teto: float | None) -> tuple[dict, str]:
    """Espelha `pipeline.rodar_tema` na leitura do ledger (sem o ramo `roteiro_avulso`)."""
    custo = _custo_novo(teto)
    if not estado_anterior:
        return custo, "novo"
    anterior = estado_anterior.get("custo_runware")
    origem = "sidecar"
    if anterior is None:
        relatorio_staging = staging + ".custo-runware.json"
        if os.path.isfile(relatorio_staging):
            with open(relatorio_staging, encoding="utf-8") as f:
                anterior = json.load(f)
            origem = "relatorio"
    if anterior is None:
        return custo, "ausente"
    anterior_teto = anterior.get("teto_usd")
    custo["teto_usd"] = (
        min(anterior_teto, teto) if anterior_teto is not None and teto is not None
        else anterior_teto if anterior_teto is not None else teto)
    for campo in ("real_usd", "estimado_usd", "maior_custo_usd"):
        valor = anterior.get(campo, 0.0)
        if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor < 0:
            raise RuntimeError("relatorio de custo invalido")
        custo[campo] = valor
    custo["imagens"] = copy.deepcopy(anterior["imagens"])
    return custo, origem


class Modelo:
    def __init__(self, raiz: str, *, iniciar: bool = True):
        self.raiz = raiz
        self.out = os.path.join(raiz, "out")
        os.makedirs(self.out, exist_ok=True)
        self.slug = "ep"
        self.destino = os.path.join(self.out, self.slug)
        self.teto: float | None = 0.05
        self.roteiro = ["fala-v1"]
        self.custo = _custo_novo(self.teto)
        self.hash_por_nome: dict[str, str] = {}
        self.cobrancas: list[tuple[str, str, float]] = []
        self.staging: str | None = None
        self.fd: int | None = None
        self.passos: list[str] = []
        if iniciar:
            self._abrir_rodada()

    # -- snapshots ------------------------------------------------------
    def snapshot(self) -> Snapshot:
        disco = []
        mtimes = []
        for dirpath, _dirs, files in os.walk(self.out):
            for nome in files:
                caminho = os.path.join(dirpath, nome)
                rel = os.path.relpath(caminho, self.out)
                with open(caminho, "rb") as f:
                    disco.append((rel, f.read()))
                mtimes.append((rel, os.stat(caminho).st_mtime_ns))
        disco.sort(key=lambda par: par[0])
        mtimes.sort(key=lambda par: par[0])
        return Snapshot(
            disco=tuple(disco),
            mtimes=tuple(mtimes),
            staging_nome=os.path.basename(self.staging) if self.staging else None,
            roteiro=tuple(self.roteiro),
            custo=tuple(sorted(copy.deepcopy(self.custo).items())),
            hash_por_nome=tuple(sorted(self.hash_por_nome.items())),
            cobrancas=tuple(self.cobrancas),
            passos=tuple(self.passos),
        )

    @classmethod
    def restaurar(cls, raiz: str, snap: Snapshot) -> "Modelo":
        modelo = cls(raiz, iniciar=False)
        for nome in os.listdir(modelo.out):
            caminho = os.path.join(modelo.out, nome)
            if os.path.isdir(caminho) and not os.path.islink(caminho):
                shutil.rmtree(caminho)
            else:
                os.unlink(caminho)
        mtimes = dict(snap.mtimes)
        for rel, dados in snap.disco:
            destino = os.path.join(modelo.out, rel)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            with open(destino, "wb") as f:
                f.write(dados)
            ns = mtimes.get(rel)
            if ns is not None:
                os.utime(destino, ns=(ns, ns))
        modelo.roteiro = list(snap.roteiro)
        modelo.custo = copy.deepcopy(dict(snap.custo))
        modelo.hash_por_nome = dict(snap.hash_por_nome)
        modelo.cobrancas = list(snap.cobrancas)
        modelo.passos = list(snap.passos)
        modelo.staging = (os.path.join(modelo.out, snap.staging_nome)
                          if snap.staging_nome else None)
        if modelo.staging:
            modelo.fd = rec.travar_staging(modelo.staging)
        return modelo

    # -- utilidades -----------------------------------------------------
    def fechar(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def insumos(self) -> dict:
        return {"imagens": [self.roteiro, "prompt", self.teto is not None]}

    def estado(self) -> dict:
        assert self.staging is not None
        return rec.carregar(self.staging)

    def _anotar(self, texto: str) -> None:
        self.passos.append(texto)

    def _hash(self) -> str:
        return self.estado().get("hash_insumos", {}).get("imagens", "sem-hash")

    def _abrir_rodada(self) -> None:
        self.staging = tempfile.mkdtemp(dir=self.out, prefix=f".{self.slug}.staging-")
        self.fd = rec.travar_staging(self.staging)
        estado = pipeline._carregar_checkpoint_staging(
            self.out, self.slug, self.destino, self.staging, pronto=False)
        self.custo, origem = restaurar_custo(estado, self.staging, self.teto)
        rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())
        if self.hash_por_nome:
            # Adoção copiou a mídia; o hash de cada nome vem do recibo no staging.
            for nome in IMAGENS:
                if rec.origem_imagem(self.staging, nome) is not None:
                    self.hash_por_nome.setdefault(nome, self._hash())
        self._anotar(f"rodada:abrir (ledger={origem})")
        self._conferir()

    def _conferir(self) -> None:
        atual = self._hash()
        for nome in IMAGENS:
            tem_recibo = rec.origem_imagem(self.staging, nome) is not None
            if not tem_recibo:
                continue
            if nome not in self.custo["imagens"]:
                raise Violacao(
                    "D1",
                    f"{nome} tem recibo válido e não aparece em custo_runware"
                    f".imagens={sorted(self.custo['imagens'])}; a retomada ficaria sem "
                    "o gasto dessa imagem (teto contornável)",
                    tuple(self.passos))
            gravado = self.hash_por_nome.get(nome)
            if gravado is not None and gravado != atual:
                raise Violacao(
                    "D4",
                    f"{nome} de insumo {gravado[:12]} sobreviveu com o hash corrente "
                    f"{atual[:12]}; mídia de insumos diferentes seria reusada",
                    tuple(self.passos))
        # D2: o total persistido é a soma dos passos pagos, mesmo quando a mesma
        # imagem é cobrada de novo depois de o insumo mudar (o mapa por nome é
        # sobrescrito; o total não).
        total = round(float(self.custo["real_usd"]) + float(self.custo["estimado_usd"]), 9)
        pago = round(sum(valor for _, _, valor in self.cobrancas), 9)
        if abs(total - pago) > 1e-9:
            raise Violacao(
                "D2",
                f"ledger total {total} != soma dos passos pagos {pago} "
                f"(custo_runware perdeu/dobrou cobrança)",
                tuple(self.passos))
        vistos = set()
        for hash_insumos, nome, _valor in self.cobrancas:
            chave = (hash_insumos, nome)
            if chave in vistos:
                raise Violacao(
                    "D3", f"{nome} pagou 2x com o mesmo insumo {hash_insumos[:12]}",
                    tuple(self.passos))
            vistos.add(chave)

    # -- o passo pago, com o portão real de `_imagens` -------------------
    def pagar(self, nome: str) -> bool:
        """Gera (cobra) ou reusa, como `pipeline._imagens:1321-1340`.

        O portão `origem_imagem` e o teto (`minimax._gerar_runware:133-139`) são
        reais; a prova unitária do teto fica em `tests/test_runware_imagem.py`.
        """
        if rec.origem_imagem(self.staging, nome) is not None:
            self._anotar(f"reusa:{nome} (recibo válido, sem cobrar)")
            return False
        chave = (self._hash(), nome)
        real = float(self.custo["real_usd"]) + CUSTO_POR_IMAGEM
        if self.custo["teto_usd"] is not None and real > float(self.custo["teto_usd"]) + 1e-12:
            self._anotar(f"recusa:{nome} (teto atingido; nenhuma chamada paga)")
            return False
        self.custo["real_usd"] = round(real, 9)
        self.custo["imagens"][nome] = {"real_usd": CUSTO_POR_IMAGEM, "estimado_usd": 0.0}
        self.cobrancas.append((*chave, CUSTO_POR_IMAGEM))
        self.hash_por_nome[nome] = self._hash()
        with open(os.path.join(self.staging, nome), "wb") as f:
            f.write(b"png-" + self._hash().encode() + b"-" + nome.encode())
        rec.registrar_imagem(self.staging, nome, "runware", custo=self.custo)
        self._anotar(f"paga:{nome} {CUSTO_POR_IMAGEM}")
        return True

    # -- eventos --------------------------------------------------------
    def eventos(self) -> list[str]:
        estado = self.estado()
        nomes: list[str] = []
        if self.proxima() is not None:
            nomes.append("pagar")
        if any(rec.origem_imagem(self.staging, nome) is not None for nome in IMAGENS):
            nomes.append("queda")
        if not estado.get("esgotada"):
            nomes.append("falha")
        if self.roteiro == ["fala-v1"]:
            nomes.append("mudar_roteiro")
        return nomes

    def proxima(self) -> str | None:
        for nome in IMAGENS:
            if rec.origem_imagem(self.staging, nome) is None:
                return nome
        return None

    def aplicar(self, evento: str) -> None:
        if evento not in self.eventos():
            raise AssertionError(f"evento indisponível agora: {evento}")
        getattr(self, f"evento_{evento}")()

    def evento_pagar(self) -> None:
        nome = self.proxima()
        assert nome is not None
        self.pagar(nome)
        self._conferir()

    def _proximo_orfao(self) -> str:
        indice = 1
        while True:
            caminho = os.path.join(self.out, f".{self.slug}.staging-orfao-{indice:02d}")
            if not os.path.exists(caminho):
                return caminho
            indice += 1

    def evento_queda(self) -> None:
        """SIGKILL: o processo morre com o ledger só em memória; o sidecar fica."""
        assert self.staging is not None
        self.fechar()
        orfao = self._proximo_orfao()
        os.replace(self.staging, orfao)
        self.staging = None
        self._anotar("queda:os._exit (ledger em memória perdido)")
        self._abrir_rodada()

    def evento_falha(self) -> None:
        """Caminho `except BaseException` de `rodar_tema:873-887` (report + preservar)."""
        custos = copy.deepcopy(self.custo)
        if custos["real_usd"] or custos["estimado_usd"]:
            relatorio = os.path.join(
                self.out, os.path.basename(self.staging) + ".custo-runware.json")
            with open(relatorio, "w", encoding="utf-8") as f:
                json.dump(custos, f, ensure_ascii=False, indent=2)
        if os.path.isfile(rec.caminho(self.staging)) or custos["real_usd"] or custos["estimado_usd"]:
            estado = rec.carregar(self.staging)
            estado["custo_runware"] = custos
            rec.salvar(self.staging, estado)
        rec.preservar(self.staging, self.destino, None)
        self.fechar()
        shutil.rmtree(self.staging, ignore_errors=True)
        self.staging = None
        self._anotar("falha:except (report + preservar)")
        self._abrir_rodada()

    def evento_mudar_roteiro(self) -> None:
        self.roteiro = ["fala-v2"]
        antes = self._hash()
        rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())
        # Só o que ainda existe no disco conta; a invalidação real apaga o resto.
        self.hash_por_nome = {
            nome: digest for nome, digest in self.hash_por_nome.items()
            if os.path.isfile(os.path.join(self.staging, nome))}
        self._anotar(f"insumo:{antes[:12]}->{self._hash()[:12]}")
        self._conferir()


def assinatura(snap: Snapshot) -> tuple:
    ledger = tuple(sorted(
        (nome, round(float(dados.get("real_usd", 0.0)), 9),
         round(float(dados.get("estimado_usd", 0.0)), 9))
        for nome, dados in dict(snap.custo)["imagens"].items()))
    return (snap.disco, snap.staging_nome, snap.roteiro, ledger, snap.hash_por_nome)


def explorar(raiz: str) -> tuple[set[tuple], set[str], int]:
    inicial = Modelo(raiz)
    try:
        base = inicial.snapshot()
        sig0 = assinatura(base)
        disponiveis = inicial.eventos()
    finally:
        inicial.fechar()
    vistos: set[tuple] = {sig0}
    fila: deque[tuple[Snapshot, list[str], int]] = deque([(base, disponiveis, 0)])
    eventos: set[str] = set()
    expansoes = 0
    while fila:
        snap, nomes, profundidade = fila.popleft()
        if profundidade >= MAX_EVENTOS:
            continue
        for nome in nomes:
            expansoes += 1
            if expansoes > MAX_EXPANSOES:
                raise AssertionError(f"BFS passou de MAX_EXPANSOES={MAX_EXPANSOES}")
            filho = Modelo.restaurar(raiz, snap)
            try:
                filho.aplicar(nome)
                eventos.add(nome)
                novo = filho.snapshot()
                sig = assinatura(novo)
                if sig not in vistos:
                    vistos.add(sig)
                    if len(vistos) > MAX_ESTADOS:
                        raise AssertionError(
                            f"BFS passou de MAX_ESTADOS={MAX_ESTADOS}; ajuste os bounds")
                    fila.append((novo, filho.eventos(), profundidade + 1))
            finally:
                filho.fechar()
    return vistos, eventos, expansoes
