"""Seletor dos runners da CI offline, sem rede."""
import importlib.util
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "ci_seletor", RAIZ / "scripts" / "ci_seletor.py")
assert SPEC and SPEC.loader
cs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cs)


def test_pc_e_instabox_livres_com_hospedado_abaixo_do_teto():
    rapido, runners = cs.decidir(True, True, 4, 4)
    assert rapido == "instabox-medium"
    assert runners == ["instabox-medium", ["pc"], "ubuntu-24.04", "ubuntu-24.04"]


def test_hospedado_no_teto_usa_so_self_hosted():
    rapido, runners = cs.decidir(True, True, 0, 4)
    assert rapido == "instabox-medium"
    assert runners == ["instabox-medium", ["pc"]]


def test_pc_desligado_nao_entra_no_pool():
    rapido, runners = cs.decidir(True, False, 4, 4)
    assert rapido == "instabox-medium"
    assert ["pc"] not in runners
    assert runners == ["instabox-medium", "ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04"]


def test_tudo_ocupado_e_hospedado_no_teto_cai_para_uma_parte():
    rapido, runners = cs.decidir(False, False, 0, 4)
    assert rapido == "instabox-medium"
    assert runners == ["instabox-medium"]


def test_limite_de_partes_do_var():
    _, runners = cs.decidir(True, True, 4, 2)
    assert runners == ["instabox-medium", ["pc"]]


def test_matriz_serializa_parte_e_runner():
    matriz = cs.montar_matriz(["instabox-medium", ["pc"]])
    assert matriz == {"include": [
        {"parte": "1/2", "runner": "instabox-medium"},
        {"parte": "2/2", "runner": ["pc"]},
    ]}
    assert json.dumps(json.loads(json.dumps(matriz)))  # JSON válido, sem tuplas


def test_arredondamento_por_minuto_iniciado():
    assert cs.arredondar_minutos(0) == 0
    assert cs.arredondar_minutos(60) == 1
    assert cs.arredondar_minutos(61) == 2
    assert cs.arredondar_minutos(120.1) == 3


def test_minutos_do_job_conta_so_hosted_e_arredonda():
    job = {
        "status": "completed",
        "labels": ["ubuntu-24.04"],
        "started_at": "2026-12-01T10:00:00Z",
        "completed_at": "2026-12-01T10:01:01Z",
    }
    assert cs.minutos_do_job(job) == 2
    assert cs.minutos_do_job({"labels": ["ubuntu-24.04"]}) == 0


def _fake_get(respostas, chamadas):
    def get(url, headers, prazo):
        chamadas.append(url)
        for chave, resposta in respostas.items():
            if chave in url:
                return resposta
        raise AssertionError(f"url inesperada: {url}")
    return get


def _job(label, inicio, fim):
    return {"status": "completed", "labels": [label],
            "started_at": inicio, "completed_at": fim}


def test_minutos_hospedados_soma_por_job_e_cacheia_por_run(tmp_path):
    respostas = {
        "workflows/offline.yml/runs": {"workflow_runs": [{"id": 11}, {"id": 12}]},
        "/actions/runs/11/jobs": {"jobs": [
            _job("ubuntu-24.04", "2026-12-01T10:00:00Z", "2026-12-01T10:01:01Z"),
            _job("self-hosted", "2026-12-01T10:00:00Z", "2026-12-01T11:00:00Z"),
        ]},
        "/actions/runs/12/jobs": {"jobs": [
            _job("ubuntu-24.04", "2026-12-02T10:00:00Z", "2026-12-02T10:00:30Z"),
        ]},
    }
    chamadas = []
    cache = tmp_path / "hospedado-2026-12.json"
    from datetime import datetime, timezone
    agora = datetime(2026, 12, 6, tzinfo=timezone.utc)
    minutos, parcial = cs.ler_minutos_hospedados(
        _fake_get(respostas, chamadas), "https://api", "repo/x", {}, agora, 1e12, cache)
    assert (minutos, parcial) == (3, False)  # 61 s -> 2; 30 s -> 1
    guardado = json.loads(cache.read_text(encoding="utf-8"))
    assert guardado == {"11": 2, "12": 1}
    antes = len(chamadas)
    minutos, _ = cs.ler_minutos_hospedados(
        _fake_get(respostas, chamadas), "https://api", "repo/x", {}, agora, 1e12, cache)
    assert minutos == 3
    # Só a listagem é consultada de novo; jobs e minutos vêm do cache.
    assert len(chamadas) - antes == 1


def test_fallback_quando_a_api_nao_responde(monkeypatch, tmp_path):
    saida = tmp_path / "github_output"
    for nome in ("GITHUB_RUN_ID", "GITHUB_API_URL", "GITHUB_REPOSITORY", "GITHUB_TOKEN"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(saida))
    assert cs.main([]) == 0
    linhas = dict(linha.split("=", 1) for linha in saida.read_text(encoding="utf-8").splitlines())
    assert json.loads(linhas["rapido"]) == "instabox-medium"
    assert json.loads(linhas["matriz"]) == {
        "include": [{"parte": "1/1", "runner": "instabox-medium"}]}


# --- workflow ---------------------------------------------------------------


def _jobs_do_yaml(texto: str) -> dict[str, dict[str, str]]:
    """Leitura mínima do YAML: jobs e chaves de primeiro nível de cada job."""
    jobs: dict[str, dict[str, str]] = {}
    atual = None
    dentro = False
    for linha in texto.splitlines():
        if re.match(r"^jobs:\s*$", linha):
            dentro = True
            continue
        if not dentro:
            continue
        if re.match(r"^\S", linha):
            break
        job = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", linha)
        if job:
            atual = job.group(1)
            jobs[atual] = {}
            continue
        chave = re.match(r"^    ([A-Za-z0-9_-]+):\s*(.*)$", linha)
        if chave and atual:
            jobs[atual][chave.group(1)] = chave.group(2).strip()
    return jobs


def test_workflow_tem_job_final_offline_always_apos_rapido_e_slow():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    jobs = _jobs_do_yaml(texto)
    assert {"escolhe", "rapido", "slow", "offline"} <= set(jobs)
    final = jobs["offline"]
    assert final.get("if") == "always()"
    needs = final.get("needs", "").strip("[]")
    partes = {p.strip() for p in needs.split(",") if p.strip()}
    assert {"rapido", "slow"} <= partes
    # O slow roda em paralelo com o rápido e usa a matriz do seletor.
    assert "escolhe" in {p.strip() for p in jobs["slow"].get("needs", "").strip("[]").split(",")}
    assert "matrix: ${{ fromJSON(needs.escolhe.outputs.matriz) }}" in texto
    assert "--shard=${{ matrix.parte }}" in texto
