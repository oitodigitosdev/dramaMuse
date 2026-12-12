"""Pre-checagem visual dos stills do T1 (offline, sem ffmpeg, sem API)."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from dramamuse import prechecagem_visual as pc
from dramamuse import remotion_m4


def _still_escuro(caminho: Path, cor: tuple[int, int, int] = (8, 8, 8)) -> Path:
    Image.new("RGB", (1080, 1920), cor).save(caminho, format="PNG")
    return caminho


def _still_ocupado(caminho: Path) -> Path:
    im = Image.new("RGB", (1080, 1920), (0, 0, 0))
    im.paste((230, 230, 230), (0, 400, 1080, 1200))
    im.save(caminho, format="PNG")
    return caminho


def _still_titulo_coberto(caminho: Path) -> Path:
    im = Image.new("RGB", (1080, 1920), (0, 0, 0))
    # Faixa de titulo (topo 15%) totalmente acesa: ocupacao 1.0 na banda.
    im.paste((255, 255, 255), (0, 0, 1080, 288))
    im.save(caminho, format="PNG")
    return caminho


def test_metricas_do_still_reutiliza_ocupacao_de_medir_render(tmp_path):
    caminho = _still_ocupado(tmp_path / "frame_1.png")
    dados = pc.metricas_do_still(caminho)
    assert dados["arquivo"] == "frame_1.png"
    assert (dados["largura"], dados["altura"]) == (1080, 1920)
    assert dados["ocupacao"] > 0.6
    assert dados["ocupacao_titulo"] < 0.05
    assert len(dados["perfil_vertical"]) == pc.N_BANDAS_PERFIL


def test_ocupacao_baixa_alerta_sem_risco_de_titulo(tmp_path):
    stills = [_still_escuro(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    tipos = [alerta["tipo"] for alerta in medicoes["alertas"]]
    assert tipos == ["ocupacao_baixa"]
    assert medicoes["ocupacao_mediana"] < pc.LIMIAR_OCUPACAO


def test_estagio_ocupado_nao_alerta_ocupacao(tmp_path):
    stills = [_still_ocupado(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    assert medicoes["alertas"] == []
    assert medicoes["ocupacao_mediana"] >= pc.LIMIAR_OCUPACAO


def test_risco_de_titulos_cobertos_dispara_com_metade_dos_stills(tmp_path):
    stills = [
        _still_titulo_coberto(tmp_path / "frame_1.png"),
        _still_titulo_coberto(tmp_path / "frame_2.png"),
        _still_escuro(tmp_path / "frame_3.png"),
        _still_escuro(tmp_path / "frame_4.png"),
    ]
    medicoes = pc.analisar_stills(stills)
    riscos = [a for a in medicoes["alertas"] if a["tipo"] == "risco_titulos_cobertos"]
    assert len(riscos) == 1
    assert riscos[0]["stills_com_risco"] == 2


def test_still_ilegivel_nao_derruba_a_analise(tmp_path):
    caminho = tmp_path / "quebrado.png"
    caminho.write_text("nao e png", encoding="utf-8")
    stills = [caminho, _still_escuro(tmp_path / "frame_2.png")]
    medicoes = pc.analisar_stills(stills)
    assert medicoes["n_stills"] == 2
    assert medicoes["stills"][0]["erro"]
    assert medicoes["ocupacao_mediana"] == 0.0


def test_texto_achados_resume_medicoes_e_alertas(tmp_path):
    stills = [_still_escuro(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    texto = pc.texto_achados(medicoes)
    assert "AUTOMATED PRE-CHECK" in texto
    assert "Median stage occupancy" in texto
    assert "ALERT ocupacao_baixa" in texto
    assert "frame_0.png=0.00" in texto


def test_texto_achados_sem_alerta(tmp_path):
    stills = [_still_ocupado(tmp_path / f"frame_{i}.png") for i in range(4)]
    texto = pc.texto_achados(pc.analisar_stills(stills))
    assert "No automated layout alert" in texto
    assert "ALERT" not in texto


def test_gravar_medicoes_grava_json_para_calibracao(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    stills = [_still_escuro(tmp_path / f"frame_{i}.png") for i in range(4)]
    medicoes = pc.analisar_stills(stills)
    destino = pc.gravar_medicoes(pasta, medicoes)
    assert destino == pasta / "prechecagem_visual.json"
    salvo = json.loads(destino.read_text(encoding="utf-8"))
    assert salvo["versao"] == pc.VERSAO
    assert salvo["limiares"]["ocupacao"] == pc.LIMIAR_OCUPACAO
    assert len(salvo["stills"]) == 4
    assert salvo["stills"][0]["perfil_vertical"]


def test_revisar_visual_injeta_achados_e_grava_medicoes(tmp_path, monkeypatch):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    pasta = tmp_path / "ep"
    pasta.mkdir()
    episode_tsx = work_dir / "Episode.tsx"
    episode_tsx.write_text("export const Episode = () => null;\n", encoding="utf-8")
    stills = [_still_escuro(work_dir / f"frame_{i}.png") for i in range(4)]

    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["mensagens"] = mensagens
        return "OK. Looks clean.", {"estimated_cost_usd": 0.0}

    monkeypatch.setattr(remotion_m4, "_renderizar_stills", lambda *a, **k: stills)
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)

    uso = remotion_m4._revisar_visual(work_dir, episode_tsx, "chave", 360, pasta)
    assert uso["etapa"] == "revisao_visual"
    assert uso["aplicou_correcao"] is False
    assert uso["prechecagem_visual"]["alertas"] == ["ocupacao_baixa"]

    textos = [
        parte["text"] for parte in capturado["mensagens"][0]["content"]
        if parte.get("type") == "text"
    ]
    assert any("AUTOMATED PRE-CHECK" in texto for texto in textos)
    assert any("ocupacao_baixa" in texto for texto in textos)
    assert (pasta / "prechecagem_visual.json").is_file()


def test_revisar_visual_segue_quando_prechecagem_falha(tmp_path, monkeypatch):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    pasta = tmp_path / "ep"
    pasta.mkdir()
    episode_tsx = work_dir / "Episode.tsx"
    episode_tsx.write_text("export const Episode = () => null;\n", encoding="utf-8")
    stills = [_still_escuro(work_dir / f"frame_{i}.png") for i in range(4)]

    def explodir(*args, **kwargs):
        raise RuntimeError("boom")

    capturado: dict = {}

    def fake_m4(mensagens, key, **kwargs):
        capturado["mensagens"] = mensagens
        return "OK.", {"estimated_cost_usd": 0.0}

    monkeypatch.setattr(remotion_m4, "_renderizar_stills", lambda *a, **k: stills)
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_m4)
    monkeypatch.setattr(pc, "analisar_stills", explodir)

    uso = remotion_m4._revisar_visual(work_dir, episode_tsx, "chave", 360, pasta)
    assert uso["aplicou_correcao"] is False
    assert "prechecagem_visual" not in uso
    assert not (pasta / "prechecagem_visual.json").exists()
    # 1 prompt + 4 blocos de imagem (sem bloco de achados).
    assert len(capturado["mensagens"][0]["content"]) == 9


def test_prompt_de_geracao_exige_titulos_legiveis():
    plano = {"recortes": [], "atos": []}
    sys_prompt, _ = remotion_m4._montar_prompts_m4(
        {"titulo": "Fixture", "cenas": [{"fala": "a"}]},
        [], [], plano, 360, "kit", False,
    )
    assert "LEGIBLE TITLES" in sys_prompt
    assert "y < 350" in sys_prompt
