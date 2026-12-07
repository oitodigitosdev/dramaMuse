"""O slot das 18:00 nao pode ser documentado como job_diario.sh.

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
SLOT = re.compile(r"18:00|18h00|0 21")
VIVO = "dramamuse-job-2030-en.sh"


def test_slot_1800_nao_manda_rodar_job_diario():
    ruins = []
    for rel in ARQUIVOS:
        caminho = ROOT / rel
        if not caminho.exists():
            continue
        for i, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
            if "job_diario.sh" in linha and SLOT.search(linha) and VIVO not in linha:
                ruins.append(f"{rel}:{i}:{linha.strip()}")
    assert not ruins, (
        "docs mandam rodar job_diario.sh no slot das 18:00:\n" + "\n".join(ruins)
    )


def test_docs_do_slot_nomeiam_o_script_vivo():
    vistos = 0
    for rel in ("DEPLOY.md", "FEATURE_MAP.md", "docs/HANDOFF.md", "AGENTS.md"):
        caminho = ROOT / rel
        if not caminho.exists():
            continue
        vistos += 1
        texto = caminho.read_text(encoding="utf-8")
        assert VIVO in texto, rel
        assert SLOT.search(texto), rel
    assert vistos >= 1
