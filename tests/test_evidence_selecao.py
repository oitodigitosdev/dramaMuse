"""Prova season sintética, sem ler a temporada do clone vivo."""
import copy
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / ".cursor/skills/verify-dramamuse/control-dramamuse"
EVIDENCE = HARNESS.parent / "evidence/selecionar-episodio.json"


@pytest.fixture
def harness():
    loader = importlib.machinery.SourceFileLoader("control_evidence", str(HARNESS))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def fixture_files(path, statuses, body=""):
    path.mkdir(parents=True, exist_ok=True)
    for eid, status in statuses.items():
        (path / f"{eid}.md").write_text(
            f"# {eid}\n\nStatus: {status}\n\n{body if eid == 's01e12' else ''}\n",
            encoding="utf-8",
        )
    return path


def drive(harness, monkeypatch, tmp_path, capsys, statuses=None, body=""):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    scratch = tmp_path / "scratch"
    monkeypatch.setattr(harness, "scratch_dir", lambda run_id: scratch)
    monkeypatch.setattr(harness, "reexec_venv_if_present", lambda: None)
    args = ["season", "--dry-run", "--run-id", "test"]
    if statuses is None:
        args += ["--scaffold", "minimal"]
    else:
        source = fixture_files(tmp_path / "source", statuses, body)
        before = harness.tree_digest(source)
        args += ["--pasta", str(source)]
    code = harness.main(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert captured.err == "" if code != 2 else bool(captured.err)
    if statuses is not None:
        assert harness.tree_digest(source) == before
    assert payload["fixture_unchanged"] is True
    assert payload["fixture_inputs"] == {
        p.name: p.read_text(encoding="utf-8")
        for p in sorted((scratch / "temporada").iterdir()) if p.is_file()
    }
    return code, payload


def test_scaffold_gramatica42(harness, monkeypatch, tmp_path, capsys):
    code, ev = drive(harness, monkeypatch, tmp_path, capsys)
    assert code == 0
    assert ev["ok"] is True
    assert ev["fixture_status"] == [
        {"id": "s01e11", "status": "em andamento. Na fila. Nao gerar de novo."},
        {"id": "s01e12", "status": "proximo. Rascunho."},
    ]
    assert ev["selector"]["mapa"] == [
        {"id": "s01e11", "classe": "em_andamento"},
        {"id": "s01e12", "classe": "proximo"},
    ]
    assert ev["selector"]["id"] == "s01e12"
    assert ev["preparation"]["ok"] is True
    assert ev["preparation"]["perfil"] == "en_folclore"
    assert ev["published"] is False and ev["generated"] is False


@pytest.mark.parametrize("status,classe", [
    ("proximo, avaliação.", "em_andamento"),
    ("proximo. Em avaliação, não publicado.", "em_andamento"),
    ("na fila, proximo.", "em_andamento"),
    ("proximo. em andamento.", "em_andamento"),
    ("proximo. aguardando aprovação.", "em_andamento"),
    ("proximo. Rascunho, não produzido.", "nao_produzido"),
    ("no ar. proximo. detalhes sintéticos.", "no_ar"),
    ("já está no ar desde ontem.", "no_ar"),
    ("não é próximo.", None),
    ("próximo não autorizado.", None),
    ("feito. proximo.", None),
    ("proximo. não gerar de novo.", None),
])
def test_status_misto_negacao_veto_terminal(harness, monkeypatch, tmp_path, capsys, status, classe):
    code, ev = drive(harness, monkeypatch, tmp_path, capsys,
                     {"s01e11": "no ar.", "s01e12": status})
    assert code == 1
    assert ev["ok"] is False and ev["fixture_consistent"] is True
    assert ev["selector"]["pode_gerar"] is False
    assert ev["selector"]["id"] is None
    assert ev["preparation"]["checked"] is False
    assert ev["selector"]["mapa"] == ([] if classe is None else [
        {"id": "s01e11", "classe": "no_ar"}, {"id": "s01e12", "classe": classe},
    ])


@pytest.mark.parametrize("statuses,reason", [
    ({"s01e12": "proximo."}, "anterior nao existe"),
    ({"s01e11": "nao-produzido.", "s01e12": "proximo."}, "nao-produzido"),
    ({"s01e10": "feito.", "s01e11": "proximo."}, "nao gero de novo"),
    ({"s01e11": "no ar.", "s01e12": "proximo.", "s01e13": "proximo."}, "mais de um"),
])
def test_lacuna_anterior_e11_dois_proximos(harness, monkeypatch, tmp_path, capsys, statuses, reason):
    code, ev = drive(harness, monkeypatch, tmp_path, capsys, statuses)
    assert code == 1
    assert reason in ev["selector"]["erro"]
    assert ev["fixture_consistent"] is True
    assert ev["selector"]["id"] is None


def test_no_ar_permite_anterior_sem_regenerar(harness, monkeypatch, tmp_path, capsys):
    code, ev = drive(harness, monkeypatch, tmp_path, capsys,
                     {"s01e11": "no ar.", "s01e12": "no ar.", "s01e13": "proximo."})
    assert code == 0
    assert ev["selector"]["id"] == "s01e13"
    assert ev["preparation"]["anterior"] == "s01e12"


@pytest.mark.parametrize("mutation", [
    "mapa-parcial", "mapa-classe", "mapa-extra", "mapa-faltante", "mapa-vazio",
    "id", "pode_gerar", "faltante", "tipo-bool", "anterior", "publicou",
])
def test_selector_inconsistente_recusa(harness, monkeypatch, tmp_path, capsys, mutation):
    import dramamuse.temporada as temporada
    original = temporada.relatorio

    def adulterado(pasta):
        rel = original(pasta)
        if mutation == "mapa-parcial":
            rel["mapa"].pop()
        elif mutation == "mapa-classe":
            rel["mapa"][0]["classe"] = "proximo"
        elif mutation == "mapa-extra":
            rel["mapa"].append({"id": "s01e99", "classe": "feito"})
        elif mutation == "mapa-faltante":
            del rel["mapa"]
        elif mutation == "mapa-vazio":
            rel["mapa"] = []
        elif mutation == "anterior":
            rel["anterior"] = "s01e10"
        elif mutation == "publicou":
            rel["publicou"] = True
        elif mutation == "id":
            rel["id"] = "s01e13"
        elif mutation == "pode_gerar":
            rel["pode_gerar"] = False
        elif mutation == "faltante":
            del rel["pode_gerar"]
        else:
            rel["pode_gerar"] = 1
        return rel

    oracle = fixture_files(tmp_path / "oracle", {
        "s01e11": "em andamento. Na fila. Nao gerar de novo.",
        "s01e12": "proximo. Rascunho.",
    })
    corrupted = json.dumps(adulterado(str(oracle)))
    script = tmp_path / "adulterado.py"
    script.write_text(
        "import json\ndef main(argv):\n"
        f"    rel = json.loads({corrupted!r})\n"
        "    rel['pasta'] = argv[-1]\n"
        "    print(json.dumps(rel))\n"
        "    return 0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(harness, "CHECHAR", script)
    code, ev = drive(harness, monkeypatch, tmp_path, capsys)
    assert code == 2
    assert ev["ok"] is False and ev["fixture_consistent"] is False
    assert "selector" in ev["error"]
    assert json.dumps(ev["selector"], sort_keys=True) != json.dumps(original(ev["pasta"]), sort_keys=True)


INVALID_APPROVED = "## Narracao EN continua\n\n```\nSynthetic narration without scenes.\n```\n"


def test_selecao_pass_preparo_recusa_preserva_candidato(harness, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(harness, "scratch_dir", lambda run_id: tmp_path / "scratch")
    monkeypatch.setattr(harness, "reexec_venv_if_present", lambda: None)
    source = fixture_files(tmp_path / "source",
                           {"s01e11": "no ar.", "s01e12": "proximo."}, INVALID_APPROVED)
    code = harness.main(["season", "--dry-run", "--run-id", "invalid",
                         "--pasta", str(source)])
    ev = json.loads(capsys.readouterr().out)
    assert code == 2
    assert ev["selector"]["ok"] is True
    assert ev["selector"]["id"] == "s01e12"
    assert ev["selector"]["pode_gerar"] is True
    assert ev["fixture_consistent"] is True
    assert ev["preparation"]["ok"] is False
    assert "nao tem as cenas" in ev["error"]
    assert ev["ok"] is False


def test_preparo_aprovado_valido(harness, monkeypatch, tmp_path, capsys):
    body = "## Roteiro EN aprovado\n\n" + "".join(
        f"### Cena {n}\n\n| EN | PT |\n| --- | --- |\n| {'synthetic ' * 15}scene {n}. | Sintético. |\n\n"
        for n in range(1, 9)
    )
    code, ev = drive(harness, monkeypatch, tmp_path, capsys,
                     {"s01e11": "no ar.", "s01e12": "proximo."}, body)
    assert code == 0
    assert ev["preparation"]["ok"] is True
    assert ev["preparation"]["roteiro_aprovado"]["cenas"] == 8


def test_prova_literal_commitada_reexecutavel(harness, monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    ev = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    assert ev["origem"] == "scaffold-minimal"
    assert ev["fixture_scope"] == "synthetic-scaffold"
    assert ev["fixture_status"]
    for name, text in ev["fixture_inputs"].items():
        assert Path(name).name == name
        (tmp_path / name).write_text(text, encoding="utf-8")
    selector = copy.deepcopy(ev["selector"])
    selector["pasta"] = str(tmp_path)
    statuses, preparation, error = harness.conferir_fixture(tmp_path, selector)
    assert error is None
    assert statuses == ev["fixture_status"]
    assert preparation == ev["preparation"]
    assert harness.tree_digest(tmp_path) == ev["fixture_sha256"]
    assert ev["selector"]["id"] == "s01e12"
    assert ev["ok"] is True and ev["exit_code"] == 0
    assert ev["harness_exit_code"] == 0
    assert ev["generated"] is False and ev["published"] is False
    assert ev["network"] is False and ev["fixture_consistent"] is True


@pytest.mark.parametrize("status_lines", ["", "Status: proximo.\nStatus: no ar.\n"])
def test_status_ausente_duplicado_nao_escapa(harness, monkeypatch, tmp_path, capsys, status_lines):
    monkeypatch.setattr(harness, "scratch_dir", lambda run_id: tmp_path / "scratch")
    monkeypatch.setattr(harness, "reexec_venv_if_present", lambda: None)
    source = fixture_files(tmp_path / "source", {"s01e11": "no ar."})
    (source / "s01e12.md").write_text(f"# Synthetic\n{status_lines}", encoding="utf-8")
    code = harness.main(["season", "--dry-run", "--run-id", "status",
                         "--pasta", str(source)])
    ev = json.loads(capsys.readouterr().out)
    assert code == 1
    assert ev["selector"]["mapa"] == []
    assert "unica linha Status" in ev["selector"]["erro"]
    assert ev["fixture_status"][1]["status"] is None
    assert ev["fixture_consistent"] is True and ev["ok"] is False


@pytest.mark.parametrize("flags", [[], ["--dry-run", "--gerar"]])
def test_season_sem_dry_run_ou_com_gerar_recusa(harness, monkeypatch, capsys, flags):
    monkeypatch.setattr(harness, "reexec_venv_if_present", lambda: None)
    code = harness.main(["season", "--scaffold", "minimal", "--run-id", "unused", *flags])
    ev = json.loads(capsys.readouterr().out)
    assert code == 2
    assert ev["ok"] is False
    assert "recusa sem --dry-run" in ev["error"] or "nao aceita --gerar" in ev["error"]
