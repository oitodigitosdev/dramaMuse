"""Episode-owned verification snapshots and canonical slot leases."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
import uuid
import re
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .contrato import perfil

POLICY = "artifact-binding-v2"
FIXED = ("short.mp4", "roteiro.json", "manifesto.json", "post.md", "legendas.srt",
         "legendas.ass", "credito.txt", "direitos.json", "capa.json", "capa.jpg", "temporada.json", "narracao.mp3")
PATTERNS = ("fala-*.mp3", "fala-*.wav", "cena-*.png", "imagem-*.png")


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


def contract(pasta):
    manifest = json.loads((Path(pasta) / "manifesto.json").read_text())
    from .contrato import perfil_ativo
    ct = perfil(manifest["perfil"]) if manifest.get("perfil") else perfil_ativo()
    return json.loads(json.dumps(asdict(ct)))


def invalidate(pasta, state="rejected"):
    path = Path(pasta)
    attempt = uuid.uuid4().hex
    if path.is_dir():
        atomic_json(path / "verificacao.json", {"ok": False, "schema": 2, "state": state,
                    "policy": POLICY, "attempt": attempt})
    return attempt


def verifier_policy():
    root = Path(__file__).parent
    names = ("artifacts.py", "verificar.py", "contrato.py", "subs.py", "audiovisual.py")
    return {name: sha(root / name) if (root / name).is_file() else None for name in names}


def snapshot(pasta):
    pasta = Path(pasta)
    files = inventory(pasta)
    ct = contract(pasta)
    identity = {"inventory": files, "contract": ct, "policy": POLICY,
                "verifier_policy": verifier_policy()}
    bundle_id = digest(identity)
    root = pasta.parent / ".bundles"
    root.mkdir(exist_ok=True)
    bundle = Path(tempfile.mkdtemp(dir=root, prefix=bundle_id + "-"))
    for name, value in files.items():
        if value is not None:
            shutil.copyfile(pasta / name, bundle / name)
    if inventory(bundle) != files:
        shutil.rmtree(bundle)
        raise RuntimeError("artifact changed during snapshot")
    return bundle, {**identity, "bundle_id": bundle_id, "bundle": bundle.name}


def verified(pasta):
    pasta = Path(pasta)
    try:
        receipt = json.loads((pasta / "verificacao.json").read_text())
        if (receipt.get("schema") != 2 or not receipt.get("ok") or
                receipt.get("state") != "approved" or receipt.get("policy") != POLICY or
                not isinstance(receipt.get("attempt"), str) or not receipt["attempt"]):
            raise ValueError("missing current approval")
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
        return bundle, receipt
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
    text = evidence.read_text().strip()
    if "Kevin MacLeod (incompetech.com)" in text and "By Attribution 4.0 License" in text:
        for uri in ("https://incompetech.com/", "https://creativecommons.org/licenses/by/4.0/"):
            if uri not in text:
                text += "\n" + uri
    attribution = text.splitlines()[0] if text else ""
    author = ("Kevin MacLeod" in attribution or
              re.search(r"(?<![\w-])by\s+[A-Za-z][^\n]+", attribution, re.I) or
              re.search(r"[^\n]+ [—–] [^\n]+", attribution))
    source = re.findall(r"https?://[^\s]+", text)
    license_known = ("cc-by 4.0" in text.lower() or "By Attribution 4.0 License" in text)
    if not author or not source or not license_known:
        raise RuntimeError("complete author/source/supported license evidence required")
    if "https://creativecommons.org/licenses/by/4.0/" not in text:
        text += "\nhttps://creativecommons.org/licenses/by/4.0/"
    return text


def record_render_rights(pasta, track):
    pasta = Path(pasta)
    if track is None:
        atomic_json(pasta / "direitos.json", {"state": "no_background_track",
                    "short_sha256": sha(pasta / "short.mp4"), "background_input": None,
                    "producer": "dramamuse-render-v1"})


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
    (pasta / "credito.txt").write_text(credit, encoding="utf-8")
