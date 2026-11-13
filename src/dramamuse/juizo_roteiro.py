"""Os tres juizes do roteiro e a reescrita guiada, num lugar so.

Codigo compartilhado entre dois consumidores que fazem a mesma pergunta ("este
roteiro do episodio passa?"):

- `scripts/julgar_temporada.py`, que julga o lote E16-E30 de uma vez e escreve a
  tabela para o Jarvis revisar;
- `dramamuse.auto_proximo`, que no job escolhe um episodio nao-produzido e so o
  marca `proximo` quando ele passa.

Nada aqui publica, gera imagem, fala TTS ou escreve em pasta lida: julgar e
reescrever. O render e passo separado do pipeline.

Um PASS exige os tres juizes: determinista (`juizes.julgar_episodio`), ligacao
com o capitulo anterior (`juizes.julgar_ligacao`) e o juiz LLM
(`juizes_llm.julgar_episodio`). Falha de chamada do LLM nao derruba o processo:
vira `erro` com o tipo da excecao (nunca o corpo, que pode carregar chave).

Esse PASS e PRE-FILTRO de roteiro, nao autorizacao de publicacao. A trava final
continua no `--verificar`, que consulta o registro dos tres juizes cegos do
segundo cerebro (`aprovacao_juizes`): 3 modelos distintos, media >= 8,5 e zero
contradicao de canone.
"""
from __future__ import annotations

import copy
import glob
import json
import math
import os
import re
import unicodedata
from typing import Callable

from . import fabrica, fabrica_roteiros, juizes, juizes_llm

# O mesmo teto de problemas que vai para o prompt de reescrita.
MAX_PROBLEMAS_NO_PROMPT = 20
# Assinatura de `completar` (o `llm.completar` real ou o falso dos testes).
Completar = Callable[[list[dict]], str]

# --- registro da aprovacao dos juizes cegos ----------------------------------
# A regra do fluxo pede tres juizes cegos, de modelos distintos, media >= 8,5 e
# zero contradicao de canone. O registro mora no segundo cerebro, em duas formas
# aceitas (a primeira que existir decide):
#
#   <cerebro>/projetos/canais/arquivo-sombrio/s01/juizes-s01.md
#       tabela `episodio | juiz_a | juiz_b | juiz_c | media | contradicoes | veredito`
#       (o preambulo deve nomear os modelos: `a=..., b=..., c=...`)
#   <cerebro>/projetos/canais/arquivo-sombrio/s01/juizes/<ep>.json
#       {"modelos": [3 distintos], "notas": [3], "media": 8.5,
#        "contradicoes_canone": 0, "veredito": "aprovado"}
#
# O caminho do cerebro e `RV_CEREBRO`; sem a env, o clone padrao do segundo
# cerebro. Ausencia de registro REPROVA: nao existe aprovacao implicita.
VARIAVEL_CEREBRO = "RV_CEREBRO"
CEREBRO_PADRAO = "/projetos/hermes-work/segundo-cerebro"
RELATIVO_S01 = ("projetos", "canais", "arquivo-sombrio", "s01")
ARQUIVO_JUIZES = "juizes-s01.md"
PASTA_JUIZES = "juizes"
MEDIA_MINIMA = 8.5
NOTA_MINIMA, NOTA_MAXIMA = 0.0, 10.0
EPISODIO = re.compile(r"s\d{2}e\d{2}")


def id_de(numero: int | str) -> str:
    return f"s01e{int(numero):02d}"


def _parece_pasta_s01(pasta: str) -> bool:
    """Temporada ja resolvida: nome `s01` ou artefatos tipicos da pasta."""
    if os.path.basename(os.path.normpath(pasta)).casefold() == "s01":
        return True
    if not os.path.isdir(pasta):
        return False
    return (
        os.path.isfile(os.path.join(pasta, ARQUIVO_JUIZES))
        or os.path.isdir(os.path.join(pasta, PASTA_JUIZES))
        or os.path.isfile(os.path.join(pasta, "canon.md"))
    )


def _resolver_s01(raiz: str) -> str:
    # A lane no PC monta em `.../dramamuse-lane-*/temporada` (basename != s01)
    # com juizes-s01.md la dentro; nao concatenar RELATIVO_S01 nesse caso.
    if _parece_pasta_s01(raiz):
        return raiz
    return os.path.join(raiz, *RELATIVO_S01)


def pasta_s01() -> str:
    """Pasta `s01` do segundo cerebro.

    Ordem: `RV_CEREBRO`, `DRAMAMUSE_TEMPORADA`, padrao da VPS. Se o path
    apontado nao existir no disco, tenta o proximo: a lane local monta a
    temporada em outro lugar e o padrao `/projetos/...` nao existe no PC;
    sem isso o `--verificar` fora da sandbox dizia "sem registro" com o
    `juizes-s01.md` presente na temporada montada.
    """
    candidatos: list[str] = []
    for var in (VARIAVEL_CEREBRO, "DRAMAMUSE_TEMPORADA"):
        valor = (os.environ.get(var) or "").strip()
        if valor:
            candidatos.append(valor)
    candidatos.append(CEREBRO_PADRAO)
    resolvidos = [_resolver_s01(c) for c in candidatos]
    for pasta in resolvidos:
        if os.path.isdir(pasta):
            return pasta
    return resolvidos[0]


def _normalizar_ep(ep) -> str:
    texto = str(ep or "").strip().casefold()
    achado = EPISODIO.search(texto)
    if achado:
        return achado.group(0)
    if texto.isdigit():
        return id_de(texto)
    return ""


def _chave(texto) -> str:
    normal = unicodedata.normalize("NFKD", str(texto or "").casefold())
    return "".join(c for c in normal if not unicodedata.combining(c)).strip()


def _nota(valor) -> float | None:
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        numero = float(str(valor).replace("*", "").replace("`", "").replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numero) or not NOTA_MINIMA <= numero <= NOTA_MAXIMA:
        return None
    return numero


def _inteiro(valor) -> int | None:
    if isinstance(valor, bool) or valor is None:
        return None
    texto = str(valor).replace("*", "").replace("`", "").strip()
    try:
        return int(texto)
    except ValueError:
        return None


def _modelos_distintos(modelos) -> tuple[list[str] | None, str | None]:
    if not isinstance(modelos, (list, tuple)):
        return None, "modelos ausentes (esperado 3 distintos)"
    nomes = [str(nome).strip() for nome in modelos if str(nome or "").strip()]
    if len(nomes) != 3:
        return None, f"{len(nomes)} modelos (esperado 3 distintos)"
    distintos = {nome.casefold() for nome in nomes}
    if len(distintos) != 3:
        return None, f"{len(distintos)} modelos distintos (esperado 3)"
    return nomes, None


def _media(notas: list[float], informada) -> tuple[float | None, str | None]:
    calculada = sum(notas) / len(notas)
    if informada is None or not str(informada).strip():
        media = calculada
    else:
        informada_nota = _nota(informada)
        if informada_nota is None:
            return None, f"media invalida: {informada!r}"
        media = informada_nota
        # A tabela arredonda a media em duas casas; o resto e erro de registro.
        if abs(media - calculada) > 0.06:
            return None, f"media {media:.2f} nao confere com as notas ({calculada:.2f})"
    if min(media, calculada) < MEDIA_MINIMA:
        return None, f"media {calculada:.2f} < {MEDIA_MINIMA:.1f}"
    return media, None


def _veredito_reprova(dado: dict) -> bool:
    veredito = _chave(dado.get("veredito"))
    return bool(veredito) and "reprov" in veredito


def _aprovacao_do_json(ep: str) -> tuple[bool, str] | None:
    caminho = os.path.join(pasta_s01(), PASTA_JUIZES, f"{ep}.json")
    if not os.path.isfile(caminho):
        return None
    rotulo = f"{PASTA_JUIZES}/{ep}.json"
    try:
        with open(caminho, encoding="utf-8") as f:
            dado = json.load(f)
    except (OSError, ValueError) as exc:
        return False, f"{rotulo}: registro ilegivel ({type(exc).__name__})"
    if not isinstance(dado, dict):
        return False, f"{rotulo}: registro invalido (esperado objeto JSON)"
    nomes, erro = _modelos_distintos(dado.get("modelos"))
    if erro:
        return False, f"{rotulo}: {erro}"
    notas = dado.get("notas")
    if not isinstance(notas, (list, tuple)) or len(notas) != 3:
        quantidade = len(notas) if isinstance(notas, (list, tuple)) else 0
        return False, f"{rotulo}: {quantidade} notas (esperado 3, uma por modelo)"
    valores: list[float] = []
    for nota in notas:
        valor = _nota(nota)
        if valor is None:
            return False, f"{rotulo}: nota invalida (esperado 3 notas de 0 a 10)"
        valores.append(valor)
    media, erro = _media(valores, dado.get("media"))
    if erro:
        return False, f"{rotulo}: {erro}"
    contradicoes = _inteiro(dado.get("contradicoes_canone"))
    if contradicoes is None:
        return False, f"{rotulo}: contradicoes_canone invalido"
    if contradicoes != 0:
        return False, f"{rotulo}: {contradicoes} contradicao(oes) de canone (esperado 0)"
    if _veredito_reprova(dado):
        return False, f"{rotulo}: veredito {dado.get('veredito')!r}"
    return True, (f"{rotulo}: 3 modelos distintos; media {media:.2f}; "
                  "0 contradicoes")


def _celulas_tabela(linha: str) -> list[str]:
    return [celula.strip() for celula in linha.strip().strip("|").split("|")]


def _separador_tabela(celulas: list[str]) -> bool:
    return bool(celulas) and all(celula and set(celula) <= set("-: ")
                                 for celula in celulas)


def _modelos_do_preambulo(linhas: list[str]) -> dict[str, str]:
    """`a=modelo, b=modelo, c=modelo` declarados antes da tabela."""
    modelos: dict[str, str] = {}
    for linha in linhas:
        if "juiz" not in _chave(linha):
            continue
        for chave, nome in re.findall(r"(?<![\w-])([abc])\s*=\s*([^,;)]+)", linha,
                                      re.IGNORECASE):
            nome = " ".join(nome.split())
            if nome:
                modelos.setdefault(chave.casefold(), nome)
    return modelos


def _aprovacao_da_tabela(ep: str) -> tuple[bool, str] | None:
    caminho = os.path.join(pasta_s01(), ARQUIVO_JUIZES)
    if not os.path.isfile(caminho):
        return None
    rotulo = ARQUIVO_JUIZES
    try:
        with open(caminho, encoding="utf-8") as f:
            linhas = f.read().splitlines()
    except OSError as exc:
        return False, f"{rotulo}: registro ilegivel ({type(exc).__name__})"

    cabecalho: list[str] | None = None
    inicio = 0
    for indice, linha in enumerate(linhas):
        if not linha.strip().startswith("|"):
            continue
        nomes = [_chave(celula) for celula in _celulas_tabela(linha)]
        if "episodio" in nomes and "juiz_a" in nomes:
            cabecalho, inicio = nomes, indice
            break
    if cabecalho is None:
        return False, f"{rotulo}: tabela sem cabecalho episodio/juiz_a"
    for coluna in ("juiz_b", "juiz_c", "contradicoes"):
        if coluna not in cabecalho:
            return False, f"{rotulo}: tabela sem coluna {coluna}"

    modelos = _modelos_do_preambulo(linhas[:inicio])
    if not modelos:
        return False, f"{rotulo}: modelos ausentes (esperado 3 distintos)"
    if modelos:
        nomes_modelos = [str(modelos.get(chave) or "") for chave in "abc"]
        if not all(nomes_modelos):
            return False, (f"{rotulo}: {sum(1 for nome in nomes_modelos if nome)} "
                           "modelos (esperado 3 distintos)")
        if len({nome.casefold() for nome in nomes_modelos}) != 3:
            return False, f"{rotulo}: modelos repetidos (esperado 3 distintos)"

    idx_ep = cabecalho.index("episodio")
    registros = [_celulas_tabela(linha) for linha in linhas[inicio + 1:]
                 if linha.strip().startswith("|")]
    if sum(idx_ep < len(celulas) and _normalizar_ep(celulas[idx_ep]) == ep
           for celulas in registros) > 1:
        return False, f"{rotulo}: episodio repetido na tabela: {ep}"

    for linha in linhas[inicio + 1:]:
        if not linha.strip().startswith("|"):
            continue
        celulas = _celulas_tabela(linha)
        if _separador_tabela(celulas):
            continue
        idx_ep = cabecalho.index("episodio")
        if idx_ep >= len(celulas) or _normalizar_ep(celulas[idx_ep]) != ep:
            continue
        notas: list[float] = []
        for coluna in ("juiz_a", "juiz_b", "juiz_c"):
            indice = cabecalho.index(coluna)
            valor = celulas[indice] if indice < len(celulas) else ""
            nota = _nota(valor)
            if nota is None:
                return False, (f"{rotulo}: {coluna} sem nota valida ({valor!r}); "
                               "esperado 3 modelos distintos")
            notas.append(nota)
        idx_media = cabecalho.index("media") if "media" in cabecalho else None
        informada = (celulas[idx_media]
                     if idx_media is not None and idx_media < len(celulas) else None)
        media, erro = _media(notas, informada)
        if erro:
            return False, f"{rotulo}: {erro}"
        idx_contra = cabecalho.index("contradicoes")
        bruto = celulas[idx_contra] if idx_contra < len(celulas) else ""
        contradicoes = _inteiro(bruto)
        if contradicoes is None:
            return False, f"{rotulo}: contradicoes invalidas ({bruto!r})"
        if contradicoes != 0:
            return False, (f"{rotulo}: {contradicoes} contradicao(oes) de canone "
                           "(esperado 0)")
        if "veredito" in cabecalho:
            idx_veredito = cabecalho.index("veredito")
            veredito = (celulas[idx_veredito]
                        if idx_veredito < len(celulas) else "")
            if "reprov" in _chave(veredito):
                return False, f"{rotulo}: veredito {veredito!r}"
        return True, (f"{rotulo}: 3 juizes"
                      + (" (modelos nomeados)" if modelos else "")
                      + f"; media {media:.2f}; 0 contradicoes")
    return False, f"{rotulo}: sem registro de aprovacao para {ep}"


def aprovacao_juizes(ep: str) -> tuple[bool, str]:
    """(ok, motivo) do registro de aprovacao dos 3 juizes cegos de `ep`.

    Aprova so com 3 modelos distintos, as 3 notas de 0 a 10, media >= 8,5 e
    zero contradicao de canone. JSON por episodio vence a tabela da temporada;
    registro ausente ou ilegivel reprova (nunca ha aprovacao implicita).
    """
    normalizado = _normalizar_ep(ep)
    if not normalizado:
        return False, f"episodio invalido para consultar a aprovacao: {ep!r}"
    for fonte in (_aprovacao_do_json, _aprovacao_da_tabela):
        resultado = fonte(normalizado)
        if resultado is not None:
            return resultado
    return False, (f"sem registro de aprovacao de {normalizado} em "
                   f"{pasta_s01()} (nem {PASTA_JUIZES}/{normalizado}.json nem "
                   f"{ARQUIVO_JUIZES})")


def _familia_avulso(nome: str) -> str:
    aliases = {"openai": "openai", "gpt": "openai", "o1": "openai", "o3": "openai",
               "grok": "xai", "xai": "xai", "claude": "anthropic", "anthropic": "anthropic",
               "gemini": "google", "google": "google", "deepseek": "deepseek",
               "glm": "glm", "minimax": "minimax"}
    partes = re.split(r"[-_./ :]+", nome.casefold())
    encontradas = {aliases[p] for p in partes if p in aliases}
    return next(iter(encontradas)) if len(encontradas) == 1 else ""


def aprovacao_avulso(ep: str, pasta: str) -> tuple[bool, str]:
    """Consulta o registro JSON de um episodio independente, falhando fechado."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", ep):
        return False, "id de episodio avulso invalido"
    caminho = os.path.join(pasta, PASTA_JUIZES, f"{ep}.json")
    if not os.path.isfile(caminho):
        consolidado = os.path.join(pasta, PASTA_JUIZES, f"{ep}.md")
        if os.path.isfile(consolidado):
            return _aprovacao_avulso_consolidado(consolidado)
        return _aprovacao_avulso_markdown(ep, pasta)
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            dado = json.load(arquivo)
    except (OSError, ValueError):
        return False, "registro de juizes avulsos ausente ou ilegivel"
    return _validar_avulso(dado)


def _validar_avulso(dado) -> tuple[bool, str]:
    if not isinstance(dado, dict):
        return False, "registro de juizes avulsos invalido"
    nomes, erro_modelos = _modelos_distintos(dado.get("modelos"))
    if erro_modelos or nomes is None:
        return False, erro_modelos or "modelos invalidos"
    familias = [_familia_avulso(nome) for nome in nomes]
    if not all(familias) or len(set(familias)) != 3:
        return False, "esperadas 3 familias diferentes"
    notas = dado.get("notas")
    if not isinstance(notas, list) or len(notas) != 3:
        return False, "esperadas 3 notas"
    valores = [_nota(nota) for nota in notas]
    if any(valor is None or valor < 8 for valor in valores):
        return False, "nota invalida ou abaixo de 8"
    validas = [valor for valor in valores if valor is not None]
    media, erro_media = _media(validas, dado.get("media"))
    if erro_media:
        return False, erro_media
    if _inteiro(dado.get("contradicoes_internas")) != 0:
        return False, "contradicoes internas ausentes ou diferentes de zero"
    if _veredito_reprova(dado):
        return False, "veredito reprovado"
    return True, f"3 familias; media {media:.2f}; 0 contradicoes internas"



def _aprovacao_avulso_consolidado(caminho: str) -> tuple[bool, str]:
    """Aceita bloco JSON consolidado ou tabela modelo/nota e contradicoes explicitas."""
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            texto = arquivo.read()
        bloco = re.search(r"```json\s*\n(.*?)\n```", texto, re.DOTALL | re.IGNORECASE)
        if bloco:
            return _validar_avulso(json.loads(bloco.group(1)))
        linhas = [linha.strip().strip("|").split("|") for linha in texto.splitlines()
                  if linha.strip().startswith("|")]
        cabecalho = next((i for i, linha in enumerate(linhas)
                          if len(linha) == 2 and linha[0].strip().casefold() in ("modelo", "juiz")
                          and linha[1].strip().casefold() == "nota"), None)
        contradicoes = re.search(r"(?im)^\s*(?:[-*]\s*)?contradi(?:coes|ções)(?:\s+internas)?\s*:\s*(\d+)\s*$", texto)
        if cabecalho is None or contradicoes is None:
            return False, "tabela ou contradicoes ausentes"
        dados = [linha for linha in linhas[cabecalho + 1:]
                 if len(linha) == 2 and not re.fullmatch(r"[-: ]+", linha[0])]
        return _validar_avulso({"modelos": [linha[0].strip() for linha in dados],
                                "notas": [linha[1].strip() for linha in dados],
                                "contradicoes_internas": int(contradicoes.group(1))})
    except (OSError, ValueError, TypeError):
        return False, "registro consolidado ilegivel"

def _aprovacao_avulso_markdown(ep: str, pasta: str) -> tuple[bool, str]:
    arquivos: dict[int, list[str]] = {}
    for caminho in glob.glob(os.path.join(pasta, PASTA_JUIZES, f"{ep}-*-r*.md")):
        match = re.fullmatch(re.escape(ep) + r"-([a-zA-Z0-9_-]+)-r(\d+)\.md", os.path.basename(caminho))
        if match:
            arquivos.setdefault(int(match.group(2)), []).append(caminho)
    if not arquivos:
        return False, "registro de juizes avulsos ausente"
    caminhos = arquivos[max(arquivos)]
    if len(caminhos) != 3:
        return False, "ultima rodada precisa de 3 juizes"
    familias = set()
    medias = []
    for caminho in caminhos:
        try:
            with open(caminho, encoding="utf-8") as arquivo:
                texto = arquivo.read()
            bloco = re.search(r"```json\s*\n(.*?)\n```", texto, re.DOTALL | re.IGNORECASE)
            dado = json.loads(bloco.group(1)) if bloco else None
        except (OSError, ValueError):
            return False, "parecer ilegivel"
        if not isinstance(dado, dict) or dado.get("episodio") != ep:
            return False, "parecer de episodio invalido"
        familia = os.path.basename(caminho)[len(ep) + 1:].rsplit("-r", 1)[0].casefold()
        familia = _familia_avulso(familia)
        if not familia:
            return False, "familia de juiz desconhecida"
        familias.add(familia)
        notas = dado.get("notas")
        if not isinstance(notas, dict) or not notas:
            return False, "notas ausentes"
        valores = [_nota(nota) for nota in notas.values()]
        if any(n is None or n < 8 for n in valores):
            return False, "nota invalida ou abaixo de 8"
        if dado.get("contradicoes") != []:
            return False, "contradicoes internas ausentes ou diferentes de zero"
        validas = [n for n in valores if n is not None]
        medias.append(sum(validas) / len(validas))
    if len(familias) != 3:
        return False, "esperadas 3 familias diferentes"
    media, erro = _media(medias, None)
    return (False, erro) if erro else (True, f"3 familias; media {media:.2f}; 0 contradicoes internas")


# --- leitura (nunca escreve nas pastas lidas) ---------------------------------

def ler_texto(caminho: str) -> str | None:
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def json_do_arquivo(caminho: str) -> dict | None:
    """Roteiro JSON do arquivo, com cenas faladas; qualquer outra coisa e None."""
    texto = ler_texto(caminho)
    if texto is None:
        return None
    try:
        dado = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(dado, dict):
        return None
    cenas = dado.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        return None
    if not all(isinstance(c, dict) and str(c.get("fala") or "").strip()
               for c in cenas):
        return None
    return dado


def arquivo_do_episodio(n: int, pastas: list[str]) -> tuple[dict | None, str | None, str | None]:
    """(roteiro, caminho, tipo) do primeiro arquivo que render; JSON antes do md."""
    nome_json = f"{id_de(n)}.json"
    for pasta in pastas:
        for relativo in (nome_json, os.path.join("roteiros", nome_json)):
            caminho = os.path.join(pasta, relativo)
            if not os.path.isfile(caminho):
                continue
            dado = json_do_arquivo(caminho)
            if dado is not None:
                return dado, caminho, "JSON"
    nome_md = f"{id_de(n)}.md"
    for pasta in pastas:
        caminho = os.path.join(pasta, nome_md)
        if not os.path.isfile(caminho):
            continue
        texto = ler_texto(caminho)
        if texto is None:
            continue
        dado = fabrica.roteiro_dos_gates(texto)
        if dado is not None:
            return dado, caminho, "secao Roteiro dos gates"
    return None, None, None


def completar_escolhas(roteiro: dict, n: int, ficha: dict) -> bool:
    """Completa `escolhas_criativas` da fabrica so se o texto for o mesmo.

    Artefatos anteriores a esta leva nao declaram as escolhas; quando o roteiro
    carregado e literalmente o autorado (falas e campos do episodio iguais), o
    dict da fabrica descreve aquele texto e pode ser usado. Nenhuma fala muda.
    """
    atual = roteiro.get("escolhas_criativas")
    if isinstance(atual, dict) and atual:
        return False
    try:
        autorado = fabrica_roteiros.roteiro(n, ficha)
    except (KeyError, TypeError, ValueError):
        return False
    campos = ("id", "episodio", "titulo", "criatura", "estrutura", "local",
              "reviravolta", "loop_fim_inicio", "abre_do_anterior",
              "fio_que_avanca", "gancho_proximo")
    if juizes._narracao(autorado) != juizes._narracao(roteiro):
        return False
    if any(autorado.get(c) != roteiro.get(c) for c in campos):
        return False
    escolhas = autorado.get("escolhas_criativas")
    if not isinstance(escolhas, dict) or not escolhas:
        return False
    roteiro["escolhas_criativas"] = copy.deepcopy(escolhas)
    return True


def ultimas_frases(texto: str, quantas: int = 2) -> str:
    """Ultimas `quantas` frases do texto (o gancho falado do fim do episodio)."""
    frases = [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(texto or ""))
              if s.strip()]
    return " ".join(frases[-quantas:]) if frases else ""


# --- juizes -------------------------------------------------------------------

def erro(exc: BaseException) -> dict:
    """Resultado de juiz que estourou: so o tipo, nunca o corpo (pode ter chave)."""
    nome = type(exc).__name__
    return {"ok": False, "notas": [], "problemas": [f"erro de chamada: {nome}"],
            "erro": nome}


def combinar(*juizos: dict) -> dict:
    notas: list[dict] = []
    problemas: list[str] = []
    for juizo in juizos:
        notas.extend(juizo.get("notas") or [])
        problemas.extend(juizo.get("problemas") or [])
    return {"ok": all(bool(j.get("ok")) for j in juizos),
            "notas": notas, "problemas": problemas}


def julgar(roteiro: dict, anterior_texto: str, anterior_roteiro: dict | None,
           seguinte: dict | None, aceitos: list[dict], ficha: dict,
           numero: int, *, completar: Completar | None = None,
           ct=None) -> tuple[dict, dict, dict]:
    """Os tres juizes do episodio; excecao vira resultado com o tipo do erro.

    `ct` acompanha o juiz deterministico: o corpus autorado congelado
    (`fabrica_roteiros.CONTRATO_DO_CORPUS`) passa o contrato dele; roteiro novo
    ou aprovado usa o vigente (`contrato.EN_FOLCLORE`).
    """
    try:
        det = juizes.julgar_episodio(roteiro, anterior_texto, ficha, ct=ct)
    except Exception as exc:  # deterministico nao deve estourar; nao derruba o lote
        det = erro(exc)
    try:
        ligacao = juizes.julgar_ligacao(anterior_roteiro, roteiro)
    except Exception as exc:
        ligacao = erro(exc)
    if numero == 16 and isinstance(seguinte, dict):
        # E15 -> E16 (backward) e E16 -> E17 (forward): o E16 fecha o elo dos dois.
        try:
            ligacao = combinar(ligacao, juizes.julgar_ligacao(roteiro, seguinte))
        except Exception as exc:
            ligacao = combinar(ligacao, erro(exc))
    anterior_llm = (anterior_roteiro if numero > 16
                    and isinstance(anterior_roteiro, dict) else anterior_texto)
    try:
        llm = juizes_llm.julgar_episodio(
            roteiro, anterior=anterior_llm, seguinte=seguinte,
            anteriores=list(aceitos[-5:]) or None, completar=completar)
    except Exception as exc:
        llm = erro(exc)
    return det, ligacao, llm


def passa(det: dict, ligacao: dict, llm: dict) -> bool:
    return bool(det.get("ok") and ligacao.get("ok") and llm.get("ok"))


def problemas_para_prompt(det: dict, ligacao: dict, llm: dict) -> list[str]:
    vistos: list[str] = []
    for juizo in (det, ligacao, llm):
        for problema in juizo.get("problemas") or []:
            texto = str(problema)
            if texto not in vistos:
                vistos.append(texto)
    return vistos[:MAX_PROBLEMAS_NO_PROMPT]


def reescrever(roteiro: dict, problemas: list[str], *,
               completar: Completar | None = None) -> tuple[dict, str | None]:
    """Reescrita guiada; devolve (roteiro, tipo do erro ou None)."""
    try:
        novo = juizes_llm.reescrever_guiado(roteiro, problemas, completar=completar)
    except Exception as exc:
        return roteiro, type(exc).__name__
    if not isinstance(novo, dict) or not novo.get("cenas"):
        return roteiro, "resposta vazia"
    for campo in ("id", "episodio"):
        if roteiro.get(campo) is not None and novo.get(campo) != roteiro.get(campo):
            novo[campo] = roteiro[campo]  # metadado do episodio nao muda na reescrita
    return novo, None


def aprovar(roteiro: dict, *, anterior_texto: str,
            anterior_roteiro: dict | None, seguinte: dict | None,
            aceitos: list[dict], ficha: dict, numero: int,
            max_reescritas: int = 0, completar: Completar | None = None,
            aviso: Callable[[int, int], None] | None = None,
            ct=None) -> dict:
    """Pre-filtro do roteiro: julga e, se reprovar, reescreve ate `max_reescritas`.

    Devolve o roteiro final (o original quando nada passou), os tres juizos, a
    contagem de reescritas e o tipo do erro de chamada, se houve. Erro de LLM
    para o loop na hora: repetir a chamada que estourou nao melhora o texto.

    PASS aqui NAO autoriza publicacao: e o pre-filtro de roteiro (1 LLM, pisos
    7/6/7). A trava final continua sendo o `--verificar`, com a aprovacao dos 3
    juizes cegos registrada no segundo cerebro (`aprovacao_juizes`).
    """
    det, ligacao, llm = julgar(roteiro, anterior_texto, anterior_roteiro,
                               seguinte, aceitos, ficha, numero,
                               completar=completar, ct=ct)
    regens = 0
    falha = llm.get("erro")
    limite = max(0, int(max_reescritas))
    while not passa(det, ligacao, llm) and regens < limite:
        if llm.get("erro"):
            break  # erro de chamada: registra o tipo e para
        problemas = problemas_para_prompt(det, ligacao, llm)
        regens += 1
        if aviso is not None:
            aviso(regens, limite)
        roteiro, falha = reescrever(roteiro, problemas, completar=completar)
        if falha:
            break
        det, ligacao, llm = julgar(roteiro, anterior_texto, anterior_roteiro,
                                   seguinte, aceitos, ficha, numero,
                                   completar=completar, ct=ct)
        falha = llm.get("erro")
    return {"roteiro": roteiro, "det": det, "ligacao": ligacao, "llm": llm,
            "regens": regens, "pass": passa(det, ligacao, llm), "erro": falha,
            # explicito para nenhum chamador confundir pre-filtro com publicacao
            "pre_filtro": True}
