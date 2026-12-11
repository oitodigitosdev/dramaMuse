"""Adaptador do template T2 "animado" para o pipeline.

O piloto (`scripts/piloto_recortes.py`) consome um "roteiro mínimo" escrito à
mão (`piloto/silbon_minimo.json`): assets com `papel`/`tipo_fundo`/`poses` e
cenas com `fundo`/`presentes`/`momento`. O pipeline, por sua vez, já produz o
`roteiro.json` EN (`titulo` + `cenas[].fala`). Este módulo liga os dois:

- `montar_minimo`: pede ao LLM o roteiro mínimo a partir do roteiro EN,
  valida com `_validar_roteiro_minimo`, exige que a concatenação das falas seja
  a mesma do roteiro EN (dividir uma fala longa em duas cenas é permitido;
  reescrever não) e devolve o mínimo pronto para o piloto;
- `renderizar_animado`: grava `<pasta>/t2/roteiro_minimo.json`, chama
  `executar(...)` do piloto e copia o mp4 de `recortes` para `<pasta>/short.mp4`.

Variáveis de ambiente (usadas sobretudo nos testes/CI):

- `DRAMAMUSE_T2_MASCOTE_DIR` / `DRAMAMUSE_T2_SFX_DIR`: sobrescrevem as pastas
  padrão (`/root/piloto-mascote` e `/root/piloto-sfx/px`) repassadas ao piloto;
- `DRAMAMUSE_T2_SO_PROPS=1`: para no `--so-props` (sem render de vídeo).

Antes de chamar o piloto, `renderizar_animado` aponta `DRAMAMUSE_MUSICA` para a
biblioteca de música do pipeline (a pasta da faixa que o prólogo escolheu), de
onde sai o `musica_faixa` do mínimo; o piloto mixa a mesma trilha e o crédito
registrado é o do pipeline.

O pipeline chama `renderizar_animado` pelo despacho de templates
(`pipeline._render_animado`), depois do roteiro aprovado: o piloto faz a
narracao TTS, as imagens e a legenda proprias do T2.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CAMINHO_PILOTO = RAIZ / "scripts" / "piloto_recortes.py"
CAMINHO_TEMPLATE = RAIZ / "piloto" / "template_animado.json"
CAMINHO_EXEMPLO = RAIZ / "piloto" / "silbon_minimo.json"

ESTILO = "recortes"
PERFIL = "en_folclore"
FORMATO = "minimo"
RENDERER = "remotion_t2"
TEMPLATE_NOME = "animado"
ENV_SO_PROPS = "DRAMAMUSE_T2_SO_PROPS"
ENV_MASCOTE_DIR = "DRAMAMUSE_T2_MASCOTE_DIR"
ENV_SFX_DIR = "DRAMAMUSE_T2_SFX_DIR"


def _carregar_piloto():
    """Importa `scripts/piloto_recortes.py` uma vez (ele já ajusta o sys.path)."""
    nome = "piloto_recortes"
    if nome in sys.modules:
        return sys.modules[nome]
    spec = importlib.util.spec_from_file_location(nome, CAMINHO_PILOTO)
    assert spec and spec.loader, f"não consegui importar {CAMINHO_PILOTO}"
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


PILOTO = _carregar_piloto()

# Valores válidos vêm do script do piloto: uma fonte só para o prompt e a validação.
PAPEIS_VALIDOS = PILOTO.PAPEIS_VALIDOS
MOMENTOS_VALIDOS = PILOTO.MOMENTOS_VALIDOS
POSES_VALIDAS = PILOTO.POSES_VALIDAS
EXPRESSOES_VALIDAS = PILOTO.EXPRESSOES_VALIDAS
OLHARES_VALIDOS = PILOTO.OLHARES_VALIDOS
POSES_ASSET = PILOTO.POSES_ASSET
MAX_IMAGENS = PILOTO.MAX_IMAGENS

SISTEMA = (
    "You adapt an English folklore short script into the minimal JSON that the "
    "animated T2 template consumes. Reply with the complete JSON object only, "
    "no prose and no markdown."
)


# --------------------------------------------------------------------------
# prompt
# --------------------------------------------------------------------------
def _exemplo_resolvido() -> dict:
    """`piloto/silbon_minimo.json` sem o campo `template` (caminho do repo)."""
    dados = json.loads(CAMINHO_EXEMPLO.read_text(encoding="utf-8"))
    dados.pop("template", None)
    return dados


def _regras() -> str:
    """Regras do formato mínimo, com os valores válidos vindos do piloto."""
    papeis = ", ".join(PAPEIS_VALIDOS)
    momentos = ", ".join(MOMENTOS_VALIDOS)
    poses = ", ".join(POSES_VALIDAS)
    expressoes = ", ".join(EXPRESSOES_VALIDAS)
    olhares = ", ".join(OLHARES_VALIDOS)
    poses_asset = ", ".join(POSES_ASSET)
    return (
        "RULES\n"
        "- Top level: `assets` (non-empty list) and `cenas` (non-empty list).\n"
        "- Asset: `id` (unique string), `tipo` (`fundo` or `recorte`), "
        "`papel` (one of: " + papeis + "), `sujeito` (English visual prompt, non-empty).\n"
        "- A `fundo` asset must have `papel: \"fundo\"` and a non-empty `tipo_fundo` "
        "(e.g. planicie, cerca, fazenda, quintal, cidade, amanhecer). A `recorte` "
        "must not use `papel: \"fundo\"`.\n"
        "- `nomes`: words from the scene lines that refer to the asset. Pronouns "
        "only work for the monster.\n"
        "- Monster: at least one `recorte` with `papel: \"monstro\"`. Optional "
        "`ficha` = {\"titulo\": str, \"subtitulo\": str, \"linhas\": [str]}.\n"
        "- `poses` is optional and only for `papel` personagem/animal: an object "
        "whose keys are in (" + poses_asset + ") and that MUST include "
        "`parada`; each value is a prompt suffix.\n"
        "- Optional asset keys: `segura`, `acoes` (verb list), `luz` {x, y}, "
        "`altura`, `y`, `chao`, `deitado`.\n"
        "- Scene: `id` (unique string), `fala` (English line), `fundo` (id of a "
        "`fundo` asset), `presentes` (list of `recorte` ids, can be empty).\n"
        "- Optional scene keys: `momento` (one of: " + momentos + "), `mascote` "
        "(null or {\"pose\" in (" + poses + "), \"expressao\" in ("
        + expressoes + "), \"olhando\" in (" + olhares + ")}), `ambiente`.\n"
        "- First scene should be `gancho` and the last one `fim` (the last line "
        "of the episode).\n"
        "- Image ceiling: each asset is one generated image, plus one per extra "
        "pose in `poses`. The total must be <= " + str(MAX_IMAGENS) + " images. "
        "Reuse assets across scenes instead of creating near-duplicates.\n"
        "- LINES ARE SACRED: every scene line must use exactly the words of the "
        "English script. You may split one long line into two scenes only if the "
        "concatenation keeps every word in order; never rewrite, translate, "
        "summarize or add words.\n"
        "- The monster `_rosto` asset (if any) must not be listed in `presentes`; "
        "it enters the final scene by itself.\n"
    )


def _prompt_usuario(roteiro: dict) -> str:
    fonte = {
        "titulo": roteiro.get("titulo", ""),
        "cenas": [{"id": f"c{i:02d}", "fala": c.get("fala", "")}
                  for i, c in enumerate(roteiro.get("cenas") or [], 1)],
    }
    return (
        "Convert the ENGLISH SCRIPT below into the minimal T2 script.\n\n"
        + _regras()
        + "\nSOLVED EXAMPLE (same shape as `piloto/silbon_minimo.json`, without "
        "the `template` field):\n"
        + json.dumps(_exemplo_resolvido(), ensure_ascii=False, indent=2)
        + "\n\nENGLISH SCRIPT (the only source of the scene lines):\n"
        + json.dumps(fonte, ensure_ascii=False, indent=2)
        + "\n\nReply with the complete minimal JSON object only."
    )


# --------------------------------------------------------------------------
# parsing, normalização e validação
# --------------------------------------------------------------------------
def _extrair_json(texto: str) -> dict:
    """JSON tolerante a cercas ```json ... ``` e a texto em volta."""
    if not isinstance(texto, str):
        raise ValueError("resposta do LLM não é texto")
    cerca = re.search(r"```(?:json)?\s*(\{.*\})\s*```", texto, re.S)
    if cerca:
        blob = cerca.group(1)
    else:
        ini, fim = texto.find("{"), texto.rfind("}")
        blob = texto[ini:fim + 1] if ini >= 0 and fim > ini else ""
    if not blob.strip():
        raise ValueError("resposta do LLM sem objeto JSON")
    dados = json.loads(blob)
    if not isinstance(dados, dict):
        raise ValueError("resposta do LLM não é um objeto JSON")
    return dados


def _normalizar_texto(texto: str) -> str:
    return re.sub(r"\s+", " ", str(texto)).strip()


def _falas_do_roteiro(roteiro: dict) -> str:
    """Concatenação normalizada das falas; falha é erro do roteiro de entrada."""
    if not isinstance(roteiro, dict):
        raise ValueError("roteiro precisa ser um objeto JSON")
    cenas = roteiro.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        raise ValueError("roteiro EN sem `cenas`")
    textos = []
    for i, cena in enumerate(cenas, 1):
        if not isinstance(cena, dict):
            raise ValueError(f"cena {i} do roteiro EN não é objeto")
        fala = cena.get("fala")
        if not isinstance(fala, str) or not fala.strip():
            raise ValueError(f"cena {i} do roteiro EN sem `fala`")
        textos.append(fala)
    return _normalizar_texto(" ".join(textos))


def _falas_do_minimo(minimo: dict) -> str:
    cenas = minimo.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        raise ValueError("roteiro mínimo sem `cenas`")
    textos = []
    for i, cena in enumerate(cenas, 1):
        if not isinstance(cena, dict):
            raise ValueError(f"cena {i} do mínimo não é objeto")
        fala = cena.get("fala")
        if not isinstance(fala, str) or not fala.strip():
            raise ValueError(f"cena {i} do mínimo sem `fala`")
        textos.append(fala)
    return _normalizar_texto(" ".join(textos))


def _preparar_minimo(dados: dict, roteiro: dict, falas_roteiro: str) -> dict:
    """Valida o JSON do LLM e devolve o mínimo completo (sem mutar `dados`)."""
    minimo = copy.deepcopy(dados)
    minimo["template"] = str(CAMINHO_TEMPLATE.resolve())
    minimo["perfil"] = PERFIL
    minimo["formato"] = FORMATO
    minimo["titulo"] = str(roteiro.get("titulo") or "")
    PILOTO._validar_roteiro_minimo(minimo)
    falas_minimo = _falas_do_minimo(minimo)
    if falas_minimo != falas_roteiro:
        raise ValueError(
            "as falas do mínimo divergem do roteiro EN: a concatenação das "
            "cenas precisa ser exatamente a das falas originais (dividir uma "
            "fala longa em duas cenas é permitido; mudar palavras não)")
    return minimo


# --------------------------------------------------------------------------
# mínimo determinístico do dry-run
# --------------------------------------------------------------------------
def _minimo_dry_run(roteiro: dict) -> dict:
    """Mínimo determinístico (sem LLM): 1 fundo, 1 monstro, 1 cena por fala."""
    falas = []
    for i, cena in enumerate(roteiro.get("cenas") or [], 1):
        if not isinstance(cena, dict) or not isinstance(cena.get("fala"), str):
            raise ValueError(f"cena {i} do roteiro EN sem `fala`")
        falas.append(cena["fala"])
    if not falas:
        raise ValueError("roteiro EN sem `cenas`")

    assets = [
        {
            "id": "bg_geral",
            "tipo": "fundo",
            "papel": "fundo",
            "tipo_fundo": "planicie",
            "sujeito": "night landscape with tall grass and a wooden fence, flat "
                       "2D vector illustration, vertical 9:16, no characters",
        },
        {
            "id": "monstro",
            "tipo": "recorte",
            "papel": "monstro",
            "nomes": [],
            "sujeito": "extremely tall thin gaunt man in a wide straw hat and torn "
                       "dark clothes, long thin arms, face hidden in shadow, two "
                       "small glowing eyes, single isolated figure",
        },
    ]
    cenas = []
    for i, fala in enumerate(falas, 1):
        cena = {
            "id": f"c{i:02d}",
            "fala": fala,
            "fundo": "bg_geral",
            "presentes": [],
        }
        if i == 1:
            cena["momento"] = "gancho"
        if i == len(falas) and len(falas) > 1:
            cena["momento"] = "fim"
        cenas.append(cena)

    minimo = {
        "template": str(CAMINHO_TEMPLATE.resolve()),
        "perfil": PERFIL,
        "formato": FORMATO,
        "titulo": str(roteiro.get("titulo") or ""),
        "assets": assets,
        "cenas": cenas,
    }
    PILOTO._validar_roteiro_minimo(minimo)
    return minimo


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
def _minimo_salvo(pasta, roteiro: dict, falas_roteiro: str) -> dict | None:
    """Mínimo já gravado em `<pasta>/t2` que ainda serve para o roteiro atual.

    Reaproveitar evita a chamada de LLM em toda rodada de retomada. O arquivo
    só vale quando a concatenação das falas bate com o roteiro EN; qualquer
    divergência (ou arquivo corrompido) devolve None e o chamador remonta."""
    if pasta is None:
        return None
    caminho = Path(pasta) / "t2" / "roteiro_minimo.json"
    if not caminho.is_file():
        return None
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            return None
        return _preparar_minimo(dados, roteiro, falas_roteiro)
    except (OSError, ValueError):
        return None


def montar_minimo(roteiro: dict, *, dry_run: bool, pasta=None) -> dict:
    """Roteiro mínimo do T2 a partir do roteiro EN (`titulo` + `cenas[].fala`).

    Com `pasta`, reusa `<pasta>/t2/roteiro_minimo.json` quando as falas ainda
    batem com o roteiro atual (retomada não chama o LLM de novo). Sem
    dry-run pede o JSON ao LLM e valida; uma reprovação ganha uma segunda
    tentativa com o erro devolvido, e a segunda reprovação levanta
    `recuperacao.Permanente` (falha de contrato, não transitória).
    Com dry_run monta um mínimo determinístico que passa na mesma validação.
    """
    falas_roteiro = _falas_do_roteiro(roteiro)
    salvo = _minimo_salvo(pasta, roteiro, falas_roteiro)
    if salvo is not None:
        return salvo
    if dry_run:
        return _minimo_dry_run(roteiro)

    from .. import llm

    mensagens = [
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": _prompt_usuario(roteiro)},
    ]
    ultimo_erro: Exception | None = None
    for tentativa in range(2):
        texto = llm.completar(mensagens)
        try:
            return _preparar_minimo(_extrair_json(texto), roteiro, falas_roteiro)
        except ValueError as erro:
            ultimo_erro = erro
            if tentativa == 1:
                break
            mensagens = mensagens + [
                {"role": "assistant", "content": texto},
                {"role": "user", "content": (
                    f"The JSON was rejected: {erro}. Reply with the complete "
                    "corrected minimal JSON object only, keeping the scene lines "
                    "exactly as in the English script.")},
            ]
    from .. import recuperacao as rec
    raise rec.Permanente(
        f"roteiro mínimo reprovado após 2 tentativas: {ultimo_erro}") from ultimo_erro


def _metricas(resultado: dict) -> dict:
    """Métricas JSON-simples do retorno do `executar` (sem Path nem objetos)."""
    narracao = resultado.get("narracao") or {}
    imagens = resultado.get("imagens") or {}
    roteiro = resultado.get("roteiro") or {}
    renders = resultado.get("renders") or {}
    return {
        "cenas": len(roteiro.get("cenas") or []),
        "assets": len(roteiro.get("assets") or []),
        "duracao_s": round(float(narracao.get("duracao_s") or 0.0), 3),
        "imagens_geradas": int(imagens.get("geradas") or 0),
        "imagens_reusadas": int(imagens.get("reusadas") or 0),
        "renderizado": bool(renders.get(ESTILO)),
    }


def _fontes_audio(t2: Path) -> list[str]:
    """Linhas de `<t2>/fontes_audio.txt`: de onde veio cada SFX/ambiente/faixa.

    O piloto escreve o arquivo em `preparar_mix` (sem mudá-lo, este adaptador só
    lê); a lista vai para `manifesto.fontes_audio` e a auditoria sabe a origem.
    """
    caminho = t2 / "fontes_audio.txt"
    if not caminho.is_file():
        return []
    return [linha.strip() for linha in
            caminho.read_text(encoding="utf-8").splitlines()
            if linha.strip() and not linha.strip().startswith("#")]


def _pasta_musica(trilha: str | None) -> str:
    """Mesma biblioteca de `musica/` que o prologo do pipeline usa.

    Com trilha escolhida, a biblioteca é a pasta da própria faixa (cobre `--musica`
    em qualquer diretório); sem trilha, `musica/` relativo ao cwd, exatamente como
    `musica.escolher("musica", ...)` localiza. Nunca o caminho fixo de produção.
    """
    if trilha:
        return os.path.dirname(os.path.abspath(trilha))
    return os.path.abspath("musica")


def renderizar_animado(pasta: str, roteiro: dict, *, trilha: str | None = None,
                       dry_run: bool) -> dict:
    """Grava o mínimo em `<pasta>/t2` e roda o piloto; devolve o `short.mp4`.

    `trilha` é a faixa já escolhida e com crédito validado pelo prólogo do
    pipeline: vira `musica_faixa` no mínimo (o piloto respeita em
    `_escolher_musica`) e a pasta de música do piloto aponta para a mesma
    biblioteca do pipeline (`DRAMAMUSE_MUSICA`, que o piloto lê primeiro).

    Com `DRAMAMUSE_T2_SO_PROPS=1` para nas props (sem mp4) e devolve
    `{"so_props": True, ...}`.
    """
    pasta_saida = Path(pasta)
    t2 = pasta_saida / "t2"
    t2.mkdir(parents=True, exist_ok=True)

    minimo = montar_minimo(roteiro, dry_run=dry_run, pasta=pasta_saida)
    if trilha:
        minimo["musica_faixa"] = os.path.basename(trilha)
    else:
        minimo.pop("musica_faixa", None)
    caminho_minimo = t2 / "roteiro_minimo.json"
    caminho_minimo.write_text(
        json.dumps(minimo, ensure_ascii=False, indent=2), encoding="utf-8")

    so_props = os.environ.get(ENV_SO_PROPS) == "1"
    mascote_dir = os.environ.get(ENV_MASCOTE_DIR) or None
    sfx_dir = os.environ.get(ENV_SFX_DIR) or None

    # O piloto lê `DRAMAMUSE_MUSICA` antes da pasta do template; a variável
    # aponta para a biblioteca do pipeline e é restaurada ao sair.
    musica_antes = os.environ.get("DRAMAMUSE_MUSICA")
    os.environ["DRAMAMUSE_MUSICA"] = _pasta_musica(trilha)
    try:
        resultado = PILOTO.executar(
            caminho_minimo,
            saida=t2,
            dry_run=dry_run,
            so_props=so_props,
            estilos=(ESTILO,),
            mascote_dir=mascote_dir,
            sfx_dir=sfx_dir,
        )
    finally:
        if musica_antes is None:
            os.environ.pop("DRAMAMUSE_MUSICA", None)
        else:
            os.environ["DRAMAMUSE_MUSICA"] = musica_antes
    metricas = _metricas(resultado)
    fontes_audio = _fontes_audio(t2)
    if so_props:
        return {
            "so_props": True,
            "renderer": RENDERER,
            "template": TEMPLATE_NOME,
            "metricas": metricas,
            "fontes_audio": fontes_audio,
        }

    origem = t2 / f"piloto_{ESTILO}.mp4"
    if not origem.is_file():
        raise RuntimeError(
            f"o render do T2 não gerou {origem} (composição ausente no kit?)")
    destino = pasta_saida / "short.mp4"
    shutil.copy2(origem, destino)
    return {
        "mp4": "short.mp4",
        "renderer": RENDERER,
        "template": TEMPLATE_NOME,
        "metricas": metricas,
        "fontes_audio": fontes_audio,
    }
