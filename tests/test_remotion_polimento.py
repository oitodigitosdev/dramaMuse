"""Testes offline das regras de acabamento do Remotion (docs/remotion-polimento.md).

Cobrem as travas mecanicas que nao dependem de render: zonas e colisao do
palco, janela do cabecalho, legendas presas a frase, limpeza de alfa dos
recortes, flash e easing.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image

from dramamuse import remotion_m4

KIT = (
    Path(__file__).resolve().parents[1]
    / "src/dramamuse/remotion_kit/src/components/HorrorKit.tsx"
)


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


def _batida(recorte: str, apoio: list[str] | None = None, **extra):
    dados = {
        "inicio_frame": 0,
        "fim_frame": 60,
        "recorte": recorte,
        "apoio": apoio or [],
        "escala": "hero",
        "entrada": "drift",
        "composicao": "solo_close",
    }
    dados.update(extra)
    return dados


# --- regra 1: zonas fixas, sem corte e sem colisao --------------------------

def test_layout_fica_na_zona_do_palco_e_nao_colide():
    arquivos = {rid: f"assets/{rid}.png" for rid in ("a", "b", "c")}
    dimensoes = {"a": (512, 512), "b": (512, 768), "c": (512, 640)}
    casos = [
        _batida("a", ["b"], composicao="lado_a_lado"),
        _batida("a", ["b"], composicao="objeto_frente"),
        _batida("a", ["b", "c"], composicao="trio"),
        _batida("a", composicao="entrada_lateral", entrada="slide"),
    ]
    for batida in casos:
        stickers = remotion_m4._layout_batida(
            batida, arquivos, indice_global=0, eh_fecho=False,
            dimensoes=dimensoes,
        )
        caixas = []
        for sticker in stickers:
            caixa = remotion_m4._caixa_elemento(
                sticker["x"], sticker["y"],
                sticker["width"], sticker["height"],
            )
            caixas.append(caixa)
            # nada cortado pela borda: margem de 24 px na horizontal
            assert caixa[0] >= remotion_m4.MARGEM_X_RECORTE - 0.01
            assert caixa[2] <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE + 0.01
            # nada cortado pela borda vertical: zona do palco inteira
            assert caixa[1] >= remotion_m4.FAIXA_PALCO_TOPO - 0.01
            assert caixa[3] <= remotion_m4.FAIXA_PALCO_BASE + 0.01
        for i, primeira in enumerate(caixas):
            for segunda in caixas[i + 1:]:
                assert (
                    remotion_m4._sobreposicao_fracao(primeira, segunda)
                    <= remotion_m4.MAX_SOBREPOSICAO + 1e-9
                ), f"elementos sobrepostos em {batida['composicao']}"


def test_layout_usa_altura_real_do_asset():
    dimensoes = {"alto": (500, 1000)}
    stickers = remotion_m4._layout_batida(
        _batida("alto"), {"alto": "assets/alto.png"},
        indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    assert stickers[0]["height"] == 2 * stickers[0]["width"]


def test_layout_sem_dimensoes_estima_altura_conservadora():
    stickers = remotion_m4._layout_batida(
        _batida("x"), {"x": "assets/x.png"},
        indice_global=0, eh_fecho=False,
    )
    assert stickers[0]["height"] == round(stickers[0]["width"] * 1.25)


def test_x_oposto_nao_cobre_o_recorte():
    for x_recorte in (150, 400, 540, 800, 950):
        x_card = remotion_m4._x_oposto(x_recorte, 560)
        # cartao sempre do outro lado do eixo central do recorte
        assert (x_card - 540) * (x_recorte - 540) <= 0
        assert remotion_m4.MARGEM_X_RECORTE <= x_card - 280
        assert x_card + 280 <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE


# --- regra 2: janela de entrada/saida do cabecalho -------------------------

def test_kit_limita_janela_do_cabecalho():
    kit = KIT.read_text(encoding="utf-8")
    assert "export const TITLE_HOLD_FRAMES = 45;" in kit
    assert "export const TITLE_GANCHO_HOLD_FRAMES = 75;" in kit
    assert "export const TITLE_EXIT_FRAMES = 8;" in kit
    inicio = kit.index("export const KineticTitle")
    fim = kit.index("export const DocumentCard")
    titulo = kit[inicio:fim]
    assert "local > hold + TITLE_EXIT_FRAMES" in titulo
    assert "holdFrames = TITLE_HOLD_FRAMES" in titulo
    # sobretitulo pequeno nao e mais renderizado
    assert "{_kicker}" not in titulo


def test_tsx_deterministico_so_tem_titulo_no_gancho_e_nas_viradas():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [],
    }
    # 3 atos sem carimbo no inicio: cada virada ganha um cabecalho de 45 quadros.
    for indice in range(3):
        plano["atos"].append({
            "inicio_frame": indice * 120,
            "fim_frame": (indice + 1) * 120,
            "paleta": "noir",
            "fundo_id": None,
            "titulo": f"ATO {indice + 1}",
            "batidas": [_batida("a", inicio_frame=indice * 120, fim_frame=(indice + 1) * 120)],
        })
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=360)
    assert tsx.count("<KineticTitle") == 3
    assert "holdFrames={75}" in tsx  # gancho <= 2,5 s
    assert "holdFrames={45}" in tsx  # virada ~1,5 s
    # nenhum titulo usa y fora da faixa do cabecalho
    assert "y={175}" not in tsx
    assert "y={250}" in tsx


def test_tsx_deterministico_nao_poe_titulo_junto_do_carimbo():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0,
            "fim_frame": 120,
            "paleta": "noir",
            "fundo_id": None,
            "titulo": "ATO",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=120, carimbo="NALE BA")],
        }],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=120)
    assert "<KineticTitle" not in tsx
    assert "<ChalkStamp" in tsx


# --- regra 4: tipografia ----------------------------------------------------

def test_kit_usa_no_maximo_duas_familias_e_sem_serifada():
    kit = KIT.read_text(encoding="utf-8")
    familias = set(re.findall(r"fontFamily: \"'([A-Za-z]+)", kit))
    assert familias <= {"BebasNeueCustom", "MontserratExtraBoldCustom"}
    assert "Georgia" not in kit
    assert "faixaDoTitulo" in kit
    assert "faixaDaLegenda" in kit


# --- regra 6: flash ---------------------------------------------------------

def test_kit_e_montagem_limitam_o_flash():
    kit = KIT.read_text(encoding="utf-8")
    assert "export const FLASH_MAX_OPACITY = 0.6;" in kit
    assert "fullColorFrames?: number[]" in kit
    inicio = kit.index("export const ImpactFlash")
    fim = kit.index("export type CaptionCue")
    flash = kit[inicio:fim]
    assert "corteParaPreto ? 1 : FLASH_MAX_OPACITY" in flash
    assert 'corteParaPreto ? "#000000" : color' in flash

    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [
            {
                "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
                "fundo_id": None, "titulo": "A",
                "batidas": [_batida("a", inicio_frame=0, fim_frame=120)],
            },
            {
                "inicio_frame": 120, "fim_frame": 240, "paleta": "noir",
                "fundo_id": None, "titulo": "B",
                "batidas": [_batida("a", inicio_frame=120, fim_frame=240)],
            },
        ],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=240)
    assert "fullColorFrames={[120]}" in tsx


# --- regra 7: legenda presa a frase ---------------------------------------

def test_legenda_nunca_atravessa_fim_de_frase(tmp_path):
    srt = _srt(tmp_path, [
        (0.0, 1.0, "Fog on the water"),
        (1.01, 2.0, "Then you see her."),
        (2.01, 3.0, "She waits. She never"),
        (3.01, 4.0, "blinks!"),
    ])
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    for cue in cues:
        # nenhum . ! ? seguido de espaco dentro de um grupo
        assert not re.search(r"[.!?]\s", cue["text"]), cue["text"]
        assert cue["startFrame"] < cue["endFrame"]
    # as frases seguem presentes e na ordem
    assert "Fog on the water" in {c["text"] for c in cues}
    assert "Then you see her." in {c["text"] for c in cues}
    assert "She waits." in {c["text"] for c in cues}
    assert "She never blinks!" in {c["text"] for c in cues}
    # tempo total preservado e sem sobreposicao
    assert cues[0]["startFrame"] == 0
    assert cues[-1]["endFrame"] == int(round(4.0 * 30))
    for anterior, seguinte in zip(cues, cues[1:], strict=False):
        assert anterior["endFrame"] <= seguinte["startFrame"]


def test_pontuacao_do_roteiro_restaura_frase_do_srt(tmp_path):
    # TTS entrega "Fog on the water Then you" sem ponto; o roteiro tem a frase.
    srt = _srt(tmp_path, [
        (0.0, 1.0, "Fog on the"),
        (1.01, 2.0, "water Then you"),
    ])
    cues = remotion_m4.converter_srt_para_cues(
        srt, fps=30,
        texto_referencia="Fog on the water. Then you.",
    )
    textos = [c["text"] for c in cues]
    assert "Fog on the water." in textos
    assert not any(re.search(r"[.!?]\s", t) for t in textos)
    assert "Then you." in textos


def test_pontuacao_nao_e_alterada_quando_contagem_diverge(tmp_path):
    srt = _srt(tmp_path, [(0.0, 1.0, "one two three")])
    cues = remotion_m4.converter_srt_para_cues(
        srt, fps=30, texto_referencia="uma frase completamente diferente.",
    )
    assert cues[0]["text"] == "one two three"


def test_legenda_nao_emenda_duas_frases_curtas(tmp_path):
    srt = _srt(tmp_path, [
        (0.0, 1.0, "Run."),
        (1.01, 2.0, "Hide now."),
    ])
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    assert [c["text"] for c in cues] == ["Run.", "Hide now."]


# --- regra 3: limpeza de alfa dos recortes --------------------------------

def _sujeito_com_furo(destino: Path, tamanho: int = 120) -> None:
    img = Image.new("RGB", (tamanho, tamanho), (255, 255, 255))
    for x in range(20, tamanho - 20):
        for y in range(20, tamanho - 20):
            img.putpixel((x, y), (25, 15, 10))
    # furo branco interno: a regra manda fechar (fica opaco, nao vaza)
    for x in range(55, 65):
        for y in range(55, 65):
            img.putpixel((x, y), (255, 255, 255))
    img.save(destino)


def test_limpeza_de_alfa_erode_e_suaviza():
    mascara = Image.new("L", (60, 60), 0)
    for x in range(10, 50):
        for y in range(10, 50):
            mascara.putpixel((x, y), 255)
    limpa = remotion_m4._limpar_mascara_alfa(mascara)
    antes = sum(mascara.tobytes())
    depois = sum(limpa.tobytes())
    assert depois < antes, "erosao de 1 px deveria encolher a mascara"
    alfas = set(limpa.tobytes())
    # a suavizacao produz bordas intermediarias (nao so 0/255)
    assert any(0 < v < 255 for v in alfas)


def test_recortar_sticker_fecha_furo_e_contorno_de_6px(tmp_path):
    origem = tmp_path / "bruto.png"
    destino = tmp_path / "sticker.png"
    _sujeito_com_furo(origem)

    remotion_m4.recortar_sticker(origem, destino, borda_px=6)
    with Image.open(destino) as im:
        rgba = im.convert("RGBA")
        largura, altura = rgba.size
        meio = altura // 2
        # o furo interno virou opaco (fechado)
        assert rgba.getpixel((largura // 2, meio))[3] == 255
        # contorno unico em torno do sujeito, cor clara uniforme
        linha = [rgba.getpixel((x, meio)) for x in range(largura)]
    contorno = [
        p for p in linha
        if p[3] >= 240 and min(p[:3]) >= 230 and max(p[:3]) - min(p[:3]) <= 20
    ]
    assert contorno, "contorno off-white ausente"
    # a banda clara e fina (~6 px), nunca os 16 px do contorno antigo
    opacos = [i for i, p in enumerate(linha) if p[3] > 128]
    escuros = [i for i, p in enumerate(linha) if p[:3] == (25, 15, 10)]
    grossura = escuros[0] - opacos[0]
    assert 1 <= grossura <= 12, f"contorno com {grossura} px"


# --- regra 8: easing --------------------------------------------------------

def test_kit_usa_easing_e_nenhuma_animacao_linear():
    kit = KIT.read_text(encoding="utf-8")
    assert 'from "remotion"' in kit and "Easing" in kit
    assert '"linear"' not in kit
    # entradas principais por spring/bezier
    assert "spring({" in kit
    assert kit.count("easing: Easing") >= 8


def test_tsx_deterministico_entrega_camadas_coerentes():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
            "fundo_id": None, "titulo": "A",
            "batidas": [_batida(
                "a", inicio_frame=0, fim_frame=120,
                documento="CASE — quote / sub", grafico={"tipo": "mapa"},
            )],
        }],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=120)
    # regra 5: no maximo um cartao/grafico por batida (grafico vence)
    assert tsx.count("<ExplainerGraphic") == 1
    assert "<DocumentCard" not in tsx
    # regra 1: o recorte recebe height explicito para o clamp vertical
    assert "height={" in tsx
