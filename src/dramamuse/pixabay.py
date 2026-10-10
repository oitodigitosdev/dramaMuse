"""Fallback de imagens via API oficial do Pixabay (fotos/vídeos — sem música).

Usado só quando o MiniMax falha: mantém o episódio gerável em vez de abortar.
Requer PIXABAY_API_KEY no ambiente (ou linha `pixabay=...` no arquivo `chaves`
na raiz do projeto). Imagens reais de horror em orientação vertical.
"""
from __future__ import annotations

import os
import tempfile
import random

import requests
from PIL import Image

from .utils import executar_http, verificar_http

W, H = 1080, 1920


def _chave() -> str:
    key = (os.getenv("PIXABAY_API_KEY", "") or "").strip()
    if key:
        return key
    for cand in (os.path.join(os.getcwd(), "chaves"),):
        try:
            with open(cand, encoding="utf-8") as f:
                for linha in f:
                    linha = linha.strip()
                    if linha.startswith("pixabay="):
                        return linha.split("=", 1)[1].strip().strip("'\"")
        except OSError:
            continue
    return ""


def _consulta_do_prompt(prompt: str) -> str:
    """Reduz o prompt cinematográfico a palavras de busca (até 100 chars)."""
    drop = ("cinematic", "dark", "horror,", "photorealistic,", "night,",
            "fog,", "9:16", "vertical,")
    palavras = [p.strip(",.") for p in prompt.split()
                if p.strip(",.").lower() not in drop]
    return " ".join(["horror", "dark"] + palavras)[:100]


def buscar_imagem(prompt: str, destino: str, seed: str = "") -> str:
    """Baixa foto vertical do Pixabay e enquadra em 1080x1920."""
    key = _chave()
    if not key:
        raise RuntimeError("sem PIXABAY_API_KEY (nem linha pixabay= em chaves)")
    r = executar_http(requests.get,
        "https://pixabay.com/api/",
        params={"key": key, "q": _consulta_do_prompt(prompt),
                "image_type": "photo", "orientation": "vertical",
                "safesearch": "true", "per_page": 5},
        timeout=60,
     _servico="pixabay")
    verificar_http(r)
    hits = r.json().get("hits", [])
    if not hits:
        raise RuntimeError("Pixabay sem resultados para o prompt")
    rnd = random.Random(seed or prompt)
    hit = rnd.choice(hits)
    url = hit.get("largeImageURL") or hit.get("webformatURL")
    img = executar_http(requests.get, url, timeout=120, _servico="pixabay")
    verificar_http(img)
    tmp = None
    preparado = None
    try:
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(destino)),
                                         suffix=".part", delete=False) as f:
            tmp = f.name
            f.write(img.content)
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(destino)),
                                         suffix=".png", delete=False) as f:
            preparado = f.name
        with Image.open(tmp) as im:
            im = im.convert("RGB")
            # cobre 9:16 cortando o excesso (como o Ken Burns espera retrato)
            alvo = W / H
            pw, ph = im.size
            if pw / ph > alvo:  # larga demais: corta laterais
                nw = int(ph * alvo)
                x0 = (pw - nw) // 2
                im = im.crop((x0, 0, x0 + nw, ph))
            else:  # alta demais: corta topo/base
                nh = int(pw / alvo)
                y0 = (ph - nh) // 2
                im = im.crop((0, y0, pw, y0 + nh))
            im.resize((W, H), Image.LANCZOS).save(preparado)
        os.replace(preparado, destino)
    finally:
        for parcial in (tmp, preparado):
            if parcial and os.path.exists(parcial):
                os.remove(parcial)
    print(f"Pixabay fallback: {hit.get('id')} {hit.get('tags','')[:60]}", flush=True)
    return destino
