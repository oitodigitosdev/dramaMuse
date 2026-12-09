"""Seletor da CI: quando os testes lentos de render (`pytest -m slow`) rodam."""
import importlib.util
import io
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "precisa_slow", RAIZ / "scripts" / "precisa_slow.py")
assert SPEC and SPEC.loader
ps = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ps)


def _rodar(monkeypatch, capsys, alterados):
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(a + "\n" for a in alterados)))
    assert ps.main([]) == 0
    saida = capsys.readouterr()
    return saida.out.strip(), saida.err.strip()


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _criar_repo_com_merge_pr(tmp_path: Path) -> Path:
    repo = tmp_path / "origem"
    repo.mkdir()
    _git(repo, "init", "-b", "staging")
    _git(repo, "config", "user.email", "ci@test.local")
    _git(repo, "config", "user.name", "CI Test")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    (repo / "velho.txt").write_text("apagar\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "feat-pr")
    (repo / "docs.md").write_text("commit 1\n", encoding="utf-8")
    _git(repo, "add", "docs.md")
    _git(repo, "commit", "-m", "feat: primeiro commit do pr")

    (repo / "velho.txt").unlink()
    (repo / "outro.md").write_text("commit 2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "feat: segundo commit do pr")

    _git(repo, "checkout", "staging")
    (repo / "base_extra.md").write_text("avanco na base\n", encoding="utf-8")
    _git(repo, "add", "base_extra.md")
    _git(repo, "commit", "-m", "chore: avanco na base")

    # Simula refs/pull/N/merge: primeiro pai = base (staging), segundo pai = PR.
    _git(repo, "merge", "--no-ff", "feat-pr", "-m", "Merge PR into staging")
    return repo


def test_mudar_render_roda_os_lentos(monkeypatch, capsys):
    saida, motivo = _rodar(monkeypatch, capsys, ["src/dramamuse/render.py"])
    assert saida == "sim"
    assert "src/dramamuse/render.py" in motivo


def test_docs_e_mapa_nao_rodam_os_lentos(monkeypatch, capsys):
    saida, _ = _rodar(monkeypatch, capsys, ["docs/HANDOFF.md", "FEATURE_MAP.md"])
    assert saida == "nao"


def test_modulo_real_fora_do_conjunto_nao_roda_os_lentos(monkeypatch, capsys):
    deps, _ = ps.calcular()
    fora = [
        caminho for caminho in ps.arquivos_py(ps.SRC)
        if caminho.relative_to(ps.RAIZ).as_posix() not in deps
    ]
    assert fora, "todo o src entrou nas dependencias dos lentos; revise a analise"
    alvo = fora[0].relative_to(ps.RAIZ).as_posix()
    saida, _ = _rodar(monkeypatch, capsys, [alvo])
    assert saida == "nao"


def test_uv_lock_roda_os_lentos(monkeypatch, capsys):
    saida, _ = _rodar(monkeypatch, capsys, ["uv.lock"])
    assert saida == "sim"


def test_arquivo_novo_e_desconhecido_em_src_roda_os_lentos(monkeypatch, capsys):
    saida, _ = _rodar(monkeypatch, capsys, ["src/dramamuse/modulo_novo_inexistente.py"])
    assert saida == "sim"


def test_arquivo_apagado_em_src_roda_os_lentos(monkeypatch, capsys):
    saida, _ = _rodar(monkeypatch, capsys, ["src/dramamuse/apagado.py"])
    assert saida == "sim"


def test_remotion_kit_roda_os_lentos(monkeypatch, capsys):
    _, usa_kit = ps.calcular()
    assert usa_kit is True
    saida, motivo = _rodar(
        monkeypatch, capsys, ["src/dramamuse/remotion_kit/src/index.ts"]
    )
    assert saida == "sim"
    assert "tocou src/dramamuse/remotion_kit/src/index.ts" in motivo


def test_sem_alteracao_nao_roda_os_lentos(monkeypatch, capsys):
    saida, _ = _rodar(monkeypatch, capsys, [])
    assert saida == "nao"


def test_lentos_dependem_dos_testes_marcados_e_do_conftest():
    deps, _ = ps.calcular()
    assert "conftest.py" in deps
    assert "tests/conftest.py" in deps
    assert "tests/test_verificar.py" in deps
    assert "src/dramamuse/render.py" in deps
    # Arquivo de teste sem marca slow e sem import pelos lentos fica de fora.
    assert "tests/test_abertura.py" not in deps


def test_conftest_raiz_roda_os_lentos(monkeypatch, capsys):
    saida, motivo = _rodar(monkeypatch, capsys, ["conftest.py"])
    assert saida == "sim"
    assert "conftest.py" in motivo


def test_import_transitivo_dentro_do_pacote():
    deps, _ = ps.calcular()
    # pipeline importa render, e os testes lentos importam pipeline no nivel do modulo.
    assert "src/dramamuse/render.py" in deps
    # modulo importado por conftest (fixture) tambem entra.
    assert "src/dramamuse/pipeline.py" in deps


def test_imports_absolutos_relativos_importlib_e_conftest_aninhado(tmp_path):
    src = tmp_path / "src" / "dramamuse"
    tests_sub = tmp_path / "tests" / "sub"
    src.mkdir(parents=True)
    tests_sub.mkdir(parents=True)

    (src / "__init__.py").write_text("", encoding="utf-8")
    # Import absoluto `from dramamuse import ...` dentro de um modulo do pacote.
    (src / "a.py").write_text("from dramamuse import b\n", encoding="utf-8")
    # Import relativo + importlib absoluto e relativo.
    (src / "b.py").write_text(
        "import importlib\n"
        "from . import c\n"
        "importlib.import_module('dramamuse.d')\n"
        "importlib.import_module('.e', __package__)\n"
        "__import__('dramamuse.f')\n",
        encoding="utf-8",
    )
    for mod in ("c", "d", "e", "f", "da_conftest", "do_helper", "isolado"):
        (src / f"{mod}.py").write_text("X = 1\n", encoding="utf-8")

    (tests_sub / "conftest.py").write_text(
        "from dramamuse import da_conftest\n", encoding="utf-8"
    )
    (tests_sub / "helper_local.py").write_text(
        "from dramamuse import do_helper\n", encoding="utf-8"
    )
    (tests_sub / "test_lento.py").write_text(
        "import pytest\n"
        "from dramamuse import a\n"
        "from tests.sub import helper_local\n"
        "@pytest.mark.slow\n"
        "def test_ok(): pass\n",
        encoding="utf-8",
    )

    deps, _ = ps.calcular(tmp_path)
    for esperado in (
        "tests/sub/test_lento.py",
        "tests/sub/conftest.py",
        "tests/sub/helper_local.py",
        "src/dramamuse/a.py",
        "src/dramamuse/b.py",
        "src/dramamuse/c.py",
        "src/dramamuse/d.py",
        "src/dramamuse/e.py",
        "src/dramamuse/f.py",
        "src/dramamuse/da_conftest.py",
        "src/dramamuse/do_helper.py",
    ):
        assert esperado in deps
    assert "src/dramamuse/isolado.py" not in deps


def test_erro_de_sintaxe_na_analise_nao_e_engolido(tmp_path):
    src = tmp_path / "src" / "dramamuse"
    tests = tmp_path / "tests"
    src.mkdir(parents=True)
    tests.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "quebrado.py").write_text("def (\n", encoding="utf-8")
    (tests / "test_lento.py").write_text(
        "import pytest\nfrom dramamuse import quebrado\n@pytest.mark.slow\ndef test_x(): pass\n",
        encoding="utf-8",
    )
    with pytest.raises(SyntaxError):
        ps.calcular(tmp_path)


def test_alterados_pr_em_merge_commit_raso_depth_2(tmp_path):
    origem = _criar_repo_com_merge_pr(tmp_path)
    clone = tmp_path / "clone-depth-2"
    subprocess.run(
        ["git", "clone", "--depth=2", f"file://{origem}", str(clone)],
        check=True,
        capture_output=True,
        text=True,
    )
    alterados = ps.alterados_pr(clone)
    assert set(alterados) == {"docs.md", "outro.md", "velho.txt"}
    assert "base_extra.md" not in alterados


def test_alterados_pr_em_depth_1_cai_no_fallback_seguro(tmp_path, monkeypatch, capsys):
    origem = _criar_repo_com_merge_pr(tmp_path)
    clone = tmp_path / "clone-depth-1"
    subprocess.run(
        ["git", "clone", "--depth=1", f"file://{origem}", str(clone)],
        check=True,
        capture_output=True,
        text=True,
    )
    with pytest.raises(RuntimeError):
        ps.alterados_pr(clone)

    monkeypatch.setattr(ps, "RAIZ", clone)
    assert ps.main(["--pr"]) == 0
    saida = capsys.readouterr()
    assert saida.out.strip() == "sim"
    assert "erro na analise" in saida.err


def test_alterados_pr_em_commit_comum_cai_no_fallback_seguro(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "linear"
    repo.mkdir()
    _git(repo, "init", "-b", "staging")
    _git(repo, "config", "user.email", "ci@test.local")
    _git(repo, "config", "user.name", "CI Test")
    (repo / "a.txt").write_text("1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "c1")
    (repo / "b.txt").write_text("2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "c2")

    with pytest.raises(RuntimeError):
        ps.alterados_pr(repo)

    monkeypatch.setattr(ps, "RAIZ", repo)
    assert ps.main(["--pr"]) == 0
    saida = capsys.readouterr()
    assert saida.out.strip() == "sim"
    assert "erro na analise" in saida.err


def test_ciclos_contrato_e_verificar_quebrados():
    imps_contrato = ps.nomes_importados(
        ps.SRC / "dramamuse" / "contrato.py", "dramamuse.contrato"
    )
    assert "dramamuse.verificar" not in imps_contrato
    assert not any(
        n == "dramamuse" or n.startswith("dramamuse.") for n in imps_contrato
    )

    imps_verificar = ps.nomes_importados(
        ps.SRC / "dramamuse" / "verificar.py", "dramamuse.verificar"
    )
    assert "dramamuse.pipeline" not in imps_verificar
    assert "dramamuse.manifesto" in imps_verificar


def test_modulos_desacoplados_nao_disparam_slow(monkeypatch, capsys):
    for mod in (
        "src/dramamuse/acervo_imagens.py",
        "src/dramamuse/pendentes.py",
        "src/dramamuse/turno.py",
    ):
        saida, _ = _rodar(monkeypatch, capsys, [mod])
        assert saida == "nao", f"{mod} disparou slow inesperadamente"


def test_script_de_instalacao_do_ffmpeg_roda_os_lentos(monkeypatch, capsys):
    # troca o que o runner tem de media (encoders, libass, fontes): renders lentos
    # podem passar com o ambiente errado, então roda sempre.
    saida, motivo = _rodar(monkeypatch, capsys, ["scripts/ci_instala_ffmpeg.sh"])
    assert saida == "sim"
    assert "scripts/ci_instala_ffmpeg.sh" in motivo


def test_workflow_condiciona_o_job_slow_no_escolhe():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    assert "scripts/precisa_slow.py --pr" in texto
    assert "git fetch --no-tags" not in texto
    assert "precisa_slow: ${{ steps.precisa_slow.outputs.precisa_slow }}" in texto
    assert "if: needs.escolhe.outputs.precisa_slow == 'sim'" in texto
    assert "if: steps.slow.outputs.slow == 'sim'" not in texto


def test_workflow_instala_ffmpeg_pelo_script_sem_recomendados():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    # Os dois jobs que renderizam chamam o script, que corta recomendados e trava
    # o passo em 6 min; antes um espelho apt lento segurava o job por 25 min.
    assert texto.count("run: bash scripts/ci_instala_ffmpeg.sh") == 2
    assert "sudo apt-get install -y ffmpeg" not in texto
    script = (RAIZ / "scripts" / "ci_instala_ffmpeg.sh").read_text(encoding="utf-8")
    assert "--no-install-recommends" in script
    assert "Acquire::http::Timeout=20" in script
    assert "timeout-minutes: 6" in texto


def test_arquivo_lento_ignora_mark_slow_em_string_literal(tmp_path):
    arquivo = tmp_path / "test_exemplo.py"
    arquivo.write_text(
        'TEXTO = "use @pytest.mark.slow aqui"\n'
        'OUTRO = "mark.slow"\n'
        "def test_x():\n"
        "    assert TEXTO\n",
        encoding="utf-8",
    )
    assert ps.arquivo_lento(arquivo) is False


@pytest.mark.parametrize("codigo", [
    "import pytest\n@pytest.mark.slow\ndef test_x():\n    pass\n",
    "from pytest import mark\n@mark.slow\ndef test_x():\n    pass\n",
    "import pytest\npytestmark = pytest.mark.slow\n",
])
def test_arquivo_lento_detecta_marca_real(tmp_path, codigo):
    arquivo = tmp_path / "test_exemplo.py"
    arquivo.write_text(codigo, encoding="utf-8")
    assert ps.arquivo_lento(arquivo) is True


def test_arquivo_lento_trata_erro_de_sintaxe_como_lento(tmp_path):
    arquivo = tmp_path / "test_quebrado.py"
    arquivo.write_text("def (\n", encoding="utf-8")
    assert ps.arquivo_lento(arquivo) is True


def test_repo_real_deixa_modulos_desacoplados_fora_de_deps():
    deps, _ = ps.calcular()
    for modulo in (
        "src/dramamuse/publicar.py",
        "src/dramamuse/auto_agendar.py",
        "src/dramamuse/host_s3.py",
        "src/dramamuse/host_cloudinary.py",
        "src/dramamuse/hospedagem.py",
        "src/dramamuse/aviso.py",
        "src/dramamuse/cli.py",
        "src/dramamuse/limpeza.py",
    ):
        assert modulo not in deps, f"{modulo} entrou nas dependencias dos lentos"
    for modulo in (
        "src/dramamuse/render.py",
        "src/dramamuse/verificar.py",
        "src/dramamuse/capa.py",
        "src/dramamuse/remotion_m4.py",
        "src/dramamuse/pipeline.py",
    ):
        assert modulo in deps, f"{modulo} saiu das dependencias dos lentos"


def test_arquivo_de_teste_do_proprio_seletor_fica_fora_de_deps():
    deps, _ = ps.calcular()
    assert "tests/test_precisa_slow.py" not in deps
