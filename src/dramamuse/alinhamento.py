"""Alinhamento de palavras da fala com timestamps medidos via Whisper CLI."""
from __future__ import annotations

import difflib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .utils import redigir

MODELO_PADRAO = "base.en"
TIMEOUT_WHISPER_S = 600
FRACAO_CASAMENTO_MIN = 0.6

_RE_NAO_ALNUM = re.compile(r"[^a-z0-9']+")


def _aviso(mensagem: str) -> None:
    print(f"Aviso: {redigir(mensagem)}", flush=True)


def _normalizar(palavra: str) -> str:
    limpa = palavra.replace("\u2019", "'").replace("\u2018", "'").lower()
    return _RE_NAO_ALNUM.sub("", limpa).strip("'")


def _peso_palavra(palavra: str) -> int:
    return max(1, sum(1 for c in palavra if c.isalpha()))


def _binario_whisper() -> str | None:
    escolhido = (os.environ.get("DRAMAMUSE_WHISPER") or "").strip()
    if escolhido:
        return escolhido
    return shutil.which("whisper")


def _modelo_whisper() -> tuple[str, Path] | None:
    modelo = (os.environ.get("DRAMAMUSE_WHISPER_MODELO") or "").strip() or MODELO_PADRAO
    if Path(modelo).name != modelo or "\\" in modelo or modelo in (".", ".."):
        return None
    caminho = Path(os.path.expanduser("~/.cache/whisper")) / f"{modelo}.pt"
    return modelo, caminho


def _duracao_audio_ms(caminho_audio: str) -> int | None:
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", caminho_audio],
            capture_output=True, text=True, timeout=30, check=True,
        )
        dur_s = float(proc.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not math.isfinite(dur_s) or dur_s <= 0:
        return None
    return int(round(dur_s * 1000))


def _ler_json_whisper(tmpdir: str, caminho_audio: str) -> dict | None:
    esperado = Path(tmpdir) / f"{Path(caminho_audio).stem}.json"
    alvo = esperado if esperado.is_file() else None
    if alvo is None:
        candidatos = sorted(Path(tmpdir).glob("*.json"))
        if len(candidatos) == 1:
            alvo = candidatos[0]
    if alvo is None:
        _aviso("whisper nao gerou JSON de alinhamento; usando alinhamento estimado")
        return None
    try:
        dados = json.loads(alvo.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as erro:
        _aviso(f"JSON do whisper ilegivel ({type(erro).__name__}); usando alinhamento estimado")
        return None
    if not isinstance(dados, dict):
        _aviso("JSON do whisper invalido; usando alinhamento estimado")
        return None
    return dados


def _executar_whisper(binario: str, modelo: str, caminho_audio: str) -> dict | None:
    with tempfile.TemporaryDirectory() as tmpdir:
        cmd = [
            binario,
            caminho_audio,
            "--model", modelo,
            "--language", "en",
            "--word_timestamps", "True",
            "--output_format", "json",
            "--fp16", "False",
            "--output_dir", tmpdir,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT_WHISPER_S,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as erro:
            _aviso(f"falha ao executar whisper ({type(erro).__name__}); usando alinhamento estimado")
            return None
        if proc.returncode != 0:
            _aviso(f"whisper retornou codigo {proc.returncode}; usando alinhamento estimado")
            return None
        return _ler_json_whisper(tmpdir, caminho_audio)


def _extrair_palavras_whisper(dados: dict) -> tuple[list[dict], int] | None:
    segmentos = dados.get("segments")
    if not isinstance(segmentos, list):
        _aviso("JSON do whisper sem segments; usando alinhamento estimado")
        return None
    palavras: list[dict] = []
    max_fim_ms = 0
    for seg in segmentos:
        if not isinstance(seg, dict):
            _aviso("segmento invalido no JSON do whisper; usando alinhamento estimado")
            return None
        fim_seg = seg.get("end")
        if isinstance(fim_seg, (int, float)) and not isinstance(fim_seg, bool) and math.isfinite(fim_seg):
            max_fim_ms = max(max_fim_ms, max(0, int(round(float(fim_seg) * 1000))))
        brutas = seg.get("words")
        if brutas is None:
            continue
        if not isinstance(brutas, list):
            _aviso("words invalido no JSON do whisper; usando alinhamento estimado")
            return None
        for item in brutas:
            if not isinstance(item, dict):
                _aviso("item de palavra invalido no JSON do whisper; usando alinhamento estimado")
                return None
            texto = item.get("word")
            ini = item.get("start")
            fim = item.get("end")
            if not isinstance(texto, str) or isinstance(ini, bool) or isinstance(fim, bool):
                _aviso("palavra incompleta no JSON do whisper; usando alinhamento estimado")
                return None
            try:
                ini_f = float(ini)  # type: ignore[arg-type]
                fim_f = float(fim)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                _aviso("tempo invalido no JSON do whisper; usando alinhamento estimado")
                return None
            if not (math.isfinite(ini_f) and math.isfinite(fim_f)):
                _aviso("tempo nao finito no JSON do whisper; usando alinhamento estimado")
                return None
            ini_ms = max(0, int(round(ini_f * 1000)))
            fim_ms = max(ini_ms, int(round(fim_f * 1000)))
            max_fim_ms = max(max_fim_ms, fim_ms)
            norm = _normalizar(texto)
            if norm:
                palavras.append({"norm": norm, "start_ms": ini_ms, "end_ms": fim_ms})
    return palavras, max_fim_ms


def _interpolar_bloco(palavras: list[str], ini_idx: int, fim_idx: int,
                      t_ini: int, t_fim: int) -> list[tuple[int, int]]:
    t_fim = max(t_ini, t_fim)
    pesos = [_peso_palavra(palavras[k]) for k in range(ini_idx, fim_idx)]
    total = sum(pesos)
    dur = t_fim - t_ini
    intervalos: list[tuple[int, int]] = []
    cursor = t_ini
    for idx, peso in enumerate(pesos):
        fatia = dur * peso // total if idx < len(pesos) - 1 else t_fim - cursor
        intervalos.append((cursor, cursor + fatia))
        cursor += fatia
    return intervalos


def _preencher_lacunas(palavras: list[str], casadas: list[tuple[int, int] | None],
                       ancoras: list[int], fim_audio_ms: int) -> list[tuple[int, int]]:
    intervalos: list[tuple[int, int]] = [(0, 0)] * len(palavras)
    for idx in ancoras:
        par = casadas[idx]
        assert par is not None
        intervalos[idx] = par
    primeiro = ancoras[0]
    if primeiro > 0:
        par_primeiro = casadas[primeiro]
        assert par_primeiro is not None
        intervalos[0:primeiro] = _interpolar_bloco(palavras, 0, primeiro, 0, par_primeiro[0])
    for idx in range(len(ancoras) - 1):
        a, b = ancoras[idx], ancoras[idx + 1]
        if b - a > 1:
            par_a = casadas[a]
            par_b = casadas[b]
            assert par_a is not None and par_b is not None
            intervalos[a + 1:b] = _interpolar_bloco(palavras, a + 1, b, par_a[1], par_b[0])
    ultimo = ancoras[-1]
    if ultimo + 1 < len(palavras):
        par_ultimo = casadas[ultimo]
        assert par_ultimo is not None
        intervalos[ultimo + 1:len(palavras)] = _interpolar_bloco(
            palavras, ultimo + 1, len(palavras), par_ultimo[1], fim_audio_ms
        )
    return intervalos


def _casar_e_interpolar(palavras: list[str], whisper_palavras: list[dict],
                        fim_audio_ms: int, dur_ms: int | None) -> list[dict] | None:
    norm_fala = [_normalizar(p) for p in palavras]
    norm_whisper = [w["norm"] for w in whisper_palavras]
    matcher = difflib.SequenceMatcher(None, norm_fala, norm_whisper, autojunk=False)
    casadas: list[tuple[int, int] | None] = [None] * len(palavras)
    casadas_qtd = 0
    for tag, i1, i2, j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                if norm_fala[i1 + offset]:
                    w = whisper_palavras[j1 + offset]
                    casadas[i1 + offset] = (w["start_ms"], w["end_ms"])
                    casadas_qtd += 1
    palavras_casaveis = sum(1 for norm in norm_fala if norm)
    if palavras_casaveis == 0 or casadas_qtd / palavras_casaveis < FRACAO_CASAMENTO_MIN:
        _aviso(
            f"alinhamento whisper baixo ({casadas_qtd}/{palavras_casaveis}); "
            "usando alinhamento estimado"
        )
        return None
    ancoras = [idx for idx, par in enumerate(casadas) if par is not None]
    intervalos = _preencher_lacunas(palavras, casadas, ancoras, fim_audio_ms)

    marcas: list[dict] = []
    anterior = 0
    for palavra, (ini, fim) in zip(palavras, intervalos, strict=True):
        ini = max(anterior, ini)
        if dur_ms is not None:
            ini = min(ini, dur_ms)
        fim = max(ini, fim)
        if dur_ms is not None:
            fim = min(fim, dur_ms)
        marcas.append({"word": palavra, "start_ms": ini, "end_ms": fim})
        anterior = fim
    return marcas


def alinhar_palavras(fala: str, caminho_audio: str | os.PathLike[str]) -> list[dict] | None:
    """Mede timestamps de cada palavra da fala usando Whisper CLI.

    Devolve lista de {"word", "start_ms", "end_ms"} na ordem de `fala.split()`,
    ou None quando nao for possivel medir (sem baixar modelos nem derrubar).
    """
    palavras = fala.split()
    if not palavras:
        return None
    caminho = os.fspath(caminho_audio)
    if not caminho or not os.path.isfile(caminho):
        _aviso("audio ausente para alinhamento whisper; usando alinhamento estimado")
        return None
    binario = _binario_whisper()
    if not binario:
        _aviso("binario whisper ausente; usando alinhamento estimado")
        return None
    info_modelo = _modelo_whisper()
    if info_modelo is None:
        _aviso("modelo whisper invalido; usando alinhamento estimado")
        return None
    modelo, caminho_modelo = info_modelo
    if not caminho_modelo.is_file():
        _aviso(f"modelo whisper {modelo} ausente em {caminho_modelo}; usando alinhamento estimado")
        return None
    dados = _executar_whisper(binario, modelo, caminho)
    if dados is None:
        return None
    extraido = _extrair_palavras_whisper(dados)
    if extraido is None:
        return None
    whisper_palavras, max_fim_ms = extraido
    dur_ms = _duracao_audio_ms(caminho)
    fim_audio_ms = dur_ms if dur_ms is not None else max_fim_ms
    return _casar_e_interpolar(palavras, whisper_palavras, fim_audio_ms, dur_ms)
