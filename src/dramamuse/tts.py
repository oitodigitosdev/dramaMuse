"""Narracao por perfil. O PT usa edge-tts (sintese por cena, sincronia
fala-imagem garantida) com ajuste de ritmo; o en_folclore (M5) tenta o Gemini
TTS e, sem chave ou com erro, cai para o edge en-US **no episodio inteiro** —
nunca mistura vozes no mesmo episodio e registra o provedor usado.

Usa WordBoundary quando o servico envia; senao SentenceBoundary distribuido
por palavra; senao divide a duracao real medida. Audio real nunca e descartado;
sem audio do edge-tts so o dry-run segue (com silencio estimado).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import glob
import os
import re
import subprocess
import threading
import time
import tempfile
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import tts_gemini
from .custo import OrcamentoEsgotado, reservar, contagens
from .contrato import perfil_ativo
from .utils import redigir, validar_audio

VOZ_PADRAO = "pt-BR-AntonioNeural"
VOZ_PADRAO_EN = "en-US-ChristopherNeural"  # fallback edge do perfil EN (voz do M5)
# Vozes Gemini por personagem da temporada (OIT-67). Opcional: um `voz_personagem`
# por cena escolhe a voz; ausente/desconhecida cai na voz padrao (narracao). Trocar
# a voz nao muda o texto enviado ao TTS — o custo e por caractere total, entao o
# mapeamento nunca pode acrescentar caractere as falas.
VOZES_PERSONAGEM = {
    "narrador": "Kore",
    "protagonista": "Puck",
    "antagonista": "Charon",
}
RITMO_PCT = 10  # ritmo agil de short; voz grave preservada
SEGUNDOS_POR_PALAVRA = 0.365  # medido: 2,74 palavras/s nos episodios reais (silencio do dry-run)
RETRIES_CENA_MAX = 2  # retries de cena do Gemini por episodio (teto P16)
PAUSA_RETRY_S = 1.5
TTS_WORKERS_PADRAO = 4

# Duracoes ja medidas por ffprobe, indexadas pelo estado do arquivo. O cache
# evita repetir o probe no mesmo arquivo, mas invalida assim que ele muda.
_MEDICOES: dict[tuple[str, int, int, int], float] = {}
_MEDICOES_LOCK = threading.Lock()


def _chave_arquivo(caminho: str) -> tuple[str, int, int, int] | None:
    try:
        st = os.stat(caminho)
    except OSError:
        return None
    return (os.path.abspath(caminho), st.st_ino, st.st_size, st.st_mtime_ns)


def _registrar_duracao(caminho: str, dur: float) -> None:
    chave = _chave_arquivo(caminho)
    if chave is None:
        return
    with _MEDICOES_LOCK:
        if len(_MEDICOES) > 64:
            _MEDICOES.clear()
        _MEDICOES[chave] = dur


def _duracao_medida(caminho: str) -> float | None:
    chave = _chave_arquivo(caminho)
    if chave is None:
        return None
    with _MEDICOES_LOCK:
        return _MEDICOES.get(chave)


def _tts_workers(total: int) -> int:
    bruto = os.getenv("DRAMAMUSE_TTS_WORKERS")
    if bruto is not None:
        try:
            configurado = int(bruto.strip())
        except ValueError:
            configurado = 0
        if configurado > 0:
            return max(1, min(configurado, total))
    return max(1, min(TTS_WORKERS_PADRAO, total))

# OIT-73: cadencia do fallback edge por estilo de voz. O PT nao usa estilo por
# cena; o EN usa quando o Gemini cai para o edge no episodio inteiro.
_ESTILO_EDGE = {
    "suspense": "+2%",
    "neutro": "+8%",
    "urgente": "+18%",
    "sussurro": "-2%",
}


def voz_padrao(ct=None) -> str:
    """Voz TTS padrao do perfil ativo (no EN, a voz do fallback edge)."""
    ct = ct or perfil_ativo()
    return VOZ_PADRAO_EN if ct.tomadas else VOZ_PADRAO


def voz_de_personagem(nome: str | None) -> str | None:
    """Voz Gemini do personagem, ou None (fallback para a narracao).

    A chave e o `voz_personagem` da cena (papel, nao o nome de uma voz): `narrador`,
    `protagonista` ou `antagonista`. Desconhecida ou vazia devolve None."""
    if not nome:
        return None
    chave = str(nome).strip().lower()
    return VOZES_PERSONAGEM.get(chave)


def ritmo_para(duracao: float, ct=None) -> int:
    """Rate do edge-tts que leva a narracao medida no ritmo base ao alvo do contrato
    do perfil, limitado a +-ajuste_ritmo_max_pct pontos (a duracao cai com 1/velocidade).
    Perfis com ajuste 0 (EN, sem rate) nao mudam o ritmo."""
    ct = ct or perfil_ativo()
    alvo = round(((1 + RITMO_PCT / 100) * duracao / ct.duracao_alvo_s - 1) * 100)
    lim = ct.ajuste_ritmo_max_pct
    return max(RITMO_PCT - lim, min(RITMO_PCT + lim, alvo))


def distribuir_palavras(texto: str, inicio_ms: int, fim_ms: int) -> list[dict]:
    """Divide o intervalo da frase entre as palavras, proporcional ao tamanho."""
    palavras = texto.split()
    pesos = [max(1, len(p)) for p in palavras]
    total = sum(pesos)
    dur = fim_ms - inicio_ms
    marcas, t = [], inicio_ms
    for i, p in enumerate(palavras):
        fatia = dur * pesos[i] // total if i < len(palavras) - 1 else fim_ms - t
        marcas.append({"word": p, "start_ms": t, "end_ms": t + fatia})
        t += fatia
    return marcas


async def _falar(texto: str, voz: str, destino: str, ritmo: int = RITMO_PCT,
                 boundary: Literal["WordBoundary", "SentenceBoundary"] | None = None
                 ) -> tuple[list[dict], list[dict], bool]:
    """Retorna (palavras, frases_brutas, tem_audio). Tempos em ms, locais ao arquivo."""
    import edge_tts
    reservar("tts_edge")

    palavras: list[dict] = []
    frases: list[dict] = []
    tem_audio = False
    comm = (edge_tts.Communicate(texto, voz, rate=f"{ritmo:+d}%", boundary=boundary)
            if boundary else edge_tts.Communicate(texto, voz, rate=f"{ritmo:+d}%"))
    async for pedaco in comm.stream():
        if pedaco["type"] == "audio":
            with open(destino, "ab") as f:
                f.write(pedaco["data"])
            tem_audio = True
        elif pedaco["type"] == "WordBoundary":
            palavras.append(
                {"word": pedaco["text"], "start_ms": pedaco["offset"] // 10000,
                 "end_ms": (pedaco["offset"] + pedaco["duration"]) // 10000}
            )
        elif pedaco["type"] == "SentenceBoundary":
            frases.append(pedaco)
    return palavras, frases, tem_audio


def _montar_sentencas(palavras: list[dict], frases_raw: list[dict],
                      texto: str, dur: float) -> list[dict]:
    """Agrupa marcas em sentencas {inicio, fim, palavras} com tempos em segundos."""
    if palavras and frases_raw:
        sents = []
        for fr in frases_raw:
            ini, fim = fr["offset"] / 1e7, (fr["offset"] + fr["duration"]) / 1e7
            dentro = [p for p in palavras if ini - 0.05 <= p["start_ms"] / 1000 <= fim + 0.05]
            if dentro:
                sents.append({"inicio": dentro[0]["start_ms"] / 1000.0,
                              "fim": dentro[-1]["end_ms"] / 1000.0, "palavras": dentro,
                              "origem_tempos": "provider_word_boundary"})
        if sents:
            return sents
    if palavras:
        return [{"inicio": palavras[0]["start_ms"] / 1000.0,
                 "fim": palavras[-1]["end_ms"] / 1000.0, "palavras": palavras,
                 "origem_tempos": "provider_word_boundary"}]
    if frases_raw:
        sents = []
        for fr in frases_raw:
            ini, fim = fr["offset"] // 10000, (fr["offset"] + fr["duration"]) // 10000
            sents.append({"inicio": ini / 1000.0, "fim": fim / 1000.0,
                          "palavras": distribuir_palavras(fr["text"], ini, fim),
                          "origem_tempos": "estimated_sentence_distribution"})
        return sents
    return [{"inicio": 0.0, "fim": dur,
             "palavras": distribuir_palavras(texto, 0, int(dur * 1000)),
             "origem_tempos": "estimated_duration_distribution"}]


def _silencio_estimado(texto: str, destino: str) -> tuple[list[dict], float]:
    palavras = texto.split()
    dur = max(4.0, len(palavras) * SEGUNDOS_POR_PALAVRA)
    passo = dur * 1000 / max(1, len(palavras))
    marcas = [{"word": w, "start_ms": int(i * passo), "end_ms": int((i + 1) * passo)}
              for i, w in enumerate(palavras)]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"anullsrc=r=44100:cl=mono:d={dur:.1f}",
                    "-c:a", "libmp3lame", destino], check=True)
    return marcas, dur


def duracao_audio(caminho: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration", "-of", "csv=p=0", caminho],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def duracao_s(caminho: str) -> float:
    """Alias historico de `duracao_audio` (duracao em segundos)."""
    return duracao_audio(caminho)


@dataclass
class Cena:
    """Cena minima para narrar uma fala. O pipeline usa dicts; os dois valem."""
    id: int
    fala: str
    estilo_voz: str | None = None


def _campo(c, nome: str, padrao=None):
    if isinstance(c, dict):
        return c.get(nome, padrao)
    return getattr(c, nome, padrao)


def _ritmo_de_estilo(estilo: str | None, padrao: int = RITMO_PCT) -> int:
    """Converte o preset de `_ESTILO_EDGE` no rate inteiro do edge-tts."""
    bruto = _ESTILO_EDGE.get((estilo or "").strip().lower())
    if not bruto:
        return padrao
    try:
        return int(bruto.rstrip("%"))
    except ValueError:
        return padrao


def _silencios(caminho: str, ruido_db: float = -38.0,
               minimo_s: float = 0.05) -> list[tuple[float, float]]:
    """Intervalos de silencio (segundos, no tempo do arquivo) via silencedetect."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-i", caminho,
                        "-af", f"silencedetect=n={ruido_db:g}dB:d={minimo_s:g}",
                        "-f", "null", "-"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "ffmpeg falhou").strip().splitlines()[-1])
    achados: list[tuple[float, float]] = []
    inicio = None
    for linha in r.stderr.splitlines():
        if "silence_start:" in linha:
            try:
                inicio = float(linha.split("silence_start:", 1)[1].split()[0])
            except (IndexError, ValueError):
                inicio = None
        elif "silence_end:" in linha and inicio is not None:
            try:
                fim = float(linha.split("silence_end:", 1)[1].split()[0])
            except (IndexError, ValueError):
                continue
            achados.append((inicio, fim))
            inicio = None
    if inicio is not None:  # silencio que vai ate o fim do arquivo
        achados.append((inicio, duracao_audio(caminho)))
    return achados


def _formato_audio(caminho: str) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=format_name", "-of", "csv=p=0", caminho],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip().lower()


def _cortar_silencio_bordas_medindo(
        caminho_mp3: str, inicio_max_s: float = 1.5, fim_max_s: float = 1.5,
        margem_s: float = 0.06, *, inicio: bool = True
) -> tuple[tuple[float, float], float]:
    """Como `cortar_silencio_bordas`, devolvendo tambem a duracao final do arquivo."""
    dur = duracao_s(caminho_mp3)
    try:
        silencios = _silencios(caminho_mp3)
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao medi o silencio de bordas de {os.path.basename(caminho_mp3)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        _registrar_duracao(caminho_mp3, dur)
        return (0.0, 0.0), dur
    corte_ini = corte_fim = 0.0
    if silencios:
        if inicio:
            ini, fim = silencios[0]
            if ini <= 0.05:
                corte_ini = min(max(0.0, fim - margem_s), max(0.0, inicio_max_s))
        ini, fim = silencios[-1]
        if dur - fim <= 0.08:
            corte_fim = min(max(0.0, dur - ini - margem_s), max(0.0, fim_max_s))
    if dur - corte_ini - corte_fim < 0.25:
        _registrar_duracao(caminho_mp3, dur)
        return (0.0, 0.0), dur
    if corte_ini == 0.0 and corte_fim == 0.0:
        _registrar_duracao(caminho_mp3, dur)
        return (0.0, 0.0), dur
    base, ext = os.path.splitext(caminho_mp3)
    tmp = f"{base}.bordas{ext}"
    fim_abs = dur - corte_fim
    try:
        formato = _formato_audio(caminho_mp3)
    except Exception:  # noqa: BLE001 - decide pelo sufixo quando o probe falha
        formato = "mp3" if ext.lower() == ".mp3" else "wav"
    mp3 = "mp3" in formato
    codec = ["-c:a", "libmp3lame", "-q:a", "2"] if mp3 else ["-c:a", "pcm_s16le"]
    saida = ["-f", "mp3"] if mp3 else ["-f", "wav"]
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{corte_ini:.3f}",
                        "-to", f"{fim_abs:.3f}", "-i", caminho_mp3, *codec,
                        *saida, tmp],
                       check=True, capture_output=True, timeout=120)
        if os.path.getsize(tmp) == 0:
            raise RuntimeError("corte vazio")
        dur_final = duracao_s(tmp)
        if dur_final <= 0:
            raise RuntimeError("corte sem audio")
        os.replace(tmp, caminho_mp3)
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao cortei as bordas de {os.path.basename(caminho_mp3)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        if os.path.exists(tmp):
            os.remove(tmp)
        _registrar_duracao(caminho_mp3, dur)
        return (0.0, 0.0), dur
    _registrar_duracao(caminho_mp3, dur_final)
    return (round(corte_ini, 3), round(corte_fim, 3)), dur_final


def cortar_silencio_bordas(caminho_mp3: str, inicio_max_s: float = 1.5,
                           fim_max_s: float = 1.5,
                           margem_s: float = 0.06, *,
                           inicio: bool = True) -> tuple[float, float]:
    """Tira o silencio das duas bordas, mantendo `margem_s` para nao cortar
    consoante. Devolve `(corte_ini_s, corte_fim_s)`; `(0, 0)` quando nao ha o
    que cortar, o arquivo nao tem audio valido ou sobraria menos de 0,25 s.

    `inicio=False` corta so a borda final: a pausa antes da cena continua no
    audio (OIT-69), enquanto o silencio morto do fim sai do mesmo jeito.

    O corte e refeito no proprio arquivo (mp3 com libmp3lame; wav com pcm).
    """
    corte, _dur = _cortar_silencio_bordas_medindo(
        caminho_mp3, inicio_max_s, fim_max_s, margem_s, inicio=inicio)
    return corte


def _deslocar_marcas(marcas: list[dict], corte_ini_s: float,
                     dur_s: float) -> list[dict]:
    """Recua as palavras pelo corte inicial e prende em [0, dur], sem sobrepor."""
    corte_ms = int(round(float(corte_ini_s) * 1000))
    dur_ms = max(1, int(round(float(dur_s) * 1000)))
    saida: list[dict] = []
    anterior = 0
    for m in marcas:
        ini = int(m.get("start_ms", 0)) - corte_ms
        fim = int(m.get("end_ms", ini + 1)) - corte_ms
        ini = min(max(0, ini), dur_ms)
        ini = max(ini, anterior)
        if ini >= dur_ms:
            ini = max(0, dur_ms - 1)
        fim = min(max(fim, ini + 1), dur_ms)
        if fim <= ini:
            fim = min(dur_ms, ini + 1)
        saida.append({**m, "start_ms": ini, "end_ms": fim})
        anterior = fim
    return saida


def _deslocar_sentencas(sentencas: list[dict], corte_ini_s: float,
                        dur_s: float) -> list[dict]:
    """Desloca sentencas e palavras pelo corte inicial, recomputando os limites."""
    saida = []
    for s in sentencas:
        palavras = _deslocar_marcas(list(s.get("palavras") or []), corte_ini_s, dur_s)
        if palavras:
            ini = palavras[0]["start_ms"] / 1000.0
            fim = palavras[-1]["end_ms"] / 1000.0
        else:
            ini = min(max(0.0, float(s.get("inicio", 0.0)) - corte_ini_s), float(dur_s))
            fim = min(float(dur_s), max(ini, float(s.get("fim", 0.0)) - corte_ini_s))
        saida.append({**s, "inicio": ini, "fim": fim, "palavras": palavras})
    return saida


def _detectar_ilhas_fala(caminho_audio: str, inicio_ms: int,
                         fim_ms: int, dur_s: float | None = None
                         ) -> list[tuple[int, int]]:
    janela = max(0, int(fim_ms) - int(inicio_ms))
    base = [(int(inicio_ms), int(fim_ms))]
    if janela <= 0:
        return base
    try:
        silencios = _silencios(caminho_audio, ruido_db=-35.0, minimo_s=0.08)
        dur = dur_s if dur_s is not None else duracao_s(caminho_audio)
        dur_arquivo_ms = int(round(dur * 1000))
    except Exception:  # noqa: BLE001 - sem medida, a janela inteira e fala
        return base
    janela_efetiva = min(janela, max(0, dur_arquivo_ms - int(inicio_ms)))
    if janela_efetiva <= 0:
        return base
    cortes = []
    for ini_s, fim_s in silencios:
        ini = int(round(ini_s * 1000)) - int(inicio_ms)
        fim = int(round(fim_s * 1000)) - int(inicio_ms)
        ini = max(0, min(janela_efetiva, ini))
        fim = max(0, min(janela_efetiva, fim))
        if fim - ini >= 40:
            cortes.append((ini, fim))
    ilhas: list[tuple[int, int]] = []
    cursor = 0
    for ini, fim in sorted(cortes):
        if ini - cursor >= 40:
            ilhas.append((int(inicio_ms) + cursor, int(inicio_ms) + ini))
        cursor = max(cursor, fim)
    if janela_efetiva - cursor >= 40:
        ilhas.append((int(inicio_ms) + cursor, int(inicio_ms) + janela_efetiva))
    return ilhas or base


def detectar_ilhas_fala(caminho_audio: str, inicio_ms: int,
                        fim_ms: int) -> list[tuple[int, int]]:
    """Ilhas de fala (ms, no mesmo eixo de `inicio_ms`) entre as pausas internas.

    Sem pausa detectavel, arquivo ilegivel ou janela vazia, devolve a janela
    inteira como uma unica ilha.
    """
    return _detectar_ilhas_fala(caminho_audio, inicio_ms, fim_ms)


_PONTUACAO_FIM = re.compile(r"[.,!?:;—]$")


def _repartir_palavras(palavras: list[str],
                       ilhas: list[tuple[int, int]]) -> list[list[str]]:
    """Reparte as palavras entre as ilhas por duracao e peso de caracteres,
    preferindo terminar o grupo depois de pontuacao."""
    n, k = len(palavras), len(ilhas)
    durs = [max(1, fim - ini) for ini, fim in ilhas]
    pesos = [len(p) + 1 for p in palavras]
    grupos: list[list[str]] = []
    inicio = 0
    restante_peso = sum(pesos)
    restante_dur = sum(durs)
    for i in range(k - 1):
        minimo_restante = k - i - 1
        alvo = restante_peso * durs[i] / max(1, restante_dur)
        fim = inicio
        acumulado = 0
        while fim < n - minimo_restante:
            acumulado += pesos[fim]
            fim += 1
            if acumulado >= alvo:
                break
        limite_baixo = max(inicio + 1, fim - 2)
        limite_alto = min(n - minimo_restante, fim + 2)
        melhor, melhor_score = fim, None
        for cand in range(limite_baixo, limite_alto + 1):
            if cand <= inicio:
                continue
            desvio = abs(sum(pesos[inicio:cand]) - alvo)
            score = (0 if _PONTUACAO_FIM.search(palavras[cand - 1]) else 1, desvio)
            if melhor_score is None or score < melhor_score:
                melhor_score, melhor = score, cand
        grupos.append(palavras[inicio:melhor])
        restante_peso -= sum(pesos[inicio:melhor])
        restante_dur -= durs[i]
        inicio = melhor
    grupos.append(palavras[inicio:])
    return grupos


def distribuir_palavras_acustico(fala: str, inicio_ms: int, fim_ms: int,
                                 caminho_audio: str | None = None,
                                 ilhas: list[tuple[int, int]] | None = None
                                 ) -> list[dict]:
    """Distribui as palavras nas ilhas de fala medidas, pulando as pausas.

    Sem `ilhas`, mede em `caminho_audio`. Com uma ilha so (ou sem audio), cai
    na distribuicao uniforme de `distribuir_palavras`, que continua igual.
    """
    palavras = fala.split()
    if not palavras:
        return []
    if ilhas is None and caminho_audio:
        ilhas = detectar_ilhas_fala(caminho_audio, inicio_ms, fim_ms)
    validas = []
    for ini, fim in ilhas or []:
        ini = max(int(inicio_ms), int(ini))
        fim = min(int(fim_ms), int(fim))
        if fim - ini >= 1:
            validas.append((ini, fim))
    if len(validas) > len(palavras):
        validas = validas[:len(palavras)]
    if len(validas) <= 1:
        return distribuir_palavras(fala, inicio_ms, fim_ms)
    grupos = _repartir_palavras(palavras, validas)
    marcas: list[dict] = []
    for grupo, (ini, fim) in zip(grupos, validas, strict=False):
        marcas.extend(distribuir_palavras(" ".join(grupo), ini, fim))
    if len(marcas) != len(palavras):  # seguranca: nunca perde palavra
        return distribuir_palavras(fala, inicio_ms, fim_ms)
    return marcas


def _sintetizar_um(texto: str, destino: str, voz: str, dry_run: bool,
                   ritmo: int = RITMO_PCT,
                   boundary: Literal["WordBoundary", "SentenceBoundary"] | None = None,
                   *, max_tentativas: int = 3
                   ) -> tuple[list[dict], float]:
    """Uma fala -> arquivo. Retorna (sentencas locais em segundos, duracao).

    O audio sintetizado passa por `cortar_silencio_bordas` e as marcas recuam o
    corte inicial: vale para TODAS as cenas, nao so a primeira.
    """
    if not dry_run:
        erro: object = "sem audio"
        for _ in range(max(1, max_tentativas)):
            with tempfile.NamedTemporaryFile(dir=Path(destino).parent, suffix=".mp3.part", delete=False) as f:
                temporario = f.name
            try:
                palavras, frases_raw, tem_audio = asyncio.run(
                    _falar(texto, voz, temporario, ritmo, boundary))
                if tem_audio:
                    dur = validar_audio(temporario, "mp3")
                    sentencas = _montar_sentencas(palavras, frases_raw, texto, dur)
                    corte_ini, corte_fim = cortar_silencio_bordas(temporario)
                    if corte_ini or corte_fim:
                        dur = duracao_s(temporario)
                        sentencas = _deslocar_sentencas(sentencas, corte_ini, dur)
                    os.replace(temporario, destino)
                    return sentencas, dur
            except OrcamentoEsgotado:
                raise
            except Exception as e:
                erro = e
            finally:
                if os.path.exists(temporario):
                    os.unlink(temporario)
        raise RuntimeError(f"edge-tts falhou {max(1, max_tentativas)}x "
                           f"({redigir(str(erro))}) para: {texto[:60]!r}")
    marcas, dur = _silencio_estimado(texto, destino)
    return [{"inicio": 0.0, "fim": dur, "palavras": marcas,
             "origem_tempos": "estimated_dry_run"}], dur


def _coletar(falas: list[str], pasta: str, destino_de, sintetizar_um) -> tuple[
        list[str], list[dict], list[dict], list[float]]:
    """Renderiza as falas na ordem, acumulando marcas, sentencas e duracoes.
    `destino_de(i, fala)` da o arquivo de cada cena e `sintetizar_um(i, fala, destino)`
    devolve (sentencas locais em segundos, duracao). A sintese das cenas roda em
    paralelo (quando ha mais de uma), mas a montagem final segue a ordem 1..N."""
    tarefas = [(i, fala, destino_de(i, fala)) for i, fala in enumerate(falas, 1)]

    def _tarefa(i: int, fala: str, dest: str):
        return sintetizar_um(i, fala, dest)

    resultados: list[tuple[list[dict], float]] = []
    if len(tarefas) <= 1:
        resultados = [_tarefa(*t) for t in tarefas]
    else:
        executor = ThreadPoolExecutor(
            max_workers=_tts_workers(len(tarefas)), thread_name_prefix="tts")
        futuros = []
        try:
            for i, fala, dest in tarefas:
                ctx = contextvars.copy_context()
                futuros.append(executor.submit(ctx.run, _tarefa, i, fala, dest))
            pendentes: set[concurrent.futures.Future] = set(futuros)
            houve_erro = False
            while pendentes:
                prontos, pendentes = wait(pendentes, return_when=FIRST_EXCEPTION)
                for f in prontos:
                    if not f.cancelled() and f.exception() is not None:
                        houve_erro = True
                if houve_erro:
                    break
            if houve_erro:
                # cancela o que ainda nao comecou e espera o que ja esta rodando
                # terminar, para nao perder um OrcamentoEsgotado levantado durante
                # o shutdown (ele tem prioridade sobre qualquer outra falha).
                for f in futuros:
                    f.cancel()
                wait(futuros)
                erros = []
                for f in futuros:
                    if f.cancelled():
                        continue
                    exc = f.exception()
                    if exc is not None:
                        erros.append(exc)
                for erro in erros:
                    if isinstance(erro, OrcamentoEsgotado):
                        raise erro
                if erros:
                    raise erros[0]
            resultados = [f.result() for f in futuros]
        finally:
            executor.shutdown(wait=True, cancel_futures=True)

    partes, marcas, sentencas, durs = [], [], [], []
    t_acum = 0.0
    for (i, fala, dest), resultado in zip(tarefas, resultados, strict=True):
        sents, dur = resultado
        for s in sents:
            sentencas.append({"inicio": s["inicio"] + t_acum, "fim": s["fim"] + t_acum,
                              "origem_tempos": s.get("origem_tempos", "unknown"),
                              "palavras": [
                                  {"word": p["word"],
                                   "start_ms": p["start_ms"] + int(t_acum * 1000),
                                   "end_ms": p["end_ms"] + int(t_acum * 1000)}
                                  for p in s["palavras"]]})
            marcas.extend(sentencas[-1]["palavras"])
        partes.append(dest)
        durs.append(dur)
        t_acum += dur
    return partes, marcas, sentencas, durs


def _concatenar(partes: list[str], pasta: str) -> str:
    final = os.path.join(pasta, "narracao.mp3")
    lista = temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=pasta, suffix=".txt", delete=False) as f:
            lista = f.name
            for p in partes:
                f.write(f"file '{os.path.abspath(p)}'\n")
        with tempfile.NamedTemporaryFile(dir=pasta, suffix=".mp3", delete=False) as f:
            temporario = f.name
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-xerror", "-f", "concat", "-safe", "0",
                        "-i", lista, "-c:a", "libmp3lame", temporario], check=True, timeout=120)
        validar_audio(temporario, "mp3")
        os.replace(temporario, final)
        return final
    finally:
        for caminho in (lista, temporario):
            if caminho and os.path.exists(caminho):
                os.unlink(caminho)


def _sintetizar_edge(falas: list[str], pasta: str, voz: str, dry_run: bool,
                     ritmo: int = RITMO_PCT,
                     boundary: Literal["WordBoundary", "SentenceBoundary"] | None = None,
                     estilos: list[str] | None = None
                     ) -> tuple[str, list[dict], list[dict], list[float]]:
    def _um(i: int, fala: str, dest: str) -> tuple[list[dict], float]:
        estilo = estilos[i - 1] if estilos and i - 1 < len(estilos) else None
        ritmo_cena = _ritmo_de_estilo(estilo, ritmo) if estilo else ritmo
        return _sintetizar_um(fala, dest, voz, dry_run, ritmo_cena, boundary)

    partes, marcas, sentencas, durs = _coletar(
        falas, pasta,
        lambda i, _f: os.path.join(pasta, f"fala-{i:02d}.mp3"),
        _um)
    return _concatenar(partes, pasta), marcas, sentencas, durs


SILENCIO_INICIAL_DB = -50  # abaixo disso e silencio antes da 1a palavra
SILENCIO_INICIAL_RESTO_S = 0.05  # respiro mantido antes da 1a palavra


def cortar_silencio_inicial(caminho: str, max_s: float = 1.5) -> bool:
    """Tira so o silencio do comeco do arquivo (silenceremove de inicio, o fim e as
    pausas internas ficam). Falha do ffmpeg nao derruba o episodio: mantem o
    original e devolve False. `max_s` existe para a assinatura nova; o respiro
    mantido nunca passa dele."""
    base, ext = os.path.splitext(caminho)
    tmp = f"{base}.corte{ext}"
    respiro = min(SILENCIO_INICIAL_RESTO_S, max(0.0, max_s))
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", caminho, "-af",
                        "silenceremove=start_periods=1:start_duration=0:"
                        f"start_threshold={SILENCIO_INICIAL_DB}dB:"
                        f"start_silence={respiro:g}",
                        tmp], check=True, capture_output=True)
        if os.path.getsize(tmp) == 0:
            raise RuntimeError("corte vazio")
        os.replace(tmp, caminho)
        return True
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao cortei o silencio inicial de {os.path.basename(caminho)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        if os.path.exists(tmp):
            os.remove(tmp)
        return False


def narrar_cena(c: Cena, destino_mp3: str, max_tentativas: int = 3) -> list[dict]:
    """Narra uma cena e devolve as palavras com tempos ja ajustados ao corte de
    bordas. Vale para qualquer `c.id` (nao so a cena 1)."""
    fala = str(_campo(c, "fala", "") or "")
    estilo = _campo(c, "estilo_voz") or _campo(c, "estilo")
    ritmo = _ritmo_de_estilo(str(estilo) if estilo else None)
    sentencas, _dur = _sintetizar_um(fala, destino_mp3, voz_padrao(), False,
                                     ritmo, max_tentativas=max_tentativas)
    return [p for s in sentencas for p in s["palavras"]]


def _gemini_cena_medida(c: Cena, destino_mp3: str, voz: str | None = None,
                        primeira: bool = True) -> tuple[list[dict], float]:
    fala = str(_campo(c, "fala", "") or "")
    estilo = _campo(c, "estilo_voz") or _campo(c, "estilo")
    if voz:
        tts_gemini.sintetizar(fala, destino_mp3, estilo, voz=voz)
    else:
        tts_gemini.sintetizar(fala, destino_mp3, estilo)
    _corte, dur = _cortar_silencio_bordas_medindo(destino_mp3, inicio=primeira)
    dur_ms = int(round(dur * 1000))
    ilhas = _detectar_ilhas_fala(destino_mp3, 0, dur_ms, dur_s=dur)
    return distribuir_palavras_acustico(fala, 0, dur_ms, ilhas=ilhas), dur


def _gemini_cena(c: Cena, destino_mp3: str, voz: str | None = None,
                 primeira: bool = True) -> list[dict]:
    """Sintetiza uma cena no Gemini, corta as bordas e alinha as palavras pelas
    ilhas de fala medidas no audio final. `voz` (OIT-67) e a voz Gemini do
    personagem; sem ela a chamada continua identica a de antes. `primeira`
    liga o corte da borda inicial: so a fala que abre o episodio perde o
    silencio da frente, as outras mantem a pausa entre cenas (OIT-69)."""
    marcas, _dur = _gemini_cena_medida(c, destino_mp3, voz=voz, primeira=primeira)
    return marcas


def _sintetizar_gemini(falas: list[str], pasta: str, estilos: list[str] | None,
                       vozes: list[str | None] | None = None
                       ) -> tuple[str, list[dict], list[dict], list[float]]:
    """Uma chamada por cena; erros de rede ganham no maximo RETRIES_CENA_MAX
    novas tentativas no episodio (teto P16). Erro persistente propaga e o
    episodio inteiro cai no fallback edge. `vozes` = `voz_personagem` por cena:
    resolve para a voz Gemini do personagem (ou a padrao, quando ausente)."""
    retries = 0
    retries_lock = threading.Lock()
    orcamento_esgotado = threading.Event()

    def _um(i: int, fala: str, dest: str) -> tuple[list[dict], float]:
        nonlocal retries
        if orcamento_esgotado.is_set():
            raise OrcamentoEsgotado("orcamento de TTS Gemini ja esgotado no episodio")
        estilo = estilos[i - 1] if estilos and i - 1 < len(estilos) else None
        voz_cena = voz_de_personagem(vozes[i - 1]) if vozes and i - 1 < len(vozes) else None
        cena = Cena(id=i, fala=fala, estilo_voz=estilo)
        try:
            marcas = _gemini_cena(cena, dest, voz=voz_cena, primeira=i == 1)
        except OrcamentoEsgotado:
            orcamento_esgotado.set()
            raise
        except Exception as e:
            with retries_lock:
                pode_repetir = (retries < RETRIES_CENA_MAX
                                and not orcamento_esgotado.is_set())
                if pode_repetir:
                    retries += 1
            if not pode_repetir:
                raise
            print(f"Gemini TTS falhou na cena {i} ({type(e).__name__}: {redigir(str(e))[:120]}), "
                  "repetindo...", flush=True)
            if orcamento_esgotado.is_set():
                raise
            time.sleep(PAUSA_RETRY_S)
            if orcamento_esgotado.is_set():
                raise
            try:
                marcas = _gemini_cena(cena, dest, voz=voz_cena, primeira=i == 1)
            except OrcamentoEsgotado:
                orcamento_esgotado.set()
                raise
        if i == 1 and cortar_silencio_inicial(dest):  # 1a fala no frame 0 (<= 0,3 s)
            dur = duracao_audio(dest)
            _registrar_duracao(dest, dur)
        else:
            dur = _duracao_medida(dest)
            if dur is None:
                dur = duracao_audio(dest)
                _registrar_duracao(dest, dur)
        return [{"inicio": 0.0, "fim": dur, "palavras": marcas,
                 "origem_tempos": "estimated_acoustic_distribution"}], dur

    partes, marcas, sentencas, durs = _coletar(
        falas, pasta,
        lambda i, _f: os.path.join(pasta, f"fala-{i:02d}.wav"), _um)
    return _concatenar(partes, pasta), marcas, sentencas, durs


def _sintetizar_en(falas: list[str], pasta: str, voz_fallback: str,
                   estilos: list[str] | None = None,
                   vozes: list[str | None] | None = None
                   ) -> tuple[str, list[dict], list[dict], list[float], dict]:
    """Gemini com fallback de episodio inteiro para o edge en-US (WordBoundary):
    o provedor escolhido narra todas as cenas, nunca mistura vozes."""
    if tts_gemini.disponivel():
        try:
            audio, marcas, sentencas, durs = _sintetizar_gemini(falas, pasta, estilos, vozes)
            return audio, marcas, sentencas, durs, {"provedor_tts": "gemini",
                                                    "sinteses_tts": 1}
        except OrcamentoEsgotado:
            raise
        except Exception as e:
            print(f"Aviso: Gemini TTS falhou ({type(e).__name__}: {redigir(str(e))[:120]}); "
                  "episodio inteiro no fallback edge", flush=True)
            for velho in glob.glob(os.path.join(pasta, "fala-*.wav")):
                os.remove(velho)
            sinteses = 1  # tentativa completa que caiu no meio conta para o teto
    else:
        print(f"Aviso: GEMINI_API_KEY ausente; narracao EN no fallback edge ({voz_fallback})",
              flush=True)
        sinteses = 0
    audio, marcas, sentencas, durs = _sintetizar_edge(
        falas, pasta, voz_fallback, False, RITMO_PCT, boundary="WordBoundary",
        estilos=estilos)
    return audio, marcas, sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": sinteses}


def sintetizar_cenas(falas: list[str], pasta: str, voz: str | None = None,
                     dry_run: bool = False, ritmo: int = RITMO_PCT,
                     estilos: list[str] | None = None,
                     vozes: list[str | None] | None = None) -> tuple[
                         str, list[dict], list[dict], list[float], dict]:
    """Sintetiza cada fala separada e concatena na fachada do perfil ativo.
    `vozes` = `voz_personagem` por cena (OIT-67): resolve para a voz Gemini do
    personagem com fallback para a narracao. Devolve tambem `info`: `provedor_tts`
    (gemini/edge/dry) e `sinteses_tts` (sinteses completas do Gemini tentadas
    neste chamado, para o teto P16)."""
    ct = perfil_ativo()
    voz = voz or voz_padrao(ct)
    if dry_run:
        audio, marcas, sentencas, durs = _sintetizar_edge(falas, pasta, voz, True, ritmo)
        return audio, marcas, sentencas, durs, {"provedor_tts": "dry", "sinteses_tts": 0}
    if ct.tomadas:
        return _sintetizar_en(falas, pasta, voz, estilos, vozes)
    audio, marcas, sentencas, durs = _sintetizar_edge(falas, pasta, voz, False, ritmo)
    return audio, marcas, sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}


def sintetizar(texto: str, destino: str, voz: str = VOZ_PADRAO,
               dry_run: bool = False) -> tuple[list[dict], float]:
    """Compat: texto unico. Retorna (word_boundaries, duracao_segundos)."""
    sents, dur = _sintetizar_um(texto, destino, voz, dry_run)
    return [p for s in sents for p in s["palavras"]], dur
