"""Regressao offline da extracao de `remotion_m4` em modulos proprios.

A validacao pura do plano foi para `dramamuse.plano_visual` e a composicao
deterministica para `dramamuse.remotion_tsx`. Estes testes travam o contrato da
extracao: sem circularidade nem import de render, sem copia das funcoes, nomes
reexportados intactos e o `Episode.tsx` deterministico byte a byte igual ao de
antes da mudanca (sha256 dos goldens).
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dramamuse import plano_visual, remotion_m4, remotion_tsx
from test_remotion_m4 import _plano_valido

RAIZ = Path(__file__).resolve().parents[1]
SRC = RAIZ / "src" / "dramamuse"

# sha256 do TSX deterministico depois do polimento T1 (lista de trechos como
# fonte unica do TSX e do registro de cortes): a composicao mudou de proposito,
# entao o golden acompanha o novo contrato. Antes da extracao era
# 136b16d3.../46009b85...; `test_tsx_do_modulo_novo_e_igual_ao_reexportado`
# garante que `remotion_tsx` e o reexportado seguem identicos.
GOLDEN_PILOTO = "906b2037111ce27311bf3b62d13a91b89c5271cceb99d8822face9047c0df8ce"
GOLDEN_PLANO_COMPLETO = "f09328001658fa4101032f4783cceeb2cfb8008d243be8f75e091ad30d9d4585"


def _piloto() -> tuple[dict, int]:
    exemplo = remotion_m4._exemplo_piloto()
    return exemplo["plano"], int(exemplo["total_frames"])


def _assets_completos(plano: dict) -> list[dict]:
    return [
        {"id": item["id"], "kind": "cutout", "file": f"assets/{item['id']}.png"}
        for item in plano["recortes"]
    ] + [
        {"id": item["id"], "kind": "bg", "file": f"assets/{item['id']}.png"}
        for item in plano["fundos"]
    ]


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _subprocesso(trecho: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(SRC.parent), "DRAMAMUSE_NO_DOTENV": "1"}
    return subprocess.run(
        [sys.executable, "-c", trecho],
        capture_output=True, text=True, env=env, check=False, timeout=60,
    )


@pytest.mark.parametrize("modulo", ["dramamuse.plano_visual", "dramamuse.remotion_tsx"])
def test_modulos_novos_nao_arrastam_render_nem_circularidade(modulo):
    # Importar a validacao/composicao nao pode carregar PIL, requests, o proprio
    # remotion_m4 (ciclo) nem o executor de render.
    trecho = (
        "import sys\n"
        f"import {modulo}\n"
        "proibidos = [m for m in ('PIL', 'requests', 'dramamuse.remotion_m4',\n"
        "                         'dramamuse.remotion_executor') if m in sys.modules]\n"
        "assert not proibidos, proibidos\n"
    )
    res = _subprocesso(trecho)
    assert res.returncode == 0, res.stderr


def test_plano_visual_so_importa_biblioteca_padrao():
    arvore = ast.parse((SRC / "plano_visual.py").read_text(encoding="utf-8"))
    absolutos = {
        alias.name.split(".")[0]
        for no in ast.walk(arvore)
        if isinstance(no, ast.Import)
        for alias in no.names
    } | {
        (no.module or "").split(".")[0]
        for no in ast.walk(arvore)
        if isinstance(no, ast.ImportFrom) and not no.level
    }
    assert absolutos <= {"__future__", "re", "typing"}
    relativos = [
        no for no in ast.walk(arvore)
        if isinstance(no, ast.ImportFrom) and no.level
    ]
    assert relativos == []


def test_remotion_tsx_so_depende_da_validacao():
    arvore = ast.parse((SRC / "remotion_tsx.py").read_text(encoding="utf-8"))
    relativos = {
        no.module for no in ast.walk(arvore)
        if isinstance(no, ast.ImportFrom) and no.level == 1
    }
    assert relativos == {"plano_visual"}


@pytest.mark.parametrize("nome", [
    "_validar_plano",
    "_validar_exigencias_de_historia",
    "_e_inteiro",
    "_dividir_documento",
    "_from_para_entrada",
    "_layout_batida",
    "gerar_tsx_deterministico",
])
def test_remotion_m4_reexporta_mesmo_objeto(nome):
    assert getattr(remotion_m4, nome) is getattr(
        plano_visual if nome in {
            "_validar_plano", "_validar_exigencias_de_historia", "_e_inteiro",
        } else remotion_tsx,
        nome,
    )


def test_constantes_do_dominio_reexportadas():
    for nome in (
        "SFX_VALIDOS", "PALETAS_VALIDAS", "ESCALAS_VALIDAS", "ENTRADAS_VALIDAS",
        "POSES_VALIDAS", "POSES_OBRIGATORIAS", "COMPOSICOES_VALIDAS",
        "GRAFICOS_VALIDOS", "BATIDA_MIN_FRAMES", "BATIDA_MAX_FRAMES", "MAX_APOIO",
    ):
        assert getattr(remotion_m4, nome) == getattr(plano_visual, nome)


@pytest.mark.parametrize("arquivo", ["plano_visual.py", "remotion_tsx.py"])
def test_funcoes_nao_ficaram_duplicadas_em_remotion_m4(arquivo):
    extraidas = {
        "plano_visual.py": {
            "_e_inteiro", "_validar_plano", "_validar_exigencias_de_historia",
        },
        "remotion_tsx.py": {
            "_dividir_documento", "_from_para_entrada", "_layout_batida",
            "gerar_tsx_deterministico",
        },
    }[arquivo]
    novo = ast.parse((SRC / arquivo).read_text(encoding="utf-8"))
    definidas_novo = {
        no.name for no in novo.body if isinstance(no, ast.FunctionDef)
    }
    assert extraidas <= definidas_novo, sorted(extraidas - definidas_novo)
    antigo = ast.parse((SRC / "remotion_m4.py").read_text(encoding="utf-8"))
    definidas_antigo = {
        no.name for no in ast.walk(antigo) if isinstance(no, ast.FunctionDef)
    }
    assert not (extraidas & definidas_antigo), sorted(extraidas & definidas_antigo)


def test_tsx_deterministico_byte_a_byte():
    plano, total_frames = _piloto()
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=total_frames)
    assert _sha(tsx) == GOLDEN_PILOTO

    completo = _plano_valido(total_frames=360)
    assets = [
        {"id": f"sujeito_{i}", "kind": "cutout",
         "file": f"assets/sujeito_{i}.png", "w": 512, "h": 512}
        for i in range(5)
    ] + [
        {"id": "rua", "kind": "bg", "file": "assets/rua.png", "w": 1080, "h": 1920},
        {"id": "quarto", "kind": "bg", "file": "assets/quarto.png", "w": 1080, "h": 1920},
    ]
    tsx_completo = remotion_m4.gerar_tsx_deterministico(completo, assets, total_frames=360)
    assert _sha(tsx_completo) == GOLDEN_PLANO_COMPLETO


def test_tsx_do_modulo_novo_e_igual_ao_reexportado():
    plano, total_frames = _piloto()
    assets = _assets_completos(plano)
    novo = remotion_tsx.gerar_tsx_deterministico(
        plano, assets, total_frames=total_frames,
    )
    reexportado = remotion_m4.gerar_tsx_deterministico(
        plano, assets, total_frames=total_frames,
    )
    assert novo.encode("utf-8") == reexportado.encode("utf-8")


def test_dividir_documento_contrato():
    assert remotion_tsx._dividir_documento("GUARD RADIO — LAST / TAPE 7") == (
        "GUARD RADIO", "LAST", "TAPE 7",
    )
    assert remotion_tsx._dividir_documento("A — B") == ("A", "B", None)
    assert remotion_tsx._dividir_documento("A / B / C") == ("A", "B", "C")
    assert remotion_tsx._dividir_documento("A / B") == ("DOSSIER", "A", "B")
    assert remotion_tsx._dividir_documento("  simples  ") == ("CASE FILE", "simples", None)


def test_layout_batida_contrato_do_fecho_e_das_composicoes():
    arquivos = {"a": "assets/a.png", "b": "assets/b.png", "c": "assets/c.png"}
    # Dimensoes reais: o layout do polimento mede a caixa pelo alfa/aspecto e
    # recusa apoios que nao caberiam ao lado do heroi (trio com 1:1 nao cabe).
    dimensoes = {"a": (512, 900), "b": (512, 512), "c": (500, 900)}
    base = {
        "inicio_frame": 0, "fim_frame": 30, "recorte": "a", "apoio": [],
        "escala": "hero", "entrada": "slam", "composicao": "solo_close",
    }
    fecho = remotion_tsx._layout_batida(
        base, arquivos, indice_global=2, eh_fecho=True, dimensoes=dimensoes,
    )
    assert len(fecho) == 1
    assert fecho[0]["src"] == "assets/a.png"
    assert fecho[0]["x"] == 540
    assert fecho[0]["from"] == "scale"
    assert fecho[0]["enterFrame"] == 0
    assert fecho[0]["zIndex"] == 12
    trio = remotion_tsx._layout_batida(
        {**base, "composicao": "trio", "apoio": ["b", "c"], "entrada": "drift"},
        arquivos, indice_global=1, eh_fecho=False, dimensoes=dimensoes,
    )
    assert [st["src"] for st in trio] == [
        "assets/a.png", "assets/b.png", "assets/c.png",
    ]
    assert [st["zIndex"] for st in trio] == [12, 7, 7]
    assert [st.get("from") for st in trio] == ["bottom", "left", "right"]
    assert remotion_tsx._from_para_entrada("slam", 0, "solo_close") == "scale"
    assert remotion_tsx._from_para_entrada("drift", 1, "entrada_lateral") == "right"
    assert remotion_tsx._from_para_entrada("drift", 0, "solo_close") == "bottom"


def test_carregar_plano_persistido_usa_a_validacao_reexportada(tmp_path, monkeypatch):
    (tmp_path / "plano_visual.json").write_text(
        json.dumps({"recortes": []}), encoding="utf-8",
    )

    def proibido(*args, **kwargs):
        raise AssertionError("nao pode chamar o M4 com plano invalido")

    monkeypatch.setattr(remotion_m4, "gerar_plano_visual", proibido)
    with pytest.raises(RuntimeError, match="plano visual invalido"):
        remotion_m4._carregar_ou_gerar_plano(tmp_path, {}, [], 360, "fixture")
