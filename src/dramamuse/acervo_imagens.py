"""Acervo versionado de imagens + pedidos roteiro→imagem (OIT-140).

Regras do MVP do rig 3D: versão imutável com `sha256`, estados
`proposta|aprovada|rejeitada` e aprovação sempre humana (CLI); sem LLM.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import os
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import estilo_xilogravura as estilo
from .utils import sem_bearer, slugify

ESTILO_NOME = "xilogravura-sombria"
STATUS = ("proposta", "aprovada", "rejeitada")
INDICE = "indice.json"
TRAVA = ".trava"
# So o slot sem referencia aprovada (`dalva`) fica de fora (nada de rosto inventado).
REFERENCIAS: dict[str, str | None] = {"dalva": None}
CAMPOS_IDENTIDADE = ("personagem", "emocao", "pose", "cenario")


def _raiz(raiz=None) -> Path:
    if raiz is None:
        raiz = os.getenv("DRAMAMUSE_ACERVO") or "assets/acervo"
    return Path(raiz).expanduser()


def _normalizar(texto: object) -> str:
    return " ".join(str(texto or "").split()).casefold()


def _texto(valor: object) -> str | None:
    if isinstance(valor, (list, tuple)):
        valor = ", ".join(str(v) for v in valor if str(v).strip())
    texto = " ".join(str(valor or "").split())
    return texto or None


def _lista(valor: object) -> list[str]:
    if valor is None:
        return []
    if isinstance(valor, str):
        itens = valor.split(",")
    elif isinstance(valor, (list, tuple)):
        itens = [str(v) for v in valor]
    else:
        itens = [str(valor)]
    return [" ".join(i.split()) for i in itens if str(i).strip()]


@dataclass
class Necessidade:
    descricao: str
    personagem: str | None = None
    emocao: str | None = None
    pose: str | None = None
    cenario: str | None = None
    props: list[str] = field(default_factory=list)

    @property
    def chave(self) -> str:
        """personagem/emocao/pose/cenario quando presentes; senao slug + hash."""
        partes = [slugify(v, 20) for v in (self.personagem, self.emocao, self.pose,
                                           self.cenario) if isinstance(v, str) and v]
        if partes:
            return "-".join(partes)[:80]
        resumo = hashlib.sha256(_normalizar(self.descricao).encode("utf-8")).hexdigest()[:8]
        return f"{slugify(self.descricao, 60)}-{resumo}"


def referencia(necessidade: Necessidade, raiz=None) -> dict | None:
    if not necessidade.personagem:
        return None
    slug = slugify(necessidade.personagem)
    candidatas = [a for a in carregar(raiz) if a.get("status") == "aprovada"
                  and a.get("tipo") == "referencia_canonica_rosto"
                  and slugify(str(a.get("personagem") or "")) == slug]
    return max(candidatas, key=lambda a: a["versao"], default=None)


def aguarda_referencia(necessidade: Necessidade, raiz=None) -> bool:
    if not necessidade.personagem:
        return False
    slug = slugify(necessidade.personagem)
    return slug in REFERENCIAS and REFERENCIAS[slug] is None and referencia(necessidade, raiz) is None


def _sha256(arquivo: Path) -> str:
    resumo = hashlib.sha256()
    with arquivo.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            resumo.update(bloco)
    return resumo.hexdigest()


@contextlib.contextmanager
def _trava(raiz: Path):
    raiz.mkdir(parents=True, exist_ok=True)
    with (raiz / TRAVA).open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(trava, fcntl.LOCK_UN)


def _gravar_indice(raiz: Path, assets: list[dict]) -> None:
    """Escrita atomica: tmp no mesmo diretorio + `os.replace`."""
    destino = raiz / INDICE
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=raiz, suffix=".tmp", delete=False,
                                         encoding="utf-8") as f:
            tmp = f.name
            json.dump({"schema": 1, "assets": assets}, f, ensure_ascii=False,
                      indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, destino)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def carregar(raiz=None) -> list[dict]:
    """Le e valida o indice: status, (id, versao) unico, arquivo na raiz, sha256."""
    base = _raiz(raiz).resolve()
    caminho = base / INDICE
    if not caminho.exists():
        return []
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assets = dados.get("assets") if isinstance(dados, dict) else None
    if not isinstance(assets, list):
        raise ValueError("indice do acervo invalido: assets ausente")
    vistos: set[tuple] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError("indice do acervo invalido: asset nao e objeto")
        if not isinstance(asset.get("id"), str) or not asset["id"]:
            raise ValueError("indice do acervo invalido: id ausente")
        if (not isinstance(asset.get("versao"), int) or isinstance(asset["versao"], bool)
                or asset["versao"] < 1):
            raise ValueError(f"versao invalida no acervo: {asset.get('versao')!r}")
        if asset.get("status") not in STATUS:
            raise ValueError(f"status invalido no acervo: {asset.get('status')!r}")
        chave = (asset.get("id"), asset.get("versao"))
        if chave in vistos:
            raise ValueError(f"asset duplicado no acervo: {chave}")
        vistos.add(chave)
        arquivo = Path(str(asset.get("arquivo") or ""))
        if not arquivo or arquivo.is_absolute():
            raise ValueError(f"arquivo do acervo precisa ser relativo: {asset.get('arquivo')!r}")
        alvo = (base / arquivo).resolve()
        if base != alvo and base not in alvo.parents:
            raise ValueError(f"arquivo do acervo fora da raiz: {asset.get('arquivo')}")
        if not alvo.is_file():
            raise ValueError(f"arquivo do acervo ausente: {asset.get('arquivo')}")
        if _sha256(alvo) != asset.get("sha256"):
            raise ValueError(f"sha256 divergente no acervo: {asset.get('arquivo')}")
    return assets


def _normalizar_campo(texto: object) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", _normalizar(texto))
                   if not unicodedata.combining(c))


def _campos_batem(asset: dict, necessidade: Necessidade) -> bool:
    for campo in CAMPOS_IDENTIDADE:
        valor = getattr(necessidade, campo)
        if valor and _normalizar_campo(asset.get(campo)) != _normalizar_campo(valor):
            return False
    props = _lista(asset.get("props"))
    if not all(prop in props for prop in necessidade.props):
        return False
    if necessidade.personagem and not any((necessidade.emocao, necessidade.pose, necessidade.cenario)):
        descricao = asset.get("descricao")
        if descricao is not None:
            return _normalizar(descricao) == _normalizar(necessidade.descricao)
        return asset.get("prompt") == estilo.prompt_final(necessidade.descricao)
    return True


def _cena_compativel(asset: dict, necessidade: Necessidade) -> bool:
    return (not str(asset.get("tipo") or "").startswith("referencia_canonica_")
            and asset.get("id") == necessidade.chave and _campos_batem(asset, necessidade))


def buscar(necessidade: Necessidade, raiz=None) -> dict | None:
    """So assets `aprovada` da mesma chave, com os campos informados batendo."""
    candidatos = [a for a in carregar(raiz)
                  if a.get("status") == "aprovada"
                  and _cena_compativel(a, necessidade)]
    return max(candidatos, key=lambda a: a["versao"]) if candidatos else None


def propostas_pendentes(necessidade: Necessidade, raiz=None) -> list[dict]:
    return [a for a in carregar(raiz)
            if a.get("status") == "proposta" and _cena_compativel(a, necessidade)]


def proxima_versao(necessidade: Necessidade, raiz=None) -> int:
    versoes = [a["versao"] for a in carregar(raiz) if a.get("id") == necessidade.chave]
    return max(versoes, default=0) + 1


def registrar_proposta(necessidade: Necessidade, origem: str | Path, *,
                       raiz=None, versao: int | None = None,
                       prompt: str = "", seed: int = 0, modelo: str = "",
                       custo_usd: float | None = 0.0, _ja_travado: bool = False) -> dict:
    """Grava a proxima versao como `proposta`; nunca sobrescreve (O_EXCL)."""
    dados = Path(origem).read_bytes()
    if not dados:
        raise ValueError("imagem vazia: proposta recusada")
    base = _raiz(raiz)
    with contextlib.nullcontext() if _ja_travado else _trava(base):
        assets = carregar(base)
        esperada = max([a["versao"] for a in assets
                        if a.get("id") == necessidade.chave], default=0) + 1
        if versao is not None and versao != esperada:
            raise RuntimeError(f"versao {versao} nao e a proxima de {necessidade.chave} "
                               f"(esperada {esperada})")
        versao = esperada
        relativo = Path("imagens") / necessidade.chave / f"v{versao:03d}.jpg"
        destino = base / relativo
        destino.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(dados)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            destino.unlink(missing_ok=True)
            raise
        entrada = {
            "id": necessidade.chave,
            "versao": versao,
            "status": "proposta",
            "descricao": necessidade.descricao,
            "personagem": necessidade.personagem,
            "emocao": necessidade.emocao,
            "pose": necessidade.pose,
            "cenario": necessidade.cenario,
            "props": list(necessidade.props),
            "tags": [slugify(v) for v in
                     (necessidade.personagem, necessidade.emocao, necessidade.pose,
                      necessidade.cenario) if v],
            "prompt": prompt,
            "seed": seed,
            "modelo": modelo,
            "estilo": ESTILO_NOME,
            "custo_usd": float(custo_usd) if custo_usd is not None else None,
            "sha256": hashlib.sha256(dados).hexdigest(),
            "arquivo": relativo.as_posix(),
            "criado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        assets.append(entrada)
        try:
            _gravar_indice(base, assets)
        except BaseException:
            destino.unlink(missing_ok=True)
            raise
    return entrada


def _mudar_status(ident: str, versao: int, status: str, raiz=None) -> dict:
    if status not in ("aprovada", "rejeitada"):
        raise ValueError(f"status alvo invalido: {status}")
    base = _raiz(raiz)
    with _trava(base):
        assets = carregar(base)
        alvo = [a for a in assets if a.get("id") == ident and a.get("versao") == versao]
        if not alvo:
            raise RuntimeError(f"asset {ident} v{versao} nao existe no acervo")
        alvo[0]["status"] = status
        _gravar_indice(base, assets)
        return alvo[0]


def aprovar(ident: str, versao: int, raiz=None) -> dict:
    """Aprovacao e humana: so a CLI chama isto."""
    return _mudar_status(ident, versao, "aprovada", raiz)


def rejeitar(ident: str, versao: int, raiz=None) -> dict:
    return _mudar_status(ident, versao, "rejeitada", raiz)


def _primeiro_personagem(valor: object) -> str | None:
    if isinstance(valor, (list, tuple)):
        valor = valor[0] if valor else None
        if isinstance(valor, dict):
            valor = valor.get("nome") or valor.get("personagem")
    texto = str(valor or "")
    for separador in (";", "/", "&", " e "):
        texto = texto.replace(separador, ",")
    primeiro = next((p.strip() for p in texto.split(",") if p.strip()), "")
    return slugify(primeiro) if primeiro else None


def _necessidade(cena: dict, imagem: dict) -> Necessidade:
    def campo(nome: str):
        valor = _texto(imagem.get(nome))
        return valor if valor else _texto(cena.get(nome))

    descricao = (_texto(imagem.get("descricao")) or _texto(imagem.get("prompt_imagem"))
                 or _texto(cena.get("prompt_imagem")) or "")
    props = _lista(imagem.get("props")) or _lista(cena.get("props"))
    personagens = imagem.get("personagens")
    if personagens in (None, "", []):
        personagens = cena.get("personagens")
    return Necessidade(
        descricao=descricao,
        personagem=_primeiro_personagem(personagens),
        emocao=campo("emocao"), pose=campo("pose"), cenario=campo("cenario"),
        props=props,
    )


def pedidos_do_roteiro(roteiro: dict, cena: int | None = None) -> list[Necessidade]:
    """Cenas do roteiro viram pedidos; `cena` e 1-based (None = todas)."""
    cenas = roteiro.get("cenas") or []
    if not isinstance(cenas, list):
        raise ValueError("roteiro invalido: cenas precisa ser lista")
    if cena is None:
        indices = list(range(len(cenas)))
    else:
        if not isinstance(cena, int) or isinstance(cena, bool) or not 1 <= cena <= len(cenas):
            raise ValueError(f"--cena fora do roteiro: {cena} (1..{len(cenas)})")
        indices = [cena - 1]
    pedidos: list[Necessidade] = []
    for i in indices:
        atual = cenas[i] if isinstance(cenas[i], dict) else {}
        tomadas = atual.get("imagens") or []
        if tomadas:
            pedidos.extend(_necessidade(atual, img if isinstance(img, dict) else
                                        {"descricao": img} if isinstance(img, str) else {})
                           for img in tomadas)
        else:
            pedidos.append(_necessidade(atual, {}))
    return [p for p in pedidos if p.descricao]


def _gerar_arte(necessidade: Necessidade, versao: int, gerador: str,
                destino: str, referencia_arquivo: Path | None = None) -> tuple[str, float | None]:
    prompt = estilo.prompt_final(necessidade.descricao)
    if gerador == "mock":
        from .minimax import _placeholder
        _placeholder(prompt, destino)
        return "mock", 0.0
    if gerador != "runware":
        raise ValueError(f"gerador desconhecido: {gerador}")
    chave = sem_bearer(os.getenv("RUNWARE_API_KEY", ""))
    if not chave:
        raise RuntimeError("RUNWARE_API_KEY ausente: --gerador runware exige a chave no ambiente")
    from .minimax import _gerar_runware
    custo: dict = {}
    argumentos = {}
    if referencia_arquivo is not None:
        import base64
        argumentos["referencia"] = "data:image/jpeg;base64," + base64.b64encode(
            referencia_arquivo.read_bytes()).decode("ascii")
    _gerar_runware(prompt, destino, key=chave, model=estilo.MODELO,
                   seed=estilo.seed_para(versao), custo=custo,
                   width=estilo.LARGURA, height=estilo.ALTURA, **argumentos)
    return estilo.MODELO, float(custo["usd"]) if "usd" in custo else None


def _planejar(roteiro: dict, *, cena: int | None = None, raiz=None, gerar: bool = False,
             gerador: str = "mock", teto_usd: float = 0.01) -> dict:
    base = _raiz(raiz)
    reaproveitado: list[dict] = []
    faltando: list[dict] = []
    aguarda: list[dict] = []
    pendentes_plano: list[dict] = []
    gerado: list[dict] = []
    teto_atingido: list[str] = []
    custo_total = 0.0
    custo_teto = 0.0
    custo_reserva = estilo.CUSTO_ESTIMADO_USD
    for necessidade in pedidos_do_roteiro(roteiro, cena):
        chave = necessidade.chave
        if aguarda_referencia(necessidade, base):
            aguarda.append({"chave": chave, "personagem": necessidade.personagem})
            continue
        aprovada = buscar(necessidade, base)
        if aprovada is not None:
            reaproveitado.append({"chave": chave, "versao": aprovada["versao"],
                                  "arquivo": aprovada["arquivo"]})
            continue
        pendentes = propostas_pendentes(necessidade, base)
        if pendentes:
            pendente = max(pendentes, key=lambda a: a["versao"])
            pendentes_plano.append({"chave": chave, "versao": pendente["versao"],
                                    "arquivo": pendente["arquivo"]})
            continue
        ref = referencia(necessidade, base)
        item = {"chave": chave, "descricao": necessidade.descricao}
        if ref:
            item["referencia"] = ref["arquivo"]
        faltando.append(item)
        if not gerar:
            continue
        if gerador == "runware" and custo_teto + custo_reserva > teto_usd:
            # teto vale para a proxima chamada: sem saldo para ela, nao chama.
            teto_atingido.append(chave)
            continue
        versao = proxima_versao(necessidade, base)
        with tempfile.TemporaryDirectory() as tmp:
            temporario = os.path.join(tmp, "arte.jpg")
            if ref:
                modelo, custo_usd = _gerar_arte(necessidade, versao, gerador, temporario,
                                                referencia_arquivo=base / ref["arquivo"])
            else:
                modelo, custo_usd = _gerar_arte(necessidade, versao, gerador, temporario)
            entrada = registrar_proposta(
                necessidade, temporario, raiz=base, versao=versao,
                prompt=estilo.prompt_final(necessidade.descricao),
                seed=estilo.seed_para(versao), modelo=modelo, custo_usd=custo_usd,
                _ja_travado=True)
            if custo_usd is None:
                raise RuntimeError("Runware nao informou custo; imagem preservada como proposta; "
                                   "interrompido para proteger o teto")
        gerado.append({"chave": chave, "versao": entrada["versao"],
                       "arquivo": entrada["arquivo"],
                       "custo_usd": entrada["custo_usd"]})
        custo_total = round(custo_total + entrada["custo_usd"], 6)
        custo_teto = round(custo_teto + max(entrada["custo_usd"], estilo.CUSTO_ESTIMADO_USD)
                           if gerador == "runware" else custo_teto, 6)
        custo_reserva = max(custo_reserva, entrada["custo_usd"])
    return {"acervo": str(base), "cena": cena, "reaproveitado": reaproveitado,
            "faltando": faltando, "aguarda_referencia": aguarda,
            "proposta_pendente": pendentes_plano, "gerado": gerado,
            "teto_atingido": teto_atingido, "custo_usd": custo_total}


def _validar_teto(teto_usd: float) -> None:
    if not math.isfinite(teto_usd) or teto_usd <= 0:
        raise ValueError("--teto-usd exige numero finito e positivo")


def planejar(roteiro: dict, *, cena: int | None = None, raiz=None, gerar: bool = False,
             gerador: str = "mock", teto_usd: float = 0.01) -> dict:
    _validar_teto(teto_usd)
    if gerar:
        with _trava(_raiz(raiz)):
            return _planejar(roteiro, cena=cena, raiz=raiz, gerar=True,
                             gerador=gerador, teto_usd=teto_usd)
    return _planejar(roteiro, cena=cena, raiz=raiz, gerar=False,
                     gerador=gerador, teto_usd=teto_usd)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m dramamuse.acervo_imagens",
        description="Acervo de imagens xilogravura: planejar, aprovar e rejeitar.")
    sub = parser.add_subparsers(dest="comando", required=True)

    plan = sub.add_parser("planejar", help="roteiro -> pedidos de imagem (consulta o acervo)")
    plan.add_argument("roteiro")
    plan.add_argument("--cena", type=int, default=None)
    plan.add_argument("--acervo", default=None)
    plan.add_argument("--gerar", action="store_true")
    plan.add_argument("--gerador", choices=("mock", "runware"), default="mock")
    plan.add_argument("--teto-usd", type=float, default=0.01)
    plan.add_argument("--confirmo-custo", action="store_true")

    for nome in ("aprovar", "rejeitar"):
        cmd = sub.add_parser(nome, help=f"marca o asset como {'aprovado' if nome == 'aprovar' else 'rejeitado'}")
        cmd.add_argument("id")
        cmd.add_argument("versao", type=int)
        cmd.add_argument("--acervo", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.comando == "planejar":
            _validar_teto(args.teto_usd)
            if args.gerar and args.gerador == "runware" and not args.confirmo_custo:
                raise ValueError("--gerador runware exige --confirmo-custo (chamada paga)")
            roteiro = json.loads(Path(args.roteiro).read_text(encoding="utf-8"))
            plano = planejar(roteiro, cena=args.cena, raiz=args.acervo,
                             gerar=args.gerar, gerador=args.gerador,
                             teto_usd=args.teto_usd)
            print(json.dumps(plano, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        funcao = aprovar if args.comando == "aprovar" else rejeitar
        entrada = funcao(args.id, args.versao, raiz=args.acervo)
        print(json.dumps(entrada, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError) as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
