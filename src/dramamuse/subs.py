"""Legendas TikTok: SRT por frases + ASS karaoke palavra-por-palavra."""
from __future__ import annotations

import functools
import itertools
import math
import os
import re
import unicodedata

from .alinhamento import DURACAO_MINIMA_PALAVRA_MS

# Fonte display do pacote (Montserrat ExtraBold, OFL). O caminho absoluto vem de
# `__file__` para a medicao com PIL abrir o arquivo empacotado sem fc-list, e o
# `fontsdir` do filtro `ass` (subs.filtro_ass) entrega o mesmo arquivo ao libass.
FONTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fontes")
FONTE_LEGENDA_ARQUIVO = os.path.join(FONTES, "Montserrat-ExtraBold.ttf")
# 3 palavras por linha: com a Montserrat ExtraBold em 84 px, 4 palavras so
# cabem em 18 de 33 blocos de 4 do episodio real; 3 cabem em 42 de 44.
PALAVRAS_POR_LINHA = 3
LINHAS_POR_EVENTO = 2
PALAVRAS_POR_FRASE = PALAVRAS_POR_LINHA * LINHAS_POR_EVENTO  # 6 -> nunca 3 linhas
FONTE_LEGENDA = ("Montserrat ExtraBold", FONTE_LEGENDA_ARQUIVO, 84)
LARGURA_TEXTO = 1080 - 2 * 60 - 8
# 420 px acima da base de 1920 poe a legenda em ~0.68..0.78 da altura, dentro
# da zona segura do celular e acima da barra do YouTube Shorts/TikTok, que com
# MARGIN_V 160 cobria a linha de baixo.
MARGIN_V = 420
DURACAO_MINIMA = 0.2  # segundos; evita evento com fim <= inicio apos normalizar
# O ASS grava centesimos: o cue de 45 ms da "Dalva" (E21) virava 30 ms e
# nenhum frame amostrado o mostrava. Todo cue sai do mesmo plano, no grid de
# centesimos e com duracao legivel, e o SRT escreve esse plano tambem.
MINIMO_CUE_CS = 20
# Fronteira que o espectador le como fim de ideia. Deixar isso dentro de um
# evento emenda duas ideias; o planejador prefere cortar.
PONTUACAO_FORTE = tuple(".,!?:;—")
PAUSA_FORTE_MS = 220
_CUSTO_QUEBRA = 50.0
# ASS usa BGR (AABBGGRR): &H003333FF& = R 255, G 51, B 51 (carmim) da 3a cor.
COR_ENFASE_ASS = "&H003333FF&"
COR_KARAOKE_ASS = "&H0000FFFF&"  # amarelo cantado (PrimaryColour) para voltar
# Destaque da palavra inteira: `\k` troca a cor de uma vez no comeco da palavra.
# `\kf` pintava da esquerda para a direita e deixava a palavra metade amarela e
# metade branca no meio da fala, o que o espectador le como defeito.
# O pop do comeco da palavra e um contorno que pulsa em um evento proprio na
# camada de cima (layer 1). Escala no mesmo evento (`\fscx`/`\fscy`) foi medida
# no libass e muda a altura da linha: a palavra em 112% empurra as vizinhas em
# ate 11 px (ver tests/test_legenda_palavra_inteira.py). Contorno nao muda
# largura, altura nem posicao de ninguem.
BORDA_LEGENDA = 5  # Outline do estilo; o contorno preto opaco continua sendo ele
BORDA_POP = 12
POP_TOTAL_MS = 100
# Tokens de impacto que merecem a terceira cor (numeros entram por regexp).
_PALAVRAS_ENFASE = frozenset({
    "never", "dead", "blood", "grave", "whistle", "scream", "nobody",
    "nothing", "empty", "wrong", "behind", "voice", "door", "midnight",
    "three", "seven", "name", "promised", "stopped", "breathing",
})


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
    """Custo fixo de um bloco; penaliza apenas blocos que deixam linha orfa de 1 palavra."""
    if tamanho == 1:
        return 40.0
    if tamanho > PALAVRAS_POR_LINHA and tamanho // LINHAS_POR_EVENTO == 1:
        return 20.0
    return 1.0


def _fatiar(pals: list[dict]) -> list[list[dict]]:
    """Parte as palavras em blocos de ate PALAVRAS_POR_FRASE sem linha orfa de 1 palavra.

    Programacao dinamica sobre blocos de 1..PALAVRAS_POR_FRASE palavras: cada bloco
    paga _penalidade_tamanho e o corte que deixa pontuacao forte ou pausa longa
    entre dois eventos sai de _custo_bloco, entao emendar as ideias custa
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
    ate PALAVRAS_POR_FRASE palavras, sem cortar palavra e sem linha orfa."""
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


def _valor_filtro_ffmpeg(caminho: str) -> str:
    """Escapa um caminho para virar valor de opcao de filtro do ffmpeg.

    O valor vai entre aspas simples para o parser do grafo entregar espaco,
    virgula, ponto-e-virgula e colchete intactos a opcao; ':', barra invertida
    e aspa simples recebem escape para os dois niveis do parser do ffmpeg.
    """
    escapado = (
        caminho.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", r"'\\\''")
    )
    return f"'{escapado}'"


def filtro_ass(ass: str) -> str:
    """Filtro `ass` do ffmpeg entregando ao libass a fonte empacotada.

    `fontsdir` aponta para `fontes/` do pacote: a Montserrat nao precisa estar
    instalada no sistema e o libass nao cai na fonte de fallback.
    """
    return (f"ass=filename={_valor_filtro_ffmpeg(os.path.abspath(ass))}"
            f":fontsdir={_valor_filtro_ffmpeg(FONTES)}")


def _cabe_texto(texto: str, fonte) -> bool:
    if not texto:
        return True
    bbox = fonte.getbbox(texto)
    esquerda, direita = (bbox[0], bbox[2]) if bbox else (0, 0)
    return max(direita, fonte.getlength(texto)) - min(0, esquerda) <= LARGURA_TEXTO


def _partes_hifen(texto: str) -> list[str]:
    """Divide nos hifens mantendo cada hifen (e a marca combinante que o segue)
    no fim do seu pedaco."""
    partes: list[str] = []
    atual = ""
    for grafema in _grafemas(texto):
        atual += grafema
        if grafema.startswith("-"):
            partes.append(atual)
            atual = ""
    if atual:
        partes.append(atual)
    return partes


def _grafemas(texto: str) -> list[str]:
    """Agrupa cada caractere base com suas marcas combinantes."""
    grupos: list[str] = []
    for ch in texto:
        if grupos and unicodedata.combining(ch):
            grupos[-1] += ch
        else:
            grupos.append(ch)
    return grupos


def _so_pontuacao(texto: str) -> bool:
    return bool(texto) and all(unicodedata.category(ch).startswith("P") for ch in texto)


def _intervalo_ass_representavel(inicio_ms: int, fim_ms: int) -> bool:
    return math.ceil((inicio_ms / 1000.0) * 100) < math.floor((fim_ms / 1000.0) * 100)


def _partes_caracteres(texto: str, fonte) -> list[str]:
    """Divide por grafemas em pedacos que cabem em LARGURA_TEXTO."""
    pedacos: list[str] = []
    atual = ""
    for grafema in _grafemas(texto):
        candidato = atual + grafema
        if atual and not _cabe_texto(candidato, fonte):
            pedacos.append(atual)
            atual = grafema
        else:
            atual = candidato
    if atual:
        pedacos.append(atual)
    return pedacos


def _evitar_pedaco_so_pontuacao(pedacos: list[str], fonte) -> list[str]:
    """Gruda pontuacao isolada no pedaco anterior ou puxa grafemas para nao ficar sozinha."""
    saida = list(pedacos)
    for i in range(len(saida) - 1, 0, -1):
        if not _so_pontuacao(saida[i]):
            continue
        if _cabe_texto(saida[i - 1] + saida[i], fonte):
            saida[i - 1] += saida.pop(i)
            continue
        prev_g = _grafemas(saida[i - 1])
        atual = saida[i]
        while len(prev_g) > 1 and _so_pontuacao(atual):
            candidato = prev_g[-1] + atual
            if not _cabe_texto(candidato, fonte):
                break
            prev_g.pop()
            atual = candidato
        saida[i - 1] = "".join(prev_g)
        saida[i] = atual
    return saida


def _quebrar_texto(texto: str, fonte) -> list[str]:
    """Quebra um token maior que LARGURA_TEXTO: primeiro nos hifens, depois por caracteres."""
    if _cabe_texto(texto, fonte):
        return [texto]
    unidades: list[str] = []
    for parte in _partes_hifen(texto):
        if _cabe_texto(parte, fonte):
            unidades.append(parte)
        else:
            unidades.extend(_partes_caracteres(parte, fonte))
    pedacos: list[str] = []
    atual = ""
    for unidade in unidades:
        candidato = atual + unidade
        if atual and not _cabe_texto(candidato, fonte):
            pedacos.append(atual)
            atual = unidade
        else:
            atual = candidato
    if atual:
        pedacos.append(atual)
    return _evitar_pedaco_so_pontuacao(pedacos, fonte)


def _ajustar_cortes_ass(inicio: int, fim: int, n: int) -> list[tuple[int, int]] | None:
    if n <= 1:
        return [(inicio, fim)]
    cortes: list[int] = [inicio]
    atual = inicio
    for _ in range(n - 1):
        c = math.ceil((atual / 1000.0) * 100)
        prox = (c + 1) * 10
        while prox < fim and not _intervalo_ass_representavel(atual, prox):
            prox += 1
        if prox >= fim:
            return None
        cortes.append(prox)
        atual = prox
    if not _intervalo_ass_representavel(atual, fim):
        return None
    cortes.append(fim)
    return list(itertools.pairwise(cortes))


def _repartir_tempos(pedacos: list[str], inicio: int, fim: int) -> list[tuple[int, int]]:
    """Reparte [inicio, fim] com piso minimo e intervalos representaveis em ASS."""
    n = len(pedacos)
    if n == 1:
        return [(inicio, fim)]
    dur = max(0, fim - inicio)
    total = sum(max(1, len(p)) for p in pedacos)
    durs: list[int] = []
    acumulado = 0
    anterior = inicio
    for idx, pedaco in enumerate(pedacos):
        acumulado += max(1, len(pedaco))
        if idx == n - 1:
            proximo = fim
        else:
            proximo = inicio + round(dur * acumulado / total)
        proximo = max(anterior, min(fim, proximo))
        durs.append(proximo - anterior)
        anterior = proximo

    piso = min(DURACAO_MINIMA_PALAVRA_MS, dur // n)
    if piso > 0:
        for i in range(n):
            falta = piso - durs[i]
            while falta > 0:
                doador = max(range(n), key=lambda j: durs[j])
                folga = durs[doador] - piso
                if folga <= 0:
                    break
                passo = min(falta, folga)
                durs[doador] -= passo
                durs[i] += passo
                falta -= passo

    intervalos: list[tuple[int, int]] = []
    t = inicio
    for idx, d in enumerate(durs):
        prox = fim if idx == n - 1 else t + d
        intervalos.append((t, prox))
        t = prox

    if not all(_intervalo_ass_representavel(a, b) for a, b in intervalos):
        ajustados = _ajustar_cortes_ass(inicio, fim, n)
        if ajustados is not None:
            return ajustados
    return intervalos


def _quebrar_palavra(palavra: dict, fonte) -> list[dict]:
    """Quebra uma palavra que nao cabe na linha e divide seu tempo com piso representavel."""
    texto = str(palavra["word"])
    pedacos = _quebrar_texto(texto, fonte)
    if len(pedacos) == 1:
        return [palavra]
    inicio = int(palavra["start_ms"])
    fim = int(palavra["end_ms"])
    dur = max(0, fim - inicio)
    intervalos = _repartir_tempos(pedacos, inicio, fim)
    if len(pedacos) > 2 and (
        dur < len(pedacos) * DURACAO_MINIMA_PALAVRA_MS
        or not all(_intervalo_ass_representavel(a, b) for a, b in intervalos)
    ):
        alt = _evitar_pedaco_so_pontuacao(_partes_caracteres(texto, fonte), fonte)
        if len(alt) < len(pedacos):
            alt_intervalos = _repartir_tempos(alt, inicio, fim)
            if (
                all(_intervalo_ass_representavel(a, b) for a, b in alt_intervalos)
                or not all(_intervalo_ass_representavel(a, b) for a, b in intervalos)
            ):
                pedacos, intervalos = alt, alt_intervalos
    return [
        {**palavra, "word": pedaco, "start_ms": ini_p, "end_ms": fim_p}
        for pedaco, (ini_p, fim_p) in zip(pedacos, intervalos, strict=True)
    ]


def _expandir_palavras_longas(palavras: list[dict], fonte) -> list[dict]:
    if all(_cabe_texto(str(p["word"]), fonte) for p in palavras):
        return palavras
    saida: list[dict] = []
    for palavra in palavras:
        saida.extend(_quebrar_palavra(palavra, fonte))
    return saida


def _quebras(palavras: list[dict], fonte) -> list[list[dict]] | None:
    def cabe(linha):
        return _cabe_texto(" ".join(p["word"] for p in linha), fonte)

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
        palavras = _expandir_palavras_longas(frase["palavras"], fonte)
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


def _cues(frases: list[dict]) -> list[dict]:
    """Plano unico das legendas: centesimos, duracao minima e sem sobreposicao.

    O inicio sobe e o fim desce para o centesimo, como o ASS grava. Um cue
    menor que MINIMO_CUE_CS estica o fim para dentro do vao seguinte; quando
    o proximo evento encosta, ele comeca depois do fim deste. Adiar o proximo
    em ate 0,2 s e melhor que duas legendas na tela ao mesmo tempo.
    """
    eventos, saida, anterior = _planejar(frases), [], 0
    for evento in eventos:
        inicio = max(anterior, math.ceil(evento["inicio"] * 100))
        fim = max(math.floor(evento["fim"] * 100), inicio + MINIMO_CUE_CS)
        saida.append({**evento, "inicio": inicio / 100, "fim": fim / 100})
        anterior = fim
    return saida


def escrever_srt(frases: list[dict], destino: str, *, preagrupadas: bool = False) -> str:
    """Grava o SRT. O piloto T2 envia as janelas já definidas pelo Remotion."""
    if not preagrupadas:
        frases = _cues(frases)
    with open(destino, "w", encoding="utf-8") as f:
        for i, fr in enumerate(frases, 1):
            texto = "\n".join(" ".join(p["word"] for p in lin) for lin in fr["linhas"])
            f.write(f"{i}\n{_ts(fr['inicio'])} --> {_ts(fr['fim'])}\n{texto}\n\n")
    return destino


def eh_palavra_enfase(palavra: str) -> bool:
    """Token de impacto que merece a 3a cor: numero, hora ou palavra de tensao."""
    token = str(palavra).strip("\"'’“”").rstrip(".,!?:;—")
    if re.search(r"\d", token):
        return True
    return token.casefold() in _PALAVRAS_ENFASE


def _cs_palavra(ms: int) -> int:
    return (ms + 5) // 10


def _grade_karaoke(palavras: list[dict], cue_cs: int) -> tuple[list[int], list[int]]:
    """Pausa antes de cada palavra e duracao da fala, em centesimos.

    A pausa vira uma silaba sem letra. Estender o \\k da palavra ate o
    proximo inicio faria a cor seguir durante o silencio.
    """
    offsets = [max(0, _cs_palavra(p["start_ms"]) - cue_cs) for p in palavras]
    durs: list[int] = []
    for i, p in enumerate(palavras):
        dur = max(1, int((p["end_ms"] - p["start_ms"]) / 10))
        if i + 1 < len(palavras):
            room = offsets[i + 1] - offsets[i]
            if 0 < room < dur:
                dur = room
        durs.append(dur)
    pausas: list[int] = []
    clock = 0
    for off, dur in zip(offsets, durs, strict=True):
        pausas.append(max(0, off - clock))
        clock = max(clock, off) + dur
    return pausas, durs


def _ass_evento(f: dict) -> str:
    r"""Linha Dialogue do karaoke: a palavra inteira muda de cor no seu comeco.

    `\k` (e nao `\kf`) troca a cor de uma vez, entao nao existe quadro com a
    palavra metade amarela e metade branca. A palavra de impacto troca o
    amarelo pelo carmim COR_ENFASE_ASS e a palavra seguinte devolve o amarelo
    (inclusive quando a enfase fecha a primeira linha). A pausa entre o fim da
    fala e o centesimo da palavra seguinte vira `\k` sem letra e nao entra no
    `\k` da fala.
    """
    palavras = [p for linha in f["linhas"] for p in linha]
    pausas, durs = _grade_karaoke(palavras, round(f["inicio"] * 100))
    enfase = next((i for i, p in enumerate(palavras) if eh_palavra_enfase(p["word"])), None)
    linhas, i = [], 0
    for linha in f["linhas"]:
        texto = ""
        for j, p in enumerate(linha):
            marcas = [r"\k%d" % durs[i]]
            if i == enfase:
                marcas.append("\\1c" + COR_ENFASE_ASS)
            elif enfase is not None and i == enfase + 1:
                marcas.append("\\1c" + COR_KARAOKE_ASS)
            pedaco = "{" + "".join(marcas) + "}" + p["word"]
            if pausas[i] and j == 0:
                texto = "{\\k%d}" % pausas[i] + pedaco
            elif pausas[i]:
                texto += "{\\k%d} " % pausas[i] + pedaco
            else:
                if texto:
                    texto += " "
                texto += pedaco
            i += 1
        linhas.append(texto)
    ini = _ts_ass(f["inicio"])
    fim = _ts_ass(f["fim"])
    return f"Dialogue: 0,{ini},{fim},TikTok,{{\\q2}}" + r"\N".join(linhas)


def _janelas_pop(f: dict) -> list[tuple[int, int, int]]:
    """(indice da palavra, inicio e fim do pop) em centesimos, na linha do karaoke.

    O pop comeca no mesmo centesimo em que o `\\k` acende a palavra e termina
    em POP_TOTAL_MS, sem invadir o silencio depois da palavra, a proxima
    palavra nem o fim do cue.
    """
    palavras = [p for linha in f["linhas"] for p in linha]
    if not palavras:
        return []
    cue_cs = round(f["inicio"] * 100)
    pausas, durs = _grade_karaoke(palavras, cue_cs)
    fim_cue_cs = round(f["fim"] * 100)
    janelas: list[tuple[int, int, int]] = []
    atual = cue_cs
    for i, dur in enumerate(durs):
        inicio = atual + pausas[i]
        fim_da_fala = inicio + dur
        fim = min(inicio + POP_TOTAL_MS // 10, fim_da_fala, fim_cue_cs)
        if fim > inicio:
            janelas.append((i, inicio, fim))
        atual = fim_da_fala
    return janelas


def _ass_pop(f: dict, indice: int, inicio_cs: int, fim_cs: int) -> str:
    """Dialogue do pop da palavra falada, na camada de cima e so com ela visivel.

    O evento repete a frase inteira com as vizinhas invisiveis (`\\alpha&HFF&`)
    para a palavra cair exatamente onde o evento-base dela esta; a transicao de
    contorno so pinta a palavra atual, e o vazamento dela cai nas vizinhas ja
    escondidas. O contorno continua preto e opaco: quem pulsa e a espessura.
    """
    palavras = [p for linha in f["linhas"] for p in linha]
    enfase = next((i for i, p in enumerate(palavras) if eh_palavra_enfase(p["word"])), None)
    ms = max(1, (fim_cs - inicio_cs) * 10)
    meio = max(1, ms // 2)
    linhas, i = [], 0
    for linha in f["linhas"]:
        partes = []
        for p in linha:
            if i == indice:
                cor = COR_ENFASE_ASS if i == enfase else COR_KARAOKE_ASS
                tags = (r"{\alpha&H00&\1c%s\t(0,%d,\bord%d)\t(%d,%d,\bord%d)}"
                        % (cor, meio, BORDA_POP, meio, ms, BORDA_LEGENDA))
            else:
                tags = r"{\alpha&HFF&}"
            partes.append(tags + p["word"])
            i += 1
        linhas.append(" ".join(partes))
    return (f"Dialogue: 1,{_ts_ass(inicio_cs / 100)},{_ts_ass(fim_cs / 100)},TikTok,"
            + r"{\q2}" + r"\N".join(linhas))


def formatar_ass(frases: list[dict]) -> str:
    """Formata o conteudo completo do ASS karaoke em memoria."""
    # NOTA libass: timestamps ASS tem precisao de centesimos (10ms);
    # 3 decimais (ex. ...4.515) sao TRUNCADOS p/ ...4.51, e eventos
    # colados (fim==inicio) viram sobreposicao de 1 frame com 2
    # legendas na tela. _cues ja entrega cada evento no grid, com
    # duracao minima e sem sobreposicao; aqui so formata.
    frases = _cues(frases)
    cab = ("[Script Info]\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, "
           "PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
           "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
           # Bold=0: o arquivo ja e ExtraBold; pedir negrito faria o libass
           # engrossar o glifo de sintese por cima do desenho.
           f"Style: TikTok,{FONTE_LEGENDA[0]},{FONTE_LEGENDA[2]},&H0000FFFF,&H00FFFFFF,&H00000000,&H80000000,"
           f"0,0,1,5,1,2,60,60,{MARGIN_V}\n"
           "[Events]\nFormat: Layer, Start, End, Style, Text\n")
    linhas = [cab]
    for fr in frases:
        linhas.append(_ass_evento(fr) + "\n")
        for indice, inicio_cs, fim_cs in _janelas_pop(fr):
            linhas.append(_ass_pop(fr, indice, inicio_cs, fim_cs) + "\n")
    return "".join(linhas)


def escrever_ass(frases: list[dict], destino: str) -> str:
    """Karaoke por frase, so com a legenda falada (nenhum titulo/gancho no ASS)."""
    conteudo = formatar_ass(frases)
    with open(destino, "w", encoding="utf-8") as f:
        f.write(conteudo)
    return destino


def validar_sentencas(sentencas: list[dict]) -> None:
    """Valida que as sentencas planejam eventos e ASS karaoke sem erro."""
    frases = eventos_de_frases(sentencas)
    formatar_ass(frases)


def _ts_ass(seg: float) -> str:
    cs = round(seg * 100)  # _cues ja deixou o tempo no grid de centesimos
    h, r = divmod(cs, 360000)
    m, s = divmod(r, 6000)
    return f"{int(h):01d}:{int(m):02d}:{s // 100:02d}.{s % 100:02d}"
