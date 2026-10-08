"""O slot das 20:30 nao pode ser documentado como job_diario.sh.

O crontab vivo nao e editado por este teste. Ele so le os docs do repo.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARQUIVOS = (
    "DEPLOY.md",
    "FEATURE_MAP.md",
    "AGENTS.md",
    "docs/HANDOFF.md",
    "scripts/job_diario.sh",
    "scripts/job_s01_cerebro.sh",
)
SLOT = re.compile(r"20:30|20h30|30 23")
VIVO = "dramamuse-job-2030-en.sh"


def test_slot_2030_nao_manda_rodar_job_diario():
    ruins = []
    for rel in ARQUIVOS:
        for i, linha in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
            if "job_diario.sh" in linha and SLOT.search(linha) and VIVO not in linha:
                ruins.append(f"{rel}:{i}:{linha.strip()}")
    assert not ruins, (
        "docs mandam rodar job_diario.sh no slot das 20:30:\n" + "\n".join(ruins)
    )


def test_docs_do_slot_nomeiam_o_script_vivo():
    for rel in ("DEPLOY.md", "FEATURE_MAP.md", "docs/HANDOFF.md", "AGENTS.md"):
        texto = (ROOT / rel).read_text(encoding="utf-8")
        assert VIVO in texto, rel
        assert SLOT.search(texto), rel
