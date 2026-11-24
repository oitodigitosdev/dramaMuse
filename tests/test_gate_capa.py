import json, os, subprocess, sys
from PIL import Image
import pytest
from dramamuse import gate_capa as g


def _resp(leg=0.9, tbox=(0.2, 0.3, 0.1, 0.8), face=0.9, fbox=(0.35, 0.6, 0.3, 0.6), gen=0.1):
    box = lambda b: {"box": dict(zip(("top", "bottom", "left", "right"), b, strict=True)), "confidence": 0.8}
    return {"model": "jev-preview", "answers": {
        "title_legible": {"noul": leg}, "title_box": box(tbox),
        "face_present": {"noul": face}, "face_box": box(fbox),
        "look": {"choice": "handmade", "probabilities": {"generic_ai": gen}}}}


@pytest.fixture
def img(tmp_path):
    p = tmp_path / "capa.jpg"
    Image.new("RGB", (540, 960), "red").save(p)
    return tmp_path


def test_header_e_modelo(img, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "x")
    vistos = {}
    def postar(url, headers, json, timeout):
        vistos.update(url=url, headers=headers, corpo=json)
        return _resp()
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa", postar=postar)
    assert vistos["headers"]["TypeSafe-Danger-Zone-Images"] == "true"
    assert vistos["corpo"]["model"] == "jev-preview"
    assert vistos["url"].endswith("/systemone")
    assert r["alertas"] == [] and r["titulo_safe_area"] is True and r["rosto_posicao"] == "meio"


def test_safe_area_rosto_e_ia(img):
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa",
                 postar=lambda *a, **k: _resp(tbox=(0.75, 0.9, 0.1, 0.9), fbox=(0.7, 0.95, 0.3, 0.6), gen=0.8))
    assert r["titulo_safe_area"] is False
    assert r["rosto_posicao"].startswith("baixo")
    assert "titulo fora da safe area" in r["alertas"] and any("cara de IA" in a for a in r["alertas"])


def test_sem_titulo(img):
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa", postar=lambda *a, **k: _resp(leg=0.1))
    assert "sem titulo legivel" in r["alertas"] and r["titulo_box"] is None


def test_nunca_levanta(img):
    def boom(*a, **k):
        raise RuntimeError("rede")
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa", postar=boom)
    assert r["erro"] == "RuntimeError"


def test_rodar_loga_jsonl(img, monkeypatch, capsys):
    monkeypatch.setenv("TYPESAFE_API_KEY", "x")
    log = img / "g.jsonl"
    res = g.rodar(str(img), episodio="s01e99", log=str(log), postar=lambda *a, **k: _resp())
    assert len(res) == 1
    linha = json.loads(log.read_text().splitlines()[0])
    assert linha["modo"] == "shadow" and linha["episodio"] == "s01e99"
    assert "gate-capa(shadow) s01e99 capa:" in capsys.readouterr().out


def test_pula_sem_chave_e_desligado(img, monkeypatch, capsys):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert g.rodar(str(img), postar=lambda *a, **k: pytest.fail("chamou")) == []
    monkeypatch.setenv("TYPESAFE_API_KEY", "x")
    monkeypatch.setenv("DRAMAMUSE_GATE_CAPA", "off")
    assert g.rodar(str(img), postar=lambda *a, **k: pytest.fail("chamou")) == []
    assert g.main([]) == 0


def test_job_nao_chama_gate_mesmo_com_as_flags(tmp_path):
    """O job versionado nao dispara o gate, com a flag ligada, no dry-run e depois do verificar.

    O aviso de recusa do seletor continua no texto. O aviso nao cita o jsonl do shadow.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(raiz, "scripts", "dramamuse-job-en.sh")
    texto = open(script, encoding="utf-8").read()
    assert "-m dramamuse.gate_capa" not in texto
    assert "gate-capa.jsonl" not in texto
    assert "titulos-sugeridos.jsonl" not in texto
    assert "preparar_geracao" not in texto
    sintaxe = subprocess.run(["sh", "-n", script], capture_output=True, text=True)
    assert sintaxe.returncode == 0, sintaxe.stderr

    def rodar(modo):
        base = tmp_path / modo
        dados = base / "dados"
        temporada = base / "temporada"
        binario = base / "app" / ".venv" / "bin"
        for pasta in (dados, temporada, binario):
            pasta.mkdir(parents=True)
        (temporada / "s01e20.md").write_text("Status: feito\n", encoding="utf-8")
        (temporada / "s01e21.md").write_text("Status: proximo\n", encoding="utf-8")
        log = base / "chamadas.jsonl"
        python = binario / "python"
        python.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            f"log = {str(log)!r}\n"
            "with open(log, 'a', encoding='utf-8') as fh:\n"
            "    fh.write(json.dumps({'argv': sys.argv[1:]}) + '\\n')\n"
            "if sys.argv[1:3] == ['-m', 'dramamuse.turno']:\n"
            "    import runpy\n"
            "    sys.argv = ['dramamuse.turno'] + sys.argv[3:]\n"
            "    runpy.run_module('dramamuse.turno', run_name='__main__')\n"
            "if '-m' in sys.argv:\n"
            "    raise SystemExit(0)\n"
            "if sys.argv[1:2] == ['-']:\n"
            "    sys.argv = ['-'] + sys.argv[2:]\n"
            "exec(compile(sys.stdin.read(), '<seletor-wrapper>', 'exec'))\n",
            encoding="utf-8",
        )
        python.chmod(0o755)
        cli = binario / "dramamuse"
        cli.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "from pathlib import Path\n"
            f"log = {str(log)!r}\n"
            "with open(log, 'a', encoding='utf-8') as fh:\n"
            "    fh.write(json.dumps({'cli': sys.argv[1:]}) + '\\n')\n"
            "if '--verificar' in sys.argv:\n"
            "    raise SystemExit(0)\n"
            "destino = Path('out') / 'ep'\n"
            "destino.mkdir(parents=True, exist_ok=True)\n"
            "(destino / 'temporada.json').write_text(json.dumps({'id': 's01e21'}), encoding='utf-8')\n"
            "(destino / 'short.mp4').write_bytes(b'video-falso')\n"
            "raise SystemExit(0)\n",
            encoding="utf-8",
        )
        cli.chmod(0o755)
        corpo = texto.replace(
            "APP=/projetos/dramaMuse-prod\n", f'APP="{binario.parents[1]}"\n', 1)
        corpo = corpo.replace(
            "exec 9>/tmp/dramamuse.lock\n", f'exec 9>"{base / "job.lock"}"\n', 1)
        env = {
            "PATH": os.defpath,
            "PYTHONPATH": os.path.join(raiz, "src"),
            "DRAMAMUSE_DADOS": str(dados),
            "DRAMAMUSE_TEMPORADA": str(temporada),
            "DRAMAMUSE_PERFIL": "en_folclore",
            "DRAMAMUSE_AVISO": "0",
            "DRAMAMUSE_GATE_CAPA": "1",
            "DRAMAMUSE_JUIZ_VISUAL": "1",
            "DRAMAMUSE_TITULOS": "1",
            "HOME": str(base),
            "LANG": "C.UTF-8",
        }
        if modo == "dry":
            env["DRAMAMUSE_EN_DRY"] = "1"
            env["DRAMAMUSE_GATE_CAPA_PASTA"] = str(base / "capa-pronta")
        proc = subprocess.run(
            ["sh", "-c", corpo, "job", "noite"], cwd=base, env=env,
            capture_output=True, text=True, timeout=30,
        )
        linhas = []
        if log.exists():
            linhas = [json.loads(item) for item in log.read_text(encoding="utf-8").splitlines() if item.strip()]
        gates = [
            item for item in linhas
            if "dramamuse.gate_capa" in item.get("argv", [])
            or "dramamuse.gate_capa" in item.get("cli", [])
        ]
        return proc, linhas, gates

    dry, chamadas_dry, gates_dry = rodar("dry")
    assert dry.returncode == 0, dry.stderr
    assert "dry-run: sem geracao" in dry.stdout
    assert not any(
        item.get("argv", [])[:3] == ["-m", "dramamuse.auto_agendar", "--dry-run"]
        for item in chamadas_dry
    )
    assert gates_dry == []

    full, chamadas_full, gates_full = rodar("full")
    assert full.returncode == 0, full.stderr + full.stdout
    assert "APROVADO:" in full.stdout
    assert any("--verificar" in item.get("cli", []) for item in chamadas_full)
    assert any(
        item.get("argv", [])[:2] == ["-m", "dramamuse.auto_agendar"]
        and "--dry-run" not in item.get("argv", [])
        for item in chamadas_full
    )
    assert gates_full == []
