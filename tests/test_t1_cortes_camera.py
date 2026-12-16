"""T1: cortes bruscos na montagem determinística e continuidade da câmera.

Regressões:
- corte interno agendado colado na virada da batida criava trechos de
  7-13 quadros (piscadas) no registro e no TSX;
- a variante do reenquadramento (punch/lado/espelho) reiniciava a cada
  batida e repetia a mesma variante em cortes seguidos;
- o CutoutSticker reiniciava a ondulação/rotação no tempo local da Sequence e
  usava `localFrame` (deslocado por `enterFrame`) no zoom da câmera, gerando
  pulos a cada corte/batida.
"""
from __future__ import annotations

from pathlib import Path

from dramamuse import remotion_m4, remotion_tsx

KIT = Path(remotion_m4.__file__).resolve().parent / "remotion_kit/src/components/HorrorKit.tsx"


def _palavras(inicio: int, fim: int, passo: int = 12):
    return [
        {"text": f"palavra{i}", "startFrame": frame, "endFrame": frame + 8}
        for i, frame in enumerate(range(inicio, fim, passo))
    ]


def _batida(recorte: str, inicio: int, fim: int, **extra):
    base = {
        "recorte": recorte,
        "inicio_frame": inicio,
        "fim_frame": fim,
        "apoio": [],
        "escala": "hero",
        "entrada": "slide",
        "composicao": "solo_close",
    }
    base.update(extra)
    return base


def _plano_um_ato(batidas: list[dict]) -> dict:
    return {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0,
            "fim_frame": batidas[-1]["fim_frame"],
            "paleta": "noir",
            "fundo_id": None,
            "titulo": "",
            "batidas": batidas,
        }],
    }


def test_corte_interno_respeita_margem_da_batida_sem_encurtar_trecho():
    margem = remotion_m4.MARGEM_CORTE_BATIDA
    assert margem >= 15, "margem de 4 quadros colava corte na virada da batida"
    assert remotion_tsx.MARGEM_CORTE_BATIDA == margem
    plano = _plano_um_ato([
        _batida("a", 0, 116),
        _batida("a", 116, 240),
        _batida("a", 240, 360),
        _batida("a", 360, 480),
    ])
    captions = [{"words": _palavras(0, 480)}]
    registro: list[dict] = []
    tsx = remotion_m4.gerar_tsx_deterministico(
        plano, [], 480, captions, registro_cortes=registro,
    )
    trechos = remotion_m4.plano_de_trechos(plano, [], 480, captions)
    assert remotion_m4.cortes_dos_trechos(trechos) == [
        {**c, "tempo_s": round(c["frame"] / remotion_m4.FPS, 3)}
        for c in registro
    ]
    # Nenhum trecho curto (piscada) e o ritmo de reenquadro continua existindo.
    duracoes = [t.frame_fim - t.frame_inicio for t in trechos]
    assert min(duracoes) >= margem, min(duracoes)
    internos = [t for t in trechos if t.tipo in remotion_m4.TIPOS_CORTE]
    assert len(internos) >= 2, "ritmo de cortes internos sumiu"
    for t in internos:
        batida = next(
            b for b in plano["atos"][0]["batidas"]
            if b["inicio_frame"] <= t.frame_inicio < b["fim_frame"]
        )
        assert t.frame_inicio - batida["inicio_frame"] >= margem
        assert batida["fim_frame"] - t.frame_inicio >= margem
    assert "<Sequence" in tsx and "reframe={true}" in tsx


def test_reenquadros_seguidos_nao_repetem_variante_entre_batidas():
    plano = _plano_um_ato([
        _batida("a", 0, 200),
        _batida("a", 200, 400),
        _batida("a", 400, 600),
    ])
    captions = [{"words": _palavras(0, 600)}]
    trechos = remotion_m4.plano_de_trechos(plano, [], 600, captions)
    variantes = [t.tipo for t in trechos if t.tipo in remotion_m4.TIPOS_CORTE]
    assert len(variantes) >= 3
    assert all(a != b for a, b in zip(variantes, variantes[1:], strict=False)), variantes


def test_camera_do_recorte_usa_tempo_do_ato_e_nao_zera_no_corte():
    kit = KIT.read_text(encoding="utf-8")
    recorte = kit[kit.index("export const CutoutSticker"):kit.index("export const KineticTitle")]
    assert "cameraStart + frame" in recorte
    assert "cameraStart + localFrame" not in recorte
    assert "Math.sin(tempoCamera * 0.08)" in recorte
    assert "Math.sin(tempoCamera * 0.045)" in recorte
    assert "interpolate(tempoCamera, [0, cameraFrames]" in recorte


def test_ritmo_de_reenquadro_sobrevive_em_batidas_curtas_como_no_t1():
    """Batidas de ~2 s (como as do dossie) ainda recebem cortes com a margem.

    Uma margem grande demais (1 s de cada lado) zerava os reenquadros no T1:
    as batidas tem 34-88 quadros e o corte sumia junto com a piscada.
    """
    duracoes = [60, 56, 64, 60, 73, 77, 63, 59, 34, 86, 68, 60, 60, 65, 60]
    batidas = []
    cursor = 0
    for duracao in duracoes:
        batidas.append(_batida("a", cursor, cursor + duracao))
        cursor += duracao
    plano = _plano_um_ato(batidas)
    captions = [{"words": _palavras(0, cursor, passo=11)}]
    trechos = remotion_m4.plano_de_trechos(plano, [], cursor, captions)
    internos = [t for t in trechos if t.tipo in remotion_m4.TIPOS_CORTE]
    assert len(internos) >= 8, internos
    assert min(t.frame_fim - t.frame_inicio for t in trechos) == remotion_m4.MARGEM_CORTE_BATIDA
    for t in internos:
        batida = next(
            b for b in batidas
            if b["inicio_frame"] <= t.frame_inicio < b["fim_frame"]
        )
        assert t.frame_inicio - batida["inicio_frame"] >= remotion_m4.MARGEM_CORTE_BATIDA
        assert batida["fim_frame"] - t.frame_inicio >= remotion_m4.MARGEM_CORTE_BATIDA


def test_recorte_sem_borda_preserva_transparencia(tmp_path):
    from PIL import Image, ImageDraw

    origem = tmp_path / "figura.png"
    destino = tmp_path / "recorte.png"
    img = Image.new("RGB", (100, 100), "white")
    ImageDraw.Draw(img).rectangle((20, 20, 80, 80), fill="black")
    img.save(origem)
    remotion_m4.recortar_sticker(origem, destino, borda_px=0)
    with Image.open(destino) as recorte:
        assert recorte.getpixel((0, 0))[3] == 0
        assert recorte.getpixel((30, 30)) == (0, 0, 0, 255)
