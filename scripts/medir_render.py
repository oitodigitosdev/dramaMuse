#!/usr/bin/env python3
"""Wrapper fino de `dramamuse.medir_render`: mantem a CLI que imprime JSON.

Uso:

    .venv/bin/python scripts/medir_render.py <video.mp4> [<video2.mp4> ...]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dramamuse.medir_render import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
