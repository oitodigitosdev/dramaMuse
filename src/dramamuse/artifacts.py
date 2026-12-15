"""Episode-owned verification snapshots and canonical slot leases."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
import unicodedata
import uuid
import re
from urllib.parse import urlsplit
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .contrato import perfil

POLICY = "artifact-binding-v2"
FIXED = ("short.mp4", "roteiro.json", "manifesto.json", "post.md", "continuidade.txt", "legendas.srt",
         "legendas.ass", "credito.txt", "direitos.json", "capa.json", "capa.jpg", "temporada.json", "narracao.mp3", "alinhamento.json",
         "remotion_episode.tsx", "plano_visual.json", "cortes_montagem.json")
PATTERNS = ("fala-*.mp3", "fala-*.wav", "cena-*.png", "imagem-*.png",
            "recorte-*.png", "fundo-*.png")
# CoW reflink (Linux FICLONE) evita duplicar blocos em Btrfs/XFS mantendo
# isolamento real de inode contra sobrescrita in-place (`ffmpeg -y`).
_FICLONE = 0x40049409
_REFLINK_EXTS = frozenset({".mp4", ".png", ".jpg", ".mp3", ".wav"})

# Fonte unica dos donos autorizados a gravar cada artefato de episodio no disco.
# O lint AST em tests/test_regras_repo.py bloqueia gravacoes estaticamente
# resolviveis fora desta tabela (open/builtins.open/io.open/codecs.open,
# Path.open/write_text/write_bytes, atomic_json, json.dump, shutil.copy*/move,
# os.replace/rename). Chave com `*` casa por sufixo (o relatorio de custo leva
# o nome do staging) e tupla vazia significa artefato legado que ninguem pode
# gravar. Limites da analise estatica: alias de `open`, caminho recebido pronto
# por parametro e `shutil.copy2(src, "<pasta>")` passando apenas o diretorio.
DONOS: dict[str, tuple[str, ...]] = {
    # O relatorio de custo do staging e criado por quem gera e copiado por quem
    # adota um staging orfao; sao o mesmo papel em momentos distintos.
    "*.custo-runware.json": ("pipeline.rodar_tema", "recuperacao.adotar_orfao"),
    ".verificacao-attempt.json": ("artifacts.invalidate",),
    "alinhamento.json": ("alinhamento.gravar_alinhamento",),
    "capa.jpg": ("capa._salvar_capa",),
    "capa.json": ("capa.gravar_capa_json",),
    "continuidade.txt": (),  # legado da serie: so leitura
    "cortes_montagem.json": ("remotion_m4.gravar_cortes_montagem",),
    "credito.txt": ("artifacts.gravar_credito",),
    "direitos.json": ("artifacts.record_render_rights",),
    "gastos.jsonl": ("gastos._gravar", "recuperacao.retomar"),
    "legendas.ass": ("subs.escrever_ass",),
    "legendas.srt": ("subs.escrever_srt",),
    "manifesto.json": ("manifesto._gravar",),
    "narracao.mp3": ("tts._concatenar",),
    "plano-imagens.json": (),  # legado da fabrica: so leitura
    "plano_visual.json": (
        "remotion_m4._carregar_ou_gerar_plano",
        "remotion_m4.preparar_assets_plano_visual",
    ),
    "post.md": ("pipeline.escrever_post",),
    # Medicoes da pre-checagem visual dos stills (calibracao posterior com o MP4).
    "prechecagem_visual.json": ("prechecagem_visual.gravar_medicoes",),
    "prova.jpg": ("verificar._gravar_prova",),
    "publicacao.json": ("journal_publicacao.Journal.save",),
    "publicacao.legacy-*.json": ("journal_publicacao.Journal.migrate",),
    "recuperacao.json": ("recuperacao.salvar",),
    "recusa.json": ("modelado.recusar_referencia",),
    "remotion_episode.tsx": ("remotion_m4.montar_remotion_m4",),
    # Resposta crua do M4 em cada etapa: plano visual, geracao, correcao e
    # revisao visual, para diagnosticar falha sem repetir a chamada paga.
    "remotion_m4_raw-*.txt": (
        "remotion_m4.gerar_plano_visual",
        "remotion_m4.montar_remotion_m4",
        "remotion_m4._revisar_visual",
    ),
    "roteiro.json": ("pipeline.gravar_roteiro",),
    "run.json": ("custo.Orcamento.gravar",),
    # O render grava, ja com a capa do frame 0 na passada final, e a cartela
    # final (legado) emenda o fim: etapas distintas que reescrevem o mesmo video.
    # T2: o piloto grava o proprio mp4 e o adaptador o entrega como short.mp4.
    "short.mp4": (
        "render.montar",
        "render.montar_tomadas",
        "capa._cartela_final",
        "templates.animado.renderizar_animado",
        "templates.ilustrado.renderizar_ilustrado",
    ),
    "temporada.json": (),  # legado da serie: so leitura
    "trocas.json": ("modelado.trocas_salvas",),
    "verificacao.json": ("artifacts.gravar_verificacao",),
    # Legado: so e lido (e o marcador apagado); ninguem pode gravar de novo.
    "publicacao-tentativa.json": (),
    "recorte-*.png": ("remotion_m4.preparar_assets_plano_visual",),
    "fundo-*.png": ("remotion_m4.preparar_assets_plano_visual",),
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, value):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, sort_keys=True, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def slot(pasta):
    target = Path(pasta).resolve()
    parent = target.parent.resolve()
    locks = parent / ".locks"
    locks.mkdir(exist_ok=True, parents=True)
    key = hashlib.sha256(str(parent / target.name).encode()).hexdigest()
    with open(locks / (key + ".lock"), "a+b") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lease, fcntl.LOCK_UN)


def inventory(pasta):
    pasta = Path(pasta)
    names = set(FIXED)
    for pattern in PATTERNS:
        names.update(p.name for p in pasta.glob(pattern))
    result = {}
    for name in sorted(names):
        p = pasta / name
        if p.is_symlink():
            raise RuntimeError(f"artifact symlink refused: {name}")
        result[name] = sha(p) if p.is_file() else None
    return result


def owned_image(pasta, name):
    if not isinstance(name, str) or not re.fullmatch(r"(?:imagem|cena)-[0-9]+\.png", name):
        raise RuntimeError("manifest image must be an owned inventory basename")
    path = Path(pasta) / name
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(f"manifest image missing or symlink refused: {name}")
    return path


def validate_dependencies(pasta):
    manifest = json.loads((Path(pasta) / "manifesto.json").read_text())
    for tomada in manifest.get("tomadas") or []:
        owned_image(pasta, tomada.get("imagem"))


def contract(pasta):
    manifest = json.loads((Path(pasta) / "manifesto.json").read_text())
    from .contrato import perfil_ativo
    ct = perfil(manifest["perfil"]) if manifest.get("perfil") else perfil_ativo()
    return json.loads(json.dumps(asdict(ct)))


def gravar_verificacao(pasta, dados) -> None:
    """Grava `verificacao.json` na pasta do episodio (dono unico)."""
    atomic_json(Path(pasta) / "verificacao.json", dados)


def invalidate(pasta, state="rejected"):
    path = Path(pasta)
    attempt = uuid.uuid4().hex
    if path.is_dir():
        atomic_json(path / ".verificacao-attempt.json", {"attempt": attempt})
        gravar_verificacao(path, {"ok": False, "schema": 2, "state": state,
                                  "policy": POLICY, "attempt": attempt})
    return attempt


def verifier_policy():
    root = Path(__file__).parent
    names = ("artifacts.py", "verificar.py", "contrato.py", "subs.py",
             "audiovisual.py", "temas.py", "estilo_xilogravura.py",
             "abertura.py", "modelado.py", "templates/registro.py",
             "roteiros/registro.py", "roteiros/catalogo.json")
    from .audiovisual import PoliticaAV
    from . import temas
    base_jev = os.getenv("TYPESAFE_BASE", temas.BASE_JEV_PADRAO).rstrip("/")
    return {"source": {name: sha(root / name) if (root / name).is_file() else None for name in names},
            "jev_modelo": os.getenv("TYPESAFE_MODELO", temas.MODELO_JEV_PADRAO),
            "jev_provedor_sha256": hashlib.sha256(base_jev.encode("utf-8")).hexdigest(),
            "audiovisual_defaults": asdict(PoliticaAV()),
            "profile_motion": "required-when-contract-declares-shots"}


def _copiar_isolado(src: Path, dst: Path) -> None:
    if src.suffix.lower() in _REFLINK_EXTS and hasattr(fcntl, "ioctl"):
        try:
            with src.open("rb") as f_src, dst.open("wb") as f_dst:
                fcntl.ioctl(f_dst.fileno(), _FICLONE, f_src.fileno())
            return
        except OSError:
            dst.unlink(missing_ok=True)
    shutil.copyfile(src, dst)


def snapshot(pasta):
    pasta = Path(pasta)
    files = inventory(pasta)
    validate_dependencies(pasta)
    ct = contract(pasta)
    identity = {"inventory": files, "contract": ct, "policy": POLICY,
                "verifier_policy": verifier_policy()}
    bundle_id = digest(identity)
    root = pasta.parent / ".bundles"
    root.mkdir(exist_ok=True)
    bundle = Path(tempfile.mkdtemp(dir=root, prefix=bundle_id + "-"))
    for name, value in files.items():
        if value is not None:
            _copiar_isolado(pasta / name, bundle / name)
    if inventory(bundle) != files:
        shutil.rmtree(bundle)
        raise RuntimeError("artifact changed during snapshot")
    return bundle, {**identity, "bundle_id": bundle_id, "bundle": bundle.name}


def matching_report(pasta):
    """Recibo cujo vinculo bate com o disco. Aprovado ou reprovado, sem remedir.

    Nao publica. `verified` continua exigindo state approved e ok verdadeiro.
    """
    pasta = Path(pasta)
    try:
        receipt = json.loads((pasta / "verificacao.json").read_text())
        if (receipt.get("schema") != 2 or receipt.get("policy") != POLICY or
                receipt.get("state") not in ("approved", "rejected") or
                receipt.get("ok") is not (receipt.get("state") == "approved") or
                not isinstance(receipt.get("attempt"), str) or not receipt["attempt"]):
            raise ValueError("missing bound report")
        _conferir_vinculo(pasta, receipt)
        return receipt
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"{pasta}: explicit verification required ({exc})") from None


def _conferir_vinculo(pasta, receipt):
    active = json.loads((pasta / ".verificacao-attempt.json").read_text())
    if active.get("attempt") != receipt["attempt"]:
        raise ValueError("active verification attempt changed")
    identity = {k: receipt[k] for k in ("inventory", "contract", "policy", "verifier_policy")}
    if receipt["verifier_policy"] != verifier_policy():
        raise ValueError("effective verifier policy changed")
    if digest(identity) != receipt["bundle_id"]:
        raise ValueError("receipt identity corrupted")
    if (receipt.get("short_sha256") != receipt["inventory"].get("short.mp4") or
            receipt.get("perfil") != receipt["contract"].get("nome")):
        raise ValueError("receipt media/profile binding corrupted")
    name = receipt["bundle"]
    if Path(name).name != name:
        raise ValueError("invalid bundle path")
    bundle = pasta.parent / ".bundles" / name
    if bundle.is_symlink():
        raise ValueError("bundle symlink refused")
    if (inventory(pasta) != receipt["inventory"] or inventory(bundle) != receipt["inventory"]
            or contract(pasta) != receipt["contract"]):
        raise ValueError("artifact or effective contract changed")
    validate_dependencies(pasta)
    validate_dependencies(bundle)


def verified(pasta):
    pasta = Path(pasta)
    try:
        receipt = matching_report(pasta)
        if receipt.get("state") != "approved" or receipt.get("ok") is not True:
            raise ValueError("missing current approval")
        name = receipt["bundle"]
        return pasta.parent / ".bundles" / name, receipt
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"{pasta}: explicit verification required ({exc})") from None


def rights(pasta, manifest):
    pasta = Path(pasta)
    if manifest.get("trilha") is None and "trilha" in manifest:
        try:
            evidence = json.loads((pasta / "direitos.json").read_text())
        except (OSError, ValueError):
            raise RuntimeError("no-track exemption lacks render evidence") from None
        expected = {"state": "no_background_track", "short_sha256": sha(pasta / "short.mp4"),
                    "background_input": None, "producer": "dramamuse-render-v1"}
        if evidence != expected:
            raise RuntimeError("no-track render evidence differs from artifact")
        return None
    evidence = pasta / "credito.txt"
    if not evidence.is_file():
        raise RuntimeError("track rights evidence missing")
    return validar_credito_texto(evidence.read_text())


_LINHA_DE_LICENCA = re.compile(
    r"(?:\bcc[ \t-]*by\b"
    r"|\bcreative\s*commons\b"
    r"|creativecommons\.org"
    r"|\battribution\b"
    r"|\blicen[cs]\w*\b"
    r"|\blicen[cç]\w*\b"
    r"|\bby[ \t-]*(?:nc|nd|sa)\b)",
    re.I,
)
# Clausula por extenso ou abreviada em URL/tag reprova em QUALQUER linha do
# credito: nao existe titulo nem autor legitimo chamado "NonCommercial",
# "NoDerivatives" ou "ShareAlike". Entre as partes vale qualquer sequencia de
# espacos e hifens (ja normalizados): 'Non - Commercial', 'Share – Alike' e
# 'No - Derivatives' reprovam como as formas coladas. So espaco/tab/hifen, para
# a clausula nao casar atravessando duas linhas do credito.
_LICENCA_RESTRITIVA_QUALQUER_LINHA = re.compile(
    r"(?:\bby[ \t-]*(?:nc|nd|sa)\b"
    r"|\bnon[ \t-]*commercial\b"
    r"|\bno[ \t-]*deriv(?:ative)?s?\b"
    r"|\bshare[ \t-]*alike\b)",
    re.I,
)
# As siglas soltas NC/ND/SA so contam na linha da licenca: 'Sa' e sobrenome
# ('John Sa'), nao clausula, e o titulo/autor nao declaram licenca.
_LICENCA_RESTRITIVA_SIGLA = re.compile(r"\b(?:nc|nd|sa)\b", re.I)
_AUTOR_LICENCA = re.compile(
    r"(?:^attribution\b"
    r"|\blicen[cs]\w*\b"
    r"|\blicen[cç]\w*\b"
    r"|\bcreative\s*commons\b"
    r"|\bcc[\s-]?by\b)",
    re.I,
)
_SEPARADOR_AUTOR = re.compile(r"^(?P<titulo>.+?)\s+[—–]\s+(?P<autor>\S.*)$")
# Hifens e tracos Unicode que escapam de 'non-commercial'/'share-alike' sem
# normalizacao; a copia normalizada abaixo troca todos por '-' antes da busca.
_HIFENS_UNICODE = dict.fromkeys(
    map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"), ord("-"))


def _normalizar_para_busca(texto: str) -> str:
    """Copia do credito para buscar clausula: NFKC, hifen/traco Unicode vira '-'
    e espacos (NBSP incluso) colapsam; as quebras de linha ficam, porque as siglas
    NC/ND/SA so valem na linha da licenca. O texto devolvido nao muda."""
    texto = unicodedata.normalize("NFKC", texto).translate(_HIFENS_UNICODE)
    linhas = texto.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(re.sub(r"[^\S\n]+", " ", linha).strip() for linha in linhas)


def _autor_declarado(nome: str) -> bool:
    """Autoria explicita em 'Titulo — Autor'; o ' by ' do titulo nunca declara autor."""
    nome = nome.strip().strip(",;")
    if not nome or "://" in nome:
        return False
    if not re.search(r"[^\W\d_]", nome):
        return False
    if _AUTOR_LICENCA.search(nome):
        return False
    return True


def _licenca_restritiva(texto: str) -> bool:
    """Clausula restritiva reprovando o credito.

    Termo por extenso e 'by-nc'/'by-nd'/'by-sa' valem em qualquer linha; as
    siglas soltas NC/ND/SA so na linha da licenca (para 'John Sa' e o titulo)."""
    texto = _normalizar_para_busca(texto)
    if _LICENCA_RESTRITIVA_QUALQUER_LINHA.search(texto):
        return True
    return any(_LICENCA_RESTRITIVA_SIGLA.search(linha)
               for linha in texto.splitlines() if _LINHA_DE_LICENCA.search(linha))


def validar_credito_texto(texto: str) -> str:
    """Normaliza e valida a evidencia CC-BY: autor, fonte com URL propria e licenca
    suportada (sem clausulas restritivas NC/ND/SA). A mesma funcao serve o `--verificar`
    (via `rights`) e a geracao (via `musica.credito_para_uso`), que recusa antes de
    TTS/imagem quando falta qualquer uma; o texto devolvido e o que o post.md precisa
    conter. A autoria vem so do separador explicito 'Titulo — Autor' (ou do literal
    'Kevin MacLeod (incompetech.com)'); o ' by ' do titulo ('Stand by Me') nao declara
    autor. Os marcadores NC/ND/SA valem so na linha da licenca, para o nome do autor
    ('John Sa') nao ser lido como clausula."""
    text = texto.strip()
    if _licenca_restritiva(text):
        raise RuntimeError("unsupported restricted license (NC/ND/SA not allowed)")
    if "Kevin MacLeod (incompetech.com)" in text and "By Attribution 4.0 License" in text:
        for uri in ("https://incompetech.com/", "https://creativecommons.org/licenses/by/4.0/"):
            if uri not in text:
                text += "\n" + uri
    attribution = text.splitlines()[0] if text else ""
    separated = _SEPARADOR_AUTOR.match(attribution)
    author = (
        "Kevin MacLeod (incompetech.com)" in attribution
        or bool(separated and _autor_declarado(separated.group("autor")))
    )
    uris = [urlsplit(uri.rstrip(".,)")) for uri in re.findall(r"https?://[^\s]+", text)]
    source = [uri for uri in uris if uri.scheme in ("http", "https") and uri.hostname
              and not uri.username and not uri.password
              and uri.hostname.lower().rstrip(".") not in ("creativecommons.org", "www.creativecommons.org")]
    license_known = ("cc-by 4.0" in text.lower() or "By Attribution 4.0 License" in text)
    if not author or not source or not license_known:
        raise RuntimeError(
            "complete author/source/supported license evidence required "
            "(credit the author as 'Título — Autor')")
    if "https://creativecommons.org/licenses/by/4.0/" not in text:
        text += "\nhttps://creativecommons.org/licenses/by/4.0/"
    return text


def record_render_rights(pasta, track):
    pasta = Path(pasta)
    if track is None:
        atomic_json(pasta / "direitos.json", {"state": "no_background_track",
                    "short_sha256": sha(pasta / "short.mp4"), "background_input": None,
                    "producer": "dramamuse-render-v1"})


def gravar_credito(pasta: str | os.PathLike[str], credit: str) -> Path:
    """Grava `credito.txt` na pasta do episodio (dono unico, escrita atomica)."""
    raiz = Path(pasta)
    raiz.mkdir(parents=True, exist_ok=True)
    destino = raiz / "credito.txt"
    tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=raiz, prefix=".credito-", suffix=".tmp",
            delete=False, encoding="utf-8",
        ) as f:
            tmp = f.name
            f.write(credit)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, destino)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    return destino


def materialize_rights(pasta):
    pasta = Path(pasta)
    manifest = json.loads((pasta / "manifesto.json").read_text())
    if not manifest.get("trilha") or (pasta / "credito.txt").is_file():
        return
    from . import musica
    track = Path(str(manifest["trilha"])).name
    source = Path(os.environ.get("DRAMAMUSE_DADOS", ".")) / "musica" / track
    credit = musica.credito(str(source)) or manifest.get("credito")
    if not isinstance(credit, str) or not any(v in credit.lower() for v in ("license", "licen", "cc-by")):
        return
    gravar_credito(pasta, credit)
