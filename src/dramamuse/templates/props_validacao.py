"""Validacao neutra das props antes do render (fronteira E0).

Modulo proprio, sem depender de `animado`/`ilustrado`/`direcao`: so conhece
a forma das props entregues ao executor (T2/T3/T4/T5). Quem chama passa a
faixa do formato (`faixa_s`) e, quando conhecida, a duracao medida da
narracao sem cauda (`duracao_narracao_s`); a faixa da roleta vem do
catalogo de roteiros, aplicada ao total (que inclui a cauda), como no
piloto de recortes.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

EXTENSOES_RECURSO = (".png", ".jpg", ".jpeg", ".svg", ".webp",
                     ".mp3", ".wav", ".ogg", ".mp4", ".mov")
TIPOS_FICHA = ("abertura", "ficha", "sinais", "regra", "pergunta")
CAUDA_PILOTO_S = 0.4


def _erro(mensagem: str) -> ValueError:
    return ValueError(f"props antes do render: {mensagem}")


def _numero(valor) -> float | None:
    """Finito e > 0 (duracoes); 0 explicito e tratado por `_tempo`."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    return numero if math.isfinite(numero) and numero > 0 else None


def _tempo(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    return numero if math.isfinite(numero) and numero >= 0 else None


def _tokens(texto) -> list[str]:
    brutos = re.findall(
        r"[0-9a-zà-ÿ]+(?:['\-’][0-9a-zà-ÿ]+)*",
        str(texto or "").casefold())
    return [re.sub(r"['\-’]", "", t) for t in brutos]


def _contem(cartao, fala) -> bool:
    """Cartao em palavras contiguas da fala, ignorando caixa/pontuacao.

    Apostrofo/hifen internos nao quebram a palavra (`don't` casa `dont`,
    `well-known` casa `well known`), mas a ocorrencia precisa comecar e
    terminar em limites de palavra da fala: `RUN` nao casa dentro de
    `BRUNCH` nem no comeco de `RUNNING`.
    """
    agulha = _tokens(cartao)
    if not agulha:
        return False
    palha = _tokens(fala)
    if any(palha[i:i + len(agulha)] == agulha
           for i in range(len(palha) - len(agulha) + 1)):
        return True
    limites = {0}
    pos = 0
    for token in palha:
        pos += len(token)
        limites.add(pos)
    junto = "".join(palha)
    busca = "".join(agulha)
    inicio = junto.find(busca)
    while inicio != -1:
        if inicio in limites and inicio + len(busca) in limites:
            return True
        inicio = junto.find(busca, inicio + 1)
    return False


def _limites_cenas(props: dict) -> tuple[list[dict], list[tuple[float, float]]]:
    cenas = props.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        raise _erro("sem `cenas`")
    limites: list[tuple[float, float]] = []
    for i, cena in enumerate(cenas):
        if not isinstance(cena, dict):
            raise _erro(f"cena {i} nao e objeto")
        ini = _tempo(cena.get("ini", cena.get("inicio_s")))
        fim = _tempo(cena.get("fim", cena.get("fim_s")))
        if ini is None or fim is None or not fim > ini:
            raise _erro(f"cena {i} com tempos invalidos")
        limites.append((ini, fim))
    if limites[0][0] > 0.5:
        raise _erro("a primeira cena nao comeca perto de 0")
    for anterior, seguinte in zip(limites, limites[1:], strict=False):
        if seguinte[0] < anterior[1] - 0.01:
            raise _erro("cenas sobrepostas")
        if seguinte[0] - anterior[1] > 1.0:
            raise _erro("buraco entre cenas")
    return cenas, limites


def _marcas(props: dict) -> list[dict]:
    brutas = props.get("palavras")
    if not isinstance(brutas, list):
        return []
    marcas: list[dict] = []
    for i, marca in enumerate(brutas):
        if not isinstance(marca, dict):
            raise _erro(f"marca de palavra {i} nao e objeto")
        texto = marca.get("palavra") or marca.get("t") or marca.get("word")
        ini = marca.get("ini", marca.get("inicio_s"))
        fim = marca.get("fim", marca.get("fim_s"))
        if (not isinstance(texto, str) or not texto.strip()
                or isinstance(ini, bool) or isinstance(fim, bool)
                or not isinstance(ini, (int, float))
                or not isinstance(fim, (int, float))
                or not math.isfinite(float(ini))
                or not math.isfinite(float(fim))
                or not float(fim) >= float(ini) >= 0):
            raise _erro(f"marca de palavra {i} invalida")
        marcas.append({"texto": texto.strip(),
                       "ini": float(ini), "fim": float(fim)})
    return marcas


def _texto_cena(marcas: list[dict], limite: tuple[float, float],
                ultima: bool = False) -> str:
    ini, fim = limite
    return " ".join(
        m["texto"] for m in marcas
        if ini - 1e-9 <= m["ini"] < fim - 1e-9
        or (ultima and ini - 1e-9 <= m["ini"] <= fim + 1e-9))


def _validar_duracoes(props: dict, limites: list[tuple[float, float]],
                      marcas: list[dict], *, externa: float | None,
                      faixa: tuple[float, float] | None,
                      cauda_s: float, rotulo: str) -> None:
    """Duracao efetiva das cenas contra `duracao_s`/narracao, sem mascarar
    um total longo com cenas curtas (nem o contrario). Pausas naturais
    cabem na tolerancia: marcas nao dao o fim do audio (ha silencio),
    por isso cenas podem passar a ultima marca."""
    cena_fim = limites[-1][1]
    props_dur = None
    if "duracao_s" in props:
        # Explícito mas falso/NaN/zero nao pode virar ausencia silenciosa:
        # sem esta recusa, ele mascararia cenas/marcas fora dos limites.
        # Ausente continua aceito (props reais da ficha nao trazem a chave).
        props_dur = _numero(props.get("duracao_s"))
        if props_dur is None:
            raise _erro(f"duracao_s invalido: {props.get('duracao_s')!r}")
    if props_dur is not None and not -1.0 <= props_dur - cena_fim <= cauda_s + 1.0:
        raise _erro(f"duracao_s {props_dur:.2f}s nao bate com as cenas ate "
                    f"{cena_fim:.2f}s")
    if externa is not None:
        if abs(cena_fim - (externa + cauda_s)) > 1.0:
            raise _erro(
                f"ultima cena acaba em {cena_fim:.2f}s, a narracao medida "
                f"dura {externa:.2f}s")
        if props_dur is not None and not -1.0 <= props_dur - externa <= cauda_s + 1.0:
            raise _erro(f"duracao_s {props_dur:.2f}s nao bate com a narracao "
                        f"medida de {externa:.2f}s")
    elif props_dur is None and marcas and not (
            -1.0 <= cena_fim - marcas[-1]["fim"] <= 1.5):
        raise _erro(
            f"ultima cena acaba em {cena_fim:.2f}s, a ultima palavra acaba "
            f"em {marcas[-1]['fim']:.2f}s")
    if marcas:
        # Com `duracao_s` ou narracao externa validas, marca alem do fim
        # das cenas nao pode passar escondida (a tolerancia de 1s alem e a
        # mesma ja aceita no ramo sem duracao explicita, acima).
        ultima_palavra_fim = max(m["fim"] for m in marcas)
        if ultima_palavra_fim > cena_fim + 1.0:
            raise _erro(
                f"palavra fora dos limites das cenas ate {cena_fim:.2f}s: "
                f"{ultima_palavra_fim:.2f}s")
    if faixa is not None:
        if props_dur is not None:
            # Explícito no kit piloto ja inclui a cauda: nao somar outra.
            total = props_dur
        elif externa is not None:
            total = externa + cauda_s
        else:
            total = cena_fim + cauda_s
        if not faixa[0] <= total <= faixa[1]:
            raise _erro(f"duracao {total:.2f}s fora de {faixa[0]:g}-"
                        f"{faixa[1]:g}s para {rotulo}")


def _validar_ficha(props: dict, cenas: list[dict],
                   limites: list[tuple[float, float]],
                   marcas: list[dict]) -> None:
    """Regra de `direcao._compor` sobre as marcas: regra e pergunta do
    cartao sao trechos falados, na penultima e na ultima cena."""
    tipos = [c.get("tipo") for c in cenas]
    if (tipos[0] != "abertura" or tipos[-1] != "pergunta"
            or set(tipos) != set(TIPOS_FICHA)):
        raise _erro(f"tipos de cena da ficha invalidos: {tipos}")
    pergunta = props.get("pergunta")
    if not isinstance(pergunta, str) or not pergunta.strip().rstrip().endswith("?"):
        raise _erro("ficha exige pergunta no cartao terminando em ?")
    if not _contem(pergunta, _texto_cena(marcas, limites[-1], ultima=True)):
        raise _erro("a pergunta do cartao nao esta na ultima cena")
    regra = props.get("regra")
    if not isinstance(regra, str) or not regra.strip():
        raise _erro("ficha exige regra no cartao")
    if not _contem(regra, _texto_cena(marcas, limites[-2])):
        raise _erro("a regra do cartao nao esta na penultima cena")


def _validar_atlas(props: dict, cenas: list[dict],
                   limites: list[tuple[float, float]],
                   marcas: list[dict]) -> None:
    """Ordem do cartao falada na abertura e na cena de ordem (piloto_atlas),
    com a sequencia de tipos do formato."""
    tipos = [c.get("tipo") for c in cenas]
    if (tipos[0] != "abertura" or tipos[-1] != "fecho"
            or tipos.count("abertura") != 1 or tipos.count("sinal") < 1
            or tipos.count("ordem") < 1
            or not 3 <= tipos.count("lenda") <= 5):
        raise _erro(f"tipos de cena do atlas invalidos: {tipos}")
    ordem = props.get("ordem")
    if (not isinstance(ordem, str) or not ordem.strip()
            or ordem.strip() != ordem.strip().upper()
            or not any(c.isalpha() for c in ordem)):
        raise _erro("atlas exige ordem no cartao em caixa alta")
    if not _contem(ordem, _texto_cena(marcas, limites[0])):
        raise _erro("a ordem do cartao nao esta na abertura")
    texto_ordem = " ".join(
        _texto_cena(marcas, limite)
        for cena, limite in zip(cenas, limites, strict=False)
        if cena.get("tipo") == "ordem")
    if not _contem(ordem, texto_ordem):
        raise _erro("a ordem do cartao nao esta na fala de ordem")


def _validar_roleta(props: dict) -> None:
    elenco = props.get("elenco")
    formato_elenco = elenco.get("formato") if isinstance(elenco, dict) else None
    if formato_elenco:
        raise _erro(f"elenco formato {formato_elenco!r} incompativel com "
                    "roleta (sobreviva)")
    bloco = props.get("roleta")
    if not isinstance(bloco, dict):
        raise _erro("roleta sem bloco `roleta`")
    pergunta = bloco.get("pergunta")
    escolhida = bloco.get("escolhida")
    if not (isinstance(pergunta, str) and pergunta.rstrip().endswith("?")
            and isinstance(escolhida, dict) and escolhida.get("id")):
        raise _erro("roleta exige pergunta e criatura escolhida")


def _referencias_recursos(props: dict) -> list[str]:
    referencias: list[str] = []

    def andar(valor) -> None:
        if isinstance(valor, dict):
            for item in valor.values():
                andar(item)
        elif isinstance(valor, list):
            for item in valor:
                andar(item)
        elif (isinstance(valor, str) and "://" not in valor and "/" in valor
              and valor.lower().split("?", 1)[0].endswith(EXTENSOES_RECURSO)):
            referencias.append(valor)

    andar(props)
    return referencias


def _validar_recursos(props: dict, raiz_public: Path) -> None:
    """Cada recurso citado precisa existir no caminho real sob `public/`."""
    publica = Path(raiz_public)
    for referencia in _referencias_recursos(props):
        caminho_ref = Path(referencia)
        destino = publica / caminho_ref
        if (caminho_ref.is_absolute() or ".." in caminho_ref.parts
                or not destino.resolve().is_relative_to(publica.resolve())
                or not destino.is_file()):
            raise _erro("recurso citado ausente no caminho real sob "
                        f"public/: {referencia}")


def validar_props_antes_do_render(
        props: dict, *, duracao_narracao_s: float | None = None,
        palavras_esperadas: int | None = None,
        template: str | None = None,
        faixa_s: tuple[float, float] | None = None,
        raiz_public: Path | None = None,
        composicao: bool = True) -> None:
    """Props so renderizam se cobrirem a narracao e respeitarem o formato.

    `template` e a pasta/funcao de origem (`ficha`, `atlas`, `piloto` ou
    `roleta`); em `piloto`, o bloco `roleta` discrimina T5 de T2. Com
    `composicao` (padrao), ficha/atlas conferem cartao contra as marcas
    de palavra por cena; quem ja validou na origem (direcao/piloto)
    pode desligar e deixar a fronteira do executor reconferir.
    """
    if not isinstance(props, dict):
        raise _erro("objeto esperado")
    cenas, limites = _limites_cenas(props)
    marcas = _marcas(props)
    if template is not None and not marcas:
        raise _erro("sem marcas de palavra")
    if palavras_esperadas is not None and len(marcas) != palavras_esperadas:
        raise _erro(f"{len(marcas)} marcas de palavra, a narracao tem "
                    f"{palavras_esperadas}")
    externa = _numero(duracao_narracao_s)
    if duracao_narracao_s is not None and externa is None:
        raise _erro(f"duracao da narracao invalida: {duracao_narracao_s!r}")
    modo_roleta = template == "roleta" or (
        template == "piloto" and isinstance(props.get("roleta"), dict))
    cauda_s = CAUDA_PILOTO_S if template in ("piloto", "roleta") else 0.0
    faixa = faixa_s
    if faixa is None and modo_roleta:
        from ..roteiros import registro
        faixa = registro.obter("sobreviva").duracao_s
    rotulo = "roleta" if modo_roleta else str(template)
    _validar_duracoes(props, limites, marcas,
                      externa=externa, faixa=faixa,
                      cauda_s=cauda_s, rotulo=rotulo)
    if composicao and template == "ficha":
        _validar_ficha(props, cenas, limites, marcas)
    elif composicao and template == "atlas":
        _validar_atlas(props, cenas, limites, marcas)
    if modo_roleta:
        _validar_roleta(props)
    if raiz_public is not None:
        _validar_recursos(props, raiz_public)
