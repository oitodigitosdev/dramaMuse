"""Imagens via MiniMax (fallback Pixabay). Em dry-run gera placeholder escuro via PIL;
fora dele a falta de MINIMAX_API_KEY aborta."""
from __future__ import annotations

import os

import requests
from PIL import Image, ImageDraw

from .utils import redigir, verificar_http

W, H = 1080, 1920


def _placeholder(texto: str, destino: str) -> str:
    img = Image.new("RGB", (W, H), (8, 8, 14))
    d = ImageDraw.Draw(img)
    d.rectangle([60, 760, W - 60, 1160], outline=(120, 20, 20), width=4)
    d.text((90, 900), texto[:38], fill=(220, 220, 220))
    img.save(destino)
    return destino


def gerar_imagem(prompt: str, destino: str, dry_run: bool = False) -> str:
    """Grava a imagem em `destino` e devolve a origem: minimax, pixabay ou placeholder."""
    from .utils import sem_bearer

    key = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    base = os.getenv("MINIMAX_BASE", os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1")).rstrip("/")
    model = os.getenv("MINIMAX_MODEL", os.getenv("MINIMAX_IMAGE_MODEL", "image-01"))
    if dry_run:
        _placeholder(prompt, destino)
        return "placeholder"
    if not key:
        raise RuntimeError("MINIMAX_API_KEY ausente: sem --dry-run as imagens exigem o MiniMax")
    try:
        _gerar_minimax(prompt, destino, base, model, key)
        return "minimax"
    except Exception as e:
        print(f"MiniMax falhou ({type(e).__name__}: {redigir(str(e))[:120]}), "
              "tentando Pixabay...", flush=True)
        try:
            from . import pixabay
            pixabay.buscar_imagem(prompt, destino, seed=destino)
            return "pixabay"
        except Exception as e2:
            raise RuntimeError(
                redigir(f"MiniMax e Pixabay falharam: {e} / {e2}")) from None


def _gerar_minimax(prompt: str, destino: str, base: str, model: str, key: str) -> str:
    # Endpoint e formato conforme API MiniMax image-01.
    r = requests.post(
        f"{base}/image_generation",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "prompt": prompt, "aspect_ratio": "9:16",
              "response_format": "url", "n": 1, "prompt_optimizer": True},
        timeout=180,
    )
    verificar_http(r)
    corpo = r.json()
    url = None
    for caminho in (["images"], ["data", "image_urls"], ["data", "urls"]):
        no = corpo
        try:
            for k in caminho:
                no = no[k]
            if isinstance(no, list) and no:
                url = no[0]["url"] if isinstance(no[0], dict) else no[0]
                break
        except (KeyError, TypeError):
            continue
    if not url:
        raise RuntimeError(f"Resposta MiniMax sem URL de imagem: {redigir(str(corpo))[:300]}")
    img = requests.get(url, timeout=180)
    verificar_http(img)
    with open(destino, "wb") as f:
        f.write(img.content)
    return destino
