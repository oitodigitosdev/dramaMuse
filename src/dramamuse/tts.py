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
import os
import subprocess
import time
import tempfile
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


def _sintetizar_um(texto: str, destino: str, voz: str, dry_run: bool,
                   ritmo: int = RITMO_PCT,
                   boundary: Literal["WordBoundary", "SentenceBoundary"] | None = None
                   ) -> tuple[list[dict], float]:
    """Uma fala -> arquivo. Retorna (sentencas locais em segundos, duracao)."""
    if not dry_run:
        erro: object = "sem audio"
        for _ in range(3):
            with tempfile.NamedTemporaryFile(dir=Path(destino).parent, suffix=".mp3.part", delete=False) as f:
                temporario = f.name
            try:
                palavras, frases_raw, tem_audio = asyncio.run(
                    _falar(texto, voz, temporario, ritmo, boundary))
                if tem_audio:
                    dur = validar_audio(temporario, "mp3")
                    sentencas = _montar_sentencas(palavras, frases_raw, texto, dur)
                    os.replace(temporario, destino)
                    return sentencas, dur
            except OrcamentoEsgotado:
                raise
            except Exception as e:
                erro = e
            finally:
                if os.path.exists(temporario):
                    os.unlink(temporario)
        raise RuntimeError(f"edge-tts falhou 3x ({redigir(str(erro))}) para: {texto[:60]!r}")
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
                     boundary: Literal["WordBoundary", "SentenceBoundary"] | None = None
                     ) -> tuple[str, list[dict], list[dict], list[float]]:
    partes, marcas, sentencas, durs = _coletar(
        falas, pasta,
        lambda i, _f: os.path.join(pasta, f"fala-{i:02d}.mp3"),
        lambda i, fala, dest: _sintetizar_um(fala, dest, voz, dry_run, ritmo, boundary))
    return _concatenar(partes, pasta), marcas, sentencas, durs


SILENCIO_INICIAL_DB = -50  # abaixo disso e silencio antes da 1a palavra
SILENCIO_INICIAL_RESTO_S = 0.05  # respiro mantido antes da 1a palavra


def cortar_silencio_inicial(caminho: str) -> bool:
    """Tira so o silencio do comeco do arquivo (silenceremove de inicio, o fim e as
    pausas internas ficam). Falha do ffmpeg nao derruba o episodio: mantem o
    original e devolve False."""
    base, ext = os.path.splitext(caminho)
    tmp = f"{base}.corte{ext}"
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", caminho, "-af",
                        "silenceremove=start_periods=1:start_duration=0:"
                        f"start_threshold={SILENCIO_INICIAL_DB}dB:"
                        f"start_silence={SILENCIO_INICIAL_RESTO_S}",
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


def _sintetizar_gemini(falas: list[str], pasta: str, estilos: list[str] | None,
                       vozes: list[str | None] | None = None
                       ) -> tuple[str, list[dict], list[dict], list[float]]:
    """Uma chamada por cena; erros de rede ganham no maximo RETRIES_CENA_MAX
    novas tentativas no episodio (teto P16). Erro persistente propaga e o
    episodio inteiro cai no fallback edge. `vozes` = `voz_personagem` por cena:
    resolve para a voz Gemini do personagem (ou a padrao, quando ausente)."""
    retries = 0

    def _chamar(fala: str, dest: str, estilo: str | None, voz_cena: str | None) -> None:
        if voz_cena:
            tts_gemini.sintetizar(fala, dest, estilo, voz=voz_cena)
        else:
            tts_gemini.sintetizar(fala, dest, estilo)

    def _um(i: int, fala: str, dest: str) -> tuple[list[dict], float]:
        nonlocal retries
        estilo = estilos[i - 1] if estilos and i - 1 < len(estilos) else None
        voz_cena = voz_de_personagem(vozes[i - 1]) if vozes and i - 1 < len(vozes) else None
        try:
            _chamar(fala, dest, estilo, voz_cena)
        except OrcamentoEsgotado:
            raise
        except Exception as e:
            if retries >= RETRIES_CENA_MAX:
                raise
            retries += 1
            print(f"Gemini TTS falhou na cena {i} ({type(e).__name__}: {redigir(str(e))[:120]}), "
                  "repetindo...", flush=True)
            time.sleep(PAUSA_RETRY_S)
            _chamar(fala, dest, estilo, voz_cena)
        if i == 1:
            cortar_silencio_inicial(dest)  # 1a fala no frame 0 (<= 0,3 s)
        dur = duracao_audio(dest)
        return [{"inicio": 0.0, "fim": dur,
                 "palavras": distribuir_palavras(fala, 0, int(dur * 1000)),
                 "origem_tempos": "estimated_duration_distribution"}], dur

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
        falas, pasta, voz_fallback, False, RITMO_PCT, boundary="WordBoundary")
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
