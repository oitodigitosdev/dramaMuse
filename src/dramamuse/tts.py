"""Narracao via edge-tts: sintese por cena (sincronia fala-imagem garantida).

Usa WordBoundary quando o servico envia; senao SentenceBoundary distribuido
por palavra; senao divide a duracao real medida. Audio real nunca e descartado;
sem audio do edge-tts so o dry-run segue (com silencio estimado).

A voz e o ajuste de ritmo sao por perfil: o PT usa a voz pt-BR fixa com rate de
0% a +20%; o en_folclore usa o fallback edge en-US sem rate (a voz Gemini
escolhida entra no M5/M6, sem loop de ritmo).
"""
from __future__ import annotations

import asyncio
import os
import subprocess

from .contrato import perfil_ativo

VOZ_PADRAO = "pt-BR-AntonioNeural"
VOZ_PADRAO_EN = "en-US-ChristopherNeural"  # fallback edge do perfil EN ate a voz do M5/M6
RITMO_PCT = 10  # ritmo agil de short; voz grave preservada
SEGUNDOS_POR_PALAVRA = 0.365  # medido: 2,74 palavras/s nos episodios reais (silencio do dry-run)


def voz_padrao(ct=None) -> str:
    """Voz TTS padrao do perfil ativo."""
    ct = ct or perfil_ativo()
    return VOZ_PADRAO_EN if ct.tomadas else VOZ_PADRAO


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


async def _falar(texto: str, voz: str, destino: str,
                 ritmo: int = RITMO_PCT) -> tuple[list[dict], list[dict], bool]:
    """Retorna (palavras, frases_brutas, tem_audio). Tempos em ms, locais ao arquivo."""
    import edge_tts

    palavras: list[dict] = []
    frases: list[dict] = []
    tem_audio = False
    comm = edge_tts.Communicate(texto, voz, rate=f"{ritmo:+d}%")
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
                              "fim": dentro[-1]["end_ms"] / 1000.0, "palavras": dentro})
        if sents:
            return sents
    if palavras:
        return [{"inicio": palavras[0]["start_ms"] / 1000.0,
                 "fim": palavras[-1]["end_ms"] / 1000.0, "palavras": palavras}]
    if frases_raw:
        sents = []
        for fr in frases_raw:
            ini, fim = fr["offset"] // 10000, (fr["offset"] + fr["duration"]) // 10000
            sents.append({"inicio": ini / 1000.0, "fim": fim / 1000.0,
                          "palavras": distribuir_palavras(fr["text"], ini, fim)})
        return sents
    return [{"inicio": 0.0, "fim": dur,
             "palavras": distribuir_palavras(texto, 0, int(dur * 1000))}]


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


def _sintetizar_um(texto: str, destino: str, voz: str, dry_run: bool,
                   ritmo: int = RITMO_PCT) -> tuple[list[dict], float]:
    """Uma fala -> arquivo. Retorna (sentencas locais em segundos, duracao)."""
    if not dry_run:
        erro: object = "sem audio"
        for _ in range(3):
            open(destino, "wb").close()
            try:
                palavras, frases_raw, tem_audio = asyncio.run(_falar(texto, voz, destino, ritmo))
            except Exception as e:  # rede instavel: tenta de novo
                erro = e
                continue
            if tem_audio:
                dur = duracao_audio(destino)
                return _montar_sentencas(palavras, frases_raw, texto, dur), dur
        raise RuntimeError(f"edge-tts falhou 3x ({erro}) para: {texto[:60]!r}")
    marcas, dur = _silencio_estimado(texto, destino)
    return [{"inicio": 0.0, "fim": dur, "palavras": marcas}], dur


def sintetizar_cenas(falas: list[str], pasta: str, voz: str = VOZ_PADRAO, dry_run: bool = False,
                     ritmo: int = RITMO_PCT) -> tuple[str, list[dict], list[dict], list[float]]:
    """Sintetiza cada fala separada e concatena. Retorna (mp3, marcas, sentencas, durs)."""
    partes, marcas, sentencas, durs = [], [], [], []
    t_acum = 0.0
    for i, fala in enumerate(falas, 1):
        dest = os.path.join(pasta, f"fala-{i:02d}.mp3")
        sents, dur = _sintetizar_um(fala, dest, voz, dry_run, ritmo)
        for s in sents:
            sentencas.append({"inicio": s["inicio"] + t_acum, "fim": s["fim"] + t_acum,
                              "palavras": [
                                  {"word": p["word"],
                                   "start_ms": p["start_ms"] + int(t_acum * 1000),
                                   "end_ms": p["end_ms"] + int(t_acum * 1000)}
                                  for p in s["palavras"]]})
            marcas.extend(sentencas[-1]["palavras"])
        partes.append(dest)
        durs.append(dur)
        t_acum += dur
    lista = os.path.join(pasta, "falas.txt")
    with open(lista, "w") as f:
        for p in partes:
            f.write(f"file '{os.path.abspath(p)}'\n")
    final = os.path.join(pasta, "narracao.mp3")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", lista, "-c:a", "libmp3lame", final], check=True)
    os.remove(lista)
    return final, marcas, sentencas, durs


def sintetizar(texto: str, destino: str, voz: str = VOZ_PADRAO,
               dry_run: bool = False) -> tuple[list[dict], float]:
    """Compat: texto unico. Retorna (word_boundaries, duracao_segundos)."""
    sents, dur = _sintetizar_um(texto, destino, voz, dry_run)
    return [p for s in sents for p in s["palavras"]], dur
