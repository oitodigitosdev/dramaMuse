"""Legendas TikTok: SRT por frases + ASS karaoke palavra-por-palavra."""
from __future__ import annotations

PALAVRAS_POR_LINHA = 4
LINHAS_POR_EVENTO = 2
PALAVRAS_POR_FRASE = PALAVRAS_POR_LINHA * LINHAS_POR_EVENTO  # 8 -> nunca 3 linhas
MARGIN_V = 160  # legenda baixa, no terco inferior, sem encostar na borda
DURACAO_MINIMA = 0.2  # segundos; evita evento com fim <= inicio apos normalizar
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
    return normalizar_tempos(frases)


_TAMANHOS_BONS = (8, 7, 6, 4, 3, 2)  # blocos de 1 ou 5 quebram em linha orfa (4+1)


def _fatiar(pals: list[dict]) -> list[list[dict]]:
    """Parte as palavras em blocos de ate 8 sem linha orfa de 1 palavra.

    Programacao dinamica: cada bloco tem 2,3,4,6,7 ou 8 palavras
    (linhas de 4+4, 4+3, 3+3 ou linha unica) e o corte prefere
    terminar apos pontuacao.
    """
    import functools

    n = len(pals)
    if n <= 1:
        return [pals] if pals else []

    def pont(i: int) -> bool:
        return pals[i]["word"].endswith((",", ".", ":", ";", "?", "!", "...", "…"))

    @functools.lru_cache(maxsize=None)
    def melhor(i: int) -> tuple:
        top = None
        for t in _TAMANHOS_BONS:
            j = i + t
            if j > n:
                continue
            resto = n - j
            if resto == 1 or resto == 5:
                continue
            bonus = 10 if (j < n and pont(j - 1)) else 0
            s, cortes = melhor(j)
            cand = (t + bonus + s, (j,) + cortes)
            if top is None or cand[0] > top[0]:
                top = cand
        if top is None:
            return (n - i, (n,))
        return top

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
    return normalizar_tempos(frases)


def linhas(palavras: list[dict]) -> list[list[dict]]:
    """Quebra as palavras do evento em linhas curtas que cabem em 1080px."""
    return [palavras[i:i + PALAVRAS_POR_LINHA]
            for i in range(0, len(palavras), PALAVRAS_POR_LINHA)]


def _ts(seg: float) -> str:
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}".replace(".", ",")


def escrever_srt(frases: list[dict], destino: str) -> str:
    with open(destino, "w", encoding="utf-8") as f:
        for i, fr in enumerate(frases, 1):
            texto = "\n".join(" ".join(p["word"] for p in lin) for lin in linhas(fr["palavras"]))
            f.write(f"{i}\n{_ts(fr['inicio'])} --> {_ts(fr['fim'])}\n{texto}\n\n")
    return destino


def _texto_ass(texto: str) -> str:
    """Texto literal no ASS: sem chaves (override) nem barra invertida."""
    return " ".join(texto.replace("{", "(").replace("}", ")").replace("\\", "/").split())


def escrever_ass(frases: list[dict], destino: str,
                 gancho: tuple[str, float] | None = None) -> str:
    """Karaoke por frase. `gancho=(texto, fim_s)` acrescenta o estilo "Gancho" e um
    evento de 0 s ate `fim_s` (fim da cena 1) no topo; sem ele, o ASS de antes."""
    # NOTA libass: timestamps ASS tem precisao de centesimos (10ms);
    # 3 decimais (ex. ...4.515) sao TRUNCADOS p/ ...4.51, e eventos
    # colados (fim==inicio) viram sobreposicao de 1 frame com 2
    # legendas na tela. Por isso: fim arredondado p/ BAIXO e inicio
    # p/ CIMA no centesimo — cada evento ocupa sua faixa exclusiva.
    cab = ("[Script Info]\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, "
           "PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
           "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
           "Style: TikTok,Arial,56,&H0000FFFF,&H00FFFFFF,&H80000000,&H80000000,"
           f"-1,0,1,2,1,2,60,60,{MARGIN_V}\n")
    if gancho:
        cab += ("Style: Gancho,Arial,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,"
                "-1,0,1,6,2,8,%d,%d,%d\n" % (GANCHO_FONTE, GANCHO_MARGIN_LR,
                                              GANCHO_MARGIN_LR, GANCHO_MARGIN_V))
    cab += "[Events]\nFormat: Layer, Start, End, Style, Text\n"
    def karaoke(lin: list[dict]) -> str:
        return "".join(
            r"{\kf%d}%s " % (max(1, int((p["end_ms"] - p["start_ms"]) / 10)), p["word"])
            for p in lin).strip()

    with open(destino, "w", encoding="utf-8") as f:
        f.write(cab)
        if gancho:
            texto_g, fim_g = gancho
            fim_txt = _ts_ass(max(float(fim_g), DURACAO_MINIMA), para_cima=False)
            f.write(f"Dialogue: 1,0:00:00.00,{fim_txt},Gancho,{_texto_ass(texto_g)}\n")
        for fr in frases:
            ini = _ts_ass(fr["inicio"], para_cima=True)
            fim = _ts_ass(fr["fim"], para_cima=False)
            texto = r"\N".join(karaoke(lin) for lin in linhas(fr["palavras"]))
            f.write(f"Dialogue: 0,{ini},{fim},TikTok,{texto}\n")
    return destino


def _ts_ass(seg: float, para_cima: bool) -> str:
    from math import ceil, floor
    cs = (ceil(seg * 100) if para_cima else floor(seg * 100)) / 100.0
    h, r = divmod(cs, 3600)
    m, s = divmod(r, 60)
    return f"{int(h):01d}:{int(m):02d}:{s:05.2f}"
