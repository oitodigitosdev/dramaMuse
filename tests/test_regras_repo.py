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


NOME_ANTIGO = re.compile(r"brazilian[\s_-]*night|night[\s_-]*road[\s_-]*tapes", re.I)
FERRAMENTAS_HISTORICAS_S01 = frozenset({
    "src/dramamuse/seriado.py",
    "src/dramamuse/fabrica.py",
    "src/dramamuse/fabrica_roteiros.py",
    "src/dramamuse/juizes_llm.py",
    "src/dramamuse/temporada.py",
    "src/dramamuse/busca_titulos.py",
})
SCRIPTS_LEGADOS = frozenset({
    "scripts/job_diario.sh",
})


def test_regex_nome_antigo_cobre_separadores_sem_falso_positivo():
    for texto in (
        "The Night Road Tapes",
        "#TheNightRoadTapes",
        "night_road_tapes",
        "night-road-tapes",
        "The Brazilian Night",
        "@thebraziliannight",
        "brazilian_night",
        "brazilian-night",
    ):
        assert NOME_ANTIGO.search(texto), f"esperava casar {texto!r}"
    for texto in (
        "Legends in Ink",
        "night road",
        "old tapes",
        "tapes",
        "brazilian folklore",
    ):
        assert not NOME_ANTIGO.search(texto), f"falso positivo em {texto!r}"


def test_codigo_nao_usa_nome_antigo_do_canal():
    # S01 usou "The Brazilian Night" (E12) e "The Night Road Tapes" (S01); ferramentas
    # historicas da serie e o script legado seguem como registro nas listas acima.
    achados = []
    for caminho in glob.glob(os.path.join(RAIZ, "src", "**", "*.py"), recursive=True):
        if not os.path.isfile(caminho):
            continue
        rel = os.path.relpath(caminho, RAIZ).replace(os.sep, "/")
        if rel in FERRAMENTAS_HISTORICAS_S01:
            continue
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            if NOME_ANTIGO.search(f.read()):
                achados.append(rel)
    for caminho in glob.glob(os.path.join(RAIZ, "scripts", "*")):
        if not os.path.isfile(caminho):
            continue
        rel = os.path.relpath(caminho, RAIZ).replace(os.sep, "/")
        if rel in SCRIPTS_LEGADOS:
            continue
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            if NOME_ANTIGO.search(f.read()):
                achados.append(rel)
    assert not achados, (f"nome antigo do canal em {achados}: use capa.SERIE_PADRAO "
                         "('Legends in Ink')")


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


SEM_TRAVA_JUIZES = "SEM_TRAVA_JUIZES"


def test_trava_dos_juizes_nao_tem_desligamento_por_env():
    achados = []
    # scripts/dramamuse_lane.py cita o nome so na lista de envs proibidas da lane.
    arquivos = glob.glob(os.path.join(RAIZ, "src", "dramamuse", "**", "*.py"),
                         recursive=True)
    for caminho in arquivos:
        with open(caminho, encoding="utf-8") as f:
            if SEM_TRAVA_JUIZES in f.read():
                achados.append(os.path.relpath(caminho, RAIZ))
    assert not achados, (
        "trava dos juizes nao tem desligamento por env; veja "
        f"juizo_roteiro.aprovacao_juizes; achado em {achados}")


def test_agentes_documentam_staging_e_main():
    # 07/11: varias branches feat/fix/arquivo-vps e worktrees; Jarvis pediu so staging+main.
    agents = open(os.path.join(RAIZ, "AGENTS.md"), encoding="utf-8").read()
    handoff = open(os.path.join(RAIZ, "docs", "HANDOFF.md"), encoding="utf-8").read()
    assert "Branches permanentes" in agents
    assert "`staging`" in agents and "`main`" in agents
    assert "origin/staging" in handoff
    assert "lane-e21-candidate" in agents


def _gravadores_post(texto):
    import ast
    gravadores = []
    for funcao in ast.walk(ast.parse(texto)):
        if not isinstance(funcao, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        nos = list(ast.walk(funcao))
        menciona_post = any(isinstance(n, ast.Constant) and n.value == 'post.md' for n in nos)
        escreve = any(
            isinstance(n, ast.Call) and (
                isinstance(n.func, ast.Attribute) and n.func.attr in ('write_text', 'write_bytes')
                or isinstance(n.func, ast.Name) and n.func.id == 'open' and any(
                    isinstance(v, ast.Constant) and isinstance(v.value, str)
                    and any(m in v.value for m in ('w', 'a', '+'))
                    for v in [*n.args[1:2], *(k.value for k in n.keywords if k.arg == 'mode')]))
            for n in nos)
        if menciona_post and escreve:
            gravadores.append(funcao.name)
    return gravadores


def test_post_tem_um_dono_para_preservar_creditos():
    achados = []
    for caminho in glob.glob(os.path.join(RAIZ, 'src', '**', '*.py'), recursive=True):
        with open(caminho, encoding='utf-8') as arquivo:
            for funcao in _gravadores_post(arquivo.read()):
                if os.path.basename(caminho) != 'pipeline.py' or funcao != 'escrever_post':
                    achados.append(f'{os.path.relpath(caminho, RAIZ)}:{funcao}')
    assert not achados, (f'post.md tem gravadores indevidos em {achados}; '
                         'use pipeline.escrever_post; recibo Jev pertence ao roteiro.json')
