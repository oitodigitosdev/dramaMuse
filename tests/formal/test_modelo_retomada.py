"""Modelo explícito da retomada por etapa: BFS no pytest, sem rede.

Cada evento dirige as funções reais de `dramamuse.recuperacao` numa pasta tmp
(produtores falsos gravam `recuperacao.ARTEFATOS` e anotam gasto por
(etapa, hash dos insumos, item)). Em vez de clonar pastas no disco a cada
expansão, o BFS materializa um único diretório de trabalho a partir de
snapshots leves em memória e deduplica pela assinatura canônica do estado.

O modelo não substitui os testes de custo da Runware (teto/orçamento): ele
prova que a retomada não paga a mesma mídia duas vezes, não que o provedor
cobra o valor certo.
"""
from __future__ import annotations

import fnmatch
import hashlib
import inspect
import json
import os
import shutil
import tempfile
import textwrap
import time
from collections import deque
from dataclasses import dataclass

import pytest

from dramamuse import pipeline, recuperacao as rec

MAX_EVENTOS = 4
MAX_ESTADOS = 1500
MAX_EXPANSOES = 2500
MIN_ESTADOS = 300  # canário: se o BFS colapsar abaixo disso, a cobertura sumiu
IMAGENS_ESPERADAS = ("imagem-01.png", "imagem-02.png")

EVENTOS_DOCUMENTADOS = {
    "falha_antes_etapas": "pipeline.rodar_tema:869-870 (except só grava sidecar com checkpoint/custo)",
    "avancar": "pipeline.py:1203/1344/1372/1403 -> recuperacao.executar",
    "falha_passageira": "recuperacao.executar:244-255 (retenta no mesmo job)",
    "falha_continua": "recuperacao.registrar_falha:190-193 (esgota no teto)",
    "falha_permanente": "recuperacao.executar:246-247 (Permanente sobe direto)",
    "queda": "pipeline.rodar_tema:862-875 (sem except) + _carregar_checkpoint_staging:764",
    "queda_meio_imagens": "pipeline._imagens:1321-1341 + _carregar_checkpoint_staging:764",
    "dois_orfaos_insumos_diferentes": "recuperacao._selecionar_checkpoint + _carregar_checkpoint_staging:764",
    "insumo_muda_roteiro": "recuperacao.atualizar_insumos:132-140",
    "insumo_muda_voz": "recuperacao.atualizar_insumos:134-140",
    "insumo_muda_prompt": "recuperacao.atualizar_insumos:134-140",
    "insumo_igual": "recuperacao.atualizar_insumos:132-135",
    "sidecar_sem_hash": "recuperacao.atualizar_insumos:121/132 (PR #131)",
    "alterar_audio": "recuperacao.pode_pular:202-207 + _hashes_audio:146",
    "png_alterado": "recuperacao.origem_imagem:211-218 + pipeline.py:1168-1179",
    "png_apagado": "recuperacao.origem_imagem:211-218 + pipeline.py:1168-1179",
    "tentar_apos_esgotada": "recuperacao.executar:239-241 (nada gasta)",
}

EVENTOS_UNICO_USO = frozenset({
    "queda_meio_imagens",
    "dois_orfaos_insumos_diferentes",
    "insumo_muda_roteiro",
    "insumo_muda_voz",
    "insumo_muda_prompt",
    "sidecar_sem_hash",
    "alterar_audio",
    "png_alterado",
    "png_apagado",
})


def _sha_bytes(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _sha(caminho: str) -> str:
    with open(caminho, "rb") as arquivo:
        return _sha_bytes(arquivo.read())


def _etapa_do_arquivo(nome: str) -> str | None:
    for etapa, padroes in rec.ARTEFATOS.items():
        if any(fnmatch.fnmatchcase(nome, padrao) for padrao in padroes):
            return etapa
    return None


@dataclass(frozen=True)
class Passo:
    evento: str
    citacao: str


@dataclass(frozen=True)
class Snapshot:
    disco: tuple[tuple[str, bytes], ...]
    roteiro: tuple[str, ...]
    voz: str
    prompt: str
    passos: tuple[Passo, ...]
    pagos_validos: frozenset[tuple[str, str, str]]
    usados: frozenset[str]
    esgotada_ativa: str | None
    chamadas_tts: int
    chamadas_imagens: int
    chamadas_legendas: int
    chamadas_render: int


class Violacao(AssertionError):
    def __init__(self, invariante: str, detalhe: str, modelo: "Modelo"):
        self.invariante = invariante
        self.detalhe = detalhe
        trace = "\n".join(
            f"  {indice}. {passo.evento} -> {passo.citacao}"
            for indice, passo in enumerate(modelo.passos, 1))
        self.contraexemplo = f"{invariante}: {detalhe}\npassos:\n{trace}"
        super().__init__(self.contraexemplo)


class GuardaDePassos(rec.Permanente):
    """O produtor do modelo recusou ir além do teto (mutação em laço)."""


class Modelo:
    def __init__(self, raiz: str, *, iniciar: bool = True):
        self.raiz = raiz
        self.out = os.path.join(raiz, "out")
        os.makedirs(self.out, exist_ok=True)
        self.slug = "ep"
        self.destino = os.path.join(self.out, self.slug)
        self.staging_nome = f".{self.slug}.staging-ativa"
        self.staging: str | None = os.path.join(self.out, self.staging_nome)
        self.fd: int | None = None
        self.roteiro: list[str] = ["fala-v1"]
        self.voz = "voz-v1"
        self.prompt = "prompt-v1"
        self.passos: list[Passo] = []
        self.pagos_validos: set[tuple[str, str, str]] = set()
        self.gastos: list[tuple[str, str, str]] = []
        self.usados: set[str] = set()
        self.chamadas = {etapa: 0 for etapa in rec.ETAPAS}
        self.guarda: tuple[str, int] | None = None
        self.gasto_apos_esgotada: str | None = None
        self.pagamento_duplicado: tuple[str, str, str] | None = None
        self.esgotada_ativa: str | None = None
        self.queda_paga: list[tuple[str, str, str]] = []
        self.queda_orfao: str | None = None
        self.casos_abertura: set[str] = set()
        if iniciar:
            self.abrir_rodada()

    # -- snapshots em memória sobre um único workdir ---------------------
    def snapshot(self) -> Snapshot:
        arquivos: list[tuple[str, bytes]] = []
        for entry in os.scandir(self.out):
            if entry.is_dir(follow_symlinks=False):
                prefix = entry.name
                for arq in os.scandir(entry.path):
                    if arq.is_file(follow_symlinks=False):
                        with open(arq.path, "rb") as arquivo:
                            arquivos.append((f"{prefix}/{arq.name}", arquivo.read()))
            elif entry.is_file(follow_symlinks=False):
                with open(entry.path, "rb") as arquivo:
                    arquivos.append((entry.name, arquivo.read()))
        arquivos.sort(key=lambda par: par[0])
        return Snapshot(
            disco=tuple(arquivos),
            roteiro=tuple(self.roteiro),
            voz=self.voz,
            prompt=self.prompt,
            passos=tuple(self.passos),
            pagos_validos=frozenset(self.pagos_validos),
            usados=frozenset(self.usados),
            esgotada_ativa=self.esgotada_ativa,
            chamadas_tts=self.chamadas["tts"],
            chamadas_imagens=self.chamadas["imagens"],
            chamadas_legendas=self.chamadas["legendas"],
            chamadas_render=self.chamadas["render"],
        )

    @classmethod
    def restaurar(cls, raiz: str, snap: Snapshot) -> "Modelo":
        modelo = cls(raiz, iniciar=False)
        for entry in os.scandir(modelo.out):
            if entry.is_dir(follow_symlinks=False):
                if entry.name == modelo.staging_nome:
                    for arq in os.scandir(entry.path):
                        if arq.is_dir(follow_symlinks=False):
                            shutil.rmtree(arq.path)
                        else:
                            os.unlink(arq.path)
                else:
                    shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)
        criados: set[str] = set()
        for rel, dados in snap.disco:
            sub = os.path.dirname(rel)
            if sub and sub not in criados:
                os.makedirs(os.path.join(modelo.out, sub), exist_ok=True)
                criados.add(sub)
            with open(os.path.join(modelo.out, rel), "wb") as arquivo:
                arquivo.write(dados)
        os.makedirs(modelo.staging, exist_ok=True)
        modelo.fd = rec.travar_staging(modelo.staging)
        modelo.roteiro = list(snap.roteiro)
        modelo.voz = snap.voz
        modelo.prompt = snap.prompt
        modelo.passos = list(snap.passos)
        modelo.pagos_validos = set(snap.pagos_validos)
        modelo.usados = set(snap.usados)
        modelo.esgotada_ativa = snap.esgotada_ativa
        modelo.chamadas = {
            "tts": snap.chamadas_tts,
            "imagens": snap.chamadas_imagens,
            "legendas": snap.chamadas_legendas,
            "render": snap.chamadas_render,
        }
        return modelo

    # -- infraestrutura -------------------------------------------------
    def _anotar(self, nome: str, citacao: str) -> None:
        self.passos.append(Passo(nome, citacao))

    def _escrever(self, nome: str, texto: str) -> None:
        assert self.staging is not None
        with open(os.path.join(self.staging, nome), "wb") as arquivo:
            arquivo.write(texto.encode("utf-8"))

    def _estado(self) -> dict:
        assert self.staging is not None
        return rec.carregar(self.staging)

    def _fechar_fd(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def fechar(self) -> None:
        self._fechar_fd()

    def insumos(self) -> dict:
        return {
            "tts": [self.roteiro, self.voz],
            "imagens": [self.prompt, self.roteiro],
            "legendas": ["marcas-v1"],
        }

    def _garantir_insumos(self) -> None:
        assert self.staging is not None
        if not os.path.isfile(rec.caminho(self.staging)):
            rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())

    def assinatura(self, disco: tuple[tuple[str, bytes], ...]) -> tuple:
        staging_files: list[tuple[str, str]] = []
        destino_files: list[tuple[str, str]] = []
        orfaos: dict[str, list[tuple[str, str]]] = {}
        for rel, dados in disco:
            digest = _sha_bytes(dados)
            pasta, _, arq = rel.partition("/")
            if pasta == self.staging_nome:
                staging_files.append((arq, digest))
            elif pasta == self.slug:
                destino_files.append((arq, digest))
            elif ".staging-" in pasta:
                orfaos.setdefault(pasta, []).append((arq, digest))
        orfaos_norm = tuple(sorted(tuple(itens) for itens in orfaos.values()))
        return (
            tuple(staging_files),
            tuple(destino_files),
            orfaos_norm,
            tuple(self.roteiro),
            self.voz,
            self.prompt,
            tuple(sorted(self.pagos_validos)),
            tuple(sorted(self.usados)),
            self.esgotada_ativa,
            self.guarda,
            self.gasto_apos_esgotada,
            self.pagamento_duplicado,
        )

    # -- rodada (pipeline.rodar_tema + _gerar_episodio) -----------------
    def abrir_rodada(self) -> None:
        self._anotar(
            "rodada:abrir",
            "pipeline._carregar_checkpoint_staging:764-776 + rodar_tema:820-830")
        self.staging = os.path.join(self.out, self.staging_nome)
        os.makedirs(self.staging, exist_ok=True)
        self.fd = rec.travar_staging(self.staging)
        destino_tem_checkpoint = os.path.isfile(rec.caminho(self.destino))
        orfao_escolhido, _ = rec._escolher_orfao_para_retomada(
            self.out, self.slug, self.destino, excluir=self.staging)
        estado = pipeline._carregar_checkpoint_staging(
            self.out, self.slug, self.destino, self.staging, pronto=False)
        if destino_tem_checkpoint and orfao_escolhido is not None:
            self.casos_abertura.add("destino_com_orfao_mais_avancado")
        if estado is not None:
            rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())
        self._conferir_r5()

    def _terminar_rodada(self) -> None:
        assert self.staging is not None
        rec.preservar(self.staging, self.destino, None)
        self._fechar_fd()
        shutil.rmtree(self.staging, ignore_errors=True)
        self.staging = None
        self.abrir_rodada()

    def _proximo_orfao(self) -> str:
        indice = 1
        while True:
            caminho = os.path.join(self.out, f".{self.slug}.staging-orfao-{indice:02d}")
            if not os.path.exists(caminho):
                return caminho
            indice += 1

    def proxima(self, estado: dict | None = None) -> str | None:
        if estado is None:
            estado = self._estado()
        if estado.get("esgotada"):
            return None
        for etapa in rec.ETAPAS:
            if not rec.pode_pular(self.staging, etapa):
                return etapa
        return None

    # -- produtores falsos (o que as etapas pagas fariam) ----------------
    def _hash(self, etapa: str) -> str:
        return self._estado().get("hash_insumos", {}).get(etapa, etapa)

    def _gastar(self, etapa: str, item: str) -> None:
        assert self.staging is not None
        chave = (etapa, self._hash(etapa), item)
        if chave in self.pagos_validos and self.pagamento_duplicado is None:
            self.pagamento_duplicado = chave
        self.pagos_validos.add(chave)
        self.gastos.append(chave)

    def _gerar_imagem(self, nome: str) -> None:
        assert self.staging is not None
        if rec.origem_imagem(self.staging, nome) is not None:
            return
        self._gastar("imagens", nome)
        self._escrever(nome, f"imagens:{self._hash('imagens')}:{nome}")
        rec.registrar_imagem(self.staging, nome, "falso")

    def _insumo_fala(self, indice: int) -> str:
        """Insumo da cena como `tts._insumo_fala`: texto e voz que vão na chamada."""
        return rec.impressao([self.roteiro[indice - 1], self.voz])

    def _gerar_fala(self, indice: int) -> None:
        """Cena paga: recibo gravado na hora, como `tts._sintetizar_gemini`."""
        assert self.staging is not None
        nome = f"fala-{indice:02d}.mp3"
        insumo = self._insumo_fala(indice)
        if rec.fala_reaproveitavel(self.staging, nome, insumo) is not None:
            return
        self._gastar("tts", nome)
        self._escrever(nome, f"tts:{insumo}:{nome}")
        rec.registrar_fala(self.staging, nome, insumo)

    def _gerar(self, etapa: str) -> dict:
        if etapa == "tts":
            for indice in range(1, len(self.roteiro) + 1):
                self._gerar_fala(indice)
            self._escrever(
                "narracao.mp3", f"tts:{self._hash('tts')}:narracao.mp3")
            return {"audio": "narracao.mp3", "durs": [2.0]}
        if etapa == "imagens":
            for nome in IMAGENS_ESPERADAS:
                self._gerar_imagem(nome)
            return {"imagens": list(IMAGENS_ESPERADAS),
                    "origens": ["falso"] * len(IMAGENS_ESPERADAS)}
        if etapa == "legendas":
            self._escrever("legendas.srt", "1\n")
            self._escrever("legendas.ass", "Dialogue:\n")
            return {"srt": "legendas.srt", "ass": "legendas.ass"}
        if etapa == "render":
            self._escrever("short.mp4", "mp4")
            return {"mp4": "short.mp4"}
        raise AssertionError(f"etapa desconhecida: {etapa}")

    def _produtor(self, etapa: str, *, falhas: int = 0, continuo: bool = False):
        tentativas = {"n": 0}

        def produzir():
            if self.esgotada_ativa:
                self.gasto_apos_esgotada = etapa
                raise GuardaDePassos(f"gastou apos esgotada em {etapa}")
            self.chamadas[etapa] += 1
            tentativas["n"] += 1
            if tentativas["n"] > rec.TETO[etapa] + 2:
                self.guarda = (etapa, tentativas["n"])
                raise GuardaDePassos(
                    f"{etapa} chamada {tentativas['n']}x > teto {rec.TETO[etapa]}")
            if continuo or tentativas["n"] <= falhas:
                if etapa == "imagens" and tentativas["n"] == 1:
                    self._gerar_imagem("imagem-01.png")
                raise RuntimeError(f"falha passageira em {etapa}")
            return self._gerar(etapa)

        return produzir

    def _executar(self, etapa: str, *, falhas: int = 0, continuo: bool = False):
        self._garantir_insumos()
        if etapa == "imagens":
            self._conferir_as_imagens()
        try:
            return rec.executar(self.staging, etapa,
                                self._produtor(etapa, falhas=falhas, continuo=continuo))
        except rec.Esgotada:
            self._anotar(f"esgotada:{etapa}", "recuperacao.executar:239-241 + registrar_falha:190")
            self._terminar_rodada()
            return None

    # -- eventos ---------------------------------------------------------
    def eventos_disponiveis(self) -> list[str]:
        assert self.staging is not None
        estado = self._estado()
        nomes: list[str] = []
        if not os.path.isfile(rec.caminho(self.staging)):
            nomes.append("falha_antes_etapas")
        etapa = self.proxima(estado)
        if etapa is not None:
            nomes.extend(("avancar", "falha_continua", "falha_permanente"))
            if (estado["tentativas"][etapa] < 2
                    and estado["tentativas"][etapa] + 1 < rec.TETO[etapa]):
                nomes.append("falha_passageira")
            if etapa in ("tts", "imagens"):
                nomes.append("queda")
            if etapa == "imagens" and "queda_meio_imagens" not in self.usados:
                nomes.append("queda_meio_imagens")
        if estado.get("esgotada"):
            nomes.append("tentar_apos_esgotada")
        if ("insumo_muda_roteiro" not in self.usados
                and "tts" in estado["concluidas"]
                and "imagens" in estado["concluidas"]):
            nomes.append("insumo_muda_roteiro")
        if ("dois_orfaos_insumos_diferentes" not in self.usados
                and not estado.get("esgotada")
                and self.roteiro == ["fala-v1"]
                and "tts" in estado["concluidas"]
                and "imagens" in estado["concluidas"]):
            nomes.append("dois_orfaos_insumos_diferentes")
        if "insumo_muda_voz" not in self.usados and "tts" in estado["concluidas"]:
            nomes.append("insumo_muda_voz")
        if "insumo_muda_prompt" not in self.usados and "imagens" in estado["concluidas"]:
            nomes.append("insumo_muda_prompt")
        if "tts" in estado["concluidas"]:
            nomes.append("insumo_igual")
        if "sidecar_sem_hash" not in self.usados and "imagens" in estado["concluidas"]:
            nomes.append("sidecar_sem_hash")
        if "alterar_audio" not in self.usados and os.path.isfile(
                os.path.join(self.staging, "narracao.mp3")):
            nomes.append("alterar_audio")
        if "png_alterado" not in self.usados and self._imagens_no_disco():
            nomes.append("png_alterado")
        if ("png_apagado" not in self.usados
                and "imagens" in estado["concluidas"]
                and os.path.isfile(os.path.join(self.staging, IMAGENS_ESPERADAS[0]))):
            nomes.append("png_apagado")
        return nomes

    def aplicar(self, evento: str) -> None:
        if evento not in self.eventos_disponiveis():
            raise AssertionError(f"evento indisponível agora: {evento}")
        if evento in EVENTOS_UNICO_USO:
            self.usados.add(evento)
        self._anotar(evento, EVENTOS_DOCUMENTADOS[evento])
        getattr(self, f"evento_{evento}")()
        self._conferir_r1()
        self._conferir_r2()
        self._conferir_r3()

    def _imagens_no_disco(self) -> list[str]:
        assert self.staging is not None
        return sorted(
            nome for nome in os.listdir(self.staging)
            if fnmatch.fnmatchcase(nome, "imagem-*.png"))

    def _conferir_as_imagens(self) -> None:
        """Portão do pipeline com tomadas antes de `_imagens` (pipeline.py:1168-1179)."""
        estado = self._estado()
        if "imagens" not in estado["concluidas"]:
            return
        if any(rec.origem_imagem(self.staging, nome) is None
               for nome in IMAGENS_ESPERADAS):
            estado["concluidas"].remove("imagens")
            estado["saidas"].pop("imagens", None)
            rec.invalidar_dependentes(self.staging, "imagens", estado)
            rec.salvar(self.staging, estado)

    def evento_falha_antes_etapas(self) -> None:
        assert self.staging is not None
        # pipeline.rodar_tema:795-796 grava o sidecar no destino só com checkpoint
        # ou custo anterior; falha no roteiro/Jev não tem nenhum dos dois.
        rec.preservar(self.staging, self.destino, None)
        self._fechar_fd()
        shutil.rmtree(self.staging, ignore_errors=True)
        self.staging = None
        if os.path.isfile(rec.caminho(self.destino)):
            raise Violacao(
                "R4",
                "falha antes das etapas pagas gravou recuperacao.json no destino",
                self)
        self.abrir_rodada()

    def evento_avancar(self) -> None:
        etapa = self.proxima()
        assert etapa is not None
        self._executar(etapa)

    def evento_falha_passageira(self) -> None:
        etapa = self.proxima()
        assert etapa is not None
        try:
            self._executar(etapa, falhas=1)
        except RuntimeError as erro:
            raise Violacao(
                "R3",
                f"falha passageira em {etapa} propagou na 1ª tentativa em vez de "
                f"retentar na mesma chamada ({erro})", self) from erro
        if etapa not in self._estado()["concluidas"]:
            raise Violacao(
                "R3",
                f"falha passageira em {etapa} não concluiu a etapa na mesma chamada",
                self)

    def evento_falha_continua(self) -> None:
        etapa = self.proxima()
        assert etapa is not None
        try:
            self._executar(etapa, continuo=True)
        except GuardaDePassos:
            return
        estado = self._estado()
        if estado.get("esgotada") != etapa:
            raise Violacao(
                "R3",
                f"falha contínua em {etapa} terminou sem gravar esgotada={etapa} "
                f"no checkpoint (esgotada={estado.get('esgotada')!r}, "
                f"tentativas={estado['tentativas'].get(etapa)})", self)

    def evento_falha_permanente(self) -> None:
        etapa = self.proxima()
        assert etapa is not None
        self._garantir_insumos()

        def permanente():
            raise rec.Permanente(f"contrato recusou {etapa}")

        try:
            rec.executar(self.staging, etapa, permanente)
        except rec.Permanente:
            self._terminar_rodada()

    def _pagos_no_staging(self, pasta: str) -> list[tuple[str, str, str]]:
        ativos = []
        for etapa, h_insumos, item in sorted(self.pagos_validos):
            if etapa == "tts" and rec.pode_pular(pasta, "tts"):
                ativos.append((etapa, h_insumos, item))
            elif etapa == "imagens" and rec.origem_imagem(pasta, item) is not None:
                ativos.append((etapa, h_insumos, item))
        return ativos

    def evento_queda(self) -> None:
        etapa = self.proxima()
        assert etapa is not None
        self._executar(etapa)
        assert self.staging is not None
        self.queda_paga = self._pagos_no_staging(self.staging)
        self._fechar_fd()
        self.queda_orfao = self._proximo_orfao()
        os.replace(self.staging, self.queda_orfao)
        self.staging = None
        self.abrir_rodada()

    def evento_queda_meio_imagens(self) -> None:
        self._garantir_insumos()
        self._gerar_imagem("imagem-01.png")
        assert self.staging is not None
        self.queda_paga = self._pagos_no_staging(self.staging)
        self._fechar_fd()
        self.queda_orfao = self._proximo_orfao()
        os.replace(self.staging, self.queda_orfao)
        self.staging = None
        self.abrir_rodada()

    def evento_dois_orfaos_insumos_diferentes(self) -> None:
        assert self.staging is not None
        # 1) Órfão velho (fala-v1, tts+imagens concluídas, mtime antigo).
        self._fechar_fd()
        orf_velho = self._proximo_orfao()
        os.replace(self.staging, orf_velho)
        os.utime(rec.caminho(orf_velho), (100.0, 100.0))

        # 2) Destino com roteiro novo (fala-v2, 0 etapas, mtime intermediário).
        self.roteiro = ["fala-v2"]
        self.pagos_validos = set()
        os.makedirs(self.destino, exist_ok=True)
        rec.salvar(self.destino, rec.novo())
        rec.atualizar_insumos(self.destino, self.roteiro, self.insumos())
        os.utime(rec.caminho(self.destino), (200.0, 200.0))

        # 3) Órfão novo (fala-v2, tts pago, mtime mais recente) após queda sem except.
        self.staging = os.path.join(self.out, self.staging_nome)
        os.makedirs(self.staging, exist_ok=True)
        self.fd = rec.travar_staging(self.staging)
        rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())
        self._executar("tts")
        self.queda_paga = self._pagos_no_staging(self.staging)
        self._fechar_fd()
        orf_novo = self._proximo_orfao()
        os.replace(self.staging, orf_novo)
        os.utime(rec.caminho(orf_novo), (300.0, 300.0))
        self.queda_orfao = orf_novo
        self.staging = None

        # 4) Nova rodada deve escolher `orf_novo` e preservar o TTS pago de fala-v2 (R5).
        self.abrir_rodada()

    def _mudar_insumo(self, alterar, removidos: set[str]) -> None:
        antes = self._estado()
        antes_arquivos = {
            nome: _sha(os.path.join(self.staging, nome))
            for nome in os.listdir(self.staging) if nome != rec.ARQUIVO}
        alterar()
        rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())
        for etapa in removidos:
            self.pagos_validos = {
                chave for chave in self.pagos_validos if chave[0] != etapa}
        self._conferir_r6(removidos, antes, antes_arquivos)

    def evento_insumo_muda_roteiro(self) -> None:
        self._mudar_insumo(
            lambda: setattr(self, "roteiro", ["fala-v2"]),
            {"tts", "imagens", "legendas", "render"})

    def evento_insumo_muda_voz(self) -> None:
        self._mudar_insumo(lambda: setattr(self, "voz", "voz-v2"),
                           {"tts", "legendas", "render"})

    def evento_insumo_muda_prompt(self) -> None:
        self._mudar_insumo(lambda: setattr(self, "prompt", "prompt-v2"),
                           {"imagens", "render"})

    def evento_insumo_igual(self) -> None:
        antes = self._estado()
        antes_arquivos = {
            nome: _sha(os.path.join(self.staging, nome))
            for nome in os.listdir(self.staging) if nome != rec.ARQUIVO}
        rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())
        self._conferir_r6(set(), antes, antes_arquivos)

    def evento_sidecar_sem_hash(self) -> None:
        estado = self._estado()
        estado.pop("hash_roteiro", None)
        estado.pop("hash_insumos", None)
        rec.salvar(self.staging, estado)
        rec.atualizar_insumos(self.staging, self.roteiro, self.insumos())

    def evento_alterar_audio(self) -> None:
        # narracao.mp3 é derivada; as falas pagas continuam com recibo válido.
        self._escrever("narracao.mp3", "audio trocado no disco")

    def evento_png_alterado(self) -> None:
        nome = self._imagens_no_disco()[0]
        self._escrever(nome, "png trocado no disco")
        self.pagos_validos.discard(("imagens", self._hash("imagens"), nome))
        self._conferir_as_imagens()

    def evento_png_apagado(self) -> None:
        assert self.staging is not None
        nome = IMAGENS_ESPERADAS[0]
        os.unlink(os.path.join(self.staging, nome))
        self.pagos_validos.discard(("imagens", self._hash("imagens"), nome))
        self._conferir_as_imagens()

    def evento_tentar_apos_esgotada(self) -> None:
        etapa = self._estado()["esgotada"]
        assert etapa is not None
        chamadas = self.chamadas[etapa]
        try:
            rec.executar(self.staging, etapa, self._produtor(etapa))
        except rec.Esgotada:
            pass
        except GuardaDePassos as guarda:
            raise Violacao("R3", f"{etapa} chamou o produtor depois de esgotada", self) from guarda
        else:
            raise Violacao("R3", f"executar({etapa}) nao recusou com esgotada", self)
        if self.chamadas[etapa] != chamadas:
            raise Violacao("R3", f"{etapa} gastou depois de esgotada", self)

    # -- invariantes -----------------------------------------------------
    def _conferir_r1(self) -> None:
        if self.pagamento_duplicado is not None:
            etapa, h_insumos, item = self.pagamento_duplicado
            raise Violacao(
                "R1",
                f"{etapa}: {item} pago 2x com o mesmo hash {h_insumos[:12]} "
                "enquanto o artefato pago devia ser preservado", self)

    def _conferir_r2(self) -> None:
        estado = self._estado()
        if "tts" in estado["concluidas"]:
            gravado = estado.get("hash_artefatos_tts") or {}
            atual = rec._hashes_audio(self.staging)
            if atual and atual != gravado and rec.pode_pular(self.staging, "tts"):
                raise Violacao(
                    "R2",
                    "pode_pular(tts)=True com narracao.mp3 alterado: hash do sidecar "
                    f"{str(gravado.get('narracao.mp3'))[:12]} != "
                    f"{str(atual.get('narracao.mp3'))[:12]}", self)
        if "imagens" in estado["concluidas"]:
            for nome in IMAGENS_ESPERADAS:
                if rec.origem_imagem(self.staging, nome) is None:
                    raise Violacao(
                        "R2",
                        f"imagens concluída com {nome} ausente/alterado/sem recibo; "
                        "a mídia errada seria reusada", self)

    def _conferir_r3(self) -> None:
        estado = self._estado()
        for etapa in rec.ETAPAS:
            tentativas = estado["tentativas"][etapa]
            if tentativas > rec.TETO[etapa]:
                raise Violacao(
                    "R3",
                    f"tentativas.{etapa}={tentativas} passou de TETO="
                    f"{rec.TETO[etapa]} (esgotada={estado.get('esgotada')})", self)
            if tentativas == rec.TETO[etapa] and estado.get("esgotada") != etapa:
                raise Violacao(
                    "R3",
                    f"tentativas.{etapa}={tentativas} atingiu TETO={rec.TETO[etapa]} "
                    f"sem gravar esgotada={etapa} (esgotada={estado.get('esgotada')!r})",
                    self)
        if self.guarda is not None:
            etapa, chamadas = self.guarda
            raise Violacao(
                "R3",
                f"{etapa} foi chamada {chamadas}x e o sidecar nao marcou esgotada; "
                "o job entraria em laço pagando", self)
        esgotada = estado.get("esgotada")
        if esgotada:
            self.esgotada_ativa = esgotada
            if estado["tentativas"][esgotada] != rec.TETO[esgotada]:
                raise Violacao(
                    "R3",
                    f"esgotada={esgotada} com tentativas="
                    f"{estado['tentativas'][esgotada]} != TETO="
                    f"{rec.TETO[esgotada]}", self)
            if self.gasto_apos_esgotada:
                raise Violacao(
                    "R3", f"{self.gasto_apos_esgotada} gastou depois de esgotada", self)

    def _destino_pago_do_mesmo_insumo(self, etapa: str, item: str) -> bool:
        """O destino tinha o artefato válido para o hash atual: `retomar` devia copiar."""
        atual = self._estado().get("hash_insumos", {}).get(etapa)
        anterior = rec.carregar(self.destino).get("hash_insumos", {}).get(etapa)
        if atual is None or anterior != atual:
            return False
        if etapa == "tts":
            return rec.pode_pular(self.destino, "tts")
        return rec.origem_imagem(self.destino, item) is not None

    def _conferir_r5(self) -> None:
        if not self.queda_paga:
            return
        perdidos = []
        for etapa, _hash_insumos, item in self.queda_paga:
            if etapa == "tts":
                if not rec.pode_pular(self.staging, "tts"):
                    perdidos.append((etapa, item))
            elif rec.origem_imagem(self.staging, item) is None:
                perdidos.append((etapa, item))
        if perdidos:
            detalhe = (f"após queda sem except, {sorted(i for _, i in perdidos)} pago(s) "
                       "no staging órfão não foram adotados; a próxima rodada pagaria de novo")
            nao_copiado = [item for etapa, item in perdidos
                           if self._destino_pago_do_mesmo_insumo(etapa, item)]
            if nao_copiado:
                raise Violacao(
                    "R5", f"{detalhe}; {sorted(nao_copiado)} já existia no destino e "
                    "retomar não copiou", self)
            raise Violacao("R5", detalhe, self)
        self.queda_paga = []
        self.queda_orfao = None

    def _conferir_r6(self, removidos: set[str], antes: dict, antes_arquivos: dict) -> None:
        estado = self._estado()
        esperadas = [etapa for etapa in antes["concluidas"] if etapa not in removidos]
        if estado["concluidas"] != esperadas:
            raise Violacao(
                "R6",
                f"concluidas={estado['concluidas']} != {esperadas} (esperado remover "
                f"{sorted(removidos)})", self)
        preservadas: set[str] = set()
        for nome, digest in antes_arquivos.items():
            destino = os.path.join(self.staging, nome)
            dono = _etapa_do_arquivo(nome)
            if dono in removidos:
                if not os.path.exists(destino):
                    continue
                # TTS pago cena a cena: o wav fica no disco com recibo e só é
                # reaproveitado se o insumo da cena bater (tts._insumo_fala);
                # a concatenação derivada é que sempre sai.
                if (dono == "tts" and fnmatch.fnmatchcase(nome, "fala-*")
                        and rec.recibo_fala(self.staging, nome) is not None
                        and _sha(destino) == digest):
                    preservadas.add(nome)
                    continue
                raise Violacao("R6", f"{nome} de {dono} invalida deveria sumir", self)
            elif not os.path.isfile(destino) or _sha(destino) != digest:
                raise Violacao("R6", f"{nome} preservado mudou ao invalidar", self)
        restantes = {nome for nome in os.listdir(self.staging) if nome != rec.ARQUIVO}
        esperados = ({nome for nome in antes_arquivos
                      if _etapa_do_arquivo(nome) not in removidos} | preservadas)
        if restantes != esperados:
            raise Violacao(
                "R6", f"arquivos inesperados após invalidar: {sorted(restantes - esperados)}"
                f" / faltando {sorted(esperados - restantes)}", self)
        saidas_esperadas = {etapa: valor for etapa, valor in antes["saidas"].items()
                            if etapa not in removidos}
        if estado["saidas"] != saidas_esperadas:
            raise Violacao(
                "R6",
                f"saidas={estado['saidas']} != {saidas_esperadas} (removidos "
                f"{sorted(removidos)})", self)


def explorar(raiz: str) -> tuple[set[tuple], set[str], int, set[str]]:
    """BFS limitado: devolve assinaturas, eventos vistos, expansões e casos de abertura."""
    workdir = os.path.join(raiz, "work")
    inicial = Modelo(workdir)
    try:
        snap0 = inicial.snapshot()
        sig0 = inicial.assinatura(snap0.disco)
        eventos0 = inicial.eventos_disponiveis()
        casos_vistos: set[str] = set(inicial.casos_abertura)
    finally:
        inicial.fechar()

    vistos: set[tuple] = {sig0}
    fila = deque([(snap0, eventos0, ())])
    eventos_vistos: set[str] = set()
    expansoes = 0

    while fila:
        snap, disponiveis, caminho = fila.popleft()
        if len(caminho) >= MAX_EVENTOS:
            continue
        for evento in disponiveis:
            expansoes += 1
            if expansoes > MAX_EXPANSOES:
                raise AssertionError(f"BFS passou de MAX_EXPANSOES={MAX_EXPANSOES}")
            filho = Modelo.restaurar(workdir, snap)
            try:
                filho.aplicar(evento)
                eventos_vistos.add(evento)
                casos_vistos.update(filho.casos_abertura)
                snap_filho = filho.snapshot()
                sig = filho.assinatura(snap_filho.disco)
                if sig not in vistos:
                    vistos.add(sig)
                    if len(vistos) > MAX_ESTADOS:
                        raise AssertionError(
                            f"BFS passou de MAX_ESTADOS={MAX_ESTADOS}; "
                            "ajuste os bounds ou a assinatura")
                    fila.append((snap_filho, filho.eventos_disponiveis(),
                                 caminho + (evento,)))
            finally:
                filho.fechar()
    return vistos, eventos_vistos, expansoes, casos_vistos


def test_modelo_retomada_explora_o_bfs_sem_violar_r1_a_r6(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "_dormir", lambda _s: None)
    monkeypatch.setattr(rec, "ESPERA_S", {})
    monkeypatch.setattr(os, "fsync", lambda _fd: None)

    base_shm = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    inicio = time.monotonic()
    with tempfile.TemporaryDirectory(dir=base_shm or str(tmp_path)) as raiz:
        vistos, eventos, expansoes, casos = explorar(raiz)
    duracao = time.monotonic() - inicio
    assert len(vistos) >= MIN_ESTADOS, len(vistos)
    faltando = set(EVENTOS_DOCUMENTADOS) - eventos
    assert not faltando, f"evento sem sequência explorada: {sorted(faltando)}"
    assert "destino_com_orfao_mais_avancado" in casos, (
        f"BFS não explorou destino-com-checkpoint + órfão mais avançado; casos={sorted(casos)}")
    assert expansoes >= len(vistos)
    print(f"\nBFS: {len(vistos)} estados, {expansoes} expansões, "
          f"profundidade<={MAX_EVENTOS}, {duracao:.2f}s, casos={sorted(casos)}")


# -- mutações ------------------------------------------------------------
def _mutante(modulo, nome: str, trocas: list[tuple[str, str]]):
    """Reexecuta a função REAL com um trecho trocado (a forma anterior do fix).

    Derivar do código atual, em vez de copiar a função, impede o mutante de
    virar espantalho: se o trecho sumir, o assert abaixo falha e manda
    sincronizar.
    """
    fonte = textwrap.dedent(inspect.getsource(getattr(modulo, nome)))
    for antigo, novo in trocas:
        assert fonte.count(antigo) == 1, (
            f"forma de {modulo.__name__}.{nome} mudou; sincronize a mutação: {antigo!r}")
        fonte = fonte.replace(antigo, novo)
    namespace = dict(modulo.__dict__)
    exec(compile(fonte, f"<{nome}-mutante>", "exec"), namespace)
    return namespace[nome]


def _capturar(raiz: str, eventos: list[str]) -> Violacao:
    modelo = Modelo(raiz)
    try:
        for evento in eventos:
            modelo.aplicar(evento)
    except Violacao as violacao:
        return violacao
    finally:
        modelo.fechar()
    raise AssertionError(f"mutação não foi pega; passos: {[p.evento for p in modelo.passos]}")


def test_mutacao_131_sem_hash_no_sidecar_repaga_tts(tmp_path, monkeypatch):
    # `d9cbc4d` já entrou no git com a guarda da revisão do PR #131
    # (`anterior is not None`, ver mensagem/docstring de `atualizar_insumos`).
    # Sem essa guarda, um sidecar sem `hash_roteiro` invalida tts/imagens; a
    # fala paga sobrevive pelo recibo por cena, mas o PNG pago é apagado e
    # esta sequência prova que a imagem é paga duas vezes.
    monkeypatch.setattr(rec, "atualizar_insumos", _mutante(
        rec, "atualizar_insumos",
        [("    if anterior is not None and anterior != hash_roteiro:",
          "    if anterior != hash_roteiro:")]))
    violacao = _capturar(
        str(tmp_path / "m"),
        ["avancar", "avancar", "sidecar_sem_hash", "avancar", "avancar"])
    assert violacao.invariante == "R1"
    assert "imagens: imagem-01.png pago 2x" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_adotar_orfao_sem_adotar_repaga_apos_queda(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "adotar_orfao", lambda *a, **k: None)
    violacao = _capturar(str(tmp_path / "m"), ["queda"])
    assert violacao.invariante == "R5"
    assert "fala-01.mp3" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_rodar_tema_sem_adotar_orfao(tmp_path, monkeypatch):
    # `rodar_tema` delega a decisão para `_carregar_checkpoint_staging`; desligar
    # a adoção de órfão ali (sem tocar em `recuperacao.adotar_orfao`) precisa
    # falhar no modelo.
    fonte_rodar = inspect.getsource(pipeline.rodar_tema.__wrapped__)
    assert "_carregar_checkpoint_staging(" in fonte_rodar
    monkeypatch.setattr(pipeline, "_carregar_checkpoint_staging", _mutante(
        pipeline, "_carregar_checkpoint_staging",
        [("    if orfao is not None:\n"
          "        return rec.adotar_orfao(out_dir, slug, staging, origem=orfao)\n", "")]))
    violacao = _capturar(str(tmp_path / "m"), ["queda"])
    assert violacao.invariante == "R5"
    assert "fala-01.mp3" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_carregar_checkpoint_retoma_destino_sem_olhar_orfao(tmp_path, monkeypatch):
    # Forma anterior a este fix: `_carregar_checkpoint_staging` retomava do
    # destino e só chamava `adotar_orfao` se `retomar` devolvesse None; quando o
    # destino já tinha checkpoint (tts), um órfão mais avançado (imagens) era
    # ignorado e R5 acusa a perda.
    monkeypatch.setattr(pipeline, "_carregar_checkpoint_staging", _mutante(
        pipeline, "_carregar_checkpoint_staging",
        [("    orfao, candidatos = rec._escolher_orfao_para_retomada(\n"
          "        out_dir, slug, destino, excluir=staging)\n"
          "    if orfao is not None:\n"
          "        return rec.adotar_orfao(out_dir, slug, staging, origem=orfao)\n"
          "    estado = None if rec._destino_concluido(destino) else rec.retomar(destino, staging)\n"
          "    if estado is not None and candidatos:\n"
          "        rec._limpar_orfaos(candidatos, vencedor=staging)\n"
          "    return estado\n",
          "    estado = rec.retomar(destino, staging)\n"
          "    if estado is None:\n"
          "        estado = rec.adotar_orfao(out_dir, slug, staging)\n"
          "    return estado\n")]))
    violacao = _capturar(
        str(tmp_path / "m"),
        ["avancar", "falha_permanente", "queda"])
    assert violacao.invariante == "R5"
    assert "imagem-01.png" in violacao.detalhe
    assert "imagem-02.png" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_escolher_orfao_so_compara_candidatos_0(tmp_path, monkeypatch):
    # Forma de 8e2271b: `_escolher_orfao_para_retomada` só comparava
    # `candidatos[0]` com o destino; com `orf_velho` (fala-v1, 2 etapas, mtime 100),
    # `destino` (fala-v2, 0 etapas, mtime 200) e `orf_novo` (fala-v2, tts, mtime 300),
    # o destino vence `orf_velho` e `orf_novo` é descartado, violando R5.
    monkeypatch.setattr(rec, "_escolher_orfao_para_retomada", _mutante(
        rec, "_escolher_orfao_para_retomada",
        [("    entradas = _carregar_entradas_orfaos(candidatos)\n",
          "    entradas = _carregar_entradas_orfaos(candidatos[:1])\n")]))
    violacao = _capturar(
        str(tmp_path / "m"),
        ["avancar", "avancar", "dois_orfaos_insumos_diferentes"])
    assert violacao.invariante == "R5"
    assert "fala-01.mp3" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_bea7934_falha_passageira_propaga_sem_retentar(tmp_path, monkeypatch):
    # Forma anterior a bea7934: `executar` propagava a 1ª falha passageira em
    # vez de retentar na mesma chamada até TETO.
    monkeypatch.setattr(rec, "executar", _mutante(
        rec, "executar",
        [("                espera = ESPERA_S.get(etapa, 0)\n"
          "                print(f\"{etapa}: tentativa {estado['tentativas'][etapa]}/\"\n"
          "                      f\"{estado['teto'][etapa]} falhou ({_erro_curto(erro)}); \"\n"
          "                      f\"nova tentativa em {espera}s\", flush=True)\n"
          "                _dormir(espera)\n"
          "                continue\n",
          "                raise erro\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["falha_passageira"])
    assert violacao.invariante == "R3"
    assert "mesma chamada" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_registrar_falha_sem_esgotar_entra_em_laco(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "registrar_falha", _mutante(
        rec, "registrar_falha",
        [("    if estado[\"tentativas\"][etapa] >= int(estado[\"teto\"][etapa]):\n"
          "        estado[\"esgotada\"] = etapa\n"
          "        salvar(pasta, estado)\n"
          "        # A mensagem já vai redigida; não encadeia a causa crua (segredo).\n"
          "        raise Esgotada(mensagem_esgotada(pasta, estado)) from None\n", "")]))
    violacao = _capturar(str(tmp_path / "m"), ["falha_continua"])
    assert violacao.invariante == "R3"
    assert "esgotada" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_registrar_falha_esgota_sem_gravar_estado(tmp_path, monkeypatch):
    # Sem `salvar` ao atingir TETO, `Esgotada` sobe mas `esgotada` fica None
    # no checkpoint preservado.
    monkeypatch.setattr(rec, "registrar_falha", _mutante(
        rec, "registrar_falha",
        [("    if estado[\"tentativas\"][etapa] >= int(estado[\"teto\"][etapa]):\n"
          "        estado[\"esgotada\"] = etapa\n"
          "        salvar(pasta, estado)\n"
          "        # A mensagem já vai redigida; não encadeia a causa crua (segredo).\n"
          "        raise Esgotada(mensagem_esgotada(pasta, estado)) from None\n",
          "    if estado[\"tentativas\"][etapa] >= int(estado[\"teto\"][etapa]):\n"
          "        estado[\"esgotada\"] = etapa\n"
          "        raise Esgotada(mensagem_esgotada(pasta, estado)) from None\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["falha_continua"])
    assert violacao.invariante == "R3"
    assert "esgotada=tts" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_registrar_falha_sem_contar_entra_em_laco(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "registrar_falha", _mutante(
        rec, "registrar_falha",
        [("    estado[\"tentativas\"][etapa] = int(estado[\"tentativas\"].get(etapa, 0)) + 1\n",
          "    estado[\"tentativas\"][etapa] = int(estado[\"tentativas\"].get(etapa, 0))\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["falha_continua"])
    assert violacao.invariante == "R3"
    assert "laço" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_pode_pular_sem_hash_do_audio_reusa_midia_errada(
        tmp_path, monkeypatch):
    # Forma anterior a 3207a42: mantinha a guarda de `durs` mas não conferia
    # o sha256 dos áudios em disco.
    monkeypatch.setattr(rec, "pode_pular", _mutante(
        rec, "pode_pular",
        [("    if etapa == \"tts\":\n"
          "        saida = estado.get(\"saidas\", {}).get(\"tts\")\n"
          "        hashes = estado.get(\"hash_artefatos_tts\")\n"
          "        return (isinstance(saida, dict) and \"durs\" in saida\n"
          "                and isinstance(hashes, dict) and \"narracao.mp3\" in hashes\n"
          "                and hashes == _hashes_audio(pasta))\n",
          "    if etapa == \"tts\":\n"
          "        saida = estado.get(\"saidas\", {}).get(\"tts\")\n"
          "        return isinstance(saida, dict) and \"durs\" in saida\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["avancar", "alterar_audio"])
    assert violacao.invariante == "R2"
    assert "narracao.mp3 alterado" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_png_apagado_sem_invalidar_reusa_etapa_incompleta(
        tmp_path, monkeypatch):
    # Se o portão de imagens percorre só os PNGs que sobraram no disco, apagar
    # `imagem-01.png` deixa `imagens` concluída e R2 precisa acusar.
    def portao_so_disco(self: Modelo) -> None:
        estado = self._estado()
        if "imagens" not in estado["concluidas"]:
            return
        if any(rec.origem_imagem(self.staging, nome) is None
               for nome in self._imagens_no_disco()):
            estado["concluidas"].remove("imagens")
            estado["saidas"].pop("imagens", None)
            rec.invalidar_dependentes(self.staging, "imagens", estado)
            rec.salvar(self.staging, estado)

    monkeypatch.setattr(Modelo, "_conferir_as_imagens", portao_so_disco)
    violacao = _capturar(str(tmp_path / "m"), ["avancar", "avancar", "png_apagado"])
    assert violacao.invariante == "R2"
    assert "imagem-01.png" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_caminho_longo_apos_insumo_mudado_nao_repaga_hash_antigo(tmp_path, monkeypatch):
    """Além do bound do BFS: completa, muda o roteiro e refaz sem repetir hash."""
    monkeypatch.setattr(rec, "_dormir", lambda _s: None)
    monkeypatch.setattr(rec, "ESPERA_S", {})
    monkeypatch.setattr(os, "fsync", lambda _fd: None)
    modelo = Modelo(str(tmp_path / "longo"))
    try:
        for evento in ("avancar", "avancar", "falha_permanente",
                       "sidecar_sem_hash", "insumo_muda_roteiro"):
            modelo.aplicar(evento)
        assert [etapa for etapa, _, _ in modelo.gastos] == ["tts", "imagens", "imagens"]
        for evento in ("avancar", "avancar", "avancar", "avancar"):
            modelo.aplicar(evento)
        estado = modelo._estado()
        assert estado["concluidas"] == list(rec.ETAPAS)
        assert estado["esgotada"] is None
        tts = [hash_ for etapa, hash_, _ in modelo.gastos if etapa == "tts"]
        imagens = [(hash_, item) for etapa, hash_, item in modelo.gastos
                   if etapa == "imagens"]
        assert len(tts) == 2 and len(set(tts)) == 2  # um TTS por hash de roteiro
        assert len(imagens) == 4 and len(set(imagens)) == 4  # 2 imagens por hash
        assert modelo.proxima() is None
    finally:
        modelo.fechar()


# -- R4: falha antes das etapas pagas (30584d2) --------------------------
def _roteiro_pt():
    return json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": " ".join(["noite"] * 22),
                   "prompt_imagem": "a 40-year-old man"}] * 6,
    })


@pytest.fixture
def etapa_paga_falsa(monkeypatch, tmp_path):
    """Substitui TTS/imagem/render/capa por produtores que gravam artefatos."""
    from dramamuse import capa, llm, minimax, musica, render, subs, tts, temas

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")

    def tts_ok(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as arquivo:
            arquivo.write(b"RIFF")
        durs = [6.8] * len(falas)
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo}
                     for d in durs]
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}

    def png(prompt, destino, dry_run=False, **kwargs):
        from PIL import Image
        Image.new("RGB", (8, 8), (30, 30, 30)).save(destino, "PNG")
        return "fake"

    def montar(imagens, audio, ass, destino, durs=None, bgm=None, cena_virada=None):
        with open(destino, "wb") as arquivo:
            arquivo.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    def queimar(video_in, capa_jpg, video_out):
        with open(video_out, "wb") as arquivo:
            arquivo.write(open(video_in, "rb").read())
        return video_out

    def srt(frases, destino):
        with open(destino, "w", encoding="utf-8") as arquivo:
            arquivo.write("1\n")
        return destino

    def ass(frases, destino, gancho=None):
        with open(destino, "w", encoding="utf-8") as arquivo:
            arquivo.write("Dialogue:")
        return destino

    faixa = tmp_path / "trilha.mp3"
    faixa.write_bytes(b"x")
    (tmp_path / "trilha.credito.txt").write_text(
        "Trilha — " + musica.CRED_PADRAO, encoding="utf-8")

    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_pt())
    monkeypatch.setattr(tts, "sintetizar_cenas", tts_ok)
    monkeypatch.setattr(minimax, "gerar_imagem", png)
    monkeypatch.setattr(render, "montar", montar)
    monkeypatch.setattr(capa, "queimar_no_frame0", queimar)
    monkeypatch.setattr(subs, "escrever_srt", srt)
    monkeypatch.setattr(subs, "escrever_ass", ass)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: str(faixa))
    monkeypatch.setattr(musica, "garantir", lambda *a, **k: None)
    monkeypatch.setattr(musica, "classificar_humor", lambda *a, **k: "noturno_neutro")
    notas = {"valor": 9.0}
    monkeypatch.setattr(
        temas, "julgar_roteiro",
        lambda *a, **k: (notas["valor"], "ok" if notas["valor"] >= 8 else "fraco"))
    return notas


TEMA_R4 = "o quarto 7 estava ocupado"


def test_r4_falha_antes_das_etapas_pagas_nao_deixa_sidecar(
        etapa_paga_falsa, tmp_path):
    destino = tmp_path / "o-quarto-7-estava-ocupado"
    etapa_paga_falsa["valor"] = 5.0
    with pytest.raises(RuntimeError, match="reprovado"):
        pipeline.rodar_tema(TEMA_R4, str(tmp_path))
    assert not (destino / "recuperacao.json").exists()

    etapa_paga_falsa["valor"] = 9.0
    resultado = pipeline.rodar_tema(TEMA_R4, str(tmp_path))
    assert os.path.isfile(resultado["mp4"])


def _rodar_tema_antes_do_30584d2(monkeypatch) -> None:
    """Reencena a forma anterior: `except` grava o sidecar sem a condição."""
    fonte = textwrap.dedent(inspect.getsource(pipeline.rodar_tema.__wrapped__))
    antigo = "        if custo_restaurado and (os.path.isfile(rec.caminho(staging)) or houve_custo):\n"
    novo = "        if custo_restaurado:\n"
    assert fonte.count(antigo) == 1, "forma do 30584d2 mudou; sincronize a mutação"
    namespace = dict(pipeline.__dict__)
    exec(compile(fonte.replace(antigo, novo), "<rodar_tema-30584d2>", "exec"), namespace)
    monkeypatch.setattr(pipeline, "rodar_tema", namespace["rodar_tema"])


def test_mutacao_30584d2_sidecar_no_except_trava_a_proxima_rodada(
        etapa_paga_falsa, tmp_path, monkeypatch):
    _rodar_tema_antes_do_30584d2(monkeypatch)
    destino = tmp_path / "o-quarto-7-estava-ocupado"
    etapa_paga_falsa["valor"] = 5.0
    with pytest.raises(RuntimeError, match="reprovado"):
        pipeline.rodar_tema(TEMA_R4, str(tmp_path))
    assert (destino / "recuperacao.json").exists()

    etapa_paga_falsa["valor"] = 9.0
    with pytest.raises(RuntimeError, match="nao narra nem publica") as exc:
        pipeline.rodar_tema(TEMA_R4, str(tmp_path))
    print(f"\nR4: roteiro reprovado deixou recuperacao.json; a rodada seguinte "
          f"parou em: {exc.value}")


class RecompraDeOrfaoComprovada(AssertionError):
    """Levantada só quando o reprodutor R5 prova que mídia paga no órfão foi refeita."""


@pytest.mark.skipif(not hasattr(os, "fork"), reason="teste usa os.fork")
def test_destino_com_checkpoint_adota_o_orfao_mais_avancado(
        etapa_paga_falsa, tmp_path, monkeypatch):
    """Com checkpoint no destino, falha sem except (SIGKILL) deixa órfão mais
    avançado; a rodada 3 adota o órfão e paga zero imagens de novo."""
    from dramamuse import minimax

    destino = tmp_path / "o-quarto-7-estava-ocupado"

    def png_falha(*args, **kwargs):
        raise rec.Permanente("imagens paradas")

    monkeypatch.setattr(minimax, "gerar_imagem", png_falha)
    with pytest.raises(rec.Permanente):
        pipeline.rodar_tema(TEMA_R4, str(tmp_path))
    estado = rec.carregar(str(destino))
    assert estado["concluidas"] == ["tts"]
    assert (destino / "recuperacao.json").is_file()

    def png(prompt, alvo, dry_run=False, **kwargs):
        from PIL import Image
        Image.new("RGB", (8, 8), (30, 30, 30)).save(alvo, "PNG")
        return "fake"

    monkeypatch.setattr(minimax, "gerar_imagem", png)
    original = rec.marcar_ok

    def marcar_e_cair(pasta, etapa, saida=None):
        resultado = original(pasta, etapa, saida)
        if etapa == "imagens":
            os._exit(137)
        return resultado

    monkeypatch.setattr(rec, "marcar_ok", marcar_e_cair)
    pid = os.fork()
    if pid == 0:  # pragma: no cover - o filho nunca volta ao pytest
        try:
            pipeline.rodar_tema(TEMA_R4, str(tmp_path))
        except BaseException:
            os._exit(139)
        os._exit(0)
    _, status = os.waitpid(pid, 0)
    monkeypatch.setattr(rec, "marcar_ok", original)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 137
    orfaos = list(tmp_path.glob(".o-quarto-7-estava-ocupado.staging-*"))
    assert len(orfaos) == 1
    orfao = str(orfaos[0])
    estado_orfao = rec.carregar(orfao)
    assert "tts" in estado_orfao["concluidas"]
    assert "imagens" in estado_orfao["concluidas"]
    assert rec.pode_pular(orfao, "tts")
    assert rec.pode_pular(orfao, "imagens")
    for indice in range(1, 7):
        nome = f"cena-{indice:02d}.png"
        assert rec.origem_imagem(orfao, nome) is not None, (
            f"recibo ausente ou inválido no órfão antes da 3ª rodada: {nome}")

    chamadas: list[str] = []

    def png_conta(prompt, alvo, dry_run=False, **kwargs):
        chamadas.append(os.path.basename(alvo))
        return png(prompt, alvo, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", png_conta)
    resultado = pipeline.rodar_tema(TEMA_R4, str(tmp_path))
    assert os.path.isfile(resultado["mp4"])
    if chamadas:
        raise RecompraDeOrfaoComprovada(
            f"R5: imagens pagas no orfao e refeitas na rodada seguinte: {chamadas}")
    assert chamadas == []
    assert list(tmp_path.glob(".o-quarto-7-estava-ocupado.staging-*")) == []
