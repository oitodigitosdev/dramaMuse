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
import glob
import math
import os
import re
import shutil
import subprocess
import time
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import alinhamento, recuperacao, subs, tts_gemini
from .custo import OrcamentoEsgotado, reservar, contagens
from .contrato import perfil_ativo
from .utils import AudioInvalido, linha_concat, redigir, validar_audio

VOZ_PADRAO = "pt-BR-AntonioNeural"
VOZ_PADRAO_EN = "en-US-ChristopherNeural"  # fallback edge do perfil EN (voz do M5)
# Vozes Gemini por personagem (OIT-67). Opcional: um `voz_personagem`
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
PAUSA_MAX_S = 0.25  # pausa interna da fala vira no maximo isso antes das marcas
PAUSA_ENTRE_CENAS_MAX_S = 0.35  # respiro maximo no inicio das falas 2..n

# OIT-73: cadencia do fallback edge por estilo de voz. O PT nao usa estilo por
# cena; o EN usa quando o Gemini cai para o edge no episodio inteiro.
_ESTILO_EDGE = {
    "measured suspense": "-22%",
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
    ultima_cena: bool = False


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


def remapear_ms(t_ms: float, removidos: list[tuple[float, float]]) -> int:
    """Leva um tempo da linha original para a linha encurtada por `comprimir_pausas`.

    `removidos` vem em segundos, na linha original. Um tempo dentro de um trecho
    removido cai no inicio desse trecho na linha nova.
    """
    t = float(t_ms)
    desloc = 0.0
    for ini_s, fim_s in sorted(removidos):
        ini, fim = float(ini_s) * 1000.0, float(fim_s) * 1000.0
        if t <= ini:
            break
        if t < fim:
            t = ini
            break
        desloc += fim - ini
    return int(round(t - desloc))


def _formato_audio(caminho: str) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=format_name", "-of", "csv=p=0", caminho],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip().lower()


def cortar_silencio_bordas(caminho_mp3: str, inicio_max_s: float = 1.5,
                           fim_max_s: float = 1.5,
                           margem_s: float = 0.06, *,
                           inicio: bool = True,
                           respiro_max_s: float | None = None,
                           preservar_cauda_final_s: float = 0.0
                           ) -> tuple[float, float]:
    """Tira o silencio das duas bordas, mantendo `margem_s` para nao cortar
    consoante. Devolve `(corte_ini_s, corte_fim_s)`; `(0, 0)` quando nao ha o
    que cortar, o arquivo nao tem audio valido ou sobraria menos de 0,25 s.

    `inicio=False` corta so a borda final: a pausa antes da cena continua no
    audio (OIT-69), enquanto o silencio morto do fim sai do mesmo jeito. Com
    `respiro_max_s`, a pausa inicial preservada fica limitada a esse respiro.
    Com `preservar_cauda_final_s` > 0, o fim mantem pelo menos
    `max(margem_s, preservar_cauda_final_s)`, protegendo a ultima palavra e
    o respiro final; omitido, o comportamento e o de sempre.

    O corte e refeito no proprio arquivo (mp3 com libmp3lame; wav com pcm).
    """
    dur = duracao_s(caminho_mp3)
    try:
        silencios = _silencios(caminho_mp3)
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao medi o silencio de bordas de {os.path.basename(caminho_mp3)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        return (0.0, 0.0)
    corte_ini = corte_fim = 0.0
    if silencios:
        ini, fim = silencios[0]
        if ini <= 0.05:
            if inicio:
                corte_ini = min(max(0.0, fim - margem_s), max(0.0, inicio_max_s))
            elif respiro_max_s is not None and fim > respiro_max_s:
                corte_ini = fim - max(0.0, respiro_max_s)
        ini, fim = silencios[-1]
        if dur - fim <= 0.08:
            margem_final = max(float(margem_s), float(preservar_cauda_final_s))
            corte_fim = min(max(0.0, dur - ini - margem_final),
                            max(0.0, fim_max_s))
    if dur - corte_ini - corte_fim < 0.25:
        return (0.0, 0.0)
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
        if duracao_s(tmp) <= 0:
            raise RuntimeError("corte sem audio")
        os.replace(tmp, caminho_mp3)
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao cortei as bordas de {os.path.basename(caminho_mp3)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        if os.path.exists(tmp):
            os.remove(tmp)
        return (0.0, 0.0)
    return (round(corte_ini, 3), round(corte_fim, 3))


def comprimir_pausas(caminho: str, max_pausa_s: float = PAUSA_MAX_S,
                     preservar_janelas_s: list[tuple[float, float]] | None = None
                     ) -> list[tuple[float, float]]:
    """Encurta as pausas internas para `max_pausa_s`, no proprio audio.

    A borda inicial e a final ficam como estao (o respiro entre cenas e o corte
    de bordas cuidam delas). De cada pausa longa sobra metade de `max_pausa_s`
    de cada lado, para nao cortar consoante. Pausas que interceptam qualquer
    janela de `preservar_janelas_s` (ex.: a pausa antes da revelacao) NAO sao
    comprimidas. Devolve os trechos removidos na linha do tempo original;
    falha do ffmpeg ou arquivo sem pausa longa nao muda o arquivo e devolve [].
    """
    try:
        dur = duracao_s(caminho)
        silencios = _silencios(caminho)
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao medi as pausas de {os.path.basename(caminho)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        return []
    limite = max(0.0, float(max_pausa_s))
    metade = limite / 2
    preservadas: list[tuple[float, float]] = []
    for janela in preservar_janelas_s or []:
        try:
            win_ini, win_fim = float(janela[0]), float(janela[1])
        except (TypeError, IndexError, ValueError):
            continue
        if math.isfinite(win_ini) and math.isfinite(win_fim):
            preservadas.append((min(win_ini, win_fim), max(win_ini, win_fim)))
    removidos = []
    for ini, fim in silencios:
        if ini <= 0.05 or dur - fim <= 0.08:
            continue  # borda: respiro de abertura ou silencio final
        if fim - ini <= limite:
            continue
        if any(ini < win_fim and win_ini < fim for win_ini, win_fim in preservadas):
            continue  # pausa critica (revelacao): nao comprimir
        removidos.append((round(ini + metade, 3), round(fim - metade, 3)))
    removidos = [(ini, fim) for ini, fim in removidos if fim - ini > 0.001]
    if not removidos:
        return []

    segmentos, cursor = [], 0.0
    for ini, fim in removidos:
        if ini - cursor > 0.001:
            segmentos.append((cursor, ini))
        cursor = fim
    if dur - cursor > 0.001:
        segmentos.append((cursor, dur))
    if not segmentos:
        return []
    try:
        formato = _formato_audio(caminho)
    except Exception:  # noqa: BLE001 - decide pelo sufixo quando o probe falha
        formato = "mp3" if caminho.lower().endswith(".mp3") else "wav"
    mp3 = "mp3" in formato
    codec = ["-c:a", "libmp3lame", "-q:a", "2"] if mp3 else ["-c:a", "pcm_s16le"]
    saida = ["-f", "mp3"] if mp3 else ["-f", "wav"]
    n = len(segmentos)
    grafo = (
        f"[0:a]asplit={n}" + "".join(f"[a{i}]" for i in range(n)) + ";"
        + "".join(f"[a{i}]atrim=start={ini:.3f}:end={fim:.3f},"
                  f"asetpts=PTS-STARTPTS[s{i}];"
                  for i, (ini, fim) in enumerate(segmentos))
        + "".join(f"[s{i}]" for i in range(n))
        + f"concat=n={n}:v=0:a=1[out]")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
                dir=os.path.dirname(os.path.abspath(caminho)),
                suffix=".mp3" if mp3 else ".wav", delete=False) as f:
            tmp = f.name
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", caminho,
                        "-filter_complex", grafo, "-map", "[out]", *codec,
                        *saida, tmp],
                       check=True, capture_output=True, timeout=120)
        if os.path.getsize(tmp) == 0:
            raise RuntimeError("corte vazio")
        if duracao_s(tmp) <= 0:
            raise RuntimeError("corte sem audio")
        os.replace(tmp, caminho)
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao comprimi as pausas de {os.path.basename(caminho)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
        return []
    return removidos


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


def _remapear_marcas(marcas: list[dict], removidos: list[tuple[float, float]],
                     dur_ms: int) -> list[dict]:
    """Leva as palavras para a linha encurtada e prende em [0, dur], sem sobrepor."""
    saida: list[dict] = []
    anterior = 0
    for m in marcas:
        ini = remapear_ms(m.get("start_ms", 0), removidos)
        fim = remapear_ms(m.get("end_ms", ini + 1), removidos)
        ini = min(max(0, ini), max(0, dur_ms - 1))
        ini = max(ini, anterior)
        if ini >= dur_ms:
            ini = max(0, dur_ms - 1)
        fim = min(max(fim, ini + 1), dur_ms)
        if fim <= ini:
            fim = min(dur_ms, ini + 1)
        saida.append({**m, "start_ms": ini, "end_ms": fim})
        anterior = fim
    return saida


def _remapear_sentencas(sentencas: list[dict],
                        removidos: list[tuple[float, float]],
                        dur_s: float) -> list[dict]:
    """Remapeia sentencas e palavras para depois dos trechos removidos."""
    dur_ms = max(1, int(round(float(dur_s) * 1000)))
    saida = []
    for s in sentencas:
        palavras = _remapear_marcas(list(s.get("palavras") or []), removidos, dur_ms)
        if palavras:
            ini = palavras[0]["start_ms"] / 1000.0
            fim = palavras[-1]["end_ms"] / 1000.0
        else:
            ini = remapear_ms(float(s.get("inicio", 0.0)) * 1000, removidos) / 1000.0
            fim = remapear_ms(float(s.get("fim", 0.0)) * 1000, removidos) / 1000.0
            ini = min(max(0.0, ini), float(dur_s))
            fim = min(float(dur_s), max(ini, fim))
        saida.append({**s, "inicio": ini, "fim": fim, "palavras": palavras})
    return saida


def detectar_ilhas_fala(caminho_audio: str, inicio_ms: int,
                        fim_ms: int) -> list[tuple[int, int]]:
    """Ilhas de fala (ms, no mesmo eixo de `inicio_ms`) entre as pausas internas.

    Sem pausa detectavel, arquivo ilegivel ou janela vazia, devolve a janela
    inteira como uma unica ilha.
    """
    janela = max(0, int(fim_ms) - int(inicio_ms))
    base = [(int(inicio_ms), int(fim_ms))]
    if janela <= 0:
        return base
    try:
        silencios = _silencios(caminho_audio, ruido_db=-35.0, minimo_s=0.08)
        dur_arquivo_ms = int(round(duracao_s(caminho_audio) * 1000))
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
                   *, max_tentativas: int = 3,
                   contabilidade: dict | None = None,
                   ultima_cena: bool = False
                   ) -> tuple[list[dict], float]:
    """Uma fala -> arquivo. Retorna (sentencas locais em segundos, duracao).

    O audio sintetizado passa por `cortar_silencio_bordas` e as marcas recuam o
    corte inicial: vale para TODAS as cenas, nao so a primeira. Depois
    `comprimir_pausas` encurta as pausas internas e as marcas sao remapeadas
    para a linha nova; `contabilidade` recebe o total cortado. Na ultima
    cena, `ultima_cena` preserva 0,25 s de cauda apos a ultima palavra.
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
                    corte_ini, corte_fim = cortar_silencio_bordas(
                        temporario,
                        preservar_cauda_final_s=0.25 if ultima_cena else 0.0)
                    if corte_ini or corte_fim:
                        dur = duracao_s(temporario)
                        sentencas = _deslocar_sentencas(sentencas, corte_ini, dur)
                    removidos = comprimir_pausas(temporario)
                    if removidos:
                        dur = duracao_s(temporario)
                        sentencas = _remapear_sentencas(sentencas, removidos, dur)
                    os.replace(temporario, destino)
                    if contabilidade is not None and removidos:
                        contabilidade["pausas_cortadas_s"] = (
                            float(contabilidade.get("pausas_cortadas_s", 0.0))
                            + sum(fim - ini for ini, fim in removidos))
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
    devolve (sentencas locais em segundos, duracao)."""
    partes, marcas, sentencas, durs = [], [], [], []
    t_acum = 0.0
    for i, fala in enumerate(falas, 1):
        dest = destino_de(i, fala)
        sents, dur = sintetizar_um(i, fala, dest)
        for s in sents:
            entrada = {
                "inicio": s["inicio"] + t_acum,
                "fim": s["fim"] + t_acum,
                "origem_tempos": s.get("origem_tempos", "unknown"),
                "cena": int(s.get("cena", i)),
                "arquivo_audio": s.get("arquivo_audio") or os.path.basename(dest),
                "palavras": [
                    {"word": p["word"],
                     "start_ms": p["start_ms"] + int(t_acum * 1000),
                     "end_ms": p["end_ms"] + int(t_acum * 1000)}
                    for p in s["palavras"]],
            }
            if "fracao_casamento" in s:
                entrada["fracao_casamento"] = s["fracao_casamento"]
            sentencas.append(entrada)
            marcas.extend(entrada["palavras"])
        partes.append(dest)
        durs.append(dur)
        t_acum += dur
    return partes, marcas, sentencas, durs


def sincronizar_cenas(cenas: list[dict], palavras: list[dict], duracao: float) -> None:
    """Compensa o padding acumulado dos MP3 no relógio do áudio concatenado."""
    if not cenas or not cenas[-1]["fim_s"]:
        return
    fator = duracao / cenas[-1]["fim_s"]
    for grupo in (cenas, palavras):
        for item in grupo:
            for limite in ("inicio_s", "fim_s"):
                item[limite] = min(duracao, round(item[limite] * fator, 3))


def _sincronizar_narracao(sentencas: list[dict], durs: list[float], duracao: float) -> None:
    """As marcas de _coletar são as mesmas referências guardadas nas sentenças."""
    total = sum(durs)
    # O padding final do MP3 não alonga a fala nem as marcas medidas no WAV.
    if not total or duracao >= total:
        return
    fator = duracao / total
    durs[:] = [d * fator for d in durs]
    for s in sentencas:
        for limite in ("inicio", "fim"):
            s[limite] = min(duracao, s[limite] * fator)
        for palavra in s["palavras"]:
            for limite in ("start_ms", "end_ms"):
                palavra[limite] = min(int(duracao * 1000), round(palavra[limite] * fator))


def _concatenar(partes: list[str], pasta: str, *, dry_run: bool = False) -> str:
    final = os.path.join(pasta, "narracao.mp3")
    lista = temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=pasta, suffix=".txt", delete=False) as f:
            lista = f.name
            for p in partes:
                f.write(linha_concat(p))
        with tempfile.NamedTemporaryFile(dir=pasta, suffix=".mp3", delete=False) as f:
            temporario = f.name
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-xerror", "-f", "concat", "-safe", "0",
                        "-i", lista, "-c:a", "libmp3lame", temporario], check=True, timeout=120)
        validar_audio(temporario, "mp3", permitir_silencio=dry_run)
        os.replace(temporario, final)
        return final
    finally:
        for caminho in (lista, temporario):
            if caminho and os.path.exists(caminho):
                os.unlink(caminho)


def _instalar_edge(temporaria: str, pasta: str) -> None:
    """Troca os artefatos da pasta pelos do edge, só depois da síntese completa.

    O fallback não pode apagar o wav pago do Gemini antes de o edge terminar: se
    o edge falhar, a tentativa seguinte ainda reaproveita o que já foi pago.
    Aqui a síntese inteira já está em `temporaria`: as falas pagas do Gemini
    primeiro viram candidatas por insumo (cópia atômica, uma a uma, com o índice
    já gravado); depois os mp3 novos entram; os artefatos velhos e os recibos
    saem por último. Uma instalação interrompida não leva junto o que foi pago:
    o `fala-NN.wav` com recibo ou a candidata indexada continuam no disco, e
    `fala_reaproveitavel` devolve a fala quando o Gemini tentar de novo.
    """
    novos = {os.path.basename(p)
             for p in glob.glob(os.path.join(temporaria, "fala-*.mp3"))}
    recuperacao.guardar_candidatas(pasta, pasta, estrito=True)
    for nome in sorted(novos):
        os.replace(os.path.join(temporaria, nome), os.path.join(pasta, nome))
    for padrao in ("fala-*.mp3", "fala-*.wav"):
        for velho in glob.glob(os.path.join(pasta, padrao)):
            if os.path.basename(velho) not in novos:
                os.unlink(velho)
    recuperacao.esquecer_falas(pasta)


def _sintetizar_edge(falas: list[str], pasta: str, voz: str, dry_run: bool,
                     ritmo: int = RITMO_PCT,
                     boundary: Literal["WordBoundary", "SentenceBoundary"] | None = None,
                     estilos: list[str] | None = None
                     ) -> tuple[str, list[dict], list[dict], list[float], float]:
    conta: dict = {"pausas_cortadas_s": 0.0}

    # O edge re-sintetiza o episódio inteiro (é grátis), mas só substitui o que
    # está em `pasta` depois de terminar: falha no meio não leva junto o wav
    # pago do Gemini nem o recibo dele.
    temporaria = tempfile.mkdtemp(dir=pasta, prefix=".edge-tts-")
    try:
        def _um(i: int, fala: str, dest: str) -> tuple[list[dict], float]:
            estilo = estilos[i - 1] if estilos and i - 1 < len(estilos) else None
            ritmo_cena = _ritmo_de_estilo(estilo, ritmo) if estilo else ritmo
            return _sintetizar_um(fala, dest, voz, dry_run, ritmo_cena, boundary,
                                  contabilidade=conta,
                                  ultima_cena=i == len(falas))

        partes, marcas, sentencas, durs = _coletar(
            falas, temporaria,
            lambda i, _f: os.path.join(temporaria, f"fala-{i:02d}.mp3"),
            _um)
        audio = _concatenar(partes, pasta, dry_run=dry_run)
        if not dry_run:
            _sincronizar_narracao(sentencas, durs, duracao_audio(audio))
        _instalar_edge(temporaria, pasta)
    finally:
        shutil.rmtree(temporaria, ignore_errors=True)
    return (audio, marcas, sentencas, durs,
            round(float(conta["pausas_cortadas_s"]), 3))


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
                        tmp], check=True, capture_output=True, timeout=120)
        if os.path.getsize(tmp) == 0:
            raise RuntimeError("corte vazio")
        if duracao_s(tmp) <= 0:
            raise RuntimeError("corte sem audio")
        os.replace(tmp, caminho)
        return True
    except Exception as e:  # noqa: BLE001 - audio original continua valido
        print(f"Aviso: nao cortei o silencio inicial de {os.path.basename(caminho)} "
              f"({type(e).__name__}); fala mantida como veio", flush=True)
        if os.path.exists(tmp):
            os.remove(tmp)
        return False


def _alinhar_whisper_ligado() -> bool:
    valor = (os.environ.get("DRAMAMUSE_ALINHAR_WHISPER") or "1").strip().lower()
    return valor not in ("0", "false", "nao", "no", "off")


def validar_marcas_subs(fala: str, marcas: list[dict], dur_s: float) -> bool:
    """Rede de seguranca: garante que as marcas geram SRT/ASS sem ValueError."""
    if len(marcas) != len(fala.split()):
        return False
    try:
        subs.validar_sentencas([{"inicio": 0.0, "fim": max(0.0, dur_s), "palavras": marcas}])
        return True
    except (ValueError, TypeError):
        return False


def _resolver_marcas_cena(fala: str, caminho_audio: str, dur_s: float,
                          marcas_whisper: list[dict] | None) -> tuple[list[dict], str]:
    if marcas_whisper is not None:
        if validar_marcas_subs(fala, marcas_whisper, dur_s):
            return marcas_whisper, alinhamento.ORIGEM_WHISPER
        print(
            f"Aviso: marcas whisper de {os.path.basename(caminho_audio)} invalidas "
            "para ASS; usando alinhamento estimado",
            flush=True,
        )
    return (
        distribuir_palavras_acustico(fala, 0, int(round(dur_s * 1000)),
                                     caminho_audio=caminho_audio),
        alinhamento.ORIGEM_ESTIMADO,
    )


def _gemini_preparar_audio(c: Cena, destino_mp3: str, voz: str | None = None,
                           primeira: bool = True, *,
                           contabilidade: dict | None = None,
                           ultima_cena: bool = False) -> str:
    """Sintetiza uma cena no Gemini e aplica todos os cortes no audio final.

    `ultima_cena` (explicito ou no campo da cena) preserva 0,25 s de cauda
    apos a ultima palavra, so na cena final do episodio."""
    fala = str(_campo(c, "fala", "") or "")
    estilo = _campo(c, "estilo_voz") or _campo(c, "estilo")
    if voz:
        tts_gemini.sintetizar(fala, destino_mp3, estilo, voz=voz)
    else:
        tts_gemini.sintetizar(fala, destino_mp3, estilo)
    ultima = bool(ultima_cena or _campo(c, "ultima_cena", False)
                  or _campo(c, "ultima", False))
    cortar_silencio_bordas(
        destino_mp3, inicio=primeira,
        respiro_max_s=None if primeira else PAUSA_ENTRE_CENAS_MAX_S,
        preservar_cauda_final_s=0.25 if ultima else 0.0)
    removidos = comprimir_pausas(destino_mp3)
    if primeira:
        cortar_silencio_inicial(destino_mp3)  # 1a fala no frame 0 (<= 0,3 s)
    if contabilidade is not None and removidos:
        contabilidade["pausas_cortadas_s"] = (
            float(contabilidade.get("pausas_cortadas_s", 0.0))
            + sum(fim - ini for ini, fim in removidos))
    return fala


def _insumo_fala(fala: str, estilo: str | None, voz: str | None,
                 primeira: bool) -> str:
    """Impressão do que entra na chamada paga da cena. Texto, voz, estilo,
    modelo ou base do endpoint diferentes nunca reaproveitam o wav antigo."""
    return recuperacao.impressao({
        "politica": "tts-gemini-cena-v1",
        "texto": fala,
        "estilo": estilo or None,
        "voz": voz or tts_gemini.voz_ativa(),
        "modelo": tts_gemini.modelo_ativo(),
        "base": tts_gemini.base_ativa(),
        "primeira": primeira,
    })


class ValidadorIndisponivel(RuntimeError):
    """O validador nao conseguiu medir o wav pago (timeout do ffprobe/ffmpeg,
    binario ausente ou processo morto por sinal).

    Nao diz nada sobre o conteudo do arquivo: a fala e o recibo ja pagos ficam
    onde estao e a etapa retenta no mesmo job. Por isso `_sintetizar_en`
    relanca esta excecao sem cair no fallback edge, que trocaria a fala paga
    por outra sintese."""


def _duracao_do_reaproveitado(caminho: str) -> float | None:
    """Duração da fala paga que a retomada quer reaproveitar.

    Recibo legado pode apontar para um wav sem amostras (sha256 e insumo
    conferem, mas não há áudio): `ffprobe` devolve duração N/A/0 e a retomada
    cairia no fallback. Devolve None nesse caso; a cena é sintetizada de novo,
    só ela, e o recibo inválido é descartado.

    Só áudio comprovadamente inválido descarta o recibo: falha operacional do
    validador (timeout do ffprobe/ffmpeg, binário ausente, erro de execução ou
    processo morto por sinal) sobe como `ValidadorIndisponivel`, que retenta a
    etapa sem apagar a mídia já paga nem cair no fallback edge."""
    try:
        dur = validar_audio(caminho, "wav")
    except AudioInvalido:
        return None
    except Exception as erro:  # noqa: BLE001 - falha do validador, nao do audio
        raise ValidadorIndisponivel(
            f"nao consegui validar o wav pago {os.path.basename(caminho)}: "
            f"{type(erro).__name__}: {erro}") from erro
    return dur if math.isfinite(dur) and dur > 0 else None


def _sintetizar_gemini(falas: list[str], pasta: str, estilos: list[str] | None,
                       vozes: list[str | None] | None = None
                       ) -> tuple[str, list[dict], list[dict], list[float], float]:
    """Uma chamada por cena; erros de rede ganham no maximo RETRIES_CENA_MAX
    novas tentativas no episodio (teto P16). Erro persistente propaga e o
    episodio inteiro cai no fallback edge. `vozes` = `voz_personagem` por cena:
    resolve para a voz Gemini do personagem (ou a padrao, quando ausente).
    Devolve tambem o total de pausas internas cortadas.

    Cada `fala-NN.wav` pago grava recibo em `recuperacao.registrar_fala` na
    hora; a retomada refaz so as cenas cujo insumo (texto, voz, estilo, modelo
    e base do endpoint) ou cujo wav mudou — queda antes de `marcar_ok('tts')`
    nao repaga o resto. O alinhamento e a concatenacao continuam rodando sobre
    o conjunto final."""
    retries = 0
    conta: dict = {"pausas_cortadas_s": 0.0}
    preparadas: list[tuple[int, str, str, float]] = []

    # mp3 é do edge: o Gemini grava wav. Fala de cena que não existe mais
    # (roteiro encurtou) também sai; as que sobraram passam pelo recibo abaixo.
    nomes = {f"fala-{i:02d}.wav" for i in range(1, len(falas) + 1)}
    for velho in glob.glob(os.path.join(pasta, "fala-*.mp3")):
        os.remove(velho)
    for velho in glob.glob(os.path.join(pasta, "fala-*.wav")):
        if os.path.basename(velho) not in nomes:
            os.remove(velho)

    for i, fala in enumerate(falas, 1):
        dest = os.path.join(pasta, f"fala-{i:02d}.wav")
        nome = os.path.basename(dest)
        estilo = estilos[i - 1] if estilos and i - 1 < len(estilos) else None
        voz_cena = voz_de_personagem(vozes[i - 1]) if vozes and i - 1 < len(vozes) else None
        insumo = _insumo_fala(fala, estilo, voz_cena, i == 1)
        recibo = recuperacao.fala_reaproveitavel(pasta, nome, insumo)
        if recibo is not None:
            dur_reaproveitada = _duracao_do_reaproveitado(dest)
            if dur_reaproveitada is None:
                # Wav sem amostras com recibo válido (legado): descarta só esta
                # cena; as outras continuam reaproveitadas.
                recuperacao.esquecer_fala(pasta, nome)
                print(f"TTS: {nome} reaproveitado sem audio valido; "
                      "sintetizando a cena de novo", flush=True)
            else:
                conta["pausas_cortadas_s"] = (
                    float(conta["pausas_cortadas_s"])
                    + float(recibo.get("pausas_cortadas_s") or 0.0))
                print(f"TTS: {nome} reaproveitado (cena ja paga com os mesmos insumos)",
                      flush=True)
                preparadas.append((i, fala, dest, dur_reaproveitada))
                continue
        cena = Cena(id=i, fala=fala, estilo_voz=estilo,
                    ultima_cena=i == len(falas))
        cena_conta: dict = {"pausas_cortadas_s": 0.0}
        try:
            _gemini_preparar_audio(cena, dest, voz=voz_cena, primeira=i == 1,
                                   contabilidade=cena_conta)
        except OrcamentoEsgotado:
            raise
        except Exception as e:
            if retries >= RETRIES_CENA_MAX:
                raise
            retries += 1
            print(f"Gemini TTS falhou na cena {i} ({type(e).__name__}: {redigir(str(e))[:120]}), "
                  "repetindo...", flush=True)
            time.sleep(PAUSA_RETRY_S)
            _gemini_preparar_audio(cena, dest, voz=voz_cena, primeira=i == 1,
                                   contabilidade=cena_conta)
        dur = duracao_audio(dest)
        if not math.isfinite(dur) or dur <= 0:
            raise RuntimeError(f"audio invalido apos cortes: {nome} ({dur}s)")
        conta["pausas_cortadas_s"] = (
            float(conta["pausas_cortadas_s"])
            + float(cena_conta["pausas_cortadas_s"]))
        # Recibo na hora: queda depois daqui nao paga esta cena de novo.
        recuperacao.registrar_fala(pasta, nome, insumo,
                                   pausas_cortadas_s=cena_conta["pausas_cortadas_s"])
        preparadas.append((i, fala, dest, dur))

    if _alinhar_whisper_ligado() and preparadas:
        alinhados = alinhamento.alinhar_varias(
            [(fala, dest) for _, fala, dest, _ in preparadas]
        )
        fracoes = alinhamento.ultimas_fracoes(alinhados)
    else:
        alinhados = [None] * len(preparadas)
        fracoes = [None] * len(preparadas)

    por_cena: dict[int, tuple[list[dict], float]] = {}
    for (i, fala, dest, dur), marcas_w, fracao in zip(
        preparadas, alinhados, fracoes, strict=True
    ):
        marcas_cena, origem = _resolver_marcas_cena(fala, dest, dur, marcas_w)
        sent = {
            "inicio": 0.0,
            "fim": dur,
            "palavras": marcas_cena,
            "origem_tempos": origem,
            "cena": i,
            "arquivo_audio": os.path.basename(dest),
            "fracao_casamento": fracao,
        }
        por_cena[i] = ([sent], dur)

    partes, marcas, sentencas, durs = _coletar(
        falas, pasta,
        lambda i, _f: os.path.join(pasta, f"fala-{i:02d}.wav"),
        lambda i, _f, _d: por_cena[i],
    )
    audio = _concatenar(partes, pasta)
    _sincronizar_narracao(sentencas, durs, duracao_audio(audio))
    return (audio, marcas, sentencas, durs,
            round(float(conta["pausas_cortadas_s"]), 3))


def resumo_alinhamento_cenas(falas: list[str], sentencas: list[dict],
                             extensao_padrao: str = "wav") -> list[dict]:
    por_cena: dict[int, list[dict]] = {}
    for s in sentencas:
        if isinstance(s, dict) and isinstance(s.get("cena"), int):
            por_cena.setdefault(int(s["cena"]), []).append(s)
    resumo: list[dict] = []
    for i in range(1, len(falas) + 1):
        grupo = por_cena.get(i, [])
        if not grupo and i - 1 < len(sentencas) and isinstance(sentencas[i - 1], dict):
            grupo = [sentencas[i - 1]]
        origens = [str(s.get("origem_tempos") or "unknown") for s in grupo]
        unicas = list(dict.fromkeys(origens))
        origem = unicas[0] if len(unicas) == 1 else ("+".join(unicas) if unicas else "unknown")
        arquivo = next(
            (s.get("arquivo_audio") for s in grupo if isinstance(s.get("arquivo_audio"), str)),
            f"fala-{i:02d}.{extensao_padrao}",
        )
        fracao = next(
            (s.get("fracao_casamento") for s in grupo if "fracao_casamento" in s),
            None,
        )
        resumo.append({
            "cena": i,
            "arquivo_audio": arquivo,
            "origem_tempos": origem,
            "fracao_casamento": fracao,
        })
    return resumo


TTS_PROVEDORES_VALIDOS = ("gemini", "edge")


def provedor_tts_en() -> str:
    """Provedor TTS do perfil EN via DRAMAMUSE_TTS_PROVEDOR (`gemini` padrao ou `edge`)."""
    bruto = os.getenv("DRAMAMUSE_TTS_PROVEDOR", "").strip().lower()
    if not bruto:
        return "gemini"
    if bruto not in TTS_PROVEDORES_VALIDOS:
        validos = ", ".join(TTS_PROVEDORES_VALIDOS)
        raise ValueError(
            f"DRAMAMUSE_TTS_PROVEDOR invalido: {bruto!r} (esperado um de: {validos})"
        )
    return bruto


def _sintetizar_en(falas: list[str], pasta: str, voz_fallback: str,
                   estilos: list[str] | None = None,
                   vozes: list[str | None] | None = None,
                   estilos_edge: list[str] | None = None,
                   ) -> tuple[str, list[dict], list[dict], list[float], dict]:
    """Gemini com fallback de episodio inteiro para o edge en-US (WordBoundary):
    o provedor escolhido narra todas as cenas, nunca mistura vozes."""
    provedor = provedor_tts_en()
    if provedor == "edge":
        print(f"TTS EN: usando edge ({voz_fallback}) por DRAMAMUSE_TTS_PROVEDOR=edge",
              flush=True)
        sinteses = 0
    elif tts_gemini.disponivel():
        try:
            audio, marcas, sentencas, durs, cortadas = _sintetizar_gemini(
                falas, pasta, estilos, vozes)
            return audio, marcas, sentencas, durs, {
                "provedor_tts": "gemini", "sinteses_tts": 1,
                "pausas_cortadas_s": cortadas}
        except OrcamentoEsgotado:
            raise
        except ValidadorIndisponivel:
            # O wav pago existe; so a medida falhou. Trocar para o edge aqui
            # apagaria a fala paga: a etapa retenta com a midia intacta.
            raise
        except Exception as e:
            print(f"Aviso: Gemini TTS falhou ({type(e).__name__}: {redigir(str(e))[:120]}); "
                  "episodio inteiro no fallback edge", flush=True)
            # Os wav/recibos já pagos do Gemini ficam onde estão: o edge só os
            # troca depois de concluir (`_sintetizar_edge`).
            sinteses = 1  # tentativa completa que caiu no meio conta para o teto
    else:
        print(f"Aviso: GEMINI_API_KEY ausente; narracao EN no fallback edge ({voz_fallback})",
              flush=True)
        sinteses = 0
    audio, marcas, sentencas, durs, cortadas = _sintetizar_edge(
        falas, pasta, voz_fallback, False, RITMO_PCT, boundary="WordBoundary",
        estilos=estilos_edge if estilos_edge is not None else estilos)
    return audio, marcas, sentencas, durs, {
        "provedor_tts": "edge", "sinteses_tts": sinteses,
        "pausas_cortadas_s": cortadas}


def sintetizar_cenas(falas: list[str], pasta: str, voz: str | None = None,
                     dry_run: bool = False, ritmo: int = RITMO_PCT,
                     estilos: list[str] | None = None,
                     vozes: list[str | None] | None = None,
                     *, estilos_edge: list[str] | None = None) -> tuple[
                         str, list[dict], list[dict], list[float], dict]:
    """Sintetiza cada fala separada e concatena na fachada do perfil ativo.
    `vozes` = `voz_personagem` por cena (OIT-67): resolve para a voz Gemini do
    personagem com fallback para a narracao. Devolve tambem `info`: `provedor_tts`
    (gemini/edge/dry), `sinteses_tts` (sinteses completas do Gemini tentadas
    neste chamado, para o teto P16) e `pausas_cortadas_s` (total de pausa
    interna removida do audio)."""
    ct = perfil_ativo()
    voz = voz or voz_padrao(ct)
    if dry_run:
        audio, marcas, sentencas, durs, cortadas = _sintetizar_edge(
            falas, pasta, voz, True, ritmo)
        return audio, marcas, sentencas, durs, {
            "provedor_tts": "dry", "sinteses_tts": 0,
            "pausas_cortadas_s": cortadas}
    if ct.tomadas:
        return _sintetizar_en(falas, pasta, voz, estilos, vozes, estilos_edge)
    audio, marcas, sentencas, durs, cortadas = _sintetizar_edge(
        falas, pasta, voz, False, ritmo)
    return audio, marcas, sentencas, durs, {
        "provedor_tts": "edge", "sinteses_tts": 0,
        "pausas_cortadas_s": cortadas}


def sintetizar(texto: str, destino: str, voz: str = VOZ_PADRAO,
               dry_run: bool = False) -> tuple[list[dict], float]:
    """Compat: texto unico. Retorna (word_boundaries, duracao_segundos)."""
    sents, dur = _sintetizar_um(texto, destino, voz, dry_run, ultima_cena=True)
    return [p for s in sents for p in s["palavras"]], dur
