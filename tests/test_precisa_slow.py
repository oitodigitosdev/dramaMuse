"""Seletor da CI: quando os testes lentos de render (`pytest -m slow`) rodam."""
import importlib.util
import io
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "precisa_slow", RAIZ / "scripts" / "precisa_slow.py")
assert SPEC and SPEC.loader
ps = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ps)


def _rodar(monkeypatch, capsys, alterados):
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(a + "\n" for a in alterados)))
    assert ps.main() == 0
    saida = capsys.readouterr()
    return saida.out.strip(), saida.err.strip()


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


def test_sem_alteracao_nao_roda_os_lentos(monkeypatch, capsys):
    saida, _ = _rodar(monkeypatch, capsys, [])
    assert saida == "nao"


def test_lentos_dependem_dos_testes_marcados_e_do_conftest():
    deps, _ = ps.calcular()
    assert "tests/conftest.py" in deps
    assert "tests/test_verificar.py" in deps
    assert "src/dramamuse/render.py" in deps
    # Arquivo de teste sem marca slow e sem import pelos lentos fica de fora.
    assert "tests/test_abertura.py" not in deps


def test_import_transitivo_dentro_do_pacote():
    deps, _ = ps.calcular()
    # pipeline importa render, e os testes lentos importam pipeline no nivel do modulo.
    assert "src/dramamuse/render.py" in deps
    # modulo importado por conftest (fixture) tambem entra.
    assert "src/dramamuse/pipeline.py" in deps


def test_workflow_condiciona_o_step_slow():
    texto = (RAIZ / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    assert "scripts/precisa_slow.py" in texto
    assert "git diff --name-only \"origin/${BASE_REF}...HEAD\"" in texto
    assert "if: steps.slow.outputs.slow == 'sim'" in texto
    assert "id: slow" in texto
