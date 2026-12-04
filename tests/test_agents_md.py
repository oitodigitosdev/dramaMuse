"""O AGENTS.md só aponta; a prova de que uma regra existe é o teste.

Falha se o arquivo passar do teto (catraca: só desce), citar caminho que não existe
ou voltar a conter prosa que já se provou errada. Antes (53 KB) ele repetia a suíte inteira.
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TEXTO = (RAIZ / "AGENTS.md").read_text(encoding="utf-8")
TETO_BYTES = 6000

PROIBIDO = {
    r"Cloud Agents? do Cursor": "padrão de código é o T3 Code; agentes só orquestram",
    r"checkout de `origin/main`": "produção é release em symlink (DEPLOY.md)",
    r"/root/hermes-work/dramaMuse\b": "esse clone não existe mais",
    r"crontab\.antes-prod": "esse backup não existe mais",
    r"atualize esta tabela": "a tabela regra→código saiu; a suíte é a lista de regras",
}


def test_tamanho_nao_cresce():
    assert len(TEXTO.encode()) <= TETO_BYTES, "AGENTS.md é filosofia e ponteiros; regra nova vira teste"


def test_caminhos_citados_existem():
    citados = set(re.findall(r"`((?:tests|src/dramamuse|scripts|docs|\.agents/skills)/[\w./-]*?)`", TEXTO))
    assert citados
    faltando = sorted(p for p in citados if not (RAIZ / p.rstrip("/")).exists())
    assert not faltando, faltando


def test_prosa_velha_nao_volta():
    achados = [motivo for rx, motivo in PROIBIDO.items() if re.search(rx, TEXTO)]
    assert not achados, achados
