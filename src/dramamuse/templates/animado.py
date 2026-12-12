"""Adaptador do template T2 "animado" para o pipeline.

O piloto (`scripts/piloto_recortes.py`) consome um "roteiro mínimo" escrito à
mão (`piloto/silbon_minimo.json`): assets com `papel`/`tipo_fundo`/`poses` e
cenas com `fundo`/`presentes`/`momento`. O pipeline, por sua vez, já produz o
`roteiro.json` EN (`titulo` + `cenas[].fala`). Este módulo liga os dois:

- `montar_minimo`: pede ao LLM o roteiro mínimo a partir do roteiro EN,
  valida com `_validar_roteiro_minimo`, exige que a concatenação das falas seja
  a mesma do roteiro EN (dividir uma fala longa em duas cenas é permitido;
  reescrever não) e devolve o mínimo pronto para o piloto. O mascote (marca do
  T2) é obrigatório na abertura e em metade das cenas, regra do piloto;
- `renderizar_animado`: grava `<pasta>/t2/roteiro_minimo.json` (sem caminho
  absoluto: o template fica por conta do padrão do repo), chama
  `executar(...)` do piloto em `--so-props` (narração, imagens, mix, props),
  exporta `<pasta>/legendas.srt` das marcas de palavra e renderiza com o
  executor do T1 (`remotion_executor.executar_render`, composição
  `PilotoRecortes`), copiando o mp4 para `<pasta>/short.mp4`.

O executor instala o kit em um workspace temporário em disco, que é
removido ao fim do render.

Variáveis de ambiente (usadas sobretudo nos testes/CI):

- `DRAMAMUSE_T2_MASCOTE_DIR` / `DRAMAMUSE_T2_SFX_DIR`: sobrescrevem as pastas
  padrão (`/root/piloto-mascote` e `/root/piloto-sfx/px`) repassadas ao piloto;
- `DRAMAMUSE_T2_SO_PROPS=1`: para depois das props (sem render de vídeo).
- `DRAMAMUSE_T2_TETO_USD`: teto de imagens Runware quando o pipeline recebe
  `teto_usd=None`, com padrão de US$ 1.00.

Fora do dry-run o mascote precisa das poses em `MASCOTES_IMAGENS` antes de
qualquer gasto; SFX real só entra com proveniência em `sfx_fontes.json`.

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
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..contrato import perfil_ativo

RAIZ = Path(__file__).resolve().parents[3]
CAMINHO_PILOTO = RAIZ / "scripts" / "piloto_recortes.py"
CAMINHO_EXEMPLO = RAIZ / "piloto" / "silbon_minimo.json"

ESTILO = "recortes"
PERFIL = "en_folclore"
FORMATO = "minimo"
RENDERER = "remotion_t2"
TEMPLATE_NOME = "animado"
ENV_SO_PROPS = "DRAMAMUSE_T2_SO_PROPS"
ENV_MASCOTE_DIR = "DRAMAMUSE_T2_MASCOTE_DIR"
ENV_SFX_DIR = "DRAMAMUSE_T2_SFX_DIR"
CAMINHO_SFX_FONTES = Path(__file__).with_name("sfx_fontes.json")
CAMPOS_SFX_FONTE = ("pagina", "autor", "licenca")
# Teto de cada ffmpeg do ajuste de loudness do T2 (s): um ffmpeg travado nao
# pode prender o turno do job para sempre.
TIMEOUT_LOUDNORM_S = 600.0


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


def _regras(piloto: bool = False) -> str:
    """Regras do formato mínimo, com os valores válidos vindos do piloto."""
    papeis = ", ".join(PAPEIS_VALIDOS)
    momentos = ", ".join(MOMENTOS_VALIDOS)
    poses = ", ".join(POSES_VALIDAS)
    expressoes = ", ".join(EXPRESSOES_VALIDAS)
    olhares = ", ".join(OLHARES_VALIDOS)
    poses_asset = ", ".join(POSES_ASSET)
    narrador = ("- NARRATOR: Preserve the script's point of view. For first or second "
           "person use the mascot for the narrator or viewer. For third person "
           "use him as witness. Never duplicate him as a recorte.\n"
        if piloto else
        "- NARRATOR (universal rule, whatever the source script says): the story "
        "is told in the first person, and whoever says 'I'/'me'/'my' is ALWAYS "
        "represented by the mascot, a boy about 10 years old in a green hoodie; "
        "he is the protagonist who lives the story, not an observer. NEVER create "
        "a `recorte` asset for the narrator/protagonist/'I'/'me' at any age (no "
        "`nomes` with I/me/myself/narrator/protagonist and no `sujeito` "
        "describing the narrator as a separate character), even when the English "
        "script calls the narrator an adult or gives him a name. Adults "
        "(grandmother, father, neighbor) may appear only as secondary "
        "characters.\n")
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
        "- Optional `biblioteca`: the id of an entry from the REUSABLE LIBRARY "
        "(a recorte or a `fundo`). Reuse only when the entry already has EVERY "
        "image your asset needs: `base` if the asset has no `poses`, each pose "
        "you list if it has `poses`. A complete reuse does not count as a "
        "generated image; keep `id`, `papel` and `nomes` of your own episode. "
        "If any image is missing, do not reuse: create your own asset without "
        "`biblioteca` and it is generated as a new entry of this episode.\n"
        "- Scene: `id` (unique string), `fala` (English line), `fundo` (id of a "
        "`fundo` asset), `presentes` (list of `recorte` ids, can be empty).\n"
        "- Optional scene keys: `momento` (one of: " + momentos + "), `mascote` "
        "(null or {\"pose\" in (" + poses + "), \"expressao\" in ("
        + expressoes + "), \"olhando\" in (" + olhares + ")}), `ambiente`.\n"
        "- The mascot IS THE BRAND of this template: the first scene MUST carry "
        "a `mascote` object and at least " + str(PILOTO.MASCOTE_MINIMO_FRACAO)
        + " of the scenes (rounded up, minimum one) must carry it too. Do not "
        "leave every `mascote` null.\n"
        + narrador
        + "- First scene should be `gancho` and the last one `fim` (the last line "
        "of the episode).\n"
        "- Image ceiling: each asset generates one image, plus one per extra "
        "pose in `poses`; a complete `biblioteca` reuse generates none. The "
        "total generated must be <= " + str(MAX_IMAGENS) + " images. "
        "Reuse assets across scenes instead of creating near-duplicates.\n"
        "- LINES ARE SACRED: every scene line must use exactly the words of the "
        "English script. You may split one long line into two scenes only if the "
        "concatenation keeps every word in order; never rewrite, translate, "
        "summarize or add words.\n"
        "- The monster `_rosto` asset (if any) must not be listed in `presentes`; "
        "it enters the final scene by itself.\n"
    )


def _termos_do_roteiro(roteiro: dict) -> list[str]:
    """Palavras do roteiro (título + falas) que alimentam o ranking da biblioteca."""
    textos = [str(roteiro.get("titulo") or "")]
    for cena in roteiro.get("cenas") or []:
        if isinstance(cena, dict):
            textos.append(str(cena.get("fala") or ""))
    palavras = [palavra.strip(".,!?;:\"'()[]{}").lower()
                for palavra in " ".join(textos).split()]
    vistos: list[str] = []
    for palavra in palavras:
        if len(palavra) >= 3 and palavra not in vistos:
            vistos.append(palavra)
    return vistos


def _entrada_eh_do_narrador(entrada: dict) -> bool:
    """Entrada da biblioteca que representa o narrador (nunca é reaproveitável)."""
    nomes = {PILOTO._normalizar_palavra(nome)
             for nome in entrada.get("nomes") or [] if isinstance(nome, str)}
    return bool(nomes & PILOTO.NOMES_DO_NARRADOR)


def _linha_da_biblioteca(entrada: dict) -> str:
    nomes = ", ".join(str(nome) for nome in (entrada.get("nomes") or []))
    descricao = re.sub(r"\s+", " ", str(entrada.get("descricao") or "")).strip()
    if len(descricao) > 120:
        descricao = descricao[:117] + "..."
    linha = f"- {entrada.get('id')}"
    if nomes:
        linha += f" | names: {nomes}"
    if descricao:
        linha += f" | {descricao}"
    return linha


def _resumo_da_biblioteca(roteiro: dict) -> str:
    """Bloco do prompt com os assets reutilizáveis do T2 (vazio sem biblioteca)."""
    biblioteca = _biblioteca_ativa()
    if biblioteca is None:
        return ""
    try:
        itens = biblioteca.candidatos_recorte(_termos_do_roteiro(roteiro), limite=60)
    except Exception:  # noqa: BLE001 - catálogo ilegível não derruba o diretor
        return ""
    itens = [entrada for entrada in itens
             if not _entrada_eh_do_narrador(entrada)]
    recortes = [entrada for entrada in itens if entrada.get("tipo") != "fundo"]
    fundos = [entrada for entrada in itens if entrada.get("tipo") == "fundo"]
    if not recortes and not fundos:
        return ""
    corpo = (
        "REUSABLE LIBRARY (style `t2_recorte`; reuse an existing look when the "
        "story fits, create a new asset otherwise).\n"
        "To reuse one, keep your own `id`, `papel` and `nomes` on the minimal "
        "asset and add `\"biblioteca\": \"<library id>\"`. The image is copied "
        "from the library instead of generated and does not count towards the "
        "image ceiling.\n"
        "Reuse is all-or-nothing: the entry must already have EVERY image your "
        "asset needs. Without `poses` it needs `base`; with `poses` it needs "
        "each pose you list. If any is missing, do not reuse: keep your own "
        "asset without `biblioteca` and it is generated as a new entry of this "
        "episode. Do not reuse an asset when the story needs a different "
        "appearance. NEVER reuse a library entry for the narrator/protagonist: "
        "the narrator is always the mascot (first person); reused entries are "
        "only secondary characters, creatures, objects and backgrounds.\n"
        "Library entries:"
    )
    linhas = ["RECORTES:"]
    linhas.extend(_linha_da_biblioteca(entrada) for entrada in recortes)
    if fundos:
        linhas.append("BACKGROUNDS (tipo fundo; `biblioteca` also works on a "
                      "`fundo` asset):")
        linhas.extend(_linha_da_biblioteca(entrada) for entrada in fundos)
    return corpo + "\n" + "\n".join(linhas) + "\n"


def _prompt_usuario(roteiro: dict) -> str:
    fonte = {
        "titulo": roteiro.get("titulo", ""),
        "cenas": [{"id": f"c{i:02d}", "fala": c.get("fala", "")}
                  for i, c in enumerate(roteiro.get("cenas") or [], 1)],
    }
    return (
        "Convert the ENGLISH SCRIPT below into the minimal T2 script.\n\n"
        + _regras(piloto=(roteiro.get("roteiro_template") or {}).get("template")
                  not in (None, "espelho"))
        + _resumo_da_biblioteca(roteiro)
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
    # Caminho portátil: o mínimo não grava template absoluto nem relativo. O
    # piloto usa `TEMPLATE_PADRAO` (relativo à raiz do repo, achado pelo próprio
    # script), então retomada em outra máquina não quebra. Um `template` antigo
    # (absoluto e possivelmente morto) é descartado aqui e cai no padrão.
    minimo.pop("template", None)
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
            # O mascote é a marca do T2: aparece em todas as cenas no dry-run.
            "mascote": {"pose": "parado", "expressao": "medo"},
        }
        if i == 1:
            cena["momento"] = "gancho"
        if i == len(falas) and len(falas) > 1:
            cena["momento"] = "fim"
        cenas.append(cena)

    minimo = {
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
    """Métricas JSON-simples do retorno do `executar` (sem Path nem objetos).

    `renderizado` nasce sempre falso: o piloto roda em `--so-props` e só o
    adaptador liga o campo depois de copiar um vídeo final válido.
    """
    narracao = resultado.get("narracao") or {}
    imagens = resultado.get("imagens") or {}
    roteiro = resultado.get("roteiro") or {}
    return {
        "cenas": len(roteiro.get("cenas") or []),
        "assets": len(roteiro.get("assets") or []),
        "duracao_s": round(float(narracao.get("duracao_s") or 0.0), 3),
        "provedor_tts": narracao.get("provedor_tts"),
        "voz_tts": narracao.get("voz_tts"),
        "fallback_tts": narracao.get("fallback_tts"),
        "ppm": narracao.get("ppm"),
        "imagens_geradas": int(imagens.get("geradas") or 0),
        "imagens_reusadas": int(imagens.get("reusadas") or 0),
        "imagens_reutilizadas": int(imagens.get("reutilizadas") or 0),
        "imagens_regeneradas": int(imagens.get("regeneradas") or 0),
        "imagens_custo_estimado_usd": round(
            int(imagens.get("geradas") or 0) * PILOTO.CUSTO_IMAGEM_ESTIMADO_USD, 6),
        "renderizado": False,
    }


def _video_final_valido(caminho: Path) -> bool:
    """Vídeo final só conta quando existe e tem conteúdo (não vazio)."""
    try:
        return caminho.is_file() and caminho.stat().st_size > 0
    except OSError:
        return False


def _copiar_video_atomico(origem: Path, destino: Path) -> None:
    """Publica `origem` em `destino` sem nunca deixar um `short.mp4` parcial.

    A cópia vai para um temporário no MESMO diretório do destino, tem o tamanho
    conferido contra a origem (`st_size` igual) e o conteúdo sincronizado com
    `os.fsync` antes de substituir o destino com `os.replace` (troca atômica).
    Uma falha, cópia vazia ou cópia truncada (tamanho menor sem erro de I/O)
    deixa o vídeo anterior intacto e o temporário é sempre removido.

    `destino` é tratado como ENTRADA do diretório do episódio: quando é um
    symlink, `os.replace` troca o próprio link e nunca escreve no arquivo
    apontado (o alvo fica intacto). Só a entrada no diretório do episódio é
    substituída.
    """
    if not _video_final_valido(origem):
        raise RuntimeError(
            f"o render do T2 não gerou um vídeo final válido em {origem} "
            "(arquivo ausente ou vazio)")
    tamanho_origem = origem.stat().st_size
    destino.parent.mkdir(parents=True, exist_ok=True)
    descritor, caminho_tmp = tempfile.mkstemp(
        dir=destino.parent, prefix=destino.name + ".", suffix=".tmp")
    os.close(descritor)
    tmp = Path(caminho_tmp)
    try:
        shutil.copy2(origem, tmp)
        if not _video_final_valido(tmp):
            raise RuntimeError(
                f"a cópia do T2 gerou um vídeo final vazio em {tmp} "
                "(arquivo vazio)")
        tamanho_copia = tmp.stat().st_size
        if tamanho_copia != tamanho_origem:
            raise RuntimeError(
                f"a cópia do T2 ficou com {tamanho_copia} bytes, diferente da "
                f"origem ({tamanho_origem} bytes): destino anterior preservado")
        # O conteúdo precisa estar no disco antes do replace: sem o fsync um
        # crash pode publicar um short.mp4 com blocos antigos/zerados.
        fd = os.open(tmp, os.O_RDWR)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, destino)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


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


def _existe_arquivo(caminho: Path) -> bool:
    try:
        return caminho.is_file()
    except OSError:
        return False


def _biblioteca_ativa():
    """Módulo `dramamuse.biblioteca` quando a raiz existe; senão None."""
    try:
        from .. import biblioteca
    except Exception:  # noqa: BLE001 - biblioteca ausente não derruba o T2
        return None
    try:
        return biblioteca if biblioteca.disponivel() else None
    except Exception:  # noqa: BLE001
        return None


def _pasta_mascote_biblioteca() -> str | None:
    """Pasta `mascotes/mascote_menino` da biblioteca, com todas as poses."""
    biblioteca = _biblioteca_ativa()
    if biblioteca is None:
        return None
    try:
        entrada = biblioteca.obter("mascote_menino")
    except Exception:  # noqa: BLE001
        return None
    if not entrada or entrada.get("tipo") != "mascote":
        return None
    base = entrada.get("arquivos") or {}
    if "base" not in base:
        return None
    alvo = biblioteca.caminho(entrada)
    if alvo is None:
        return None
    pasta = alvo.parent
    if all(_existe_arquivo(pasta / f"{pose}.png") for pose in PILOTO.MASCOTES_IMAGENS):
        return str(pasta)
    return None


def exigir_mascote(*, dry_run: bool) -> str | None:
    """Valida as poses reais antes de qualquer etapa paga do T2.

    Precedência: `DRAMAMUSE_T2_MASCOTE_DIR`, depois a biblioteca
    (`tipo=mascote`, id `mascote_menino`) e, por fim, a pasta padrão do piloto.
    """
    mascote_dir = os.environ.get(ENV_MASCOTE_DIR) or None
    da_biblioteca = _pasta_mascote_biblioteca()
    if dry_run:
        return mascote_dir or da_biblioteca
    pasta = Path(mascote_dir or da_biblioteca or PILOTO.PASTA_MASCOTE_PADRAO)
    faltando = [nome for nome in PILOTO.MASCOTES_IMAGENS
                if not _existe_arquivo(pasta / f"{nome}.png")]
    if faltando:
        from .. import recuperacao as rec
        raise rec.Permanente(
            f"mascote do T2 ausente em {pasta}: faltam {', '.join(faltando)}. "
            "Aponte DRAMAMUSE_T2_MASCOTE_DIR para a pasta com as "
            f"{len(PILOTO.MASCOTES_IMAGENS)} poses, importe o mascote na "
            "biblioteca ou publique o mascote na VPS")
    return mascote_dir or da_biblioteca


def carregar_sfx_fontes(caminho: str | Path | None = None) -> dict[str, dict]:
    """Proveniência versionada dos SFX reais (arquivo -> página/autor/licença).

    Só entra no dicionário a entrada com `pagina`, `autor` e `licenca` não
    vazios. Arquivo ausente, JSON inválido ou entrada incompleta devolve `{}`:
    sem sidecar válido o T2 usa o banco sintetizado.
    """
    caminho = Path(caminho or CAMINHO_SFX_FONTES)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        dados = None
    if not isinstance(dados, dict) or dados.get("schema") != 1:
        dados = {}
    fontes = dados.get("fontes")
    if not isinstance(fontes, dict):
        fontes = {}
    validas: dict[str, dict] = {}
    for nome, info in fontes.items():
        if not isinstance(nome, str) or not nome.strip():
            continue
        if not isinstance(info, dict):
            continue
        if all(isinstance(info.get(campo), str) and info[campo].strip()
               for campo in CAMPOS_SFX_FONTE):
            validas[nome.strip()] = {campo: info[campo].strip()
                                     for campo in CAMPOS_SFX_FONTE}
    # A biblioteca também é proveniência: áudio só entra no catálogo com
    # página, autor e licença. Vale pelo id e pelo nome do arquivo.
    biblioteca = _biblioteca_ativa()
    if biblioteca is not None:
        try:
            entradas = biblioteca.carregar().values()
        except Exception:  # noqa: BLE001 - catálogo ilegível: só o sidecar vale
            entradas = ()
        for entrada in entradas:
            if entrada.get("tipo") not in ("sfx", "ambiente"):
                continue
            origem = entrada.get("origem") or {}
            info = {campo: str(origem.get(campo) or "").strip()
                    for campo in CAMPOS_SFX_FONTE}
            if not all(info.values()):
                continue
            validas.setdefault(str(entrada.get("id")), info)
            for relativo in (entrada.get("arquivos") or {}).values():
                validas.setdefault(Path(str(relativo)).name, info)
    return validas


def _arquivos_de_audio_do_piloto() -> set[str]:
    return ({arquivo for arquivo, _ in PILOTO.SFX_ARQUIVOS.values()}
            | set(PILOTO.AMBIENTES_ARQUIVOS.values()))


def _sha256(caminho: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(caminho, "rb") as arquivo:
            for bloco in iter(lambda: arquivo.read(1 << 20), b""):
                h.update(bloco)
        return h.hexdigest()
    except OSError:
        return None


def _sha_catalogo_por_arquivo(biblioteca) -> dict[str, str]:
    """{nome do arquivo: sha256 do catálogo} para os áudios da biblioteca."""
    if biblioteca is None:
        return {}
    try:
        entradas = biblioteca.carregar().values()
    except Exception:  # noqa: BLE001 - catálogo ilegível: só o sidecar vale
        return {}
    shas: dict[str, str] = {}
    for entrada in entradas:
        if entrada.get("tipo") not in ("sfx", "ambiente"):
            continue
        arquivos = entrada.get("arquivos") or {}
        somas = entrada.get("sha256") or {}
        for pose, relativo in arquivos.items():
            esperado = somas.get(pose)
            if isinstance(esperado, str) and esperado:
                shas.setdefault(Path(str(relativo)).name, esperado)
    return shas


def _preparar_sfx_licenciado(
    sfx_dir: str | Path | None, fontes: dict[str, dict], destino: Path,
    biblioteca=None,
) -> tuple[Path, list[str]]:
    """Pasta só com os SFX reais que têm proveniência; devolve (pasta, ignorados).

    A pasta devolvida existe sempre (pode estar vazia). Assim o piloto nunca cai
    na pasta padrão de produção por engano: sem sidecar válido, `sfx_dir` é uma
    pasta vazia e o mix usa o banco sintetizado. A biblioteca entra como fonte
    de proveniência e, para nome vindo do catálogo, o arquivo local só passa se
    o sha256 bater: um arquivo homônimo diferente é ignorado e registrado.
    """
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)
    ignorados: list[str] = []
    origem = Path(sfx_dir) if sfx_dir else None
    try:
        if origem is None or not origem.is_dir():
            origem = None
    except OSError:
        origem = None
    biblioteca = biblioteca or _biblioteca_ativa()
    shas_catalogo = _sha_catalogo_por_arquivo(biblioteca)
    if origem is not None:
        arquivos = _arquivos_de_audio_do_piloto()
        presentes = sorted(nome for nome in arquivos
                           if _existe_arquivo(origem / nome))
        usados: list[str] = []
        for nome in presentes:
            if nome not in fontes:
                ignorados.append(nome)
                continue
            esperado = shas_catalogo.get(nome)
            if esperado is not None and _sha256(origem / nome) != esperado:
                # Homônimo do catálogo com conteúdo diferente: sem proveniência.
                ignorados.append(nome)
                continue
            usados.append(nome)
        for nome in usados:
            alvo = destino / nome
            try:
                os.symlink((origem / nome).resolve(), alvo)
            except OSError:
                shutil.copy2(origem / nome, alvo)
    if biblioteca is not None:
        try:
            entradas = biblioteca.carregar().values()
        except Exception:  # noqa: BLE001 - catálogo ilegível: segue o sidecar
            entradas = ()
        for entrada in entradas:
            if entrada.get("tipo") not in ("sfx", "ambiente"):
                continue
            caminho = biblioteca.caminho(entrada)
            if caminho is None or not _existe_arquivo(caminho):
                continue
            esperado = (entrada.get("sha256") or {}).get("base")
            if not esperado or _sha256(caminho) != esperado:
                # Arquivo alterado (ou sem sha no catálogo): não entra no mix.
                ignorados.append(caminho.name)
                continue
            alvo = destino / caminho.name
            if alvo.exists():
                continue
            try:
                os.symlink(caminho.resolve(), alvo)
            except OSError:
                shutil.copy2(caminho, alvo)
    return destino, ignorados


def _registrar_sfx_ignorados(t2: Path, ignorados: list[str]) -> None:
    """Marca em `fontes_audio.txt` o SFX real descartado por falta de proveniência."""
    if not ignorados:
        return
    caminho = t2 / "fontes_audio.txt"
    linhas = []
    if caminho.is_file():
        linhas.append(caminho.read_text(encoding="utf-8").rstrip())
    else:
        linhas.append("# Fontes de áudio do piloto")
    for nome in ignorados:
        linhas.append(
            f"SFX: {nome} — ignorado (sem proveniência ou sha diferente do "
            "catálogo); banco sintetizado em uso")
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def _ids_da_biblioteca_usados(resultado: dict, mascote_dir: str | None) -> list[str]:
    """Ids do catálogo efetivamente usados: SFX, ambientes e o mascote."""
    ids: list[str] = []
    for cena in (resultado.get("roteiro") or {}).get("cenas") or []:
        for entrada in cena.get("sfx") or []:
            som = entrada.get("som") if isinstance(entrada, dict) else None
            if isinstance(som, str) and som and som not in ids:
                ids.append(som)
        ambiente = cena.get("ambiente")
        if isinstance(ambiente, str) and ambiente and ambiente not in ids:
            ids.append(ambiente)
    if mascote_dir and mascote_dir == _pasta_mascote_biblioteca():
        ids.append("mascote_menino")
    return ids


def _registrar_usos(pasta: Path, resultado: dict, mascote_dir: str | None) -> None:
    """Grava `usos.jsonl` dos assets da biblioteca usados no episódio."""
    biblioteca = _biblioteca_ativa()
    if biblioteca is None:
        return
    # Mesma chave do piloto: (id, episódio) é um só entre os dois caminhos.
    episodio = biblioteca.slug_episodio(pasta.name)
    for id_ in _ids_da_biblioteca_usados(resultado, mascote_dir):
        try:
            entrada = biblioteca.obter(id_)
            if not entrada:
                continue
            validador = getattr(biblioteca, "arquivo_ok", None)
            if validador is not None and not validador(entrada, "base"):
                continue
            biblioteca.registrar_uso(id_, episodio, TEMPLATE_NOME)
        except Exception as erro:  # noqa: BLE001 - uso não pode derrubar o T2
            print(f"aviso: falha ao registrar uso de {id_!r}: {erro}",
                  file=sys.stderr, flush=True)


def _escrever_legendas(pasta: Path, resultado: dict) -> str | None:
    """Exporta os grupos e a janela de exibição de Legenda.tsx a partir das props."""
    from .. import subs

    caminho_props = resultado["props"][ESTILO]
    props = json.loads(caminho_props.read_text(encoding="utf-8"))
    grupos: list[list[dict]] = []
    atual: list[dict] = []
    for palavra in props.get("palavras", []):
        atual.append(palavra)
        if len(atual) == 3 or (len(atual) == 2 and re.search(r"[.!?,;:—–-]$", palavra["t"])):
            grupos.append(atual)
            atual = []
    if atual:
        grupos.append(atual)

    eventos: list[tuple[float, float, list[dict]]] = []
    for cena in props.get("cenas", []):
        candidatos = [g for g in grupos if g[0]["ini"] < cena["fim"]
                      and g[-1]["fim"] > cena["ini"]]
        for i, grupo in enumerate(candidatos):
            inicio = (0.0 if i == 0 and cena["ini"] == 0
                      else max(grupo[0]["ini"], cena["ini"]))
            fim = candidatos[i + 1][0]["ini"] if i + 1 < len(candidatos) else cena["fim"]
            if fim <= inicio:
                continue
            if eventos and eventos[-1][1] == inicio and eventos[-1][2] is grupo:
                inicio, _, _ = eventos.pop()
            eventos.append((inicio, fim, grupo))
    destino = pasta / "legendas.srt"
    if not eventos:
        destino.unlink(missing_ok=True)
        return None

    frases = [
        {"inicio": inicio, "fim": fim, "linhas": [[{"word": p["t"]} for p in grupo]]}
        for inicio, fim, grupo in eventos
    ]
    return subs.escrever_srt(frases, str(destino), preagrupadas=True)


def _montar_kit_piloto(t2: Path, kit: Path) -> None:
    """Copia o kit do repo, as imagens, o mix e as props para o workspace."""
    from .. import remotion_m4

    shutil.copytree(
        remotion_m4.KIT_DIR, kit,
        ignore=shutil.ignore_patterns("node_modules", ".remotion"),
    )
    public = kit / "public" / "piloto"
    (public / "img").mkdir(parents=True, exist_ok=True)
    for png in sorted((t2 / "img").glob("*.png")):
        shutil.copy2(png, public / "img" / png.name)
    shutil.copy2(t2 / "audio" / "mix.mp3", public / "mix.mp3")
    shutil.copy2(t2 / f"props_{ESTILO}.json", public / "props.json")


def _renderizar_pelo_executor(t2: Path, destino: Path) -> dict:
    """Renderiza o kit do piloto pelo mesmo executor do T1 (sem npm ci no repo)."""
    from .. import remotion_executor, remotion_m4

    raiz = remotion_m4.raiz_workspace_remotion()
    if raiz.is_relative_to("/tmp") or raiz.is_relative_to(t2.parent.resolve()):
        raise RuntimeError("DRAMAMUSE_REMOTION_DIR deve ficar em disco, fora de /tmp e do episódio")
    raiz.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=raiz, prefix="t2-") as temporario:
        kit = Path(temporario) / "kit"
        _montar_kit_piloto(t2, kit)
        return remotion_executor.executar_render(
            kit, destino,
            entry="src/piloto/index.ts", composicao="PilotoRecortes",
            props="public/piloto/props.json", preparar_deps=True,
        )


def alvo_loudness(contrato) -> float:
    """Ponto médio da faixa de loudness do contrato (em LUFS)."""
    minimo, maximo = contrato.lufs
    return (minimo + maximo) / 2


def normalizar_loudness(caminho: str | Path, contrato=None) -> str:
    """Normaliza o áudio do MP4 para o alvo do contrato sem reencodar o vídeo.

    O piloto mixa por volta de -19,5 LUFS e o contrato EN pede -16 a -13 (`contrato.lufs`).
    Usa a mesma medida de dois passos do T1 (`render._loudnorm_medido`) com
    `-c:v copy`: o stream de vídeo sai idêntico e só o áudio AAC é reencodado.
    """
    from .. import render

    if contrato is None:
        contrato = perfil_ativo()
    caminho = Path(caminho)
    tmp = caminho.with_name(caminho.name + ".loudnorm.mp4")
    try:
        # Uma tentativa interrompida pode ter deixado o parcial no lugar; a
        # retomada não pode medi-lo nem mantê-lo se a nova tentativa estourar.
        tmp.unlink(missing_ok=True)
        filtro = render._loudnorm_medido(
            str(caminho), alvo=alvo_loudness(contrato),
            timeout=TIMEOUT_LOUDNORM_S)
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(caminho),
             "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", filtro,
             *render.ARGS_MP4_MUX, str(tmp)],
            check=True, capture_output=True, text=True, timeout=TIMEOUT_LOUDNORM_S)
        os.replace(tmp, caminho)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(
            f"ffmpeg de normalização de loudness do T2 estourou "
            f"{TIMEOUT_LOUDNORM_S:g}s") from exc
    finally:
        if tmp.exists():
            tmp.unlink()
    return str(caminho)


def _slug_do_episodio(pasta: Path) -> str:
    """Slug real do episódio mesmo quando a pasta é staging (`.slug.staging-xxx`).

    A regra mora em `biblioteca.slug_episodio`, a mesma chave que o piloto grava
    em `usos.jsonl`; o T2 roda dentro da pasta de staging e precisa da chave do
    episódio, não da pasta.
    """
    from .. import biblioteca

    return biblioteca.slug_episodio(Path(pasta).name)


def renderizar_animado(pasta: str, roteiro: dict, *, trilha: str | None = None,
                       dry_run: bool, custo_runware: dict | None = None,
                       contrato=None) -> dict:
    """Grava o mínimo em `<pasta>/t2` e roda o piloto; devolve o `short.mp4`.

    `trilha` é a faixa já escolhida e com crédito validado pelo prólogo do
    pipeline: vira `musica_faixa` no mínimo (o piloto respeita em
    `_escolher_musica`) e a pasta de música do piloto aponta para a mesma
    biblioteca do pipeline (`DRAMAMUSE_MUSICA`, que o piloto lê primeiro).

    O piloto roda sempre em `--so-props` (narração, imagens, mix e props) e o
    vídeo sai pelo executor do T1 com a composição `PilotoRecortes`. A legenda
    é exportada das marcas de palavra em `<pasta>/legendas.srt`. Com
    `DRAMAMUSE_T2_SO_PROPS=1` para depois das props e devolve
    `{"so_props": True, ...}`. `custo_runware`, quando passado, acumula o gasto
    Runware e desliga o fallback pago do MiniMax. `contrato` define o alvo de
    loudness do áudio final (senão `perfil_ativo()`).
    """
    from .. import remotion_m4

    if custo_runware is not None:
        # Mesmo formato do T1: `_gerar_runware` só acumula com `imagens`.
        custo_runware.setdefault("teto_usd", None)
        custo_runware.setdefault("real_usd", 0.0)
        custo_runware.setdefault("estimado_usd", 0.0)
        custo_runware.setdefault("imagens", {})

    pasta_saida = Path(pasta)
    t2 = pasta_saida / "t2"
    t2.mkdir(parents=True, exist_ok=True)

    mascote_dir = exigir_mascote(dry_run=dry_run)
    sfx_origem = os.environ.get(ENV_SFX_DIR) or PILOTO.PASTA_SFX_PADRAO

    minimo = montar_minimo(roteiro, dry_run=dry_run, pasta=pasta_saida)
    # Nada de caminho absoluto no artefato: a retomada em outra máquina vale.
    minimo.pop("template", None)
    if trilha:
        minimo["musica_faixa"] = os.path.basename(trilha)
    else:
        minimo.pop("musica_faixa", None)
    caminho_minimo = t2 / "roteiro_minimo.json"
    caminho_minimo.write_text(
        json.dumps(minimo, ensure_ascii=False, indent=2), encoding="utf-8")

    so_props = os.environ.get(ENV_SO_PROPS) == "1"
    fontes_sfx = carregar_sfx_fontes()
    sfx_licenciado, sfx_ignorados = _preparar_sfx_licenciado(
        sfx_origem, fontes_sfx, t2 / "sfx_licenciado")

    # O piloto lê `DRAMAMUSE_MUSICA` antes da pasta do template; a variável
    # aponta para a biblioteca do pipeline e é restaurada ao sair.
    musica_antes = os.environ.get("DRAMAMUSE_MUSICA")
    os.environ["DRAMAMUSE_MUSICA"] = _pasta_musica(trilha)

    def _imagem_com_custo(prompt: str, destino: Path, aspect: str) -> bool:
        return remotion_m4._tentar_gerar_imagem(
            prompt, destino, aspect, custo=custo_runware, permitir_minimax=False)

    try:
        resultado = PILOTO.executar(
            caminho_minimo,
            saida=t2,
            dry_run=dry_run,
            so_props=True,
            estilos=(ESTILO,),
            mascote_dir=mascote_dir,
            sfx_dir=str(sfx_licenciado),
            episodio=_slug_do_episodio(pasta_saida),
            gerar_imagem=_imagem_com_custo,
            custo=custo_runware,
        )
    finally:
        if musica_antes is None:
            os.environ.pop("DRAMAMUSE_MUSICA", None)
        else:
            os.environ["DRAMAMUSE_MUSICA"] = musica_antes
    _registrar_sfx_ignorados(t2, sfx_ignorados)
    if not dry_run:
        _registrar_usos(pasta_saida, resultado, mascote_dir)
    _escrever_legendas(pasta_saida, resultado)
    metricas = _metricas(resultado)
    fontes_audio = _fontes_audio(t2)
    resultado_t2 = {
        "mp4": "short.mp4",
        "renderer": RENDERER,
        "template": TEMPLATE_NOME,
        "metricas": metricas,
        "fontes_audio": fontes_audio,
    }
    if custo_runware is not None:
        resultado_t2["custo_runware"] = custo_runware
    if so_props:
        return {
            "so_props": True,
            "renderer": RENDERER,
            "template": TEMPLATE_NOME,
            "metricas": metricas,
            "fontes_audio": fontes_audio,
            **({"custo_runware": custo_runware} if custo_runware is not None else {}),
        }

    destino = pasta_saida / "short.mp4"
    origem = t2 / f"piloto_{ESTILO}.mp4"
    _renderizar_pelo_executor(t2, origem)
    if not _video_final_valido(origem):
        raise RuntimeError(
            f"o render do T2 não gerou um vídeo final válido em {origem} "
            "(arquivo ausente ou vazio)")
    # O piloto mixa perto de -19,5 LUFS; o contrato EN pede -16 a -13. Normaliza
    # o áudio no próprio render antes de gravar o short.mp4 (vídeo em copy).
    normalizar_loudness(origem, contrato)
    if not _video_final_valido(origem):
        raise RuntimeError(
            f"a normalização do T2 não deixou um vídeo final válido em "
            f"{origem} (arquivo vazio)")
    _copiar_video_atomico(origem, destino)
    # Só aqui o vídeo final existe de fato; a métrica segue para o manifesto.
    metricas["renderizado"] = True
    return resultado_t2
