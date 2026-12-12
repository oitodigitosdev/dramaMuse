"""Enquadramento único do T2: o Python calcula e o kit só interpola.

Coordenadas em fração do quadro (0..1). O kit recebe `zoom_ini`/`zoom_fim` e
`foco_*_ini`/`foco_*_fim` prontos: nada de recalcular movimento no Remotion.
O foco é o ponto da imagem que cai no centro horizontal e em `ANCORA_Y` da
janela. O fundo tem `SOBRA` de escala para o tremor/parallax nunca mostrarem
borda.
"""
from __future__ import annotations

import math
from collections.abc import Iterator

LARGURA = 1080
ALTURA = 1920
FPS = 30
ANCORA_Y = 0.4          # rosto/assunto posto a 40% da altura da janela
SOBRA_FUNDO = 1.08      # fundo escalado 8% além do quadro
MARGEM = 0.022          # reserva para tremor, punch e parallax

ZOOM_ENQUADRAMENTO = {"geral": 1.0, "medio": 1.45, "close": 2.1, "detalhe": 2.6}
ENQUADRAMENTOS_COM_ROSTO = ("close", "detalhe")
DURACAO_FLASH_S = 8 / 30.0
LIMITE_BRANCO_S = 0.4
LIMITE_FLASH_FRAMES = 12
JANELA_FUNDO = (-0.001, 1.001)  # a janela nunca encosta na borda do fundo


def ease(t: float) -> float:
    """Mesma curva do kit: Easing.inOut(Easing.sin)."""
    t = min(1.0, max(0.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _forca(enquadramento: str, intensidade: float) -> float:
    nitido = enquadramento in ENQUADRAMENTOS_COM_ROSTO
    return (intensidade or 0.5) * (0.4 if nitido else 1.0)


def zoom_no_instante(enquadramento: str, mov: str, intensidade: float,
                     t: float) -> float:
    """Zoom total do movimento (sem o punch de corte, que é margem)."""
    base = ZOOM_ENQUADRAMENTO.get(enquadramento, 1.0)
    forca = _forca(enquadramento, intensidade)
    e = ease(t)
    if mov == "push_in":
        z = base * (1 + 0.10 * forca * e)
    elif mov == "pull_out":
        z = base * (1 + (0.10 - 0.09 * forca * e))
    elif mov in ("pan_esq", "pan_dir"):
        z = base * 1.04
    elif mov == "punch_in":
        z = base * (1 + 0.30 * e)
    elif mov == "tremor":
        z = base * 1.03
    else:  # parada
        z = base * (1.006 + 0.01 * e)
    return min(3.2, max(1.0, z))


def _z_para_rosto(item: dict) -> tuple[float, float, float, float] | None:
    """Faixa de zoom em que o rosto cabe e fica ancorado dentro do fundo."""
    x0, y0, x1, y1 = zona_rosto(item)
    folga = 0.002
    # Fração do rosto que a janela consegue mostrar (sem depender da sobra).
    visivel_x = max(0.0, min(x1 / LARGURA, 1 + folga) -
                    max(x0 / LARGURA, -folga)) / max(1e-6, (x1 - x0) / LARGURA)
    visivel_y = max(0.0, min(y1 / ALTURA, 1 + folga) -
                    max(y0 / ALTURA, -folga)) / max(1e-6, (y1 - y0) / ALTURA)
    if visivel_x * visivel_y < 0.8 - 1e-6:
        return None
    cx = (x0 + x1) / 2 / LARGURA
    cy = (y0 + y1) / 2 / ALTURA
    largura = (x1 - x0) / LARGURA
    altura = (y1 - y0) / ALTURA
    if cy + folga <= 0 or 1 + folga - cy <= 0:
        return None
    z_min = max(ANCORA_Y / (cy + folga), (1 - ANCORA_Y) / (1 + folga - cy))
    z_max = 0.95 / max(1e-6, largura, altura)
    return cx, cy, z_min, z_max


def _resolver_rosto(item: dict, z0: float, z1: float) -> tuple[float, float] | None:
    """Garante rosto dentro da janela; None quando não há zoom que caiba."""
    faixa = _z_para_rosto(item)
    if faixa is None:
        return None
    _, _, z_min, z_max = faixa
    if z_min > z_max:
        return None
    return (min(max(z0, z_min), z_max), min(max(z1, z_min), z_max))


def caixa_no_quadro(item: dict) -> tuple[float, float, float, float]:
    """Caixa da camada/mascote em FRAÇÃO do quadro, igual ao kit.

    É a função única da geometria: diretor, enquadramento e QA usam só ela.
    O kit (`Cena.tsx`/`Mascote.tsx`) ancora o centro da base (`left = x*W`,
    `top = y*H`, `translate(-50%,-100%)`), desenha a imagem com
    `objectFit: contain` numa caixa de `altura*H` por `altura*H*aspecto` px e,
    fora das entradas/poses, escala 1. Logo a largura em fração do quadro é
    `altura * aspecto * ALTURA / LARGURA` — o aspecto sozinho não basta porque
    o quadro é 9:16, não quadrado. Espelhar não muda a caixa.
    """
    altura = float(item.get("altura", 0.3))
    aspecto = float(item.get("aspecto", 1.0) or 1.0)
    x = float(item.get("x", 0.5))
    base = float(item.get("y", 0.9))
    largura = max(1.0 / LARGURA, altura * aspecto * ALTURA / LARGURA)
    return (x - largura / 2, base - altura, x + largura / 2, base)


def _caixa(item: dict) -> tuple[float, float, float, float]:
    """A mesma caixa única, em px (para as contas do enquadramento/QA)."""
    x0, y0, x1, y1 = caixa_no_quadro(item)
    return (x0 * LARGURA, y0 * ALTURA, x1 * LARGURA, y1 * ALTURA)


def zona_rosto(item: dict) -> tuple[float, float, float, float]:
    """Os 30% de cima da caixa, em px."""
    x0, y0, x1, y1 = _caixa(item)
    return (x0, y0, x1, y0 + 0.3 * (y1 - y0))


def _item_alvo(cena_props: dict, alvo: str | None) -> dict | None:
    if not alvo:
        return None
    if alvo == "mascote":
        return cena_props.get("mascote")
    for camada in cena_props.get("camadas") or []:
        if (camada.get("id") or camada.get("src")) == alvo:
            return camada
    return None


def foco_do_alvo(cena_props: dict, alvo: str | None,
                 enquadramento: str) -> tuple[float, float]:
    item = _item_alvo(cena_props, alvo)
    if item is None:
        return 0.5, ANCORA_Y
    x0, y0, x1, y1 = _caixa(item)
    if item.get("deitado"):
        # Pegada impressa no chão: o centro do desenho, não o "rosto".
        return ((x0 + x1) / 2 / LARGURA, (y0 + y1) / 2 / ALTURA)
    if enquadramento in ("close", "detalhe"):
        # Centro da zona de rosto (30% de cima da caixa).
        return ((x0 + x1) / 2 / LARGURA,
                (y0 + 0.15 * (y1 - y0)) / ALTURA)
    return ((x0 + x1) / 2 / LARGURA, (y0 + y1) / 2 / ALTURA)


def limites_foco(zoom: float) -> tuple[float, float, float, float]:
    """Intervalo de foco que mantém a janela dentro do quadro (0..1)."""
    z = max(1e-6, zoom)
    folga = -0.004  # nunca encosta na borda (tremor/parallax têm reserva)
    fx_min = 0.5 / z - folga
    fx_max = 1 - 0.5 / z + folga
    fy_min = ANCORA_Y / z - folga
    fy_max = 1 - (1 - ANCORA_Y) / z + folga
    return fx_min, fx_max, fy_min, fy_max


def limitar_foco(fx: float, fy: float, zoom: float) -> tuple[float, float]:
    fx_min, fx_max, fy_min, fy_max = limites_foco(zoom)
    if fx_min > fx_max:  # zoom 1: usa o centro, a sobra cobre o tremor
        fx_min = fx_max = 0.5
    if fy_min > fy_max:
        fy_min = fy_max = ANCORA_Y
    return min(fx_max, max(fx_min, fx)), min(fy_max, max(fy_min, fy))


def inicio_visivel(cena_props: dict, item: dict | None) -> float:
    if item is None:
        return float(cena_props.get("ini", 0.0))
    if item.get("aparece_em") is not None:
        return float(item["aparece_em"])
    atraso = float(item.get("atraso_s") or 0.0)
    if atraso >= 0:
        return float(cena_props.get("ini", 0.0)) + atraso
    return float(cena_props.get("fim", 0.0)) + atraso


def fim_visivel(cena_props: dict, item: dict | None) -> float:
    if item is None or item.get("sai_em") is None:
        return float(cena_props.get("fim", 0.0))
    return float(item["sai_em"])


# Regra de corte de rosto: entre 15% e 85% visível não vale; ou some, ou aparece.
BANDA_ROSTO = (0.15, 0.85)


def faces_da_cena(cena_props: dict) -> list[tuple[str, dict]]:
    """(nome, item) dos rostos que a regra de corte protege."""
    faces: list[tuple[str, dict]] = []
    for camada in cena_props.get("camadas") or []:
        if camada.get("plano") not in ("meio", "frente"):
            continue
        if camada.get("deitado") or camada.get("silhueta"):
            continue
        # Objetos não têm rosto: a caixa de cima da cena não entra nesta regra.
        if camada.get("papel") == "objeto":
            continue
        faces.append((camada.get("id") or camada.get("src") or "camada", camada))
    mascote = cena_props.get("mascote")
    if mascote:
        faces.append(("mascote", mascote))
    return faces


def visibilidade_rosto(item: dict, zoom: float, fx: float, fy: float) -> float:
    """Fração da zona de rosto que a janela do plano mostra."""
    return _cobertura_caixa(zona_rosto(item), zoom, fx, fy)


def visibilidade_maxima(item: dict, zoom: float) -> float:
    """Melhor fração possível do rosto: limitada pela imagem e pela janela."""
    zona = zona_rosto(item)
    largura = max(1.0, zona[2] - zona[0])
    altura = max(1.0, zona[3] - zona[1])
    area = largura * altura
    dentro = (max(0.0, min(zona[2], LARGURA) - max(zona[0], 0.0))
              * max(0.0, min(zona[3], ALTURA) - max(zona[1], 0.0)))
    jan_w = LARGURA / max(1e-6, zoom)
    jan_h = ALTURA / max(1e-6, zoom)
    return (dentro / area) * min(1.0, jan_w / largura) * min(1.0, jan_h / altura)


def rostos_na_banda(cena_props: dict, zoom: float, fx: float, fy: float,
                    alvo: str | None = None,
                    estrito: bool = True) -> list[str]:
    """Rostos cortados entre 15% e 85% visível.

    No diretor automático (`estrito`) só fica fora da regra o rosto que nem no
    melhor enquadramento passa de 15% (figura maior que a janela). No roteiro
    rico dirigido à mão, a regra antiga continua: só entra se o rosto pudesse
    aparecer inteiro (≥85%).
    """
    ruins: list[str] = []
    for nome, item in faces_da_cena(cena_props):
        vis = visibilidade_rosto(item, zoom, fx, fy)
        if not (BANDA_ROSTO[0] + 1e-6 < vis < BANDA_ROSTO[1] - 1e-6):
            continue
        maximo = visibilidade_maxima(item, zoom)
        if estrito:
            if maximo > BANDA_ROSTO[0] + 1e-6:
                ruins.append(nome)
        elif maximo >= BANDA_ROSTO[1] - 1e-6:
            ruins.append(nome)
    return ruins


def ajustar_foco_banda(cena_props: dict, zoom: float, fx: float, fy: float,
                       alvo: str | None = None,
                       estrito: bool = True) -> tuple[float, float]:
    """Move o foco até nenhum rosto ficar entre 15% e 85% visível."""
    if not rostos_na_banda(cena_props, zoom, fx, fy, alvo, estrito):
        return fx, fy
    melhor = (len(rostos_na_banda(cena_props, zoom, fx, fy, alvo, estrito)),
              fx, fy)
    for dx in (0.0, -0.03, 0.03, -0.06, 0.06, -0.09, 0.09, -0.12, 0.12):
        for dy in (0.0, -0.03, 0.03, -0.06, 0.06, -0.09, 0.09):
            cx, cy = limitar_foco(fx + dx, fy + dy, zoom)
            ruins = rostos_na_banda(cena_props, zoom, cx, cy, alvo, estrito)
            if len(ruins) < melhor[0]:
                melhor = (len(ruins), cx, cy)
            if not ruins:
                return cx, cy
    return melhor[1], melhor[2]


def _pontos(cena: dict, mov: str, alvo: str | None, estrito: bool,
            fx: float, fy: float, z0: float, z1: float) -> tuple[float, ...]:
    desvio = {"pan_esq": 0.025, "pan_dir": -0.025}.get(mov, 0.0)
    p0 = limitar_foco(fx + desvio, fy, z0)
    p1 = limitar_foco(fx - desvio, fy, z1)
    p0 = ajustar_foco_banda(cena, z0, *p0, alvo, estrito)
    p1 = ajustar_foco_banda(cena, z1, *p1, alvo, estrito)
    return (*p0, *p1)


def resolver_planos(cena_props: dict, planos: list[dict], intensidade: float,
                    fps: int = FPS) -> list[dict]:
    """Calcula zoom/foco prontos para o kit, ajustando o alvo que ainda não entrou."""
    estrito = bool(cena_props.get("composicao_auto"))
    resolvidos: list[dict] = []
    for i, bruto in enumerate(planos):
        plano = dict(bruto)
        alvo = plano.get("alvo")
        enq = plano.get("enquadramento", "geral")
        item = None
        if alvo:
            item = _item_alvo(cena_props, alvo)
            if item is None:
                enq, alvo = "geral", None
            else:
                aparece = inicio_visivel(cena_props, item)
                if aparece > float(plano["ini"]) + 1e-3:
                    # O close só vale depois que o alvo está visível.
                    if i > 0 and aparece < float(plano["fim"]) - 0.4:
                        plano["ini"] = round(aparece, 3)
                        resolvidos[-1]["fim"] = round(aparece, 3)
                    else:
                        enq, alvo, item = "geral", None, None
        mov = plano.get("mov", "parada")
        deitado = bool(item is not None and item.get("deitado"))
        z0 = zoom_no_instante(enq, mov, intensidade, 0.0)
        z1 = zoom_no_instante(enq, mov, intensidade, 1.0)
        if enq == "geral" and plano.get("quadro_inteiro"):
            z0 = z1 = ZOOM_ENQUADRAMENTO["geral"]
        if item is not None and enq in ENQUADRAMENTOS_COM_ROSTO and not deitado:
            ajuste = _resolver_rosto(item, z0, z1)
            cabe = (ajuste is not None and
                    visibilidade_maxima(item, min(ajuste)) >= BANDA_ROSTO[1] - 1e-6)
            if not cabe:
                # Rosto não cabe no fundo nesse enquadramento: vira geral.
                enq, alvo, item = "geral", None, None
                z0 = zoom_no_instante(enq, mov, intensidade, 0.0)
                z1 = zoom_no_instante(enq, mov, intensidade, 1.0)
            else:
                z0, z1 = ajuste
        fx, fy = foco_do_alvo(cena_props, alvo, enq)
        dica = plano.get("foco")
        if isinstance(dica, dict):
            fx = min(1.0, max(0.0, float(dica.get("x", fx))))
            fy = min(1.0, max(0.0, float(dica.get("y", fy))))

        fx0, fy0, fx1, fy1 = _pontos(cena_props, mov, alvo, estrito, fx, fy, z0, z1)
        # Close/detalhe que ainda corta um rosto vizinho abre o quadro até
        # nenhum rosto ficar entre 15% e 85% (ou até o limite do quadro).
        if enq in ENQUADRAMENTOS_COM_ROSTO and item is not None and not deitado:
            for _ in range(7):
                ruins = (rostos_na_banda(cena_props, z0, fx0, fy0, estrito=estrito)
                         + rostos_na_banda(cena_props, z1, fx1, fy1, estrito=estrito))
                if not ruins or max(z0, z1) <= 1.001:
                    break
                z0, z1 = max(1.0, z0 * 0.86), max(1.0, z1 * 0.86)
                fx0, fy0, fx1, fy1 = _pontos(cena_props, mov, alvo, estrito, fx, fy, z0, z1)
        if (estrito and enq in ENQUADRAMENTOS_COM_ROSTO
                and max(z0, z1) <= 1.02):
            # O close/detalhe só cabia cortando um rosto vizinho: abre de vez e
            # assume o `geral` (o plano deixa de prometer um rosto grande).
            enq, alvo = "geral", None
        base = ZOOM_ENQUADRAMENTO.get(enq, 1.0)
        resolvidos.append({
            "ini": round(float(plano["ini"]), 3),
            "fim": round(float(plano["fim"]), 3),
            "zoom": base,
            "zoom_ini": round(z0, 4),
            "zoom_fim": round(z1, 4),
            "foco_x": round(fx, 4),
            "foco_y": round(fy, 4),
            "foco_x_ini": round(fx0, 4),
            "foco_x_fim": round(fx1, 4),
            "foco_y_ini": round(fy0, 4),
            "foco_y_fim": round(fy1, 4),
            "mov": mov,
            "enquadramento": enq,
            "alvo": alvo,
        })
        if plano.get("respiro"):
            # Plano de respiro do diretor: o QA isenta o quadro sem figura.
            resolvidos[-1]["respiro"] = True
    return resolvidos


def _arredondar_frame(valor: float) -> int:
    """Equivalente a Math.round no kit, inclusive nas meias unidades."""
    return math.floor(valor + 0.5)


def tempos_do_plano(cena: dict, plano: dict, fps: int = FPS) -> Iterator[float]:
    """Instantes de quadros ativos do plano, descontado o escuro do gancho."""
    inicio_cena = float(cena["ini"])
    ini = math.ceil((plano["ini"] - inicio_cena - 1e-6) * fps)
    fim = math.ceil((plano["fim"] - inicio_cena - 1e-6) * fps)
    frames_cena = max(1, _arredondar_frame((cena["fim"] - inicio_cena) * fps))
    gancho = cena.get("gancho") or {}
    escuro = _arredondar_frame(float(gancho.get("escuro_s", 0)) * fps)
    for frame in range(max(0, ini, escuro), min(fim, frames_cena)):
        yield inicio_cena + frame / fps


def camera_no_instante(cena: dict, plano: dict, t: float,
                      fps: int = FPS) -> tuple[float, float, float]:
    """Zoom e foco efetivos no quadro de Cena.tsx e Camera.tsx."""
    frame = max(0, _arredondar_frame((t - cena["ini"]) * fps))
    tempo = cena["ini"] + frame / fps
    frames = max(1, _arredondar_frame((plano["fim"] - plano["ini"]) * fps))
    local = max(0, min(frames - 1, _arredondar_frame((tempo - plano["ini"]) * fps)))
    e = ease(local / max(1, frames - 1))
    z = plano["zoom_ini"] + (plano["zoom_fim"] - plano["zoom_ini"]) * e
    fx = plano["foco_x_ini"] + (plano["foco_x_fim"] - plano["foco_x_ini"]) * e
    fy = plano["foco_y_ini"] + (plano["foco_y_fim"] - plano["foco_y_ini"]) * e
    if local < 3:
        z *= 1 + 0.04 * (1 - local / 3)

    shake = max((10 * (1 - (tempo - efeito["t"]) / 0.35)
                 for efeito in cena.get("efeitos") or []
                 if efeito["tipo"] == "tremor" and 0 <= tempo - efeito["t"] <= 0.35),
                default=0)
    gancho = cena.get("gancho")
    if gancho:
        k = frame - max(0, _arredondar_frame(gancho["escuro_s"] * fps))
        dur = max(1, gancho["frames"])
        if 0 <= k < dur:
            z *= gancho["zoom_ini"] + (gancho["zoom_fim"] - gancho["zoom_ini"]) * k / dur
            if gancho.get("tremor"):
                shake = max(shake, 9 * (1 - k / dur))
    if (cena.get("mascote") or {}).get("pose") == "correndo":
        shake = max(shake, 2)

    dx = math.sin(local * 3.7) * shake
    dy = math.cos(local * 4.9) * shake
    camera = cena.get("camera") or {}
    if plano.get("mov", camera.get("mov")) == "tremor":
        forca = camera.get("intensidade", 0.5)
        if plano.get("enquadramento") in ENQUADRAMENTOS_COM_ROSTO:
            forca *= 0.4
        amplitude = (3 + forca * 8) * 0.5
        dx += (math.sin(local * 2.7) + math.sin(local * 7.3) * 0.45) * amplitude
        dy += (math.cos(local * 3.1) + math.sin(local * 5.7) * 0.4) * amplitude
    return z, fx - dx / (LARGURA * z), fy - dy / (ALTURA * z)


def janela(zoom: float, foco_x: float, foco_y: float) -> tuple[float, float, float, float]:
    """Área da imagem visível: (x0, y0, x1, y1) em fração do quadro."""
    meia = 0.5 / zoom
    return (foco_x - meia, foco_y - ANCORA_Y / zoom,
            foco_x + meia, foco_y + (1 - ANCORA_Y) / zoom)


def cobertura_item(cena: dict, item: dict, plano: dict, t: float) -> float:
    """Fração da caixa do item que a janela do plano mostra no instante t (s)."""
    return _cobertura_caixa(_caixa(item), *camera_no_instante(cena, plano, t))


def cobertura_zona(cena: dict, item: dict, plano: dict, t: float) -> float:
    """Fração da zona de rosto que a janela do plano mostra no instante t (s)."""
    return visibilidade_rosto(item, *camera_no_instante(cena, plano, t))


def _cobertura_caixa(caixa: tuple[float, float, float, float],
                     zoom: float, fx: float, fy: float) -> float:
    x0, y0, x1, y1 = caixa
    area = max(1.0, (x1 - x0) * (y1 - y0))
    jan = janela(zoom, fx, fy)
    jan_px = (jan[0] * LARGURA, jan[1] * ALTURA, jan[2] * LARGURA, jan[3] * ALTURA)
    inter = (max(0.0, min(x1, jan_px[2]) - max(x0, jan_px[0]))
             * max(0.0, min(y1, jan_px[3]) - max(y0, jan_px[1])))
    return inter / area


def rosto_alvo_em_quadro(item: dict, zoom: float, fx: float, fy: float) -> bool:
    _, y0, _, y1 = zona_rosto(item)
    centro_y = (((y0 + y1) / (2 * ALTURA)) - fy) * zoom + ANCORA_Y
    return (0.25 <= centro_y <= 0.60
            and visibilidade_rosto(item, zoom, fx, fy) >= BANDA_ROSTO[1] - 1e-6)


def dentro_do_fundo(rect: tuple[float, float, float, float]) -> bool:
    folga = 1e-3  # arredondamento das props (4 casas)
    return (rect[0] >= JANELA_FUNDO[0] - folga and
            rect[1] >= JANELA_FUNDO[0] - folga and
            rect[2] <= JANELA_FUNDO[1] + folga and
            rect[3] <= JANELA_FUNDO[1] + folga)


def opacidade_flash(dt: float) -> float:
    """2 frames a 70% e decaimento em 6 frames (0 a 1)."""
    if dt < 0 or dt >= DURACAO_FLASH_S:
        return 0.0
    if dt <= 2 / FPS:
        return 0.7
    return 0.7 * (1 - (dt - 2 / FPS) / (6 / FPS))


def limitar_flashes(efeitos: list[dict], transicao: str,
                    maximo: int = 2) -> list[dict]:
    """No máximo 2 flashes por cena (o de transição conta), nunca somando branco."""
    flashes = [e for e in efeitos if e.get("tipo") == "flash"]
    sobra = maximo - (1 if transicao == "flash" else 0)
    if len(flashes) <= sobra:
        return efeitos
    manter = {id(e) for e in flashes[:sobra]}
    return [e for e in efeitos if e.get("tipo") != "flash" or id(e) in manter]
