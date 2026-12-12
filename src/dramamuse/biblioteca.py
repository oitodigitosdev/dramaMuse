"""Biblioteca de assets do dramaMuse: catálogo, importação e verificação.

Os arquivos (SFX, ambientes, personagens, objetos, fundos e mascote) moram fora
do git, na pasta de dados; o repo guarda só o código e o formato. A raiz vem de
`DRAMAMUSE_BIBLIOTECA` e o padrão é `/projetos/dramaMuse-dados/assets/biblioteca`.

Estrutura::

    biblioteca/
      NAO-APAGAR.md
      catalogo.jsonl        # uma linha por asset (fonte da verdade)
      usos.jsonl            # append-only: {id, episodio, template, quando}
      sfx/<id>.<ext>
      ambientes/<id>.<ext>
      personagens/<id>/<pose>.png
      objetos/<id>.<ext>
      fundos/<id>.<ext>
      mascotes/<id>/<pose>.png

Áudio exige proveniência (`origem.pagina`, `origem.autor`, `origem.licenca`) no
catálogo. Id repetido com o mesmo sha256 é no-op; com sha diferente é erro: o
arquivo nunca é sobrescrito.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import fcntl

RAIZ_PADRAO = "/projetos/dramaMuse-dados/assets/biblioteca"
ENV_RAIZ = "DRAMAMUSE_BIBLIOTECA"
CATALOGO = "catalogo.jsonl"
USOS = "usos.jsonl"
PROTECAO = "NAO-APAGAR.md"
TIPOS = ("sfx", "ambiente", "personagem", "objeto", "fundo", "mascote")
ESTILOS = ("neutro", "t2_recorte", "xilogravura")
AUDIOS = ("sfx", "ambiente")
CAMPOS_PROVENIENCIA = ("pagina", "autor", "licenca")
NOTA_PILOTO = "desconhecida (piloto El Silbón, 2026-12-09)"
PROTECAO_TEXTO = (
    "# NÃO APAGAR\n\n"
    "Pasta de assets do dramaMuse (biblioteca). Nenhuma limpeza mexe nela.\n"
    "Código e formato ficam no repo; os arquivos vivem aqui, fora do git.\n"
)


# --------------------------------------------------------------------------
# raiz e catálogo
# --------------------------------------------------------------------------
def raiz() -> Path:
    return Path(os.environ.get(ENV_RAIZ) or RAIZ_PADRAO)


def disponivel(root: str | Path | None = None) -> bool:
    """A biblioteca existe? (pasta presente; catálogo pode estar vazio)."""
    try:
        return Path(root or raiz()).is_dir()
    except OSError:
        return False


def _caminho(root, nome: str) -> Path:
    return Path(root or raiz()) / nome


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _slug(texto: str) -> str:
    base = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_")
    return base or "asset"


def slug(texto: str) -> str:
    """Id de catálogo a partir de um texto livre (`monstro` → `monstro`)."""
    return _slug(texto)


def slug_episodio(valor) -> str:
    """Chave de episódio em `usos.jsonl` (a mesma no piloto e no T2).

    O T2 roda dentro da pasta de staging (`.<slug>.staging-xxxx`, ver
    `pipeline`), mas a chave é a do episódio: descarta o ponto inicial e o
    sufixo de staging antes de normalizar. Assim o piloto e o T2 gravam o
    mesmo `episodio` e o par (id, episódio) não duplica em `usos.jsonl`.
    """
    nome = Path(str(valor or "episodio")).name
    if nome.startswith("."):
        nome = nome[1:]
    for marcador in (".staging-", ".staging"):
        if marcador in nome:
            nome = nome.split(marcador, 1)[0]
            break
    return _slug(nome or "episodio")


def _termos(texto: str | list[str] | tuple[str, ...]) -> list[str]:
    if isinstance(texto, str):
        itens = [texto]
    else:
        itens = list(texto)
    saida: list[str] = []
    for item in itens:
        normalizado = _slug(item)
        if normalizado and normalizado not in saida:
            saida.append(normalizado)
    return saida


def _linhas(caminho: Path) -> list[str]:
    try:
        return caminho.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _dentro(base: Path, relativo) -> Path | None:
    """Caminho resolvido dentro de `base`, ou None se for absoluto/`..`/symlink.

    A checagem vale na importação (contra `--pasta`) e na leitura (contra a raiz
    da biblioteca): `resolve()` segue symlinks e `relative_to` confere o destino.
    """
    if not isinstance(relativo, (str, os.PathLike)):
        return None
    bruto = Path(relativo)
    if bruto.is_absolute() or ".." in bruto.parts:
        return None
    try:
        base_res = base.resolve()
        alvo = (base / bruto).resolve()
        alvo.relative_to(base_res)
    except (OSError, ValueError):
        return None
    return alvo


@contextmanager
def _trava(root: Path):
    """Trava exclusiva da biblioteca (fcntl.flock); cria a raiz se faltar."""
    root.mkdir(parents=True, exist_ok=True)
    protecao = root / PROTECAO
    if not protecao.exists():
        try:
            protecao.write_text(PROTECAO_TEXTO, encoding="utf-8")
        except OSError:
            pass
    with open(root / ".biblioteca.lock", "a+b") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(trava, fcntl.LOCK_UN)


def carregar(root: str | Path | None = None) -> dict[str, dict]:
    """Catálogo como {id: entrada}. Linha corrompida é ignorada com aviso."""
    catalogo = _caminho(root, CATALOGO)
    entradas: dict[str, dict] = {}
    for numero, linha in enumerate(_linhas(catalogo), 1):
        texto = linha.strip()
        if not texto:
            continue
        try:
            entrada = json.loads(texto)
        except ValueError:
            print(f"biblioteca: linha {numero} do catálogo corrompida; ignorada",
                  file=sys.stderr, flush=True)
            continue
        if not isinstance(entrada, dict) or not isinstance(entrada.get("id"), str):
            print(f"biblioteca: linha {numero} sem id; ignorada",
                  file=sys.stderr, flush=True)
            continue
        entradas[entrada["id"]] = entrada
    return entradas


def obter(id: str, root: str | Path | None = None) -> dict | None:
    return carregar(root).get(id)


def listar(tipo: str | None = None, root: str | Path | None = None) -> list[dict]:
    itens = [e for e in carregar(root).values() if not tipo or e.get("tipo") == tipo]
    return sorted(itens, key=lambda e: e.get("id", ""))


def caminho(entrada: dict, pose: str = "base",
            root: str | Path | None = None) -> Path | None:
    """Caminho absoluto do arquivo da pose no disco da biblioteca.

    Caminho absoluto, `..` ou symlink que saia da raiz devolve None: o catálogo
    nunca lê fora da biblioteca.
    """
    arquivos = entrada.get("arquivos") or {}
    relativo = arquivos.get(pose)
    if not relativo:
        return None
    return _dentro(Path(root or raiz()), str(relativo))


def arquivo_ok(entrada: dict, pose: str = "base",
               root: str | Path | None = None) -> bool:
    """O arquivo da pose existe e o sha256 bate com o do catálogo?"""
    alvo = caminho(entrada, pose, root)
    if alvo is None or not alvo.is_file():
        return False
    esperado = (entrada.get("sha256") or {}).get(pose)
    if not esperado:
        return False
    try:
        return _sha(alvo) == esperado
    except OSError:
        return False


# --------------------------------------------------------------------------
# busca
# --------------------------------------------------------------------------
# Palavras da frase que pedem um som de longe; candidatos com tag de distância
# são penalizados quando a frase não tem nenhuma delas.
PALAVRAS_DISTANCIA = ("far", "distant", "away", "miles")
TAGS_DISTANCIA = ("distant", "far")


def buscar(tipo: str, termos, *, estilo: str | None = None, template: str | None = None,
           limite: int = 5, root: str | Path | None = None,
           contexto=None, exigir_arquivo: bool = True) -> list[dict]:
    """Ranking determinístico por sobreposição de tags/nomes/descrição.

    `contexto` são as palavras da frase do gatilho: a sobreposição delas com as
    tags desempata e palavras de distância (far/distant/away/miles) puxam as
    tags `distant/far`; sem elas, esses candidatos são penalizados. Em empate
    de pontuação ganha o candidato mais específico (maior proporção das tags
    casadas pelos termos) e só então o id. Candidato com arquivo ausente ou sha
    diferente é ignorado (tenta o próximo).
    """
    consulta = _termos(termos)
    consulta_set = set(consulta)
    ctx = _termos(contexto or [])
    ctx_set = set(ctx)
    quer_distante = bool(ctx_set & set(PALAVRAS_DISTANCIA))
    pontuados: list[tuple[int, int, float, str, dict]] = []
    for entrada in carregar(root).values():
        if entrada.get("tipo") != tipo:
            continue
        if estilo and entrada.get("estilo") != estilo:
            continue
        templates = entrada.get("templates")
        if template and isinstance(templates, list) and templates and template not in templates:
            continue
        if exigir_arquivo and not arquivo_ok(entrada, root=root):
            continue
        tags = _termos(entrada.get("tags") or [])
        nomes = _termos(entrada.get("nomes") or [])
        descricao = _termos(entrada.get("descricao") or "")
        id_texto = str(entrada.get("id") or "")
        id_ = _termos(id_texto)
        # Pedaços do id (`amb_floresta_noite` → amb/floresta/noite). Só vale
        # para ambiente: em SFX o casamento por pedaço traria som incompatível
        # (ex.: `cao` em `latido_cao`). A tag continua valendo mais que o id.
        pedacos_id = set(_slug(id_texto).split("_")) if tipo == "ambiente" else set()
        if not consulta:
            pontuados.append((0, 0, 0.0, str(entrada.get("id")), entrada))
            continue
        pontos = 0
        for termo in consulta:
            if termo in tags or termo in nomes:
                pontos += 3
            elif termo in id_:
                pontos += 2
            elif termo in pedacos_id:
                pontos += 2
            elif termo in descricao:
                pontos += 1
        if pontos <= 0:
            continue
        sobreposicao = sum(1 for termo in ctx_set if termo in tags or termo in nomes)
        if set(tags) & set(TAGS_DISTANCIA) or set(nomes) & set(TAGS_DISTANCIA):
            pontos += 3 if quer_distante else -3
        # Candidato mais específico: das tags dele, quantas os termos casaram.
        casadas = sum(1 for tag in tags if tag in consulta_set)
        proporcao = (casadas / len(tags)) if tags else 0.0
        pontuados.append((pontos, sobreposicao, proporcao,
                          str(entrada.get("id")), entrada))
    pontuados.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))
    return [entrada for _, _, _, _, entrada in pontuados[:max(0, int(limite))]]


def usos_por_id(root: str | Path | None = None) -> dict[str, int]:
    """Quantas linhas de `usos.jsonl` cada id acumula (370 usado > recém-criado)."""
    contagem: dict[str, int] = {}
    for linha in _linhas(_caminho(root, USOS)):
        texto = linha.strip()
        if not texto:
            continue
        try:
            dados = json.loads(texto)
        except ValueError:
            continue
        if isinstance(dados, dict) and isinstance(dados.get("id"), str):
            contagem[dados["id"]] = contagem.get(dados["id"], 0) + 1
    return contagem


def candidatos_recorte(termos=None, *, estilo: str = "t2_recorte", limite: int = 60,
                       root: str | Path | None = None,
                       incluir_fundos: bool = True) -> list[dict]:
    """Lista resumida para o diretor do T2: casa com o roteiro, depois os mais usados.

    Os recortes (`personagem` e `objeto` do `estilo` pedido; monstros são
    `personagem` com `papel` monstro nas tags) vêm primeiro. Com
    `incluir_fundos`, os `fundo` do mesmo estilo vêm no fim, no mesmo ranking:
    o diretor recebe as duas listas e pode reaproveitar um fundo também.
    """
    limite = max(0, int(limite))
    usados = usos_por_id(root)
    saida: list[dict] = []
    vistos: set[str] = set()
    tipos_recorte = ("personagem", "objeto")
    if termos:
        for tipo in tipos_recorte:
            for entrada in buscar(tipo, termos, estilo=estilo, limite=limite, root=root):
                if entrada["id"] in vistos:
                    continue
                vistos.add(entrada["id"])
                saida.append(entrada)
                if len(saida) >= limite:
                    break
            if len(saida) >= limite:
                break
    resto = [entrada for entrada in carregar(root).values()
             if entrada.get("tipo") in tipos_recorte
             and entrada.get("estilo") == estilo
             and str(entrada.get("id")) not in vistos]
    resto.sort(key=lambda entrada: (-usados.get(str(entrada.get("id")), 0),
                                    str(entrada.get("id"))))
    saida.extend(resto)
    saida = saida[:limite]
    if not incluir_fundos:
        return saida
    vistos = {str(entrada.get("id")) for entrada in saida}
    fundos: list[dict] = []
    if termos:
        fundos.extend(buscar("fundo", termos, estilo=estilo, limite=limite, root=root))
    vistos_fundo = {str(entrada.get("id")) for entrada in fundos}
    resto_fundo = [entrada for entrada in carregar(root).values()
                   if entrada.get("tipo") == "fundo"
                   and entrada.get("estilo") == estilo
                   and str(entrada.get("id")) not in vistos_fundo]
    resto_fundo.sort(key=lambda entrada: (-usados.get(str(entrada.get("id")), 0),
                                          str(entrada.get("id"))))
    fundos.extend(resto_fundo)
    saida.extend(entrada for entrada in fundos
                 if str(entrada.get("id")) not in vistos)
    return saida


# --------------------------------------------------------------------------
# importação
# --------------------------------------------------------------------------
def _validar_entrada(entrada: dict) -> None:
    if not isinstance(entrada, dict):
        raise ValueError("entrada do catálogo precisa ser um objeto")
    id_ = entrada.get("id")
    if not isinstance(id_, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_\-]*", id_):
        raise ValueError(f"id inválido: {id_!r}")
    tipo = entrada.get("tipo")
    if tipo not in TIPOS:
        raise ValueError(f"{id_}: tipo inválido {tipo!r}")
    estilo = entrada.get("estilo", "neutro")
    if estilo not in ESTILOS:
        raise ValueError(f"{id_}: estilo inválido {estilo!r}")
    origem = entrada.get("origem")
    if origem is not None and not isinstance(origem, dict):
        raise ValueError(f"{id_}: origem precisa ser objeto")
    if tipo in AUDIOS:
        origem = origem or {}
        faltando = [campo for campo in CAMPOS_PROVENIENCIA
                    if not (isinstance(origem.get(campo), str) and origem[campo].strip())]
        if faltando:
            raise ValueError(
                f"{id_}: áudio sem proveniência ({', '.join(faltando)}); "
                "o catálogo é a prova de uso")


def _conferir_arquivos_no_disco(entrada: dict, root: Path, *,
                                recuperar: bool = False,
                                fontes: dict[str, Path] | None = None) -> list[str]:
    """Reimportação idêntica só é no-op se os arquivos do catálogo batem no disco.

    Arquivo ausente ou com sha diferente é problema do catálogo: aponta e
    recusa, sem sobrescrever nada (o arquivo pode ter sido alterado de propósito).
    Com `recuperar=True`, só o arquivo **ausente** é recriado a partir de uma
    fonte cujo sha é exatamente o do catálogo; arquivo alterado, caminho
    inseguro ou fonte que não confere continuam recusados. Devolve os caminhos
    recuperados (vazio no caminho padrão).
    """
    id_ = entrada.get("id")
    arquivos = entrada.get("arquivos") or {}
    shas = entrada.get("sha256") or {}
    if set(arquivos) != set(shas):
        raise ValueError(f"{id_}: arquivos e sha256 do catálogo divergem")
    fontes = fontes or {}
    pendentes: list[tuple[Path, str, Path]] = []
    for pose, relativo in arquivos.items():
        alvo = _dentro(root, str(relativo))
        if alvo is None:
            raise ValueError(f"{id_}: caminho fora da biblioteca {relativo}")
        esperado = shas.get(pose)
        if alvo.is_file():
            if esperado != _sha(alvo):
                raise ValueError(
                    f"{id_}: {relativo} está com sha diferente no disco; "
                    "confira o catálogo antes de reimportar")
            continue
        if not recuperar:
            raise ValueError(
                f"{id_}: arquivo ausente {relativo}; confira o catálogo "
                "antes de reimportar")
        if not esperado:
            raise ValueError(
                f"{id_}: arquivo ausente {relativo} e sem sha no catálogo; "
                "não é possível recuperar")
        fonte = fontes.get(pose) or (
            fontes[next(iter(fontes))] if fontes else None)
        if fonte is None or not Path(fonte).is_file() or _sha(Path(fonte)) != esperado:
            raise ValueError(
                f"{id_}: arquivo ausente {relativo}, mas a fonte reimportada "
                "não tem o sha do catálogo; nada foi recuperado")
        pendentes.append((Path(fonte), relativo, alvo))
    # Só copia depois de validar tudo: nenhum arquivo é recuperado pela metade.
    recuperados: list[str] = []
    for fonte, relativo, alvo in pendentes:
        _copiar_atomico(fonte, alvo)
        recuperados.append(relativo)
        print(f"biblioteca: recuperado {relativo} (sha idêntico ao catálogo)",
              file=sys.stderr, flush=True)
    return recuperados


def _destinos(entrada: dict, arquivos: dict[str, Path]) -> dict[str, str]:
    tipo = entrada["tipo"]
    id_ = entrada["id"]
    pasta = {"sfx": "sfx", "ambiente": "ambientes", "personagem": "personagens",
             "objeto": "objetos", "fundo": "fundos", "mascote": "mascotes"}[tipo]
    saida: dict[str, str] = {}
    for pose, origem in arquivos.items():
        if not isinstance(pose, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_\-]*", pose):
            raise ValueError(f"{id_}: pose inválida {pose!r}")
        ext = Path(origem).suffix.lower() or ".bin"
        if tipo in ("personagem", "mascote"):
            saida[pose] = f"{pasta}/{id_}/{pose}{ext}"
        else:
            if pose != "base":
                raise ValueError(f"{id_}: {tipo} só aceita a pose 'base'")
            saida[pose] = f"{pasta}/{id_}{ext}"
    if not saida:
        raise ValueError(f"{id_}: nenhum arquivo para importar")
    if tipo in ("personagem", "mascote") and "base" not in saida:
        # A pose base é obrigatória; usa a primeira disponível.
        primeira = next(iter(saida.items()))
        saida["base"] = primeira[1]
    return saida


def _copiar_atomico(origem: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, nome = tempfile.mkstemp(prefix=".import-", dir=str(destino.parent))
    os.close(fd)
    temporario = Path(nome)
    try:
        shutil.copyfile(origem, temporario)
        os.replace(temporario, destino)
    finally:
        if temporario.exists():
            temporario.unlink()


def _linhas_corrompidas(caminho: Path) -> list[tuple[int, str]]:
    """Linhas do catálogo que não são um objeto JSON com `id` (número, motivo)."""
    problemas: list[tuple[int, str]] = []
    for numero, linha in enumerate(_linhas(caminho), 1):
        texto = linha.strip()
        if not texto:
            continue
        try:
            entrada = json.loads(texto)
        except ValueError:
            problemas.append((numero, "JSON inválido"))
            continue
        if not isinstance(entrada, dict) or not isinstance(entrada.get("id"), str):
            problemas.append((numero, "sem id"))
    return problemas


def _pendurar_catalogo(root: Path, entrada: dict) -> None:
    catalogo = root / CATALOGO
    # Uma linha truncada sem `\n` faria a entrada nova colar nela; termina a
    # linha antes do append (a linha ruim fica isolada e o `verificar()` a vê).
    if catalogo.is_file() and catalogo.stat().st_size:
        with open(catalogo, "rb") as leitura:
            leitura.seek(-1, os.SEEK_END)
            if leitura.read(1) != b"\n":
                with open(catalogo, "a", encoding="utf-8") as arquivo:
                    arquivo.write("\n")
                    arquivo.flush()
                    os.fsync(arquivo.fileno())
    with open(catalogo, "a", encoding="utf-8") as arquivo:
        arquivo.write(json.dumps(entrada, ensure_ascii=False, sort_keys=True) + "\n")
        arquivo.flush()
        os.fsync(arquivo.fileno())


def importar(arquivos: dict[str, str | Path], entrada: dict,
             root: str | Path | None = None, *,
             recuperar_ausentes: bool = False) -> dict:
    """Copia as poses e grava a entrada no catálogo (trava + escrita atômica).

    O padrão (`recuperar_ausentes=False`) recusa arquivo ausente ou alterado no
    disco de uma entrada já existente. Com `recuperar_ausentes=True`, quando a
    fonte é idêntica (mesmo sha256), só os arquivos **ausentes** são recriados;
    arquivo alterado, caminho inseguro e fonte divergente continuam recusados.
    """
    root = Path(root or raiz())
    entrada = dict(entrada or {})
    entrada.setdefault("estilo", "neutro")
    entrada.setdefault("templates", ["animado", "dossie"])
    entrada.setdefault("tags", [])
    entrada.setdefault("nomes", [])
    entrada.setdefault("descricao", "")
    entrada.setdefault("criado_em", _agora())
    entrada.setdefault("criado_por", "importacao")
    _validar_entrada(entrada)
    fontes = {pose: Path(caminho) for pose, caminho in (arquivos or {}).items()}
    if not fontes:
        raise ValueError(f"{entrada['id']}: nenhum arquivo para importar")
    for origem in fontes.values():
        if not origem.is_file():
            raise ValueError(f"{entrada['id']}: arquivo {origem} não existe")
        if entrada["tipo"] == "sfx" and "mix" in origem.stem.lower():
            raise ValueError(
                f"{entrada['id']}: mixagem {origem.name} não entra como SFX")
    destinos = _destinos(entrada, fontes)
    shas = {pose: _sha(origem) for pose, origem in fontes.items()}
    if "base" in destinos and "base" not in shas:
        shas["base"] = shas[next(iter(fontes))]

    with _trava(root):
        conhecidos = carregar(root)
        atual = conhecidos.get(entrada["id"])
        if atual is not None:
            if atual.get("sha256") == shas:
                _conferir_arquivos_no_disco(
                    atual, root, recuperar=recuperar_ausentes, fontes=fontes)
                return atual
            raise ValueError(
                f"{entrada['id']}: id já existe com sha diferente; "
                "nunca sobrescreve (crie outro id)")
        for pose, relativo in destinos.items():
            destino = root / relativo
            if destino.exists() and _sha(destino) != shas[pose]:
                raise ValueError(
                    f"{entrada['id']}: {relativo} já existe com sha diferente; "
                    "nunca sobrescreve")
        for pose, relativo in destinos.items():
            destino = root / relativo
            if not (destino.exists() and _sha(destino) == shas[pose]):
                fonte = fontes.get(pose) or fontes[next(iter(fontes))]
                _copiar_atomico(fonte, destino)
        final = dict(entrada)
        final["arquivos"] = destinos
        final["sha256"] = shas
        _pendurar_catalogo(root, final)
    return final


def _reescrever_catalogo(root: Path, entradas: dict[str, dict]) -> None:
    """Reescreve `catalogo.jsonl` inteiro de forma atômica (usado só ao anexar pose)."""
    catalogo = root / CATALOGO
    fd, nome = tempfile.mkstemp(prefix=".catalogo-", dir=str(root))
    os.close(fd)
    temporario = Path(nome)
    try:
        with open(temporario, "w", encoding="utf-8") as arquivo:
            for id_ in sorted(entradas):
                arquivo.write(json.dumps(entradas[id_], ensure_ascii=False,
                                         sort_keys=True) + "\n")
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, catalogo)
    finally:
        if temporario.exists():
            temporario.unlink()


_PASTA_DO_TIPO = {"sfx": "sfx", "ambiente": "ambientes", "personagem": "personagens",
                  "objeto": "objetos", "fundo": "fundos", "mascote": "mascotes"}


def adicionar_pose(id: str, pose: str, arquivo: str | Path, *,
                   entrada_extra: dict | None = None,
                   root: str | Path | None = None) -> dict:
    """Anexa uma pose nova a um asset existente (nunca sobrescreve sha diferente).

    Pose já existente com o mesmo conteúdo é no-op; com conteúdo diferente é
    erro. `origem` e `qa` da entrada nunca são apagados pelo `entrada_extra`.
    O T2 não usa mais este caminho: reuso incompleto gera um asset novo.
    """
    root = Path(root or raiz())
    origem = Path(arquivo)
    if not origem.is_file():
        raise ValueError(f"{id}: arquivo {origem} não existe")
    if not isinstance(pose, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_\-]*", pose):
        raise ValueError(f"{id}: pose inválida {pose!r}")
    with _trava(root):
        # A regravação descarta linhas inválidas: se o catálogo já está
        # danificado, parar antes de copiar a pose e perder a pista do erro.
        danificadas = _linhas_corrompidas(root / CATALOGO)
        if danificadas:
            numeros = ", ".join(str(numero) for numero, _ in danificadas)
            raise ValueError(
                f"{id}: catálogo corrompido nas linhas {numeros}; "
                "corrija antes de adicionar pose (nada foi copiado)")
        entradas = carregar(root)
        entrada = entradas.get(id)
        if entrada is None:
            raise ValueError(f"{id}: id não existe no catálogo")
        tipo = entrada.get("tipo")
        if tipo not in _PASTA_DO_TIPO:
            raise ValueError(f"{id}: tipo inválido {tipo!r}")
        if tipo in ("objeto", "fundo") and pose != "base":
            raise ValueError(f"{id}: {tipo} só aceita a pose 'base'")
        pasta = _PASTA_DO_TIPO[tipo]
        ext = origem.suffix.lower() or ".png"
        relativo = (f"{pasta}/{id}/{pose}{ext}" if tipo in ("personagem", "mascote")
                    else f"{pasta}/{id}{ext}")
        sha = _sha(origem)
        arquivos = dict(entrada.get("arquivos") or {})
        shas = dict(entrada.get("sha256") or {})
        if arquivos.get(pose):
            if shas.get(pose) == sha:
                return entrada
            # Nunca sobrescreve uma pose existente com outro conteúdo.
            raise ValueError(
                f"{id}: pose {pose!r} já existe com sha diferente; nunca sobrescreve")
        destino = root / relativo
        if destino.exists() and _sha(destino) != sha:
            # Nunca sobrescreve: arquivo diferente com o mesmo nome de pose.
            raise ValueError(f"{id}: {relativo} já existe com sha diferente")
        _copiar_atomico(origem, destino)
        atualizada = dict(entrada)
        if entrada_extra:
            for chave, valor in entrada_extra.items():
                antigo = atualizada.get(chave)
                if chave in ("qa", "origem") and isinstance(valor, dict) \
                        and isinstance(antigo, dict):
                    # Metadados da entrada nunca somem; o que já existia ganha.
                    atualizada[chave] = {**valor, **antigo}
                else:
                    atualizada[chave] = valor
        arquivos[pose] = relativo
        shas[pose] = sha
        atualizada["arquivos"] = arquivos
        atualizada["sha256"] = shas
        entradas[id] = atualizada
        _reescrever_catalogo(root, entradas)
    return atualizada


def registrar_uso(id: str, episodio: str, template: str,
                  root: str | Path | None = None) -> dict | None:
    """Uma linha em `usos.jsonl` por asset e episódio (repetir é no-op).

    O T2 registra o uso por caminhos diferentes (imagens no piloto, SFX,
    ambiente e mascote no adaptador) e a retomada pode chamar de novo: o par
    (id, episodio) já registrado não é escrito outra vez. Devolve a linha nova
    ou None quando nada foi gravado.
    """
    root = Path(root or raiz())
    linha = {"id": id, "episodio": episodio, "template": template, "quando": _agora()}
    with _trava(root):
        for antiga in _linhas(_caminho(root, USOS)):
            texto = antiga.strip()
            if not texto:
                continue
            try:
                dados = json.loads(texto)
            except ValueError:
                continue
            if (isinstance(dados, dict) and dados.get("id") == id
                    and dados.get("episodio") == episodio):
                return None
        with open(root / USOS, "a", encoding="utf-8") as arquivo:
            arquivo.write(json.dumps(linha, ensure_ascii=False, sort_keys=True) + "\n")
            arquivo.flush()
            os.fsync(arquivo.fileno())
    return linha


def verificar(root: str | Path | None = None) -> dict:
    """Todo arquivo existe, fica na raiz e bate o sha; áudio tem proveniência."""
    root = Path(root or raiz())
    problemas: list[str] = []
    for numero, motivo in _linhas_corrompidas(root / CATALOGO):
        problemas.append(f"catálogo linha {numero} corrompida ({motivo})")
    entradas = carregar(root)
    for entrada in entradas.values():
        id_ = entrada.get("id")
        try:
            _validar_entrada(entrada)
        except ValueError as erro:
            problemas.append(str(erro))
            continue
        arquivos = entrada.get("arquivos") or {}
        shas = entrada.get("sha256") or {}
        if set(arquivos) != set(shas):
            problemas.append(f"{id_}: arquivos e sha256 divergem")
        for pose, relativo in arquivos.items():
            arquivo = _dentro(root, str(relativo))
            if arquivo is None:
                problemas.append(f"{id_}: caminho fora da biblioteca {relativo}")
                continue
            if not arquivo.is_file():
                problemas.append(f"{id_}: arquivo ausente {relativo}")
                continue
            if shas.get(pose) != _sha(arquivo):
                problemas.append(f"{id_}: sha256 não bate em {relativo}")
    return {"ok": not problemas, "assets": len(entradas), "problemas": problemas}


# --------------------------------------------------------------------------
# importadores
# --------------------------------------------------------------------------
def _duracao_wav(caminho: Path) -> float | None:
    try:
        import wave

        with wave.open(str(caminho), "rb") as wav:
            taxa = wav.getframerate()
            return round(wav.getnframes() / float(taxa), 3) if taxa else None
    except (OSError, EOFError, ValueError):
        return None


def _entrada_audio(id_: str, pasta: Path, *, tags=None, duracao=None) -> dict:
    return {
        "id": id_,
        "tipo": "sfx",
        "estilo": "neutro",
        "templates": ["animado", "dossie"],
        "tags": tags or _termos(id_),
        "nomes": [],
        "descricao": id_.replace("_", " "),
        "duracao_s": duracao,
        "origem": {
            "fonte": "piloto",
            "pagina": NOTA_PILOTO,
            "autor": "desconhecido",
            "licenca": "Pixabay Content License",
        },
        "qa": {"aprovado": True,
               "nota": "proveniência do piloto El Silbón (2026-12-09): página/autor desconhecidos"},
    }


def importar_manifesto(manifesto: str | Path, pasta: str | Path, *,
                       recuperar_ausentes: bool = False,
                       falhas: list[str] | None = None) -> list[str]:
    """Manifesto JSONL do downloader: id, arquivo, titulo, pagina, autor, licenca...

    Item danificado (JSON inválido, linha sem `arquivo`, caminho inseguro,
    arquivo ausente ou sha divergente) é relatado no stderr e em `falhas`, e
    **não** impede os demais itens. A lista devolvida tem só os ids importados.
    """
    base = Path(pasta)
    importados: list[str] = []
    falhas = falhas if falhas is not None else []

    def relatar(numero: int, motivo: str) -> None:
        texto = f"manifesto linha {numero}: {motivo}"
        falhas.append(texto)
        print(f"biblioteca: {texto}", file=sys.stderr, flush=True)

    for numero, linha in enumerate(_linhas(Path(manifesto)), 1):
        texto = linha.strip()
        if not texto:
            continue
        try:
            dados = json.loads(texto)
        except ValueError:
            relatar(numero, "JSON inválido")
            continue
        if not isinstance(dados, dict):
            relatar(numero, "linha não é um objeto JSON")
            continue
        id_ = _slug(dados.get("id") or Path(str(dados.get("arquivo"))).stem)
        bruto = dados.get("arquivo")
        if not bruto:
            relatar(numero, f"{id_}: sem `arquivo`")
            continue
        fonte = _dentro(base, bruto)
        if fonte is None:
            relatar(numero, f"arquivo {bruto!r} precisa ser relativo "
                            "e ficar dentro de --pasta")
            continue
        entrada = {
            "id": id_,
            "tipo": dados.get("tipo") or "sfx",
            "estilo": dados.get("estilo") or "neutro",
            "templates": dados.get("templates") or ["animado", "dossie"],
            "tags": dados.get("tags") or _termos(id_),
            "nomes": dados.get("nomes") or [],
            "descricao": dados.get("titulo") or dados.get("descricao") or "",
            "duracao_s": dados.get("duracao_s"),
            "origem": {
                "fonte": dados.get("fonte") or "pixabay",
                "pagina": dados.get("pagina") or "",
                "autor": dados.get("autor") or "",
                "licenca": dados.get("licenca") or "",
            },
            "criado_por": "importacao",
            "qa": {"aprovado": True},
        }
        if entrada["tipo"] == "sfx" and "mix" in Path(fonte).stem.lower():
            # Mixagem é pulada de propósito (mesma regra do piloto): avisa sem
            # contar falha, para o manifesto que só tem mixagens sair com 0.
            print(f"biblioteca: {fonte.name} é mixagem; não entra como SFX",
                  file=sys.stderr, flush=True)
            continue
        try:
            importar({"base": fonte}, entrada,
                     recuperar_ausentes=recuperar_ausentes)
        except (ValueError, OSError) as erro:
            relatar(numero, str(erro))
            continue
        importados.append(id_)
    return importados


def _arquivos_piloto(pasta: Path) -> dict[str, dict]:
    """Agrupa a pasta de um piloto em entradas prontas para importar."""
    grupos: dict[str, dict] = {}

    def grupo(id_: str, tipo: str, estilo: str, tags=None) -> dict:
        return grupos.setdefault(id_, {
            "id": id_, "tipo": tipo, "estilo": estilo,
            "templates": ["animado", "dossie"], "tags": tags or _termos(id_),
            "nomes": [], "descricao": id_.replace("_", " "),
            "arquivos": {}, "origem": {"fonte": "piloto", "pagina": NOTA_PILOTO,
                                      "autor": "desconhecido"},
            "criado_por": "importacao-piloto", "qa": {"aprovado": True},
        })

    mascote_dir = pasta / "mascote"
    if mascote_dir.is_dir():
        for png in sorted(mascote_dir.glob("*.png")):
            if "_raw" in png.stem:
                continue
            grupo("mascote_menino", "mascote", "t2_recorte",
                  tags=["mascote", "menino", "boy"])
            grupos["mascote_menino"]["arquivos"][_slug(png.stem)] = png

    # Áudio do piloto NÃO entra: a política exige página E autor conhecidos, e
    # os WAVs do piloto só têm "desconhecido". `importar_piloto` relata os
    # pulados; o resto (mascote, personagens, objetos, fundos) entra normal.

    img_dir = pasta / "piloto-silbon-img"
    if img_dir.is_dir():
        for png in sorted(img_dir.glob("*.png")):
            if png.name.startswith("mascote_"):
                continue
            if "__" in png.stem:
                id_, pose = png.stem.split("__", 1)
            else:
                id_, pose = png.stem, "base"
            id_ = _slug(id_)
            pose = _slug(pose)
            if png.stem.startswith("bg_"):
                grupo(id_, "fundo", "t2_recorte")
            elif id_.startswith("silbon") or id_ in ("abuela", "cachorro"):
                grupo(id_, "personagem", "t2_recorte")
            else:
                grupo(id_, "objeto", "t2_recorte")
            grupos[id_]["arquivos"][pose] = png
    return grupos


def _audios_pulados_piloto(base: Path) -> list[Path]:
    """WAVs do piloto que ficam de fora por falta de página/autor conhecidos."""
    audio_dir = base / "sfx-processados"
    if not audio_dir.is_dir():
        return []
    return sorted(audio_dir.glob("*.wav"))


def importar_piloto(pasta: str | Path, *,
                    recuperar_ausentes: bool = False,
                    falhas: list[str] | None = None) -> list[str]:
    """Semeia a biblioteca a partir de uma pasta de piloto.

    Item danificado é relatado no stderr e em `falhas`, e não impede os demais.
    """
    base = Path(pasta)
    if not base.is_dir():
        raise ValueError(f"pasta do piloto não existe: {base}")
    importados: list[str] = []
    falhas = falhas if falhas is not None else []
    for id_, entrada in sorted(_arquivos_piloto(base).items()):
        arquivos = entrada.pop("arquivos")
        try:
            importar(arquivos, entrada,
                     recuperar_ausentes=recuperar_ausentes)
        except (ValueError, OSError) as erro:
            detalhe = str(erro)
            texto = detalhe if detalhe.startswith(f"{id_}:") else f"{id_}: {detalhe}"
            falhas.append(texto)
            print(f"biblioteca: não importou {texto}", file=sys.stderr, flush=True)
            continue
        importados.append(id_)
    for wav in _audios_pulados_piloto(base):
        print(f"biblioteca: áudio pulado (sem página/autor próprios): {wav.name}",
              file=sys.stderr, flush=True)
    return importados


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _montar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m dramamuse.biblioteca",
        description="Biblioteca de assets do dramaMuse (catálogo e verificação).")
    acao = parser.add_mutually_exclusive_group(required=True)
    acao.add_argument("--listar", action="store_true", help="lista o catálogo")
    acao.add_argument("--verificar", action="store_true",
                      help="confere arquivos, sha256 e proveniência")
    acao.add_argument("--importar-manifesto", metavar="MANIFESTO",
                      help="importa um manifesto JSONL do downloader")
    acao.add_argument("--importar-piloto", metavar="PASTA",
                      help="semeia a partir de uma pasta de piloto")
    parser.add_argument("--tipo", help="filtra --listar por tipo")
    parser.add_argument("--pasta", help="pasta base do --importar-manifesto")
    parser.add_argument(
        "--recuperar-ausentes", action="store_true",
        help="reimporta recriando só arquivos ausentes cuja fonte tem o mesmo "
             "sha256 do catálogo (nunca sobrescreve alterados)")
    return parser


def main(argv=None) -> int:
    args = _montar_parser().parse_args(argv)
    try:
        if args.listar:
            for entrada in listar(args.tipo):
                arquivos = ", ".join((entrada.get("arquivos") or {}).values())
                print(f"{entrada['id']}\t{entrada.get('tipo')}\t"
                      f"{entrada.get('estilo')}\t{arquivos}")
            return 0
        if args.verificar:
            resultado = verificar()
            for problema in resultado["problemas"]:
                print(problema)
            print(f"biblioteca: {resultado['assets']} assets; "
                  f"{'ok' if resultado['ok'] else 'problemas'}")
            return 0 if resultado["ok"] else 1
        if args.importar_manifesto:
            if not args.pasta:
                print("--importar-manifesto exige --pasta", file=sys.stderr)
                return 2
            falhas: list[str] = []
            ids = importar_manifesto(
                args.importar_manifesto, args.pasta,
                recuperar_ausentes=args.recuperar_ausentes, falhas=falhas)
            print(f"importados: {len(ids)}")
            if falhas:
                print(f"falhas: {len(falhas)} (itens relatados acima)",
                      file=sys.stderr)
                return 1
            return 0
        if args.importar_piloto:
            falhas = []
            ids = importar_piloto(
                args.importar_piloto,
                recuperar_ausentes=args.recuperar_ausentes, falhas=falhas)
            print(f"importados: {len(ids)}")
            if falhas:
                print(f"falhas: {len(falhas)} (itens relatados acima)",
                      file=sys.stderr)
                return 1
            return 0
    except (ValueError, OSError) as erro:
        print(f"biblioteca: {erro}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
