"""Sonoplastia recorrente (foley) planejada pelas palavras da narração.

O plano nasce das ações audíveis narradas em inglês, alinhadas ao tempo REAL
de cada palavra (karaoke do `legendas.ass`, corrigido pelo chamador quando a
voz foi concatenada), nunca do nome da lenda nem de timestamps fixos:

- onomatopeia vocalizada (`tick tick tick`) vira tick em cada palavra;
- verbo de ato no passado (`landed`, `cracked`, `shrieked`, `texted`) vira o
  foley correspondente no início da palavra;
- nome de objeto sozinho (`whip`, `salt`, `roof`, nome da criatura) não vira
  som: sem ato narrado, sem efeito;
- menção, negação, futuro/hipótese (`never open`, `it never landed`, `you'll
  hear`) não disparam ação — exceto a onomatopeia, que é o próprio som dito.

Síntese stdlib determinística (sem numpy, sem amostras de terceiros): ruído
filtrado por diferenças/médias móveis e senos com envelope exponencial,
pico normalizado e fade anti-clique. Volumes pensados para ficar sob a voz e
sobre a trilha duckada: o mais alto (estalo do chicote) a -11 dBFS no premix,
o resto entre -15 e -22 dB; o `loudnorm` final do render segura o pico.
"""
from __future__ import annotations

import math
import random
import re
import struct
import unicodedata
import wave
from dataclasses import dataclass
from pathlib import Path

SR_PADRAO = 48000
PICO_SINTETIZADO = 0.92
PICO_PREMIX = 0.98

# tipo -> (duracao nominal s, volume dB no premix, pan -1..1)
TIPOS: dict[str, tuple[float, float, float]] = {
    "tick": (0.09, -20.0, 0.0),
    "impacto_pouso": (0.50, -15.0, 0.0),
    "chicote": (0.30, -11.0, 0.0),
    "estalo": (0.18, -17.0, 0.0),
    "sal": (0.50, -22.0, 0.0),
    "grito_criatura": (0.90, -18.0, 0.35),
    "fuga": (1.20, -18.0, -0.20),
    "alerta_mensagem": (0.45, -20.0, 0.0),
    "tensao": (1.30, -16.0, 0.0),
    "impacto": (0.30, -16.0, 0.0),
    "porta": (0.55, -20.0, 0.0),
    "passos": (0.80, -21.0, 0.0),
}

# Espaço mínimo entre eventos do mesmo tipo: rajada de palavra repetida ou
# de foley vizinho não vira metralhadora.
GAP_MINIMO_S = {"tick": 0.18, "tensao": 2.5}
GAP_PADRAO_S = 0.70
MAX_NAO_TICK_EM_2S = 3
MAX_EVENTOS = 60


@dataclass(frozen=True)
class Evento:
    """Um foley planejado: onde, qual, quão alto e por causa de qual palavra."""

    tipo: str
    tempo_s: float
    volume_db: float = -18.0
    duracao_s: float = 0.3
    palavra: str = ""
    motivo: str = ""
    pan: float = 0.0
    cena: int | None = None

    def como_dict(self) -> dict:
        return {
            "tipo": self.tipo,
            "tempo_s": round(self.tempo_s, 3),
            "volume_db": self.volume_db,
            "duracao_s": self.duracao_s,
            "palavra": self.palavra,
            "motivo": self.motivo,
            "pan": self.pan,
            **({"cena": self.cena} if self.cena is not None else {}),
        }


def normalizar_palavra(texto: str) -> str:
    """Minúscula sem acento/pontuação para casar verbo e contexto."""
    txt = unicodedata.normalize("NFKD", str(texto or ""))
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    txt = txt.replace("\u2019", "'").lower()
    return re.sub(r"[^a-z0-9']", "", txt).strip("'")


def _inicio_de(palavra: dict) -> float | None:
    for chave, escala in (("startSec", 1.0), ("start_s", 1.0), ("start", 1.0),
                          ("start_ms", 0.001), ("inicio_s", 1.0)):
        valor = palavra.get(chave)
        if isinstance(valor, (int, float)) and not isinstance(valor, bool):
            return float(valor) * escala
    return None


def _texto_de(palavra: dict) -> str:
    for chave in ("text", "word", "palavra", "texto"):
        valor = palavra.get(chave)
        if isinstance(valor, str) and valor.strip():
            return valor.strip()
    return ""


def _segundos_do_ass(ts: str) -> float:
    h, m, s = ts.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _segmentos_karaoke(texto_ass: str) -> list[tuple[float, float, str]]:
    """(início_cs, fim_cs, texto) de cada trecho, pelos tags \\k do karaoke."""
    partes = re.split(r"(\{[^}]*\})", texto_ass)
    segmentos: list[tuple[float, float, str]] = []
    cursor_cs = 0.0
    pendente: float | None = None

    def _somar() -> None:
        nonlocal cursor_cs, pendente
        if pendente is not None:
            cursor_cs += pendente
            pendente = None

    for parte in partes:
        if parte.startswith("{") and parte.endswith("}"):
            for achado in re.finditer(r"\\k(?:f|o)?(\d+)", parte):
                _somar()
                pendente = float(achado.group(1))
            continue
        visivel = parte.replace("\\N", " ").replace("\\n", " ")
        if not visivel:
            continue
        if visivel.strip():
            duracao = pendente or 0.0
            segmentos.append((cursor_cs, cursor_cs + duracao, visivel))
            cursor_cs += duracao
            pendente = None
        else:
            _somar()
    _somar()
    return segmentos


def ler_palavras_ass(caminho: str | Path) -> list[dict]:
    """Palavras da camada 0 do ASS com início/fim reais do karaoke (\\k).

    Não usa o `remotion_m4`: o módulo é stdlib puro para o caminho de áudio
    não arrastar PIL/requests só para ler legenda.
    """
    palavras: list[dict] = []
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        if not linha.startswith("Dialogue:"):
            continue
        campos = linha.split(",", 4)
        if len(campos) < 5 or campos[0].strip() != "Dialogue: 0":
            continue
        inicio_s = _segundos_do_ass(campos[1])
        fim_s = _segundos_do_ass(campos[2])
        for ini_cs, fim_cs, texto in _segmentos_karaoke(campos[4]):
            pedacos = texto.split()
            if not pedacos:
                continue
            total = max(1, len(texto))
            for pedaco in pedacos:
                pos = texto.find(pedaco)
                if pos < 0:
                    pos = 0
                ini_p = inicio_s + (ini_cs + (fim_cs - ini_cs) * pos / total) / 100
                fim_p = inicio_s + (ini_cs + (fim_cs - ini_cs) * (pos + len(pedaco)) / total) / 100
                ini_p = max(inicio_s, min(fim_s, ini_p))
                fim_p = max(inicio_s, min(fim_s, max(ini_p, fim_p)))
                palavras.append({
                    "text": pedaco,
                    "startSec": round(ini_p, 3),
                    "endSec": round(fim_p, 3),
                    "start_ms": int(round(ini_p * 1000)),
                    "end_ms": int(round(fim_p * 1000)),
                })
    return palavras


_NEGACOES = {"not", "no", "never", "n't", "didn't", "doesn't", "don't", "won't",
             "cannot", "can't", "isn't", "wasn't", "haven't", "hadn't"}
_FUTURO = {"will", "would", "shall", "might", "maybe", "going"}


def _contexto(norms: list[str], i: int, antes: int, depois: int) -> list[str]:
    return norms[max(0, i - antes): i] + norms[i + 1: i + 1 + depois]


def _negado(norms: list[str], i: int) -> bool:
    return any(p in _NEGACOES or p.endswith("n't") for p in norms[max(0, i - 3):i])


def _hipotetico(norms: list[str], i: int) -> bool:
    janela = norms[max(0, i - 2):i]
    return any(p in _FUTURO for p in janela) or bool(janela and janela[-1] == "to")


def planejar(palavras: list[dict], *, duracao_total: float | None = None) -> list[Evento]:
    """Eventos de foley das ações audíveis narradas, em inglês, por palavra.

    `palavras`: dicts com `text`/`word` e `startSec` (ou `start_ms`), já no
    tempo real da voz que vai para o mix. Cada regra olha só a palavra de
    disparo e o contexto da mesma frase; nome de lenda/criatura nunca dispara.
    """
    itens: list[tuple[float, str, str, int | None]] = []
    for palavra in palavras:
        if not isinstance(palavra, dict):
            continue
        inicio = _inicio_de(palavra)
        texto = _texto_de(palavra)
        if inicio is None or not texto or not math.isfinite(inicio):
            continue
        cena = palavra.get("cena") if isinstance(palavra.get("cena"), int) else None
        itens.append((float(inicio), texto, normalizar_palavra(texto), cena))
    itens.sort(key=lambda item: item[0])
    norms = [n for _t, _txt, n, _c in itens]

    def _evento(tipo: str, i: int, desloc: float, motivo: str) -> Evento:
        dur, vol, pan = TIPOS[tipo]
        return Evento(tipo=tipo, tempo_s=round(max(0.0, itens[i][0] + desloc), 3),
                      volume_db=vol, duracao_s=dur, palavra=itens[i][1],
                      motivo=motivo, pan=pan, cena=itens[i][3])

    candidatos: list[Evento] = []
    n = len(itens)
    for i, (_t, _txt, w, _cena) in enumerate(itens):
        anterior = norms[max(0, i - 8):i]
        seguintes = norms[i + 1:i + 4]
        if w in ("tick", "tock"):
            # Onomatopeia vocalizada: o som é a palavra, mesmo após "you'll hear".
            candidatos.append(_evento("tick", i, 0.0, "onomatopeia tick narrada"))
        elif w in ("landed", "lands"):
            if w == "landed" and not _negado(norms, i) and not _hipotetico(norms, i):
                candidatos.append(_evento("impacto_pouso", i, 0.03, "pouso narrado"))
        elif w in ("cracked", "crack"):
            if _negado(norms, i):
                continue
            if any(p in ("whip", "tail", "rope", "cord", "stingray's", "stingray")
                   for p in anterior):
                candidatos.append(_evento("chicote", i, 0.08, "estalo de chicote narrado"))
            elif w == "cracked":
                candidatos.append(_evento("estalo", i, 0.08, "estalo narrado"))
        elif w in ("salt", "sand", "ash", "rice", "earth", "dirt", "powder"):
            if any(p in ("threw", "throw", "throws", "tossed", "throwing",
                         "scattered", "sprinkled") for p in norms[max(0, i - 5):i]):
                candidatos.append(_evento("sal", i, 0.05, f"{w} arremessado narrado"))
        elif w in ("shrieked", "shrieking", "shriek"):
            if i and norms[i - 1] in ("i", "she", "he", "they"):
                continue  # sujeito humano: o grito já está na voz
            if not _negado(norms, i):
                candidatos.append(_evento("grito_criatura", i, 0.05, "grito da criatura narrado"))
        elif w in ("ran", "run", "runs", "fled", "fleeing"):
            if _negado(norms, i):
                continue
            if seguintes and seguintes[0] in ("off", "away", "out"):
                candidatos.append(_evento("fuga", i, 0.02, "retirada narrada"))
            elif w == "run" and (i and norms[i - 1] == "down" or i == n - 1):
                candidatos.append(_evento("tensao", i, 0.0, "imperativo do gancho"))
        elif w in ("texted", "messaged"):
            if not _negado(norms, i):
                candidatos.append(_evento("alerta_mensagem", i, 0.08, "alerta de mensagem narrado"))
        elif w == "buzzed":
            if any(p in ("phone", "cellphone", "pocket") for p in _contexto(norms, i, 4, 2)):
                candidatos.append(_evento("alerta_mensagem", i, 0.05, "vibração de telefone narrada"))
        elif w == "down" and i and norms[i - 1] == "upside":
            janela = norms[max(0, i - 5):i - 1]
            fecha = i == n - 1 or (i + 1 < n and itens[i + 1][1][:1].isupper())
            if fecha and any(p in ("there", "was", "were") for p in janela):
                candidatos.append(_evento("tensao", i, 0.0, "revelação upside down"))
        elif w in ("knocked", "banged"):
            if not _negado(norms, i):
                candidatos.append(_evento("impacto", i, 0.03, "impacto narrado"))
        elif w == "slammed":
            if not _negado(norms, i):
                candidatos.append(_evento("impacto", i, 0.03, "batida narrada"))
        elif w in ("opened", "closed"):
            if not _negado(norms, i) and any(p in ("door", "window", "gate", "louver")
                                             for p in _contexto(norms, i, 2, 2)):
                candidatos.append(_evento("porta", i, 0.03, "abertura/fechamento narrado"))
        elif w in ("walked", "stepped", "stomped"):
            if any(p in ("roof", "floor", "steps", "stairs", "porch", "boards")
                   for p in _contexto(norms, i, 3, 3)):
                candidatos.append(_evento("passos", i, 0.02, "passos em superfície narrados"))

    candidatos.sort(key=lambda e: e.tempo_s)
    eventos: list[Evento] = []
    ultimo_por_tipo: dict[str, float] = {}
    for evento in candidatos:
        if duracao_total is not None and evento.tempo_s >= duracao_total:
            continue
        gap = GAP_MINIMO_S.get(evento.tipo, GAP_PADRAO_S)
        if evento.tipo in ultimo_por_tipo and evento.tempo_s - ultimo_por_tipo[evento.tipo] < gap:
            continue
        if evento.tipo != "tick":
            recentes = [e for e in eventos if e.tipo != "tick"
                        and evento.tempo_s - e.tempo_s < 2.0]
            if len(recentes) >= MAX_NAO_TICK_EM_2S:
                continue
            if any(e.tipo == "tensao" and evento.tipo != "tick"
                   and abs(evento.tempo_s - e.tempo_s) < 1.0 for e in eventos):
                continue
        eventos.append(evento)
        ultimo_por_tipo[evento.tipo] = evento.tempo_s
        if len(eventos) >= MAX_EVENTOS:
            break
    return eventos


# Aliases estáveis para chamadores antigos/conteúdo futuro.
planejar_eventos = planejar
eventos_de_palavras = planejar


# ---------------------------------------------------------------- síntese

def _semente(tipo: str, variante: int) -> int:
    return (sum((k + 1) * ord(c) for k, c in enumerate(tipo)) * 1000 + variante) % (2 ** 31)


def _hp(ruido: list[float]) -> list[float]:
    return [ruido[0]] + [ruido[i] - ruido[i - 1] for i in range(1, len(ruido))]


def _lp(ruido: list[float], janela: int = 5) -> list[float]:
    saida = [0.0] * len(ruido)
    soma = 0.0
    for i, valor in enumerate(ruido):
        soma += valor
        if i >= janela:
            soma -= ruido[i - janela]
        saida[i] = soma / min(i + 1, janela)
    return saida


def _normalizar(amostras: list[float], pico: float = PICO_SINTETIZADO,
                fade_s: float = 0.003, sr: int = SR_PADRAO) -> list[float]:
    maior = max((abs(a) for a in amostras), default=0.0)
    if maior > 0:
        fator = pico / maior
        amostras = [a * fator for a in amostras]
    fade = max(1, int(round(fade_s * sr)))
    fade = min(fade, max(1, len(amostras) // 4))
    for i in range(fade):
        ganho = i / fade
        amostras[i] *= ganho
        amostras[-1 - i] *= ganho
    return amostras


def _glissal(ini_hz: float, fim_hz: float, t: float, dur: float) -> float:
    if dur <= 0:
        return ini_hz
    return ini_hz + (fim_hz - ini_hz) * (t / dur)


def sintetizar(tipo: str, sr: int = SR_PADRAO, variante: int = 0) -> list[float]:
    """Amostras mono de um foley, determinísticas por (tipo, variante)."""
    if tipo not in TIPOS:
        raise ValueError(f"sonoplastia: tipo desconhecido {tipo!r}")
    duracao, _vol, _pan = TIPOS[tipo]
    total = max(1, int(round(duracao * sr)))
    rng = random.Random(_semente(tipo, variante))
    ruido = [rng.gauss(0.0, 1.0) for _ in range(total)]
    amostras = [0.0] * total

    def _tonal(inicio: float, fim: float, ganho: float, tau: float) -> None:
        fase = 0.0
        for i in range(total):
            t = i / sr
            freq = _glissal(inicio, fim, t, duracao)
            fase += 2 * math.pi * freq / sr
            amostras[i] += ganho * math.sin(fase) * math.exp(-t / tau)

    if tipo == "tick":
        hp = _hp(ruido)
        for i in range(total):
            t = i / sr
            amostras[i] = hp[i] * math.exp(-t / 0.018) + 0.30 * math.sin(2 * math.pi * 1900 * t) * math.exp(-t / 0.014)
        return _normalizar(amostras, sr=sr, fade_s=0.001)
    if tipo == "impacto_pouso":
        _tonal(95, 42, 0.9, 0.16)
        lp = _lp(ruido, 9)
        for i in range(total):
            t = i / sr
            amostras[i] += 0.45 * lp[i] * math.exp(-t / 0.05)
        return _normalizar(amostras, sr=sr)
    if tipo in ("chicote", "estalo"):
        hp = _hp(ruido)
        tau = 0.025 if tipo == "chicote" else 0.018
        for i in range(total):
            t = i / sr
            chirp = math.sin(2 * math.pi * _glissal(3200, 600, t, 0.12) * t)
            amostras[i] = hp[i] * math.exp(-t / tau) + 0.35 * chirp * math.exp(-t / 0.07)
            if t > 0.12:
                amostras[i] += 0.10 * hp[i] * math.exp(-(t - 0.12) / 0.08)
        return _normalizar(amostras, sr=sr, fade_s=0.001)
    if tipo == "sal":
        hp = _hp(ruido)
        for i in range(total):
            t = i / sr
            env = (1 - math.exp(-t / 0.06)) * math.exp(-t / 0.20)
            granulo = 0.6 + 0.4 * math.sin(2 * math.pi * 45 * t + rng.random())
            amostras[i] = hp[i] * env * granulo
        return _normalizar(amostras, sr=sr)
    if tipo == "grito_criatura":
        fase = 0.0
        for i in range(total):
            t = i / sr
            freq = _glissal(1500, 950, t, duracao) + 70 * math.sin(2 * math.pi * 28 * t)
            fase += 2 * math.pi * freq / sr
            env = (1 - math.exp(-t / 0.07)) * math.exp(-max(0.0, t - 0.25) / 0.30)
            amostras[i] = env * (math.sin(fase) + 0.5 * math.sin(2 * fase) + 0.22 * math.sin(3 * fase))
        return _normalizar(_lp(amostras, 5), sr=sr)
    if tipo == "fuga":
        hp = _hp(ruido)
        lp = _lp(ruido, 7)
        for golpe, t0 in enumerate((0.0, 0.14, 0.27, 0.43, 0.58, 0.76, 0.95)):
            ganho = 0.95 - golpe * 0.11
            base = int(round(t0 * sr))
            for i in range(base, min(total, base + int(0.09 * sr))):
                t = (i - base) / sr
                amostras[i] += ganho * (0.7 * hp[i] * math.exp(-t / 0.02)
                                        + 0.5 * lp[i] * math.exp(-t / 0.03))
        return _normalizar(amostras, sr=sr, fade_s=0.001)
    if tipo == "alerta_mensagem":
        for t0, freq in ((0.0, 1568.0), (0.12, 2093.0)):
            base = int(round(t0 * sr))
            for i in range(base, total):
                t = (i - base) / sr
                amostras[i] += 0.7 * math.sin(2 * math.pi * freq * t) * math.exp(-t / 0.09)
        return _normalizar(amostras, sr=sr)
    if tipo == "tensao":
        for freq, ganho in ((55.0, 0.8), (82.41, 0.45), (110.0, 0.25)):
            _tonal(freq, freq, ganho, 0.55)
        for i in range(total):
            t = i / sr
            amostras[i] *= (1 - math.exp(-t / 0.18)) * (0.85 + 0.15 * math.sin(2 * math.pi * 6 * t))
        return _normalizar(amostras, sr=sr)
    if tipo == "impacto":
        _tonal(170, 85, 0.85, 0.07)
        hp = _hp(ruido)
        for i in range(total):
            t = i / sr
            amostras[i] += 0.35 * hp[i] * math.exp(-t / 0.015)
        return _normalizar(amostras, sr=sr, fade_s=0.001)
    if tipo == "porta":
        fase = 0.0
        for i in range(total):
            t = i / sr
            freq = _glissal(260, 170, t, duracao) * (1 + 0.08 * math.sin(2 * math.pi * 9 * t))
            fase += 2 * math.pi * freq / sr
            env = (1 - math.exp(-t / 0.05)) * math.exp(-t / 0.22)
            amostras[i] = env * (math.sin(fase) + 0.4 * math.sin(2 * fase))
        return _normalizar(amostras, sr=sr)
    if tipo == "passos":
        for golpe, t0 in enumerate((0.0, 0.28, 0.55)):
            base = int(round(t0 * sr))
            fase = 0.0
            for i in range(base, min(total, base + int(0.16 * sr))):
                t = (i - base) / sr
                fase += 2 * math.pi * _glissal(120, 70, t, 0.16) / sr
                amostras[i] += (0.85 - golpe * 0.2) * math.sin(fase) * math.exp(-t / 0.05)
        return _normalizar(amostras, sr=sr)
    return _normalizar(amostras, sr=sr)  # pragma: no cover


def misturar_eventos(eventos: list[Evento], duracao_s: float,
                     sr: int = SR_PADRAO) -> list[tuple[float, float]]:
    """Premix estéreo dos eventos: ganho/pan de cada um, pico limitado."""
    total = max(1, int(round(duracao_s * sr)))
    esquerda = [0.0] * total
    direita = [0.0] * total
    variantes: dict[str, int] = {}
    for evento in eventos:
        if evento.tipo not in TIPOS:
            continue
        variante = variantes.get(evento.tipo, 0)
        variantes[evento.tipo] = variante + 1
        amostras = sintetizar(evento.tipo, sr=sr, variante=variante)
        ganho = 10 ** (evento.volume_db / 20.0)
        pan = max(-1.0, min(1.0, evento.pan or 0.0))
        ganho_e = ganho * (1.0 if pan <= 0 else 1.0 - 0.6 * pan)
        ganho_d = ganho * (1.0 if pan >= 0 else 1.0 + 0.6 * pan)
        base = int(round(max(0.0, evento.tempo_s) * sr))
        for i, amostra in enumerate(amostras):
            pos = base + i
            if pos >= total:
                break
            esquerda[pos] += amostra * ganho_e
            direita[pos] += amostra * ganho_d
    pico = max((abs(a) for a in esquerda + direita), default=0.0)
    if pico > PICO_PREMIX:
        fator = PICO_PREMIX / pico
        esquerda = [a * fator for a in esquerda]
        direita = [a * fator for a in direita]
    return list(zip(esquerda, direita, strict=True))


def escrever_mix(eventos: list[Evento], caminho: str | Path, duracao_s: float,
                 sr: int = SR_PADRAO) -> str:
    """Grava o premix de foley como WAV PCM16 estéreo (um único `-i`)."""
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    estereo = misturar_eventos(eventos, duracao_s, sr=sr)
    quadro = struct.Struct("<hh")
    dados = bytearray()
    for esq, dir_ in estereo:
        dados += quadro.pack(
            max(-32767, min(32767, int(round(esq * 32767)))),
            max(-32767, min(32767, int(round(dir_ * 32767)))),
        )
    with wave.open(str(destino), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(bytes(dados))
    return str(destino)


def pico_de(amostras_estereo: list[tuple[float, float]]) -> float:
    return max((abs(v) for par in amostras_estereo for v in par), default=0.0)


__all__ = [
    "Evento", "TIPOS", "SR_PADRAO", "normalizar_palavra", "ler_palavras_ass",
    "planejar", "planejar_eventos", "eventos_de_palavras", "sintetizar",
    "misturar_eventos", "escrever_mix", "pico_de",
]
