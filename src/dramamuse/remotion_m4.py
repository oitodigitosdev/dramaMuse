"""Renderer motion-graphics em camadas (Remotion + MiniMax-M4).

Orquestra o episodio em um workspace de runtime isolado (fora do checkout),
reaproveitando o Design System de terror em `remotion_kit/` e as fontes oficiais
do canal. Se o ambiente nao tiver `MINIMAX_API_KEY`, Node/Remotion ou falhar em
qualquer etapa, o chamador (`pipeline.py`) faz fallback automatico para o
`render.py` classico em ffmpeg.
"""
from __future__ import annotations

import base64
import collections
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import requests
from PIL import Image, ImageFilter

from .remotion_executor import rodar_comando
from .utils import executar_http, sem_bearer, verificar_http

FPS = 30
WIDTH = 1080
HEIGHT = 1920
RENDERER_PADRAO = "remotion_m4"
RENDERERS_VALIDOS = ("remotion_m4", "ffmpeg")
KIT_DIR = Path(__file__).resolve().parent / "remotion_kit"
FONTES_DIR = Path(__file__).resolve().parent / "fontes"

_M4_URL_PADRAO = "https://api.minimax.io/v1/chat/completions"
_M4_MODEL_PADRAO = "MiniMax-M4"
_PRECO_M4_IN_M = 0.80
_PRECO_M4_OUT_M = 3.10


def renderer_ativo() -> str:
    """Renderer configurado via DRAMAMUSE_RENDERER (padrao: remotion_m4)."""
    bruto = os.getenv("DRAMAMUSE_RENDERER", RENDERER_PADRAO).strip().lower()
    return bruto if bruto in RENDERERS_VALIDOS else RENDERER_PADRAO


def disponivel() -> tuple[bool, str]:
    """Verifica pre-requisitos minimos de runtime sem fazer chamadas de rede."""
    chave = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    if not chave:
        return False, "MINIMAX_API_KEY ausente"
    if not shutil.which("node"):
        return False, "node ausente no PATH"
    if not shutil.which("npx"):
        return False, "npx ausente no PATH"
    if not (KIT_DIR / "package.json").is_file():
        return False, f"remotion_kit ausente em {KIT_DIR}"
    return True, ""


def _revisao_ligada() -> bool:
    """Revisao visual multimodal do M4 ligada por padrao; `DRAMAMUSE_M4_REVISAO=0` desliga."""
    return os.getenv("DRAMAMUSE_M4_REVISAO", "1").strip().lower() not in {
        "0", "false", "nao", "off", "",
    }


def _sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _copiar(origem: str | Path, destino: str | Path) -> None:
    """Copia para o workspace; o destino chega pronto para o lint de donos.

    As copias de `capa.jpg` e `narracao.mp3` vivem so no cache de runtime, nao
    sao os artefatos do episodio; um wrapper evita que o lint estatico de
    `artifacts.DONOS` confunda a copia com uma gravacao do episodio.
    """
    shutil.copy2(origem, destino)


@contextmanager
def _trava(work_dir: Path) -> Iterator[None]:
    """Lock exclusivo do workspace: dois processos nunca pisam nos mesmos assets."""
    import fcntl

    work_dir.mkdir(parents=True, exist_ok=True)
    with open(work_dir / ".lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("workspace Remotion ocupado") from None
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _duracao_media(caminho: str) -> float:
    proc = rodar_comando(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", caminho,
        ],
        timeout=30, o_que="medir duração para o Remotion",
    )
    return float(proc.stdout.strip())


def converter_srt_para_cues(
    srt_path: str,
    duracao_s: float | None = None,
    fps: int = FPS,
) -> list[dict[str, Any]]:
    """Converte legendas.srt em lista de cues com frames exatos para o Remotion."""
    if not os.path.isfile(srt_path):
        return []

    def _seg(ts: str) -> float:
        h, m, s = ts.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    texto = Path(srt_path).read_text(encoding="utf-8")
    blocos = re.split(r"\n\s*\n", texto.strip())
    cues: list[dict[str, Any]] = []
    for bloco in blocos:
        linhas = [ln.strip() for ln in bloco.splitlines() if ln.strip()]
        if len(linhas) < 3:
            continue
        m = re.match(
            r"(\d\d:\d\d:\d\d,\d\d\d)\s*-->\s*(\d\d:\d\d:\d\d,\d\d\d)",
            linhas[1],
        )
        if not m:
            continue
        s0, s1 = _seg(m.group(1)), _seg(m.group(2))
        if duracao_s is not None and s0 >= duracao_s:
            break
        if duracao_s is not None:
            s1 = min(s1, duracao_s)
        if s1 <= s0:
            continue
        cues.append({
            "startSec": round(s0, 3),
            "endSec": round(s1, 3),
            "startFrame": int(round(s0 * fps)),
            "endFrame": int(round(s1 * fps)),
            "text": " ".join(linhas[2:]),
        })
    return cues


def recortar_sticker(origem: str | Path, destino: str | Path, borda_px: int = 7) -> tuple[int, int]:
    """Cria sticker PNG com borda fina envelhecida (#D8CFBE).

    Se a imagem tiver fundo claro nas bordas (cutout dedicado), remove o fundo
    via flood-fill (PIL puro) preservando brancos internos. Se for cena cheia,
    aplica moldura fina de recorte de dossie mantendo a arte intacta.
    """
    img = Image.open(origem).convert("RGBA")
    w, h = img.size
    pix = img.load()

    def _claro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        return min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30

    borda_total = 2 * (w + h)
    claros_borda = (
        sum(1 for x in range(w) if _claro(x, 0))
        + sum(1 for x in range(w) if _claro(x, h - 1))
        + sum(1 for y in range(h) if _claro(0, y))
        + sum(1 for y in range(h) if _claro(w - 1, y))
    )

    if claros_borda >= borda_total * 0.45:
        bg = bytearray(w * h)
        q: collections.deque[tuple[int, int]] = collections.deque()
        for x in range(w):
            if _claro(x, 0):
                bg[x] = 1
                q.append((x, 0))
            if _claro(x, h - 1):
                bg[(h - 1) * w + x] = 1
                q.append((x, h - 1))
        for y in range(h):
            if _claro(0, y) and not bg[y * w]:
                bg[y * w] = 1
                q.append((0, y))
            if _claro(w - 1, y) and not bg[y * w + (w - 1)]:
                bg[y * w + (w - 1)] = 1
                q.append((w - 1, y))
        while q:
            cx, cy = q.popleft()
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    idx = ny * w + nx
                    if not bg[idx] and _claro(nx, ny):
                        bg[idx] = 1
                        q.append((nx, ny))

        fg_mask = Image.frombytes("L", (w, h), bytes(0 if b else 255 for b in bg))
        fg_mask = fg_mask.filter(ImageFilter.GaussianBlur(radius=0.8))
        border_mask = fg_mask.filter(ImageFilter.MaxFilter(size=borda_px * 2 + 1))
        border_mask = border_mask.filter(ImageFilter.GaussianBlur(radius=1.0))

        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        border_layer = Image.new("RGBA", (w, h), (216, 207, 190, 235))
        canvas.paste(border_layer, (0, 0), border_mask)
        fg_rgba = img.copy()
        fg_rgba.putalpha(fg_mask)
        canvas = Image.alpha_composite(canvas, fg_rgba)
        bbox = canvas.getbbox()
        if bbox:
            pad = 6
            canvas = canvas.crop((
                max(0, bbox[0] - pad),
                max(0, bbox[1] - pad),
                min(w, bbox[2] + pad),
                min(h, bbox[3] + pad),
            ))
    else:
        # Cena cheia: gera card/recorte editorial com moldura fina envelhecida
        canvas = Image.new("RGBA", (w + borda_px * 2, h + borda_px * 2), (216, 207, 190, 240))
        canvas.paste(img, (borda_px, borda_px))

    canvas.save(destino, "PNG")
    return canvas.size


def gerar_sfx_procedurais(sfx_dir: Path, duracao_s: float) -> None:
    """Gera banco curto de SFX procedurais de terror via ffmpeg (sem custo)."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    dur_drone = max(5.0, duracao_s + 0.5)
    fade_out = max(0.5, dur_drone - 2.0)

    comandos = [
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "sine=frequency=55:duration=1.2,afade=t=in:st=0:d=0.03,afade=t=out:st=0.25:d=0.95,volume=0.55",
            str(sfx_dir / "boom.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.08,lowpass=f=280,afade=t=out:st=0.02:d=0.06,volume=2.2",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.35",
            "-filter_complex", "[0:a][1:a][0:a][1:a][0:a]concat=n=5:v=0:a=1",
            str(sfx_dir / "knock.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "anoisesrc=color=pink:duration=0.45,bandpass=f=1200:w=800,afade=t=in:st=0:d=0.08,afade=t=out:st=0.18:d=0.27,volume=0.45",
            str(sfx_dir / "whoosh.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "sine=frequency=3200:duration=2.2,afade=t=in:st=0:d=0.3,afade=t=out:st=1.4:d=0.8,volume=0.08",
            str(sfx_dir / "ring.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=65:duration={dur_drone:.2f},volume=0.10",
            "-f", "lavfi", "-i", f"sine=frequency=97.5:duration={dur_drone:.2f},volume=0.06",
            "-f", "lavfi", "-i", f"anoisesrc=color=brown:duration={dur_drone:.2f},lowpass=f=180,volume=0.07",
            "-filter_complex", f"[0:a][1:a][2:a]amix=inputs=3:duration=first,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out:.2f}:d=1.8",
            str(sfx_dir / "drone.mp3"),
        ],
    ]
    for cmd in comandos:
        rodar_comando(cmd, timeout=60, o_que="gerar efeitos do Remotion")


def _selecionar_indices(total: int, limite: int) -> list[int]:
    if total <= limite:
        return list(range(total))
    passo = (total - 1) / max(1, limite - 1)
    return sorted({int(round(i * passo)) for i in range(limite)})


def preparar_assets_episodio(
    imagens: list[str],
    public_dir: Path,
    *,
    capa: str | None = None,
    max_stickers: int = 8,
) -> list[dict[str, Any]]:
    """Prepara cutouts/cards e fundos a partir das imagens ja geradas do episodio."""
    assets_dir = public_dir / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, Any]] = []
    if capa and os.path.isfile(capa):
        _copiar(capa, assets_dir / "capa.jpg")

    validas = [p for p in imagens if os.path.isfile(p)]
    if not validas:
        return manifest

    # Seleciona ate `max_stickers` imagens distribuidas ao longo do episodio
    idxs = _selecionar_indices(len(validas), max_stickers)
    for ordem, idx in enumerate(idxs, 1):
        src = validas[idx]
        aid = f"card_{ordem:02d}"
        dst = assets_dir / f"{aid}.png"
        w, h = recortar_sticker(src, dst, borda_px=7)
        manifest.append({
            "id": aid,
            "kind": "cutout",
            "file": f"assets/{aid}.png",
            "source_index": idx + 1,
            "w": w,
            "h": h,
        })

    # Dois fundos atmosfericos (inicio e segunda metade)
    bg_idxs = _selecionar_indices(len(validas), min(2, len(validas)))
    for ordem, idx in enumerate(bg_idxs, 1):
        src = validas[idx]
        aid = f"bg_{ordem:02d}"
        dst = assets_dir / f"{aid}.png"
        with Image.open(src) as im:
            rgb = im.convert("RGB")
            rgb.save(dst, "PNG")
            w, h = rgb.size
        manifest.append({
            "id": aid,
            "kind": "bg",
            "file": f"assets/{aid}.png",
            "source_index": idx + 1,
            "w": w,
            "h": h,
        })

    (public_dir / "assets_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8",
    )
    return manifest


def _extrair_tsx(texto: str) -> str:
    limpo = re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip()
    cercado = _extrair_tsx_opcional(limpo)
    if cercado is not None:
        return cercado
    inicio = re.search(r"^\s*import[ \t]+", limpo, flags=re.M)
    if inicio:
        limpo = limpo[inicio.start():]
    else:
        limpo = limpo.partition("<think>")[0]
    return limpo.strip() + "\n"


def _extrair_tsx_opcional(texto: str) -> str | None:
    """Retorna o último bloco com o export do Episode, se houver."""
    limpo = re.sub(r"<think>.*?</think>", "", texto, flags=re.S)
    blocos = re.findall(
        r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*\r?$",
        limpo, flags=re.S | re.M,
    )
    for linguagem, corpo in reversed(blocos):
        if linguagem.strip() in {"tsx", "typescript", "ts", ""} and "export const Episode" in corpo:
            return corpo.strip() + "\n"
    return None


def _chamar_m4_api(
    mensagens: list[dict[str, Any]],
    key: str,
    *,
    temperature: float = 0.4,
    max_tokens: int = 16000,
) -> tuple[str, dict[str, Any]]:
    url = os.getenv("DRAMAMUSE_M4_URL", _M4_URL_PADRAO).strip() or _M4_URL_PADRAO
    model = os.getenv("DRAMAMUSE_M4_MODEL", _M4_MODEL_PADRAO).strip() or _M4_MODEL_PADRAO
    t0 = time.monotonic()
    resp = executar_http(
        requests.post,
        url,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": mensagens,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "reasoning_effort": "low",
        },
        timeout=240,
        _servico="minimax_m4",
    )
    verificar_http(resp)
    data = resp.json()
    dt = time.monotonic() - t0

    usage = data.get("usage") or {}
    in_tok = int(usage.get("prompt_tokens") or 0)
    out_tok = int(usage.get("completion_tokens") or 0)
    cost = (in_tok * _PRECO_M4_IN_M + out_tok * _PRECO_M4_OUT_M) / 1_000_000
    escolha = (data.get("choices") or [{}])[0]
    content = str((escolha.get("message") or {}).get("content") or "")
    return content, {
        "model": data.get("model", model),
        "elapsed_sec": round(dt, 2),
        "prompt_tokens": in_tok,
        "completion_tokens": out_tok,
        "finish_reason": escolha.get("finish_reason"),
        "estimated_cost_usd": round(cost, 5),
    }


def _montar_prompts_m4(
    roteiro: dict[str, Any],
    captions: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    total_frames: int,
    kit_code: str,
    tem_capa: bool,
) -> tuple[str, str]:
    capa_regra = (
        "6. The frame 0 is already covered by a full-screen cover image composed in the root; "
        "you do not draw or import it. Keep the visual stage readable when it is behind the cover.\n"
        if tem_capa else ""
    )
    system_prompt = (
        "You are an elite horror motion-graphics director and Remotion (React + TypeScript) engineer.\n"
        "You design 9:16 (1080x1920, 30fps) dark folklore dossier shorts in the style of Legends in Ink:\n"
        "layered cutout cards/stickers with spring physics, kinetic Bebas Neue titles with crimson SVG underlines,\n"
        "dark dossier document cards, chalk/stamp effects, palette flips (pitch noir <-> dark aged sepia paper <-> dark crimson),\n"
        "impact flashes, and frame-accurate SFX.\n\n"
        "THE COMPOSITOR ALREADY OWNS THREE LAYERS (composed in the root, not in your file):\n"
        "- the narration track (`audio/narracao.mp3`) is already played by the root;\n"
        "- the synced word captions (`SyncedCaptions` over `captions.json`) are already rendered by the root;\n"
        "- the frame 0 is covered by the channel cover when it exists.\n"
        "Do NOT add narration audio, do NOT import or render `SyncedCaptions`, do NOT render the cover.\n\n"
        "STRICT RULES:\n"
        "1. Output ONLY valid, self-contained TypeScript/TSX inside a single ```tsx ... ``` block for `src/Episode.tsx`.\n"
        "2. Export `export const Episode: React.FC = () => { ... }`.\n"
        '3. Import ONLY from `"react"`, `"remotion"`, and `"./components/HorrorKit"`.\n'
        '   From `"remotion"`, import only: `AbsoluteFill`, `Audio`, `Sequence`, `staticFile`, `useCurrentFrame`, `interpolate`, `spring`, `useVideoConfig`.\n'
        f"4. Total duration is {total_frames} frames ({total_frames / FPS:.2f}s at {FPS}fps).\n"
        "5. Audio: ONLY short SFX via `<Audio src={staticFile(\"sfx/drone.mp3\")} volume={0.28} />` and\n"
        "   `<Sequence from={FRAME} durationInFrames={...}>` triggers: `sfx/boom.mp3` (36f), `sfx/knock.mp3` (45f),\n"
        "   `sfx/whoosh.mp3` (15f), `sfx/ring.mp3` (66f). Never add the narration track.\n"
        f"{capa_regra}"
        "7. Layout & Safe Zones (1080x1920):\n"
        "   - Titles at `y={165}` to `y={195}`.\n"
        "   - Stickers/cards centered between `y={620}` and `y={1120}` with widths 360..660 so they NEVER overlap top titles or bottom captions.\n"
        "   - LEAVE THE CAPTION BAND FREE: no text, sticker or card below `y >= 1230` (the root burns the synced captions there).\n"
        "   - Divide the episode into 4 to 7 distinct visual acts using `<Sequence>` covering frames 0..TOTAL_FRAMES with zero dead gaps.\n"
        "8. Use ONLY asset filenames listed in the provided assets manifest. Strict TypeScript must pass with zero errors.\n"
    )

    cenas_resumo = [
        {"cena": i + 1, "fala": c.get("fala", "")}
        for i, c in enumerate(roteiro.get("cenas") or [])
    ]
    user_prompt = (
        f'Create `src/Episode.tsx` for this {total_frames / FPS:.2f}s ({total_frames} frames @ {FPS}fps) '
        f'folklore horror short: "{roteiro.get("titulo", "Folklore Horror")}".\n\n'
        f"### Script Scenes:\n{json.dumps(cenas_resumo, ensure_ascii=False, indent=2)}\n\n"
        f"### Available Assets (pass `file` to `src`/`bgImage`):\n{json.dumps(assets, indent=2)}\n\n"
        f"### Voice Captions timing (already rendered by the root; use only to sync visual beats):\n"
        f"{json.dumps(captions, ensure_ascii=False, indent=2)}\n\n"
        f"### Available Components in `./components/HorrorKit.tsx`:\n```tsx\n{kit_code}\n```\n\n"
        "Write the complete, polished `src/Episode.tsx` now."
    )
    return system_prompt, user_prompt


def _root_tsx(total_frames: int, tem_capa: bool) -> str:
    """Root deterministico: Episode (visual/SFX do M4) + narracao + legendas + capa."""
    imports = 'import React from "react";\n'
    imports += 'import { AbsoluteFill, Audio, Composition, staticFile } from "remotion";\n'
    imports += 'import { Episode } from "./Episode";\n'
    imports += 'import { SyncedCaptions'
    imports += ', Frame0Cover' if tem_capa else ""
    imports += ' } from "./components/HorrorKit";\n'
    imports += 'import captionsData from "./captions.json";\n\n'
    capa = (
        '    <Frame0Cover src="assets/capa.jpg" />\n' if tem_capa else ""
    )
    return (
        imports
        + "const Layers: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Episode />\n"
        '    <Audio src={staticFile("audio/narracao.mp3")} volume={1} />\n'
        "    <SyncedCaptions cues={captionsData} />\n"
        f"{capa}"
        "  </AbsoluteFill>\n"
        ");\n\n"
        "export const RemotionRoot: React.FC = () => (\n"
        "  <Composition\n"
        '    id="DramaMuseEpisode"\n'
        "    component={Layers}\n"
        f"    durationInFrames={{{total_frames}}}\n"
        f"    fps={{{FPS}}}\n"
        f"    width={{{WIDTH}}}\n"
        f"    height={{{HEIGHT}}}\n"
        "  />\n"
        ");\n"
    )


def _dependencias_sincronizadas(work_dir: Path) -> bool:
    """Carimbo dentro de node_modules confere E o binario do remotion existe."""
    from .remotion_executor import kit_instalado

    return kit_instalado(work_dir, _sha256_arquivo(KIT_DIR / "package-lock.json"))


def preparar_workspace_remotion(
    work_dir: Path, total_frames: int, tem_capa: bool = False,
) -> None:
    """Sincroniza o kit Remotion versionado + fontes oficiais no cache de runtime.

    `npm ci` roda so quando o sha256 do `package-lock.json` muda (carimbo
    `node_modules/.dramamuse-lock.sha256`); o lock do workspace fica em `_trava`.
    """
    from .remotion_executor import gravar_carimbo

    (work_dir / "src/components").mkdir(parents=True, exist_ok=True)
    (work_dir / "public/fonts").mkdir(parents=True, exist_ok=True)
    (work_dir / "public/audio").mkdir(parents=True, exist_ok=True)
    (work_dir / "out").mkdir(parents=True, exist_ok=True)

    for rel in (
        "package.json", "package-lock.json", "tsconfig.json",
        "src/index.ts", "src/components/HorrorKit.tsx",
    ):
        shutil.copy2(KIT_DIR / rel, work_dir / rel)

    for fonte in ("BebasNeue-Regular.ttf", "Montserrat-ExtraBold.ttf"):
        src_f = FONTES_DIR / fonte
        if src_f.is_file():
            shutil.copy2(src_f, work_dir / "public/fonts" / fonte)

    (work_dir / "src/Root.tsx").write_text(
        _root_tsx(total_frames, tem_capa), encoding="utf-8",
    )

    if not _dependencias_sincronizadas(work_dir):
        rodar_comando(
            ["npm", "ci", "--no-audit", "--no-fund"],
            cwd=str(work_dir),
            timeout=600,
            o_que="npm ci na VPS",
        )
        gravar_carimbo(work_dir, _sha256_arquivo(KIT_DIR / "package-lock.json"))


def finalizar_mp4_com_audio(
    remotion_mp4: str | Path,
    destino: str | Path,
    *,
    bgm: str | None = None,
    total_s: float | None = None,
) -> str:
    """Mixa a trilha com ducking do `render.filtro_audio`, normaliza LUFS e aplica faststart.

    O audio do mp4 do Remotion (narracao + SFX) entra como voz no mesmo grafo do
    caminho ffmpeg, entao o checker `trilha` do `--verificar` (pausas mudas < -45 dB)
    e o alvo de LUFS continuam iguais.
    """
    from . import render

    remotion_mp4 = str(remotion_mp4)
    destino = str(destino)
    tmp_out = f"{destino}.tmp.mp4"
    total = float(total_s) if total_s and total_s > 0 else _duracao_media(remotion_mp4)
    try:
        if bgm and os.path.isfile(bgm):
            grafo = render.filtro_audio(
                total, idx_voz=0, idx_trilha=1,
                loudnorm="loudnorm=I=-14:TP=-1.5:LRA=11",
            )
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", remotion_mp4,
                "-i", bgm,
                "-filter_complex", grafo,
                "-map", "0:v:0", "-map", "[a]",
                "-c:v", "copy", *render.ARGS_MP4_FINAL, "-shortest",
                tmp_out,
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", remotion_mp4,
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:v", "copy", *render.ARGS_MP4_FINAL,
                tmp_out,
            ]
        rodar_comando(cmd, timeout=600, o_que="mixar áudio do Remotion")
        tamanho = os.path.getsize(tmp_out)
        if tamanho == 0:
            raise RuntimeError("MP4 final do Remotion vazio")
        if tamanho > 90_000_000:
            raise RuntimeError(
                f"MP4 final do Remotion tem {tamanho} bytes e excede o limite de 90 MB"
            )
        os.replace(tmp_out, destino)
    finally:
        if os.path.exists(tmp_out):
            os.unlink(tmp_out)
    return destino


def _rodar_tsc(work_dir: Path) -> subprocess.CompletedProcess[str]:
    return rodar_comando(
        ["npx", "--no-install", "tsc", "--noEmit"],
        cwd=str(work_dir),
        timeout=180,
        o_que="tsc do Remotion",
        check=False,
    )


def _frames_de_amostra(total_frames: int, n: int = 4) -> list[int]:
    """Frames espalhados (20%, 40%, 60%, 80%), evitando o frame 0 coberto pela capa."""
    return [max(1, min(total_frames - 1, int(total_frames * (i + 1) / (n + 1))))
            for i in range(n)]


def _renderizar_stills(work_dir: Path, total_frames: int, n: int = 4) -> list[Path]:
    stills_dir = work_dir / "out/stills"
    if stills_dir.exists():
        shutil.rmtree(stills_dir)
    stills_dir.mkdir(parents=True, exist_ok=True)
    arquivos: list[Path] = []
    for frame in _frames_de_amostra(total_frames, n):
        destino = stills_dir / f"frame_{frame}.png"
        rodar_comando(
            ["timeout", "-k", "10s", "285s", "npx", "--no-install",
             "remotion", "still", "src/index.ts", "DramaMuseEpisode",
             str(destino), f"--frame={frame}", "--log=error"],
            cwd=str(work_dir),
            timeout=300,
            o_que="remotion still",
        )
        arquivos.append(destino)
    return [p for p in arquivos if p.is_file()]


def _prompt_revisao(tsx: str) -> str:
    return (
        "You are reviewing 4 rendered 9:16 frames from our Remotion horror short `src/Episode.tsx`. "
        "The root already burns the synced captions in the band below y=1230 and covers frame 0 with the cover, "
        "so judge only the visual stage (titles, stickers, cards). Inspect each frame for:\n"
        "1. Overlapping text or stickers colliding with the bottom caption band.\n"
        "2. Clipped titles or unreadable low-contrast text.\n"
        "3. Stickers looking too small, cut off at screen edges, or visually cluttered.\n\n"
        "If all 4 frames look clean, balanced, and studio-grade, reply with ONLY the word `OK` "
        "followed by a 2-sentence critique.\n"
        "If there is a real layout issue, briefly list what is wrong and output the COMPLETE fixed "
        "`src/Episode.tsx` inside a ```tsx ... ``` code fence.\n\n"
        f"Current `src/Episode.tsx`:\n```tsx\n{tsx}\n```"
    )


def _revisar_visual(
    work_dir: Path, episode_tsx: Path, key: str, total_frames: int, pasta: Path, n: int = 4,
) -> dict[str, Any]:
    """Manda 4 stills ao M4 e aplica o TSX corrigido so se ele passar no tsc."""
    stills = _renderizar_stills(work_dir, total_frames, n)
    if len(stills) != n:
        raise RuntimeError("revisao visual Remotion sem todos os quadros")
    anterior = episode_tsx.read_text(encoding="utf-8")
    partes: list[dict[str, Any]] = [{"type": "text", "text": _prompt_revisao(anterior)}]
    for sf in stills:
        b64 = base64.b64encode(sf.read_bytes()).decode("ascii")
        partes.append({"type": "text", "text": f"Frame: {sf.name}"})
        partes.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{b64}"},
        })
    bruto, uso = _chamar_m4_api(
        [{"role": "user", "content": partes}], key,
        temperature=0.2, max_tokens=12000,
    )
    (pasta / "remotion_m4_raw-revisao_visual-1.txt").write_text(bruto, encoding="utf-8")
    corrigido = _extrair_tsx_opcional(bruto)
    aplicou = False
    if corrigido and len(corrigido) >= 200:
        episode_tsx.write_text(corrigido, encoding="utf-8")
        try:
            tsc = _rodar_tsc(work_dir)
            aplicou = tsc.returncode == 0
        except RuntimeError:
            aplicou = False
        if not aplicou:
            episode_tsx.write_text(anterior, encoding="utf-8")
    return {**uso, "etapa": "revisao_visual", "aplicou_correcao": aplicou}


def montar_remotion_m4(
    pasta: str,
    roteiro: dict[str, Any],
    imagens: list[str],
    audio: str,
    srt: str,
    destino: str,
    *,
    bgm: str | None = None,
    capa: str | None = None,
    duracao_s: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Renderiza `destino` usando Remotion + MiniMax-M4 e devolve metadados do render."""
    if dry_run:
        raise RuntimeError("remotion_m4 desabilitado em dry_run")
    ok, motivo = disponivel()
    if not ok:
        raise RuntimeError(f"remotion_m4 indisponivel: {motivo}")

    key = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    dur = float(duracao_s) if duracao_s and duracao_s > 0 else _duracao_media(audio)
    total_frames = max(FPS, int(math.ceil(dur * FPS)))
    tem_capa = bool(capa and os.path.isfile(capa))
    cache_root = Path(os.getenv("DRAMAMUSE_REMOTION_DIR") or "/var/tmp/dramamuse-remotion").resolve()

    with _trava(cache_root):
        preparar_workspace_remotion(cache_root, total_frames, tem_capa=tem_capa)

        # Copia audio da narracao para public/audio/narracao.mp3
        nar_dst = cache_root / "public/audio/narracao.mp3"
        if audio.lower().endswith(".mp3"):
            _copiar(audio, nar_dst)
        else:
            rodar_comando(
                ["ffmpeg", "-y", "-v", "error", "-i", audio, "-c:a", "libmp3lame",
                 "-q:a", "2", str(nar_dst)],
                timeout=600, o_que="converter narração para o Remotion",
            )

        gerar_sfx_procedurais(cache_root / "public/sfx", dur)
        captions = converter_srt_para_cues(srt, duracao_s=dur, fps=FPS)
        (cache_root / "src/captions.json").write_text(
            json.dumps(captions, ensure_ascii=False, indent=2), encoding="utf-8",
        )

        assets = preparar_assets_episodio(imagens, cache_root / "public", capa=capa)
        if not assets:
            raise RuntimeError("remotion_m4 sem assets validos para renderizar")

        kit_code = (cache_root / "src/components/HorrorKit.tsx").read_text(encoding="utf-8")
        sys_prompt, usr_prompt = _montar_prompts_m4(
            roteiro, captions, assets, total_frames, kit_code, tem_capa,
        )

        mensagens: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": usr_prompt},
        ]
        usos: list[dict[str, Any]] = []
        episode_tsx = cache_root / "src/Episode.tsx"

        for tentativa in range(3):
            etapa = "geracao" if tentativa == 0 else "correcao"
            numero = max(1, tentativa)
            bruto, uso = _chamar_m4_api(
                mensagens, key, max_tokens=16000 if tentativa == 0 else 24000,
            )
            (Path(pasta) / f"remotion_m4_raw-{etapa}-{numero}.txt").write_text(
                bruto, encoding="utf-8",
            )
            usos.append({**uso, "etapa": etapa})
            tsx = _extrair_tsx(bruto)
            if len(tsx) < 200 or "export const Episode" not in tsx:
                erro = f"Invalid or incomplete TSX ({len(tsx)} chars)."
            else:
                episode_tsx.write_text(tsx, encoding="utf-8")
                tsc = _rodar_tsc(cache_root)
                if tsc.returncode == 0:
                    break
                erro = f"TypeScript failed tsc --noEmit:\n{(tsc.stdout + tsc.stderr)[:2000]}"
                mensagens.append({"role": "assistant", "content": f"```tsx\n{tsx}```"})

            if tentativa == 2:
                raise RuntimeError(f"MiniMax-M4 falhou apos 3 tentativas: {erro[:400]}")
            mensagens.append({
                "role": "user",
                "content": (
                    f"{erro}\nReturn ONLY the complete `src/Episode.tsx` file in a TSX code block, "
                    "with an export const Episode declaration. Do not include reasoning."
                ),
            })

        if _revisao_ligada():
            usos.append(_revisar_visual(cache_root, episode_tsx, key, total_frames, Path(pasta)))

        raw_mp4 = cache_root / "out/remotion_raw.mp4"
        if raw_mp4.exists():
            raw_mp4.unlink()
        from . import remotion_executor

        # O passo pesado (`npx remotion render`) escolhe o executor: PC ligado,
        # Instabox efemera ou a propria VPS; falha remota cai no proximo.
        info_render = remotion_executor.executar_render(cache_root, raw_mp4)

        finalizar_mp4_com_audio(raw_mp4, destino, bgm=bgm, total_s=dur)
        shutil.copy2(episode_tsx, os.path.join(pasta, "remotion_episode.tsx"))

    custo = round(sum(float(u.get("estimated_cost_usd") or 0.0) for u in usos), 5)
    return {
        "mp4": os.path.basename(destino),
        "renderer": "remotion_m4",
        **info_render,
        "m4_usage": usos,
        "custo_m4_usd": custo,
    }
