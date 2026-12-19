"""Desenho de som E6: pronuncia, ritmo de fala, mono, clareza e corte de trilha.

Modulo limpo e offline (stdlib + `wave`): nenhum hardcode de enredo entra
aqui. Os glossarios sao extensoes por idioma, com `mapa_extra` do chamador
sobrescrevendo o padrao; a analise acustica le WAV PCM (o formato que o
render e os testes sinteticos produzem) e mede nivel em mono por RMS.
"""
from __future__ import annotations

import math
import re
import struct
import unicodedata
import wave
from collections.abc import Mapping
from pathlib import Path

# Glossario por idioma: chave normalizada (minuscula, sem acento) -> grafia
# fonetica que o TTS deve ler. EN usa hifens de silaba; PT usa a grafia
# canonica acentuada onde ela marca a prosodia.
PRONUNCIAS_PADRAO: dict[str, dict[str, str]] = {
    "en": {
        "aswang": "as-wahng",
        "boitata": "boy-tah-tah",
        "boto": "boh-toh",
        "cuca": "koo-kah",
        "curupira": "koo-roo-pee-rah",
        "iara": "ee-ah-rah",
        "iaras": "ee-ah-rahs",
        "mapinguari": "mah-peen-goo-ah-ree",
        "mula": "moo-lah",
        "saci": "sah-see",
    },
    "pt": {
        "aswang": "aswang",
        "boitata": "boitatá",
        "boto": "boto",
        "cuca": "cuca",
        "curupira": "curupira",
        "iara": "iara",
        "iaras": "iaras",
        "mapinguari": "mapinguari",
        "mula": "mula",
        "saci": "saci",
    },
}

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def _normalizar_termo(termo: str) -> str:
    """Minuscula sem acento, para casar `boitata` com `Boitatá` e vice-versa."""
    txt = unicodedata.normalize("NFKD", str(termo or ""))
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    return txt.strip().lower()


def _idioma_chave(idioma: str) -> str:
    bruto = str(idioma or "en").strip().lower()
    if bruto.startswith("pt") or bruto in {"portugues", "português"}:
        return "pt"
    return "en"


def _pronuncia_valida(valor: object) -> bool:
    """Grafia utilizavel: string nao-vazia (apos strip) com algum alfanumerico."""
    return (isinstance(valor, str) and bool(valor.strip())
            and any(c.isalnum() for c in valor))


def _termo_valido(termo: object) -> bool:
    """Chave utilizavel: string cuja forma normalizada tem algum alfanumerico."""
    if not isinstance(termo, str):
        return False
    chave = _normalizar_termo(termo)
    return bool(chave) and any(c.isalnum() for c in chave)


def _entradas_invalidas(
        mapa_extra: Mapping[str, str] | None) -> list[str]:
    """Erros explicitos das entradas do chamador, sem tocar no glossario padrao."""
    erros: list[str] = []
    for termo, valor in (mapa_extra or {}).items():
        if not _termo_valido(termo):
            erros.append(f"termo de pronuncia invalido: {termo!r}")
            continue
        if not _pronuncia_valida(valor):
            erros.append(
                f"pronuncia vazia/invalida para '{_normalizar_termo(termo)}'")
    return erros


def _mapa_efetivo(idioma: str,
                  mapa_extra: Mapping[str, str] | None) -> dict[str, str]:
    base = PRONUNCIAS_PADRAO.get(_idioma_chave(idioma), {})
    mapa: dict[str, str] = {}
    for termo, valor in base.items():
        if _termo_valido(termo) and _pronuncia_valida(valor):
            mapa[_normalizar_termo(termo)] = valor
    if mapa_extra:
        for termo, valor in mapa_extra.items():
            # Entrada invalida e rejeitada (nunca apaga o termo da frase):
            # vale o glossario padrao, ou o termo original se nao houver nele.
            if _termo_valido(termo) and _pronuncia_valida(valor):
                mapa[_normalizar_termo(termo)] = str(valor)
    return mapa


def _preservar_caixa(original: str, substituicao: str) -> str:
    if not original:
        return substituicao
    if original.isupper():
        return substituicao.upper()
    if original[:1].isupper():
        return substituicao[:1].upper() + substituicao[1:]
    return substituicao


def aplicar_pronuncias(texto: str, idioma: str = "en",
                       mapa_extra: Mapping[str, str] | None = None) -> str:
    """Troca os termos do glossario pela grafia fonetica, na frase inteira.

    Casa por palavra normalizada (sem acento/caixa), preservando caixa
    (minuscula/Titulo/MAIUSCULA), pontuacao e o resto da estrutura do texto.
    `mapa_extra` (termo -> grafia) sobrescreve o glossario do idioma sem
    nenhum hardcode de enredo neste modulo. Entrada invalida do extra
    (vazia, so espacos, nao-string ou sem alfanumerico) e rejeitada: vale
    a grafia padrao, e o termo nunca e apagado da frase.
    """
    mapa = _mapa_efetivo(idioma, mapa_extra)
    if not mapa or not texto:
        return texto

    def _trocar(m: re.Match[str]) -> str:
        termo = m.group(0)
        valor = mapa.get(_normalizar_termo(termo))
        if valor is None:
            return termo
        return _preservar_caixa(termo, valor)

    return _TOKEN_RE.sub(_trocar, texto)


def validar_pronuncias_frase(
        texto: str, idioma: str = "en",
        mapa_extra: Mapping[str, str] | None = None) -> dict[str, object]:
    """Confere os termos presentes na frase, isolados e no contexto.

    Para cada termo do glossario (padrao + extra) presente no texto, confere
    por regra independente do `aplicar`: a entrada do chamador tem grafia
    valida nao-vazia, a frase aplicada nao ganha espaco duplo no lugar do
    termo e a grafia esperada aparece na frase normalizada uma vez por
    ocorrencia. Entrada invalida ou termo mal aplicado sai em `erros` (e no
    `erro` do detalhe) com `ok` False. Sem termo conhecido e sem entrada
    invalida, `ok` fica True por vacuidade e `encontrados` vazio.
    """
    mapa = _mapa_efetivo(idioma, mapa_extra)
    aplicados = aplicar_pronuncias(texto, idioma, mapa_extra)
    # Regra independente do `aplicar`: entrada invalida do chamador reprova
    # sozinha, mesmo quando o termo nem aparece na frase.
    erros: list[str] = _entradas_invalidas(mapa_extra)
    invalidos = {
        _normalizar_termo(termo)
        for termo, valor in (mapa_extra or {}).items()
        if _termo_valido(termo) and not _pronuncia_valida(valor)
    }
    # Espaco duplo novo na frase aplicada denuncia termo apagado no lugar
    # (pronuncia vazia viraria "O  chegou."); o que ja vinha assim nao conta.
    espaco_duplo = ("  " in aplicados and "  " not in (texto or "")
                    and bool(_TOKEN_RE.search(texto or "")))
    if espaco_duplo:
        erros.append("frase aplicada tem espaco duplo no lugar de um termo")
    aplicados_norm = _normalizar_termo(aplicados)
    tokens_aplicados = {_normalizar_termo(tok)
                        for tok in _TOKEN_RE.findall(aplicados)}
    presentes: list[str] = []
    ocorrencias: dict[str, int] = {}
    vistos: set[str] = set()
    for m in _TOKEN_RE.finditer(texto or ""):
        chave = _normalizar_termo(m.group(0))
        if chave in mapa:
            ocorrencias[chave] = ocorrencias.get(chave, 0) + 1
            if chave not in vistos:
                vistos.add(chave)
                presentes.append(chave)
    detalhes: dict[str, dict[str, object]] = {}
    ok = not erros
    for chave in presentes:
        grafia = mapa[chave]
        grafia_ok = _pronuncia_valida(grafia)
        isolado = _preservar_caixa(chave, grafia) if grafia_ok else ""
        esperado_norm = _normalizar_termo(grafia)
        # A grafia esperada aparece efetivamente na frase normalizada, uma
        # vez por ocorrencia do termo no texto original.
        na_frase_ok = bool(
            grafia_ok and esperado_norm
            and (esperado_norm in tokens_aplicados
                 or esperado_norm in aplicados_norm)
            and aplicados_norm.count(esperado_norm) >= ocorrencias[chave])
        erro_termo: str | None = None
        if chave in invalidos or not grafia_ok:
            erro_termo = f"pronuncia vazia/invalida para '{chave}'"
        elif not na_frase_ok:
            erro_termo = f"pronuncia nao aplicada na frase para '{chave}'"
        if erro_termo is not None and erro_termo not in erros:
            erros.append(erro_termo)
        termo_ok = bool(grafia_ok and na_frase_ok and erro_termo is None)
        detalhes[chave] = {
            "termo": chave,
            "isolado": isolado,
            "grafia": grafia,
            "grafia_valida": grafia_ok,
            "na_frase_ok": termo_ok,
            "ok": termo_ok,
            "erro": erro_termo,
        }
        ok = ok and termo_ok
    return {
        "ok": ok,
        "erros": list(erros),
        "encontrados": list(presentes),
        "termos": list(presentes),
        "texto_aplicado": aplicados,
        "texto_pronuncia": aplicados,
        "detalhes": detalhes,
        "por_termo": detalhes,
        "idioma": _idioma_chave(idioma),
    }


def calcular_wpm(texto: str, duracao_s: float) -> float:
    """Palavras por minuto de `texto` em `duracao_s`; 0 sem palavra/tempo."""
    palavras = [p for p in (texto or "").split() if p.strip()]
    dur = float(duracao_s) if duracao_s is not None else 0.0
    if not palavras or not math.isfinite(dur) or dur <= 0:
        return 0.0
    return len(palavras) / (dur / 60.0)


def avaliar_ritmo_fala(
        texto: str, duracao_s: float, *, idioma: str = "en",
        wpm_max_en: float = 185.0, wpm_max_pt: float = 195.0,
        wpm_min: float = 90.0) -> dict[str, object]:
    """Classifica o ritmo: `ok`, `corrido` (acima do teto) ou `lento`.

    O teto depende do idioma (`wpm_max_pt` quando o idioma comeca com pt).
    O caso T1C (~219 WPM) estoura os dois tetos e sai como `corrido`.
    """
    chave = _idioma_chave(idioma)
    wpm_max = float(wpm_max_pt if chave == "pt" else wpm_max_en)
    wpm_min_v = float(wpm_min)
    wpm = calcular_wpm(texto, duracao_s)
    if wpm > wpm_max:
        status = "corrido"
        ok = False
        motivo = f"ritmo corrido: {wpm:.1f} WPM acima do teto de {wpm_max:.0f} WPM ({chave})"
    elif wpm < wpm_min_v:
        status = "lento"
        ok = False
        motivo = f"ritmo lento: {wpm:.1f} WPM abaixo do minimo de {wpm_min_v:.0f} WPM"
    elif wpm <= 0:
        status = "lento"
        ok = False
        motivo = "sem palavras ou duracao valida para medir o ritmo"
    else:
        status = "ok"
        ok = True
        motivo = f"ritmo dentro da faixa: {wpm:.1f} WPM"
    return {
        "ok": ok,
        "wpm": round(wpm, 3),
        "status": status,
        "motivo": motivo,
        "idioma": chave,
        "wpm_max": wpm_max,
        "wpm_min": wpm_min_v,
    }


def filtro_corte_nota(cortes_s: list[float], *, duracao_silencio_s: float = 0.35,
                      atenuacao_db: float = -36.0) -> str:
    """Filtro que silencia a trilha/nota a partir de cada corte, por um trecho.

    Devolve `asetnsamples=n=441:p=0,volume=...` (sem virgula inicial) que
    baixa o ganho para `atenuacao_db` na janela
    `[corte, corte+duracao_silencio_s)` de cada instante valido e finita,
    devolvendo 1 fora delas. Sem corte valido (ou janela nao positiva),
    devolve "" para o chamador nao tocar no grafo. Repetidos sao fundidos.
    """
    dur = float(duracao_silencio_s)
    if not math.isfinite(dur) or dur <= 0:
        return ""
    ganho = 10 ** (float(atenuacao_db) / 20.0)
    cortes: list[float] = []
    for valor in cortes_s or []:
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            continue
        t = float(valor)
        if math.isfinite(t) and t > 0:
            cortes.append(t)
    cortes = sorted(set(round(c, 3) for c in cortes))
    if not cortes:
        return ""
    termos = "+".join(
        f"gte(t,{c:.3f})*lt(t,{c + dur:.3f})" for c in cortes)
    return (f"asetnsamples=n=441:p=0,volume=volume='if({termos},"
            f"{ganho:.6f},1)':eval=frame")


def downmix_mono_wav(caminho_wav: str | Path) -> tuple[list[float], int]:
    """Le um WAV PCM e devolve `(amostras_mono, taxa)`.

    O mono e a media dos canais (pan sozinho vira metade da amplitude nos
    dois lados, indistinguivel aqui), amostras em [-1, 1]. Suporta PCM de
    8/16/24/32 bits; outro formato levanta `ValueError` do `wave`.
    """
    caminho = os_fspath(caminho_wav)
    with wave.open(caminho, "rb") as wav:
        canais = wav.getnchannels()
        largura = wav.getsampwidth()
        taxa = wav.getframerate()
        quadros = wav.getnframes()
        bruto = wav.readframes(quadros)
    if canais <= 0 or largura <= 0 or not bruto:
        return [], int(taxa)
    total_amostras = len(bruto) // largura
    valores: list[float] = []
    if largura == 1:
        valores = [(b - 128) / 128.0 for b in bruto[:total_amostras]]
    elif largura == 2:
        valores = [v / 32768.0
                   for v in struct.unpack(f"<{total_amostras}h",
                                          bruto[: total_amostras * 2])]
    elif largura == 4:
        valores = [v / 2147483648.0
                   for v in struct.unpack(f"<{total_amostras}i",
                                          bruto[: total_amostras * 4])]
    elif largura == 3:
        for i in range(total_amostras):
            v = int.from_bytes(bruto[i * 3:(i + 1) * 3], "little", signed=True)
            valores.append(v / 8388608.0)
    else:
        raise ValueError(f"largura de amostra nao suportada: {largura}")
    if canais == 1:
        return valores, int(taxa)
    mono: list[float] = []
    for i in range(0, len(valores) - canais + 1, canais):
        mono.append(sum(valores[i:i + canais]) / canais)
    return mono, int(taxa)


def os_fspath(caminho: str | Path) -> str:
    return str(caminho)


def _amostras_janela(amostras: list[float], taxa: int,
                     janela: tuple[float, float] | list[float]) -> list[float]:
    try:
        ini_s, fim_s = float(janela[0]), float(janela[1])
    except (TypeError, IndexError, ValueError):
        return []
    if not (math.isfinite(ini_s) and math.isfinite(fim_s)) or taxa <= 0:
        return []
    ini = max(0, int(round(ini_s * taxa)))
    fim = min(len(amostras), int(round(fim_s * taxa)))
    if fim <= ini:
        return []
    return amostras[ini:fim]


def _rms(amostras: list[float]) -> float:
    if not amostras:
        return 0.0
    return math.sqrt(sum(v * v for v in amostras) / len(amostras))


def _nivel_db(amostras: list[float]) -> float:
    rms = _rms(amostras)
    if rms <= 0:
        return float("-inf")
    return 20.0 * math.log10(rms)


def _zcr(amostras: list[float]) -> float:
    """Cruzamentos por zero por amostra: proxy espectral barato (brilho)."""
    if len(amostras) < 2:
        return 0.0
    cruz = sum(1 for a, b in zip(amostras, amostras[1:], strict=False)
               if (a < 0) != (b < 0))
    return cruz / (len(amostras) - 1)


def avaliar_contraste_mono(
        caminho_wav: str | Path,
        janela_perto_s: tuple[float, float],
        janela_longe_s: tuple[float, float], *,
        margem_db: float = 3.0) -> dict[str, object]:
    """Perto vs longe distinguiveis em mono, sem depender de pan.

    Ok quando a diferenca de nivel RMS em mono passa `margem_db` OU quando o
   proxy espectral (taxa de cruzamento por zero) difere muito (>= 35%): um
    so pan com mesma amplitude reprova nos dois criterios.
    """
    amostras, taxa = downmix_mono_wav(caminho_wav)
    perto = _amostras_janela(amostras, taxa, janela_perto_s)
    longe = _amostras_janela(amostras, taxa, janela_longe_s)
    nivel_perto = _nivel_db(perto)
    nivel_longe = _nivel_db(longe)
    margem = float(margem_db)
    if not perto or not longe:
        return {
            "ok": False,
            "motivo": "janela perto/longe vazia ou fora do audio",
            "nivel_perto_db": nivel_perto, "nivel_longe_db": nivel_longe,
            "perto_db": nivel_perto, "longe_db": nivel_longe,
            "diferenca_db": 0.0, "margem_db": margem,
        }
    if math.isinf(nivel_perto) or math.isinf(nivel_longe):
        diferenca = 0.0
    else:
        diferenca = abs(nivel_perto - nivel_longe)
    zcr_perto = _zcr(perto)
    zcr_longe = _zcr(longe)
    denom = max(zcr_perto, zcr_longe)
    dif_espectral = abs(zcr_perto - zcr_longe) / denom if denom > 0 else 0.0
    nivel_ok = diferenca >= margem and not (
        math.isinf(nivel_perto) or math.isinf(nivel_longe))
    espectro_ok = dif_espectral >= 0.35 and nivel_perto != float("-inf") \
        and nivel_longe != float("-inf")
    ok = bool(nivel_ok or espectro_ok)
    if ok and nivel_ok:
        motivo = (f"distinguivel em mono por nivel: diferenca de "
                  f"{diferenca:.1f} dB (margem {margem:.1f} dB)")
    elif ok:
        motivo = (f"distinguivel em mono por espectro: cruzamentos por zero "
                  f"diferem {dif_espectral:.0%}")
    else:
        motivo = (f"indistinguivel em mono: diferenca de {diferenca:.1f} dB "
                  f"e espectro de {dif_espectral:.0%} (depende de pan?)")
    assinado = (nivel_perto - nivel_longe
                if not (math.isinf(nivel_perto) or math.isinf(nivel_longe))
                else 0.0)
    return {
        "ok": ok,
        "nivel_perto_db": round(nivel_perto, 3) if not math.isinf(nivel_perto) else nivel_perto,
        "nivel_longe_db": round(nivel_longe, 3) if not math.isinf(nivel_longe) else nivel_longe,
        "perto_db": round(nivel_perto, 3) if not math.isinf(nivel_perto) else nivel_perto,
        "longe_db": round(nivel_longe, 3) if not math.isinf(nivel_longe) else nivel_longe,
        "diferenca_db": round(diferenca, 3),
        "diferenca_assinada_db": round(assinado, 3),
        "margem_db": margem,
        "zcr_perto": zcr_perto,
        "zcr_longe": zcr_longe,
        "diferenca_espectral": round(dif_espectral, 3),
        "motivo": motivo,
    }


def avaliar_clareza_volume_baixo(
        caminho_wav: str | Path,
        janelas_fala_s: list[tuple[float, float]],
        janelas_fundo_s: list[tuple[float, float]], *,
        snr_min_db: float = 6.0) -> dict[str, object]:
    """SNR fala/fundo em mono: a fala sobrevive ao fundo em volume baixo?

    Agrega o RMS de todas as janelas de fala e de fundo (mono) e exige
    `snr_min_db`. Fundo mudo com fala presente passa; trilha cobrindo a
    fala (SNR perto de 0 dB) reprova.
    """
    amostras, taxa = downmix_mono_wav(caminho_wav)
    fala: list[float] = []
    fundo: list[float] = []
    for janela in janelas_fala_s or []:
        fala.extend(_amostras_janela(amostras, taxa, janela))
    for janela in janelas_fundo_s or []:
        fundo.extend(_amostras_janela(amostras, taxa, janela))
    rms_fala = _rms(fala)
    rms_fundo = _rms(fundo)
    nivel_fala = _nivel_db(fala)
    nivel_fundo = _nivel_db(fundo)
    minimo = float(snr_min_db)
    if not fala or not fundo:
        snr = 0.0
        ok = False
        motivo = "janela de fala ou de fundo vazia"
    elif rms_fundo <= 0:
        snr = float("inf") if rms_fala > 0 else 0.0
        ok = rms_fala > 0
        motivo = ("fundo mudo com fala presente" if ok
                  else "sem fala nas janelas")
    elif rms_fala <= 0:
        snr = float("-inf")
        ok = False
        motivo = "sem fala nas janelas de fala"
    else:
        snr = 20.0 * math.log10(rms_fala / rms_fundo)
        ok = snr >= minimo
        motivo = (f"SNR de {snr:.1f} dB {'acima' if ok else 'abaixo'} do minimo "
                  f"de {minimo:.1f} dB em mono")
    return {
        "ok": bool(ok),
        "snr_db": round(snr, 3) if math.isfinite(snr) else snr,
        "nivel_fala_db": (round(nivel_fala, 3)
                           if not math.isinf(nivel_fala) else nivel_fala),
        "nivel_fundo_db": (round(nivel_fundo, 3)
                            if not math.isinf(nivel_fundo) else nivel_fundo),
        "snr_min_db": minimo,
        "motivo": motivo,
    }
