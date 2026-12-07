"""Regras do /correct: cada teste trava um erro que agentes repetiram (tabela em AGENTS.md)."""
import glob
import os
import re

import pytest

from dramamuse.artifacts import validar_credito_texto

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("sidecar", sorted(glob.glob(os.path.join(RAIZ, "musica", "*.credito.txt"))))
def test_credito_da_biblioteca_no_formato_validado(sidecar):
    # 10/10 e 12/10: credito sem fonte / em PT so reprovou na hora de gerar o E14.
    texto = open(sidecar, encoding="utf-8").read().strip()
    try:
        validar_credito_texto(texto)
    except RuntimeError as exc:
        pytest.fail(f"{os.path.basename(sidecar)}: {exc}. Use o formato de musica.CRED_PADRAO: "
                    "'<Faixa> - Kevin MacLeod (incompetech.com)' + "
                    "'Licensed under Creative Commons: By Attribution 4.0 License'.")


NOME_ANTIGO = re.compile(r"brazilian\s+night", re.I)


def test_codigo_nao_usa_nome_antigo_do_canal():
    # E12 foi ao ar como "The Brazilian Night"; o prompt manteve o nome ate o PR #82.
    achados = []
    arquivos = glob.glob(os.path.join(RAIZ, "src", "**", "*.py"), recursive=True)
    arquivos += glob.glob(os.path.join(RAIZ, "scripts", "*"))
    for caminho in arquivos:
        if os.path.isfile(caminho):
            with open(caminho, encoding="utf-8", errors="ignore") as f:
                if NOME_ANTIGO.search(f.read()):
                    achados.append(os.path.relpath(caminho, RAIZ))
    assert not achados, (f"nome antigo do canal em {achados}: use capa.SERIE_PADRAO "
                         "('The Night Road Tapes')")


ESCRITA_MANIFESTO = re.compile(r"open\(.*manifest.*[\"']w[\"']")


def test_so_o_modulo_manifesto_grava_manifesto_json():
    # OIT-37 (S01E16, 22/10): pipeline regravou uma copia velha e apagou cartela_final_s
    # que a capa tinha gravado; o --verificar reprovou tomadas_duracao_total.
    achados = []
    for caminho in glob.glob(os.path.join(RAIZ, "src", "**", "*.py"), recursive=True):
        if os.path.basename(caminho) == "manifesto.py":
            continue
        with open(caminho, encoding="utf-8") as f:
            for n, linha in enumerate(f, 1):
                if ESCRITA_MANIFESTO.search(linha):
                    achados.append(f"{os.path.relpath(caminho, RAIZ)}:{n}")
    assert not achados, (f"manifesto.json gravado direto em {achados}: use "
                         "dramamuse.manifesto.atualizar(pasta, campo=valor) (ou criar no render)")


def test_agentes_documentam_staging_e_main():
    agents = open(os.path.join(RAIZ, "AGENTS.md"), encoding="utf-8").read()
    assert "staging" in agents and "main" in agents


def test_cli_recusa_dry_run_com_publicar(tmp_path, monkeypatch):
    from dramamuse import cli
    ep = tmp_path / "ep"
    ep.mkdir()
    (ep / "short.mp4").write_bytes(b"fake")
    chamou = []
    monkeypatch.setattr("dramamuse.publicar.publicar_episodio", lambda *a, **kw: chamou.append(1))
    monkeypatch.setattr("sys.argv", ["dramamuse", "--dry-run", "--publicar", "--episodio", str(ep)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code != 0 and not chamou


def test_carregar_dotenv_respeita_no_dotenv(tmp_path, monkeypatch):
    from dramamuse.utils import carregar_dotenv
    env_file = tmp_path / ".env"
    env_file.write_text("DRAMAMUSE_TESTE_SEGREDO=vazou\n", encoding="utf-8")
    monkeypatch.delenv("DRAMAMUSE_TESTE_SEGREDO", raising=False)
    monkeypatch.setenv("DRAMAMUSE_NO_DOTENV", "1")
    assert carregar_dotenv(str(env_file)) is None
    assert "DRAMAMUSE_TESTE_SEGREDO" not in os.environ


def test_sem_segredos_ou_env_versionados():
    import subprocess
    arquivos = subprocess.check_output(["git", "-C", RAIZ, "ls-files"], text=True).splitlines()
    proibidos = [
        f for f in arquivos
        if (os.path.basename(f).startswith(".env") and os.path.basename(f) != ".env.example")
        or f.endswith(".key") or os.path.basename(f) == "chaves"
    ]
    assert not proibidos, f"arquivos sensiveis versionados: {proibidos}"


def test_docs_ativos_nao_contradizem_contrato():
    obsoletos = (re.compile(r"61\s*[-–]\s*95\s*s", re.I), re.compile(r"106\s*[-–]\s*230"),
                 re.compile(r"brazilian\s+night", re.I), re.compile(r"video-url.*pula\s+o\s+upload", re.I))
    for nome in ("AGENTS.md", "README.md"):
        texto = open(os.path.join(RAIZ, nome), encoding="utf-8").read()
        for pat in obsoletos:
            assert not pat.search(texto), f"{nome} contem trecho obsoleto ({pat.pattern})"
