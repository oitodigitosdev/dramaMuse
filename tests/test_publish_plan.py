"""Harness: bloco schedule do publish-plan, offline e deterministico."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / ".cursor/skills/verify-dramamuse/control-dramamuse"


@pytest.fixture
def harness():
    loader = importlib.machinery.SourceFileLoader("control_publish_plan", str(HARNESS))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def drive(harness, monkeypatch, capsys, argv):
    monkeypatch.setattr(harness, "reexec_venv_if_present", lambda: None)
    code = harness.main(["publish-plan", *argv])
    captured = capsys.readouterr()
    return code, json.loads(captured.out)


def test_schedule_mesmo_instante_18h_brt(harness, monkeypatch, capsys):
    code, ev = drive(harness, monkeypatch, capsys,
                     ["--dry-run", "--agora", "2026-06-11T02:45:00Z"])
    assert code == 0
    assert ev["ok"] is True and ev["network"] is False and ev["published"] is False
    sch = ev["schedule"]
    assert sch["agora"] == "2026-06-11T02:45:00+00:00"
    assert sch["proximo"] == "2026-06-11T18:00:00-03:00"
    assert sch["all_1800_brt"] is True and sch["same_instant"] is True
    assert set(sch["servicos"]) == {"youtube", "tiktok", "instagram"}
    for entrada in sch["servicos"].values():
        assert entrada["mode"] == "customScheduled"
        assert entrada["dueAt"] == sch["proximo"]
        assert entrada["dueAt_brt"] == "18:00"


def test_sem_dry_run_recusa(harness, monkeypatch, capsys):
    code, ev = drive(harness, monkeypatch, capsys, ["--agora", "2026-06-11T02:45:00Z"])
    assert code == 2
    assert ev["ok"] is False and "recusa sem --dry-run" in ev["error"]


def test_agora_sem_offset_recusa(harness, monkeypatch, capsys):
    code, ev = drive(harness, monkeypatch, capsys,
                     ["--dry-run", "--agora", "2026-06-11T02:45:00"])
    assert code == 2
    assert ev["ok"] is False and "offset" in ev["error"]
