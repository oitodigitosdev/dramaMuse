"""Gate da capa/frame0 em SHADOW (OIT-28, aprovado pelo Marcos 2026-10-22).

So mede e registra: nunca reprova, nunca levanta, nunca muda o exit do job.
Julga ate duas imagens de uma pasta de episodio: o frame 0 do `short.mp4`
(extraido com ffmpeg) e a `capa.jpg` (quando existir). Uma chamada Jev por
imagem (`jev-preview`, header `TypeSafe-Danger-Zone-Images: true`) com:

- `title_legible` (noul): titulo legivel em tamanho de miniatura;
- `title_box` (box): caixa do titulo -> conferida contra a safe area dos Shorts;
- `face_present` (noul) + `face_box` (box): posicao do rosto (terco de cima/meio,
  fora da area da UI e sem ficar sob o titulo);
- `look` (choice): handmade / generic_ai / mixed (cara de IA generica).

Cada imagem vira uma linha JSON em `<dados>/out/gate-capa.jsonl` e uma linha
`gate-capa(shadow): ...` no stdout (vai para o job.log/aviso do job).
Sem `TYPESAFE_API_KEY` ou com `DRAMAMUSE_GATE_CAPA` em 0/false/nao/off: pula.
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time

from PIL import Image

MODELO_PADRAO = "jev-preview"
BASE_PADRAO = "https://api.typesafe.ai/v1"
TIMEOUT_S = 45
LADO_MAXIMO = 1280
LADO_MINIMO = 280
VARIAVEL_LIGA = "DRAMAMUSE_GATE_CAPA"
DESLIGADO = {"0", "false", "nao", "off"}
REF = "c4f0e2a1-gate-capa-frame"

# Safe area de Shorts 9:16 (fracao da imagem): fora da barra de cima, da
# legenda/descricao embaixo e da coluna de botoes a direita.
SAFE = {"top": 0.12, "bottom": 0.70, "left": 0.06, "right": 0.82}
# Limiares SO para o rotulo do log (shadow: nenhum bloqueia).
TITULO_MIN = 0.6
EXISTE_MIN = 0.5
GENERICO_MAX = 0.5


def _ligado() -> bool:
    return (os.environ.get(VARIAVEL_LIGA, "") or "").strip().lower() not in DESLIGADO


def perguntas() -> dict:
    return {
        "title_legible": {"type": "noul", "instructions":
            "Is there a title text overlaid on `frame` that is legible at "
            "phone-thumbnail size (real words, no letters cut off)?"},
        "title_box": {"type": "box", "instructions":
            "the main title text block overlaid on `frame`"},
        "face_present": {"type": "noul", "instructions":
            "Is a human (or human-like) face clearly visible in `frame`?"},
        "face_box": {"type": "box", "instructions":
            "the most prominent face in `frame`"},
        "look": {"type": "choice", "instructions":
            "How does `frame` look as a video thumbnail?", "criteria": {
                "handmade": "Looks shot or designed by a person: real texture, "
                            "deliberate framing, specific choices.",
                "generic_ai": "Generic AI art: plastic smooth skin, over-glossy, "
                              "stock look, uncanny symmetry.",
                "mixed": "Somewhere in between."}},
    }


def _jpeg_base64(caminho: str) -> str:
    with Image.open(caminho) as img:
        img = img.convert("RGB")
        img.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.LANCZOS)
        if min(img.size) < LADO_MINIMO:
            f = LADO_MINIMO / min(img.size)
            img = img.resize((round(img.width * f) + 1, round(img.height * f) + 1))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def extrair_frame0(video: str, destino: str) -> str | None:
    try:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", video,
                        "-frames:v", "1", destino], check=True, timeout=60)
        return destino if os.path.exists(destino) else None
    except Exception:
        return None


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _noul(r):
    return _num(r.get("noul")) if isinstance(r, dict) else _num(r)


def _caixa(r):
    if not isinstance(r, dict) or not isinstance(r.get("box"), dict):
        return None
    b = {k: _num(r["box"].get(k)) for k in ("top", "bottom", "left", "right")}
    if any(v is None for v in b.values()):
        return None
    b["confidence"] = _num(r.get("confidence"))
    return b


def dentro_safe(b: dict | None) -> bool | None:
    if not b:
        return None
    return (b["top"] >= SAFE["top"] and b["bottom"] <= SAFE["bottom"]
            and b["left"] >= SAFE["left"] and b["right"] <= SAFE["right"])


def posicao_rosto(b: dict | None, titulo: dict | None) -> str | None:
    if not b:
        return None
    cy = (b["top"] + b["bottom"]) / 2
    terco = "cima" if cy < 1 / 3 else ("meio" if cy < 2 / 3 else "baixo")
    if titulo and not (b["right"] <= titulo["left"] or b["left"] >= titulo["right"]
                       or b["bottom"] <= titulo["top"] or b["top"] >= titulo["bottom"]):
        return terco + "+sob-titulo"
    return terco


def _pedir(corpo: dict, postar=None):
    chave = os.environ.get("TYPESAFE_API_KEY", "").strip()
    url = os.getenv("TYPESAFE_BASE", BASE_PADRAO).rstrip("/") + "/systemone"
    cab = {"Authorization": f"Bearer {chave}", "Content-Type": "application/json",
           "TypeSafe-Danger-Zone-Images": "true"}
    if postar is not None:
        return postar(url, headers=cab, json=corpo, timeout=TIMEOUT_S)
    import requests
    return requests.post(url, headers=cab, json=corpo, timeout=TIMEOUT_S)


def julgar(caminho: str, *, rotulo: str, postar=None) -> dict:
    """Julga uma imagem; nunca levanta. `alertas` sao so informativos."""
    out: dict = {"imagem": rotulo, "arquivo": os.path.basename(caminho)}
    try:
        corpo = {"model": os.getenv("DRAMAMUSE_GATE_CAPA_MODELO", MODELO_PADRAO),
                 "state": {"frame": REF},
                 "assets": {REF: {"type": "image", "format": "jpg",
                                  "data_base64": _jpeg_base64(caminho)}},
                 "questions": perguntas()}
        r = _pedir(corpo, postar=postar)
        status = getattr(r, "status_code", 200)
        dados = r if isinstance(r, dict) else r.json()
        out["http"] = status
        a = dados.get("answers") if isinstance(dados, dict) else None
        if not isinstance(a, dict):
            out["erro"] = f"sem answers (http {status})"
            return out
        out["modelo"] = dados.get("model")
    except Exception as e:  # shadow: registra e segue
        out["erro"] = type(e).__name__
        return out
    leg = _noul(a.get("title_legible"))
    tbox = _caixa(a.get("title_box"))
    face = _noul(a.get("face_present"))
    fbox = _caixa(a.get("face_box"))
    look_raw = a.get("look")
    look: dict = look_raw if isinstance(look_raw, dict) else {}
    probs = look.get("probabilities") or {}
    p_gen = _num(probs.get("generic_ai"))
    tem_titulo = leg is not None and leg >= TITULO_MIN
    tem_rosto = face is not None and face >= EXISTE_MIN
    out.update({
        "titulo_legivel": leg,
        "titulo_box": tbox if tem_titulo else None,
        "titulo_safe_area": dentro_safe(tbox) if tem_titulo else None,
        "rosto": face,
        "rosto_box": fbox if tem_rosto else None,
        "rosto_posicao": posicao_rosto(fbox, tbox if tem_titulo else None) if tem_rosto else None,
        "look": look.get("choice"), "p_generic_ai": p_gen,
    })
    alertas = []
    if not tem_titulo:
        alertas.append("sem titulo legivel")
    elif out["titulo_safe_area"] is False:
        alertas.append("titulo fora da safe area")
    if tem_rosto and out["rosto_posicao"] and ("baixo" in out["rosto_posicao"] or "sob-titulo" in out["rosto_posicao"]):
        alertas.append(f"rosto {out['rosto_posicao']}")
    if p_gen is not None and p_gen > GENERICO_MAX:
        alertas.append(f"cara de IA {p_gen:.2f}")
    out["alertas"] = alertas
    return out


def resumo(r: dict) -> str:
    if r.get("erro"):
        return f"{r['imagem']}: erro {r['erro']}"
    def f(v):
        return '-' if v is None else f'{v:.2f}'
    s = (f"{r['imagem']}: titulo {f(r['titulo_legivel'])}"
         f" safe={r['titulo_safe_area']} rosto={r['rosto_posicao'] or '-'}"
         f" look={r['look']} ia={f(r['p_generic_ai'])}")
    return s + (" | alerta: " + ", ".join(r["alertas"]) if r["alertas"] else " | ok")


def rodar(pasta: str, *, episodio: str = "", log: str | None = None, postar=None) -> list[dict]:
    """Roda o gate na pasta do episodio. Sempre devolve (shadow)."""
    if not _ligado():
        print("gate-capa(shadow): desligado por DRAMAMUSE_GATE_CAPA", flush=True)
        return []
    if not os.environ.get("TYPESAFE_API_KEY", "").strip():
        print("gate-capa(shadow): sem TYPESAFE_API_KEY, pulando", flush=True)
        return []
    episodio = episodio or os.path.basename(os.path.normpath(pasta))
    resultados = []
    with tempfile.TemporaryDirectory() as tmp:
        alvos = []
        video = os.path.join(pasta, "short.mp4")
        if os.path.exists(video):
            f0 = extrair_frame0(video, os.path.join(tmp, "frame0.jpg"))
            if f0:
                alvos.append(("frame0", f0))
            else:
                print("gate-capa(shadow): frame0 nao extraido", flush=True)
        capa = os.path.join(pasta, "capa.jpg")
        if os.path.exists(capa):
            alvos.append(("capa", capa))
        for rotulo, caminho in alvos:
            r = julgar(caminho, rotulo=rotulo, postar=postar)
            r.update({"episodio": episodio, "quando": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                      "modo": "shadow"})
            resultados.append(r)
            print(f"gate-capa(shadow) {episodio} {resumo(r)}", flush=True)
    if log is None:
        log = os.path.join(os.environ.get("DRAMAMUSE_DADOS", "."), "out", "gate-capa.jsonl")
    try:
        os.makedirs(os.path.dirname(log) or ".", exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            for r in resultados:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"gate-capa(shadow): log falhou {type(e).__name__}", flush=True)
    if not alvos:
        print(f"gate-capa(shadow) {episodio}: nada para julgar", flush=True)
    return resultados


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("uso: python -m dramamuse.gate_capa <pasta-do-episodio> [episodio]")
        return 0
    try:
        rodar(argv[0], episodio=argv[1] if len(argv) > 1 else "")
    except Exception as e:  # shadow: nunca derruba o job
        print(f"gate-capa(shadow): aviso {type(e).__name__}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
