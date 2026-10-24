"""Legendas TikTok: SRT por frases + ASS karaoke palavra-por-palavra."""
from __future__ import annotations

import functools
import re

PALAVRAS_POR_LINHA = 4
LINHAS_POR_EVENTO = 2
PALAVRAS_POR_FRASE = PALAVRAS_POR_LINHA * LINHAS_POR_EVENTO  # 8 -> nunca 3 linhas
FONTE_LEGENDA = ("DejaVu Sans Mono", "DejaVuSansMono-Bold.ttf", 84)
LARGURA_TEXTO = 1080 - 2 * 60 - 8
# 420 px acima da base de 1920 poe a legenda em ~0.68..0.78 da altura, dentro
# da zona segura do celular e acima da barra do YouTube Shorts/TikTok, que com
# MARGIN_V 160 cobria a linha de baixo.
MARGIN_V = 420
DURACAO_MINIMA = 0.2  # segundos; evita evento com fim <= inicio apos normalizar
# Fronteira que o espectador le como fim de ideia. Deixar isso dentro de um
# evento emenda duas ideias; o planejador prefere cortar.
PONTUACAO_FORTE = tuple(".,!?:;—")
PAUSA_FORTE_MS = 220
_CUSTO_QUEBRA = 50.0
# ASS usa BGR (AABBGGRR): &H003333FF& = R 255, G 51, B 51 (carmim) da 3a cor.
COR_ENFASE_ASS = "&H003333FF&"
COR_KARAOKE_ASS = "&H0000FFFF&"  # amarelo cantado (PrimaryColour) para voltar
# Entrada elastica da 1a palavra: 108% que volta a 100% em 80 ms; o OCR mede o
# meio do evento, quando a escala ja e 100%, e nao ve glifo deformado.
TAG_POP_SCALE = r"\fscx108\fscy108\t(0,80,\fscx100\fscy100)"
# Tokens de impacto que merecem a terceira cor (numeros entram por regexp).
_PALAVRAS_ENFASE = frozenset({
    "never", "dead", "blood", "grave", "whistle", "scream", "nobody",
    "nothing", "empty", "wrong", "behind", "voice", "door", "midnight",
    "three", "seven", "name", "promised", "stopped", "breathing",
})
# Texto do gancho (frame 0 ate o fim da cena 1): topo/centro, grande, fora da UI do
# TikTok/Shorts. Alignment 8 = topo centro; MarginV 260 de 1920 = linha de cima a
# ~13,5% da altura (abaixo da barra de busca/abas); margens laterais de 100 px.
GANCHO_FONTE = 84
GANCHO_MARGIN_V = 260
GANCHO_MARGIN_LR = 100


def normalizar_tempos(frases: list[dict]) -> list[dict]:
    """Garante eventos ordenados, sem sobreposicao e com duracao minima.

    Duas legendas visiveis ao mesmo tempo parecem 4 linhas e quebram o
    karaoke; por isso cada inicio e colado no fim do evento anterior e
    eventos degenerados ganham duracao minima. As marcas de palavra nao
    sao alteradas (o karaoke usa duracoes relativas).
    """
    ordenadas = sorted(frases, key=lambda f: (f["inicio"], f["fim"]))
    prev_fim: float | None = None
    for fr in ordenadas:
        ini, fim = fr["inicio"], fr["fim"]
        if prev_fim is not None and ini < prev_fim:
            ini = prev_fim
        if fim <= ini:
            fim = ini + DURACAO_MINIMA
        fr["inicio"], fr["fim"] = ini, fim
        prev_fim = fim
    return ordenadas


def agrupar_frases(marcas: list[dict]) -> list[dict]:
    """Fallback: fatias quando nao ha marcas de frase."""
    frases = []
    for bloco in _fatiar(marcas):
        frases.append({"inicio": bloco[0]["start_ms"] / 1000.0,
                       "fim": bloco[-1]["end_ms"] / 1000.0, "palavras": bloco})
    return normalizar_tempos(_planejar(frases))


def _custo_bloco(pals: list[dict], i: int, j: int) -> float:
    """Custo de manter as palavras i..j-1 no mesmo evento.

    Cada fronteira interna que o espectador leria como fim de ideia -- palavra
    com pontuacao forte ou pausa maior que PAUSA_FORTE_MS -- custa caro, entao
    o planejador prefere cortar ali em vez de emendar as duas ideias.
    """
    custo = 0.0
    for k in range(i, j - 1):
        palavra = str(pals[k]["word"]).rstrip("\"'’)")
        pausa = pals[k + 1]["start_ms"] - pals[k]["end_ms"]
        if palavra.endswith(PONTUACAO_FORTE) or pausa > PAUSA_FORTE_MS:
            custo += _CUSTO_QUEBRA
    return custo


def _penalidade_tamanho(tamanho: int) -> float:
    """Custo fixo de um bloco; 1 palavra isola a linha e 5 quebra em 4+1."""
    return {1: 40.0, 5: 20.0}.get(tamanho, 1.0)


def _fatiar(pals: list[dict]) -> list[list[dict]]:
    """Parte as palavras em blocos de ate 8 sem linha orfa de 1 palavra.

    Programacao dinamica sobre blocos de 1..8 palavras: cada bloco paga
    _penalidade_tamanho e o corte que deixa pontuacao forte ou pausa longa
    entre dois eventos saiu de _custo_bloco, entao emendar as ideias custa
    mais que separa-las.
    """
    n = len(pals)
    if n <= 1:
        return [pals] if pals else []

    @functools.lru_cache(maxsize=None)
    def melhor(i: int) -> tuple[float, tuple[int, ...]]:
        if i == n:
            return (0.0, ())
        topo: tuple[float, tuple[int, ...]] | None = None
        for t in range(min(PALAVRAS_POR_FRASE, n - i), 0, -1):
            j = i + t
            resto, cortes = melhor(j)
            cand = (_penalidade_tamanho(t) + _custo_bloco(pals, i, j) + resto,
                    (j,) + cortes)
            if topo is None or cand[0] < topo[0]:
                topo = cand
        assert topo is not None
        return topo

    _, cortes = melhor(0)
    blocos, ini = [], 0
    for j in cortes:
        if j > ini:
            blocos.append(pals[ini:j])
        ini = j
    if ini < n:
        blocos.append(pals[ini:n])
    return [b for b in blocos if b]


def eventos_de_frases(sentencas: list[dict]) -> list[dict]:
    """Um evento por respiro (frase); frases longas fatiadas em blocos de
    ate 8 palavras, sem cortar palavra e sem linha orfa."""
    frases = []
    for s in sentencas:
        for bloco in _fatiar(s["palavras"]):
            frases.append({"inicio": bloco[0]["start_ms"] / 1000.0,
                           "fim": bloco[-1]["end_ms"] / 1000.0, "palavras": bloco})
    return normalizar_tempos(_planejar(frases))


def _fonte():
    from PIL import ImageFont

    try:
        return ImageFont.truetype(FONTE_LEGENDA[1], FONTE_LEGENDA[2])
    except OSError as erro:
        raise ValueError(f"Fonte {FONTE_LEGENDA[1]} indisponivel para medir legenda") from erro


def _quebras(palavras: list[dict], fonte) -> list[list[dict]] | None:
    def cabe(linha):
        texto = " ".join(p["word"] for p in linha)
        esquerda, _, direita, _ = fonte.getbbox(texto)
        return max(direita, fonte.getlength(texto)) - min(0, esquerda) <= LARGURA_TEXTO

    n = len(palavras)
    if n <= PALAVRAS_POR_LINHA and cabe(palavras):
        return [palavras]
    cortes = [i for i in range(1, n)
              if i <= PALAVRAS_POR_LINHA and n - i <= PALAVRAS_POR_LINHA
              and cabe(palavras[:i]) and cabe(palavras[i:])]
    if not cortes:
        return None
    corte = min(cortes, key=lambda i: (abs(n - 2 * i), -i))
    return [palavras[:corte], palavras[corte:]]


def _planejar(frases: list[dict]) -> list[dict]:
    fonte = _fonte()
    eventos = []
    for frase in frases:
        if "linhas" in frase:
            armazenadas = frase["linhas"]
            if (not 1 <= len(armazenadas) <= LINHAS_POR_EVENTO
                    or any(not linha or _quebras(linha, fonte) != [linha]
                           for linha in armazenadas)
                    or [p for linha in armazenadas for p in linha] != frase["palavras"]):
                raise ValueError("Plano de linhas inconsistente com palavras ou largura da legenda")
            eventos.append(frase)
            continue
        palavras = frase["palavras"]
        inicio = 0
        while inicio < len(palavras):
            fim = min(inicio + PALAVRAS_POR_FRASE, len(palavras))
            while fim > inicio:
                bloco = palavras[inicio:fim]
                quebra = _quebras(bloco, fonte)
                if quebra is not None:
                    if len(palavras) - fim == 1 and fim - inicio > 2:
                        anterior = _quebras(palavras[inicio:fim - 1], fonte)
                        if anterior is not None:
                            fim -= 1
                            bloco, quebra = palavras[inicio:fim], anterior
                    break
                fim -= 1
            else:
                raise ValueError(f"Palavra excede largura da legenda: {palavras[inicio]['word']!r}")
            evento = dict(frase, palavras=bloco, linhas=quebra)
            if inicio or fim < len(palavras):
                evento["inicio"] = bloco[0]["start_ms"] / 1000.0
                evento["fim"] = bloco[-1]["end_ms"] / 1000.0
                from math import ceil, floor
                if ceil(evento["inicio"] * 100) >= floor(evento["fim"] * 100):
                    raise ValueError("Evento dividido sem intervalo representavel em ASS")
            eventos.append(evento)
            inicio = fim
    return eventos


def linhas(palavras: list[dict]) -> list[list[dict]]:
    """Linhas medidas da legenda, sem alterar palavras ou suas marcas."""
    if not palavras:
        return []
    quebra = _quebras(palavras, _fonte())
    if quebra is None:
        raise ValueError("Evento excede largura de duas linhas da legenda")
    return quebra


def _ts(seg: float) -> str:
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}".replace(".", ",")


def escrever_srt(frases: list[dict], destino: str) -> str:
    frases = _planejar(frases)
    with open(destino, "w", encoding="utf-8") as f:
        for i, fr in enumerate(frases, 1):
            texto = "\n".join(" ".join(p["word"] for p in lin) for lin in fr["linhas"])
            f.write(f"{i}\n{_ts(fr['inicio'])} --> {_ts(fr['fim'])}\n{texto}\n\n")
    return destino


def _texto_ass(texto: str) -> str:
    """Texto literal no ASS: sem chaves (override) nem barra invertida."""
    return " ".join(texto.replace("{", "(").replace("}", ")").replace("\\", "/").split())


def eh_palavra_enfase(palavra: str) -> bool:
    """Token de impacto que merece a 3a cor: numero, hora ou palavra de tensao."""
    token = str(palavra).strip("\"'’“”").rstrip(".,!?:;—")
    if re.search(r"\d", token):
        return True
    return token.casefold() in _PALAVRAS_ENFASE


def _ass_evento(f: dict) -> str:
    """Linha Dialogue de um evento: karaoke, pop-in e no maximo uma enfase.

    A primeira palavra entra com TAG_POP_SCALE; a palavra de impacto troca o
    amarelo do karaoke pelo carmim COR_ENFASE_ASS e a palavra seguinte devolve
    o amarelo (inclusive quando a enfase fecha a primeira linha).
    """
    palavras = [p for linha in f["linhas"] for p in linha]
    enfase = next((i for i, p in enumerate(palavras) if eh_palavra_enfase(p["word"])), None)
    linhas, i = [], 0
    for linha in f["linhas"]:
        partes = []
        for p in linha:
            marcas = [r"\kf%d" % max(1, int((p["end_ms"] - p["start_ms"]) / 10))]
            if i == 0:
                marcas.append(TAG_POP_SCALE)
            if i == enfase:
                marcas.append("\\1c" + COR_ENFASE_ASS)
            elif enfase is not None and i == enfase + 1:
                marcas.append("\\1c" + COR_KARAOKE_ASS)
            partes.append("{" + "".join(marcas) + "}" + p["word"])
            i += 1
        linhas.append(" ".join(partes))
    ini = _ts_ass(f["inicio"], para_cima=True)
    fim = _ts_ass(f["fim"], para_cima=False)
    return f"Dialogue: 0,{ini},{fim},TikTok,{{\\q2}}" + r"\N".join(linhas)


def escrever_ass(frases: list[dict], destino: str,
                 gancho: tuple[str, float] | None = None) -> str:
    """Karaoke por frase. `gancho=(texto, fim_s)` acrescenta o estilo "Gancho" e um
    evento de 0 s ate `fim_s` (fim da cena 1) no topo; sem ele, o ASS de antes."""
    # NOTA libass: timestamps ASS tem precisao de centesimos (10ms);
    # 3 decimais (ex. ...4.515) sao TRUNCADOS p/ ...4.51, e eventos
    # colados (fim==inicio) viram sobreposicao de 1 frame com 2
    # legendas na tela. Por isso: fim arredondado p/ BAIXO e inicio
    # p/ CIMA no centesimo — cada evento ocupa sua faixa exclusiva.
    frases = _planejar(frases)
    cab = ("[Script Info]\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, "
           "PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
           "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
           f"Style: TikTok,{FONTE_LEGENDA[0]},{FONTE_LEGENDA[2]},&H0000FFFF,&H00FFFFFF,&H80000000,&H80000000,"
           f"-1,0,1,2,1,2,60,60,{MARGIN_V}\n")
    if gancho:
        cab += ("Style: Gancho,Arial,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,"
                "-1,0,1,6,2,8,%d,%d,%d\n" % (GANCHO_FONTE, GANCHO_MARGIN_LR,
                                              GANCHO_MARGIN_LR, GANCHO_MARGIN_V))
    cab += "[Events]\nFormat: Layer, Start, End, Style, Text\n"

    with open(destino, "w", encoding="utf-8") as f:
        f.write(cab)
        if gancho:
            texto_g, fim_g = gancho
            fim_txt = _ts_ass(max(float(fim_g), DURACAO_MINIMA), para_cima=False)
            f.write(f"Dialogue: 1,0:00:00.00,{fim_txt},Gancho,{_texto_ass(texto_g)}\n")
        for fr in frases:
            f.write(_ass_evento(fr) + "\n")
    return destino


def _ts_ass(seg: float, para_cima: bool) -> str:
    from math import ceil, floor
    cs = (ceil(seg * 100) if para_cima else floor(seg * 100)) / 100.0
    h, r = divmod(cs, 3600)
    m, s = divmod(r, 60)
    return f"{int(h):01d}:{int(m):02d}:{s:05.2f}"
