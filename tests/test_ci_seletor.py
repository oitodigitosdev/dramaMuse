"""Seletor dos runners da CI offline, sem rede."""
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "ci_seletor", RAIZ / "scripts" / "ci_seletor.py")
assert SPEC and SPEC.loader
cs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cs)


def test_pc_e_instabox_livres_com_hospedado_abaixo_do_teto():
    rapido, runners = cs.decidir(True, True, 4, 4)
    assert rapido == "instabox-medium"
    # O PC fica fora do slow mesmo livre; sobram só as 4 vagas hospedadas.
    assert runners == ["ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04"]


def test_pc_livre_nunca_recebe_parte_slow():
    for hospedado in (0, 1, 4):
        _rapido, runners = cs.decidir(True, True, hospedado, 4)
        assert ["pc"] not in runners
        assert "pc" not in runners


def test_hospedado_no_teto_pc_nao_recebe_slow_fica_no_instabox():
    rapido, runners = cs.decidir(True, True, 0, 4)
    assert rapido == "instabox-medium"
    # Sem vaga hospedada e com o PC vetado, a única parte fica no mesmo runner do rápido.
    assert runners == ["instabox-medium"]


def test_pc_desligado_nao_entra_no_pool():
    rapido, runners = cs.decidir(True, False, 4, 4)
    assert rapido == "instabox-medium"
    assert ["pc"] not in runners
    assert runners == ["ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04"]


def test_instabox_ocupado_rapido_vai_pro_pc_e_slow_pro_hospedado():
    rapido, runners = cs.decidir(False, True, 4, 4)
    assert rapido == ["pc"]
    assert runners == ["ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04"]


def test_so_hospedado_desconta_a_vaga_do_rapido():
    rapido, runners = cs.decidir(False, False, 4, 4)
    assert rapido == "ubuntu-24.04"
    assert runners == ["ubuntu-24.04", "ubuntu-24.04", "ubuntu-24.04"]


@pytest.mark.parametrize(
    "instabox,pc,hospedado,rapido,parte",
    [
        (True, False, 0, "instabox-medium", "instabox-medium"),
        (False, True, 0, ["pc"], "instabox-medium"),
        (False, False, 1, "ubuntu-24.04", "ubuntu-24.04"),
        (False, False, 0, "instabox-medium", "instabox-medium"),
    ],
)
def test_sem_vaga_restante_slow_usa_uma_parte_no_mesmo_runner_do_rapido(
    instabox, pc, hospedado, rapido, parte
):
    rapido_escolhido, runners = cs.decidir(instabox, pc, hospedado, 4)
    assert rapido_escolhido == rapido
    assert runners == [parte]


def test_sem_vaga_e_rapido_no_pc_manda_a_parte_slow_pro_instabox():
    # Instabox ocupado (rápido vai pro PC), PC livre, nenhum runner hospedado:
    # o PC não pode rodar o render lento, então a parte vai para o Instabox.
    rapido, runners = cs.decidir(False, True, 0, 4)
    assert rapido == ["pc"]
    assert runners == ["instabox-medium"]


def test_limite_de_partes_do_var():
    rapido, runners = cs.decidir(True, True, 4, 2)
    assert rapido == "instabox-medium"
    assert runners == ["ubuntu-24.04", "ubuntu-24.04"]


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


def test_minutos_hospedados_em_timeout_soma_margem_e_salva_parcial(tmp_path):
    def get(url, headers, prazo):
        if "workflows/offline.yml/runs" in url:
            return {"workflow_runs": [{"id": 21}, {"id": 22}]}
        if "/actions/runs/21/jobs" in url:
            return {"jobs": [
                _job("ubuntu-24.04", "2026-12-01T10:00:00Z", "2026-12-01T10:02:00Z"),
            ]}
        raise TimeoutError("prazo total do seletor esgotado")

    from datetime import datetime, timezone
    cache = tmp_path / "hospedado-2026-12.json"
    agora = datetime(2026, 12, 6, tzinfo=timezone.utc)
    minutos, parcial = cs.ler_minutos_hospedados(
        get, "https://api", "repo/x", {}, agora, 1e12, cache)
    assert parcial is True
    assert minutos == 2 + cs.MARGEM_TIMEOUT_MINUTOS
    assert json.loads(cache.read_text(encoding="utf-8")) == {"21": 2}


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


def _blocos_dos_jobs(texto: str) -> dict[str, str]:
    """Extrai o texto bruto de cada job sob `jobs:` no workflow YAML."""
    blocos: dict[str, list[str]] = {}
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
            blocos[atual] = []
            continue
        if atual is not None:
            blocos[atual].append(linha)
    return {nome: "\n".join(linhas) for nome, linhas in blocos.items()}


def test_workflow_tem_job_final_offline_always_apos_rapido_e_slow():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    jobs = _jobs_do_yaml(texto)
    assert {"escolhe", "rapido", "slow", "offline"} <= set(jobs)
    final = jobs["offline"]
    assert final.get("name") == "offline"
    assert final.get("if") == "always()"
    needs = final.get("needs", "").strip("[]")
    partes = {p.strip() for p in needs.split(",") if p.strip()}
    assert {"escolhe", "rapido", "slow"} <= partes
    # O slow roda em paralelo com o rápido, recebe a matriz via fromJSON e usa matrix.runner direto.
    assert "escolhe" in {p.strip() for p in jobs["slow"].get("needs", "").strip("[]").split(",")}
    assert jobs["rapido"].get("runs-on") == "${{ fromJSON(needs.escolhe.outputs.rapido) }}"
    assert jobs["slow"].get("runs-on") == "${{ matrix.runner }}"
    assert "fromJSON(matrix.runner)" not in texto
    assert "matrix: ${{ fromJSON(needs.escolhe.outputs.matriz) }}" in texto
    assert "--shard=${{ matrix.parte }}" in texto


def test_workflow_job_com_permissions_e_checkout_tem_contents_read():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    for nome, bloco in _blocos_dos_jobs(texto).items():
        tem_permissions = bool(re.search(r"^    permissions:\s*$", bloco, re.MULTILINE))
        tem_checkout = "actions/checkout@" in bloco
        if tem_permissions and tem_checkout:
            assert re.search(r"^      contents:\s*read\s*$", bloco, re.MULTILINE), (
                f"job {nome} declara permissions próprio e faz checkout, mas falta contents: read"
            )


@pytest.mark.parametrize(
    "rapido,slow,esperado",
    [
        ("success", "success", 0),
        ("success", "skipped", 0),
        ("failure", "success", 1),
        ("cancelled", "success", 1),
        ("skipped", "skipped", 1),
        ("success", "failure", 1),
        ("success", "cancelled", 1),
    ],
)
def test_workflow_agregador_offline_so_passa_com_rapido_ok_e_slow_ok_ou_skipped(
    rapido, slow, esperado
):
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    bloco = _blocos_dos_jobs(texto)["offline"]
    match = re.search(r"run:\s*\|\n((?:          .*\n?)+)", bloco)
    assert match, "step run do job offline não encontrado"
    script = "\n".join(linha[10:] for linha in match.group(1).splitlines())
    env = {**os.environ, "RAPIDO": rapido, "SLOW": slow}
    res = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
    assert res.returncode == esperado


def test_workflow_economiza_runners_com_precisa_slow_no_escolhe_timeout_e_cache_uv():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    jobs = _jobs_do_yaml(texto)
    blocos = _blocos_dos_jobs(texto)

    assert jobs["rapido"].get("timeout-minutes") == "25"
    assert jobs["slow"].get("timeout-minutes") == "25"
    assert jobs["slow"].get("if") == "needs.escolhe.outputs.precisa_slow == 'sim'"

    assert "fetch-depth: 2" in blocos["escolhe"]
    assert "scripts/precisa_slow.py --pr" in blocos["escolhe"]
    assert "precisa_slow: ${{ steps.precisa_slow.outputs.precisa_slow }}" in blocos["escolhe"]

    assert "fetch-depth: 2" in blocos["slow"]
    assert "fetch-depth: 0" not in blocos["slow"]
    assert "scripts/precisa_slow.py" not in blocos["slow"]

    for nome in ("rapido", "slow"):
        assert "uses: actions/cache@v4" in blocos[nome]
        assert "path: ~/.cache/uv" in blocos[nome]
        assert "hashFiles('uv.lock')" in blocos[nome]
