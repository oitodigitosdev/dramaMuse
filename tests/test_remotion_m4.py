"""Testes offline do renderer Remotion + MiniMax-M4 (sem rede, sem node, sem gasto)."""
from __future__ import annotations

from pathlib import Path
import fnmatch
import hashlib
import io
import json
import shlex
import shutil
import subprocess
import sys
import zipfile
from types import SimpleNamespace

import pytest
import requests
from PIL import Image

import base64

from dramamuse import remotion_m4
from dramamuse import remotion_executor as rex
from dramamuse.pipeline import escolher_render_short
from dramamuse.contrato import EN_FOLCLORE
from dramamuse import artifacts, custo, minimax, recuperacao, verificar


def _run_fake(*args, **kwargs):
    return SimpleNamespace(returncode=0, stdout="", stderr="")


def _sem_invocador_remoto(cmd):
    return [*cmd[:-1], shlex.split(cmd[-1])[-1]]


def _batida(
    inicio: int,
    fim: int,
    recorte: str,
    escala: str = "hero",
    entrada: str = "slam",
    documento: str | None = None,
    carimbo: str | None = None,
    apoio: list[str] | None = None,
) -> dict:
    return {
        "inicio_frame": inicio,
        "fim_frame": fim,
        "recorte": recorte,
        "apoio": apoio or [],
        "escala": escala,
        "entrada": entrada,
        "documento": documento,
        "carimbo": carimbo,
        "sfx": [{"arquivo": "boom", "frame": inicio + 1}],
    }


def _plano_valido(total_frames: int = 360) -> dict:
    dono = {
        0: "narrador", 1: "narrador", 2: "ameaca_ent", 3: "ameaca_ent", 4: "ameaca_ent",
    }
    recortes = [
        {
            "id": f"sujeito_{i}",
            "prompt_sujeito": f"isolated subject {i}",
            "prompt_suave": f"gentle subject {i}",
            "ameaca": i >= 2,
            "pose": {2: "espreitando", 3: "revelacao", 4: "close_rosto"}.get(i),
            "aspect": "1:1",
            "entidade": dono[i],
            "fase": "base",
            "objetos": [],
        }
        for i in range(5)
    ]
    atos = _atos_validos(total_frames)
    batidas = [b for ato in atos for b in ato["batidas"]]

    def _iv(i):
        b = batidas[i]
        return {"inicio_frame": b["inicio_frame"], "fim_frame": b["fim_frame"]}

    contato = batidas[1]["inicio_frame"] + 1  # sfx padrao da fixture: boom@inicio+1
    return {
        "ameaca_descricao": (
            "tall gaunt night witch with wild black hair and a tattered crimson sari"
        ),
        "recortes": recortes,
        "fundos": [
            {"id": "rua", "prompt_ambiente": "quiet street at dusk"},
            {"id": "quarto", "prompt_ambiente": "dark bedroom"},
        ],
        "atos": atos,
        "direcao": {
            "entidades": [
                {
                    "id": "narrador", "papel": "narrador",
                    "ficha": "young adult man, short black hair, calm gaze, scar on chin",
                    "roupa": "dark shirt and trousers",
                    "acessorios_fixos": ["lanterna"],
                    "acessorios_proibidos": ["chapeu"],
                    "fases": [{
                        "nome": "base", "inicio_frame": 0, "fim_frame": total_frames,
                        "recortes": ["sujeito_0", "sujeito_1"],
                        "objetos_permitidos": [],
                        "objetos_proibidos": ["chapeu"],
                    }],
                },
                {
                    "id": "ameaca_ent", "papel": "ameaca",
                    "ficha": "tall gaunt night witch with wild black hair and hollow eyes",
                    "roupa": "tattered crimson sari",
                    "acessorios_fixos": [],
                    "acessorios_proibidos": ["chapeu"],
                    "fases": [{
                        "nome": "base", "inicio_frame": 0, "fim_frame": total_frames,
                        "recortes": ["sujeito_2", "sujeito_3", "sujeito_4"],
                        "objetos_permitidos": [],
                        "objetos_proibidos": [],
                    }],
                },
            ],
            "cenarios": [
                {"id": "rua", "descricao": "rua ao entardecer",
                 "elementos_fixos": ["rua", "casas"],
                 "elementos_proibidos": ["cama"]},
                {"id": "quarto", "descricao": "quarto escuro",
                 "elementos_fixos": ["quarto", "cama"],
                 "elementos_proibidos": ["rua"]},
            ],
            "ancoras": [{
                "id": "a1", "entidade": "ameaca_ent", "recorte": "sujeito_4",
                "trecho": "hello", **_iv(0),
            }],
            "gancho": {
                "id_pista": "pista1", "entidade": "ameaca_ent",
                "descricao": "sinal visivel na primeira batida",
                "recorte": "sujeito_4", "visibilidade": "detalhe",
                **_iv(0),
                "retorno": {**_iv(len(batidas) - 1),
                            "descricao": "a pista volta no fecho"},
            },
            "acoes_decisivas": [{
                "id": "acao1", "verbo": "agir", "entidade": "narrador",
                "pose_status": "adequada",
                "preparo": _iv(0), "contato": {"frame": contato},
                "resultado": _iv(2),
                "sfx": {"arquivo": "boom", "frame": contato},
            }],
        },
    }


def _atos_validos(total_frames: int = 360) -> list[dict]:
    largura = total_frames // 4
    marcos = [i * largura for i in range(4)] + [total_frames]
    paletas = ["noir", "paper", "crimson", "noir"]
    composicoes = [
        # ato 1
        ("sujeito_4", "hero", [], "solo_close", "slam", None, None),
        ("sujeito_0", "apoio", [], "entrada_lateral", "slide", None, None),
        # ato 2
        ("sujeito_1", "hero", ["sujeito_0"], "objeto_frente", "slide",
         "NALE BA", None),
        ("sujeito_2", "apoio", ["sujeito_3"], "lado_a_lado", "drift", None, None),
        # ato 3
        ("sujeito_3", "hero", [], "solo_close", "drift", None, "the rule"),
        ("sujeito_4", "apoio", ["sujeito_0", "sujeito_1"], "trio", "zoom", None, None),
        # ato 4
        ("sujeito_1", "hero", ["sujeito_0"], "lado_a_lado", "zoom", None, None),
        ("sujeito_4", "hero", [], "solo_close", "slam", None, None),
    ]
    graficos = {1: {"tipo": "relogio", "rotulos": ["midnight"], "valor": "00:00"}}
    atos = []
    indice_global = 0
    for i in range(4):
        inicio, fim = marcos[i], marcos[i + 1]
        batidas = []
        for j in range(2):
            recorte, escala, apoio, composicao, entrada, carimbo, documento = (
                composicoes[indice_global]
            )
            b_inicio = inicio if j == 0 else inicio + (fim - inicio) // 2
            b_fim = fim if j == 1 else b_inicio + (fim - inicio) // 2
            batida = _batida(
                b_inicio, b_fim, recorte, escala, entrada=entrada,
                documento=documento, carimbo=carimbo, apoio=apoio,
            )
            batida["composicao"] = composicao
            if indice_global in graficos:
                batida["grafico"] = graficos[indice_global]
            batidas.append(batida)
            indice_global += 1
        atos.append({
            "inicio_frame": inicio,
            "fim_frame": fim,
            "paleta": paletas[i],
            "fundo_id": ("rua", None, "quarto", None)[i],
            "titulo": f"TITULO {i + 1}",
            "batidas": batidas,
        })
    return atos


def _imagem_sujeito(destino: Path, tamanho: int = 96) -> None:
    img = Image.new("RGB", (tamanho, tamanho), (255, 255, 255))
    for x in range(tamanho // 4, 3 * tamanho // 4):
        for y in range(tamanho // 4, 3 * tamanho // 4):
            img.putpixel((x, y), (30, 18, 12))
    img.save(destino)


# --- renderer_ativo ---------------------------------------------------------

def test_renderer_padrao_remotion(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)
    assert remotion_m4.renderer_ativo() == "remotion_m4"


def test_renderer_ffmpeg_respeitado(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_RENDERER", "ffmpeg")
    assert remotion_m4.renderer_ativo() == "ffmpeg"


def test_renderer_valor_invalido_cai_no_padrao(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_RENDERER", "m4-magico")
    assert remotion_m4.renderer_ativo() == "remotion_m4"


# --- legendas e TSX ---------------------------------------------------------

def test_converter_srt_para_cues(tmp_path):
    srt = tmp_path / "legendas.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nhello dark world\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\nsecond line\n",
        encoding="utf-8",
    )
    cues = remotion_m4.converter_srt_para_cues(str(srt), duracao_s=1.8, fps=30)
    assert [c["text"] for c in cues] == ["hello dark world"]
    assert cues[0]["startFrame"] == 0
    assert cues[0]["endFrame"] == 45
    assert cues[0]["endSec"] == 1.5


def _srt(tmp_path: Path, blocos: list[tuple[float, float, str]]) -> str:
    def _ts(segundos: float) -> str:
        total_ms = int(round(segundos * 1000))
        h, resto = divmod(total_ms, 3_600_000)
        m, resto = divmod(resto, 60_000)
        s, ms = divmod(resto, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    linhas = [
        f"{indice}\n{_ts(inicio)} --> {_ts(fim)}\n{texto}\n"
        for indice, (inicio, fim, texto) in enumerate(blocos, 1)
    ]
    caminho = tmp_path / "legendas.srt"
    caminho.write_text("\n".join(linhas), encoding="utf-8")
    return str(caminho)


def test_converter_srt_reagrupa_frases_partidas_e_termina_em_pontuacao(tmp_path):
    # Usa intervalos de 10 ms entre cues contiguas, como subs.py gera no SRT real.
    srt = _srt(tmp_path, [
        (0.0, 1.2, "A village on stilts between the"),
        (1.2, 2.4, "rice fields."),
        (2.41, 3.6, "You're visiting your Lola for"),
        (3.61, 4.8, "the fiesta."),
        (4.81, 6.0, "Only her lower half stands in"),
        (6.01, 7.2, "the corner."),
    ])
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    assert [c["text"] for c in cues] == [
        "A village on stilts between the rice fields.",
        "You're visiting your Lola for the fiesta.",
        "Only her lower half stands in the corner.",
    ]
    assert all(c["text"].rstrip().endswith((".", "!", "?", ",", ";", ":", "—")) for c in cues)
    # ordem, sem sobreposicao e tempos totais preservados
    assert cues[0]["startFrame"] == 0
    assert cues[-1]["endFrame"] == int(round(7.2 * 30))
    for anterior, seguinte in zip(cues, cues[1:], strict=False):
        assert anterior["endFrame"] <= seguinte["startFrame"]


def test_converter_srt_cue_curta_com_pontuacao_nao_inverte_frames(tmp_path):
    texto = "One, two, three, four, five, six, seven, eight, nine, ten."
    srt = _srt(tmp_path, [(1.0, 1.05, texto)])  # ~1-2 frames para varias partes
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    assert cues
    for cue in cues:
        assert cue["startFrame"] < cue["endFrame"]


def test_converter_srt_divide_cue_longa_na_virgula_com_tempo_proporcional(tmp_path):
    texto = (
        "She never opened the door, not even when it knocked, "
        "and the knocking never stopped."
    )
    srt = _srt(tmp_path, [(0.0, 4.0, texto)])
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    assert len(cues) == 3
    assert cues[0]["text"].endswith(",")
    assert all(c["text"].rstrip().endswith((".", "!", "?", ",", ";", ":", "—")) for c in cues)
    assert cues[0]["startFrame"] == 0
    assert cues[-1]["endFrame"] == 120
    for anterior, seguinte in zip(cues, cues[1:], strict=False):
        assert anterior["endFrame"] == seguinte["startFrame"]
    # tempo proporcional aos caracteres (mais texto -> mais tempo)
    tempos = [c["endFrame"] - c["startFrame"] for c in cues]
    tamanhos = [len(c["text"]) for c in cues]
    total_caracteres = sum(tamanhos)
    for tempo, tamanho in zip(tempos, tamanhos, strict=True):
        assert abs(tempo - 120 * tamanho / total_caracteres) <= 2


def test_extrair_tsx_com_think_e_cerca():
    bruto = "<think>raciocinio</think>\n```tsx\nexport const Episode = () => null;\n```"
    assert remotion_m4._extrair_tsx(bruto) == "export const Episode = () => null;\n"


def test_extrair_tsx_sem_cerca():
    bruto = "export const Episode = () => null;"
    assert remotion_m4._extrair_tsx(bruto) == "export const Episode = () => null;\n"


def test_extrair_tsx_opcional_nao_inventa_codigo():
    assert remotion_m4._extrair_tsx_opcional("OK, looks clean.") is None
    assert remotion_m4._extrair_tsx_opcional("```tsx\nconst x = 1;\n```") is None


def test_extrair_tsx_com_think_sem_fechamento():
    codigo = "import React from 'react';\nexport const Episode = () => null;"
    assert remotion_m4._extrair_tsx("<think>raciocinio cortado") == "\n"
    assert remotion_m4._extrair_tsx(f"<think>raciocinio\n{codigo}") == codigo + "\n"
    assert remotion_m4._extrair_tsx(f"<think>raciocinio\n```tsx\n{codigo}\n```") == codigo + "\n"


def test_extrair_tsx_prefere_ultimo_bloco_com_episode():
    bruto = (
        "```tsx\nexport const Episode = Rascunho;\n```\n"
        "```typescript\nexport const Episode = Final;\n```\n"
        "```ts\nconst outro = 1;\n```"
    )
    assert remotion_m4._extrair_tsx(bruto) == "export const Episode = Final;\n"


def test_chamar_m4_api_registra_finish_reason(monkeypatch):
    def responder(*args, **kwargs):
        assert kwargs["json"]["reasoning_effort"] == "low"
        assert kwargs["timeout"] == 300
        return SimpleNamespace(json=lambda: {
            "choices": [{"message": {"content": "<think>cortado"}, "finish_reason": "length"}],
        })

    monkeypatch.setattr(remotion_m4, "executar_http", responder)
    monkeypatch.setattr(remotion_m4, "verificar_http", lambda resposta: None)
    bruto, uso = remotion_m4._chamar_m4_api([], "fixture")
    assert bruto == "<think>cortado"
    assert uso["finish_reason"] == "length"


def test_chamar_m4_api_usa_timeout_padrao_300():
    import inspect

    assinatura = inspect.signature(remotion_m4._chamar_m4_api)
    assert assinatura.parameters["timeout"].default == 300


# --- plano visual e recortes do piloto --------------------------------------

def test_recortar_sticker_remove_fundo_branco_e_desenha_contorno(tmp_path):
    origem = tmp_path / "bruto.png"
    destino = tmp_path / "sticker.png"
    _imagem_sujeito(origem)

    assert remotion_m4.borda_clara(origem) is True
    remotion_m4.recortar_sticker(origem, destino, borda_px=16)

    with Image.open(destino) as im:
        assert im.mode == "RGBA"
        cores = {cor for _, cor in (im.convert("RGBA").getcolors(maxcolors=1 << 20) or [])}
    assert (0, 0, 0, 0) in cores, "borda deveria ficar transparente"
    assert (246, 242, 233, 255) in cores, "contorno off-white ausente"


def test_recorte_sem_fundo_branco_regenera_uma_vez_e_e_descartado(tmp_path, monkeypatch):
    plano = _plano_valido()
    mau = plano["recortes"][0]["id"]
    plano["atos"][1]["batidas"][1]["apoio"] = [mau]
    chamadas: list[Path] = []

    def fake_gerar(prompt, destino, aspect):
        chamadas.append(Path(destino))
        if destino.name == f"recorte-{mau}.png":
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
        else:
            _imagem_sujeito(destino, 64)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    origem = tmp_path / "episodio"
    origem.mkdir()
    public = tmp_path / "public"

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        origem, plano, public, capa=None,
    )

    assert sum(1 for c in chamadas if c.name == f"recorte-{mau}.png") == 2
    assert n_imagens == 8  # 4 recortes bons + 2 tentativas do ruim + 2 fundos
    ids = {item["id"] for item in manifest}
    assert mau not in ids
    assert f"recorte-{mau}.png" not in {p.name for p in origem.iterdir()}
    assert not (public / "assets" / f"{mau}.png").exists(), "cena cheia virou card"
    assert mau not in {r["id"] for r in plano["recortes"]}
    validos = {r["id"] for r in plano["recortes"]}
    batidas = [b for ato in plano["atos"] for b in ato["batidas"]]
    assert all(b["recorte"] in validos for b in batidas), "batida ficou sem recorte valido"
    assert all(b["recorte"] != mau for b in batidas)
    assert all(mau not in b.get("apoio", []) for b in batidas), "apoio manteve recorte descartado"
    # o plano persistido (4 validos) continua legivel na retomada
    salvo = json.loads((origem / "plano_visual.json").read_text(encoding="utf-8"))
    remotion_m4._validar_plano(salvo, 360, minimo=4)


def test_menos_de_quatro_recortes_validos_falha(tmp_path, monkeypatch):
    plano = _plano_valido()
    ameaca = plano["recortes"][-1]["id"]

    def fake_gerar(prompt, destino, aspect):
        if Path(destino).name == f"recorte-{ameaca}.png":
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    with pytest.raises(RuntimeError, match="ao menos 4"):
        remotion_m4.preparar_assets_plano_visual(
            tmp_path / "episodio", plano, tmp_path / "public", capa=None)


@pytest.mark.parametrize("mutacao", ["recorte_inexistente", "buraco_frames", "paleta"])
def test_plano_invalido_levanta_runtime_error(mutacao):
    plano = _plano_valido()
    if mutacao == "recorte_inexistente":
        plano["atos"][1]["batidas"][0]["recorte"] = "fantasma"
    elif mutacao == "buraco_frames":
        plano["atos"][2]["inicio_frame"] += 10
    else:
        plano["atos"][0]["paleta"] = "pastel"
    with pytest.raises(RuntimeError):
        remotion_m4._validar_plano(plano, 360)


def test_plano_recusa_id_de_fundo_igual_a_recorte():
    plano = _plano_valido()
    plano["fundos"][0]["id"] = plano["recortes"][0]["id"]
    with pytest.raises(RuntimeError, match="colide com recorte"):
        remotion_m4._validar_plano(plano, 360)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("fundo_id", ["lista"]),
        ("fundo_id", {"d": 1}),
        ("fundo_id", 123),
        ("batida_recorte", ["lista"]),
        ("batida_recorte", {"d": 1}),
        ("batida_recorte", 123),
    ],
)
def test_plano_recusa_fundo_id_ou_recorte_nao_string(campo, valor):
    plano = _plano_valido()
    if campo == "batida_recorte":
        plano["atos"][0]["batidas"][0]["recorte"] = valor
    else:
        plano["atos"][0][campo] = valor
    with pytest.raises(RuntimeError):
        remotion_m4._validar_plano(plano, 360)


@pytest.mark.parametrize("n_imagens", [0, 7])
def test_gravar_render_persiste_n_imagens_minimax_no_manifesto(tmp_path, n_imagens):
    from dramamuse import pipeline

    mp4 = tmp_path / "short.mp4"
    mp4.write_bytes(b"mp4-fixture")
    pipeline._gravar_render(
        str(tmp_path),
        {"mp4": "short.mp4", "renderer": "remotion_m4", "n_imagens_minimax": n_imagens},
        {"perfil": EN_FOLCLORE.nome},
        trilha=None,
    )
    manifesto = json.loads((tmp_path / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["n_imagens_minimax"] == n_imagens


def test_gravar_render_leva_toda_chave_do_renderer_ao_manifesto(tmp_path):
    from dramamuse import pipeline

    (tmp_path / "short.mp4").write_bytes(b"mp4-fixture")
    pipeline._gravar_render(
        str(tmp_path),
        {
            "mp4": "short.mp4",
            "renderer": "remotion_m4",
            "campo_novo": 1,
            "opcional_nulo": None,
        },
        {"perfil": EN_FOLCLORE.nome},
        trilha=None,
    )
    manifesto = json.loads((tmp_path / "manifesto.json").read_text(encoding="utf-8"))
    # o dict do renderer e a fonte unica: chave nova nao precisa de tupla paralela
    assert manifesto["campo_novo"] == 1
    assert manifesto["renderer"] == "remotion_m4"
    assert manifesto["perfil"] == EN_FOLCLORE.nome
    assert "mp4" not in manifesto
    assert "opcional_nulo" not in manifesto


def test_gravar_render_usa_ffmpeg_quando_renderer_falta(tmp_path):
    from dramamuse import pipeline

    (tmp_path / "short.mp4").write_bytes(b"mp4-fixture")
    pipeline._gravar_render(
        str(tmp_path),
        {"mp4": "short.mp4", "tomadas": None},
        {"perfil": EN_FOLCLORE.nome},
        trilha=None,
    )
    manifesto = json.loads((tmp_path / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["renderer"] == "ffmpeg"
    assert "tomadas" not in manifesto


def test_reexecucao_usa_plano_e_recortes_da_pasta_sem_chamar_api(tmp_path, monkeypatch):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    plano = _plano_valido()
    (pasta / "plano_visual.json").write_text(json.dumps(plano), encoding="utf-8")
    for item in plano["recortes"]:
        _imagem_sujeito(pasta / f"recorte-{item['id']}.png")
    for item in plano["fundos"]:
        Image.new("RGB", (72, 128), (12, 10, 8)).save(pasta / f"fundo-{item['id']}.png")

    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("plano ja existia: nao podia chamar o M4"))
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: pytest.fail("asset ja existia: nao podia chamar a API"))

    carregado, uso = remotion_m4._carregar_ou_gerar_plano(
        pasta, {"titulo": "x", "cenas": []}, [], 360, "chave")
    assert uso is None
    assert carregado["recortes"][0]["id"] == "sujeito_0"

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, carregado, tmp_path / "public", capa=None)
    assert n_imagens == 0
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


def test_plano_visual_pede_orcamento_ampliado_e_prompt_contido(tmp_path, monkeypatch):
    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["mensagens"] = mensagens
        capturado["kwargs"] = kwargs
        return json.dumps(_plano_valido()), {"finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    plano, _ = remotion_m4.gerar_plano_visual(
        {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
    )
    assert plano["recortes"][0]["id"] == "sujeito_0"
    assert capturado["kwargs"]["max_tokens"] == 32000
    assert capturado["kwargs"]["timeout"] == 600
    system = capturado["mensagens"][0]["content"]
    assert "prompt_suave" in system
    assert "ameaca" in system
    assert "young adult" in system
    assert "NO art style" in system


@pytest.mark.parametrize("bruto", ["<think>cortado", '{"recortes": []}'])
def test_plano_invalido_grava_raw_com_finish_reason(tmp_path, monkeypatch, bruto):
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: (bruto, {"finish_reason": "length"}),
    )
    with pytest.raises(RuntimeError, match="finish_reason=length"):
        remotion_m4.gerar_plano_visual(
            {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
        )
    raw = tmp_path / "remotion_m4_raw-plano_visual-1.txt"
    assert raw.read_text(encoding="utf-8") == bruto


def test_plano_invalido_corrigido_na_segunda_chamada(tmp_path, monkeypatch):
    respostas = iter([
        ('{"recortes": []}', {"finish_reason": "stop",
                              "estimated_cost_usd": 0.08}),
        (json.dumps(_plano_valido()), {"finish_reason": "stop",
                                       "estimated_cost_usd": 0.08}),
    ])
    chamadas: list[list] = []

    def fake_m4(mensagens, key, **kwargs):
        chamadas.append(mensagens)
        return next(respostas)

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    plano, usos = remotion_m4.gerar_plano_visual(
        {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
    )
    assert plano["recortes"][0]["id"] == "sujeito_0"
    assert len(chamadas) == 2
    assert chamadas[1][-2] == {
        "role": "assistant", "content": '{"recortes": []}',
    }
    assert "recortes fora de 5..9" in chamadas[1][-1]["content"]
    assert (tmp_path / "remotion_m4_raw-plano_visual-1.txt").read_text(
        encoding="utf-8") == '{"recortes": []}'
    assert (tmp_path / "remotion_m4_raw-plano_visual-2.txt").read_text(
        encoding="utf-8") == json.dumps(_plano_valido())
    assert [u["etapa"] for u in usos] == ["plano_visual", "plano_visual_correcao"]


def test_plano_invalido_nas_duas_chamadas_levanta_erro_final(tmp_path, monkeypatch):
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: ('{"recortes": []}', {"finish_reason": "length"}),
    )
    with pytest.raises(RuntimeError, match="finish_reason=length"):
        remotion_m4.gerar_plano_visual(
            {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
        )
    assert (tmp_path / "remotion_m4_raw-plano_visual-1.txt").read_text(
        encoding="utf-8") == '{"recortes": []}'
    assert (tmp_path / "remotion_m4_raw-plano_visual-2.txt").read_text(
        encoding="utf-8") == '{"recortes": []}'


def test_plano_valido_de_primeira_nao_chama_correcao(tmp_path, monkeypatch):
    chamadas: list[list] = []

    def fake_m4(mensagens, key, **kwargs):
        chamadas.append(mensagens)
        return json.dumps(_plano_valido()), {
            "finish_reason": "stop", "estimated_cost_usd": 0.08,
        }

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    _, usos = remotion_m4.gerar_plano_visual(
        {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
    )
    assert len(chamadas) == 1
    assert [u["etapa"] for u in usos] == ["plano_visual"]
    assert not (tmp_path / "remotion_m4_raw-plano_visual-1.txt").exists()
    assert not (tmp_path / "remotion_m4_raw-plano_visual-2.txt").exists()


@pytest.mark.parametrize("mutacao", ["sem_suave"])
def test_plano_exige_prompt_suave(mutacao):
    plano = _plano_valido()
    if mutacao == "sem_suave":
        plano["recortes"][0]["prompt_suave"] = ""
    with pytest.raises(RuntimeError):
        remotion_m4._validar_plano(plano, 360)


@pytest.mark.parametrize("mutacao", ["zero_ameaca", "duas_ameacas"])
def test_plano_estrutural_aceita_qualquer_numero_de_ameacas(mutacao):
    plano = _plano_valido()
    if mutacao == "zero_ameaca":
        for item in plano["recortes"]:
            item["ameaca"] = False
            item.pop("pose", None)
    else:
        plano["recortes"][0]["ameaca"] = True
        plano["recortes"][0]["pose"] = "ataque"
    # a estrutura nao conta poses; isso e regra de historia
    remotion_m4._validar_plano(plano, 360)


def test_releitura_do_plano_persistido_aplica_as_regras_novas(tmp_path):
    plano = _plano_valido()
    del plano["recortes"][0]["prompt_suave"]
    (tmp_path / "plano_visual.json").write_text(json.dumps(plano), encoding="utf-8")
    with pytest.raises(RuntimeError, match="prompt_suave"):
        remotion_m4._carregar_ou_gerar_plano(
            tmp_path, {"titulo": "x", "cenas": []}, [], 360, "chave",
        )


def test_recorte_barrado_nas_duas_tentativas_e_descartado(tmp_path, monkeypatch):
    plano = _plano_valido()
    barrado = plano["recortes"][0]["id"]
    chamadas: list[str] = []

    def fake_gerar(prompt, destino, aspect):
        chamadas.append(prompt)
        if destino.name == f"recorte-{barrado}.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    assert sum(1 for p in chamadas if "subject 0" in p) == 2
    assert barrado not in {item["id"] for item in manifest}
    assert n_imagens == 8  # 4 recortes bons + 2 do barrado + 2 fundos
    assert not (pasta / f"recorte-{barrado}.png").exists()
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    remotion_m4._validar_plano(salvo, 360, minimo=4)


def test_ameaca_barrada_no_principal_segue_com_o_prompt_suave(tmp_path, monkeypatch):
    plano = _plano_valido()
    ameaca = plano["recortes"][-1]["id"]
    usados: list[str] = []

    def fake_gerar(prompt, destino, aspect):
        usados.append(prompt)
        if destino.name == f"recorte-{ameaca}.png":
            if "gentle subject 4" in prompt:
                _imagem_sujeito(destino, 64)
            else:
                raise RuntimeError("filtro do image-01")
        elif destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        tmp_path / "episodio", plano, tmp_path / "public", capa=None,
    )
    assert ameaca in {item["id"] for item in manifest}
    assert any("gentle subject 4" in p for p in usados)
    assert n_imagens == 8  # 4 recortes bons + 2 chamadas da ameaca + 2 fundos


def test_descarte_da_revelacao_derruba_o_render(tmp_path, monkeypatch):
    plano = _plano_valido()
    revelacao = next(
        item["id"] for item in plano["recortes"] if item.get("pose") == "revelacao"
    )

    def fake_gerar(prompt, destino, aspect):
        if destino.name == f"recorte-{revelacao}.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    with pytest.raises(RuntimeError, match="revelacao"):
        remotion_m4.preparar_assets_plano_visual(
            tmp_path / "episodio", plano, tmp_path / "public", capa=None,
        )


def test_descarte_que_deixa_menos_de_duas_poses_derruba_o_render(tmp_path, monkeypatch):
    plano = _plano_valido()
    poses = [
        item["id"] for item in plano["recortes"] if item.get("ameaca") is True
    ]
    # deixa so uma pose valida (e ela nao e a revelacao)
    quebradas = {aid for aid in poses if aid != poses[0]}
    if next(
        item["id"] for item in plano["recortes"] if item.get("pose") == "revelacao"
    ) not in quebradas:
        quebradas = {aid for aid in poses[1:]}

    def fake_gerar(prompt, destino, aspect):
        aid = destino.name.removeprefix("recorte-").removesuffix(".png")
        if destino.name.startswith("recorte-") and aid in quebradas:
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    with pytest.raises(RuntimeError):
        remotion_m4.preparar_assets_plano_visual(
            tmp_path / "episodio", plano, tmp_path / "public", capa=None,
        )


def test_fundo_barrado_duas_vezes_some_do_manifest_e_zera_fundo_id(tmp_path, monkeypatch):
    plano = _plano_valido()

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "fundo-rua.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    ids = {item["id"] for item in manifest}
    assert "rua" not in ids and "quarto" in ids
    assert all(ato["fundo_id"] != "rua" for ato in plano["atos"])
    assert plano["atos"][0]["fundo_id"] is None
    assert not (pasta / "fundo-rua.png").exists()
    assert n_imagens == 8  # 5 recortes + 2 chamadas do fundo barrado + 1 do fundo bom
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    remotion_m4._validar_plano(salvo, 360, minimo=4)


def test_retomada_depois_de_fundo_barrado_nao_chama_api_e_mantem_manifest(tmp_path, monkeypatch):
    plano = _plano_valido()

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "fundo-rua.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(pasta, plano, tmp_path / "public1", capa=None)

    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("plano ja persistido: nao podia chamar M4"),
    )
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: pytest.fail("fundo barrado nao e usado: nao podia chamar MiniMax"),
    )
    carregado, uso = remotion_m4._carregar_ou_gerar_plano(
        pasta, {"titulo": "x", "cenas": []}, [], 360, "chave",
    )
    assert uso is None
    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, carregado, tmp_path / "public2", capa=None,
    )
    ids = {item["id"] for item in manifest}
    assert n_imagens == 0
    assert "rua" not in ids
    assert "quarto" in ids


def test_recorte_borda_escura_e_filtro_na_segunda_respeita_teto_de_tres_chamadas(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    alvo = plano["recortes"][0]["id"]
    prompts_alvo: list[str] = []

    def fake_gerar(prompt, destino, aspect):
        if destino.name == f"recorte-{alvo}.png":
            prompts_alvo.append(prompt)
            if len(prompts_alvo) == 1:
                Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
            elif len(prompts_alvo) == 2:
                raise RuntimeError("filtro do image-01")
            else:
                Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
            return
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    assert len(prompts_alvo) == 3
    assert "gentle subject 0" in prompts_alvo[2]
    assert alvo not in {item["id"] for item in manifest}
    assert n_imagens == 9  # 4 recortes bons + 3 tentativas do alvo + 2 fundos
    assert not (pasta / f"recorte-{alvo}.png").exists()


def test_prompt_do_diretor_tem_direcao_por_ato_e_largura_legivel():
    plano = _plano_valido()
    plano["atos"][0]["batidas"][0]["apoio"] = ["sujeito_0"]
    remotion_m4._validar_plano(plano, 360)
    captions = [{"text": "A monster escaped.", "startFrame": 10, "endFrame": 40}]
    assets = [{"id": "sujeito_0", "kind": "cutout", "file": "assets/sujeito_0.png"}]
    sys_prompt, usr_prompt = remotion_m4._montar_prompts_m4(
        {"titulo": "Fixture", "cenas": [{"fala": "a"}]},
        captions, assets, plano, 360, "// kit", False,
    )
    assert "### Creative Direction" in usr_prompt
    assert "Act 1 (frames 0-90" in usr_prompt
    assert "A monster escaped." in usr_prompt
    assert "palette `noir`" in usr_prompt
    assert "Beat 1 (frames 0-45, hero/slam)" in usr_prompt
    assert "cutout `sujeito_4`" in usr_prompt
    assert "support cutouts `sujeito_0`" in usr_prompt
    assert "boom.mp3@1" in usr_prompt
    assert "620" in sys_prompt and "780" in sys_prompt
    assert "420 and 560" in sys_prompt
    assert "asymmetrically" in sys_prompt
    assert "ONE beat" in sys_prompt


def test_prompt_do_diretor_fixa_a_faixa_do_carimbo_e_libera_o_recorte():
    plano = _plano_valido()
    captions = [{"text": "A monster escaped.", "startFrame": 10, "endFrame": 40}]
    assets = [{"id": "sujeito_0", "kind": "cutout", "file": "assets/sujeito_0.png"}]
    sys_prompt, _ = remotion_m4._montar_prompts_m4(
        {"titulo": "Fixture", "cenas": [{"fala": "a"}]},
        captions, assets, plano, 360, "// kit", False,
    )
    assert "y=250..360" in sys_prompt
    assert "abaixoDoTitulo" in sys_prompt
    assert "y=165" not in sys_prompt
    assert "y={360}" in sys_prompt
    assert "y=330" in sys_prompt and "default y=330" in sys_prompt
    assert "title band (top ~18% of the frame, y < 350)" in sys_prompt
    assert "y < 290" not in sys_prompt
    assert "y=290..360" not in sys_prompt
    assert "NO cutout starts above" in sys_prompt
    assert "`y` >= 820" in sys_prompt
    assert "top edge always >= 400" in sys_prompt
    assert "DocumentCard` renders above every cutout" in sys_prompt


# --- batidas do plano visual -----------------------------------------------

@pytest.mark.parametrize(("duracao", "ok"), [(15, True), (120, True), (14, False), (121, False)])
def test_batida_aceita_de_15_a_120_frames(duracao, ok):
    plano = _plano_valido(480)  # atos de 120 frames: o ato 1 cabe uma batida inteira
    ato = plano["atos"][0]
    ato["batidas"] = [_batida(0, duracao, "sujeito_4")]
    if duracao < 120:
        ato["batidas"].append(_batida(duracao, 120, "sujeito_0", "apoio",
                                      entrada="drift", apoio=["sujeito_2"]))
    if ok:
        remotion_m4._validar_plano(plano, 480)
    else:
        with pytest.raises(RuntimeError, match="fora de 15..120"):
            remotion_m4._validar_plano(plano, 480)


@pytest.mark.parametrize(
    "apoio",
    [
        pytest.param(["fantasma"], id="inexistente"),
        pytest.param(["sujeito_2", "sujeito_2"], id="duplicado"),
        pytest.param(["sujeito_4"], id="igual_ao_principal"),
        pytest.param(["sujeito_1", "sujeito_2", "sujeito_3"], id="tres_itens"),
        pytest.param(False, id="booleano_falso"),
        pytest.param(0, id="inteiro_zero"),
        pytest.param("", id="string_vazia"),
        pytest.param({}, id="dict_vazio"),
    ],
)
def test_apoio_invalido_falha(apoio):
    plano = _plano_valido()
    plano["atos"][0]["batidas"][0]["apoio"] = apoio  # principal: sujeito_4
    with pytest.raises(RuntimeError):
        remotion_m4._validar_plano(plano, 360)


@pytest.mark.parametrize("sfx", [False, 0, "", {}])
def test_sfx_falsy_nao_lista_falha(sfx):
    plano = _plano_valido()
    plano["atos"][0]["batidas"][0]["sfx"] = sfx
    with pytest.raises(RuntimeError, match="sfx"):
        remotion_m4._validar_plano(plano, 360)


def test_descarte_remove_substituto_do_apoio_da_mesma_batida(tmp_path, monkeypatch):
    plano = _plano_valido()
    mau = plano["recortes"][0]["id"]  # sujeito_0 (apoio em varias batidas)
    ids_ameaca = {
        item["id"] for item in plano["recortes"] if item.get("ameaca") is True
    }
    plano["atos"][0]["batidas"][1]["apoio"] = ["sujeito_4", "sujeito_2"]

    def fake_gerar(prompt, destino, aspect):
        if destino.name == f"recorte-{mau}.png":
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
        elif destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(pasta, plano, tmp_path / "public", capa=None)

    batida = plano["atos"][0]["batidas"][1]
    assert batida["recorte"] in ids_ameaca, "pose descartada vira outra pose da ameaca"
    assert batida["recorte"] != mau
    assert batida["recorte"] not in (batida.get("apoio") or []), "substituto ficou no apoio"
    assert len(batida.get("apoio") or []) == 1
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    remotion_m4._validar_plano(salvo, 360, minimo=4)


def test_pose_da_ameaca_descartada_e_trocada_por_outra_pose(tmp_path, monkeypatch):
    plano = _plano_valido()
    pose_drop = "sujeito_2"  # espreitando, usada como principal no ato 2
    plano["atos"][1]["batidas"][1]["recorte"] = pose_drop

    def fake_gerar(prompt, destino, aspect):
        if destino.name == f"recorte-{pose_drop}.png":
            Image.new("RGB", (64, 64), (20, 10, 8)).save(destino)
        elif destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(pasta, plano, tmp_path / "public", capa=None)

    restantes = {
        item["id"] for item in plano["recortes"] if item.get("ameaca") is True
    }
    assert pose_drop not in restantes
    batida = plano["atos"][1]["batidas"][1]
    assert batida["recorte"] in restantes, "batida manteve a pose descartada"
    assert batida["recorte"] != pose_drop


def _exemplo_piloto() -> dict:
    caminho = Path(__file__).resolve().parents[1] / "src/dramamuse/remotion_kit/exemplo_piloto.json"
    return json.loads(caminho.read_text(encoding="utf-8"))


def test_exemplo_do_piloto_passa_no_validador():
    exemplo = _exemplo_piloto()
    assert exemplo["total_frames"] == 1269
    assert exemplo["notas_de_conversao"], "conversoes do piloto precisam ficar documentadas"
    remotion_m4._validar_plano(exemplo["plano"], 1269)
    batidas = [b for ato in exemplo["plano"]["atos"] for b in ato["batidas"]]
    assert batidas and all(b.get("composicao") for b in batidas)


def test_plano_valido_passa_nas_regras_de_historia():
    remotion_m4._validar_plano(_plano_valido(), 360)
    remotion_m4._validar_exigencias_de_historia(_plano_valido())


@pytest.mark.parametrize(
    "mutacao",
    ["menos_de_tres", "mais_de_cinco", "pose_repetida",
     "sem_revelacao", "sem_close_rosto", "sem_descricao"],
)
def test_historia_exige_poses_da_ameaca(mutacao):
    plano = _plano_valido()
    ameacas = [r for r in plano["recortes"] if r.get("ameaca") is True]
    if mutacao == "menos_de_tres":
        for item in ameacas[2:]:
            item["ameaca"] = False
            item.pop("pose", None)
    elif mutacao == "mais_de_cinco":
        for i, pose in zip((5, 6, 7), ("ataque", "de_costas", "espreitando"), strict=True):
            plano["recortes"].append({
                "id": f"sujeito_{i}",
                "prompt_sujeito": f"isolated subject {i}",
                "prompt_suave": f"gentle subject {i}",
                "ameaca": True,
                "pose": pose,
                "aspect": "1:1",
            })
    elif mutacao == "pose_repetida":
        ameacas[1]["pose"] = ameacas[0]["pose"]
    elif mutacao == "sem_revelacao":
        next(r for r in ameacas if r["pose"] == "revelacao")["pose"] = "de_costas"
    elif mutacao == "sem_close_rosto":
        next(r for r in ameacas if r["pose"] == "close_rosto")["pose"] = "ataque"
    else:
        del plano["ameaca_descricao"]
    with pytest.raises(RuntimeError):
        remotion_m4._validar_exigencias_de_historia(plano)


@pytest.mark.parametrize("mutacao", ["recorte_nao_ameaca", "escala_apoio"])
def test_historia_exige_fecho_na_ameaca_hero(mutacao):
    plano = _plano_valido()
    fecho = plano["atos"][-1]["batidas"][-1]
    if mutacao == "recorte_nao_ameaca":
        fecho["recorte"] = "sujeito_0"
    else:
        fecho["escala"] = "apoio"
    with pytest.raises(RuntimeError):
        remotion_m4._validar_exigencias_de_historia(plano)


@pytest.mark.parametrize(
    "mutacao",
    ["repetida", "lado_a_lado_acima", "solo_close_abaixo", "apoio_incoerente"],
)
def test_historia_exige_composicao_variada(mutacao):
    plano = _plano_valido()
    batidas = [b for ato in plano["atos"] for b in ato["batidas"]]
    if mutacao == "repetida":
        batidas[1]["composicao"] = batidas[0]["composicao"]
    elif mutacao == "lado_a_lado_acima":
        for indice in (0, 2, 4):
            batidas[indice]["composicao"] = "lado_a_lado"
            batidas[indice]["apoio"] = ["sujeito_0"]
        batidas[1]["composicao"] = "solo_close"
        batidas[1]["apoio"] = []
        batidas[3]["composicao"] = "solo_close"
        batidas[3]["apoio"] = []
    elif mutacao == "solo_close_abaixo":
        for indice, batida in enumerate(batidas):
            if indice % 2 == 0:
                batida["composicao"] = "entrada_lateral"
                batida["apoio"] = []
            else:
                batida["composicao"] = "objeto_frente"
                principal = batida["recorte"]
                batida["apoio"] = [
                    aid for aid in ("sujeito_0", "sujeito_1", "sujeito_2",
                                    "sujeito_3", "sujeito_4")
                    if aid != principal
                ][:1]
    else:
        batidas[0]["composicao"] = "solo_close"
        batidas[0]["apoio"] = ["sujeito_0"]
    with pytest.raises(RuntimeError):
        remotion_m4._validar_exigencias_de_historia(plano)


@pytest.mark.parametrize("mutacao", ["zero", "mais_de_tres", "com_documento", "com_carimbo"])
def test_historia_exige_um_a_tres_graficos(mutacao):
    plano = _plano_valido()
    batidas = [b for ato in plano["atos"] for b in ato["batidas"]]
    if mutacao == "zero":
        for batida in batidas:
            batida.pop("grafico", None)
    elif mutacao == "mais_de_tres":
        for indice in (0, 2, 7):
            batidas[indice]["grafico"] = {
                "tipo": "contagem", "rotulos": ["nights"], "valor": 3,
            }
            batidas[indice]["documento"] = None
            batidas[indice]["carimbo"] = None
    elif mutacao == "com_documento":
        batidas[1]["documento"] = "the rule"
    else:
        batidas[1]["carimbo"] = "NALE BA"
    with pytest.raises(RuntimeError):
        remotion_m4._validar_exigencias_de_historia(plano)


def test_prompt_da_pose_comeca_com_ameaca_descricao(tmp_path, monkeypatch):
    plano = _plano_valido()
    descricao = plano["ameaca_descricao"]
    prompts: dict[str, str] = {}

    def fake_gerar(prompt, destino, aspect):
        prompts[destino.name] = prompt
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    remotion_m4.preparar_assets_plano_visual(
        tmp_path / "episodio", plano, tmp_path / "public", capa=None,
    )

    for item in plano["recortes"]:
        prompt = prompts[f"recorte-{item['id']}.png"]
        if item.get("ameaca") is True:
            assert prompt.startswith(f"{descricao}, ")
        else:
            assert not prompt.startswith(descricao)


def test_prompt_do_diretor_descreve_composicoes_e_grafico():
    plano = _plano_valido()
    captions = []
    assets = [{"id": "sujeito_0", "kind": "cutout", "file": "assets/sujeito_0.png"}]
    sys_prompt, usr_prompt = remotion_m4._montar_prompts_m4(
        {"titulo": "Fixture", "cenas": [{"fala": "a"}]},
        captions, assets, plano, 360, "// kit", False,
    )
    for termo in (
        "solo_close", "lado_a_lado", "entrada_lateral", "objeto_frente", "trio",
        "ExplainerGraphic", "relogio", "contagem", "linha_do_tempo", "mapa", "diagrama",
        "760", "920", "440", "540", "820", "ImpactFlash",
    ):
        assert termo in sys_prompt
    assert "composition `solo_close`" in usr_prompt
    assert "ExplainerGraphic type `relogio`" in usr_prompt


def test_prompt_do_diretor_tem_direcao_editorial_do_piloto():
    plano = _plano_valido()
    captions = []
    assets = [{"id": "sujeito_0", "kind": "cutout", "file": "assets/sujeito_0.png"}]
    sys_prompt, _ = remotion_m4._montar_prompts_m4(
        {"titulo": "Fixture", "cenas": [{"fala": "a"}]},
        captions, assets, plano, 360, "// kit", False,
    )
    for termo in (
        "PILOT-GRADE", "ActOne", "EvidenceTag", "SoundBurst",
        "dark={false}", "kicker", "SVG",
    ):
        assert termo in sys_prompt, f"faltou {termo} na direcao editorial"


def test_horror_kit_exporta_etiqueta_de_evidencia_e_sound_burst():
    caminho = (
        Path(__file__).resolve().parents[1]
        / "src/dramamuse/remotion_kit/src/components/HorrorKit.tsx"
    )
    kit = caminho.read_text(encoding="utf-8")
    assert "export const EvidenceTag" in kit
    assert "export const EVIDENCE_TAG_Z = 24;" in kit
    assert "export const SoundBurst" in kit
    assert "export const SOUND_BURST_Z = 26;" in kit
    inicio = kit.index("export const EvidenceTag")
    fim = kit.index("export const ChalkStamp")
    etiqueta = kit[inicio:fim]
    assert 'boxSizing: "border-box"' in etiqueta
    assert "posicaoDoRecorte" in etiqueta
    assert 'backgroundColor: "rgba(250,246,236,0.95)"' in etiqueta


def test_horror_kit_exporta_explainer_graphic_e_carimbo_acima():
    caminho = (
        Path(__file__).resolve().parents[1]
        / "src/dramamuse/remotion_kit/src/components/HorrorKit.tsx"
    )
    kit = caminho.read_text(encoding="utf-8")
    assert "export const ExplainerGraphic" in kit
    assert "export type ExplainerGraphicType" in kit
    assert "export const STAMP_Z = 25;" in kit
    assert "export const CUTOUT_Z_MAX = 20;" in kit
    assert "export const DOCUMENT_Z = 23;" in kit
    assert "export const STAMP_BAND_TOP = 250;" in kit
    assert "export const STAMP_BAND_BOTTOM = 360;" in kit
    assert "export const CAPTION_FADE_FRAMES = 3;" in kit
    assert "export const STAMP_MARGIN_X = 64;" in kit
    assert "export const CUTOUT_MARGIN_X = 24;" in kit
    # carimbo: caixa segura + fonte que encolhe (inclusive 1 palavra) + no maximo 2 linhas
    assert "export function faixaDoCarimbo" in kit
    assert "STAGE_WIDTH - 2 * STAMP_MARGIN_X" in kit
    assert "LARGURA_POR_CARACTERE = 0.74" in kit
    assert "Math.floor(caixa / (limpo.length * fator))" in kit
    assert "y = 330," in kit
    # Rodada 6: a caixa inteira fica em 250..360 (o texto nao desce mais ate o recorte).
    assert "STAMP_BAND_BOTTOM - alturaTexto" in kit
    assert "faixa.lines.map" in kit
    # recorte, card e grafico: posicao final dentro da area segura horizontal
    assert "export function posicaoDoRecorte" in kit
    assert "const caixa = posicaoDoRecorte(x, width);" in kit
    assert "const caixa = posicaoDoRecorte(x, resolvedWidth);" in kit
    # recorte: caixa rotacionada/zoom entra no clamp da margem
    assert "Math.abs(rotateDeg) + 1.6, CAMERA_ZOOM_MAX" in kit
    assert kit.count('boxSizing: "border-box"') >= 2
    # card acima dos recortes, abaixo do carimbo
    assert "zIndex: DOCUMENT_Z" in kit
    # legenda: fade so na entrada e no maximo 3 quadros
    assert "duracao > CAPTION_FADE_FRAMES" in kit
    assert "width = 800" in kit
    assert "Math.max(width, 320)" in kit
    assert "textoValor || rotulos[0]" in kit
    assert "zIndex: 22" in kit


def test_retomada_apos_descarte_valido_ajusta_composicao_e_nao_regera_plano(
    tmp_path, monkeypatch, capsys,
):
    plano = _plano_valido()
    pasta = tmp_path / "episodio"

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "recorte-sujeito_0.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )

    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    batidas = [b for ato in salvo["atos"] for b in ato["batidas"]]
    # batida 5 era trio com apoio [sujeito_0, sujeito_1]; encolheu para 1 apoio
    assert batidas[5]["apoio"] == ["sujeito_1"]
    assert batidas[5]["composicao"] in ("objeto_frente", "lado_a_lado")
    # batida 6 era lado_a_lado com apoio [sujeito_0]; encolheu para 0 apoios
    assert not batidas[6].get("apoio")
    assert batidas[6]["composicao"] in ("solo_close", "entrada_lateral")

    capsys.readouterr()
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("plano apos descarte valido nao deve chamar M4"),
    )
    recarregado, uso = remotion_m4._carregar_ou_gerar_plano(
        pasta, {"titulo": "x", "cenas": []}, [], 360, "chave",
    )
    assert uso is None
    assert len(recarregado["recortes"]) == 4
    assert "anterior as regras" not in capsys.readouterr().out


def test_retomada_apos_descarte_de_pose_aceita_duas_poses_com_revelacao(
    tmp_path, monkeypatch, capsys,
):
    plano = _plano_valido()
    pasta = tmp_path / "episodio"

    def fake_gerar(prompt, destino, aspect):
        # descarta close_rosto (sujeito_4), deixando espreitando + revelacao
        if destino.name == "recorte-sujeito_4.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )

    capsys.readouterr()
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("retomada com 2 poses + revelacao nao deve chamar M4"),
    )
    recarregado, uso = remotion_m4._carregar_ou_gerar_plano(
        pasta, {"titulo": "x", "cenas": []}, [], 360, "chave",
    )
    assert uso is None
    fecho = recarregado["atos"][-1]["batidas"][-1]
    assert fecho["recorte"] == "sujeito_3"
    assert fecho["escala"] == "hero"
    assert "anterior as regras" not in capsys.readouterr().out


def test_plano_novo_invalido_nao_mostra_aviso_de_plano_antigo(
    tmp_path, monkeypatch, capsys,
):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    quebrado = _plano_valido()
    # plano no formato novo, mas viola regra de historia (sem grafico)
    for ato in quebrado["atos"]:
        for b in ato["batidas"]:
            b.pop("grafico", None)
    (pasta / "plano_visual.json").write_text(json.dumps(quebrado), encoding="utf-8")

    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("plano novo corrompido deve levantar erro"),
    )
    with pytest.raises(RuntimeError, match="grafico"):
        remotion_m4._carregar_ou_gerar_plano(
            pasta, {"titulo": "x", "cenas": []}, [], 360, "chave",
        )
    assert "anterior as regras" not in capsys.readouterr().out
    assert (pasta / "plano_visual.json").is_file()


def test_troca_de_pose_descartada_alterna_escala_quando_vizinhos_colidem(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    # Ato 2 (b0=sujeito_3 hero, b1=sujeito_2 hero) e Ato 3 (b0=sujeito_4 hero):
    # sujeito_2 (espreitando) sera descartado; os dois candidatos restantes
    # (sujeito_3 e sujeito_4) ja ocupam os vizinhos na escala hero.
    plano["atos"][1]["batidas"][0]["recorte"] = "sujeito_3"
    plano["atos"][1]["batidas"][0]["escala"] = "hero"
    plano["atos"][1]["batidas"][0]["apoio"] = ["sujeito_0"]
    plano["atos"][1]["batidas"][1]["recorte"] = "sujeito_2"
    plano["atos"][1]["batidas"][1]["escala"] = "hero"
    plano["atos"][1]["batidas"][1]["apoio"] = ["sujeito_1"]
    plano["atos"][2]["batidas"][0]["recorte"] = "sujeito_4"
    plano["atos"][2]["batidas"][0]["escala"] = "hero"
    plano["atos"][2]["batidas"][0]["apoio"] = []

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "recorte-sujeito_2.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    trocada = salvo["atos"][1]["batidas"][1]
    assert trocada["recorte"] in ("sujeito_3", "sujeito_4")
    assert trocada["escala"] == "apoio"
    remotion_m4._validar_plano(salvo, 360, minimo=4)
    remotion_m4._validar_exigencias_de_historia(salvo, apos_descarte=True)


def test_fecho_descartado_permanece_em_hero_mesmo_colidindo_com_penultima(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    # Penultima batida ja usa revelacao (sujeito_3) em hero; fecho usa close_rosto
    # (sujeito_4) em hero, que sera descartado.
    plano["atos"][-1]["batidas"][0]["recorte"] = "sujeito_3"
    plano["atos"][-1]["batidas"][0]["escala"] = "hero"
    plano["atos"][-1]["batidas"][0]["apoio"] = ["sujeito_0"]

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "recorte-sujeito_4.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    penultima, fecho = salvo["atos"][-1]["batidas"]
    assert fecho["recorte"] == "sujeito_3"
    assert fecho["escala"] == "hero"
    assert penultima["escala"] == "apoio"
    remotion_m4._validar_plano(salvo, 360, minimo=4)
    remotion_m4._validar_exigencias_de_historia(salvo, apos_descarte=True)


def test_entrada_lateral_recusa_apoio():
    plano = _plano_valido()
    batida = plano["atos"][0]["batidas"][1]
    assert batida["composicao"] == "entrada_lateral"
    batida["apoio"] = ["sujeito_1"]
    with pytest.raises(RuntimeError, match="entrada_lateral"):
        remotion_m4._validar_exigencias_de_historia(plano)


def test_ameaca_descricao_nao_duplica_quando_prompt_ja_comeca_com_ela(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    descricao = plano["ameaca_descricao"]
    plano["recortes"][2]["prompt_sujeito"] = f"{descricao}, leaning out of shadows"
    plano["recortes"][2]["prompt_suave"] = f"{descricao.upper()}, standing in shadows"
    chamadas: list[tuple[str, str]] = []

    def fake_gerar(prompt, destino, aspect):
        chamadas.append((destino.name, prompt))
        if destino.name == "recorte-sujeito_2.png" and "leaning out" in prompt:
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    remotion_m4.preparar_assets_plano_visual(
        tmp_path / "episodio", plano, tmp_path / "public", capa=None,
    )
    prompts_s2 = [p for nome, p in chamadas if nome == "recorte-sujeito_2.png"]
    assert len(prompts_s2) == 2
    for prompt in prompts_s2:
        assert prompt.casefold().count(descricao.casefold()) == 1


def test_batida_com_grafico_exige_composicao_sem_apoio():
    plano = _plano_valido()
    # move o grafico para uma batida lado_a_lado (com apoio)
    plano["atos"][0]["batidas"][1].pop("grafico", None)
    plano["atos"][1]["batidas"][1]["grafico"] = {
        "tipo": "mapa", "rotulos": ["LUZON"], "valor": "CAPIZ",
    }
    with pytest.raises(RuntimeError, match="grafico"):
        remotion_m4._validar_exigencias_de_historia(plano)


def test_prompt_da_ameaca_inclui_sufixo_negativo_e_plano_pede_rosto_sombrio(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    prompts: dict[str, str] = {}

    def fake_gerar(prompt, destino, aspect):
        prompts[destino.name] = prompt
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    remotion_m4.preparar_assets_plano_visual(
        tmp_path / "episodio", plano, tmp_path / "public", capa=None,
    )
    for item in plano["recortes"]:
        prompt = prompts[f"recorte-{item['id']}.png"]
        if item.get("ameaca") is True:
            assert remotion_m4.AMEACA_SUFIXO_NEGATIVO in prompt
        else:
            assert remotion_m4.AMEACA_SUFIXO_NEGATIVO not in prompt

    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["system"] = mensagens[0]["content"]
        return json.dumps(_plano_valido()), {"finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    remotion_m4.gerar_plano_visual(
        {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
    )
    assert "gaunt, hollow eyes, unsettling grin" in capturado["system"]


def test_fecho_recusa_pose_que_nao_seja_revelacao_ou_close_rosto():
    plano = _plano_valido()
    # sujeito_2 tem pose "espreitando" (nao e revelacao nem close_rosto)
    plano["atos"][-1]["batidas"][-1]["recorte"] = "sujeito_2"
    plano["atos"][-1]["batidas"][-1]["escala"] = "hero"
    with pytest.raises(RuntimeError, match="revelacao"):
        remotion_m4._validar_exigencias_de_historia(plano)


def test_fecho_descartado_limpa_apoio_duplicado_na_penultima_ao_trocar_recorte(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    batidas = [b for ato in plano["atos"] for b in ato["batidas"]]
    # antepenultima usa revelacao em apoio; penultima usa revelacao em hero com
    # apoio = espreitando (sujeito_2); fecho usa close_rosto (sujeito_4, descartado).
    batidas[-3]["recorte"] = "sujeito_3"
    batidas[-3]["escala"] = "apoio"
    batidas[-3]["apoio"] = ["sujeito_0"]
    batidas[-3]["composicao"] = "objeto_frente"
    batidas[-2]["recorte"] = "sujeito_3"
    batidas[-2]["escala"] = "hero"
    batidas[-2]["apoio"] = ["sujeito_2"]
    batidas[-2]["composicao"] = "lado_a_lado"

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "recorte-sujeito_4.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    penultima, fecho = salvo["atos"][-1]["batidas"]
    assert fecho["recorte"] == "sujeito_3"
    assert fecho["escala"] == "hero"
    assert penultima["recorte"] == "sujeito_2"
    assert "sujeito_2" not in (penultima.get("apoio") or [])
    remotion_m4._validar_plano(salvo, 360, minimo=4)
    remotion_m4._validar_exigencias_de_historia(salvo, apos_descarte=True)


def test_descarte_de_apoio_propaga_composicao_sem_duplicar_consecutivas(
    tmp_path, monkeypatch,
):
    plano = _plano_valido()
    batidas = [b for ato in plano["atos"] for b in ato["batidas"]]
    # Sequencia antes do descarte de sujeito_0:
    # b0=solo_close, b1=lado_a_lado(apoio=[sujeito_0]), b2=entrada_lateral, b3=solo_close
    batidas[0]["composicao"] = "solo_close"
    batidas[0]["apoio"] = []
    batidas[1]["composicao"] = "lado_a_lado"
    batidas[1]["apoio"] = ["sujeito_0"]
    batidas[1].pop("grafico", None)
    batidas[2]["composicao"] = "entrada_lateral"
    batidas[2]["apoio"] = []
    batidas[2]["documento"] = None
    batidas[2]["carimbo"] = None
    batidas[2]["grafico"] = {"tipo": "relogio", "rotulos": ["03:00"], "valor": "03:00"}
    batidas[3]["composicao"] = "solo_close"
    batidas[3]["apoio"] = []

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "recorte-sujeito_0.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    comps = [b["composicao"] for ato in salvo["atos"] for b in ato["batidas"]]
    assert all(a != b for a, b in zip(comps, comps[1:], strict=False))
    remotion_m4._validar_plano(salvo, 360, minimo=4)
    remotion_m4._validar_exigencias_de_historia(salvo, apos_descarte=True)


def test_gerar_plano_visual_nao_afrouxa_validacao_para_duas_poses(
    tmp_path, monkeypatch,
):
    plano_duas_poses = _plano_valido()
    # remove close_rosto (sujeito_4) e aponta batidas para revelacao/espreitando
    plano_duas_poses["recortes"][4]["ameaca"] = False
    plano_duas_poses["recortes"][4].pop("pose", None)
    plano_duas_poses["atos"][0]["batidas"][0]["recorte"] = "sujeito_2"
    plano_duas_poses["atos"][-1]["batidas"][-1]["recorte"] = "sujeito_3"
    # plano com 2 poses + revelacao passa em apos_descarte=True, mas falha em plano novo
    remotion_m4._validar_exigencias_de_historia(plano_duas_poses, apos_descarte=True)

    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: (json.dumps(plano_duas_poses), {"finish_reason": "stop"}),
    )
    with pytest.raises(RuntimeError, match="3..5 poses"):
        remotion_m4.gerar_plano_visual(
            {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
        )



def test_prompt_do_plano_traz_o_exemplo_como_few_shot(tmp_path, monkeypatch):
    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["mensagens"] = mensagens
        return json.dumps(_plano_valido()), {"finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    remotion_m4.gerar_plano_visual(
        {"titulo": "x", "cenas": []}, [], 360, "chave", pasta=tmp_path,
    )
    system = capturado["mensagens"][0]["content"]
    user = capturado["mensagens"][1]["content"]
    exemplo = _exemplo_piloto()
    assert "DIFFERENT story" in user
    plano_compacto = json.dumps(
        exemplo["plano"], ensure_ascii=False, separators=(",", ":"),
    )
    cenas_compactas = json.dumps(
        exemplo["cenas"], ensure_ascii=False, separators=(",", ":"),
    )
    assert plano_compacto in user
    assert cenas_compactas in user
    assert json.dumps(exemplo["plano"], ensure_ascii=False, indent=2) not in user
    assert "keep the beat rhythm close to the example" in system
    assert "0.5 to 4 s" in system
    assert "predates the threat-pose" in user
    assert "RULES above always win over the example" in user


@pytest.mark.parametrize("mutacao", ["buraco", "sobreposicao", "curta", "longa"])
def test_batidas_com_buraco_sobreposicao_ou_duracao_invalida_falham(mutacao):
    if mutacao == "longa":
        plano = _plano_valido(640)
        ato = plano["atos"][0]
        ato["batidas"] = [_batida(0, 121, "sujeito_4")]
    else:
        plano = _plano_valido()
        batidas = plano["atos"][1]["batidas"]
        if mutacao == "buraco":
            batidas[1]["inicio_frame"] += 5
        elif mutacao == "sobreposicao":
            batidas[1]["inicio_frame"] -= 5
        else:  # curta: 14 frames, contigua
            batidas[0]["fim_frame"] = 14
            batidas[1]["inicio_frame"] = 14
    with pytest.raises(RuntimeError):
        remotion_m4._validar_plano(plano, 360 if mutacao != "longa" else 640)


def test_batida_com_documento_e_carimbo_juntos_falha():
    plano = _plano_valido()
    batida = plano["atos"][0]["batidas"][0]
    batida["documento"] = "the rule"
    batida["carimbo"] = "NALE BA"
    with pytest.raises(RuntimeError, match="documento e carimbo"):
        remotion_m4._validar_plano(plano, 360)


@pytest.mark.parametrize("paleta", ["noir", "paper", "crimson"])
def test_atos_precisam_usar_as_tres_paletas(paleta):
    plano = _plano_valido()
    substituicao = next(p for p in ("noir", "paper", "crimson") if p != paleta)
    for ato in plano["atos"]:
        if ato["paleta"] == paleta:
            ato["paleta"] = substituicao
    with pytest.raises(RuntimeError, match=paleta):
        remotion_m4._validar_plano(plano, 360)


@pytest.mark.parametrize("borda", ["ato_1", "climax"])
def test_ameaca_precisa_aparecer_no_ato_1_e_no_climax(borda):
    plano = _plano_valido()
    ato = plano["atos"][0] if borda == "ato_1" else plano["atos"][-1]
    for batida in ato["batidas"]:
        if batida["recorte"] in ("sujeito_2", "sujeito_3", "sujeito_4"):
            batida["recorte"] = "sujeito_0"
    with pytest.raises(RuntimeError, match="ameaca"):
        remotion_m4._validar_exigencias_de_historia(plano)


def test_plano_persistido_anterior_as_regras_de_historia_e_gerado_de_novo(tmp_path, monkeypatch):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    antigo = _plano_valido()
    del antigo["ameaca_descricao"]
    (pasta / "plano_visual.json").write_text(json.dumps(antigo), encoding="utf-8")
    for item in antigo["recortes"]:
        _imagem_sujeito(pasta / f"recorte-{item['id']}.png")
    for item in antigo["fundos"]:
        Image.new("RGB", (72, 128), (12, 10, 8)).save(pasta / f"fundo-{item['id']}.png")

    chamadas: list[list] = []

    def fake_m4(mensagens, key, **kwargs):
        chamadas.append(mensagens)
        return json.dumps(_plano_valido()), {"finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: pytest.fail("id igual ja existia: nao podia chamar a API"))

    plano, uso = remotion_m4._carregar_ou_gerar_plano(
        pasta, {"titulo": "x", "cenas": []}, [], 360, "chave")
    assert chamadas, "plano anterior as regras novas deveria ser refeito"
    assert uso is not None
    assert plano["ameaca_descricao"]
    remotion_m4._validar_exigencias_de_historia(plano)

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)
    assert n_imagens == 0
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


def test_plano_persistido_no_formato_antigo_e_gerado_de_novo(tmp_path, monkeypatch):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    antigo = _plano_valido()
    for ato in antigo["atos"]:
        ato["recortes"] = [b["recorte"] for b in ato["batidas"]]
        del ato["batidas"]
    (pasta / "plano_visual.json").write_text(json.dumps(antigo), encoding="utf-8")
    for item in antigo["recortes"]:
        _imagem_sujeito(pasta / f"recorte-{item['id']}.png")
    for item in antigo["fundos"]:
        Image.new("RGB", (72, 128), (12, 10, 8)).save(pasta / f"fundo-{item['id']}.png")

    chamadas: list[list] = []

    def fake_m4(mensagens, key, **kwargs):
        chamadas.append(mensagens)
        return json.dumps(_plano_valido()), {"finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: pytest.fail("id igual ja existia: nao podia chamar a API"))

    plano, uso = remotion_m4._carregar_ou_gerar_plano(
        pasta, {"titulo": "x", "cenas": []}, [], 360, "chave")
    assert chamadas, "plano antigo deveria ser gerado de novo"
    assert uso is not None
    assert all("batidas" in ato for ato in plano["atos"])

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)
    assert n_imagens == 0
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


# --- Root deterministico ----------------------------------------------------

def test_root_tsx_com_capa_compoe_todas_as_camadas():
    root = remotion_m4._root_tsx(123, tem_capa=True)
    assert "Frame0Cover" in root
    assert 'src="assets/capa.jpg"' in root
    assert "SyncedCaptions" in root
    assert 'audio/narracao.mp3' in root


def test_root_tsx_sem_capa_nao_tem_frame0cover():
    root = remotion_m4._root_tsx(123, tem_capa=False)
    assert "Frame0Cover" not in root
    assert "SyncedCaptions" in root
    assert 'audio/narracao.mp3' in root


# --- workspace: npm ci so quando o lock muda --------------------------------

def test_npm_ci_so_roda_quando_carimbo_do_lock_muda(tmp_path, monkeypatch):
    chamadas: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        chamadas.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(remotion_m4.subprocess, "run", fake_run)
    work = tmp_path / "remotion"
    remotion_m4.preparar_workspace_remotion(work, 300, tem_capa=True)
    assert sum(1 for c in chamadas if c[:2] == ["npm", "ci"]) == 1
    carimbo = work / "node_modules/.dramamuse-lock.sha256"
    assert carimbo.is_file()
    assert not (work / "carimbo-lock.sha256").exists()

    # simula as dependencias instaladas; o carimbo mora dentro de node_modules
    binario = work / "node_modules/.bin/remotion"
    binario.parent.mkdir(parents=True)
    binario.write_text("#!/bin/sh\n", encoding="utf-8")
    binario.chmod(0o755)
    remotion_m4.preparar_workspace_remotion(work, 300, tem_capa=True)
    assert sum(1 for c in chamadas if c[:2] == ["npm", "ci"]) == 1


def test_npm_ci_roda_sem_binario_do_remotion_mesmo_com_carimbo(tmp_path, monkeypatch):
    chamadas: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        chamadas.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(remotion_m4.subprocess, "run", fake_run)
    work = tmp_path / "remotion"
    remotion_m4.preparar_workspace_remotion(work, 300, tem_capa=True)
    carimbo = work / "node_modules/.dramamuse-lock.sha256"
    assert carimbo.is_file()

    # node_modules existe e o carimbo tambem, mas o binario do remotion sumiu
    (work / "node_modules/remotion").mkdir(parents=True)
    remotion_m4.preparar_workspace_remotion(work, 300, tem_capa=True)
    assert sum(1 for c in chamadas if c[:2] == ["npm", "ci"]) == 2


@pytest.mark.parametrize("variavel", ["BUFFER_ACCESS_TOKEN", "CLOUDINARY_URL", "GEMINI_API_KEY"])
def test_npm_nao_recebe_nem_exibe_credencial_de_outro_servico(
    tmp_path, monkeypatch, capsys, variavel,
):
    segredo = "credencial-ficticia-que-deve-sumir"
    monkeypatch.setenv(variavel, segredo)
    monkeypatch.setenv("DRAMAMUSE_RENDERER", "remotion_m4")
    monkeypatch.setenv("PATH", str(tmp_path))
    npm = tmp_path / "npm"
    npm.write_text(
        f"#!/bin/sh\n"
        f'test -z "${{{variavel}+presente}}" || exit 97\n'
        f"printf '%s\\n' 'saída com {segredo}'\n"
        f"printf '%s\\n' 'erro com {segredo}' >&2\n"
        "exit 7\n",
        encoding="utf-8",
    )
    npm.chmod(0o755)

    resultado = escolher_render_short(
        dry_run=False,
        tentar_remotion=lambda: remotion_m4.preparar_workspace_remotion(tmp_path / "ws", 300),
        tentar_ffmpeg=lambda: {"mp4": "short.mp4"},
    )

    assert resultado["renderer"] == "ffmpeg"
    assert "npm ci na VPS falhou (7)" in resultado["renderer_fallback"]
    assert "saída com ***" in resultado["renderer_fallback"]
    assert "erro com ***" in resultado["renderer_fallback"]
    captura = capsys.readouterr()
    assert segredo not in captura.out + captura.err + resultado["renderer_fallback"]


def test_comando_remoto_filtra_ambiente_do_host():
    comando = shlex.join([sys.executable, "-c", "import os; print(dict(os.environ))"])
    proc = subprocess.run(
        ["/bin/sh", "-c", rex._script_isolado(comando)],
        env={"PATH": "/usr/bin", "HOME": "/home/executor", "LC_ALL": "C",
             "XDG_RUNTIME_DIR": "/run/user/1000",
             "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
             "NODE_OPTIONS": "--max-old-space-size=4096", "npm_config_cache": "/tmp/cache npm",
             "DRAMAMUSE_REMOTION_CONCURRENCY": "2", "INSTABOX_API_KEY": "fixture",
             "INSTABOX_API_URL": "https://instabox.invalid", "BUFFER_ACCESS_TOKEN": "fixture",
             "npm_config_token": "fixture"},
        capture_output=True, text=True, check=True,
    )
    for permitido in ("PATH", "HOME", "LC_ALL", "XDG_RUNTIME_DIR", "/run/user/1000",
                      "DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus",
                      "NODE_OPTIONS", "npm_config_cache",
                      "DRAMAMUSE_REMOTION_CONCURRENCY", "/tmp/cache npm"):
        assert permitido in proc.stdout
    for bloqueado in ("INSTABOX_API_KEY", "INSTABOX_API_URL", "BUFFER_ACCESS_TOKEN",
                      "npm_config_token", "fixture"):
        assert bloqueado not in proc.stdout


# --- decisao do renderer e fallback ----------------------------------------

def test_dry_run_nunca_chama_remotion(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)
    chamadas: list[str] = []
    meta = escolher_render_short(
        dry_run=True,
        tentar_remotion=lambda: chamadas.append("remotion"),
        tentar_ffmpeg=lambda: {"mp4": "short.mp4", "tomadas": None},
    )
    assert chamadas == []
    assert meta["renderer"] == "ffmpeg"


def test_escolher_render_short_cai_no_ffmpeg_com_fallback(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)

    def estoura():
        raise RuntimeError("HTTP 500")

    meta = escolher_render_short(
        dry_run=False,
        tentar_remotion=estoura,
        tentar_ffmpeg=lambda: {"mp4": "short.mp4", "tomadas": None},
    )
    assert meta["renderer"] == "ffmpeg"
    assert "HTTP 500" in meta["renderer_fallback"]


def test_lock_remotion_ocupado_dispara_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)

    def remotion_ocupado():
        with remotion_m4._trava(tmp_path):
            pytest.fail("um segundo render conseguiu o workspace ocupado")

    with remotion_m4._trava(tmp_path):
        resultado = escolher_render_short(
            dry_run=False, tentar_remotion=remotion_ocupado,
            tentar_ffmpeg=lambda: {"mp4": "short.mp4"},
        )
    assert resultado["renderer"] == "ffmpeg"
    assert "workspace Remotion ocupado" in resultado["renderer_fallback"]


def test_remotion_m4_falha_com_mocks_cai_no_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "llm")
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError("HTTP 500 do M4")))
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)

    pasta = tmp_path / "episodio"
    pasta.mkdir()
    imagens = []
    for i in range(2):
        p = pasta / f"imagem-{i + 1:02d}.png"
        Image.new("RGB", (96, 96), (20, 10, 8)).save(p)
        imagens.append(str(p))
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "a"}, {"fala": "b"}]}

    meta = escolher_render_short(
        dry_run=False,
        tentar_remotion=lambda: remotion_m4.montar_remotion_m4(
            str(pasta), roteiro, imagens, str(audio), str(srt),
            str(pasta / "short.mp4"), duracao_s=2.0,
        ),
        tentar_ffmpeg=lambda: {"mp4": "short.mp4", "tomadas": None},
    )
    assert meta["renderer"] == "ffmpeg"
    assert "HTTP 500" in meta["renderer_fallback"]


# --- verificar: tomadas x render Remotion ----------------------------------

def test_verificar_renderer_remotion_nao_exige_tomadas(tmp_path):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    tsx = pasta / "remotion_episode.tsx"
    tsx.write_text("export const Episode = () => null;")
    raw = pasta / "remotion_m4_raw-geracao-1.txt"
    raw.write_text("diagnostico")
    manifesto = {"perfil": EN_FOLCLORE.nome, "renderer": "remotion_m4",
                 "m4_usage": [{"etapa": "geracao"}]}
    artifacts.atomic_json(pasta / "manifesto.json", manifesto)
    bundle, vinculo = artifacts.snapshot(pasta)
    assert vinculo["inventory"][tsx.name] == artifacts.sha(tsx)
    assert (bundle / tsx.name).read_text() == tsx.read_text()
    assert raw.name not in vinculo["inventory"]
    assert not (bundle / raw.name).exists()
    checks = verificar._checagens_do_render(EN_FOLCLORE, str(bundle), manifesto)
    assert "tomadas" not in {c.nome for c in checks}
    assert checks[0].ok is True
    assert checks[1].nome == "imagens_distintas"
    assert checks[1].ok is False


def test_verificar_renderer_remotion_exige_tsx_e_uso(tmp_path):
    manifesto = {"renderer": "remotion_m4"}  # sem m4_usage nem tsx
    checks = verificar._checagens_do_render(EN_FOLCLORE, str(tmp_path), manifesto)
    assert checks[0].nome == "render_remotion"
    assert checks[0].ok is False


def test_verificar_sem_renderer_segue_exigindo_tomadas(tmp_path):
    checks = verificar._checagens_do_render(EN_FOLCLORE, str(tmp_path), {})
    nomes = {c.nome for c in checks}
    assert "tomadas" in nomes
    assert not any(c.ok for c in checks)


def test_verificar_remotion_aprova_com_imagem01_e_assets_do_plano_visual(tmp_path):
    """O portao do Remotion aprova o plano visual + imagem-01/capa, sem exigir as
    12-16 imagens distintas do caminho ffmpeg; asset usado pelo plano e obrigatorio."""
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    plano = _plano_valido()
    (pasta / "plano_visual.json").write_text(
        json.dumps(plano, ensure_ascii=False), encoding="utf-8")
    recortes = sorted({str(item["id"]) for item in plano["recortes"]})
    for rid in recortes:
        _imagem_sujeito(pasta / f"recorte-{rid}.png")
    fundos = sorted({
        str(ato["fundo_id"]) for ato in plano["atos"]
        if isinstance(ato.get("fundo_id"), str) and ato["fundo_id"].strip()
    })
    for fid in fundos:
        _imagem_sujeito(pasta / f"fundo-{fid}.png")
    _imagem_sujeito(pasta / "imagem-01.png")
    _imagem_sujeito(pasta / "capa.jpg")
    (pasta / "remotion_episode.tsx").write_text(
        "export const Episode = () => null;", encoding="utf-8")
    manifesto = {"perfil": EN_FOLCLORE.nome, "renderer": "remotion_m4",
                 "m4_usage": [{"etapa": "geracao"}], "imagens": ["runware"]}

    checks = {c.nome: c for c in verificar._checagens_do_render(
        EN_FOLCLORE, str(pasta), manifesto, medir_slideshow=False)}
    assert set(checks) == {"render_remotion", "assets_remotion"}
    assert checks["render_remotion"].ok is True
    assert checks["assets_remotion"].ok is True
    assert "imagens_distintas" not in checks

    apenas_imagem01 = verificar._checar_imagens(
        [str(pasta / "imagem-01.png")], manifesto)
    assert apenas_imagem01.ok is True

    (pasta / "recorte-sujeito_0.png").unlink()
    sem_recorte = verificar._checar_assets_remotion(str(pasta))
    assert sem_recorte.ok is False
    assert "recorte-sujeito_0.png" in sem_recorte.valor
    _imagem_sujeito(pasta / "recorte-sujeito_0.png")
    (pasta / "fundo-rua.png").unlink()
    sem_fundo = verificar._checar_assets_remotion(str(pasta))
    assert sem_fundo.ok is False
    assert "fundo-rua.png" in sem_fundo.valor

    ffmpeg = {c.nome: c for c in verificar._checagens_do_render(
        EN_FOLCLORE, str(pasta), {"renderer": "ffmpeg"})}
    assert ffmpeg["tomadas"].ok is False
    assert ffmpeg["imagens_distintas"].ok is False


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe ausentes",
)
def test_verificar_remotion_reprova_card_estatico_emoldurado(tmp_path):
    """Short com a cena inteira encolhida num card parado reprova como slideshow."""
    from PIL import ImageDraw

    largura, altura = 270, 480
    imagem = Image.new("RGB", (largura, altura), (30, 30, 30))
    x0, y0, x1, y1 = 40, 120, 230, 330
    ImageDraw.Draw(imagem).rectangle(
        [x0, y0, x1, y1], fill=(150, 150, 150), outline=(255, 255, 255), width=4,
    )
    png = tmp_path / "card.png"
    imagem.save(png)
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-t", "5",
         "-r", "8", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         str(pasta / "short.mp4")],
        check=True,
    )
    (pasta / "remotion_episode.tsx").write_text("export const Episode = () => null;")
    manifesto = {"perfil": EN_FOLCLORE.nome, "renderer": "remotion_m4",
                 "m4_usage": [{"etapa": "geracao"}], "imagens": ["runware"]}

    checks = {c.nome: c for c in verificar._checagens_do_render(
        EN_FOLCLORE, str(pasta), manifesto)}
    assert checks["card_reduzido"].ok is False
    assert checks["estagnacao_max_s"].ok is False


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe ausentes",
)
@pytest.mark.parametrize("erro", [
    subprocess.CalledProcessError(1, ["ffmpeg"]),
    FileNotFoundError("ffmpeg nao encontrado"),
    ValueError("dimensoes invalidas: 0x480"),
    ZeroDivisionError("division by zero"),
])
def test_verificar_remotion_reprova_quando_medicao_slideshow_falha(tmp_path, monkeypatch, erro):
    """Falha na medicao do portao de slideshow nunca passa silenciosamente."""
    from dramamuse import medir_render

    (tmp_path / "roteiro.json").write_text('{"cenas":[]}', encoding="utf-8")
    artifacts.atomic_json(tmp_path / "manifesto.json", {
        "perfil": EN_FOLCLORE.nome, "renderer": "remotion_m4",
        "m4_usage": [{"etapa": "geracao"}], "imagens": ["runware"],
    })
    (tmp_path / "remotion_episode.tsx").write_text("export const Episode = () => null;", encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=270x480:r=8:d=1",
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(tmp_path / "short.mp4")],
        check=True,
    )

    def _falhar(_video, duracao_s_hint=None, dimensoes_hint=None):
        raise erro

    monkeypatch.setattr(medir_render, "metricas_do_portao", _falhar)
    relatorio = verificar.verificar(str(tmp_path))
    checks = {c["nome"]: c for c in relatorio["checagens"]}
    assert relatorio["ok"] is False
    assert "render_slideshow" in checks
    assert checks["render_slideshow"]["ok"] is False
    assert checks["render_slideshow"]["estado"] == "NOT_MEASURED"
    assert f"não medido ({type(erro).__name__})" in checks["render_slideshow"]["valor"]


# --- rodada 12: cortes contados pelo registro de montagem -------------------

def test_resumo_cortes_conta_as_bordas():
    from dramamuse import medir_render

    por_min, maior = medir_render._resumo_cortes([2.0, 10.0], 12.0)
    assert por_min == pytest.approx(10.0)  # 2 cortes em 12 s
    assert maior == pytest.approx(8.0)  # do corte de 2 s ao de 10 s

    por_min, maior = medir_render._resumo_cortes([], 7.0)
    assert por_min == 0.0
    assert maior == pytest.approx(7.0)  # sem corte, o video inteiro

    # corte perto do fim: o ultimo trecho (ultimo corte -> fim) entra no maximo
    por_min, maior = medir_render._resumo_cortes([2.0, 11.5], 12.0)
    assert maior == pytest.approx(9.5)


def _video_e_registro(tmp_path, tempos, *, sha=None, arquivo=True, duracao=12.0):
    from dramamuse import medir_render

    pasta = tmp_path / "episodio"
    pasta.mkdir()
    video = pasta / "short.mp4"
    video.write_bytes(b"mp4-final")
    if arquivo:
        registro = {
            "fps": 30,
            "duracao_s": duracao,
            "sha256_short": sha or hashlib.sha256(video.read_bytes()).hexdigest(),
            "cortes": [
                {"frame": int(round(t * 30)), "tempo_s": t, "tipo": "batida"}
                for t in tempos
            ],
        }
        (pasta / medir_render.CORTES_MONTAGEM).write_text(
            json.dumps(registro), encoding="utf-8")
    return video


def test_cortes_da_montagem_usa_registro_com_sha_que_bate(tmp_path):
    from dramamuse import medir_render

    video = _video_e_registro(tmp_path, [5.0, 2.0, 5.0])
    assert medir_render.cortes_da_montagem(video) == [2.0, 5.0]


def test_cortes_da_montagem_ignora_sha_diferente(tmp_path):
    from dramamuse import medir_render

    video = _video_e_registro(tmp_path, [2.0, 5.0], sha="0" * 64)
    assert medir_render.cortes_da_montagem(video) is None


def test_cortes_da_montagem_sem_arquivo_cai_no_detector(tmp_path):
    from dramamuse import medir_render

    video = _video_e_registro(tmp_path, [2.0], arquivo=False)
    assert medir_render.cortes_da_montagem(video) is None


def test_cortes_da_montagem_recusa_registro_malformado(tmp_path):
    from dramamuse import medir_render

    video = _video_e_registro(tmp_path, [2.0])
    (tmp_path / "episodio" / medir_render.CORTES_MONTAGEM).write_text(
        '{"sha256_short": "%s", "cortes": [{"tempo_s": "x"}]}'
        % hashlib.sha256(video.read_bytes()).hexdigest(),
        encoding="utf-8",
    )
    assert medir_render.cortes_da_montagem(video) is None


def test_cortes_da_montagem_descarta_tempos_fora_da_duracao(tmp_path):
    from dramamuse import medir_render

    video = _video_e_registro(tmp_path, [0.0, 2.0, 10.0, 12.0, -1.0])
    assert medir_render.cortes_da_montagem(video, 10.0) == [2.0]


def test_cortes_da_montagem_sem_duracao_usa_a_do_registro(tmp_path):
    from dramamuse import medir_render

    # Registro de 10 s: os tempos 10 e 12 ficam fora de 0 < t < duracao.
    video = _video_e_registro(tmp_path, [0.0, 2.0, 10.0, 12.0], duracao=10.0)
    assert medir_render.cortes_da_montagem(video) == [2.0]


def test_cortes_da_montagem_sem_duracao_no_registro_usa_ffprobe(
    tmp_path, monkeypatch,
):
    from dramamuse import medir_render

    video = _video_e_registro(
        tmp_path, [2.0, 10.0], arquivo=False,
    )
    (video.parent / medir_render.CORTES_MONTAGEM).write_text(
        json.dumps({
            "fps": 30,
            "sha256_short": hashlib.sha256(video.read_bytes()).hexdigest(),
            "cortes": [
                {"frame": 60, "tempo_s": 2.0, "tipo": "batida"},
                {"frame": 300, "tempo_s": 10.0, "tipo": "batida"},
            ],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(medir_render, "duracao_s", lambda _video: 10.0)
    assert medir_render.cortes_da_montagem(video) == [2.0]


def test_cortes_da_montagem_sem_duracao_nenhuma_devolve_none(tmp_path, monkeypatch):
    from dramamuse import medir_render

    video = _video_e_registro(tmp_path, [2.0], arquivo=False)
    (video.parent / medir_render.CORTES_MONTAGEM).write_text(
        json.dumps({
            "fps": 30,
            "sha256_short": hashlib.sha256(video.read_bytes()).hexdigest(),
            "cortes": [{"frame": 60, "tempo_s": 2.0, "tipo": "batida"}],
        }),
        encoding="utf-8",
    )

    def _sem_ffprobe(_video):
        raise OSError("ffprobe ausente")

    monkeypatch.setattr(medir_render, "duracao_s", _sem_ffprobe)
    # Sem duracao validavel o registro e INVALIDO (nao e "zero cortes").
    assert medir_render.cortes_da_montagem(video) is None


def test_cortes_da_montagem_registro_valido_sem_cortes_devolve_vazio(tmp_path):
    from dramamuse import medir_render

    # Arquivo e sha conferem, duracao no registro, nenhum corte: [] e o
    # resultado legitimo da montagem (zero cortes), diferente de registro
    # invalido (None).
    video = _video_e_registro(tmp_path, [], duracao=10.0)
    assert medir_render.cortes_da_montagem(video) == []


def _portao_sem_ffmpeg(
    tmp_path, monkeypatch, *, registro, deteccoes=(2.0,), duracao=10.0,
):
    from dramamuse import medir_render

    video = tmp_path / "short.mp4"
    video.write_bytes(b"mp4")
    chamadas: list[int] = []

    def scdet(_video, threshold=10):
        chamadas.append(threshold)
        return list(deteccoes)

    monkeypatch.setattr(medir_render, "_exigir_ferramentas", lambda: None)
    monkeypatch.setattr(medir_render, "duracao_s", lambda _video: duracao)
    monkeypatch.setattr(
        medir_render, "cortes_da_montagem", lambda *_a, **_k: registro,
    )
    monkeypatch.setattr(medir_render, "_tempos_scdet", scdet)
    monkeypatch.setattr(
        medir_render, "_card_ocupacao_estagnacao_picos",
        lambda *_a, **_k: (0.0, 0.0, 0.5, 0.0, 0.0),
    )
    return video, chamadas


def test_metricas_do_portao_confirma_com_scdet_mais_sensivel(tmp_path, monkeypatch):
    from dramamuse import medir_render

    video, chamadas = _portao_sem_ffmpeg(
        tmp_path, monkeypatch, registro=[2.0, 5.0],
    )
    metricas = medir_render.metricas_do_portao(video)
    # O registro conta; a confirmacao roda o scdet mais sensivel que o fallback.
    assert chamadas == [medir_render.CONFIRMACAO_SCDET_THRESHOLD]
    assert metricas["cortes_fonte"] == "montagem"
    assert metricas["cortes_registrados"] == 2
    assert metricas["cortes_confirmados"] == 1  # so o corte de 2.0 s


def test_metricas_do_portao_uma_deteccao_confirma_so_um_corte(tmp_path, monkeypatch):
    from dramamuse import medir_render

    # Tres cortes registrados a 0.1 s; uma unica deteccao no meio deles.
    video, _ = _portao_sem_ffmpeg(
        tmp_path, monkeypatch, registro=[2.0, 2.1, 2.2], deteccoes=[2.05],
    )
    metricas = medir_render.metricas_do_portao(video)
    assert metricas["cortes_registrados"] == 3
    assert metricas["cortes_confirmados"] == 1


def test_metricas_do_portao_sem_registro_mantem_scdet_10(tmp_path, monkeypatch):
    from dramamuse import medir_render

    video, chamadas = _portao_sem_ffmpeg(tmp_path, monkeypatch, registro=None)
    metricas = medir_render.metricas_do_portao(video)
    assert chamadas == [10]  # comportamento antigo do fallback
    assert metricas["cortes_fonte"] == "detector"


def test_metricas_do_portao_registro_valido_sem_cortes_usa_a_montagem(
    tmp_path, monkeypatch,
):
    from dramamuse import medir_render

    # Registro valido com ZERO cortes: o portao usa o registro (montagem), nao
    # cai no detector. 0 cortes/min e maior intervalo = duracao inteira.
    video, chamadas = _portao_sem_ffmpeg(
        tmp_path, monkeypatch, registro=[], deteccoes=[2.0], duracao=20.0,
    )
    metricas = medir_render.metricas_do_portao(video)
    assert chamadas == [medir_render.CONFIRMACAO_SCDET_THRESHOLD]
    assert metricas["cortes_fonte"] == "montagem"
    assert metricas["cortes_registrados"] == 0
    assert metricas["cortes_confirmados"] == 0
    assert metricas["cortes_por_min"] == 0.0
    assert metricas["maior_intervalo_sem_corte_s"] == 20.0

    # E reprova nos dois portoes de ritmo do --verificar.
    monkeypatch.setattr(
        medir_render, "metricas_do_portao", lambda _video, **_kw: metricas,
    )
    checks = {c.nome: c for c in verificar._checar_slideshow_remotion(str(tmp_path))}
    assert checks["cortes_por_min"].ok is False
    assert checks["maior_intervalo_sem_corte_s"].ok is False
    assert "montagem" in checks["cortes_por_min"].valor


def test_metricas_do_portao_registro_invalido_cai_no_detector(
    tmp_path, monkeypatch,
):
    from dramamuse import medir_render

    # Registro real com sha que NAO confere (render refeito): o
    # `cortes_da_montagem` real devolve None e o portao real cai no detector,
    # provando que ele foi chamado com o threshold do fallback.
    video = tmp_path / "short.mp4"
    video.write_bytes(b"mp4-final")
    (tmp_path / medir_render.CORTES_MONTAGEM).write_text(
        json.dumps({
            "fps": 30,
            "duracao_s": 10.0,
            "sha256_short": "0" * 64,
            "cortes": [{"frame": 60, "tempo_s": 2.0, "tipo": "batida"}],
        }),
        encoding="utf-8",
    )
    chamadas_scdet: list[int] = []

    def scdet(_video, threshold=10):
        chamadas_scdet.append(threshold)
        return [2.0]

    monkeypatch.setattr(medir_render, "_exigir_ferramentas", lambda: None)
    monkeypatch.setattr(medir_render, "duracao_s", lambda _video: 10.0)
    monkeypatch.setattr(medir_render, "_tempos_scdet", scdet)
    monkeypatch.setattr(
        medir_render, "_card_ocupacao_estagnacao_picos",
        lambda *_a, **_k: (0.0, 0.0, 0.5, 0.0, 0.0),
    )
    metricas = medir_render.metricas_do_portao(video)
    assert chamadas_scdet == [10]
    assert metricas["cortes_fonte"] == "detector"
    assert metricas["cortes_registrados"] == 1


def test_metricas_do_portao_ffprobe_falhando_usa_duracao_do_registro(
    tmp_path, monkeypatch,
):
    from dramamuse import medir_render

    # O ffprobe FALHA de verdade na primeira leitura (e em todas): a montagem
    # ainda mede pela `duracao_s` do registro, que tem o sha do video. Nada de
    # wrapper que devolve 10.0 da primeira vez.
    video = tmp_path / "short.mp4"
    video.write_bytes(b"mp4-final")
    (tmp_path / medir_render.CORTES_MONTAGEM).write_text(
        json.dumps({
            "fps": 30,
            "duracao_s": 10.0,
            "sha256_short": hashlib.sha256(video.read_bytes()).hexdigest(),
            "cortes": [{"frame": 60, "tempo_s": 2.0, "tipo": "batida"}],
        }),
        encoding="utf-8",
    )
    chamadas_scdet: list[int] = []
    chamadas_ffprobe: list[int] = []

    def ffprobe_falha(_video):
        chamadas_ffprobe.append(1)
        raise OSError("ffprobe ausente")

    def scdet(_video, threshold=10):
        chamadas_scdet.append(threshold)
        return [2.0]

    monkeypatch.setattr(medir_render, "_exigir_ferramentas", lambda: None)
    monkeypatch.setattr(medir_render, "duracao_s", ffprobe_falha)
    monkeypatch.setattr(medir_render, "_tempos_scdet", scdet)
    monkeypatch.setattr(
        medir_render, "_card_ocupacao_estagnacao_picos",
        lambda *_a, **_k: (0.0, 0.0, 0.5, 0.0, 0.0),
    )
    metricas = medir_render.metricas_do_portao(video)
    assert chamadas_ffprobe, "o ffprobe real nao foi chamado no inicio"
    assert chamadas_scdet == [medir_render.CONFIRMACAO_SCDET_THRESHOLD]
    assert metricas["cortes_fonte"] == "montagem"
    assert metricas["duracao_s"] == 10.0
    assert metricas["cortes_registrados"] == 1


def test_metricas_do_portao_sem_duracao_nenhuma_cai_no_detector_e_nao_mede(
    tmp_path, monkeypatch,
):
    from dramamuse import medir_render

    # Registrar sem `duracao_s`, sha conferindo e ffprobe falhando: nao ha
    # nenhuma duracao. O portao cai no detector (scdet=10, prova via
    # monkeypatch), mas sem duracao nao inventa intervalo: levanta ValueError e
    # o verificador reporta "nao medido".
    video = tmp_path / "short.mp4"
    video.write_bytes(b"mp4-final")
    (tmp_path / medir_render.CORTES_MONTAGEM).write_text(
        json.dumps({
            "fps": 30,
            "sha256_short": hashlib.sha256(video.read_bytes()).hexdigest(),
            "cortes": [{"frame": 60, "tempo_s": 2.0, "tipo": "batida"}],
        }),
        encoding="utf-8",
    )
    chamadas_ffprobe: list[int] = []
    chamadas_scdet: list[int] = []

    def ffprobe_falha(_video):
        chamadas_ffprobe.append(1)
        raise OSError("ffprobe ausente")

    def scdet(_video, threshold=10):
        chamadas_scdet.append(threshold)
        return [2.0]

    monkeypatch.setattr(medir_render, "_exigir_ferramentas", lambda: None)
    monkeypatch.setattr(medir_render, "duracao_s", ffprobe_falha)
    monkeypatch.setattr(medir_render, "_tempos_scdet", scdet)
    monkeypatch.setattr(
        medir_render, "_card_ocupacao_estagnacao_picos",
        lambda *_a, **_k: (0.0, 0.0, 0.5, 0.0, 0.0),
    )
    with pytest.raises(ValueError, match="duracao do video indisponivel"):
        medir_render.metricas_do_portao(video)
    assert chamadas_ffprobe, "o ffprobe real nao foi chamado no inicio"
    assert chamadas_scdet == [10], "o detector real nao rodou no fallback"
    checks = {
        c.nome: c for c in verificar._checar_slideshow_remotion(str(tmp_path))
    }
    assert checks["render_slideshow"].estado == "NOT_MEASURED"
    assert checks["render_slideshow"].valor.startswith("não medido")


def test_confirmar_cortes_emparelha_1_para_1_e_nao_perde_par_viavel():
    from dramamuse import medir_render

    # O guloso pelo vizinho mais proximo: a deteccao de 2.23 s casa com o
    # corte de 2.45 s e a de 2.60 s fica sem par -> 1 confirmado. O maximo
    # 1-para-1 casa 2.23 s com 2.0 s e 2.60 s com 2.45 s -> 2 confirmados,
    # dentro do raio de 0,25 s.
    assert medir_render.CONFIRMACAO_RAIO_S == pytest.approx(0.25)
    assert medir_render._confirmar_cortes([2.0, 2.45], [2.23, 2.60]) == 2
    # Uma deteccao continua confirmando so um corte.
    assert medir_render._confirmar_cortes([2.0, 2.1, 2.2], [2.05]) == 1
    # Fora do raio nao ha par.
    assert medir_render._confirmar_cortes([2.0], [2.6]) == 0


def _metricas_montagem(**troca):
    base = {
        "fracao_quadros_com_card": 0.0,
        "ocupacao_mediana": 0.5,
        "cortes_por_min": 20.0,
        "maior_intervalo_sem_corte_s": 5.0,
        "estagnacao_max_s": 1.0,
        "cortes_fonte": "montagem",
        "cortes_registrados": 10,
        "cortes_confirmados": 5,
    }
    base.update(troca)
    return base


_FFMPEG_PRESENTE = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _metricas_portao_ok() -> dict:
    return {
        "fracao_quadros_com_card": 0.0,
        "ocupacao_mediana": 0.5,
        "cortes_por_min": 20.0,
        "maior_intervalo_sem_corte_s": 5.0,
        "estagnacao_max_s": 1.0,
    }


def test_verificar_slideshow_usa_montagem_e_mostra_fonte(tmp_path, monkeypatch):
    from dramamuse import medir_render

    monkeypatch.setattr(
        medir_render, "metricas_do_portao",
        lambda _video, **_kw: _metricas_montagem(),
    )
    checks = {c.nome: c for c in verificar._checar_slideshow_remotion(str(tmp_path))}
    assert checks["cortes_por_min"].ok is True
    assert "montagem" in checks["cortes_por_min"].valor
    assert "5/10 confirmados" in checks["cortes_por_min"].valor
    assert "montagem" in checks["maior_intervalo_sem_corte_s"].valor


def test_verificar_slideshow_reprova_quando_detector_confirma_menos_de_25_por_cento(
    tmp_path, monkeypatch,
):
    from dramamuse import medir_render

    monkeypatch.setattr(
        medir_render, "metricas_do_portao",
        lambda _video, **_kw: _metricas_montagem(cortes_confirmados=2),
    )
    checks = {c.nome: c for c in verificar._checar_slideshow_remotion(str(tmp_path))}
    # 2/10 < 25%: o registro nao corresponde ao video, mesmo com ritmo alto.
    # Reprova os dois gates que dependem do registro.
    assert checks["cortes_por_min"].ok is False
    assert checks["maior_intervalo_sem_corte_s"].ok is False
    assert "confirmacao do detector abaixo de 25%" in checks["cortes_por_min"].valor
    assert "confirmacao do detector abaixo de 25%" in checks["maior_intervalo_sem_corte_s"].valor
    assert checks["cortes_por_min"].esperado == ">= 12 e >= 25% confirmados"
    assert checks["maior_intervalo_sem_corte_s"].esperado == "<= 12s e >= 25% confirmados"


def test_verificar_slideshow_no_detector_diz_a_fonte(tmp_path, monkeypatch):
    from dramamuse import medir_render

    monkeypatch.setattr(
        medir_render, "metricas_do_portao",
        lambda _video, **_kw: {
            "fracao_quadros_com_card": 0.0,
            "ocupacao_mediana": 0.5,
            "cortes_por_min": 20.0,
            "maior_intervalo_sem_corte_s": 5.0,
            "estagnacao_max_s": 1.0,
        },
    )
    checks = {c.nome: c for c in verificar._checar_slideshow_remotion(str(tmp_path))}
    assert checks["cortes_por_min"].ok is True
    assert "detector" in checks["cortes_por_min"].valor
    assert "detector" in checks["maior_intervalo_sem_corte_s"].valor


def test_gravar_cortes_montagem_grava_sha_do_mp4_final(tmp_path):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    destino = pasta / "short.mp4"
    destino.write_bytes(b"mp4-final-reescrito")

    arquivo = remotion_m4.gravar_cortes_montagem(
        str(pasta),
        [
            {"frame": 0, "tipo": "batida"},
            {"frame": 45, "tipo": "punch"},
            {"frame": 45, "tipo": "lado"},  # duplicata no mesmo frame: a 1a vence
            {"frame": 60, "tipo": "virada"},
        ],
        destino,
        fps=30,
        duracao_s=2.0,
    )
    registro = json.loads(arquivo.read_text(encoding="utf-8"))
    assert registro["sha256_short"] == hashlib.sha256(destino.read_bytes()).hexdigest()
    assert registro["fps"] == 30
    assert registro["duracao_s"] == 2.0
    assert [c["frame"] for c in registro["cortes"]] == [45, 60]
    assert registro["cortes"][0] == {"frame": 45, "tempo_s": 1.5, "tipo": "punch"}
    assert registro["cortes"][1]["tipo"] == "virada"


def test_regerar_cortes_montagem_recusa_episodio_montado_pelo_llm(tmp_path):
    pasta = tmp_path / "episodio-llm"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"mp4-do-llm")
    (pasta / "plano_visual.json").write_text(json.dumps({"atos": []}), encoding="utf-8")
    (pasta / "manifesto.json").write_text(
        json.dumps({"remotion_modo": "llm"}), encoding="utf-8",
    )
    (pasta / "remotion_episode.tsx").write_text(
        'import React from "react";\nexport const Episode: React.FC = () => null;\n',
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="modo deterministico"):
        remotion_m4.regerar_cortes_montagem(pasta)
    assert not (pasta / "cortes_montagem.json").exists()


def test_regerar_cortes_montagem_preserva_modo_do_manifesto(tmp_path, monkeypatch):
    pasta = tmp_path / "episodio-fallback"
    pasta.mkdir()
    video = pasta / "short.mp4"
    video.write_bytes(b"mp4-deterministico-fallback")
    # O TSX marcado prova so que a montagem foi deterministica; o rotulo fino
    # (fallback) continua vindo do manifesto.
    (pasta / "remotion_episode.tsx").write_text(
        remotion_m4.MARCA_TSX_DETERMINISTICO
        + '\nimport React from "react";\nexport const Episode: React.FC = () => null;\n',
        encoding="utf-8",
    )
    (pasta / "manifesto.json").write_text(
        json.dumps({"remotion_modo": "deterministico_fallback"}), encoding="utf-8",
    )
    (pasta / "plano_visual.json").write_text(json.dumps({"atos": []}), encoding="utf-8")
    monkeypatch.setattr(remotion_m4, "_duracao_media", lambda _caminho: 2.0)
    assert remotion_m4._modo_da_montagem(pasta) == "deterministico_fallback"
    arquivo = remotion_m4.regerar_cortes_montagem(pasta)
    registro = json.loads(arquivo.read_text(encoding="utf-8"))
    assert registro["modo"] == "deterministico_fallback"
    assert registro["sha256_short"] == hashlib.sha256(video.read_bytes()).hexdigest()


def test_modo_da_montagem_prioriza_marca_do_tsx_e_so_usa_registro_com_sha(
    tmp_path,
):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    # Sem nada: nao da para provar o modo.
    assert remotion_m4._modo_da_montagem(pasta) is None
    # Marca deixada pelo TSX deterministico vence o manifesto.
    (pasta / "remotion_episode.tsx").write_text(
        remotion_m4.MARCA_TSX_DETERMINISTICO
        + '\nimport React from "react";\nexport const Episode: React.FC = () => null;\n',
        encoding="utf-8",
    )
    assert remotion_m4._modo_da_montagem(pasta) == "deterministico"
    (pasta / "manifesto.json").write_text(
        json.dumps({"remotion_modo": "llm"}), encoding="utf-8",
    )
    # Manifesto llm + TSX deterministico: aceita o deterministico.
    assert remotion_m4._modo_da_montagem(pasta) == "deterministico"
    # TSX sem a marca (episodio do LLM): cai no manifesto.
    (pasta / "remotion_episode.tsx").write_text(
        'import React from "react";\nexport const Episode: React.FC = () => null;\n',
        encoding="utf-8",
    )
    assert remotion_m4._modo_da_montagem(pasta) == "llm"
    # Registro velho dizendo deterministico, mas com sha de outro render, nao
    # decide o modo.
    (pasta / "short.mp4").write_bytes(b"mp4-atual")
    (pasta / "cortes_montagem.json").write_text(
        json.dumps({"modo": "deterministico", "sha256_short": "0" * 64}),
        encoding="utf-8",
    )
    (pasta / "manifesto.json").unlink()
    assert remotion_m4._modo_da_montagem(pasta) is None
    # Com o sha do short.mp4 batendo, o registro vale.
    (pasta / "cortes_montagem.json").write_text(
        json.dumps({
            "modo": "deterministico",
            "sha256_short": hashlib.sha256(b"mp4-atual").hexdigest(),
        }),
        encoding="utf-8",
    )
    assert remotion_m4._modo_da_montagem(pasta) == "deterministico"


def _episodio_remotion_minimo(tmp_path, info=None, monkeypatch=None) -> None:
    (tmp_path / "roteiro.json").write_text('{"cenas":[]}', encoding="utf-8")
    artifacts.atomic_json(tmp_path / "manifesto.json", {
        "perfil": EN_FOLCLORE.nome, "renderer": "remotion_m4",
        "m4_usage": [{"etapa": "geracao"}], "imagens": ["runware"],
    })
    (tmp_path / "remotion_episode.tsx").write_text("export const Episode = () => null;", encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=270x480:r=8:d=1",
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(tmp_path / "short.mp4")],
        check=True,
    )
    if info is not None and monkeypatch is not None:
        monkeypatch.setattr(verificar, "_ffprobe", lambda _mp4: info)


def _info_ffprobe(duracao: str, largura, altura) -> dict:
    return {
        "format": {"duration": duracao},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": largura,
             "height": altura, "r_frame_rate": "8/1"},
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"},
        ],
    }


@pytest.mark.skipif(not _FFMPEG_PRESENTE, reason="ffmpeg/ffprobe ausentes")
def test_verificar_remotion_repasse_hints_do_portao(tmp_path, monkeypatch):
    """`_medir` entrega duracao e dimensoes medidas ao portao de slideshow."""
    from dramamuse import medir_render

    _episodio_remotion_minimo(tmp_path)
    vistos = []

    def _capturar(_video, duracao_s_hint=None, dimensoes_hint=None):
        vistos.append((duracao_s_hint, dimensoes_hint))
        return _metricas_portao_ok()

    monkeypatch.setattr(medir_render, "metricas_do_portao", _capturar)
    verificar._medir(str(tmp_path), gerar_prova=False)
    assert len(vistos) == 1
    duracao_s_hint, dimensoes_hint = vistos[0]
    assert duracao_s_hint == pytest.approx(1.0, abs=0.05)
    assert dimensoes_hint == (270, 480)


@pytest.mark.skipif(not _FFMPEG_PRESENTE, reason="ffmpeg/ffprobe ausentes")
@pytest.mark.parametrize(("duracao", "largura", "altura", "esperado"), [
    ("nan", 270, 480, (None, (270, 480))),
    ("1.0", 0, 480, (1.0, None)),
    ("nan", None, 480, (None, None)),
    ("inf", 270, 0, (None, None)),
])
def test_verificar_remotion_hints_none_independentes(tmp_path, monkeypatch,
                                                    duracao, largura, altura, esperado):
    """Duracao e dimensoes invalidas viram None cada uma por si."""
    from dramamuse import medir_render

    _episodio_remotion_minimo(
        tmp_path, info=_info_ffprobe(duracao, largura, altura), monkeypatch=monkeypatch)
    vistos = []

    def _capturar(_video, duracao_s_hint=None, dimensoes_hint=None):
        vistos.append((duracao_s_hint, dimensoes_hint))
        return _metricas_portao_ok()

    monkeypatch.setattr(medir_render, "metricas_do_portao", _capturar)
    verificar._medir(str(tmp_path), gerar_prova=False)
    assert len(vistos) == 1
    duracao_s_hint, dimensoes_hint = vistos[0]
    if esperado[0] is None:
        assert duracao_s_hint is None
    else:
        assert duracao_s_hint == pytest.approx(esperado[0])
    assert dimensoes_hint == esperado[1]


def test_checar_slideshow_remotion_sem_info_nao_passa_hints(tmp_path, monkeypatch):
    """Chamada direta sem info (caminho fora de `_medir`) usa os defaults None."""
    from dramamuse import medir_render

    vistos = []

    def _capturar(_video, duracao_s_hint=None, dimensoes_hint=None):
        vistos.append((duracao_s_hint, dimensoes_hint))
        return _metricas_portao_ok()

    monkeypatch.setattr(medir_render, "metricas_do_portao", _capturar)
    verificar._checar_slideshow_remotion(str(tmp_path))
    assert vistos == [(None, None)]


@pytest.mark.parametrize("falhas", [
    ["card_reduzido"],
    ["ocupacao_palco"],
    ["cortes_por_min"],
    ["maior_intervalo_sem_corte_s"],
    ["estagnacao_max_s"],
    ["render_slideshow"],
    ["card_reduzido", "loudness"],
])
def test_reprovacao_por_slideshow_nao_aciona_fallback_remotion(tmp_path, monkeypatch, falhas):
    """Reprovar por cara de slideshow nao cai no ffmpeg (que tambem e slideshow)."""
    relatorio = {
        "ok": False,
        "checagens": [{"nome": nome, "ok": False} for nome in falhas],
        "motivos": [f"{nome}: falhou" for nome in falhas],
    }
    monkeypatch.setattr(verificar, "_medir", lambda _pasta, gerar_prova=False: relatorio)
    assert verificar.motivo_fallback_remotion(str(tmp_path)) is None


def test_verificar_remotion_reprova_tsx_vazio_e_imagens_repetidas(tmp_path):
    (tmp_path / "roteiro.json").write_text('{"cenas":[]}', encoding="utf-8")
    artifacts.atomic_json(tmp_path / "manifesto.json", {
        "perfil": EN_FOLCLORE.nome, "renderer": "remotion_m4",
        "m4_usage": [{"etapa": "geracao"}], "imagens": ["runware"] * 12,
    })
    (tmp_path / "remotion_episode.tsx").touch()
    for i in range(1, 13):
        (tmp_path / f"imagem-{i:02d}.png").write_bytes(b"imagem-repetida")

    relatorio = verificar.verificar(str(tmp_path))
    checks = {checagem["nome"]: checagem for checagem in relatorio["checagens"]}
    assert relatorio["ok"] is False
    assert checks["render_remotion"]["estado"] == "FAIL"
    assert checks["imagens_distintas"]["estado"] == "FAIL"
    assert "tomadas" not in checks


# --- package-data -----------------------------------------------------------

def test_kit_esta_no_package_data():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    texto = (root / "pyproject.toml").read_text(encoding="utf-8")
    for esperado in (
        "remotion_kit/package.json",
        "remotion_kit/package-lock.json",
        "remotion_kit/tsconfig.json",
        "remotion_kit/exemplo_piloto.json",
        "remotion_kit/src/*.ts",
        "remotion_kit/src/components/*.tsx",
    ):
        assert esperado in texto


# --- executor do passo pesado (pc -> local; instabox opcional) --------------

def test_pc_ligado_quando_a_porta_abre_sem_ler_resposta(monkeypatch):
    fechado = False
    chamado: list[tuple[tuple[str, int], float]] = []

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            nonlocal fechado
            fechado = True

        def recv(self, _n):
            raise AssertionError("pc_ligado nao deve ler a resposta da porta")

    def _fake_connect(addr, timeout=None):
        chamado.append((addr, timeout))
        return _Conn()

    monkeypatch.setattr(rex, "PC_HOST", ("100.90.133.1", 8765))
    monkeypatch.setattr(rex.socket, "create_connection", _fake_connect)
    assert rex.pc_ligado(timeout=3.0) is True
    assert chamado == [(("100.90.133.1", 8765), 3.0)]
    assert fechado is True


@pytest.mark.parametrize("erro", [ConnectionRefusedError(), TimeoutError()])
def test_pc_ligado_falso_em_recusa_ou_timeout(monkeypatch, erro):
    def _fake_connect(addr, timeout=None):
        raise erro

    monkeypatch.setattr(rex.socket, "create_connection", _fake_connect)
    assert rex.pc_ligado(timeout=0.5) is False


def test_ordem_de_escolha_padrao_sem_instabox():
    # Desde 10/12/2026 a sandbox so entra com `DRAMAMUSE_REMOTION_INSTABOX=1`.
    assert rex.escolher_executores(True, True, {}) == ["pc", "local"]
    assert rex.escolher_executores(False, True, {}) == ["local"]
    assert rex.escolher_executores(
        False, True, {"DRAMAMUSE_REMOTION_INSTABOX": "0"}) == ["local"]


def test_ordem_de_escolha_instabox_ligado_explicitamente():
    assert rex.escolher_executores(
        True, True, {"DRAMAMUSE_REMOTION_INSTABOX": "1"}) == ["pc", "instabox", "local"]
    assert rex.escolher_executores(
        False, True, {"DRAMAMUSE_REMOTION_INSTABOX": "1"}) == ["instabox", "local"]


def test_ordem_de_escolha_sem_instabox_usa_a_vps():
    assert rex.escolher_executores(False, False, {}) == ["local"]
    assert rex.escolher_executores(
        False, True, {"DRAMAMUSE_REMOTION_INSTABOX": "0"}) == ["local"]


def test_ordem_de_escolha_forcada_por_env():
    for nome in rex.EXECUTORES:
        assert rex.escolher_executores(
            True, True, {"DRAMAMUSE_REMOTION_EXECUTOR": nome}) == [nome]
    # `EXECUTOR=instabox` forca a sandbox mesmo com a variavel de ligar ausente.
    assert rex.escolher_executores(
        True, True, {"DRAMAMUSE_REMOTION_EXECUTOR": "instabox"}) == ["instabox"]


def test_ordem_de_escolha_env_invalido_segue_auto():
    assert rex.escolher_executores(
        True, False, {"DRAMAMUSE_REMOTION_EXECUTOR": "m4-magico"}) == ["pc", "local"]


def test_executar_render_cai_para_o_proximo_executor(tmp_path, monkeypatch):
    saida = tmp_path / "remotion_raw.mp4"
    chamadas: list[str] = []

    def _falha(nome):
        def _impl(work_dir, destino, timeout_s):
            chamadas.append(nome)
            raise RuntimeError(f"{nome} caiu")
        return _impl

    def _local_ok(work_dir, destino, timeout_s):
        chamadas.append("local")
        destino.write_bytes(b"mp4")
        return 2

    monkeypatch.setitem(rex._EXECUTORES, "pc", _falha("pc"))
    monkeypatch.setitem(rex._EXECUTORES, "instabox", _falha("instabox"))
    monkeypatch.setitem(rex._EXECUTORES, "local", _local_ok)

    meta = rex.executar_render(
        tmp_path, saida, timeout_s=60, env={"DRAMAMUSE_REMOTION_INSTABOX": "1"},
        pc_ligado_fn=lambda: True, instabox_fn=lambda: True,
    )
    assert chamadas == ["pc", "instabox", "local"]
    assert meta["render_executor"] == "local"
    assert meta["render_concurrency"] == 2
    assert meta["render_duracao_s"] >= 0


def test_executar_render_sobe_o_erro_quando_todos_falham(tmp_path, monkeypatch):
    def _falha(work_dir, destino, timeout_s):
        raise RuntimeError("sem render")

    for nome in rex.EXECUTORES:
        monkeypatch.setitem(rex._EXECUTORES, nome, _falha)

    with pytest.raises(RuntimeError, match="todos os executores"):
        rex.executar_render(
            tmp_path, tmp_path / "raw.mp4", timeout_s=60, env={"DRAMAMUSE_REMOTION_EXECUTOR": "local"},
            pc_ligado_fn=lambda: False, instabox_fn=lambda: False,
        )


def test_instabox_apaga_sandbox_mesmo_com_erro(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_REMOTION_CRF", "27")
    monkeypatch.setenv("MINIMAX_API_KEY", "segredo-fixture")
    monkeypatch.setenv("INSTABOX_API_KEY", "chave-fixture-instabox")
    monkeypatch.setenv("INSTABOX_API_URL", "https://instabox.invalid")
    work = tmp_path / "ws"
    work.mkdir()
    (work / "package.json").write_text("{}", encoding="utf-8")
    (work / "package-lock.json").write_text("{}", encoding="utf-8")
    (work / "tsconfig.json").write_text("{}", encoding="utf-8")
    (work / "src").mkdir()
    (work / "public").mkdir()
    (work / ".npmrc").touch()
    chamadas: list[list[str]] = []

    def fake_rodar(cmd, **kwargs):
        if cmd[1] == "exec":
            cmd = _sem_invocador_remoto(cmd)
        chamadas.append(list(cmd))
        assert "MINIMAX_API_KEY" not in kwargs["env"]
        assert kwargs["env"]["INSTABOX_API_KEY"] == "chave-fixture-instabox"
        assert kwargs["env"]["INSTABOX_API_URL"] == "https://instabox.invalid"
        assert all("segredo-fixture" not in arg for arg in cmd)
        assert all("chave-fixture-instabox" not in arg and "instabox.invalid" not in arg
                   for arg in cmd)
        if cmd[:2] == ["instabox", "push"]:
            assert not (Path(cmd[-2]) / ".npmrc").exists()
        if cmd[0] == "instabox" and cmd[1] == "exec" and "remotion render" in cmd[-1]:
            raise RuntimeError("render falhou")
        if cmd[0] == "instabox" and cmd[1] == "exec" and cmd[-1] == "nproc":
            return SimpleNamespace(returncode=0, stdout="16\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    monkeypatch.setattr(rex, "_sha256_package_lock", lambda: "lock")

    with pytest.raises(RuntimeError, match="render falhou"):
        rex.render_instabox(work, tmp_path / "raw.mp4", 60)

    render = next(c[-1] for c in chamadas if "remotion render" in c[-1])
    assert {"--codec=h264", "--pixel-format=yuv420p", "--crf=27"} <= set(shlex.split(render))
    assert ["instabox", "rm"] == next(
        c[:2] for c in chamadas if c[:2] == ["instabox", "rm"])


def test_instabox_solicita_remocao_mesmo_sem_confirmacao_da_criacao(tmp_path, monkeypatch):
    def rodar(cmd, **kwargs):
        if cmd[:2] == ["instabox", "create"]:
            provisionadas.add(cmd[3])
            raise RuntimeError("resposta da criação perdida")
        assert cmd[:2] == ["instabox", "rm"]
        if "--no-wait" not in cmd:
            raise RuntimeError("resposta da remoção perdida")
        provisionadas.remove(cmd[2])

    provisionadas = set()
    monkeypatch.setattr(rex, "rodar_comando", rodar)
    with pytest.raises(RuntimeError, match="resposta da criação perdida"):
        rex.render_instabox(tmp_path, tmp_path / "raw.mp4", 60)
    assert provisionadas == set()


def test_instabox_render_usa_job_para_passar_do_limite_de_600s(monkeypatch):
    chamadas: list[list[str]] = []

    def fake_rodar(cmd, **kwargs):
        chamadas.append(list(cmd))
        if cmd[:2] == ["instabox", "exec"]:
            return SimpleNamespace(
                returncode=0, stdout='{"jobId": "job-1", "pid": 42}', stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    rex._ib_render("sbx", "npx remotion render x", {"PATH": "/bin"}, timeout_s=1800)

    assert chamadas[0][:3] == ["instabox", "exec", "--background"]
    espera = chamadas[1]
    assert espera[:4] == ["instabox", "jobs", "wait", "sbx"]
    assert "job-1" in espera
    assert "1800s" in espera


def test_instabox_erro_inclui_saida_do_job(monkeypatch):
    chamadas: list[tuple[list[str], bool]] = []

    def fake_rodar(cmd, **kwargs):
        chamadas.append((list(cmd), kwargs.get("check", True)))
        if cmd[:2] == ["instabox", "exec"]:
            return SimpleNamespace(
                returncode=0, stdout='{"jobId": "job-9", "pid": 7}', stderr="")
        if cmd[:3] == ["instabox", "jobs", "wait"]:
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        if cmd[:3] == ["instabox", "jobs", "logs"]:
            return SimpleNamespace(
                returncode=0, stdout="Error: boom no render\nat Episode.tsx:12", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    comando = "cd dramaMuse-remotion && npx --no-install remotion render src/index.ts"
    with pytest.raises(RuntimeError) as excinfo:
        rex._ib_render("sbx", comando, {"PATH": "/bin"}, timeout_s=1800)

    mensagem = str(excinfo.value)
    assert "render Remotion na sandbox falhou (1)" in mensagem
    assert comando in mensagem
    assert "Error: boom no render" in mensagem
    # `jobs wait` nao levanta: a falha vira mensagem com o log do job
    espera = next(c for c, _ in chamadas if c[:3] == ["instabox", "jobs", "wait"])
    assert espera[:4] == ["instabox", "jobs", "wait", "sbx"]
    assert any(chk is False for c, chk in chamadas if c[:3] == ["instabox", "jobs", "wait"])
    assert any(c[:3] == ["instabox", "jobs", "logs"] for c, _ in chamadas)


def test_rodar_falha_traz_comando_e_ultimas_linhas(monkeypatch):
    def fake_run(*args, **kwargs):
        return SimpleNamespace(returncode=3, stdout="linha\n" * 100, stderr="erro final")

    monkeypatch.setattr(rex.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError) as excinfo:
        rex.rodar_comando(["npm", "ci"], timeout=5, o_que="teste de falha")

    mensagem = str(excinfo.value)
    assert "teste de falha falhou (3)" in mensagem
    assert "npm ci" in mensagem
    assert "erro final" in mensagem
    assert "linhas omitidas" in mensagem
    assert len(mensagem.splitlines()) <= 42


def test_cmd_render_usa_no_install():
    cmd = rex._cmd_render(4, "out/raw.mp4")
    assert cmd[:4] == ["npx", "--no-install", "remotion", "render"]
    # os padrões são o render do T1 (nenhuma mudança de comando)
    assert cmd[4:6] == ["src/index.ts", "DramaMuseEpisode"]


def test_cmd_render_t2_usa_composicao_do_piloto():
    cmd = rex._cmd_render(
        2, "out/t2.mp4", entry="src/piloto/index.ts",
        composicao="PilotoRecortes", props="public/piloto/props.json")
    assert cmd[4:6] == ["src/piloto/index.ts", "PilotoRecortes"]
    assert "--props=public/piloto/props.json" in cmd


def test_render_pc_isola_e_limpa_cada_tentativa(tmp_path, monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/ssh-fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "segredo-fixture")
    saida = tmp_path / "remotion_raw.mp4"
    work = tmp_path / "ws"
    work.mkdir()
    chamadas: list[list[str]] = []

    def fake_rodar(cmd, **kwargs):
        assert kwargs["env"]["SSH_AUTH_SOCK"] == "/tmp/ssh-fixture"
        assert "OPENAI_API_KEY" not in kwargs["env"]
        if cmd[0] == "ssh":
            assert "-a" in cmd
            cmd = _sem_invocador_remoto(cmd)
        chamadas.append(list(cmd))
        if cmd[0] == "ssh":
            if cmd[-1] == "nproc":
                return SimpleNamespace(returncode=0, stdout="8\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if cmd[0] == "rsync" and cmd[-1] == str(saida):
            saida.write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    monkeypatch.setattr(rex, "_sha256_package_lock", lambda: "lock")
    rex.render_pc(work, saida, 60)
    rex.render_pc(work, saida, 60)

    envios = [c for c in chamadas if c[0] == "rsync" and "--relative" in c]
    ids = [c[-1].rstrip("/").rsplit("/", 1)[-1] for c in envios]
    assert len(set(ids)) == 2
    assert all(".*" in c for c in envios)
    for id_ in ids:
        assert any("remotion render" in c[-1] and id_ in c[-1] for c in chamadas)
        assert any(c[-1].startswith("rm -rf -- ") and c[-1].endswith(id_) for c in chamadas)


def test_render_pc_concorrencia_e_metade_dos_nucleos(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_CRF", raising=False)
    monkeypatch.setenv("MINIMAX_API_KEY", "segredo-fixture")
    saida = tmp_path / "remotion_raw.mp4"
    work = tmp_path / "ws"
    work.mkdir()
    chamadas: list[tuple[list[str], dict[str, str]]] = []

    def fake_rodar(cmd, **kwargs):
        if cmd[0] == "ssh":
            cmd = _sem_invocador_remoto(cmd)
        chamadas.append((list(cmd), dict(kwargs.get("env") or {})))
        if cmd[0] == "ssh":
            if cmd[-1] == "nproc":
                return SimpleNamespace(returncode=0, stdout="8\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="lock", stderr="")
        if cmd[0] == "rsync" and cmd[-1] == str(saida):
            saida.write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    monkeypatch.setattr(rex, "_sha256_package_lock", lambda: "lock")

    assert rex.render_pc(work, saida, 60) == 4
    assert saida.is_file()
    render = next(c for c, _ in chamadas if "remotion render" in " ".join(c))
    assert "--concurrency=4" in " ".join(render)
    comando_render = " ".join(render)
    assert "--codec=h264" in comando_render
    assert "--pixel-format=yuv420p" in comando_render
    assert "--crf=23" in comando_render
    transferencias = [cmd for cmd, _ in chamadas if cmd[0] == "rsync"]
    assert len(transferencias) == 2
    ssh = next(cmd for cmd, _ in chamadas if cmd[0] == "ssh")
    assert ssh[ssh.index("-i") + 1] == "/root/.ssh/id_ed25519_omarchy"
    for comando in transferencias:
        assert shlex.split(comando[comando.index("-e") + 1]) == ssh[:-2]
    # a chave do M4 nunca vai em argumento nem em ambiente de comando remoto
    assert all("MINIMAX_API_KEY" not in env for _, env in chamadas)
    assert all("segredo-fixture" not in arg for cmd, _ in chamadas for arg in cmd)


def _fake_render_pc(monkeypatch, tmp_path, saida, *, probe="", existe=True, render_out="",
                    carimbo="lock"):
    """Substitui SSH e rsync no caminho do PC."""
    work = tmp_path / "ws"
    work.mkdir(exist_ok=True)
    chamadas: list[list[str]] = []

    def fake_rodar(cmd, **kwargs):
        if cmd[0] == "ssh":
            cmd = _sem_invocador_remoto(cmd)
        chamadas.append(list(cmd))
        if cmd[0] == "ssh":
            ultimo = cmd[-1]
            if ultimo == "nproc":
                return SimpleNamespace(returncode=0, stdout="8\n", stderr="")
            if ultimo.endswith(rex.PC_BROWSER_PROBE):
                return SimpleNamespace(returncode=0, stdout=probe, stderr="")
            if "test -s" in ultimo:
                return SimpleNamespace(
                    returncode=0 if existe else 1, stdout="", stderr="")
            if "remotion render" in ultimo:
                return SimpleNamespace(returncode=0, stdout=render_out, stderr="")
            return SimpleNamespace(returncode=0, stdout=carimbo, stderr="")
        if cmd[0] == "rsync" and cmd[-1] == str(saida):
            saida.write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    monkeypatch.setattr(rex, "_sha256_package_lock", lambda: "lock")
    return work, chamadas


def test_render_pc_acha_browser_e_passa_a_flag_so_no_pc(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(
        monkeypatch, tmp_path, saida, probe="/usr/bin/chromium\n")

    assert rex.render_pc(work, saida, 60) == 4
    render = next(c[-1] for c in chamadas if c[0] == "ssh" and "remotion render" in c[-1])
    assert "--browser-executable=/usr/bin/chromium" in render

    # a descoberta acontece antes do render
    indice_probe = next(
        i for i, c in enumerate(chamadas)
        if c[0] == "ssh" and c[-1].endswith(rex.PC_BROWSER_PROBE))
    indice_render = next(
        i for i, c in enumerate(chamadas)
        if c[0] == "ssh" and "remotion render" in c[-1])
    assert indice_probe < indice_render

    # headless shell e do PC; local e instabox seguem sem a flag
    assert "--browser-executable" not in " ".join(rex._cmd_render(2, "out/x.mp4"))


def test_render_pc_headless_shell_nao_passa_a_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(
        monkeypatch, tmp_path, saida, probe="headless\n")

    rex.render_pc(work, saida, 60)
    render = next(c[-1] for c in chamadas if c[0] == "ssh" and "remotion render" in c[-1])
    assert "--browser-executable" not in render
    # o script unico ja decide tudo: nada de um segundo probe no PC
    assert all(c[-1] != rex.PC_BROWSER_PROBE for c in chamadas if c[0] == "ssh")


def test_render_pc_env_sobrescreve_browser(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_REMOTION_PC_BROWSER", "/opt/google/chrome")
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(monkeypatch, tmp_path, saida, probe="")

    rex.render_pc(work, saida, 60)
    render = next(c[-1] for c in chamadas if c[0] == "ssh" and "remotion render" in c[-1])
    assert "--browser-executable=/opt/google/chrome" in render
    assert all(not c[-1].endswith(rex.PC_BROWSER_PROBE) for c in chamadas if c[0] == "ssh")


def test_render_pc_sem_browser_nao_passa_a_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(monkeypatch, tmp_path, saida, probe="")

    rex.render_pc(work, saida, 60)
    render = next(c[-1] for c in chamadas if c[0] == "ssh" and "remotion render" in c[-1])
    assert "--browser-executable" not in render


# --- trabalho pesado no PC dentro da slice de agentes ----------------------

def test_render_pc_roda_o_render_na_slice_dos_agentes(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(monkeypatch, tmp_path, saida, probe="headless\n")

    assert rex.render_pc(work, saida, 60) == 4
    render = next(c[-1] for c in chamadas if c[0] == "ssh" and "remotion render" in c[-1])
    assert "systemd-run --user --scope" in render
    assert "--no-ask-password" in render
    assert "--slice=agentes-render.slice" in render
    assert "nice -n 15" in render
    assert "timeout -k 10s 60s" in render
    assert "--no-ask-password" in rex.PROBE_SLICE_PC
    # o teste de `systemd-run --user` roda antes de qualquer trabalho pesado
    indices = {i for i, c in enumerate(chamadas) if c[-1] == rex.PROBE_SLICE_PC}
    assert indices
    assert min(indices) < next(
        i for i, c in enumerate(chamadas) if "remotion render" in c[-1])


def test_npm_ci_no_pc_roda_na_slice(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(
        monkeypatch, tmp_path, saida, probe="headless\n", carimbo="")

    rex.render_pc(work, saida, 60)
    npm = next(c[-1] for c in chamadas if c[0] == "ssh" and "npm ci" in c[-1])
    assert rex.SYSTEMD_RUN_PC in npm
    assert "nice -n 15" in npm


@pytest.mark.parametrize(("nproc", "esperado"), [(32, 4), (16, 4), (8, 4), (2, 2)])
def test_render_pc_limita_concorrencia_a_quatro(tmp_path, monkeypatch, nproc, esperado):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work = tmp_path / "ws"
    work.mkdir()

    def fake_rodar(cmd, **kwargs):
        if cmd[0] == "ssh":
            cmd = _sem_invocador_remoto(cmd)
        if cmd[0] == "ssh":
            if cmd[-1] == "nproc":
                return SimpleNamespace(returncode=0, stdout=f"{nproc}\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="lock", stderr="")
        if cmd[0] == "rsync" and cmd[-1] == str(saida):
            saida.write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)
    monkeypatch.setattr(rex, "_sha256_package_lock", lambda: "lock")

    assert rex.render_pc(work, saida, 60) == esperado
    assert esperado <= 4


def test_render_pc_sem_systemd_run_cai_para_o_proximo_executor(tmp_path, monkeypatch, capsys):
    saida = tmp_path / "remotion_raw.mp4"
    work = tmp_path / "ws"
    work.mkdir()
    tentados: list[str] = []

    def fake_rodar(cmd, **kwargs):
        if cmd[0] != "ssh":
            raise AssertionError(f"nada deveria sair do PC: {cmd[0]}")
        comando = shlex.split(cmd[-1])[-1]
        if comando == rex.PROBE_SLICE_PC:
            return SimpleNamespace(
                returncode=1, stdout="",
                stderr="Failed to connect to bus: No such file or directory")
        if comando.startswith("rm -rf -- "):
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"o render no PC nao deveria seguir: {comando}")

    monkeypatch.setattr(rex, "rodar_comando", fake_rodar)

    def _instabox_ok(work_dir, destino, timeout_s):
        tentados.append("instabox")
        destino.write_bytes(b"mp4")
        return 2

    monkeypatch.setitem(rex._EXECUTORES, "instabox", _instabox_ok)

    meta = rex.executar_render(
        work, saida, timeout_s=60, env={"DRAMAMUSE_REMOTION_INSTABOX": "1"},
        pc_ligado_fn=lambda: True, instabox_fn=lambda: True,
    )
    assert tentados == ["instabox"]
    assert meta["render_executor"] == "instabox"
    assert meta["render_concurrency"] == 2
    assert "systemd-run --user nao funciona no PC" in capsys.readouterr().out


def test_comando_em_slice_preserva_bus_e_timeout_encerra_filho(tmp_path):
    bp = tmp_path / "bin"
    bp.mkdir()
    for nome in ("nice", "timeout", "sleep", "mkdir"):
        (bp / nome).symlink_to(shutil.which(nome))
    sr = bp / "systemd-run"
    sr.write_text(
        '#!/bin/sh\n'
        '[ -n "$XDG_RUNTIME_DIR" ] && [ -n "$DBUS_SESSION_BUS_ADDRESS" ] || exit 91\n'
        'while [ "$#" -gt 0 ]; do [ "$1" = nice ] && exec "$@"; shift; done; exit 92\n',
        encoding="utf-8",
    )
    sr.chmod(0o755)
    home = tmp_path / "home com espaco"
    (home / "ws").mkdir(parents=True)
    dentro = 'cd "$HOME/ws" && mkdir -p out && timeout -k 1s 1s sleep 10'
    proc = subprocess.run(
        ["/bin/sh", "-c", rex._script_isolado(rex.comando_em_slice(dentro))],
        env={"PATH": str(bp), "HOME": str(home), "XDG_RUNTIME_DIR": "/run/user/1000",
             "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"},
        capture_output=True, text=True, timeout=10,
    )
    assert proc.returncode == 124, proc.stderr
    assert (home / "ws" / "out").is_dir()


# --- script do navegador no PC (roda o shell de verdade, sem rede) ----------

def _script_pc(raiz: Path, tmp_path: Path, ferramentas=(), npx: str = "") -> str:
    """Executa o shell do PC com PATH controlado e devolve o stdout."""
    bp = tmp_path / "bin"
    bp.mkdir(exist_ok=True)
    # `systemd-run` de mentira: ignora as opcoes e roda o `/bin/bash -c` do fim.
    systemd_run = bp / "systemd-run"
    systemd_run.write_text(
        "#!/bin/sh\n"
        "while [ \"$#\" -gt 0 ]; do\n"
        "  case \"$1\" in\n"
        "    /bin/bash) shift; exec /bin/bash \"$@\";;\n"
        "    *) shift;;\n"
        "  esac\n"
        "done\n"
        "exit 1\n",
        encoding="utf-8",
    )
    systemd_run.chmod(0o755)
    for nome in ferramentas:
        alvo = shutil.which(nome)
        assert alvo, f"{nome} nao esta no sistema"
        if not (bp / nome).exists():
            (bp / nome).symlink_to(alvo)
    if npx:
        (bp / "npx").write_text(npx, encoding="utf-8")
        (bp / "npx").chmod(0o755)
    proc = subprocess.run(
        [shutil.which("bash") or "/bin/bash", "-c",
         rex.script_navegador_pc(shlex.quote(str(raiz)))],
        capture_output=True, text=True, env={"PATH": str(bp), "HOME": str(tmp_path)},
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _binario_headless(raiz: Path) -> Path:
    binario = raiz / rex.PC_HEADLESS_BIN_REL
    binario.parent.mkdir(parents=True, exist_ok=True)
    binario.write_text("#!/bin/sh\n", encoding="utf-8")
    binario.chmod(0o755)
    return binario


def _zip_headless(raiz: Path) -> Path:
    zip_ = raiz / rex.PC_HEADLESS_ZIP_REL
    zip_.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_, "w") as z:
        z.writestr("chrome-headless-shell-linux64/chrome-headless-shell", "#!/bin/sh\n")
    return zip_


NPX_QUE_MARCA = "#!/bin/sh\nprintf '%s' \"$*\" > ../.npx-rodou\n"


def test_script_pc_usa_headless_quando_binario_existe(tmp_path):
    raiz = tmp_path / "ws"
    _binario_headless(raiz)
    # o zip pode estar quebrado; o binario bom e que decide
    _zip_headless(raiz)

    assert _script_pc(raiz, tmp_path, npx=NPX_QUE_MARCA) == "headless\n"
    assert not (tmp_path / ".npx-rodou").exists()


def test_script_pc_extrai_o_zip_e_nao_usa_o_navegador_do_sistema(tmp_path):
    raiz = tmp_path / "ws"
    zip_ = _zip_headless(raiz)

    saida = _script_pc(raiz, tmp_path, ("mkdir", "unzip", "chmod"),
                       npx=NPX_QUE_MARCA)

    assert saida == "headless\n"
    # `remotion browser ensure` roda antes da extracao
    assert (tmp_path / ".npx-rodou").read_text(encoding="utf-8").endswith(
        "browser ensure")
    binario = raiz / rex.PC_HEADLESS_BIN_REL
    assert binario.is_file()
    assert binario.stat().st_mode & 0o111
    # a extracao manual e a que havia dado certo no PC
    script = rex.script_navegador_pc('"$HOME/x"')
    assert "unzip -oq" in script and "bsdtar -xf" in script
    assert "chmod +x" in script
    # o `remotion browser ensure` tambem passa pela slice dos agentes
    assert "systemd-run --user --scope" in script
    assert "--slice=agentes-render.slice" in script
    assert zip_.is_file()


def test_script_pc_sem_headless_e_sem_zip_cai_no_navegador_do_sistema(tmp_path):
    raiz = tmp_path / "ws"
    raiz.mkdir()

    assert _script_pc(raiz, tmp_path, npx=NPX_QUE_MARCA) == ""
    # descompactador nao entra na jogada quando o zip nao existe
    assert not (raiz / rex.PC_HEADLESS_DIR_REL).exists()


def test_script_pc_sem_headless_imprime_o_navegador_do_sistema(tmp_path):
    raiz = tmp_path / "ws"
    raiz.mkdir()
    bp = tmp_path / "bin"
    bp.mkdir()
    chromium = bp / "chromium"
    chromium.write_text("#!/bin/sh\n", encoding="utf-8")
    chromium.chmod(0o755)

    assert _script_pc(raiz, tmp_path, npx=NPX_QUE_MARCA) == f"{chromium}\n"


def test_render_pc_sem_mp4_no_remoto_levanta_erro_claro(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_REMOTION_PC_BROWSER", raising=False)
    saida = tmp_path / "remotion_raw.mp4"
    work, chamadas = _fake_render_pc(
        monkeypatch, tmp_path, saida, existe=False,
        render_out="Error: should have downloaded browser\n"
                   "Error: No browser found for rendering frames",
    )

    with pytest.raises(RuntimeError, match="render no PC terminou sem gerar o mp4") as excinfo:
        rex.render_pc(work, saida, 60)
    assert "No browser found for rendering frames" in str(excinfo.value)
    assert not saida.exists()
    # o `test -s` roda antes do rsync do mp4
    assert any(c[0] == "ssh" and "test -s" in c[-1] for c in chamadas)
    assert not any(c[0] == "rsync" and c[-1] == str(saida) for c in chamadas)


def test_render_local_aplica_crf(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_REMOTION_CRF", "25")
    saida = tmp_path / "raw.mp4"
    chamadas = []

    def render(cmd, **kwargs):
        chamadas.append(cmd)
        saida.write_bytes(b"mp4")

    monkeypatch.setattr(rex, "rodar_comando", render)
    rex.render_local(tmp_path, saida, 60)
    assert {"--codec=h264", "--pixel-format=yuv420p", "--crf=25"} <= set(chamadas[0])


@pytest.mark.parametrize("tamanho", [90_000_000, 90_000_001])
def test_finalizar_mp4_limita_tamanho_apos_mix(tmp_path, monkeypatch, tamanho):
    destino = tmp_path / "short.mp4"

    def mix(cmd, **kwargs):
        with Path(cmd[-1]).open("wb") as mp4:
            mp4.truncate(tamanho)
        return _run_fake()

    monkeypatch.setattr(remotion_m4.subprocess, "run", mix)
    if tamanho > 90_000_000:
        with pytest.raises(RuntimeError, match="90000001 bytes.*90 MB"):
            remotion_m4.finalizar_mp4_com_audio("raw.mp4", destino, total_s=2)
        assert not destino.exists()
    else:
        remotion_m4.finalizar_mp4_com_audio("raw.mp4", destino, total_s=2)
        assert destino.stat().st_size == tamanho
    assert list(tmp_path.glob("*.tmp.mp4")) == []


_TSX_VALIDO_M4 = (
    "```tsx\nexport const Episode: React.FC = () => {\n"
    + "  // preenche o piso de tamanho do TSX exigido pelo renderer\n" * 6
    + "  return null;\n};\n```"
)


@pytest.mark.parametrize(
    ("invalidas", "falhas_tsc"), [(0, 0), (1, 1), (3, 0), (0, 3)],
)
def test_montar_remotion_m4_grava_executor_do_render(tmp_path, monkeypatch, invalidas, falhas_tsc):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    imagens = []
    for i in range(2):
        p = pasta / f"imagem-{i + 1:02d}.png"
        Image.new("RGB", (96, 96), (20, 10, 8)).save(p)
        imagens.append(str(p))
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "a"}, {"fala": "b"}]}

    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "llm")
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))
    respostas = ["<think>raciocinio cortado"] * invalidas + [_TSX_VALIDO_M4] * (falhas_tsc + 1)
    limites = []
    resultados_tsc = iter([1] * falhas_tsc + [0, 0])

    def responder(mensagens, key, *, max_tokens, temperature=0.4):
        indice = len(limites)
        limites.append(max_tokens)
        if 0 < indice <= invalidas + falhas_tsc and indice < 3:
            assert "Do not include reasoning." in mensagens[-1]["content"]
        bruto = respostas[indice] if indice < invalidas + falhas_tsc + 1 else "OK. Looks clean."
        return bruto, {"estimated_cost_usd": 0.0, "finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", responder)
    monkeypatch.setattr(remotion_m4, "_carregar_ou_gerar_plano",
                        lambda *a, **k: (_plano_valido(), None))
    monkeypatch.setattr(remotion_m4, "preparar_assets_plano_visual",
                        lambda *a, **k: ([{"id": "sujeito_0", "kind": "cutout",
                                           "file": "assets/sujeito_0.png",
                                           "w": 10, "h": 10}], 0))
    monkeypatch.setattr(remotion_m4, "_rodar_tsc", lambda work: SimpleNamespace(
        returncode=next(resultados_tsc), stdout="diagnostico", stderr=""))
    monkeypatch.setattr(remotion_m4, "_revisao_ligada", lambda: True)
    monkeypatch.setattr(remotion_m4, "_renderizar_stills", lambda *args: [Path(imagens[0])] * 4)
    monkeypatch.setattr(remotion_m4, "gerar_sfx_procedurais", lambda *a, **k: None)
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)

    def _render(work_dir, saida, *args, **kwargs):
        saida.write_bytes(b"raw")
        return {"render_executor": "pc", "render_duracao_s": 12.5,
                "render_concurrency": 14}

    monkeypatch.setattr(rex, "executar_render", _render)

    def _finaliza(origem, destino, **kwargs):
        open(destino, "wb").write(b"mp4")
        return destino

    monkeypatch.setattr(remotion_m4, "finalizar_mp4_com_audio", _finaliza)

    args = (str(pasta), roteiro, imagens, str(audio), str(srt), str(pasta / "short.mp4"))
    if invalidas + falhas_tsc == 3:
        meta = remotion_m4.montar_remotion_m4(*args, duracao_s=2.0)
        assert limites == [24000, 24000, 24000]
        assert meta["renderer"] == "remotion_m4"
        assert meta["remotion_modo"] == "deterministico_fallback"
        assert "falhou apos 3 tentativas" in meta["remotion_fallback_motivo"]
        assert (pasta / "remotion_episode.tsx").is_file()
        total = 3
    else:
        meta = remotion_m4.montar_remotion_m4(*args, duracao_s=2.0)
        total = invalidas + falhas_tsc + 1
        assert limites == [24000] * total + [12000]
        assert meta["renderer"] == "remotion_m4"
        assert meta["remotion_modo"] == "llm"
        assert meta["render_executor"] == "pc"
        assert meta["render_duracao_s"] == 12.5
        assert meta["m4_usage"][-1]["finish_reason"] == "stop"
        assert (pasta / "remotion_episode.tsx").is_file()
        assert (pasta / "remotion_m4_raw-revisao_visual-1.txt").read_text() == "OK. Looks clean."

    assert (pasta / "remotion_m4_raw-geracao-1.txt").read_text() == respostas[0]
    for numero in range(1, total):
        assert (pasta / f"remotion_m4_raw-correcao-{numero}.txt").read_text() == respostas[numero]


@pytest.mark.parametrize("modo", ["deterministico", "llm"])
def test_render_remotion_classifica_todo_arquivo_que_escreve_na_pasta(tmp_path, monkeypatch, modo):
    """Invalida o render e confere a remoção dos artefatos e a retenção dos diagnósticos."""
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    imagens = []
    for i in range(2):
        p = pasta / f"imagem-{i + 1:02d}.png"
        Image.new("RGB", (96, 96), (20, 10, 8)).save(p)
        imagens.append(str(p))
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "a"}, {"fala": "b"}]}
    # Insumos das etapas anteriores nao contam como arquivos do render.
    antes = {p.name for p in pasta.iterdir()}

    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", modo)
    monkeypatch.setenv("DRAMAMUSE_RECORTES_PROVEDOR", "minimax")
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)
    monkeypatch.setattr(remotion_m4, "_revisao_ligada", lambda: modo == "llm")
    monkeypatch.setattr(remotion_m4, "_renderizar_stills", lambda *args: [Path(imagens[0])] * 4)
    monkeypatch.setattr(remotion_m4, "gerar_sfx_procedurais", lambda *a, **k: None)
    resultados_tsc = iter([1, 0] if modo == "llm" else [0])
    monkeypatch.setattr(remotion_m4, "_rodar_tsc", lambda work: SimpleNamespace(
        returncode=next(resultados_tsc), stdout="diagnostico", stderr=""))

    respostas = {
        "plano_visual-1": "<think>raciocinio cortado",
        "plano_visual-2": json.dumps(_plano_valido(360)),
    }
    if modo == "llm":
        respostas.update({
            "geracao-1": _TSX_VALIDO_M4,
            "correcao-1": _TSX_VALIDO_M4,
            "revisao_visual-1": "OK. Looks clean.",
        })
    respostas_m4 = iter(respostas.values())
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", lambda *a, **k: (
        next(respostas_m4), {"estimated_cost_usd": 0.0, "finish_reason": "stop"},
    ))

    def _gerar(prompt, destino, aspect):
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", _gerar)

    def _render(work_dir, saida, *args, **kwargs):
        saida.write_bytes(b"raw")
        return {"render_executor": "pc", "render_duracao_s": 1.0,
                "render_concurrency": 2}

    monkeypatch.setattr(rex, "executar_render", _render)

    def _finaliza(origem, destino, **kwargs):
        open(destino, "wb").write(b"mp4")
        return destino

    monkeypatch.setattr(remotion_m4, "finalizar_mp4_com_audio", _finaliza)

    meta = remotion_m4.montar_remotion_m4(
        str(pasta), roteiro, imagens, str(audio), str(srt),
        str(pasta / "short.mp4"), duracao_s=12.0,
    )
    assert meta["remotion_modo"] == modo

    novos = {p.name for p in pasta.iterdir()} - antes
    artefatos_render = {"short.mp4", "plano_visual.json", "remotion_episode.tsx"}
    assert artefatos_render <= novos
    for padrao in ("recorte-*.png", "fundo-*.png"):
        imagens_render = fnmatch.filter(novos, padrao)
        assert imagens_render, f"o render não gerou {padrao}"
        artefatos_render.update(imagens_render)
    padroes = (*recuperacao.ARTEFATOS["render"],
               *recuperacao.APAGAR_AO_INVALIDAR["render"],
               *recuperacao.DIAGNOSTICO_RENDER)
    for nome in sorted(novos):
        if any(fnmatch.fnmatch(nome, padrao) for padrao in padroes):
            continue
        pytest.fail(
            f"{nome} foi escrito pelo render mas não está classificado: adicione "
            "o padrão em recuperacao.APAGAR_AO_INVALIDAR['render'] (se a retomada "
            "pode lê-lo) ou em recuperacao.DIAGNOSTICO_RENDER (se é só registro)"
        )

    diagnosticos = {
        nome for nome in novos
        if any(fnmatch.fnmatch(nome, padrao) for padrao in recuperacao.DIAGNOSTICO_RENDER)
    }
    for etapa, bruto in respostas.items():
        nome = f"remotion_m4_raw-{etapa}.txt"
        assert nome in diagnosticos
        assert (pasta / nome).read_text(encoding="utf-8") == bruto

    recuperacao.invalidar_dependentes(str(pasta), "imagens", recuperacao.novo())

    restantes = {p.name for p in pasta.iterdir()}
    assert artefatos_render.isdisjoint(restantes), (
        f"artefatos do render sobreviveram à invalidação: {sorted(artefatos_render & restantes)}"
    )
    assert restantes == antes | diagnosticos
    for etapa, bruto in respostas.items():
        assert (pasta / f"remotion_m4_raw-{etapa}.txt").read_text(encoding="utf-8") == bruto


def test_resumo_api_horror_kit_enxuga_codigo_e_preserva_todas_as_exports():
    codigo = (remotion_m4.KIT_DIR / "src/components/HorrorKit.tsx").read_text(encoding="utf-8")
    resumo = remotion_m4._resumo_api_horror_kit(codigo)

    assert len(codigo) > 25_000
    # Rodada 4: o kit ganhou a cobertura do fundo e as guardas de cartao.
    # Rodada 8: o corte de espelho acrescentou ~20 caracteres ao resumo.
    # O `from="none"` do corte seco documentado nas props soma ~170.
    assert 1_500 <= len(resumo) <= 6_800
    for simbolo in (
        "export type Palette",
        "export const CUTOUT_Z_MAX = 20;",
        "export const STAMP_BAND_TOP = 250;",
        "export const limitar =",
        "export type FaixaDoCarimbo",
        "export function faixaDoCarimbo(",
        "export function posicaoDoRecorte(",
        "export function posicaoVerticalDoRecorte(",
        "export function faixaDoTitulo(",
        "export function faixaDaLegenda(",
        "export const STAGE_TOP =",
        "export const Frame0Cover: React.FC<",
        "export const Stage: React.FC<",
        "export const CutoutSticker: React.FC<",
        "export const KineticTitle: React.FC<",
        "export const DocumentCard: React.FC<",
        "export const EvidenceTag: React.FC<",
        "export const ChalkStamp: React.FC<",
        "export const SoundBurst: React.FC<",
        "export const EVIDENCE_TAG_Z = 24;",
        "export const SOUND_BURST_Z = 26;",
        "export type ExplainerGraphicType",
        "export const ExplainerGraphic: React.FC<",
        "export const ImpactFlash: React.FC<",
        "export type CaptionCue",
        "export const SyncedCaptions: React.FC<",
    ):
        assert simbolo in resumo, f"faltou {simbolo} no resumo da API"

    # Props essenciais e JSDoc curto preservados; implementacao JSX/SVG removida.
    for prop in ("bgImage?: string;", "shakeAtFrames?: number[];", "rotateDeg?: number;", "wipeFrame?: number;", "tipo: ExplainerGraphicType;", "atFrames: number[];"):
        assert prop in resumo
    assert "/** Caixa do carimbo inteira" in resumo
    assert "radial-gradient" not in resumo
    assert "@font-face" not in resumo
    assert "<svg" not in resumo


def test_resumo_api_horror_kit_suporta_interface_e_objeto_exportado():
    amostra = (
        "/** Config de tema. */\n"
        "export interface TemaConfig {\n"
        "  cor: string;\n"
        "  ativo?: boolean;\n"
        "}\n\n"
        "export const CORES = {\n"
        "  noir: '#09090D',\n"
        "  paper: '#1E1914',\n"
        "  crimson: '#160507',\n"
        "  extra: '#000000',\n"
        "};\n\n"
        "const privado = 123;\n"
    )
    resumo = remotion_m4._resumo_api_horror_kit(amostra)
    assert "/** Config de tema. */\nexport interface TemaConfig {" in resumo
    assert "cor: string;" in resumo
    assert "export const CORES = { noir, paper, crimson, extra };" in resumo
    assert "privado" not in resumo


def test_montar_prompts_m4_injeta_resumo_da_api_do_horror_kit():
    codigo = (remotion_m4.KIT_DIR / "src/components/HorrorKit.tsx").read_text(encoding="utf-8")
    plano = _plano_valido()
    _, usr_prompt = remotion_m4._montar_prompts_m4(
        {"titulo": "Fixture", "cenas": [{"fala": "a"}]},
        [], [{"id": "sujeito_0", "kind": "cutout", "file": "assets/sujeito_0.png"}],
        plano, 360, codigo, False,
    )
    assert "export const CutoutSticker: React.FC<" in usr_prompt
    assert "radial-gradient" not in usr_prompt
    assert len(usr_prompt) < len(codigo)


def test_revisar_visual_redimensiona_stills_para_540x960_jpeg(tmp_path, monkeypatch):
    import base64
    import io

    work_dir = tmp_path / "work"
    work_dir.mkdir()
    pasta = tmp_path / "ep"
    pasta.mkdir()
    episode_tsx = work_dir / "Episode.tsx"
    episode_tsx.write_text("export const Episode = () => null;\n", encoding="utf-8")

    stills: list[Path] = []
    for i in range(4):
        p = work_dir / f"frame_{i}.png"
        Image.new("RGBA", (1080, 1920), (120, 20, 30, 255)).save(p, format="PNG")
        stills.append(p)

    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["mensagens"] = mensagens
        return "OK. Looks clean.", {"estimated_cost_usd": 0.0, "finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_renderizar_stills", lambda *a, **k: stills)
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)

    uso = remotion_m4._revisar_visual(work_dir, episode_tsx, "chave", 360, pasta)
    assert uso["etapa"] == "revisao_visual"
    assert uso["aplicou_correcao"] is False

    partes = capturado["mensagens"][0]["content"]
    imagens = [p["image_url"]["url"] for p in partes if p.get("type") == "image_url"]
    assert len(imagens) == 4
    for url in imagens:
        assert url.startswith("data:image/jpeg;base64,")
        raw = base64.b64decode(url.split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as im:
            assert im.format == "JPEG"
            assert im.size == (540, 960)


# --- modo deterministico ----------------------------------------------------

def test_remotion_modo_ativo_padrao_deterministico_e_llm_so_explicito(monkeypatch):
    # Rodada 6: "o modelo dirige, o kit executa" — o padrao de producao e o
    # deterministico; o `llm` so roda quando pedido explicitamente.
    monkeypatch.delenv("DRAMAMUSE_REMOTION_MODO", raising=False)
    assert remotion_m4.remotion_modo_ativo() == "deterministico"

    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "  DETERMINISTICO  ")
    assert remotion_m4.remotion_modo_ativo() == "deterministico"

    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "  LLM  ")
    assert remotion_m4.remotion_modo_ativo() == "llm"

    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "modo_inexistente")
    with pytest.raises(ValueError, match="DRAMAMUSE_REMOTION_MODO invalido"):
        remotion_m4.remotion_modo_ativo()


def test_montar_remotion_m4_modo_invalido_levanta_value_error(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "desconhecido")
    with pytest.raises(ValueError, match="DRAMAMUSE_REMOTION_MODO invalido"):
        remotion_m4.montar_remotion_m4(
            str(tmp_path),
            {"titulo": "X", "cenas": []},
            [],
            str(tmp_path / "narracao.mp3"),
            str(tmp_path / "legendas.srt"),
            str(tmp_path / "short.mp4"),
            duracao_s=2.0,
        )


def test_gerar_tsx_deterministico_cobre_composicoes_componentes_e_piloto(tmp_path):
    plano = _plano_valido(total_frames=360)
    assets = [
        {"id": f"sujeito_{i}", "kind": "cutout", "file": f"assets/sujeito_{i}.png", "w": 512, "h": 512}
        for i in range(5)
    ] + [
        {"id": "rua", "kind": "bg", "file": "assets/rua.png", "w": 1080, "h": 1920},
        {"id": "quarto", "kind": "bg", "file": "assets/quarto.png", "w": 1080, "h": 1920},
    ]

    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=360)

    assert 'import React from "react";' in tsx
    assert 'from "remotion"' in tsx
    assert 'from "./components/HorrorKit"' in tsx
    assert "export const Episode: React.FC = () => (" in tsx
    assert "sfx/" not in tsx
    assert "<Audio " not in tsx
    for componente in (
        "<Stage",
        "<KineticTitle",
        "<CutoutSticker",
        "<DocumentCard",
        "<ChalkStamp",
        "<ExplainerGraphic",
        "<ImpactFlash",
    ):
        assert componente in tsx, f"componente ausente no TSX deterministico: {componente}"
    assert 'bgImage={"assets/rua.png"}' in tsx
    assert 'bgImage={"assets/quarto.png"}' in tsx
    assert 'tipo="relogio"' in tsx
    assert 'rotulos={["midnight"]}' in tsx
    assert 'valor={"00:00"}' in tsx
    assert 'text={"NALE BA"}' in tsx
    assert 'quote={"the rule"}' in tsx
    # Finale repete a composicao do primeiro plano (regra 12), com escala hero.
    # FLIP puro (`continuous=true`) so entra quando o enquadramento nao muda;
    # o caminho dedicado esta em test_recorte_que_continua_anima_com_flip.
    assert "cameraFrames=" in tsx
    # Carimbo e documento aparecem depois dos cutouts da batida
    assert tsx.index("assets/sujeito_1.png") < tsx.index("<ChalkStamp")
    assert tsx.index("assets/sujeito_3.png") < tsx.index("<DocumentCard")

    # Tambem gera TSX limpo para o exemplo completo do piloto (com — e / nos documentos)
    piloto = remotion_m4._exemplo_piloto()
    tsx_piloto = remotion_m4.gerar_tsx_deterministico(
        piloto["plano"], [], total_frames=int(piloto["total_frames"]),
    )
    assert "export const Episode: React.FC = () => (" in tsx_piloto
    assert 'label={"GUARD RADIO"}' in tsx_piloto
    assert 'sublabel={"LAST TRANSMISSION"}' in tsx_piloto
    assert "<ChalkStamp" in tsx_piloto

    # Se o kit local tiver node_modules/tsc instalado, valida compilacao estrita
    # real. Inclui um TSX COM legendas e reenquadros (punch/lado/espelho): era o
    # caso que emitia `from="none"` fora da union do kit e quebrava o tsc.
    captions = [{
        "words": [
            {"text": f"p{indice}", "startFrame": frame, "endFrame": frame + 8}
            for indice, frame in enumerate(range(0, 600, 12))
        ],
    }]
    plano_reenquadro = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida(0, 240, "a"),
                _batida(240, 420, "a"),
                _batida(420, 600, "a"),
            ],
        }],
    }
    tsx_reenquadro = remotion_m4.gerar_tsx_deterministico(
        plano_reenquadro, [], total_frames=600, captions=captions,
    )
    assert 'from="none"' in tsx_reenquadro

    tsc_bin = remotion_m4.KIT_DIR / "node_modules/.bin/tsc"
    if tsc_bin.is_file():
        for nome, conteudo in (("padrao", tsx), ("reenquadro", tsx_reenquadro)):
            work_dir = tmp_path / f"tsc_check_{nome}"
            (work_dir / "src/components").mkdir(parents=True)
            for rel in ("package.json", "tsconfig.json", "src/index.ts", "src/components/HorrorKit.tsx"):
                shutil.copy2(remotion_m4.KIT_DIR / rel, work_dir / rel)
            (work_dir / "node_modules").symlink_to(remotion_m4.KIT_DIR / "node_modules")
            (work_dir / "src/captions.json").write_text("[]", encoding="utf-8")
            (work_dir / "src/Root.tsx").write_text(
                remotion_m4._root_tsx(600, tem_capa=True), encoding="utf-8",
            )
            (work_dir / "src/Episode.tsx").write_text(conteudo, encoding="utf-8")
            res = remotion_m4._rodar_tsc(work_dir)
            assert res.returncode == 0, (
                f"tsc falhou ({nome}):\n{res.stdout}\n{res.stderr}"
            )


def test_layout_solo_098_com_titulo_visivel_respeita_a_faixa_do_titulo():
    # Caixas reais de um episodio (702x868, bbox do alfa 8..694 x 8..860):
    # solo_close em escala hero da 0,98 do palco. Com o titulo visivel, a caixa
    # visivel tem de ficar abaixo de 360 + 24.
    dims = {"heroi": (702, 868)}
    alfa = {"heroi": (8 / 702, 8 / 868, 694 / 702, 860 / 868)}
    batida = {
        "inicio_frame": 0, "fim_frame": 45, "recorte": "heroi", "apoio": [],
        "escala": "hero", "entrada": "slam", "composicao": "solo_close",
    }
    topo = remotion_m4.FAIXA_CABECALHO_BASE + remotion_m4.FOLGA_TITULO_RECORTE
    com_titulo = remotion_m4._layout_batida(
        batida, {"heroi": "assets/heroi.png"}, indice_global=0, eh_fecho=False,
        dimensoes=dims, caixas_alfa=alfa, topo_minimo=topo,
    )
    principal = com_titulo[0]
    assert principal["y"] - principal["height"] / 2 >= topo

    sem_titulo = remotion_m4._layout_batida(
        batida, {"heroi": "assets/heroi.png"}, indice_global=0, eh_fecho=False,
        dimensoes=dims, caixas_alfa=alfa,
    )
    # Fora da janela do titulo o heroi continua com a presenca cheia.
    assert abs(principal["height"] - sem_titulo[0]["height"]) <= 1
    assert sem_titulo[0]["height"] >= 0.97 * (
        remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO
    )


def test_reserva_faixa_titulo_reduz_recorte_que_invadiria_o_cabecalho():
    stickers = [{"x": 540, "y": 500, "width": 600, "height": 1000, "zIndex": 12}]
    remotion_m4._reservar_faixa_titulo(stickers, 384.0)
    sticker = stickers[0]
    base = sticker["y"] + sticker["height"] / 2
    assert sticker["y"] - sticker["height"] / 2 >= 384.0
    # A base continua apoiada no chao do palco e a proporcao do desenho e mantida.
    assert base == pytest.approx(1000.0)
    assert sticker["width"] == pytest.approx(600 * sticker["height"] / 1000)


def test_horror_kit_fecha_a_caixa_do_carimbo_dentro_da_faixa():
    kit = (remotion_m4.KIT_DIR / "src/components/HorrorKit.tsx").read_text(encoding="utf-8")
    assert "const alturaTexto = faixa.fontSize * 0.98 * faixa.lines.length;" in kit
    assert "STAMP_BAND_BOTTOM - alturaTexto" in kit


def test_montar_remotion_m4_modo_deterministico_zero_chamadas_m4_tsx_e_revisao(
    tmp_path, monkeypatch,
):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    capa = pasta / "capa.jpg"
    Image.new("RGB", (96, 96), (20, 10, 8)).save(capa)
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,500\nhello dark world\n", encoding="utf-8")
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "a"}, {"fala": "b"}]}

    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "deterministico")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))

    chamadas_m4: list[dict] = []
    chamadas_revisao: list[str] = []
    chamadas_tsc: list[Path] = []

    def proibido_m4(*args, **kwargs):
        chamadas_m4.append({"args": args, "kwargs": kwargs})
        raise AssertionError("nao deve chamar _chamar_m4_api para TSX no modo deterministico")

    def proibido_revisao(*args, **kwargs):
        chamadas_revisao.append("chamado")
        raise AssertionError("nao deve chamar _revisar_visual no modo deterministico")

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", proibido_m4)
    monkeypatch.setattr(remotion_m4, "_revisar_visual", proibido_revisao)
    monkeypatch.setattr(remotion_m4, "_revisao_ligada", lambda: True)
    monkeypatch.setattr(
        remotion_m4,
        "_carregar_ou_gerar_plano",
        lambda *a, **k: (
            _plano_valido(total_frames=60),
            [{"etapa": "plano_visual", "estimated_cost_usd": 0.012}],
        ),
    )
    monkeypatch.setattr(
        remotion_m4,
        "preparar_assets_plano_visual",
        lambda *a, **k: (
            [
                {"id": f"sujeito_{i}", "kind": "cutout", "file": f"assets/sujeito_{i}.png", "w": 512, "h": 512}
                for i in range(5)
            ]
            + [{"id": "rua", "kind": "bg", "file": "assets/rua.png", "w": 1080, "h": 1920}],
            2,
        ),
    )
    monkeypatch.setattr(
        remotion_m4,
        "_rodar_tsc",
        lambda work: (
            chamadas_tsc.append(work),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        )[1],
    )
    monkeypatch.setattr(remotion_m4, "gerar_sfx_procedurais", lambda *a, **k: None)
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)

    def _render(work_dir, saida, *args, **kwargs):
        saida.write_bytes(b"raw")
        return {"render_executor": "pc", "render_duracao_s": 5.2}

    monkeypatch.setattr(rex, "executar_render", _render)
    monkeypatch.setattr(
        remotion_m4,
        "finalizar_mp4_com_audio",
        lambda origem, destino, **kwargs: (open(destino, "wb").write(b"mp4"), destino)[1],
    )

    meta = remotion_m4.montar_remotion_m4(
        str(pasta),
        roteiro,
        [str(capa)],
        str(audio),
        str(srt),
        str(pasta / "short.mp4"),
        capa=str(capa),
        duracao_s=2.0,
    )

    assert chamadas_m4 == []
    assert chamadas_revisao == []
    assert len(chamadas_tsc) == 1
    assert meta["renderer"] == "remotion_m4"
    assert meta["remotion_modo"] == "deterministico"
    assert meta["m4_usage"] == [{"etapa": "plano_visual", "estimated_cost_usd": 0.012}]
    assert meta["custo_m4_usd"] == 0.012
    assert meta["n_imagens_minimax"] == 2
    tsx_salvo = (pasta / "remotion_episode.tsx").read_text(encoding="utf-8")
    assert "export const Episode: React.FC = () => (" in tsx_salvo
    assert "<CutoutSticker" in tsx_salvo
    assert "<ExplainerGraphic" in tsx_salvo
    assert not (pasta / "remotion_m4_raw-geracao-1.txt").exists()
    assert not (pasta / "remotion_m4_raw-revisao_visual-1.txt").exists()
    root_tsx = (tmp_path / "remotion/src/Root.tsx").read_text(encoding="utf-8")
    assert '<Frame0Cover src="assets/capa.jpg" />' in root_tsx
    assert "<SyncedCaptions cues={captionsData} />" in root_tsx


def test_montar_remotion_m4_padrao_deterministico_usa_ass_alpha_e_fundo_do_vizinho(
    tmp_path, monkeypatch,
):
    """Caminho de producao (sem DRAMAMUSE_REMOTION_MODO): deterministico.

    Prova que o pipeline passa o `legendas.ass` (cues por palavra), entrega o
    `bbox_alpha` dos recortes ao kit e reaproveita o fundo do ato vizinho no ato
    paper — as regras das rodadas 1-5 chegam inteiras ao render de producao.
    """
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    capa = pasta / "capa.jpg"
    Image.new("RGB", (96, 96), (20, 10, 8)).save(capa)
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nhello dark world\n", encoding="utf-8",
    )
    (pasta / "legendas.ass").write_text(
        "[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Text\n"
        "Dialogue: 0,0:00:00.00,0:00:01.50,Default,{\\k50}hello "
        "{\\k50}dark {\\k50}world\n",
        encoding="utf-8",
    )
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "hello dark world"}]}

    monkeypatch.delenv("DRAMAMUSE_REMOTION_MODO", raising=False)
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("modo padrao deterministico nao chama o M4"),
    )
    monkeypatch.setattr(
        remotion_m4,
        "_carregar_ou_gerar_plano",
        lambda *a, **k: (_plano_valido(total_frames=360), None),
    )
    monkeypatch.setattr(
        remotion_m4,
        "preparar_assets_plano_visual",
        lambda *a, **k: (
            [
                {
                    "id": f"sujeito_{i}", "kind": "cutout",
                    "file": f"assets/sujeito_{i}.png", "w": 512, "h": 512,
                    "bbox_alpha": [8, 8, 504, 504],
                }
                for i in range(5)
            ]
            + [
                {"id": "rua", "kind": "bg", "file": "assets/rua.png", "w": 1080, "h": 1920},
                {"id": "quarto", "kind": "bg", "file": "assets/quarto.png", "w": 1080, "h": 1920},
            ],
            0,
        ),
    )
    monkeypatch.setattr(
        remotion_m4, "_rodar_tsc",
        lambda work: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(remotion_m4, "gerar_sfx_procedurais", lambda *a, **k: None)
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)

    def _render(work_dir, saida, *args, **kwargs):
        saida.write_bytes(b"raw")
        return {"render_executor": "pc", "render_duracao_s": 1.0}

    monkeypatch.setattr(rex, "executar_render", _render)
    monkeypatch.setattr(
        remotion_m4, "finalizar_mp4_com_audio",
        lambda origem, destino, **kwargs: (open(destino, "wb").write(b"mp4"), destino)[1],
    )

    meta = remotion_m4.montar_remotion_m4(
        str(pasta), roteiro, [str(capa)], str(audio), str(srt),
        str(pasta / "short.mp4"), capa=str(capa), duracao_s=12.0,
    )

    assert meta["remotion_modo"] == "deterministico"
    cues = json.loads((tmp_path / "remotion/src/captions.json").read_text(encoding="utf-8"))
    assert cues and all("words" in cue for cue in cues), "ASS nao chegou as cues"
    tsx = (pasta / "remotion_episode.tsx").read_text(encoding="utf-8")
    assert "alphaBox={" in tsx, "bbox_alpha nao chegou ao kit"
    # Ato paper sem fundo_id herda o fundo do vizinho (regra 4/12).
    assert tsx.count('bgImage={"assets/rua.png"}') >= 2
    assert not list(pasta.glob("remotion_m4_raw-geracao-*.txt"))


def test_verificar_render_remotion_aprova_modo_deterministico_sem_geracao_llm(tmp_path):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    (pasta / "remotion_episode.tsx").write_text(
        "export const Episode = () => null;\n", encoding="utf-8",
    )
    manifesto = {
        "perfil": EN_FOLCLORE.nome,
        "renderer": "remotion_m4",
        "remotion_modo": "deterministico",
        "m4_usage": [],
    }
    checagem = verificar._checar_render_remotion(str(pasta), manifesto)
    assert checagem.ok is True

    (pasta / "remotion_episode.tsx").unlink()
    sem_tsx = verificar._checar_render_remotion(str(pasta), manifesto)
    assert sem_tsx.ok is False


# --- xilogravura, provedor runware e fallback deterministico ----------------

def test_estilo_xilogravura_em_recorte_e_fundo():
    assert "woodcut" in remotion_m4.RECORTE_STYLE
    assert "woodcut" in remotion_m4.FUNDO_SUFIXO
    assert "not anime" in remotion_m4.AMEACA_SUFIXO_NEGATIVO


def test_recortar_sticker_remove_ilhas_de_poeira(tmp_path):
    origem = tmp_path / "bruto.png"
    destino = tmp_path / "sticker.png"
    img = Image.new("RGB", (400, 400), (255, 255, 255))
    for x in range(130, 270):
        for y in range(130, 270):
            img.putpixel((x, y), (25, 15, 10))
    for x in range(20, 26):
        for y in range(20, 26):
            img.putpixel((x, y), (25, 15, 10))
    img.save(origem)

    w, h = remotion_m4.recortar_sticker(origem, destino, borda_px=12)
    assert w < 220
    assert h < 220


def test_recortes_provedor_ativo_padrao_runware_minimax_e_invalido(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    assert remotion_m4.recortes_provedor_ativo() == "runware"

    monkeypatch.setenv("DRAMAMUSE_RECORTES_PROVEDOR", "  MINIMAX ")
    assert remotion_m4.recortes_provedor_ativo() == "minimax"

    monkeypatch.setenv("DRAMAMUSE_RECORTES_PROVEDOR", "dalle")
    with pytest.raises(ValueError):
        remotion_m4.recortes_provedor_ativo()


def test_tentar_gerar_imagem_usa_runware_com_fallback_minimax(
    tmp_path, monkeypatch,
):
    from dramamuse import minimax

    destino = tmp_path / "asset.png"
    chamadas: list[str] = []

    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_runware",
        lambda p, d, a: chamadas.append("runware"),
    )
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda p, d, a: chamadas.append("minimax"),
    )

    assert remotion_m4._tentar_gerar_imagem("p", destino, "1:1") is True
    assert chamadas == ["runware"]

    # Falha do Runware cai no MiniMax.
    chamadas.clear()

    def falha_runware(p, d, a):
        chamadas.append("runware")
        raise RuntimeError("runware fora")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", falha_runware)
    assert remotion_m4._tentar_gerar_imagem("p", destino, "1:1") is True
    assert chamadas == ["runware", "minimax"]

    # Provedor minimax explicitamente configurado pula o Runware.
    chamadas.clear()
    monkeypatch.setenv("DRAMAMUSE_RECORTES_PROVEDOR", "minimax")
    assert remotion_m4._tentar_gerar_imagem("p", destino, "1:1") is True
    assert chamadas == ["minimax"]


def test_tentar_gerar_imagem_sem_minimax_nao_cai_no_pago(tmp_path, monkeypatch):
    from dramamuse import minimax

    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    chamadas: list[str] = []

    def falha_runware(p, d, a, **k):
        chamadas.append("runware")
        raise RuntimeError("runware fora")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", falha_runware)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: chamadas.append("minimax"))
    destino = tmp_path / "asset.png"

    assert remotion_m4._tentar_gerar_imagem(
        "p", destino, "1:1", permitir_minimax=False) is False
    assert chamadas == ["runware"]
    assert not destino.exists()


def test_verificar_render_remotion_aprova_deterministico_fallback(tmp_path):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    (pasta / "remotion_episode.tsx").write_text(
        "export const Episode = () => null;\n", encoding="utf-8",
    )
    manifesto = {
        "perfil": EN_FOLCLORE.nome,
        "renderer": "remotion_m4",
        "remotion_modo": "deterministico_fallback",
        "m4_usage": [],
    }
    checagem = verificar._checar_render_remotion(str(pasta), manifesto)
    assert checagem.ok is True


# --- achados da revisao Neon: dimensoes Runware, sticker, fallback e manifesto ---

def test_gerar_imagem_runware_dimensoes_e_sem_chave(tmp_path, monkeypatch):
    from dramamuse import minimax

    chamadas: list[dict] = []

    def fake_runware(prompt, destino, **kwargs):
        chamadas.append({"prompt": prompt, "destino": destino, **kwargs})

    monkeypatch.setattr(minimax, "_gerar_runware", fake_runware)
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave-fixture",))
    monkeypatch.setenv("RUNWARE_MODEL", "runware:modelo-fixture")

    esperado = {"1:1": (1024, 1024), "3:4": (768, 1024), "9:16": (768, 1344)}
    for aspect in esperado:
        remotion_m4._gerar_imagem_runware(
            "prompt", tmp_path / f"{aspect.replace(':', '-')}.png", aspect,
        )
    assert len(chamadas) == len(esperado)
    for chamada, aspect in zip(chamadas, esperado, strict=True):
        largura, altura = esperado[aspect]
        assert chamada["width"] == largura, aspect
        assert chamada["height"] == altura, aspect
        assert chamada["model"] == "runware:modelo-fixture"
        assert chamada["key"] == ("chave-fixture",)

    # Sem chave a geracao Runware nao pode nem chegar na API.
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ())
    with pytest.raises(RuntimeError, match="RUNWARE_API_KEY"):
        remotion_m4._gerar_imagem_runware(
            "prompt", tmp_path / "sem-chave.png", "1:1")

    # `_tentar_gerar_imagem` com provedor runware e sem chave vai direto ao MiniMax.
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_runware",
        lambda *a, **k: pytest.fail("sem chave Runware nao podia ser chamado"),
    )
    usados: list[str] = []
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: usados.append("minimax"),
    )
    assert remotion_m4._tentar_gerar_imagem(
        "prompt", tmp_path / "asset.png", "1:1") is True
    assert usados == ["minimax"]


def test_recortar_sticker_preserva_parte_secundaria_legitima(tmp_path):
    origem = tmp_path / "bruto.png"
    destino = tmp_path / "sticker.png"
    img = Image.new("RGB", (400, 400), (255, 255, 255))
    for x in range(130, 270):
        for y in range(130, 270):
            img.putpixel((x, y), (25, 15, 10))
    # segunda parte legitima: 40x40 = 1600 px, acima do teto de 800 px
    for x in range(40, 80):
        for y in range(180, 220):
            img.putpixel((x, y), (25, 15, 10))
    # poeira: 6x6 = 36 px, muito abaixo do limiar
    for x in range(10, 16):
        for y in range(10, 16):
            img.putpixel((x, y), (25, 15, 10))
    img.save(origem)

    largura, altura = remotion_m4.recortar_sticker(origem, destino, borda_px=12)
    assert largura > 230, "a segunda parte legitima foi descartada"
    assert altura < 220, "a poeira continuou no sticker"
    with Image.open(destino) as im:
        assert im.mode == "RGBA"


def test_montar_remotion_m4_excecao_api_cai_em_deterministico_fallback_sem_usos(
    tmp_path, monkeypatch,
):
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,500\nhello dark world\n", encoding="utf-8")
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "a"}, {"fala": "b"}]}

    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", "llm")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))
    monkeypatch.setattr(remotion_m4, "_revisao_ligada", lambda: True)

    tentativas: list[str] = []

    def api_quebrada(*args, **kwargs):
        tentativas.append("chamada")
        raise RuntimeError("erro rede Bearer segredo123")

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", api_quebrada)
    monkeypatch.setattr(remotion_m4, "_revisar_visual", lambda *a, **k: pytest.fail(
        "fallback deterministico nao passa pela revisao visual"))
    monkeypatch.setattr(
        remotion_m4,
        "_carregar_ou_gerar_plano",
        lambda *a, **k: (_plano_valido(total_frames=60), None),
    )
    monkeypatch.setattr(
        remotion_m4,
        "preparar_assets_plano_visual",
        lambda *a, **k: (
            [
                {"id": f"sujeito_{i}", "kind": "cutout",
                 "file": f"assets/sujeito_{i}.png", "w": 512, "h": 512}
                for i in range(5)
            ]
            + [{"id": "rua", "kind": "bg", "file": "assets/rua.png",
                "w": 1080, "h": 1920}],
            0,
        ),
    )
    monkeypatch.setattr(
        remotion_m4, "_rodar_tsc",
        lambda work: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(remotion_m4, "gerar_sfx_procedurais", lambda *a, **k: None)
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)

    def _render(work_dir, saida, *args, **kwargs):
        saida.write_bytes(b"raw")
        return {"render_executor": "local", "render_duracao_s": 4.0}

    monkeypatch.setattr(rex, "executar_render", _render)
    monkeypatch.setattr(
        remotion_m4, "finalizar_mp4_com_audio",
        lambda origem, destino, **kwargs: (open(destino, "wb").write(b"mp4"), destino)[1],
    )

    meta = remotion_m4.montar_remotion_m4(
        str(pasta),
        roteiro,
        [],
        str(audio),
        str(srt),
        str(pasta / "short.mp4"),
        duracao_s=2.0,
    )

    assert len(tentativas) == 3
    assert meta["renderer"] == "remotion_m4"
    assert meta["remotion_modo"] == "deterministico_fallback"
    assert meta["m4_usage"] == []
    assert meta["custo_m4_usd"] == 0.0
    assert "falhou apos 3 tentativas" in meta["remotion_fallback_motivo"]
    assert "segredo123" not in meta["remotion_fallback_motivo"]
    assert not (pasta / "remotion_m4_raw-geracao-1.txt").exists()
    assert (pasta / "remotion_episode.tsx").is_file()

    checagem = verificar._checar_render_remotion(str(pasta), {
        "renderer": "remotion_m4",
        "remotion_modo": meta["remotion_modo"],
        "m4_usage": meta["m4_usage"],
    })
    assert checagem.ok is True


def test_pipeline_gravar_render_persiste_provedor_e_fallback_motivo(tmp_path):
    from dramamuse import pipeline
    (tmp_path / "short.mp4").write_bytes(b"mp4-fixture")
    pipeline._gravar_render(
        str(tmp_path),
        {
            "mp4": "short.mp4",
            "renderer": "remotion_m4",
            "recortes_provedor": "runware",
            "remotion_fallback_motivo": "motivo teste",
        },
        {"perfil": EN_FOLCLORE.nome},
        trilha=None,
    )
    manifesto = json.loads((tmp_path / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["recortes_provedor"] == "runware"
    assert manifesto["remotion_fallback_motivo"] == "motivo teste"


# --- remocao de fundo dos recortes pelo BiRefNet ----------------------------

def _alfa_sujeito(destino: Path, tamanho: int = 96) -> None:
    im = Image.new("RGBA", (tamanho, tamanho), (0, 0, 0, 0))
    for x in range(tamanho // 4, 3 * tamanho // 4):
        for y in range(tamanho // 4, 3 * tamanho // 4):
            im.putpixel((x, y), (30, 18, 12, 255))
    im.save(destino)


def _png_alfa(tamanho: int = 96, alfa: int = 255) -> bytes:
    import io as _io

    im = Image.new("RGBA", (tamanho, tamanho), (0, 0, 0, 0))
    for x in range(tamanho // 4, 3 * tamanho // 4):
        for y in range(tamanho // 4, 3 * tamanho // 4):
            im.putpixel((x, y), (30, 18, 12, alfa))
    out = _io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def _resposta_bg(corpo=None, status: int = 200):
    r = requests.Response()
    r.status_code = status
    r.url = "https://fixture.invalid/v1"
    r.json = lambda: corpo
    r._content = b""
    return r


def _semear_brutos(pasta: Path, plano: dict) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    for item in plano["recortes"]:
        _imagem_sujeito(pasta / f"recorte-{item['id']}.png")
    for item in plano["fundos"]:
        Image.new("RGB", (72, 128), (12, 10, 8)).save(pasta / f"fundo-{item['id']}.png")


def test_recortar_sticker_com_mascara_pronta_mantem_o_contorno(tmp_path):
    origem = tmp_path / "bruto.png"
    _imagem_sujeito(origem)
    alfa = tmp_path / "alfa.png"
    _alfa_sujeito(alfa)
    destino = tmp_path / "sticker.png"

    w, h = remotion_m4.recortar_sticker(origem, destino, borda_px=6, mascara=alfa)

    with Image.open(destino) as im:
        cores = {cor for _, cor in (im.convert("RGBA").getcolors(maxcolors=1 << 20) or [])}
    assert (0, 0, 0, 0) in cores, "borda deveria ficar transparente"
    assert (246, 242, 233, 255) in cores, "contorno off-white de 6 px ausente"
    # desenho de ~48 px, erosao e blur, contorno de 6 px de cada lado e 8 px de folga
    assert w == h and 70 <= w <= 90


def test_preparar_assets_usa_birefnet_quando_ha_chave(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0])
        return _resposta_bg({"data": [{"imageBase64Data": base64.b64encode(_png_alfa()).decode(),
                                       "cost": 0.0006}]})

    monkeypatch.setattr(requests, "post", post)
    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)

    assert n_imagens == 0
    assert len(pedidos) == len(plano["recortes"])
    assert {p["taskType"] for p in pedidos} == {"removeBackground"}
    assert {p["model"] for p in pedidos} == {"runware:112@5"}
    assert all(p["outputFormat"] == "PNG" and p["includeCost"] is True for p in pedidos)
    assert all(p["inputs"]["image"].startswith("data:image/png;base64,") for p in pedidos)
    for item in plano["recortes"]:
        assert (pasta / f"recorte-{item['id']}-alfa.png").is_file()
        assert (tmp_path / "public" / "assets" / f"{item['id']}.png").is_file()
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


def test_birefnet_erro_http_cai_no_flood_fill(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(kwargs["json"][0])
        return _resposta_bg({"errors": [{"code": "internalError"}]}, status=500)

    monkeypatch.setattr(requests, "post", post)
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)

    # Disjuntor: a primeira falha desliga o BiRefNet no resto do episodio.
    assert len(chamadas) == 1
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }
    assert not any((pasta / f"recorte-{i['id']}-alfa.png").exists() for i in plano["recortes"])
    assert "remocao de fundo BiRefNet falhou" in capsys.readouterr().out


def test_birefnet_alfa_vazio_cai_no_flood_fill(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(kwargs["json"][0])
        return _resposta_bg({"data": [{"imageBase64Data": base64.b64encode(
            _png_alfa(alfa=0)).decode()}]})

    monkeypatch.setattr(requests, "post", post)
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)

    assert len(chamadas) == 1
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }
    assert not any((pasta / f"recorte-{i['id']}-alfa.png").exists() for i in plano["recortes"])


def test_recorte_fundo_local_nao_chama_a_api(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setenv("DRAMAMUSE_RECORTE_FUNDO", "local")
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    monkeypatch.setattr(requests, "post",
                        lambda *a, **k: pytest.fail("modo local nao podia chamar a Runware"))

    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)

    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }
    assert not any((pasta / f"recorte-{i['id']}-alfa.png").exists() for i in plano["recortes"])


def test_alfa_em_cache_evita_segunda_chamada(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(kwargs["json"][0])
        return _resposta_bg({"data": [{"imageBase64Data": base64.b64encode(
            _png_alfa()).decode()}]})

    monkeypatch.setattr(requests, "post", post)
    remotion_m4.preparar_assets_plano_visual(pasta, plano, tmp_path / "public", capa=None)
    assert len(chamadas) == len(plano["recortes"])
    marcas = {p: p.stat().st_mtime_ns for p in pasta.glob("recorte-*-alfa.png")}

    monkeypatch.setattr(requests, "post",
                        lambda *a, **k: pytest.fail("alfa em cache nao podia chamar a API"))
    remotion_m4.preparar_assets_plano_visual(pasta, plano, tmp_path / "public", capa=None)

    assert {p: p.stat().st_mtime_ns for p in pasta.glob("recorte-*-alfa.png")} == marcas


def _custo_bg() -> dict:
    return {"teto_usd": 1.0, "real_usd": 0.0, "estimado_usd": 0.0,
            "maior_custo_usd": 0.0, "imagens": {}}


def test_birefnet_registra_custo_da_remocao_no_episodio(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)

    def post(url, **kwargs):
        return _resposta_bg({"data": [{"imageBase64Data": base64.b64encode(
            _png_alfa()).decode(), "cost": 0.0006}]})

    monkeypatch.setattr(requests, "post", post)
    conta = _custo_bg()
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=conta)

    total = round(0.0006 * len(plano["recortes"]), 6)
    assert conta["real_usd"] == pytest.approx(total)
    for item in plano["recortes"]:
        entrada = conta["imagens"][f"recorte-{item['id']}-alfa.png"]
        assert entrada["tarefa"] == "removeBackground"
        assert entrada["real_usd"] == pytest.approx(0.0006)
    estado = recuperacao.carregar(str(pasta))
    assert estado["custo_runware"]["real_usd"] == pytest.approx(total)


def test_alfa_em_cache_nao_registra_custo_de_novo(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)

    def post(url, **kwargs):
        return _resposta_bg({"data": [{"imageBase64Data": base64.b64encode(
            _png_alfa()).decode(), "cost": 0.0006}]})

    monkeypatch.setattr(requests, "post", post)
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=_custo_bg())

    monkeypatch.setattr(requests, "post",
                        lambda *a, **k: pytest.fail("alfa em cache nao podia chamar a API"))
    conta = _custo_bg()
    remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=conta)

    assert conta["imagens"] == {}
    assert conta["real_usd"] == 0.0


def test_birefnet_falho_cai_no_flood_fill_sem_registrar_custo(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)

    def post(url, **kwargs):
        return _resposta_bg({"errors": [{"code": "internalError"}]}, status=500)

    monkeypatch.setattr(requests, "post", post)
    conta = _custo_bg()
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=conta)

    assert conta["imagens"] == {}
    assert conta["real_usd"] == 0.0
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }
    assert "remocao de fundo BiRefNet falhou" in capsys.readouterr().out


def test_birefnet_alfa_fraco_abaixo_do_limiar_cai_no_flood_fill(tmp_path, monkeypatch):
    # Sujeito com alfa 100 (abaixo de LIMIAR_ALFA_BG=128) e fundo 0: rejeitado,
    # cai no flood-fill e o cache -alfa nao fica em disco.
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(kwargs["json"][0])
        return _resposta_bg({"data": [{"imageBase64Data": base64.b64encode(
            _png_alfa(alfa=100)).decode(), "cost": 0.0006}]})

    monkeypatch.setattr(requests, "post", post)
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)

    assert len(chamadas) == 1
    assert not any((pasta / f"recorte-{i['id']}-alfa.png").exists() for i in plano["recortes"])
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


def test_recortar_sticker_mascara_vazia_levanta_value_error(tmp_path):
    origem = tmp_path / "bruto.png"
    _imagem_sujeito(origem)
    alfa = tmp_path / "alfa-vazio.png"
    Image.new("RGBA", (96, 96), (0, 0, 0, 0)).save(alfa)
    with pytest.raises(ValueError, match="mascara de alfa vazia"):
        remotion_m4.recortar_sticker(origem, tmp_path / "sticker.png", mascara=alfa)


def test_birefnet_timeout_desliga_os_recortes_seguintes(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(kwargs["json"][0])
        raise requests.Timeout("fixture: timeout")

    monkeypatch.setattr(requests, "post", post)
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None)

    assert len(chamadas) == 1, "os recortes seguintes ainda chamaram requests.post"
    assert capsys.readouterr().out.count("remocao de fundo BiRefNet falhou") == 1
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


def test_birefnet_teto_do_episodio_pula_sem_post(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("DRAMAMUSE_RECORTE_FUNDO", raising=False)
    pasta = tmp_path / "episodio"
    plano = _plano_valido()
    _semear_brutos(pasta, plano)
    monkeypatch.setattr(requests, "post",
                        lambda *a, **k: pytest.fail("teto do episodio: sem POST"))
    conta = _custo_bg()
    conta["teto_usd"] = 0.001
    conta["real_usd"] = 0.0008

    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=conta)

    assert conta["imagens"] == {}
    assert {item["id"] for item in manifest} == {
        *(item["id"] for item in plano["recortes"]),
        *(item["id"] for item in plano["fundos"]),
    }


# --- rodada 12: cortes_montagem.json no caminho de producao ----------------

def _montar_offline_cortes(
    tmp_path, monkeypatch, *, modo, falha_api=False,
    registro_antigo=False, sem_cortes=False,
):
    """montar_remotion_m4 com render/ffmpeg simulados; devolve pasta/eventos."""
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    if registro_antigo:
        (pasta / "cortes_montagem.json").write_text(
            '{"modo": "deterministico", "cortes": [{"frame": 1}]}',
            encoding="utf-8",
        )
    if sem_cortes:
        # Render deterministico que nao registra corte nenhum (0 cortes).
        original = remotion_m4.gerar_tsx_deterministico

        def _sem_registro(*args, **kwargs):
            kwargs.pop("registro_cortes", None)
            return original(*args, **kwargs)

        monkeypatch.setattr(
            remotion_m4, "gerar_tsx_deterministico", _sem_registro,
        )
    audio = pasta / "narracao.mp3"
    audio.write_bytes(b"fake-mp3")
    srt = pasta / "legendas.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    roteiro = {"titulo": "Fixture", "cenas": [{"fala": "a"}, {"fala": "b"}]}

    monkeypatch.setenv("DRAMAMUSE_REMOTION_MODO", modo)
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-nao-usada")
    monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", str(tmp_path / "remotion"))
    monkeypatch.setattr(remotion_m4, "disponivel", lambda: (True, ""))
    monkeypatch.setattr(
        remotion_m4, "_carregar_ou_gerar_plano",
        lambda *a, **k: (_plano_valido(total_frames=60), None),
    )
    monkeypatch.setattr(
        remotion_m4, "preparar_assets_plano_visual",
        lambda *a, **k: (
            [
                {"id": f"sujeito_{i}", "kind": "cutout",
                 "file": f"assets/sujeito_{i}.png", "w": 512, "h": 512}
                for i in range(5)
            ]
            + [{"id": "rua", "kind": "bg", "file": "assets/rua.png",
                "w": 1080, "h": 1920}],
            0,
        ),
    )
    monkeypatch.setattr(
        remotion_m4, "_rodar_tsc",
        lambda work: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(remotion_m4, "_revisao_ligada", lambda: False)
    monkeypatch.setattr(remotion_m4, "gerar_sfx_procedurais", lambda *a, **k: None)
    monkeypatch.setattr(remotion_m4.subprocess, "run", _run_fake)

    def _render(work_dir, saida, *args, **kwargs):
        saida.write_bytes(b"raw")
        return {"render_executor": "pc"}

    monkeypatch.setattr(rex, "executar_render", _render)

    eventos: list[tuple[str, bool]] = []

    def _finaliza(origem, destino, **kwargs):
        eventos.append(("finalizar", (pasta / "cortes_montagem.json").exists()))
        open(destino, "wb").write(b"mp4-final")
        return destino

    monkeypatch.setattr(remotion_m4, "finalizar_mp4_com_audio", _finaliza)

    if modo == "llm":
        if falha_api:
            def _falha(*args, **kwargs):
                raise RuntimeError("API fora do ar")

            monkeypatch.setattr(remotion_m4, "_chamar_m4_api", _falha)
        else:
            monkeypatch.setattr(
                remotion_m4, "_chamar_m4_api",
                lambda *a, **k: (_TSX_VALIDO_M4, {"estimated_cost_usd": 0.0}),
            )

    meta = remotion_m4.montar_remotion_m4(
        str(pasta), roteiro, [], str(audio), str(srt),
        str(pasta / "short.mp4"), duracao_s=2.0,
    )
    return pasta, meta, eventos


def test_montar_grava_cortes_depois_do_finalizar_com_sha_do_destino(tmp_path, monkeypatch):
    pasta, meta, eventos = _montar_offline_cortes(
        tmp_path, monkeypatch, modo="deterministico",
    )
    assert meta["remotion_modo"] == "deterministico"
    # O arquivo so aparece depois de finalizar_mp4_com_audio.
    assert eventos == [("finalizar", False)]
    registro = json.loads(
        (pasta / "cortes_montagem.json").read_text(encoding="utf-8")
    )
    assert registro["cortes"]
    assert registro["sha256_short"] == hashlib.sha256(b"mp4-final").hexdigest()
    assert registro["duracao_s"] == 2.0


def test_montar_llm_com_m4_ok_nao_grava_registro_de_cortes(tmp_path, monkeypatch):
    pasta, meta, _eventos = _montar_offline_cortes(
        tmp_path, monkeypatch, modo="llm",
    )
    assert meta["remotion_modo"] == "llm"
    # Sem registro de montagem: o --verificar cai no detector (scdet).
    assert not (pasta / "cortes_montagem.json").exists()


def test_montar_llm_apaga_registro_de_cortes_antigo(tmp_path, monkeypatch):
    # Render que nao grava registro nao pode deixar o `cortes_montagem.json`
    # de um render anterior na pasta: o --verificar mediria outro video.
    pasta, meta, _eventos = _montar_offline_cortes(
        tmp_path, monkeypatch, modo="llm", registro_antigo=True,
    )
    assert meta["remotion_modo"] == "llm"
    assert not (pasta / "cortes_montagem.json").exists()


def test_montar_deterministico_sem_cortes_apaga_registro_antigo(tmp_path, monkeypatch):
    pasta, meta, _eventos = _montar_offline_cortes(
        tmp_path, monkeypatch, modo="deterministico",
        registro_antigo=True, sem_cortes=True,
    )
    assert meta["remotion_modo"] == "deterministico"
    assert not (pasta / "cortes_montagem.json").exists()


def test_montar_fallback_deterministico_grava_registro_de_cortes(tmp_path, monkeypatch):
    pasta, meta, _eventos = _montar_offline_cortes(
        tmp_path, monkeypatch, modo="llm", falha_api=True,
    )
    assert meta["remotion_modo"] == "deterministico_fallback"
    registro = json.loads(
        (pasta / "cortes_montagem.json").read_text(encoding="utf-8")
    )
    assert registro["cortes"]
    assert registro["sha256_short"] == hashlib.sha256(b"mp4-final").hexdigest()


# --- custo Runware dos assets do plano visual dentro do teto da capa ----------

def _resposta_http(corpo=None, content=b"", status=200):
    r = requests.Response()
    r.status_code = status
    r.url = "https://fixture.invalid"
    r.json = lambda: corpo
    r._content = content
    return r


def _png_sujeito(tamanho: int = 96) -> bytes:
    img = Image.new("RGB", (tamanho, tamanho), (255, 255, 255))
    for x in range(tamanho // 4, 3 * tamanho // 4):
        for y in range(tamanho // 4, 3 * tamanho // 4):
            img.putpixel((x, y), (30, 18, 12))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def test_recortes_e_fundos_acumulam_o_custo_runware_sem_duplicar(tmp_path, monkeypatch):
    plano = _plano_valido()
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    custo_runware = {
        "teto_usd": 1.0, "real_usd": 0.02, "estimado_usd": 0.0,
        "maior_custo_usd": 0.02,
        "imagens": {"imagem-01.png": {"real_usd": 0.02, "estimado_usd": 0.0}},
    }
    pedidos = []

    def post(url, **kwargs):
        pedidos.append(kwargs["json"][0]["positivePrompt"])
        return _resposta_http({"data": [{
            "imageURL": "https://fixture.invalid/asset.png", "cost": 0.01,
        }]})

    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    # A remocao de fundo tem teste proprio; aqui o foco e o custo dos assets.
    monkeypatch.setenv("DRAMAMUSE_RECORTE_FUNDO", "local")
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: _resposta_http(
        content=_png_sujeito()))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: pytest.fail("MiniMax pago nao pode ser chamado"),
    )

    manifest, n_imagens = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None, custo=custo_runware,
    )

    # 5 recortes + 2 fundos, cada um uma chamada Runware.
    assert n_imagens == len(pedidos) == 7
    assert custo_runware["real_usd"] == pytest.approx(0.02 + 7 * 0.01)
    assert len(custo_runware["imagens"]) == 8, "capa + assets sem duplicar"
    assert "imagem-01.png" in custo_runware["imagens"]
    assert {item["id"] for item in manifest} >= {"sujeito_0", "rua", "quarto"}


def test_teto_runware_estourado_apos_a_capa_nao_cai_no_minimax(tmp_path, monkeypatch):
    plano = _plano_valido()
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    recuperacao.salvar(str(pasta), recuperacao.novo())
    custo_runware = {
        "teto_usd": 0.03, "real_usd": 0.02, "estimado_usd": 0.0,
        "maior_custo_usd": 0.02,
        "imagens": {"imagem-01.png": {"real_usd": 0.02, "estimado_usd": 0.0}},
    }

    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave-fixture",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)
    chamadas: list[str] = []

    def _proibido(*a, **k):
        chamadas.append("minimax")
        pytest.fail("OrcamentoEsgotado virou fallback pago MiniMax")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", _proibido)

    with pytest.raises(custo.OrcamentoEsgotado):
        remotion_m4.preparar_assets_plano_visual(
            pasta, plano, tmp_path / "public", capa=None, custo=custo_runware,
        )

    assert chamadas == []
    # A falha tambem fica registrada no checkpoint para a retomada.
    estado = recuperacao.carregar(str(pasta))
    assert estado["custo_runware"] == custo_runware


def test_tentar_gerar_imagem_propaga_orcamento_esgotado_sem_fallback_pago(tmp_path, monkeypatch):
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ("chave-fixture",))
    monkeypatch.delenv("DRAMAMUSE_RECORTES_PROVEDOR", raising=False)

    def _estoura(*a, **k):
        raise custo.OrcamentoEsgotado("teto atingido")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", _estoura)
    chamadas: list[str] = []
    monkeypatch.setattr(
        remotion_m4, "_gerar_imagem_minimax",
        lambda *a, **k: chamadas.append("minimax"),
    )
    destino = tmp_path / "asset.png"

    with pytest.raises(custo.OrcamentoEsgotado):
        remotion_m4._tentar_gerar_imagem("p", destino, "1:1")
    assert chamadas == []
    assert not destino.exists()


def test_escolher_render_short_propaga_orcamento_esgotado_sem_ffmpeg(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDERER", raising=False)
    chamadas: list[str] = []

    def _estoura():
        raise custo.OrcamentoEsgotado("teto atingido no remotion")

    with pytest.raises(custo.OrcamentoEsgotado):
        escolher_render_short(
            dry_run=False,
            tentar_remotion=_estoura,
            tentar_ffmpeg=lambda: chamadas.append("ffmpeg"),
        )
    assert chamadas == []


# --- coerencia visual do T1 deterministico (dossie/avulso) ------------------

def test_prompt_do_plano_traz_personagens_e_acao_das_cenas(tmp_path, monkeypatch):
    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["mensagens"] = mensagens
        return json.dumps(_plano_valido()), {"finish_reason": "stop"}

    roteiro = {
        "titulo": "The Quiet Landing",
        "cenas": [
            {
                "fala": "She jabbed at the jam with the boat pole.",
                "imagens": [
                    {
                        "ancora": 0.0,
                        "descricao": "Din slides down the tilting deck and jams his elbow around a bench leg",
                        "personagens": "Din (41, adult), shaved head, black collared shirt",
                        "enquadramento": "Deck-level medium shot",
                    },
                ],
            },
            {
                "fala": "Mira pulled her rigging knife and struck through Lina's name.",
                "imagens": [
                    {
                        "ancora": 0.0,
                        "descricao": "Mira draws her rigging knife through Lina's name while Lina lifts her chin",
                        "personagens": "Mira, 34, Lina, 29",
                        "enquadramento": "Close foreground",
                    },
                ],
            },
        ],
    }
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    remotion_m4.gerar_plano_visual(roteiro, [], 360, "chave", pasta=tmp_path)

    system = capturado["mensagens"][0]["content"]
    user = capturado["mensagens"][1]["content"]
    assert "THE THREAT IS THE PROTAGONIST" not in system
    assert "HUMAN CHARACTERS DRIVE THE ACTION" in system
    assert "main cutout" in system and "protagonist" in system
    assert "revelacao" in system and "LAST beat of the LAST act" in system
    assert "white background" in system
    # o diretor recebe quem age e a aparencia do elenco, nao so a fala
    assert "Din slides down the tilting deck" in user
    assert "Mira, 34, Lina, 29" in user
    assert "Deck-level medium shot" in user

    # o prompt do modo LLM tambem leva as cenas completas
    plano = _plano_valido()
    sys_llm, usr_llm = remotion_m4._montar_prompts_m4(
        roteiro, [], [{"id": "sujeito_0", "kind": "cutout",
                       "file": "assets/sujeito_0.png"}],
        plano, 360, "// kit", False,
    )
    assert "Din slides down the tilting deck" in usr_llm
    assert "Mira, 34, Lina, 29" in usr_llm


def test_descarte_de_protagonista_nao_promove_a_ameaca_no_lugar(tmp_path, monkeypatch):
    plano = _plano_valido()
    # penultima batida = acao final antes da revelacao (sujeito_1, nao-ameaca)
    batida = plano["atos"][-1]["batidas"][0]
    assert batida["recorte"] == "sujeito_1"
    assert batida["escala"] == "hero"

    def fake_gerar(prompt, destino, aspect):
        if destino.name == "recorte-sujeito_1.png":
            raise RuntimeError("filtro do image-01")
        if destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    remotion_m4.preparar_assets_plano_visual(
        tmp_path / "episodio", plano, tmp_path / "public", capa=None,
    )
    ameacas = {
        item["id"] for item in plano["recortes"] if item.get("ameaca") is True
    }
    assert batida["recorte"] not in ameacas, "criatura substituiu o protagonista"
    assert batida["recorte"] in {"sujeito_0", "sujeito_1", "sujeito_2", "sujeito_3", "sujeito_4"}
    assert batida["recorte"] != "sujeito_1"
    fecho = plano["atos"][-1]["batidas"][-1]
    assert fecho["recorte"] == "sujeito_4"
    assert fecho["escala"] == "hero"


def test_recorte_branco_vazio_e_regenerado_uma_vez_e_descartado(tmp_path, monkeypatch):
    plano = _plano_valido()
    branco = "sujeito_1"
    chamadas: list[Path] = []

    def fake_gerar(prompt, destino, aspect):
        chamadas.append(Path(destino))
        if destino.name == f"recorte-{branco}.png":
            Image.new("RGB", (64, 64), (255, 255, 255)).save(destino)
        elif destino.name.startswith("recorte-"):
            _imagem_sujeito(destino, 64)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", fake_gerar)
    pasta = tmp_path / "episodio"
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, plano, tmp_path / "public", capa=None,
    )
    assert sum(1 for p in chamadas if p.name == f"recorte-{branco}.png") == 2
    assert branco not in {item["id"] for item in manifest}
    assert not (pasta / f"recorte-{branco}.png").exists()
    assert not (tmp_path / "public" / "assets" / f"{branco}.png").exists()
    assert branco not in {r["id"] for r in plano["recortes"]}


def test_tsx_fecho_de_protagonista_nao_e_trocado_pela_ameaca_da_abertura():
    plano = {
        "recortes": [
            {"id": "heroina", "ameaca": False},
            {"id": "criatura", "ameaca": True, "pose": "espreitando"},
        ],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 240, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                {**_batida(0, 120, "criatura", entrada="slam"),
                 "composicao": "solo_close"},
                {**_batida(120, 240, "heroina", entrada="zoom"),
                 "composicao": "solo_close"},
            ],
        }],
    }
    assets = [
        {"id": "heroina", "kind": "cutout", "file": "assets/heroina.png",
         "w": 512, "h": 640},
        {"id": "criatura", "kind": "cutout", "file": "assets/criatura.png",
         "w": 512, "h": 640},
    ]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, 240)
    # dois cutouts: abertura (criatura) e fecho (protagonista); o fecho nao
    # herda o recorte da criatura do primeiro plano.
    import re as _re
    blocos = _re.findall(r"<CutoutSticker\n(.*?)\n\s*/>", tsx, _re.S)
    assert len(blocos) == 2
    assert 'src={"assets/criatura.png"}' in blocos[0]
    assert 'src={"assets/heroina.png"}' in blocos[-1]
    assert 'src={"assets/criatura.png"}' not in blocos[-1]
