#!/usr/bin/env python3
"""Refaz legendas de um episodio pronto usando alinhar_varias sem gastar nem re-renderizar."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SRC = RAIZ / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dramamuse import alinhamento, subs, tts  # noqa: E402


def _caminho_fala(pasta: Path, indice: int) -> Path:
    wav = pasta / f"fala-{indice:02d}.wav"
    if wav.is_file():
        return wav
    mp3 = pasta / f"fala-{indice:02d}.mp3"
    if mp3.is_file():
        return mp3
    raise FileNotFoundError(f"audio ausente para cena {indice}: {wav}")


def relegendar_episodio(pasta_episodio: Path, pasta_saida: Path | None = None) -> dict:
    pasta = Path(pasta_episodio)
    caminho_roteiro = pasta / "roteiro.json"
    if not caminho_roteiro.is_file():
        raise FileNotFoundError(f"roteiro.json ausente em {pasta}")
    roteiro = json.loads(caminho_roteiro.read_text(encoding="utf-8"))
    cenas = roteiro.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        raise ValueError(f"roteiro.json sem cenas em {pasta}")

    falas = [str((c.get("fala") if isinstance(c, dict) else "") or "") for c in cenas]
    audios = [_caminho_fala(pasta, i) for i in range(1, len(falas) + 1)]
    audios_abs = [os.path.abspath(str(audio)) for audio in audios]

    alinhados = alinhamento.alinhar_varias(list(zip(falas, audios_abs, strict=True)))
    fracoes = alinhamento.ultimas_fracoes(alinhados)

    t_acum = 0.0
    marcas: list[dict] = []
    sentencas: list[dict] = []
    durs: list[float] = []
    cenas_alinhamento: list[dict] = []

    for idx, (fala, audio, audio_abs, locais, fracao) in enumerate(
        zip(falas, audios, audios_abs, alinhados, fracoes, strict=True), 1
    ):
        dur = tts.duracao_audio(audio_abs)
        if locais is not None and tts.validar_marcas_subs(fala, locais, dur):
            origem = alinhamento.ORIGEM_WHISPER
        else:
            origem = alinhamento.ORIGEM_ESTIMADO
            locais = tts.distribuir_palavras_acustico(
                fala, 0, int(round(dur * 1000)), caminho_audio=audio_abs
            )
        offset_ms = int(t_acum * 1000)
        globais = [
            {
                "word": p["word"],
                "start_ms": p["start_ms"] + offset_ms,
                "end_ms": p["end_ms"] + offset_ms,
            }
            for p in locais
        ]
        sentencas.append({
            "inicio": t_acum,
            "fim": dur + t_acum,
            "origem_tempos": origem,
            "palavras": globais,
        })
        cenas_alinhamento.append({
            "cena": idx,
            "arquivo_audio": audio.name,
            "origem_tempos": origem,
            "fracao_casamento": fracao,
        })
        marcas.extend(globais)
        durs.append(dur)
        t_acum += dur

    destino = Path(pasta_saida) if pasta_saida is not None else pasta / "relegendado"
    destino.mkdir(parents=True, exist_ok=True)
    frases = subs.eventos_de_frases(sentencas) if sentencas else subs.agrupar_frases(marcas)
    srt_path = subs.escrever_srt(frases, str(destino / "legendas.srt"))
    ass_path = subs.escrever_ass(frases, str(destino / "legendas.ass"))
    alinhamento_path = alinhamento.gravar_alinhamento(
        destino, cenas_alinhamento, pasta_audios=pasta
    )
    marcas_path = destino / "marcas.json"
    dados = {
        "pasta": str(pasta),
        "marcas": marcas,
        "sentencas": sentencas,
        "duracoes_cenas": [round(d, 3) for d in durs],
        "origens_tempos": sorted({s["origem_tempos"] for s in sentencas}),
    }
    marcas_path.write_text(
        json.dumps(dados, ensure_ascii=False, indent=2) + os.linesep, encoding="utf-8"
    )
    return {
        "saida": str(destino),
        "srt": srt_path,
        "ass": ass_path,
        "alinhamento": alinhamento_path,
        "marcas": str(marcas_path),
        "origens_tempos": dados["origens_tempos"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Refaz legendas (SRT + ASS + alinhamento.json + marcas.json) de um episodio pronto via Whisper."
    )
    parser.add_argument("pasta", help="Pasta do episodio pronto (com roteiro.json e fala-NN.wav)")
    parser.add_argument("--saida", default=None, help="Diretorio de saida (padrao: <pasta>/relegendado)")
    args = parser.parse_args(argv)
    try:
        resultado = relegendar_episodio(
            Path(args.pasta), Path(args.saida) if args.saida else None
        )
    except (OSError, ValueError, json.JSONDecodeError, subprocess.CalledProcessError) as erro:
        print(f"Erro ao relegendar: {erro}", file=sys.stderr)
        return 1
    print(json.dumps(resultado, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
