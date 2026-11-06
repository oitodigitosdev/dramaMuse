"""Auto proximo: escolher, julgar, reescrever e marcar — sempre offline.

O modelo e o `completar=` falso daqui; nenhum teste abre socket, chama provider,
publica, cria `publicacao.json` ou toca o segundo cerebro de verdade. A pasta da
temporada e sempre um `tmp_path`, e o plano da temporada e o do repo (o mesmo
`docs/canal-en/S01.json` que a geracao usa).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dramamuse import (auto_proximo, fabrica, fabrica_roteiros, juizes,
                       temporada)

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "dramamuse-job-2030-en.sh"

# Cauda do E16 no ar (o E17 autorado abre com "The footprints still face the vine.").
TEXTO_E16 = ("The truck idled at the trailhead, wipers pushing through the fog. "
             "I found his bootlaces in the mud, green and wet. "
             "The footprints still face the vine.")
GANCHO_E16 = "The footprints still face the vine."


def ficha(numero: int) -> dict:
    plano = juizes.carregar_plano(temporada.PLANO_PADRAO)
    return juizes._indice_plano(plano)[numero]


# Recheio neutro para a fixture longa: o corpus autorado de `fabrica_roteiros` e
# congelado no contrato v2.3 (106-157 palavras) e o auto proximo julga o roteiro
# aprovado com o contrato vigente (v2.4: 230-260 palavras, ~2:20). O recheio entra
# no meio da cena, sem tocar nos campos de gancho, coesao e loop.
_RECHEIO = (
    "the rain kept falling on the empty old road while the engine idled quiet",
    "nobody walked out of the dark and the cab light stayed low and warm",
    "the radio hissed between stations and the wipers left long grey arcs",
    "the river moved behind the trees and the tape counter turned slowly",
)


def _alongar(roteiro: dict, alvo: int = 245) -> dict:
    """Mesmo roteiro com recheio neutro ate a faixa de palavras do contrato v2.4."""
    total = sum(len(c["fala"].split()) for c in roteiro["cenas"])
    cena = 0
    while total < alvo:
        falas = roteiro["cenas"][cena % len(roteiro["cenas"])]
        frases = falas["fala"].split(". ")
        recheio = _RECHEIO[cena % len(_RECHEIO)]
        if cena % len(roteiro["cenas"]) == len(roteiro["cenas"]) - 1:
            # a ultima frase da ultima cena e o `gancho_proximo`: entra antes dela
            falas["fala"] = ". ".join(frases[:-1] + [recheio, frases[-1]])
        else:
            falas["fala"] = falas["fala"].rstrip() + " " + recheio + "."
        total = sum(len(c["fala"].split()) for c in roteiro["cenas"])
        cena += 1
    return roteiro


def roteiro_autorado(numero: int) -> dict:
    return _alongar(fabrica_roteiros.roteiro(numero, ficha(numero)))


def arquivo_de_episodio(status: str, roteiro: dict | None = None,
                        numero: int = 17) -> str:
    """Arquivo `s01eNN.md` com uma unica linha Status e, opcional, a secao dos gates."""
    texto = (f"---\ntipo: episodio\n---\n# S01E{numero:02d}\n\n"
             f"Status: {status}\n\nLacuna, nao inventar.\n")
    if roteiro is not None:
        texto = fabrica.anexar_secao_gates(texto, roteiro)
    return texto


@pytest.fixture(autouse=True)
def sem_roteiros_externos(monkeypatch, tmp_path):
    """Nada de ler /root/work/prova-temporada: cada teste tem a sua pasta."""
    monkeypatch.setenv(auto_proximo.VARIAVEL_ROTEIROS, str(tmp_path / "roteiros-vazio"))


@pytest.fixture
def temporada_vazia(tmp_path):
    """E16 no ar, E17 e E18 nao-produzidos com roteiro: fila sem `proximo`."""
    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "s01e16.md").write_text(
        arquivo_de_episodio("no ar. YouTube 2026-10-22 19:06 BRT.", numero=16),
        encoding="utf-8")
    for numero in (17, 18):
        (pasta / f"s01e{numero}.md").write_text(
            arquivo_de_episodio("nao-produzido. Sem roteiro. Sem artefato.",
                                roteiro_autorado(numero), numero=numero),
            encoding="utf-8")
    return pasta


@pytest.fixture
def saida(tmp_path):
    """`out/` com o E16 gerado (recibo + roteiro + video), como no servidor."""
    out = tmp_path / "dados" / "out"
    pasta = out / "s01e16-season-outline"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e16"}), encoding="utf-8")
    (pasta / "roteiro.json").write_text(
        json.dumps({"narracao": TEXTO_E16, "gancho_proximo": GANCHO_E16}),
        encoding="utf-8")
    (pasta / "short.mp4").write_bytes(b"video")
    return out


def resposta_juiz(nota: int = 8) -> str:
    def criterio(motivo: str) -> dict:
        return {"nota": nota, "motivo": motivo, "evidencia": "The vine waits.",
                "flags": []}
    return json.dumps({
        "gancho_3s": criterio("cold open"),
        "reviravolta": criterio("no fim"),
        "loop_aberto": criterio("um fio"),
        "autenticidade_youtube": criterio("esqueleto proprio"),
    })


class Modelo:
    """`completar=` falso: responde juizo e reescrita, e guarda os prompts.

    A reescrita devolve o mesmo episodio que veio no prompt (JSON identico): o
    teste mede o laco e a escrita, nao a prosa do modelo.
    """

    def __init__(self, juiz=None, reescrita=None):
        self.prompts: list[str] = []
        self.juiz = juiz or (lambda prompt: resposta_juiz(8))
        self.reescrita = reescrita

    def __call__(self, mensagens):
        prompt = mensagens[-1]["content"]
        self.prompts.append(prompt)
        if "REESCRITA_GUIADA" in prompt:
            if self.reescrita is not None:
                return self.reescrita(prompt)
            episodio = json.loads(prompt.split("EPISODE JSON:", 1)[1])
            return json.dumps(episodio)
        assert "JUIZES_LLM_JSON" in prompt, "prompt inesperado: " + prompt[:120]
        return self.juiz(prompt)


def proibido(*args, **kwargs):
    raise AssertionError("o LLM nao pode ser chamado neste caminho")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, check=True)


@pytest.fixture
def repo_cerebro(tmp_path):
    """Repo git que contem a temporada (tmp_path/s01), como o segundo cerebro."""
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "teste@local")
    git(tmp_path, "config", "user.name", "teste")
    return tmp_path


# --- escolha ------------------------------------------------------------------

def test_fila_vazia_escolhe_o_menor_nao_produzido(temporada_vazia, saida):
    candidato = auto_proximo.escolher(str(temporada_vazia), out=str(saida))
    assert candidato is not None
    assert candidato.id == "s01e17"
    assert candidato.numero == 17
    assert "Roteiro dos gates" in candidato.fonte


def test_dry_run_nao_chama_llm_nem_escreve(temporada_vazia, saida):
    antes = {p.name: p.read_bytes() for p in temporada_vazia.iterdir()}
    rel = auto_proximo.rodar(str(temporada_vazia), dry_run=True, out=str(saida),
                             completar=proibido)
    assert rel["dry_run"] is True
    assert rel["id"] == "s01e17"
    assert rel["commit"] is None
    assert "Roteiro dos gates" in rel["fonte"]
    assert {p.name: p.read_bytes() for p in temporada_vazia.iterdir()} == antes


def test_congelados_11_a_16_nunca_sao_escolhidos(tmp_path, saida):
    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "s01e15.md").write_text("Status: no ar. YouTube 2026-10-17 18:00 BRT.\n",
                                     encoding="utf-8")
    # E16 congelado (no ar) e E17 como unico candidato valido.
    (pasta / "s01e16.md").write_text(
        arquivo_de_episodio("nao-produzido.", roteiro_autorado(16), numero=16),
        encoding="utf-8")
    (pasta / "s01e17.md").write_text(
        arquivo_de_episodio("nao-produzido.", roteiro_autorado(17), numero=17),
        encoding="utf-8")
    candidato = auto_proximo.escolher(str(pasta), out=str(saida))
    assert candidato is not None and candidato.id == "s01e17"


def test_sem_candidato_nao_escolhe_congelado(tmp_path, saida):
    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "s01e15.md").write_text("Status: no ar.\n", encoding="utf-8")
    (pasta / "s01e16.md").write_text(
        arquivo_de_episodio("nao-produzido.", roteiro_autorado(16), numero=16),
        encoding="utf-8")
    (pasta / "s01e17.md").write_text("Status: nao-produzido. Sem roteiro.\n",
                                     encoding="utf-8")
    assert auto_proximo.escolher(str(pasta), out=str(saida)) is None


def test_producao_em_out_avanca_o_piso(tmp_path, saida):
    """E17 gerado ontem (mas ainda nao-produzido no arquivo) nao e escolhido de novo."""
    pasta = tmp_path / "s01"
    pasta.mkdir()
    for numero in (17, 18):
        (pasta / f"s01e{numero}.md").write_text(
            arquivo_de_episodio("nao-produzido.", roteiro_autorado(numero),
                                numero=numero),
            encoding="utf-8")
    gerado = saida / "s01e17-season-outline"
    gerado.mkdir()
    (gerado / "temporada.json").write_text(json.dumps({"id": "s01e17"}), encoding="utf-8")
    (gerado / "short.mp4").write_bytes(b"video")
    candidato = auto_proximo.escolher(str(pasta), out=str(saida))
    assert candidato is not None and candidato.id == "s01e18"


def test_id_com_publicacao_nunca_e_escolhido(tmp_path, saida):
    pasta = tmp_path / "s01"
    pasta.mkdir()
    for numero in (17, 18):
        (pasta / f"s01e{numero}.md").write_text(
            arquivo_de_episodio("nao-produzido.", roteiro_autorado(numero),
                                numero=numero),
            encoding="utf-8")
    gerado = saida / "s01e17-antigo"
    gerado.mkdir()
    (gerado / "temporada.json").write_text(json.dumps({"id": "s01e17"}), encoding="utf-8")
    (gerado / "publicacao.json").write_text(json.dumps({"posts": {}}), encoding="utf-8")
    candidato = auto_proximo.escolher(str(pasta), out=str(saida))
    assert candidato is not None and candidato.id == "s01e18"


def test_candidato_vem_do_json_fora_do_md(tmp_path, saida, monkeypatch):
    """Sem secao no arquivo, o JSON de roteiros (DRAMAMUSE_ROTEIROS) serve."""
    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "s01e16.md").write_text("Status: no ar.\n", encoding="utf-8")
    (pasta / "s01e17.md").write_text("Status: nao-produzido. Sem roteiro.\n",
                                     encoding="utf-8")
    roteiros = tmp_path / "prova" / "roteiros"
    roteiros.mkdir(parents=True)
    (roteiros / "s01e17.json").write_text(json.dumps(roteiro_autorado(17)),
                                          encoding="utf-8")
    monkeypatch.setenv(auto_proximo.VARIAVEL_ROTEIROS, str(tmp_path / "prova"))
    candidato = auto_proximo.escolher(str(pasta), out=str(saida))
    assert candidato is not None and candidato.id == "s01e17"
    assert candidato.fonte == "JSON"


def test_desligado_por_env(temporada_vazia, saida, monkeypatch):
    monkeypatch.setenv(auto_proximo.VARIAVEL, "0")
    assert auto_proximo.ligado() is False
    antes = {p.name: p.read_bytes() for p in temporada_vazia.iterdir()}
    rel = auto_proximo.rodar(str(temporada_vazia), out=str(saida), completar=proibido)
    assert rel == {**rel, "ok": False, "motivo": "desligado", "id": None}
    assert {p.name: p.read_bytes() for p in temporada_vazia.iterdir()} == antes
    monkeypatch.setenv(auto_proximo.VARIAVEL, "1")
    assert auto_proximo.ligado() is True
    monkeypatch.delenv(auto_proximo.VARIAVEL)
    assert auto_proximo.ligado() is True


def test_roteiro_de_outro_episodio_e_recusado(tmp_path, saida):
    pasta = tmp_path / "s01"
    pasta.mkdir()
    (pasta / "s01e16.md").write_text("Status: no ar.\n", encoding="utf-8")
    alheio = dict(roteiro_autorado(18))
    alheio["episodio"] = 18
    (pasta / "s01e17.md").write_text(
        arquivo_de_episodio("nao-produzido.", alheio, numero=17), encoding="utf-8")
    with pytest.raises(auto_proximo.RecusaAuto) as erro:
        auto_proximo.escolher(str(pasta), out=str(saida))
    assert "nao misturo episodio" in str(erro.value)


# --- julgamento, reescrita e escrita ------------------------------------------

def test_falha_e_depois_passa_marca_proximo_e_commita(
        temporada_vazia, saida, repo_cerebro):
    pasta = temporada_vazia
    chamadas = {"juiz": 0}

    def juiz(prompt):
        chamadas["juiz"] += 1
        return resposta_juiz(3 if chamadas["juiz"] == 1 else 8)

    modelo = Modelo(juiz=juiz)
    rel = auto_proximo.rodar(str(pasta), out=str(saida), completar=modelo)

    assert rel["ok"] is True
    assert rel["id"] == "s01e17"
    assert rel["regens"] == 1
    assert rel["commit"]["commitado"] is True
    assert any("REESCRITA_GUIADA" in p for p in modelo.prompts)

    texto = (temporada_vazia / "s01e17.md").read_text(encoding="utf-8")
    assert texto.count("Status:") == 1
    assert "Status: proximo" in texto
    roteiro = fabrica.roteiro_dos_gates(texto)
    assert roteiro is not None, "a secao dos gates precisa continuar legivel"
    assert roteiro["aprovado_pelos_gates"] is True
    assert temporada.ler_temporada(str(temporada_vazia))[1].classe == temporada.PROXIMO

    log = git(repo_cerebro, "log", "--oneline").stdout
    assert "status proximo: S01E17" in log
    pendente = git(repo_cerebro, "status", "--porcelain", "--", "s01/s01e17.md").stdout
    assert pendente.strip() == "", "o arquivo do episodio precisa estar commitado"


def test_reprovado_sempre_nao_altera_nada(temporada_vazia, saida, repo_cerebro):
    pasta = temporada_vazia
    git(repo_cerebro, "add", "-A")
    git(repo_cerebro, "commit", "-q", "-m", "estado inicial")
    antes = {p.name: p.read_bytes() for p in temporada_vazia.iterdir()}
    head = git(repo_cerebro, "rev-parse", "HEAD").stdout

    modelo = Modelo(juiz=lambda prompt: resposta_juiz(2))
    with pytest.raises(auto_proximo.FalhaAuto) as erro:
        auto_proximo.rodar(str(pasta), out=str(saida), completar=modelo)

    linha = erro.value.linha()
    assert linha.startswith("FALHA_AUTO_PROXIMO s01e17 ")
    assert "det=" in linha and "llm=FAIL" in linha and "regens=3/3" in linha
    assert "nada foi alterado" in linha
    assert {p.name: p.read_bytes() for p in temporada_vazia.iterdir()} == antes
    assert git(repo_cerebro, "rev-parse", "HEAD").stdout == head
    assert git(repo_cerebro, "status", "--porcelain").stdout.strip() == ""


def test_roteiro_que_ja_passa_nao_reescreve(temporada_vazia, saida):
    modelo = Modelo()
    rel = auto_proximo.rodar(str(temporada_vazia), out=str(saida), completar=modelo,
                             commit=False)
    assert rel["ok"] is True and rel["regens"] == 0
    assert not any("REESCRITA_GUIADA" in p for p in modelo.prompts)
    assert rel["commit"] == {"commitado": False, "sha": None, "motivo": "commit desligado"}
    assert "Status: proximo" in (temporada_vazia / "s01e17.md").read_text(encoding="utf-8")


def test_escrita_preserva_o_resto_do_arquivo(tmp_path):
    original = ("---\ntipo: episodio\n---\n# S01E17\n\n"
                "Status: nao-produzido.\n\nLacuna, nao inventar.\n")
    roteiro = roteiro_autorado(17)
    novo = fabrica.substituir_secao_gates(original, roteiro)
    assert novo.count("## Roteiro dos gates") == 1
    relido = fabrica.roteiro_dos_gates(novo)
    assert relido is not None and relido["cenas"] == roteiro["cenas"]
    marcado = temporada.marcar_proximo(novo)
    assert "Status: proximo" in marcado
    assert "Lacuna, nao inventar." in marcado
    assert marcado.replace("Status: proximo", "Status: nao-produzido.") == novo
    # so a linha Status muda, e passar de novo nao muda mais nada
    assert fabrica.substituir_secao_gates(marcado, roteiro) == marcado
    assert temporada.marcar_proximo(marcado) == marcado


def test_marcar_status_recusa_duas_linhas(tmp_path):
    with pytest.raises(temporada.Recusa):
        temporada.marcar_proximo("Status: feito\nStatus: proximo\n")


# --- o job: o seletor usa o auto proximo -------------------------------------

@pytest.fixture
def job_dry(tmp_path, temporada_vazia, saida):
    """Wrapper do job com temporada, dados e binarios isolados em tmp_path."""
    binario = tmp_path / "app" / ".venv" / "bin"
    binario.mkdir(parents=True)
    dados = saida.parent
    python = binario / "python"
    python.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from dramamuse import utils\n"
        "def sem_rede(evento, args):\n"
        "    if evento.startswith('socket.'):\n"
        "        raise AssertionError('rede proibida no teste do job')\n"
        "sys.addaudithook(sem_rede)\n"
        "utils.carregar_dotenv = lambda: None\n"
        "exec(compile(sys.stdin.read(), '<seletor-wrapper>', 'exec'))\n",
        encoding="utf-8")
    python.chmod(0o755)
    cli = binario / "dramamuse"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        "Path('chamada-cli.json').write_text(json.dumps({'argv': sys.argv[1:]}))\n"
        "sys.exit(97)\n",
        encoding="utf-8")
    cli.chmod(0o755)
    texto = WRAPPER.read_text(encoding="utf-8")
    texto = texto.replace("APP=/projetos/dramaMuse-prod\n", f'APP="{tmp_path / "app"}"\n')
    texto = texto.replace("exec 9>/tmp/dramamuse.lock\n", f'exec 9>"{tmp_path / "job.lock"}"\n')
    ambiente = {
        "PATH": os.defpath,
        "PYTHONPATH": str(ROOT / "src"),
        "DRAMAMUSE_DADOS": str(dados),
        "DRAMAMUSE_TEMPORADA": str(temporada_vazia),
        "DRAMAMUSE_PERFIL": "en_folclore",
        # rede proibida: o dry-run nao pode chamar LLM
        "DRAMAMUSE_EN_DRY": "1",
    }
    resultado = subprocess.run(["sh", "-c", texto], cwd=tmp_path,
                               env={**os.environ, **ambiente},
                               capture_output=True, text=True, timeout=60)
    return resultado, dados, ambiente, texto


def test_job_sem_proximo_imprime_auto_proximo_dry(job_dry, tmp_path):
    resultado, dados, ambiente, _ = job_dry
    assert resultado.returncode == 0, resultado.stderr
    assert "AUTO_PROXIMO_DRY s01e17" in resultado.stdout
    assert "Roteiro dos gates" in resultado.stdout
    assert "sem LLM, sem escrita, sem geracao" in resultado.stdout
    assert not (dados / "chamada-cli.json").exists()
    assert not (tmp_path / "chamada-cli.json").exists()
    assert "Status: nao-produzido" in (Path(ambiente["DRAMAMUSE_TEMPORADA"])
                                       / "s01e17.md").read_text(encoding="utf-8")


def test_commitar_resolve_symlink_fora_da_arvore_real(tmp_path, saida):
    real_root = tmp_path / "projetos" / "hermes-work"
    repo = real_root / "segundo-cerebro"
    s01 = repo / "projetos" / "canais" / "arquivo-sombrio" / "s01"
    s01.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "teste@local")
    git(repo, "config", "user.name", "teste")
    (s01 / "s01e16.md").write_text(
        arquivo_de_episodio("no ar. YouTube 2026-10-22 19:06 BRT.", numero=16),
        encoding="utf-8")
    (s01 / "s01e17.md").write_text(
        arquivo_de_episodio("nao-produzido. Sem roteiro. Sem artefato.",
                            roteiro_autorado(17), numero=17),
        encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "inicial")

    atalho_pai = tmp_path / "root"
    atalho_pai.mkdir()
    atalho = atalho_pai / "hermes-work"
    atalho.symlink_to(real_root)
    s01_via_symlink = (atalho / "segundo-cerebro" / "projetos" / "canais"
                       / "arquivo-sombrio" / "s01")

    rel = auto_proximo.rodar(str(s01_via_symlink), out=str(saida),
                             completar=Modelo())
    assert rel["ok"] is True
    assert rel["commit"]["commitado"] is True
    assert rel["commit"]["arquivos"] == [
        "projetos/canais/arquivo-sombrio/s01/s01e17.md"
    ]
    assert git(repo, "status", "--porcelain").stdout.strip() == ""
