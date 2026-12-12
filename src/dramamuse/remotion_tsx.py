"""Composicao deterministica do `src/Episode.tsx` a partir do plano visual.

Puro Python (json + constantes do dominio), sem PIL, requests, node ou render:
recebe o plano e o manifest de assets e devolve o TSX. Extraido de
`remotion_m4`; la os nomes seguem reexportados para os clientes antigos.
"""
from __future__ import annotations

import json
from typing import Any

from .plano_visual import GRAFICOS_VALIDOS, SFX_VALIDOS

_SFX_DURACOES: dict[str, int] = {
    "boom": 36,
    "knock": 45,
    "whoosh": 15,
    "ring": 66,
}
_SFX_VOLUMES: dict[str, float] = {
    "boom": 0.65,
    "knock": 0.7,
    "whoosh": 0.45,
    "ring": 0.35,
}


def _dividir_documento(texto: str) -> tuple[str, str, str | None]:
    """Extrai (label, quote, sublabel) do texto livre `documento` de uma batida."""
    limpo = texto.strip()
    if " — " in limpo:
        label, resto = limpo.split(" — ", 1)
        if " / " in resto:
            quote, sublabel = resto.split(" / ", 1)
            return label.strip() or "CASE FILE", quote.strip() or limpo, sublabel.strip() or None
        return label.strip() or "CASE FILE", resto.strip() or limpo, None
    if " / " in limpo:
        partes = [p.strip() for p in limpo.split(" / ", 2) if p.strip()]
        if len(partes) == 3:
            return partes[0], partes[1], partes[2]
        if len(partes) == 2:
            return "DOSSIER", partes[0], partes[1]
    return "CASE FILE", limpo or "CLASSIFIED", None


def _from_para_entrada(entrada: str, indice_batida: int, composicao: str) -> str:
    """Traduz `entrada` e `composicao` do plano para a prop `from` do CutoutSticker."""
    if composicao == "entrada_lateral":
        return "left" if indice_batida % 2 == 0 else "right"
    if entrada in ("slam", "zoom"):
        return "scale"
    if entrada == "slide":
        return "left" if indice_batida % 2 == 0 else "right"
    return "bottom"


def _layout_batida(
    batida: dict[str, Any],
    arquivos_recorte: dict[str, str],
    *,
    indice_global: int,
    eh_fecho: bool,
) -> list[dict[str, Any]]:
    """Calcula posicao, escala e entrada deterministica dos cutouts de uma batida."""
    def _src(rid: str) -> str:
        return arquivos_recorte.get(rid, f"assets/{rid}.png")

    rid = str(batida["recorte"])
    apoio = [str(aid) for aid in (batida.get("apoio") or [])]
    escala = str(batida.get("escala") or "hero")
    entrada = str(batida.get("entrada") or "drift")
    tem_carimbo = bool(batida.get("carimbo"))
    tem_documento = bool(batida.get("documento"))
    tem_grafico = isinstance(batida.get("grafico"), dict)
    composicao = str(
        batida.get("composicao")
        or ("trio" if len(apoio) >= 2 else "lado_a_lado" if len(apoio) == 1 else "solo_close")
    )
    from_main = _from_para_entrada(entrada, indice_global, composicao)
    rot_sinal = -1 if indice_global % 2 == 0 else 1

    if eh_fecho:
        return [{
            "src": _src(rid),
            "x": 540,
            "y": 910 if tem_carimbo else 860,
            "width": 860,
            "from": "scale",
            "enterFrame": 0,
            "rotateDeg": 0,
            "floatAmp": 10,
            "zIndex": 12,
        }]

    if tem_grafico:
        x_graf = (
            460 if (composicao == "entrada_lateral" and from_main == "left")
            else 620 if composicao == "entrada_lateral"
            else 540
        )
        return [{
            "src": _src(rid),
            "x": x_graf,
            "y": 1020,
            "width": 480,
            "from": from_main,
            "enterFrame": 4,
            "rotateDeg": rot_sinal * 2,
            "floatAmp": 7,
            "zIndex": 10,
        }]

    if composicao == "entrada_lateral":
        lado = from_main if from_main in ("left", "right") else (
            "left" if indice_global % 2 == 0 else "right"
        )
        return [{
            "src": _src(rid),
            "x": 450 if lado == "left" else 630,
            "y": 940 if tem_carimbo else (780 if tem_documento else 890),
            "width": 720 if escala == "hero" else 520,
            "from": lado,
            "enterFrame": 0,
            "rotateDeg": 3 if lado == "left" else -3,
            "floatAmp": 8,
            "zIndex": 10,
        }]

    if composicao == "lado_a_lado":
        main_esq = indice_global % 2 == 0
        y_base = 930 if tem_carimbo else (770 if tem_documento else 870)
        stickers = [{
            "src": _src(rid),
            "x": 340 if main_esq else 740,
            "y": y_base,
            "width": 620 if escala == "hero" else 500,
            "from": "left" if main_esq else "right",
            "enterFrame": 0,
            "rotateDeg": -2 if main_esq else 2,
            "floatAmp": 8,
            "zIndex": 10,
        }]
        if apoio:
            stickers.append({
                "src": _src(apoio[0]),
                "x": 760 if main_esq else 320,
                "y": min(1040, y_base + 30),
                "width": 470,
                "from": "right" if main_esq else "left",
                "enterFrame": 4,
                "rotateDeg": 3 if main_esq else -3,
                "floatAmp": 7,
                "zIndex": 7,
            })
        return stickers

    if composicao == "objeto_frente":
        y_main = 910 if tem_carimbo else (740 if tem_documento else 810)
        stickers = [{
            "src": _src(rid),
            "x": 490,
            "y": y_main,
            "width": 680 if escala == "hero" else 540,
            "from": from_main,
            "enterFrame": 0,
            "rotateDeg": rot_sinal * 2,
            "floatAmp": 7,
            "zIndex": 7,
        }]
        if apoio:
            stickers.append({
                "src": _src(apoio[0]),
                "x": 640,
                "y": min(1060, y_main + 190),
                "width": 510,
                "from": "bottom",
                "enterFrame": 4,
                "rotateDeg": -rot_sinal * 3,
                "floatAmp": 6,
                "zIndex": 12,
            })
        return stickers

    if composicao == "trio":
        y_main = 920 if tem_carimbo else (760 if tem_documento else 840)
        stickers = [{
            "src": _src(rid),
            "x": 540,
            "y": y_main,
            "width": 640 if escala == "hero" else 520,
            "from": from_main,
            "enterFrame": 0,
            "rotateDeg": 0,
            "floatAmp": 8,
            "zIndex": 11,
        }]
        if len(apoio) >= 1:
            stickers.append({
                "src": _src(apoio[0]),
                "x": 240,
                "y": min(1040, y_main + 90),
                "width": 440,
                "from": "left",
                "enterFrame": 4,
                "rotateDeg": -4,
                "floatAmp": 7,
                "zIndex": 7,
            })
        if len(apoio) >= 2:
            stickers.append({
                "src": _src(apoio[1]),
                "x": 840,
                "y": min(1040, y_main + 90),
                "width": 440,
                "from": "right",
                "enterFrame": 6,
                "rotateDeg": 4,
                "floatAmp": 7,
                "zIndex": 7,
            })
        return stickers

    return [{
        "src": _src(rid),
        "x": 540,
        "y": 940 if tem_carimbo else (760 if tem_documento else 860),
        "width": 760 if escala == "hero" else 540,
        "from": from_main,
        "enterFrame": 0,
        "rotateDeg": rot_sinal * 2,
        "floatAmp": 8,
        "zIndex": 10,
    }]


def gerar_tsx_deterministico(
    plano: dict[str, Any],
    assets: list[dict[str, Any]],
    total_frames: int,
) -> str:
    """Gera `src/Episode.tsx` deterministico a partir de `plano_visual.json` usando `HorrorKit`."""
    arquivos_recorte = {
        str(a["id"]): str(a["file"])
        for a in assets
        if a.get("kind") == "cutout" and a.get("id") and a.get("file")
    }
    arquivos_fundo = {
        str(a["id"]): str(a["file"])
        for a in assets
        if a.get("kind") == "bg" and a.get("id") and a.get("file")
    }
    recortes_por_id = {
        str(item["id"]): item
        for item in (plano.get("recortes") or [])
        if isinstance(item, dict) and item.get("id")
    }
    atos = list(plano.get("atos") or [])
    total_batidas = sum(len(ato.get("batidas") or []) for ato in atos)

    usa_title = False
    usa_doc = False
    usa_stamp = False
    usa_grafico = False

    impact_frames: set[int] = set()
    sfx_seqs: list[str] = []
    blocos_atos: list[str] = []

    indice_global = 0
    ameaca_anterior: tuple[bool, str | None] | None = None

    for ato in atos:
        ato_inicio = int(ato["inicio_frame"])
        ato_fim = int(ato["fim_frame"])
        ato_dur = max(1, ato_fim - ato_inicio)
        paleta = str(ato.get("paleta") or "noir")
        fundo_id = ato.get("fundo_id")
        bg_image: str | None = None
        if isinstance(fundo_id, str) and fundo_id:
            bg_image = arquivos_fundo.get(fundo_id) if assets else f"assets/{fundo_id}.png"

        if ato_inicio > 0:
            impact_frames.add(ato_inicio)

        shake_rel: set[int] = set()
        batidas_jsx: list[str] = []

        for batida in (ato.get("batidas") or []):
            b_inicio = int(batida["inicio_frame"])
            b_fim = int(batida["fim_frame"])
            b_rel = max(0, b_inicio - ato_inicio)
            b_dur = max(1, b_fim - b_inicio)
            eh_fecho = indice_global == total_batidas - 1

            rec_info = recortes_por_id.get(str(batida["recorte"])) or {}
            eh_ameaca = rec_info.get("ameaca") is True
            pose_atual = (eh_ameaca, str(rec_info.get("pose")) if eh_ameaca and rec_info.get("pose") else None)
            if (
                ameaca_anterior is not None
                and b_inicio > 0
                and pose_atual != ameaca_anterior
                and (pose_atual[0] or ameaca_anterior[0])
            ):
                impact_frames.add(b_inicio)
            ameaca_anterior = pose_atual

            if batida.get("entrada") == "slam":
                shake_rel.add(b_rel)

            for efeito in (batida.get("sfx") or []):
                nome = str(efeito.get("arquivo") or "").removesuffix(".mp3")
                if nome not in SFX_VALIDOS:
                    continue
                frame_sfx = int(efeito["frame"])
                if nome == "boom" and ato_inicio <= frame_sfx < ato_fim:
                    shake_rel.add(frame_sfx - ato_inicio)
                if 0 <= frame_sfx < total_frames:
                    dur_sfx = min(_SFX_DURACOES.get(nome, 30), max(1, total_frames - frame_sfx))
                    vol_sfx = _SFX_VOLUMES.get(nome, 0.55)
                    sfx_seqs.append(
                        f'      <Sequence from={{{frame_sfx}}} durationInFrames={{{dur_sfx}}}>\n'
                        f'        <Audio src={{staticFile("sfx/{nome}.mp3")}} volume={{{vol_sfx}}} />\n'
                        f"      </Sequence>"
                    )

            stickers = _layout_batida(
                batida,
                arquivos_recorte,
                indice_global=indice_global,
                eh_fecho=eh_fecho,
            )
            camadas: list[str] = []
            for st in stickers:
                camadas.append(
                    "          <CutoutSticker\n"
                    f"            src={{{json.dumps(st['src'], ensure_ascii=False)}}}\n"
                    f"            x={{{st['x']}}}\n"
                    f"            y={{{st['y']}}}\n"
                    f"            width={{{st['width']}}}\n"
                    f'            from="{st["from"]}"\n'
                    f"            enterFrame={{{st['enterFrame']}}}\n"
                    f"            rotateDeg={{{st['rotateDeg']}}}\n"
                    f"            floatAmp={{{st['floatAmp']}}}\n"
                    f"            zIndex={{{st['zIndex']}}}\n"
                    "          />"
                )

            documento = batida.get("documento")
            if isinstance(documento, str) and documento.strip():
                usa_doc = True
                label, quote, sublabel = _dividir_documento(documento)
                sub_prop = (
                    f"\n            sublabel={{{json.dumps(sublabel, ensure_ascii=False)}}}"
                    if sublabel else ""
                )
                camadas.append(
                    "          <DocumentCard\n"
                    f"            label={{{json.dumps(label, ensure_ascii=False)}}}\n"
                    f"            quote={{{json.dumps(quote, ensure_ascii=False)}}}"
                    f"{sub_prop}\n"
                    "            x={540}\n"
                    "            y={1090}\n"
                    "            width={820}\n"
                    "            enterFrame={4}\n"
                    "          />"
                )

            carimbo = batida.get("carimbo")
            if isinstance(carimbo, str) and carimbo.strip():
                usa_stamp = True
                camadas.append(
                    "          <ChalkStamp\n"
                    f"            text={{{json.dumps(carimbo.strip(), ensure_ascii=False)}}}\n"
                    "            y={330}\n"
                    "            width={900}\n"
                    "            enterFrame={4}\n"
                    "          />"
                )

            grafico = batida.get("grafico")
            if isinstance(grafico, dict) and grafico.get("tipo") in GRAFICOS_VALIDOS:
                usa_grafico = True
                rotulos = [str(r) for r in (grafico.get("rotulos") or [])]
                valor = grafico.get("valor")
                valor_prop = (
                    f"\n            valor={{{json.dumps(valor, ensure_ascii=False)}}}"
                    if valor is not None else ""
                )
                camadas.append(
                    "          <ExplainerGraphic\n"
                    f'            tipo="{grafico["tipo"]}"\n'
                    f"            rotulos={{{json.dumps(rotulos, ensure_ascii=False)}}}"
                    f"{valor_prop}\n"
                    "            x={540}\n"
                    "            y={560}\n"
                    "            width={840}\n"
                    "            enterFrame={0}\n"
                    f'            palette="{paleta}"\n'
                    "          />"
                )

            batidas_jsx.append(
                f"        <Sequence from={{{b_rel}}} durationInFrames={{{b_dur}}}>\n"
                + "\n".join(camadas)
                + "\n        </Sequence>"
            )
            indice_global += 1

        titulo = str(ato.get("titulo") or "").strip()
        titulo_jsx = ""
        if titulo:
            usa_title = True
            tam = 84 if len(titulo) > 22 else (96 if len(titulo) > 16 else 110)
            titulo_jsx = (
                "        <KineticTitle\n"
                f"          title={{{json.dumps(titulo, ensure_ascii=False)}}}\n"
                "          y={175}\n"
                f"          size={{{tam}}}\n"
                "          enterFrame={0}\n"
                "        />\n"
            )

        stage_props = [f'palette="{paleta}"']
        if bg_image:
            stage_props.append(f"bgImage={{{json.dumps(bg_image, ensure_ascii=False)}}}")
        if paleta == "crimson" or not bg_image:
            stage_props.append("rings")
        if shake_rel:
            stage_props.append(f"shakeAtFrames={{{json.dumps(sorted(shake_rel))}}}")

        blocos_atos.append(
            f"      <Sequence from={{{ato_inicio}}} durationInFrames={{{ato_dur}}}>\n"
            f"        <Stage {' '.join(stage_props)}>\n"
            f"{titulo_jsx}"
            + "\n".join(batidas_jsx)
            + "\n        </Stage>\n"
            "      </Sequence>"
        )

    usa_impact = bool(impact_frames)
    kit_imports = ["Stage", "CutoutSticker"]
    if usa_title:
        kit_imports.append("KineticTitle")
    if usa_doc:
        kit_imports.append("DocumentCard")
    if usa_stamp:
        kit_imports.append("ChalkStamp")
    if usa_grafico:
        kit_imports.append("ExplainerGraphic")
    if usa_impact:
        kit_imports.append("ImpactFlash")

    impact_jsx = (
        f"\n      <ImpactFlash atFrames={{{json.dumps(sorted(impact_frames))}}} />"
        if usa_impact else ""
    )
    sfx_bloco = ("\n" + "\n".join(sfx_seqs)) if sfx_seqs else ""

    return (
        'import React from "react";\n'
        'import { AbsoluteFill, Audio, Sequence, staticFile } from "remotion";\n'
        f'import {{ {", ".join(kit_imports)} }} from "./components/HorrorKit";\n\n'
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        '    <Audio src={staticFile("sfx/drone.mp3")} volume={0.28} />\n'
        + "\n".join(blocos_atos)
        + impact_jsx
        + sfx_bloco
        + "\n  </AbsoluteFill>\n"
        ");\n"
    )
