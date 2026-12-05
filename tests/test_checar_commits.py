import importlib.util
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("checar_commits", RAIZ / "scripts" / "checar_commits.py")
assert SPEC and SPEC.loader
cc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cc)


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _repo(tmp_path, *assuntos):
    _git(tmp_path, "init", "-q", "-b", "main")
    for chave, valor in (("user.email", "t@l"), ("user.name", "t"), ("commit.gpgsign", "false")):
        _git(tmp_path, "config", chave, valor)
    for i, assunto in enumerate(assuntos):
        (tmp_path / f"f{i}").write_text(str(i))
        _git(tmp_path, "add", "-A")
        _git(tmp_path, "commit", "-qm", assunto)


def test_formatos_do_repo_passam(tmp_path, monkeypatch):
    _repo(tmp_path, "base", "feat(verificar): mede a abertura", "[neon] corrige achado",
          "docs: atualiza o handoff", "Merge pull request #1 de x", 'Revert "feat: teste"')
    monkeypatch.chdir(tmp_path)
    assert cc.sem_formato("HEAD~5..HEAD") == []


def test_commit_fora_do_formato_e_acusado(tmp_path, monkeypatch):
    _repo(tmp_path, "base", "ajusta coisa", "feat sem dois pontos")
    monkeypatch.chdir(tmp_path)
    assert cc.main(["HEAD~2..HEAD"]) == 1
    assert len(cc.sem_formato("HEAD~2..HEAD")) == 2


def test_commit_de_merge_real_fica_isento(tmp_path, monkeypatch):
    _repo(tmp_path, "base")
    _git(tmp_path, "checkout", "-qb", "ramo")
    (tmp_path / "ramo.txt").write_text("r")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "feat: ramo")
    _git(tmp_path, "checkout", "-q", "main")
    (tmp_path / "main.txt").write_text("m")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "chore: main")
    _git(tmp_path, "merge", "--no-ff", "ramo", "-m", "merge: sincroniza ramo")
    monkeypatch.chdir(tmp_path)
    assert cc.sem_formato("HEAD~2..HEAD") == []
