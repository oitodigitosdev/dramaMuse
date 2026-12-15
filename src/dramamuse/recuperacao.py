"""Recuperação por etapa: tenta de novo só o estágio quebrado, com teto e orçamento.

O sidecar `recuperacao.json` no destino incompleto é a autoridade. Um crash
volta a ler esse arquivo; etapas já concluídas com artefato no disco não gastam
de novo. Falha invalida dependentes. Esgotamento deixa estado explícito e não
publica. Este módulo não fala com Buffer, S3 ou APIs pagas.
"""
from __future__ import annotations

import copy
import fcntl
import glob
import hashlib
import json
import os
import shutil
import tempfile
import time
from typing import NoReturn

from .custo import OrcamentoEsgotado
from .utils import redigir

SCHEMA = 1
POLICY = "recuperacao-por-etapa-v2"
ARQUIVO = "recuperacao.json"
# Falas pagas resgatadas de outros stagings/destino, indexadas pelo insumo da
# cena (não pelo nome do arquivo): a retomada procura a versão que casa com o
# insumo atual e só as descarta quando o TTS conclui.
CANDIDATAS = "falas_candidatas"
ETAPAS = ("tts", "imagens", "legendas", "render")
# `t2` é a etapa única do template animado: o piloto faz TTS, imagens e render
# numa passada só, então o checkpoint conta tentativas do render inteiro.
# Fica fora de ETAPAS (não tem artefato próprio em ARTEFATOS nem dependentes).
TETO = {etapa: (6 if etapa == "imagens" else 2) for etapa in ETAPAS}
TETO["t2"] = 2
ESPERA_S = {"tts": 30, "imagens": 60}
_dormir = time.sleep
DEPENDENTES = {
    "tts": ("legendas", "render", "verificar"),
    "imagens": ("render", "verificar"),
    "legendas": ("render", "verificar"),
    "render": ("verificar",),
}
ARTEFATOS = {
    "tts": ("narracao.mp3", "fala-*.mp3", "fala-*.wav"),
    "imagens": ("cena-*.png", "imagem-*.png"),
    "legendas": ("legendas.srt", "legendas.ass", "alinhamento.json"),
    "render": ("short.mp4",),
    "verificar": ("verificacao.json",),
}
# O TTS paga cena a cena e guarda recibo por `fala-NN`; a invalidação pelo
# insumo do roteiro apaga só a concatenação derivada. Cada cena é reavaliada
# pelo próprio recibo (`fala_reaproveitavel`) na hora de sintetizar.
APAGAR_AO_INVALIDAR = {
    "tts": ("narracao.mp3",),
    # Tudo que o render grava na pasta e que a retomada ou a etapa seguinte le
    # de volta: o plano e os recortes/fundos sao reaproveitados pelo proprio
    # render, e o `remotion_episode.tsx` e lido por `verificar`.
    "render": ("short.mp4", "plano_visual.json", "recorte-*.png", "fundo-*.png",
               "remotion_episode.tsx", "cortes_montagem.json",
               "prechecagem_visual.json"),
}
# Arquivos do render que sao só registro: ninguem le de volta, servem para
# diagnosticar uma falha sem repetir a chamada paga. Podem sobreviver a
# invalidacao (as respostas cruas do M4 por etapa: plano, geracao, correcao e
# revisao visual). `tests/test_remotion_m4.py` falha se o render escrever um
# arquivo novo que nao esteja em ARTEFATOS["render"], APAGAR_AO_INVALIDAR
# ["render"] ou aqui.
DIAGNOSTICO_RENDER = ("remotion_m4_raw-*.txt", "gastos.jsonl")


class Esgotada(RuntimeError):
    """A etapa atingiu o teto de tentativas. O episódio não avança nem publica."""


class Permanente(RuntimeError):
    """Falha de contrato que não entra no teto nem retenta nesta execução."""


def caminho(pasta: str) -> str:
    return os.path.join(pasta, ARQUIVO)


def novo() -> dict:
    return {
        "schema": SCHEMA,
        "policy": POLICY,
        "tentativas": {etapa: 0 for etapa in TETO},
        "teto": dict(TETO),
        "concluidas": [],
        "esgotada": None,
        "ultimo_erro": None,
        "saidas": {},
    }


def carregar(pasta: str) -> dict:
    path = caminho(pasta)
    if not os.path.isfile(path):
        return novo()
    with open(path, encoding="utf-8") as f:
        dados = json.load(f)
    if dados.get("schema") != SCHEMA or dados.get("policy") not in (POLICY, "recuperacao-por-etapa-v1"):
        raise RuntimeError("recuperacao.json invalido; recusando retomar geracao")
    for campo in ("tentativas", "teto", "concluidas", "saidas"):
        if campo not in dados:
            raise RuntimeError("recuperacao.json invalido; recusando retomar geracao")
    if dados["policy"] == "recuperacao-por-etapa-v1":
        # Migração única: preserva falhas, mídia e custo; só amplia o teto antigo.
        if dados["teto"].get("imagens") == 2:
            dados["teto"]["imagens"] = TETO["imagens"]
            if (dados.get("esgotada") == "imagens"
                    and dados["tentativas"]["imagens"] < TETO["imagens"]):
                dados["esgotada"] = None
        dados["policy"] = POLICY
    # Sidecar antigo pode não ter a etapa `t2` (template animado): completa sem
    # apagar o que já foi contado.
    for etapa, valor in TETO.items():
        dados["teto"].setdefault(etapa, valor)
        dados["tentativas"].setdefault(etapa, 0)
    return dados


def salvar(pasta: str, estado: dict) -> None:
    os.makedirs(pasta, exist_ok=True)
    # `caminho(pasta)` esconderia o nome do artefato do lint de dono unico.
    dest = os.path.join(pasta, ARQUIVO)
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, dest)


def _apagar_padroes(pasta: str, padroes: tuple[str, ...]) -> None:
    for padrao in padroes:
        for alvo in glob.glob(os.path.join(pasta, padrao)):
            if os.path.isfile(alvo) or os.path.islink(alvo):
                os.unlink(alvo)


def artefatos_presentes(pasta: str, etapa: str) -> bool:
    encontrados = []
    for padrao in ARTEFATOS[etapa]:
        encontrados.extend(glob.glob(os.path.join(pasta, padrao)))
    return any(os.path.isfile(p) for p in encontrados)


def invalidar_dependentes(pasta: str, etapa: str, estado: dict) -> None:
    for dep in DEPENDENTES.get(etapa, ()):
        _apagar_padroes(pasta, APAGAR_AO_INVALIDAR.get(dep, ARTEFATOS[dep]))
        if dep in estado["concluidas"]:
            estado["concluidas"] = [c for c in estado["concluidas"] if c != dep]
        estado.get("saidas", {}).pop(dep, None)


def impressao(valor) -> str:
    """Fingerprint estável de um insumo (JSON canônico → sha256)."""
    dados = json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(dados.encode("utf-8")).hexdigest()


def atualizar_insumos(pasta: str, roteiro, insumos: dict) -> None:
    """Só invalida com checkpoint anterior; sem hash, semeia e preserva."""
    estado = carregar(pasta)
    hash_roteiro = impressao(roteiro)
    hashes = {etapa: impressao(valor) for etapa, valor in insumos.items()}
    antigos = estado.get("hash_insumos", {})
    anterior = estado.get("hash_roteiro")
    alteradas: set[str] = set()
    if anterior is not None and anterior != hash_roteiro:
        alteradas.update(("tts", "imagens"))
    alteradas.update(etapa for etapa, valor in hashes.items()
                     if antigos.get(etapa) is not None and antigos.get(etapa) != valor)
    for etapa in alteradas:
        _apagar_padroes(pasta, APAGAR_AO_INVALIDAR.get(etapa, ARTEFATOS[etapa]))
        estado["concluidas"] = [c for c in estado["concluidas"] if c != etapa]
        estado.get("saidas", {}).pop(etapa, None)
        invalidar_dependentes(pasta, etapa, estado)
    estado["hash_roteiro"] = hash_roteiro
    estado.setdefault("hash_insumos", {}).update(hashes)
    salvar(pasta, estado)


def _hashes_audio(pasta: str) -> dict:
    arquivos = {p for padrao in ARTEFATOS["tts"]
                for p in glob.glob(os.path.join(pasta, padrao))}
    if any(os.path.islink(p) for p in arquivos):
        return {}
    hashes = {}
    for arquivo in sorted(arquivos):
        with open(arquivo, "rb") as f:
            hashes[os.path.basename(arquivo)] = hashlib.file_digest(f, "sha256").hexdigest()
    return hashes


def marcar_ok(pasta: str, etapa: str, saida=None) -> dict:
    estado = carregar(pasta)
    if etapa not in estado["concluidas"]:
        estado["concluidas"].append(etapa)
    if saida is not None:
        estado.setdefault("saidas", {})[etapa] = saida
    if etapa == "tts":
        estado["hash_artefatos_tts"] = _hashes_audio(pasta)
        # Recibo sem wav no disco não vale nada (o fallback edge, por exemplo,
        # apaga os wav do Gemini): não deixa lixo no sidecar.
        estado["falas_parciais"] = {
            nome: recibo
            for nome, recibo in (estado.get("falas_parciais") or {}).items()
            if os.path.isfile(os.path.join(pasta, nome))
        }
    estado["ultimo_erro"] = None
    salvar(pasta, estado)
    if etapa == "tts":
        # A poda dos candidatos vem depois do checkpoint: uma queda aqui deixa
        # fala paga no disco (sem custo) em vez de apagá-la antes do recibo.
        podar_candidatas(pasta)
    return estado


def podar_candidatas(pasta: str) -> None:
    """Descarta as falas candidatas depois que o TTS concluiu (pulado ou pago)."""
    if not os.path.isfile(caminho(pasta)):
        shutil.rmtree(os.path.join(pasta, CANDIDATAS), ignore_errors=True)
        return
    estado = carregar(pasta)
    if "falas_candidatas" not in estado and not os.path.isdir(
            os.path.join(pasta, CANDIDATAS)):
        return
    shutil.rmtree(os.path.join(pasta, CANDIDATAS), ignore_errors=True)
    estado.pop("falas_candidatas", None)
    salvar(pasta, estado)


def esquecer_falas(pasta: str) -> None:
    """Apaga os recibos de fala quando o áudio pago saiu da pasta (fallback edge).

    Sem o wav, o recibo não vale nada; mantê-lo no sidecar só confunde a
    retomada. As falas candidatas (por insumo) ficam: elas guardam o wav pago
    até `marcar_ok('tts')` podá-las. Não cria sidecar onde ainda não há
    checkpoint."""
    if not os.path.isfile(caminho(pasta)):
        return
    estado = carregar(pasta)
    if not estado.get("falas_parciais"):
        return
    estado["falas_parciais"] = {}
    salvar(pasta, estado)


def esquecer_fala(pasta: str, nome: str) -> None:
    """Apaga o recibo de uma cena só (wav reaproveitado que não tem áudio).

    Descarta apenas aquele `fala-NN.wav` do checkpoint; as demais cenas pagas
    continuam valendo. Não cria sidecar onde ainda não há checkpoint."""
    if not os.path.isfile(caminho(pasta)):
        return
    estado = carregar(pasta)
    falas = estado.get("falas_parciais")
    if isinstance(falas, dict) and falas.pop(nome, None) is not None:
        salvar(pasta, estado)


def relancar_sem_causa(erro: BaseException) -> NoReturn:
    """Relança a exceção terminal sem a causa crua no traceback.

    Chamar de dentro de um `except` não basta: o Python recola a exceção
    tratada em `__context__` mesmo com `from None`, e a causa crua pode
    carregar segredo. Por isso o chamador levanta fora do bloco `except`, e
    aqui a causa e o contexto são limpos antes do `raise`."""
    erro.__cause__ = None
    erro.__context__ = None
    raise erro from None


def mensagem_esgotada(pasta: str, estado: dict) -> str:
    etapa = estado["esgotada"]
    tentativas = estado["tentativas"].get(etapa, 0)
    ultimo = redigir(str(estado.get("ultimo_erro") or "sem erro registrado"))
    return (
        f"recuperacao esgotada na etapa {etapa} apos {tentativas} tentativas; "
        f"ultimo erro: {ultimo}. precisa de uma pessoa: o job nao tenta de novo "
        f"sozinho; para liberar, zere esgotada e tentativas.{etapa} em "
        f"{caminho(pasta)}"
    )


def registrar_falha(pasta: str, etapa: str, erro: str) -> dict:
    """Conta a tentativa e grava o erro, que chega já redigido pelo chamador.

    Recebe texto, nunca a exceção crua do provedor: se o próprio `salvar`
    falhar (ex.: ENOSPC ao gravar o sidecar), o erro que sobe não carrega o
    segredo da falha original em `__context__`."""
    estado = carregar(pasta)
    estado["tentativas"][etapa] = int(estado["tentativas"].get(etapa, 0)) + 1
    estado["ultimo_erro"] = redigir(f"{etapa}: {erro}")
    if etapa in estado["concluidas"]:
        estado["concluidas"] = [c for c in estado["concluidas"] if c != etapa]
    invalidar_dependentes(pasta, etapa, estado)
    if estado["tentativas"][etapa] >= int(estado["teto"][etapa]):
        estado["esgotada"] = etapa
        salvar(pasta, estado)
        # A mensagem já vai redigida; não encadeia a causa crua (segredo).
        raise Esgotada(mensagem_esgotada(pasta, estado)) from None
    salvar(pasta, estado)
    return estado


def pode_pular(pasta: str, etapa: str) -> bool:
    estado = carregar(pasta)
    if etapa not in estado["concluidas"] or not artefatos_presentes(pasta, etapa):
        return False
    if etapa == "tts":
        saida = estado.get("saidas", {}).get("tts")
        hashes = estado.get("hash_artefatos_tts")
        return (isinstance(saida, dict) and "durs" in saida
                and isinstance(hashes, dict) and "narracao.mp3" in hashes
                and hashes == _hashes_audio(pasta))
    return True


def origem_imagem(pasta: str, nome: str) -> str | None:
    recibo = carregar(pasta).get("imagens_parciais", {}).get(nome)
    path = os.path.join(pasta, nome)
    if not recibo or not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return recibo["origem"] if digest == recibo["sha256"] else None


def registrar_imagem(pasta: str, nome: str, origem: str,
                     custo: dict | None = None) -> None:
    with open(os.path.join(pasta, nome), "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    estado = carregar(pasta)
    estado.setdefault("imagens_parciais", {})[nome] = {"origem": origem, "sha256": digest}
    if custo is not None:
        estado["custo_runware"] = copy.deepcopy(custo)
    salvar(pasta, estado)


def trilha_registrada(pasta: str) -> dict | None:
    """Trilha fixada na 1a escolha do episodio (`nome`, `sha256`, `pasta`), ou None."""
    if not os.path.isfile(caminho(pasta)):
        return None
    valor = carregar(pasta).get("trilha")
    if valor is None:
        return None
    if not isinstance(valor, dict):
        raise Permanente("trilha registrada na retomada invalida")
    nome = valor.get("nome")
    sha = valor.get("sha256")
    if (not isinstance(nome, str) or not nome.strip()
            or not isinstance(sha, str) or not sha.strip()):
        raise Permanente("trilha registrada na retomada incompleta")
    return valor


def registrar_trilha(pasta: str, caminho_trilha: str) -> dict:
    """Persiste basename, sha256 e pasta da trilha escolhida no sidecar."""
    digest = _digest_arquivo(caminho_trilha)
    if digest is None:
        raise Permanente(
            f"trilha {os.path.basename(caminho_trilha)}: arquivo ausente ou ilegivel"
        )
    registro = {
        "nome": os.path.basename(caminho_trilha),
        "sha256": digest,
        "pasta": os.path.dirname(os.path.abspath(caminho_trilha)),
    }
    estado = carregar(pasta)
    estado["trilha"] = registro
    salvar(pasta, estado)
    return registro


def recibo_fala(pasta: str, nome: str) -> dict | None:
    """Recibo da cena paga, só quando o wav no disco ainda é o que foi pago."""
    recibo = carregar(pasta).get("falas_parciais", {}).get(nome)
    if not isinstance(recibo, dict):
        return None
    path = os.path.join(pasta, nome)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return recibo if digest == recibo.get("sha256") else None


def fala_reaproveitavel(pasta: str, nome: str, insumo: str) -> dict | None:
    """Recibo da cena quando o insumo atual (texto/voz/estilo/modelo/base) é o
    mesmo que foi pago e o wav no disco bate com o sha256 gravado. Insumo
    diferente, arquivo ausente ou alterado devolvem None e a cena é sintetizada
    de novo.

    Antes de desistir, procura a mesma cena na área de candidatas (falas pagas
    resgatadas de outro staging ou do destino), indexada pelo insumo: a versão
    certa é instalada como `fala-NN.wav` e o recibo é gravado na hora."""
    recibo = recibo_fala(pasta, nome)
    if recibo is not None and recibo.get("insumo") == insumo:
        return recibo
    return _instalar_candidata(pasta, nome, insumo)


def _digest_arquivo(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


def _instalar_candidata(pasta: str, nome: str, insumo: str) -> dict | None:
    try:
        info = (carregar(pasta).get("falas_candidatas") or {}).get(insumo)
    except (OSError, ValueError, RuntimeError):
        return None
    if not isinstance(info, dict):
        return None
    candidata = os.path.join(pasta, CANDIDATAS, f"{insumo}.wav")
    if _digest_arquivo(candidata) != info.get("sha256"):
        return None
    try:
        shutil.copy2(candidata, os.path.join(pasta, nome))
    except OSError:
        return None
    registrar_fala(pasta, nome, insumo,
                   pausas_cortadas_s=float(info.get("pausas_cortadas_s") or 0.0))
    return recibo_fala(pasta, nome)


def _copiar_candidata(origem: str, alvo: str) -> None:
    """Copia para um temporário na pasta da candidata e troca com `os.replace`:
    uma queda no meio da cópia não deixa meia fala no lugar da versão boa."""
    fd, temporario = tempfile.mkstemp(dir=os.path.dirname(alvo),
                                      prefix=".tmp-", suffix=".wav")
    os.close(fd)
    try:
        shutil.copy2(origem, temporario)
        os.replace(temporario, alvo)
    except BaseException:
        # Queda no meio da cópia (inclusive KeyboardInterrupt/SystemExit) não
        # deixa o `.tmp-*.wav` no disco ao lado da candidata boa.
        try:
            os.remove(temporario)
        except OSError:
            pass
        raise


def guardar_candidatas(origem: str, destino: str, *, estrito: bool = False) -> bool:
    """Guarda as falas pagas de `origem` na área de candidatas de `destino`.

    O índice é o insumo da cena, não o nome do arquivo: dois órfãos com versões
    diferentes da mesma cena não se bloqueiam, e a retomada instala só a versão
    cujo insumo é o atual (`fala_reaproveitavel`). A fala é copiada (temporária
    + `os.replace`) e o índice só é salvo depois: uma queda deixa o `fala-NN.wav`
    com recibo ou a candidata indexada, nunca nenhum dos dois. Lê as falas do
    órfão tanto de `falas_parciais` quanto de `falas_candidatas`, e o wav só
    entra se o sha256 conferir.

    Devolve True só quando todas as falas válidas da origem estão confirmadas no
    destino com o mesmo sha256. `estrito=True` (fallback edge) propaga `OSError`
    em vez de engolir, para a instalação abortar antes de apagar as falas pagas.
    """
    try:
        estado_origem = carregar(origem)
    except (OSError, ValueError, RuntimeError):
        if estrito:
            raise
        return False
    itens: dict[str, tuple[str, float, str]] = {}
    candidatas = estado_origem.get("falas_candidatas")
    if isinstance(candidatas, dict):
        for insumo, info in candidatas.items():
            if not isinstance(insumo, str) or not isinstance(info, dict):
                continue
            sha = info.get("sha256")
            caminho_origem = os.path.join(origem, CANDIDATAS, f"{insumo}.wav")
            if not isinstance(sha, str) or _digest_arquivo(caminho_origem) != sha:
                continue
            itens[insumo] = (sha,
                             float(info.get("pausas_cortadas_s") or 0.0),
                             caminho_origem)
    falas = estado_origem.get("falas_parciais")
    if isinstance(falas, dict):
        for nome in sorted(falas):
            recibo = recibo_fala(origem, nome)
            if not isinstance(recibo, dict):
                continue
            insumo, sha = recibo.get("insumo"), recibo.get("sha256")
            if not isinstance(insumo, str) or not isinstance(sha, str):
                continue
            itens[insumo] = (sha,
                             float(recibo.get("pausas_cortadas_s") or 0.0),
                             os.path.join(origem, nome))
    if not itens:
        return True
    pasta_cand = os.path.join(destino, CANDIDATAS)
    ok = True
    for insumo in sorted(itens):
        sha, pausas, caminho_origem = itens[insumo]
        alvo = os.path.join(pasta_cand, f"{insumo}.wav")
        try:
            if _digest_arquivo(alvo) != sha:
                os.makedirs(pasta_cand, exist_ok=True)
                _copiar_candidata(caminho_origem, alvo)
            if _digest_arquivo(alvo) != sha:
                raise OSError(f"{alvo}: sha256 da fala paga nao confere")
            estado = carregar(destino)
            estado.setdefault("falas_candidatas", {})[insumo] = {
                "sha256": sha,
                "pausas_cortadas_s": round(pausas, 3),
            }
            salvar(destino, estado)
        except OSError:
            ok = False
            if estrito:
                raise
    return ok


def registrar_fala(pasta: str, nome: str, insumo: str,
                   pausas_cortadas_s: float = 0.0) -> None:
    """Grava o recibo da cena paga logo depois do wav final no disco.

    `insumo` é a impressão do que entra na chamada paga (texto, voz, estilo,
    modelo) e `sha256` é do wav que ficou; os cortes de silêncio acontecem
    antes, então a mídia reaproveitada é exatamente a que se pagou."""
    with open(os.path.join(pasta, nome), "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    estado = carregar(pasta)
    estado.setdefault("falas_parciais", {})[nome] = {
        "insumo": insumo,
        "sha256": digest,
        "pausas_cortadas_s": round(float(pausas_cortadas_s), 3),
    }
    salvar(pasta, estado)


def _erro_curto(texto: str) -> str:
    """Mensagem curta e já redigida, numa linha só, para o stdout da tentativa."""
    texto = " ".join(redigir(str(texto)).split())
    return texto if len(texto) <= 160 else texto[:157] + "..."


def executar(pasta: str, etapa: str, produzir):
    """Roda `produzir` e retenta falha passageira no mesmo job até o teto da
    etapa, com espera entre tentativas. Esgotamento e falha permanente não
    retentam; a etapa invalidada por `registrar_falha` não é pulada.

    Nada da exceção crua do provedor (que pode carregar segredo) sai do
    `except`: só o texto redigido. `registrar_falha` roda fora do bloco, então
    uma falha ao gravar o sidecar (ex.: ENOSPC) sobe sozinha, sem a falha do
    provedor em `__context__` em nenhuma profundidade da cadeia."""
    while True:
        estado = carregar(pasta)
        if estado.get("esgotada"):
            raise Esgotada(mensagem_esgotada(pasta, estado))
        if pode_pular(pasta, etapa):
            if etapa == "tts":
                podar_candidatas(pasta)
            return estado.get("saidas", {}).get(etapa)
        try:
            saida = produzir()
        except (Esgotada, Permanente, OrcamentoEsgotado):
            raise
        except Exception as erro:
            mensagem = redigir(str(erro))
        else:
            marcar_ok(pasta, etapa, saida if _jsonizavel(saida) else None)
            return saida
        try:
            estado = registrar_falha(pasta, etapa, mensagem)
        except Esgotada as falha:
            # Relançada fora do `except` do provedor: a causa crua (com
            # segredo) não pode ficar no `__context__` da exceção terminal.
            relancar_sem_causa(falha)
        espera = ESPERA_S.get(etapa, 0)
        print(f"{etapa}: tentativa {estado['tentativas'][etapa]}/"
              f"{estado['teto'][etapa]} falhou ({_erro_curto(mensagem)}); "
              f"nova tentativa em {espera}s", flush=True)
        _dormir(espera)


def _jsonizavel(valor) -> bool:
    try:
        json.dumps(valor)
    except (TypeError, ValueError):
        return False
    return True


def retomar(origem: str, staging: str) -> dict | None:
    """Copia sidecar e artefatos de um destino incompleto para o staging."""
    if not os.path.isfile(caminho(origem)):
        return None
    estado = carregar(origem)
    os.makedirs(staging, exist_ok=True)
    nomes = [ARQUIVO, "roteiro.json", "narracao.json", "manifesto.json", "post.md",
             "template.json", "roteiro_template.json",
             "legendas.srt", "legendas.ass", "alinhamento.json", "narracao.mp3", "temporada.json",
             "plano_visual.json", "gastos.jsonl"]
    for nome in nomes:
        src = os.path.join(origem, nome)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(staging, nome))
    for padrao in ("fala-*.mp3", "fala-*.wav", "cena-*.png", "imagem-*.png",
                   "recorte-*.png", "fundo-*.png"):
        for src in glob.glob(os.path.join(origem, padrao)):
            shutil.copy2(src, os.path.join(staging, os.path.basename(src)))
    for src in glob.glob(os.path.join(origem, CANDIDATAS, "*.wav")):
        os.makedirs(os.path.join(staging, CANDIDATAS), exist_ok=True)
        shutil.copy2(src, os.path.join(staging, CANDIDATAS, os.path.basename(src)))
    # T2 Animado guarda roteiro mínimo e mídia paga do piloto em `t2/`: a
    # retomada traz a mídia, inclusive de stagings anteriores com um kit local.
    for subpasta in ("t2", "ficha", "atlas"):
        midia = os.path.join(origem, subpasta)
        if os.path.isdir(midia):
            shutil.copytree(midia, os.path.join(staging, subpasta), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("kit", "node_modules"))
    salvar(staging, estado)
    return estado


def travar_staging(staging: str) -> int:
    """Trava o diretorio do staging enquanto a geracao o usa; devolve o fd.

    O flock e exclusivo e bloqueante: a geracao dona segura a trava ate
    fechar o fd. Outro processo detecta a trava em `_staging_vivo` e nao adota
    um staging ainda em uso."""
    fd = os.open(staging, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _staging_vivo(pasta: str) -> bool:
    """True se outro processo ainda segura a trava do staging."""
    try:
        fd = os.open(pasta, os.O_RDONLY)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False
    finally:
        os.close(fd)


def _progresso_checkpoint(pasta: str, estado: dict,
                          recente: float) -> tuple[int, int, int, float]:
    """Chave de progresso para checkpoints compatíveis:
    (etapas, imagens parciais, falas pagas válidas, mtime).

    O recibo de fala só conta com o wav no disco e o sha256 igual: um órfão que
    pagou duas cenas vence o mais recente que não pagou nenhuma — a retomada não
    paga de novo o que já está no disco.
    """
    concluidas = estado.get("concluidas")
    qtd = len(concluidas) if isinstance(concluidas, list) else -1
    parciais = estado.get("imagens_parciais")
    n_parciais = len(parciais) if isinstance(parciais, dict) else 0
    falas = estado.get("falas_parciais")
    n_falas = sum(1 for nome in (falas if isinstance(falas, dict) else {})
                  if recibo_fala(pasta, nome) is not None)
    return (qtd, n_parciais, n_falas, recente)


def _candidatos_orfaos(out_dir: str, slug: str,
                       excluir: str | None = None) -> list[tuple[int, int, int, float, str]]:
    """Stagings orfaos (nao travados por processo vivo) com sidecar valido, do mais avancado ao menos."""
    atual = os.path.abspath(excluir) if excluir else None
    candidatos: list[tuple[int, int, int, float, str]] = []
    for pasta in glob.glob(os.path.join(out_dir, f".{slug}.staging-*")):
        if (not os.path.isdir(pasta)
                or (atual is not None and os.path.abspath(pasta) == atual)
                or _staging_vivo(pasta)):
            continue
        if not os.path.isfile(caminho(pasta)):
            continue
        try:
            estado = carregar(pasta)
            recente = os.path.getmtime(caminho(pasta))
        except (OSError, ValueError, RuntimeError, AttributeError):
            continue
        concluidas = estado.get("concluidas")
        if not isinstance(concluidas, list):
            continue
        qtd, n_parciais, n_falas, _ = _progresso_checkpoint(pasta, estado, recente)
        candidatos.append((qtd, n_parciais, n_falas, recente, pasta))
    candidatos.sort(key=lambda item: item[:4], reverse=True)
    return candidatos


def _insumos_compativeis(estado_a: dict, estado_b: dict) -> bool:
    """True se dois checkpoints compartilham os mesmos insumos para comparar progresso.

    `None` (sidecar legado/sem `atualizar_insumos`) não é coringa: só é compatível
    com outro lado também sem hash, preservando transitividade no seletor."""
    if estado_a.get("hash_roteiro") != estado_b.get("hash_roteiro"):
        return False
    ia = estado_a.get("hash_insumos")
    ib = estado_b.get("hash_insumos")
    if not isinstance(ia, dict):
        ia = {}
    if not isinstance(ib, dict):
        ib = {}
    for etapa in set(ia) | set(ib):
        if ia.get(etapa) != ib.get(etapa):
            return False
    return True


def _insumos_divergentes(estado_a: dict, estado_b: dict) -> bool:
    """True só quando ambos os lados têm hash conhecido e eles divergem."""
    ha, hb = estado_a.get("hash_roteiro"), estado_b.get("hash_roteiro")
    if ha is not None and hb is not None and ha != hb:
        return True
    ia = estado_a.get("hash_insumos")
    ib = estado_b.get("hash_insumos")
    if isinstance(ia, dict) and isinstance(ib, dict):
        for etapa in set(ia) & set(ib):
            if ia[etapa] is not None and ib[etapa] is not None and ia[etapa] != ib[etapa]:
                return True
    return False


def _selecionar_checkpoint(
    entradas: list[tuple[str, dict, float, bool]],
) -> str | None:
    """Seletor único sobre `{destino} ∪ candidatos`:
    usa os insumos do checkpoint mais recente e, entre os compatíveis com ele,
    escolhe o maior progresso `(len(concluidas), len(imagens_parciais),
    falas pagas válidas, mtime)`."""
    if not entradas:
        return None
    ref = max(
        entradas,
        key=lambda item: (item[2], _progresso_checkpoint(item[0], item[1], item[2]),
                          not item[3]),
    )
    compativeis = [item for item in entradas if _insumos_compativeis(item[1], ref[1])]
    vencedor = max(
        compativeis,
        key=lambda item: (_progresso_checkpoint(item[0], item[1], item[2]), item[3]),
    )
    return vencedor[0]


def _carregar_entradas_orfaos(
    candidatos: list[tuple[int, int, int, float, str]],
) -> list[tuple[str, dict, float, bool]]:
    entradas: list[tuple[str, dict, float, bool]] = []
    for _, _, _, recente, pasta in candidatos:
        try:
            estado = carregar(pasta)
        except (OSError, ValueError, RuntimeError):
            continue
        entradas.append((pasta, estado, recente, False))
    return entradas


def _orfao_tem_midia_exclusiva(pasta: str, vencedor: str, estado_vencedor: dict) -> bool:
    """True se o órfão não tem divergência comprovada com `vencedor` e guarda
    mídia paga válida (sha confere) ausente em `vencedor`, ou se não der para
    decidir com segurança. As falas pagas não entram nesta conta: elas já foram
    resgatadas para a área de candidatas do vencedor por insumo."""
    try:
        estado_orfao = carregar(pasta)
        if _insumos_divergentes(estado_orfao, estado_vencedor):
            return False
        if pode_pular(pasta, "tts") and not pode_pular(vencedor, "tts"):
            return True
        if pode_pular(pasta, "imagens") and not pode_pular(vencedor, "imagens"):
            return True
        parciais = estado_orfao.get("imagens_parciais") or {}
        if not isinstance(parciais, dict):
            return True
        for nome in parciais:
            if origem_imagem(pasta, nome) is not None and origem_imagem(vencedor, nome) is None:
                return True
        return False
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        return True


def limpar_orfaos_pos_promocao(out_dir: str, slug: str) -> None:
    """Remove stagings órfãos restantes (não travados por processo vivo) e seus
    relatórios de custo depois que a promoção do episódio concluiu."""
    sufixo = ".custo-runware.json"
    prefixo = os.path.join(out_dir, f".{slug}.staging-")
    for entrada in glob.glob(prefixo + "*"):
        if entrada.endswith(sufixo):
            pasta = entrada[:-len(sufixo)]
            if os.path.isdir(pasta) and _staging_vivo(pasta):
                continue
            try:
                os.remove(entrada)
            except OSError:
                pass
        elif os.path.isdir(entrada):
            if _staging_vivo(entrada):
                continue
            shutil.rmtree(entrada, ignore_errors=True)
            relatorio = entrada + sufixo
            if os.path.isfile(relatorio):
                try:
                    os.remove(relatorio)
                except OSError:
                    pass


def _limpar_orfaos(
    candidatos: list[tuple[int, int, int, float, str]],
    *,
    vencedor: str | None = None,
    origem_adotada: str | None = None,
) -> None:
    """Remove os stagings órfãos já superados e seus relatórios de custo.

    Antes de apagar, guarda as falas pagas do órfão (wav + recibo) na área de
    candidatas do vencedor, indexadas pelo insumo: a limpeza não pode levar
    embora uma cena paga cujo insumo continua o mesmo, nem descartar a versão
    certa só porque o vencedor tem outra versão da mesma cena. Preserva
    qualquer órfão compatível com `vencedor` que tenha outra mídia paga (sha
    confere) ausente nele, e preserva na dúvida. As falas resgatadas só são
    podadas quando o TTS conclui (`marcar_ok('tts')`).
    """
    estado_vencedor: dict | None = None
    if vencedor is not None:
        try:
            estado_vencedor = carregar(vencedor)
        except (OSError, ValueError, RuntimeError):
            return
    adotada_abs = os.path.abspath(origem_adotada) if origem_adotada else None
    for _, _, _, _, pasta in candidatos:
        if vencedor is not None and estado_vencedor is not None:
            if adotada_abs is None or os.path.abspath(pasta) != adotada_abs:
                if not guardar_candidatas(pasta, vencedor):
                    # Cópia incompleta: apagar o órfão levaria embora a fala
                    # paga que não chegou ao vencedor.
                    continue
                if _orfao_tem_midia_exclusiva(pasta, vencedor, estado_vencedor):
                    continue
        shutil.rmtree(pasta, ignore_errors=True)
        sobra = pasta + ".custo-runware.json"
        if os.path.isfile(sobra):
            os.remove(sobra)


def _destino_concluido(destino: str) -> bool:
    """True quando o destino já tem `short.mp4` promovido (não é crash incompleto)."""
    return os.path.isfile(os.path.join(destino, "short.mp4"))


def _escolher_orfao_para_retomada(
    out_dir: str,
    slug: str,
    destino: str,
    excluir: str | None = None,
) -> tuple[str | None, list[tuple[int, int, int, float, str]]]:
    """Avalia `{destino} ∪ candidatos` no seletor único; devolve `(melhor_orfao, candidatos)`."""
    candidatos = _candidatos_orfaos(out_dir, slug, excluir=excluir)
    if not candidatos:
        return None, []
    entradas = _carregar_entradas_orfaos(candidatos)
    if os.path.isfile(caminho(destino)) and not _destino_concluido(destino):
        estado_dest = carregar(destino)
        recente_dest = os.path.getmtime(caminho(destino))
        entradas.append((destino, estado_dest, recente_dest, True))
    vencedor = _selecionar_checkpoint(entradas)
    if vencedor is None or os.path.abspath(vencedor) == os.path.abspath(destino):
        return None, candidatos
    return vencedor, candidatos


def pasta_retomada(out_dir: str, slug: str) -> str | None:
    """Pasta de onde a retomada leria sidecar/artefatos (destino ou melhor orfao), sem alterar o disco."""
    destino = os.path.join(out_dir, slug)
    try:
        orfao, _ = _escolher_orfao_para_retomada(out_dir, slug, destino)
    except (OSError, ValueError, RuntimeError):
        return None
    if orfao is not None:
        return orfao
    if os.path.isfile(caminho(destino)) and not _destino_concluido(destino):
        try:
            carregar(destino)
        except (OSError, ValueError, RuntimeError):
            return None
        return destino
    return None


def adotar_orfao(out_dir: str, slug: str, staging: str,
                 origem: str | None = None) -> dict | None:
    """Retoma o staging orfao mais avancado de um crash.

    Um crash sem `except` (SIGKILL) nao passa por `preservar`: o sidecar e a
    midia paga ficam no staging temporario. Adota a `origem` escolhida (ou o
    melhor orfao pelo seletor unico), copia os mesmos artefatos de `retomar` e
    so depois apaga os orfaos superados (com o relatorio de custo
    correspondente), preservando qualquer orfao compativel com midia paga
    ausente no vencedor. Staging travado por outro processo (geracao viva) nao
    e orfao. Sem `recuperacao.json` no orfao nao ha retomada. Falha ao copiar
    a fala paga do destino propaga antes de escrever no destino ou apagar
    orfao: nada e perdido e a rodada seguinte reaproveita o recibo."""
    candidatos = _candidatos_orfaos(out_dir, slug, excluir=staging)
    if origem is None:
        if not candidatos:
            return None
        origem = _selecionar_checkpoint(_carregar_entradas_orfaos(candidatos))
        if origem is None:
            return None
    adotado = retomar(origem, staging)
    if adotado is None:
        return None
    destino = os.path.join(out_dir, slug)
    if os.path.abspath(origem) != os.path.abspath(destino):
        # O vencedor veio de outro staging: a cena paga que só existe no
        # destino canônico entra como candidata por insumo, senão a retomada
        # paga de novo o que já estava no disco. `estrito`: se a cópia falhar
        # (ENOSPC), aborta antes de `preservar`/`_limpar_orfaos` — o destino
        # fica com o recibo da fala paga e os órfãos no disco.
        guardar_candidatas(destino, staging, estrito=True)
    relatorio = origem + ".custo-runware.json"
    if os.path.isfile(relatorio):
        shutil.copy2(relatorio, staging + ".custo-runware.json")
    _limpar_orfaos(candidatos, vencedor=staging, origem_adotada=origem)
    return adotado


def preservar(staging: str, destino: str, pronto: str | None) -> None:
    """Guarda o incompleto no destino. Não substitui episódio pronto, publicação,
    episódio já promovido (`short.mp4`), nem um canônico sem sidecar de recuperação."""
    if (pronto or _destino_concluido(destino)
            or os.path.isfile(os.path.join(destino, "publicacao.json"))):
        return
    if not os.path.isfile(caminho(staging)):
        return
    if os.path.isdir(destino) and not os.path.isfile(caminho(destino)):
        try:
            next(os.scandir(destino))
        except StopIteration:
            pass
        else:
            return
    os.makedirs(destino, exist_ok=True)
    anterior = carregar(destino).get("hash_insumos", {}).get("imagens")
    atual = carregar(staging).get("hash_insumos", {}).get("imagens")
    if anterior and anterior != atual:
        _apagar_padroes(destino, ARTEFATOS["imagens"])
    retomar(staging, destino)
