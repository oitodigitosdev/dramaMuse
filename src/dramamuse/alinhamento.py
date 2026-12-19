"""Alinhamento de palavras da fala com timestamps medidos via Whisper CLI."""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from pathlib import Path

from . import integridade_fala
from .utils import redigir

MODELO_PADRAO = "base.en"
TIMEOUT_WHISPER_S = 900
FRACAO_CASAMENTO_MIN = 0.6
DURACAO_MINIMA_PALAVRA_MS = 40
ORIGEM_WHISPER = "whisper_word_alignment"
ORIGEM_ESTIMADO = "estimated_acoustic_distribution"

_RE_NAO_ALNUM = re.compile(r"[^a-z0-9']+")
_CANDIDATOS_WHISPER = (
    Path("/usr/local/bin/whisper"),
    Path("~/.local/bin/whisper"),
)
_ESTADO_LOTE = threading.local()


def _aviso(mensagem: str) -> None:
    print(f"Aviso: {redigir(mensagem)}", flush=True)


def _normalizar(palavra: str) -> str:
    txt = unicodedata.normalize("NFKD", palavra)
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = txt.replace("\u2019", "'").replace("\u2018", "'").replace("`", "'").lower()
    return _RE_NAO_ALNUM.sub("", txt).strip("'")


def _peso_palavra(palavra: str) -> int:
    return max(1, sum(1 for c in palavra if c.isalnum()))


def _arquivo_executavel(caminho: str | os.PathLike[str]) -> bool:
    return os.path.isfile(caminho) and os.access(caminho, os.X_OK)


def _binario_whisper() -> str | None:
    escolhido = (os.environ.get("DRAMAMUSE_WHISPER") or "").strip()
    if escolhido:
        if _arquivo_executavel(escolhido):
            return escolhido
        return shutil.which(escolhido)
    encontrado = shutil.which("whisper")
    if encontrado:
        return encontrado
    for candidato in _CANDIDATOS_WHISPER:
        expandido = os.path.expanduser(str(candidato))
        if _arquivo_executavel(expandido):
            return expandido
    return None


def _diretorio_cache_modelo() -> Path:
    xdg = (os.environ.get("XDG_CACHE_HOME") or "").strip()
    base = Path(os.path.expanduser(xdg)) if xdg else Path(os.path.expanduser("~/.cache"))
    return base / "whisper"


def _modelo_whisper() -> tuple[str, Path, Path] | None:
    modelo = (os.environ.get("DRAMAMUSE_WHISPER_MODELO") or "").strip() or MODELO_PADRAO
    if Path(modelo).name != modelo or "\\" in modelo or modelo in (".", ".."):
        return None
    cache_dir = _diretorio_cache_modelo()
    caminho = cache_dir / f"{modelo}.pt"
    return modelo, cache_dir, caminho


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
    if not esperado.is_file():
        _aviso(
            f"whisper nao gerou JSON de alinhamento para {os.path.basename(caminho_audio)}; "
            "usando alinhamento estimado"
        )
        return None
    try:
        dados = json.loads(esperado.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as erro:
        _aviso(f"JSON do whisper ilegivel ({type(erro).__name__}); usando alinhamento estimado")
        return None
    if not isinstance(dados, dict):
        _aviso("JSON do whisper invalido; usando alinhamento estimado")
        return None
    return dados


def _executar_whisper_varios(binario: str, modelo: str, model_dir: Path,
                             caminhos_audio: list[str], outdir: str) -> bool:
    cmd = [
        binario,
        *[os.path.abspath(c) for c in caminhos_audio],
        "--model", modelo,
        "--model_dir", str(model_dir),
        "--language", "en",
        "--word_timestamps", "True",
        "--output_format", "json",
        "--fp16", "False",
        "--output_dir", outdir,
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
        return False
    if proc.returncode != 0:
        _aviso(f"whisper retornou codigo {proc.returncode}; usando alinhamento estimado")
        return False
    return True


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


def _garantir_duracao_minima(intervalos: list[tuple[int, int]],
                             limite_ms: int) -> list[tuple[int, int]]:
    """Garante monotonicidade, teto em `limite_ms` e duracao minima por palavra.

    Redistribui tempo das palavras vizinhas quando necessario (start==end,
    ancoras sobrepostas, recuos ou palavras finais apos dur_ms), evitando que
    eventos divididos no ASS fiquem com intervalo de 0 centesimos.
    """
    n = len(intervalos)
    if n == 0:
        return []
    teto = max(0, int(limite_ms))
    min_dur = min(DURACAO_MINIMA_PALAVRA_MS, teto // n) if teto >= n else 0
    saida: list[tuple[int, int]] = []
    anterior = 0
    for idx, (ini, fim) in enumerate(intervalos):
        restantes = n - idx
        ini_max = teto - restantes * min_dur
        fim_max = teto - (restantes - 1) * min_dur
        s = max(anterior, min(max(0, ini), ini_max))
        e = min(max(fim, s + min_dur), fim_max)
        saida.append((s, e))
        anterior = e
    return saida


def _casar_e_interpolar(palavras: list[str], whisper_palavras: list[dict],
                        fim_audio_ms: int,
                        dur_ms: int | None) -> tuple[list[dict] | None, float]:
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
    fracao = casadas_qtd / palavras_casaveis if palavras_casaveis > 0 else 0.0
    if palavras_casaveis == 0 or fracao < FRACAO_CASAMENTO_MIN:
        _aviso(
            f"alinhamento whisper baixo ({casadas_qtd}/{palavras_casaveis}); "
            "usando alinhamento estimado"
        )
        return None, round(fracao, 4)
    ancoras = [idx for idx, par in enumerate(casadas) if par is not None]
    intervalos = _preencher_lacunas(palavras, casadas, ancoras, fim_audio_ms)
    limite_ms = (
        dur_ms
        if dur_ms is not None
        else max(fim_audio_ms, len(palavras) * DURACAO_MINIMA_PALAVRA_MS)
    )
    limitados = [
        (min(max(0, ini), limite_ms), min(max(ini, fim), limite_ms))
        for ini, fim in intervalos
    ]
    ajustados = _garantir_duracao_minima(limitados, limite_ms)
    marcas = [
        {"word": palavra, "start_ms": ini, "end_ms": fim}
        for palavra, (ini, fim) in zip(palavras, ajustados, strict=True)
    ]
    return marcas, round(fracao, 4)


def _particionar_sem_colisao_stem(itens: list[tuple[int, list[str], str]]) -> list[list[tuple[int, list[str], str]]]:
    lotes: list[list[tuple[int, list[str], str]]] = []
    stems_lotes: list[set[str]] = []
    for item in itens:
        stem = Path(os.path.abspath(item[2])).stem
        alocado = False
        for lote, stems in zip(lotes, stems_lotes, strict=True):
            if stem not in stems:
                lote.append(item)
                stems.add(stem)
                alocado = True
                break
        if not alocado:
            lotes.append([item])
            stems_lotes.append({stem})
    return lotes


def _registrar_fracoes(resultados: list[list[dict] | None],
                       fracoes: list[float | None],
                       evidencias: dict[str, tuple[list[str], str, bool]] | None = None,
                       ) -> None:
    _ESTADO_LOTE.ultimo_resultado = resultados
    _ESTADO_LOTE.ultimas_fracoes = list(fracoes)
    _ESTADO_LOTE.evidencias_whisper = dict(evidencias or {})


def _evidencia_whisper_cena(palavras: list[str],
                            whisper_palavras: list[dict]) -> tuple[list[str], str, bool]:
    """(palavras do Whisper como ouvidas, ultima palavra da fala, casou no fim)."""
    ouvidas = integridade_fala.normalizar_palavras(
        " ".join(str(w.get("norm") or "") for w in whisper_palavras))
    tokens_fala = integridade_fala.normalizar_palavras(" ".join(palavras))
    ultima = tokens_fala[-1] if tokens_fala else ""
    casada = bool(ultima and ouvidas and ouvidas[-1] == ultima)
    return ouvidas, ultima, casada


def ultimas_fracoes(resultados: list[list[dict] | None]) -> list[float | None]:
    """Devolve as fracoes de casamento por cena da chamada correspondente de `alinhar_varias`."""
    if getattr(_ESTADO_LOTE, "ultimo_resultado", None) is resultados:
        return list(_ESTADO_LOTE.ultimas_fracoes)
    return [None] * len(resultados)


def alinhar_varias(pares: list[tuple[str, str]]) -> list[list[dict] | None]:
    """Alinha varias cenas (fala, caminho_audio) em lote usando o Whisper CLI.

    Mantem 1-para-1 a ordem de `pares`; cena que falhar ou casar abaixo do
    minimo vira None sozinha sem derrubar as demais.
    """
    resultados: list[list[dict] | None] = [None] * len(pares)
    fracoes: list[float | None] = [None] * len(pares)
    evidencias: dict[str, tuple[list[str], str, bool]] = {}
    if not pares:
        _registrar_fracoes(resultados, fracoes, evidencias)
        return resultados

    itens_validos: list[tuple[int, list[str], str]] = []
    for idx, (fala, caminho_audio) in enumerate(pares):
        palavras = fala.split()
        if not palavras:
            continue
        caminho = os.fspath(caminho_audio)
        if not caminho or not os.path.isfile(caminho):
            _aviso("audio ausente para alinhamento whisper; usando alinhamento estimado")
            continue
        itens_validos.append((idx, palavras, os.path.abspath(caminho)))

    if not itens_validos:
        _registrar_fracoes(resultados, fracoes, evidencias)
        return resultados

    binario = _binario_whisper()
    if not binario:
        _aviso("binario whisper ausente; usando alinhamento estimado")
        _registrar_fracoes(resultados, fracoes, evidencias)
        return resultados
    info_modelo = _modelo_whisper()
    if info_modelo is None:
        _aviso("modelo whisper invalido; usando alinhamento estimado")
        _registrar_fracoes(resultados, fracoes, evidencias)
        return resultados
    modelo, model_dir, caminho_modelo = info_modelo
    if not caminho_modelo.is_file():
        _aviso(f"modelo whisper {modelo} ausente em {caminho_modelo}; usando alinhamento estimado")
        _registrar_fracoes(resultados, fracoes, evidencias)
        return resultados

    for lote in _particionar_sem_colisao_stem(itens_validos):
        with tempfile.TemporaryDirectory() as tmpdir:
            ok = _executar_whisper_varios(
                binario, modelo, model_dir, [c for _, _, c in lote], tmpdir
            )
            if not ok:
                continue
            for idx, palavras, caminho in lote:
                dados = _ler_json_whisper(tmpdir, caminho)
                if dados is None:
                    continue
                extraido = _extrair_palavras_whisper(dados)
                if extraido is None:
                    continue
                whisper_palavras, max_fim_ms = extraido
                dur_ms = _duracao_audio_ms(caminho)
                fim_audio_ms = dur_ms if dur_ms is not None else max_fim_ms
                marcas, fracao = _casar_e_interpolar(
                    palavras, whisper_palavras, fim_audio_ms, dur_ms
                )
                resultados[idx] = marcas
                fracoes[idx] = fracao
                try:
                    evidencias[sha256_arquivo(caminho)] = _evidencia_whisper_cena(
                        palavras, whisper_palavras)
                except OSError:
                    pass

    _registrar_fracoes(resultados, fracoes, evidencias)
    return resultados


def alinhar_palavras(fala: str, caminho_audio: str | os.PathLike[str]) -> list[dict] | None:
    """Mede timestamps de cada palavra da fala usando Whisper CLI.

    Devolve lista de {"word", "start_ms", "end_ms"} na ordem de `fala.split()`,
    ou None quando nao for possivel medir (sem baixar modelos nem derrubar).
    """
    return alinhar_varias([(fala, os.fspath(caminho_audio))])[0]


def sha256_arquivo(caminho: str | os.PathLike[str]) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _palavras_whisper_de_info(info: dict) -> list[str] | None:
    bruto = None
    for chave in ("palavras_whisper_normalizadas", "palavras_whisper", "palavras_ouvidas"):
        if chave in info:
            bruto = info[chave]
            break
    if bruto is None:
        return None
    if isinstance(bruto, str):
        return integridade_fala.normalizar_palavras(bruto)
    if isinstance(bruto, (list, tuple)):
        partes: list[str] = []
        for item in bruto:
            if isinstance(item, dict):
                partes.append(str(item.get("word") or item.get("norm") or ""))
            else:
                partes.append(str(item))
        return integridade_fala.normalizar_palavras(" ".join(partes))
    return None


def _enriquecimento_whisper(info: dict, sha_audio: str | None) -> tuple[bool, list[str]] | None:
    """(ultima_palavra_casada, palavras_whisper_normalizadas) ou None sem evidencia."""
    ouvidas = _palavras_whisper_de_info(info)
    casada_explicita = info.get("ultima_palavra_casada")
    if ouvidas is None and not isinstance(casada_explicita, bool):
        evidencias = getattr(_ESTADO_LOTE, "evidencias_whisper", None)
        if sha_audio and isinstance(evidencias, dict) and sha_audio in evidencias:
            ouvidas_lote, _ultima, casada_lote = evidencias[sha_audio]
            return bool(casada_lote), list(ouvidas_lote)
        return None
    if ouvidas is None:
        ouvidas = []
    if isinstance(casada_explicita, bool):
        return casada_explicita, ouvidas
    texto_fala = ""
    for chave in ("fala", "texto", "ultima_palavra_roteiro", "ultima_palavra"):
        valor = info.get(chave)
        if isinstance(valor, str) and valor.strip():
            texto_fala = valor
            break
    if not texto_fala:
        return False, ouvidas
    tokens = integridade_fala.normalizar_palavras(texto_fala)
    ultima = tokens[-1] if tokens else ""
    return bool(ultima and ouvidas and ouvidas[-1] == ultima), ouvidas


def gravar_alinhamento(pasta: str | os.PathLike[str], cenas_info: list[dict], *,
                       pasta_audios: str | os.PathLike[str] | None = None) -> str:
    """Grava `alinhamento.json` vinculando origem, fracao, audios e legendas."""
    dest_dir = Path(pasta)
    audio_dir = Path(pasta_audios) if pasta_audios is not None else dest_dir
    cenas_saida: list[dict] = []
    for idx, info in enumerate(cenas_info, 1):
        nome_audio = info.get("arquivo_audio")
        sha_audio: str | None = None
        if isinstance(nome_audio, str) and nome_audio:
            cand = audio_dir / nome_audio
            if cand.is_file() and not cand.is_symlink():
                sha_audio = sha256_arquivo(cand)
            else:
                nome_audio = None
        else:
            nome_audio = None
        fracao = info.get("fracao_casamento")
        origem = str(info.get("origem_tempos") or "unknown")
        registro: dict = {
            "cena": int(info.get("cena", idx)),
            "arquivo_audio": nome_audio,
            "sha256_audio": sha_audio,
            "origem_tempos": origem,
            "fracao_casamento": (
                round(float(fracao), 4)
                if isinstance(fracao, (int, float)) and not isinstance(fracao, bool) and math.isfinite(fracao)
                else None
            ),
        }
        # E7: quando a cena vem de Whisper com evidencia disponivel (campos
        # explicitos em `info` ou o lote de `alinhar_varias` para este sha),
        # grava se a ultima palavra casou e as palavras ouvidas normalizadas.
        # Sem evidencia nao inventa os campos (retrocompativel com recibos antigos).
        if origem == ORIGEM_WHISPER:
            enriquecer = _enriquecimento_whisper(info, sha_audio)
            if enriquecer is not None:
                casada_whisper, palavras_whisper = enriquecer
                registro["ultima_palavra_casada"] = casada_whisper
                registro["palavras_whisper_normalizadas"] = palavras_whisper
                registro["palavras_whisper"] = palavras_whisper
        cenas_saida.append(registro)

    legendas_hashes: dict[str, str | None] = {}
    for nome_leg in ("legendas.srt", "legendas.ass"):
        caminho_leg = dest_dir / nome_leg
        legendas_hashes[nome_leg] = (
            sha256_arquivo(caminho_leg)
            if caminho_leg.is_file() and not caminho_leg.is_symlink()
            else None
        )

    payload = {
        "schema": 1,
        "num_cenas": len(cenas_saida),
        "cenas": cenas_saida,
        "legendas": legendas_hashes,
    }
    alvo = dest_dir / "alinhamento.json"
    fd, tmp_name = tempfile.mkstemp(prefix=".alinhamento-", dir=dest_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, alvo)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return str(alvo)
