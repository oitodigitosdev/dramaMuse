"""Valide os cinco exemplos com piloto_roteiros.py validar piloto/roteiros/*.json."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ / "src") not in sys.path:
    sys.path.insert(0, str(_RAIZ / "src"))

from dramamuse.roteiros import registro  # noqa: E402

PASTA_EXEMPLOS = _RAIZ / "piloto" / "roteiros"


def _formato(template_id, batidas, falas=None):
    return {"template": template_id, "beats": batidas, "falas": falas or batidas,
            "variantes": registro.obter(template_id).variantes}


_SOBREVIVA = _formato("sobreviva", ("gancho", "aparencia", "caca", "regra", "fecho"))
FORMATOS = {
    "r1": _SOBREVIVA,
    "r2": _formato("top5", ("gancho", "cards", "ultimo_card", "fecho"),
                   ("gancho", "card", "card", "card", "card", "card_final", "fecho")),
    "r3": _formato("duelo", ("gancho", "round_x", "round_y", "choque", "veredito", "fecho"),
                   ("gancho", "round_x", "round_y", "choque", "choque", "choque",
                    "veredito", "fecho")),
    "r4": _formato("pesadelo", ("abertura", "lore", "encontro", "fuga", "fecho")),
    "r5": {**_SOBREVIVA, "variantes": {"gancho": ("atlas",), "fecho": ("ordem",)}},
}
FORMATOS_VALIDOS = tuple(FORMATOS)


def _exigir(condicao: bool, mensagem: str) -> None:
    if not condicao:
        raise ValueError(mensagem)


def _normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip().casefold()


def _sem_artigo(texto: str) -> str:
    normalizado = _normalizar(texto)
    for artigo in ("the ", "a ", "an "):
        if normalizado.startswith(artigo):
            return normalizado[len(artigo):]
    return normalizado


def _contem(texto: str, trecho: str) -> bool:
    """Trecho normalizado, ignorando o artigo inicial do trecho."""
    if not isinstance(texto, str) or not isinstance(trecho, str):
        return False
    alvo = _normalizar(texto)
    procurado = _normalizar(trecho)
    if not procurado:
        return False
    return procurado in alvo or _sem_artigo(procurado) in alvo


def _contem_palavra(texto: str, palavra: str) -> bool:
    return bool(re.search(rf"\b{re.escape(palavra)}\b", _normalizar(texto)))


def _texto(dados: dict, chave: str, onde: str = "roteiro") -> str:
    valor = dados.get(chave)
    _exigir(isinstance(valor, str) and valor.strip(),
            f"{onde} sem `{chave}` (texto nao vazio)")
    return valor.strip()


def carregar_roteiro(caminho: str | Path) -> dict:
    """Le o JSON do piloto; ValueError claro para arquivo/JSON invalido."""
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
    except OSError as erro:
        raise ValueError(f"nao foi possivel ler {caminho}: {erro}") from None
    except ValueError as erro:
        raise ValueError(f"JSON invalido em {caminho}: {erro}") from None
    _exigir(isinstance(dados, dict), f"{caminho}: o roteiro deve ser um objeto")
    return dados


def contar_palavras(roteiro: dict) -> int:
    return sum(len(str(fala.get("texto", "")).split())
               for fala in roteiro.get("falas") or [])


def duracao_estimada(roteiro: dict,
                     palavras_por_minuto: float | None = None) -> float:
    if palavras_por_minuto is None:
        palavras_por_minuto = registro.palavras_por_minuto(roteiro.get("variantes", {}))
    _exigir(palavras_por_minuto > 0, "palavras_por_minuto deve ser positiva")
    return contar_palavras(roteiro) * 60.0 / palavras_por_minuto


def _validar_falas(roteiro: dict, formato: dict) -> list[dict]:
    falas = roteiro.get("falas")
    _exigir(isinstance(falas, list) and falas, "roteiro sem `falas`")
    vistos = []
    for i, fala in enumerate(falas, 1):
        _exigir(isinstance(fala, dict), f"fala {i} nao e objeto")
        _exigir(isinstance(fala.get("beat"), str) and fala["beat"].strip(),
                f"fala {i} sem `beat`")
        _exigir(isinstance(fala.get("texto"), str) and fala["texto"].strip(),
                f"fala {i} sem `texto`")
        vistos.append(fala["beat"])
    esperado = list(formato["falas"])
    _exigir(vistos == esperado,
            f"sequencia de batidas invalida: {vistos}; esperado {esperado}")
    return falas


def _validar_variantes(roteiro: dict, formato: dict,
                       onde: str) -> dict[str, str]:
    variantes = roteiro.get("variantes")
    _exigir(isinstance(variantes, dict), f"{onde} sem `variantes` (objeto)")
    esperadas = formato["variantes"]
    _exigir(set(variantes) == set(esperadas),
            f"{onde}: variantes {sorted(variantes)}; esperado {sorted(esperadas)}")
    escolhidas: dict[str, str] = {}
    for slot, opcoes in esperadas.items():
        valor = variantes.get(slot)
        _exigir(isinstance(valor, str) and valor in opcoes,
                f"{onde}: variante {slot}={valor!r}; use uma de {opcoes}")
        escolhidas[slot] = valor
    return escolhidas


def _validar_duracao(roteiro: dict, template_id: str) -> float:
    template = registro.obter(template_id)
    _exigir(template.duracao_s is not None,
            f"catalogo sem duracao_s para {template_id}")
    minimo, maximo = template.duracao_s
    estimada = duracao_estimada(roteiro)
    _exigir(minimo <= estimada <= maximo,
            f"duracao estimada {estimada:.1f}s fora de {minimo:g}-{maximo:g}s "
            f"({contar_palavras(roteiro)} palavras a {registro.palavras_por_minuto(roteiro.get('variantes', {}))} wpm)")
    return estimada


def _validar_sobreviva(roteiro: dict, variantes: dict[str, str],
                       onde: str) -> None:
    falas = roteiro["falas"]
    gancho, aparencia, caca, regra, fecho = [fala["texto"] for fala in falas]
    criatura = _texto(roteiro, "criatura", onde)
    local = _texto(roteiro, "local", onde)
    _exigir(_contem(gancho, criatura), f"{onde}: o gancho precisa dizer `criatura`")
    _exigir(_contem(gancho, local), f"{onde}: o gancho precisa dizer `local`")

    if variantes["gancho"] == "would_you":
        _exigir(_contem(gancho, "Would you survive this?"),
                f"{onde}: gancho would_you sem `Would you survive this?`")
        _exigir(_contem(gancho, "One of the monsters has escaped"),
                f"{onde}: gancho would_you sem `One of the monsters has escaped`")
    else:
        pais = _texto(roteiro, "pais", onde)
        sinal = _texto(roteiro, "sinal", onde)
        ordem = _texto(roteiro, "ordem", onde)
        _exigir(ordem == ordem.upper() and any(c.isalpha() for c in ordem),
                f"{onde}: `ordem` do gancho atlas precisa estar em CAIXA ALTA")
        _exigir(_contem(gancho, f"In {pais}"),
                f"{onde}: gancho atlas precisa incluir `In {pais}`")
        _exigir(_contem(gancho, sinal),
                f"{onde}: gancho atlas precisa dizer `sinal`")
        _exigir(ordem in gancho,
                f"{onde}: gancho atlas precisa dizer `ordem` em CAIXA ALTA")

    _exigir(_contem(regra, "If you hear") and _contem(regra, "Never"),
            f"{onde}: a regra precisa de `If you hear ... Never ...`")

    if variantes["fecho"] == "pergunta":
        _exigir(fecho.rstrip().endswith("?") and _contem(fecho, "survive"),
                f"{onde}: fecho pergunta precisa terminar em pergunta com `survive`")
    else:
        _exigir("?" not in fecho and fecho == fecho.upper()
                and any(c.isalpha() for c in fecho),
                f"{onde}: fecho ordem precisa estar em CAIXA ALTA e sem pergunta")

    # Batidas intermediarias precisam existir, mas nao ha regra textual extra.
    for nome, texto in (("aparencia", aparencia), ("caca", caca)):
        _exigir(len(texto.split()) >= 12,
                f"{onde}: batida {nome} curta demais para a forma")


def _validar_top5(roteiro: dict, variantes: dict[str, str],
                  onde: str) -> None:
    falas = roteiro["falas"]
    gancho = falas[0]["texto"]
    _exigir(_contem(gancho, "Brazilian legends"),
            f"{onde}: o gancho precisa dizer `Brazilian legends`")
    if variantes["gancho"] == "afirmacao":
        _exigir("?" not in gancho,
                f"{onde}: gancho afirmacao nao pode ser uma pergunta")
    else:
        _exigir("?" in gancho,
                f"{onde}: gancho pergunta precisa de `?`")

    cards = falas[1:-1]
    _exigir(len(cards) == 5, f"{onde}: o Top 5 precisa de 5 cards")
    medos: list[int] = []
    for i, fala in enumerate(cards, 1):
        card = fala.get("card")
        _exigir(isinstance(card, dict), f"{onde}: card {i} sem objeto `card`")
        nome = _texto(card, "nome", f"{onde} card {i}")
        lugar = _texto(card, "lugar", f"{onde} card {i}")
        visual = _texto(card, "visual", f"{onde} card {i}")
        detalhe = _texto(card, "detalhe", f"{onde} card {i}")
        protecao = _texto(card, "protecao", f"{onde} card {i}")
        medo = card.get("medo")
        _exigir(isinstance(medo, int) and not isinstance(medo, bool) and medo >= 1,
                f"{onde}: card {i} com `medo` invalido")
        texto = fala["texto"]
        for campo, valor in (("nome", nome), ("lugar", lugar),
                             ("visual", visual), ("detalhe", detalhe),
                             ("protecao", protecao)):
            _exigir(_contem(texto, valor),
                    f"{onde}: card {i} nao diz `{campo}`")
        medos.append(medo)
    _exigir(all(a < b for a, b in zip(medos, medos[1:], strict=False)),
            f"{onde}: os cards precisam vir em ordem crescente de medo")
    _exigir(falas[-2]["beat"] == "card_final" and medos[-1] == max(medos),
            f"{onde}: o ultimo card precisa ser o mais forte")
    _exigir(_contem(falas[-1]["texto"], "Which one would you not survive?"),
            f"{onde}: fecho sem `Which one would you not survive?`")


def _validar_duelo(roteiro: dict, onde: str) -> None:
    falas = roteiro["falas"]
    duelo = roteiro.get("duelo")
    _exigir(isinstance(duelo, dict), f"{onde} sem objeto `duelo`")
    lados = {}
    for lado in ("x", "y"):
        dados = duelo.get(lado)
        _exigir(isinstance(dados, dict), f"{onde}: duelo sem lado `{lado}`")
        lados[lado] = {
            campo: _texto(dados, campo, f"{onde} duelo.{lado}")
            for campo in ("nome", "poder", "caca", "fraqueza",
                          "fraqueza_detalhe")
        }
    x, y = lados["x"], lados["y"]
    gancho = falas[0]["texto"]
    _exigir(_contem(gancho, x["nome"]) and _contem(gancho, y["nome"]),
            f"{onde}: o gancho precisa nomear os dois lutadores")
    _exigir(_contem(gancho, "Who wins?"),
            f"{onde}: o gancho precisa perguntar `Who wins?`")

    for lado, dados in (("x", x), ("y", y)):
        texto = next(fala["texto"] for fala in falas
                     if fala["beat"] == f"round_{lado}")
        for campo in ("nome", "poder", "caca", "fraqueza", "fraqueza_detalhe"):
            _exigir(_contem(texto, dados[campo]),
                    f"{onde}: round {lado} nao diz `{campo}`")

    choques = [fala["texto"] for fala in falas if fala["beat"] == "choque"]
    _exigir(len(choques) == 3, f"{onde}: o choque precisa de 3 batidas")
    for i, texto in enumerate(choques, 1):
        _exigir(any(_contem(texto, dados["fraqueza"]) for dados in (x, y)),
                f"{onde}: choque {i} nao explora a fraqueza de nenhum lado")

    veredito = roteiro.get("veredito")
    _exigir(isinstance(veredito, dict), f"{onde} sem objeto `veredito`")
    vencedor = _texto(veredito, "vencedor", f"{onde} veredito")
    virada = _texto(veredito, "virada", f"{onde} veredito")
    _exigir(vencedor in (x["nome"], y["nome"]),
            f"{onde}: `veredito.vencedor` precisa ser um dos lutadores")
    texto_veredito = next(fala["texto"] for fala in falas
                          if fala["beat"] == "veredito")
    _exigir(_contem(texto_veredito, vencedor),
            f"{onde}: o veredito nao nomeia o vencedor")
    _exigir(_contem(texto_veredito, virada),
            f"{onde}: o veredito nao diz a virada")
    _exigir(_contem(falas[-1]["texto"], "Who do you think wins?"),
            f"{onde}: fecho sem `Who do you think wins?`")


def _validar_pesadelo(roteiro: dict, variantes: dict[str, str],
                      onde: str) -> None:
    falas = roteiro["falas"]
    textos = {fala["beat"]: fala["texto"] for fala in falas}
    local = _texto(roteiro, "local", onde)
    regra = _texto(roteiro, "regra", onde)
    _texto(roteiro, "quem", onde)

    abertura = textos["abertura"]
    _exigir(_contem(abertura, f"In {local}"),
            f"{onde}: a abertura precisa dizer `In {local}`")
    _exigir(_contem(abertura, regra),
            f"{onde}: a abertura precisa dizer a regra")
    if variantes["abertura"] == "serie":
        _exigir("who is it tonight?" in _normalizar(abertura)[:95],
                f"{onde}: abertura serie precisa apresentar `Who is it tonight?`")
    else:
        _exigir("?" not in re.split(r"[.!—]", abertura, maxsplit=1)[0],
                f"{onde}: abertura direta nao comeca com pergunta")

    if variantes["pessoa"] == "segunda":
        for beat in ("abertura", "lore", "encontro", "fuga", "fecho"):
            _exigir(_contem_palavra(textos[beat], "you"),
                    f"{onde}: pessoa segunda exige `you` em `{beat}`")
    else:
        for beat in ("lore", "encontro"):
            _exigir(_contem_palavra(textos[beat], "i"),
                    f"{onde}: pessoa primeira exige `I` em `{beat}`")

    _exigir(_contem_palavra(textos["encontro"], "voice"),
            f"{onde}: o encontro precisa da voz imitada")
    fecho = textos["fecho"]
    _exigir("?" not in fecho, f"{onde}: o fecho nao pode ser pergunta")
    _exigir(_contem(fecho, "today"), f"{onde}: o fecho precisa voltar a `today`")
    _exigir(len(fecho.split()) <= 30, f"{onde}: o fecho precisa ser curto")


def validar_roteiro(roteiro: dict) -> dict:
    """Valida o piloto inteiro e devolve um resumo; ValueError se quebrar."""
    _exigir(isinstance(roteiro, dict), "roteiro precisa ser um objeto JSON")
    formato_id = roteiro.get("formato")
    _exigir(isinstance(formato_id, str) and formato_id in FORMATOS,
            f"formato {formato_id!r} invalido; use um de {FORMATOS_VALIDOS}")
    formato = FORMATOS[formato_id]
    template_id = formato["template"]
    _exigir(roteiro.get("template") == template_id,
            f"{formato_id}: `template` deve ser {template_id!r}")
    template = registro.obter(template_id)
    _exigir(len(formato["beats"]) == len(template.batidas),
            f"{formato_id}: batidas do piloto nao batem com o catalogo")

    _texto(roteiro, "titulo", formato_id)
    variantes = _validar_variantes(roteiro, formato, formato_id)
    _validar_falas(roteiro, formato)

    if formato_id in ("r1", "r5"):
        _validar_sobreviva(roteiro, variantes, formato_id)
    elif formato_id == "r2":
        _validar_top5(roteiro, variantes, formato_id)
    elif formato_id == "r3":
        _validar_duelo(roteiro, formato_id)
    else:
        _validar_pesadelo(roteiro, variantes, formato_id)

    estimada = _validar_duracao(roteiro, template_id)
    from dramamuse import abertura, modelado
    dados = _abertura_e_cenas(roteiro)
    erros = (abertura.checar_abertura(dados, exigir_gancho_tela=True)
             + abertura.checar_gancho_forte(dados)
             + abertura.problemas_abertura_piloto(dados))
    problema = modelado.problema_capa_frase_inteira(dados["gancho_tela"]["texto"])
    if problema:
        erros.append(problema)
    if erros:
        raise ValueError(f"{formato_id}: abertura inválida: {erros}")
    return {
        "formato": formato_id,
        "template": template_id,
        "variantes": variantes,
        "palavras": contar_palavras(roteiro),
        "duracao_estimada_s": round(estimada, 3),
        "duracao_alvo_s": list(template.duracao_s or ()),
    }


def validar_arquivo(caminho: str | Path) -> dict:
    roteiro = carregar_roteiro(caminho)
    return {"arquivo": str(caminho), **validar_roteiro(roteiro)}


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", texto.casefold()).strip("-")


def _cenas(roteiro: dict) -> list[dict]:
    from dramamuse.contrato import EN_FOLCLORE
    from dramamuse.estilo_xilogravura import ESTILO

    partes = [(fala["beat"], texto.strip()) for fala in roteiro["falas"]
              for texto in fala["texto"].splitlines() if texto.strip()]
    # A pergunta curta divide a última cena com a frase que prepara a resposta.
    # As batidas editoriais em falas permanecem intactas.
    if len(partes) >= 2 and partes[-1][0] == "fecho":
        from dramamuse import render
        ppm = registro.palavras_por_minuto(roteiro["variantes"])
        piso = math.ceil(2 * render.TOMADA_MIN_FRAMES / render.FPS * ppm / 60)
        beat, anterior = partes[-2]
        fecho = partes[-1][1]
        if len(fecho.split()) < piso:
            frases = re.split(r"(?<=[.!?])\s+", anterior)
            while len(frases) > 1 and len(fecho.split()) < piso:
                fecho = frases.pop() + " " + fecho
            _exigir(min(len(" ".join(frases).split()), len(fecho.split())) >= piso,
                    "fecho curto demais para duas tomadas por cena")
            partes[-2:] = [(beat, " ".join(frases)), ("fecho", fecho)]
    planos = roteiro.get("planos")
    minimo, maximo = EN_FOLCLORE.cenas
    _exigir(minimo <= len(partes) <= maximo,
            f"separe a narração em {minimo} a {maximo} cenas usando quebras de linha")
    _exigir(isinstance(planos, list) and len(planos) == len(partes),
            "forneça um par de planos por cena")
    cenas = []
    for numero, ((beat, fala), par) in enumerate(zip(partes, planos, strict=False), 1):
        _exigir(isinstance(par, list) and len(par) == 2
                and all(isinstance(item, str) and item.strip() for item in par),
                f"cena {numero} exige dois planos descritos")
        imagens = [{"ancora": i / 2, "descricao": f"{ESTILO} {descricao}",
                    "enquadramento": ("medium shot", "close-up")[i], "personagens": ""}
                   for i, descricao in enumerate(par)]
        cenas.append({"fala": fala, "beat": beat, "imagens": imagens,
                      "estilo_voz": ("suspense" if roteiro["formato"] == "r2" and numero == 5
                                     else "measured suspense")})
    return cenas


def _abertura_e_cenas(roteiro: dict) -> dict:
    cenas = _cenas(roteiro)
    return {"cenas": cenas, "titulo": roteiro["titulo"],
            "gancho_tela": {"texto": _texto(roteiro, "gancho_tela"),
                            "imagem_frame0": cenas[0]["imagens"][0]["descricao"]}}


def montar_roteiro_json(roteiro: dict, origem: str = "") -> dict:
    """Roteiro no formato lido pelo repositorio (`cenas`, `roteiro_template`)."""
    resumo = validar_roteiro(roteiro)
    template = registro.obter(resumo["template"])
    falas = [dict(fala) for fala in roteiro["falas"]]
    dados = {
        "id": f"piloto-{resumo['formato']}-{_slug(roteiro['titulo'])}",
        "titulo_post": roteiro["titulo"],
        "descricao": roteiro.get("descricao") or roteiro["titulo"],
        "modo": "inventado",
        "roteiro_template": {
            "template": template.id,
            "versao": template.versao,
            "variantes": resumo["variantes"],
        },
        **_abertura_e_cenas(roteiro),
        "humor_bgm": "noturno_neutro",
        "metadados": {"titulo_post": roteiro["titulo"], "descricao": roteiro.get("descricao") or roteiro["titulo"],
                      "hashtags": ["#folklore", "#horror", "#shorts"],
                      "comentario_fixado": roteiro.get("comentario_fixado") or "Which detail gave it away?"},
        "falas": falas,
        "palavras": resumo["palavras"],
        "duracao_estimada_s": resumo["duracao_estimada_s"],
        "piloto": {
            "formato": resumo["formato"],
            "arquivo": origem or None,
            "palavras_por_minuto": registro.palavras_por_minuto(resumo["variantes"]),
            "duracao_alvo_s": resumo["duracao_alvo_s"],
        },
    }
    for chave in ("criatura", "local", "pais", "sinal", "ordem", "duelo",
                  "veredito", "regra", "quem", "cards"):
        if chave in roteiro:
            dados[chave] = roteiro[chave]
    return dados


def exportar(roteiro: dict, saida: str | Path, origem: str = "") -> Path:
    """Grava `roteiro.json`; `saida` pode ser a pasta ou o arquivo .json."""
    destino = Path(saida)
    from dramamuse import pipeline
    from dramamuse.artifacts import DONOS

    dados = montar_roteiro_json(roteiro, origem)
    if destino.suffix.lower() not in (".json", ".md"):
        return Path(pipeline.gravar_roteiro(str(destino), dados))
    if destino.name == "roteiro.json":
        return Path(pipeline.gravar_roteiro(str(destino.parent), dados))
    _exigir(destino.name not in DONOS, "nome reservado para artefato do episódio")
    destino.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(dados, ensure_ascii=False, indent=2)
    if destino.suffix.lower() == ".md":
        texto = f"```json\n{texto}\n```"
    destino.write_text(texto + "\n", encoding="utf-8")
    return destino


def _resumo_catalogo() -> list[dict]:
    saida = []
    for formato_id, formato in FORMATOS.items():
        template = registro.obter(formato["template"])
        saida.append({
            "formato": formato_id,
            "template": template.id,
            "nome": template.nome,
            "status": template.status,
            "versao": template.versao,
            "duracao_s": list(template.duracao_s or ()),
            "batidas": list(formato["beats"]),
            "falas": list(formato["falas"]),
            "variantes": {slot: list(opcoes)
                          for slot, opcoes in formato["variantes"].items()},
        })
    return saida


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Valida e exporta os roteiros-piloto R1-R5 (offline).")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("catalogo", help="mostra formatos, batidas e variantes")

    validar = sub.add_parser("validar", help="valida um ou mais roteiros")
    validar.add_argument("roteiros", nargs="+")

    exportar_cmd = sub.add_parser(
        "exportar", help="exporta um roteiro.json utilizavel pelo repositorio")
    exportar_cmd.add_argument("roteiro")
    exportar_cmd.add_argument("--saida", required=True,
                              help="pasta, arquivo .json ou .md para --avulso")

    args = parser.parse_args(argv)
    try:
        if args.comando == "catalogo":
            print(json.dumps(_resumo_catalogo(), ensure_ascii=False, indent=2))
            return 0
        if args.comando == "validar":
            resumos = [validar_arquivo(caminho) for caminho in args.roteiros]
            print(json.dumps(resumos, ensure_ascii=False, indent=2))
            return 0
        roteiro = carregar_roteiro(args.roteiro)
        destino = exportar(roteiro, args.saida, origem=str(args.roteiro))
        resumo = validar_roteiro(roteiro)
        print(json.dumps({"roteiro_json": str(destino), **resumo},
                         ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as erro:
        print(f"erro: {erro}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
