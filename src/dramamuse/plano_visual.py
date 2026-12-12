"""Validacao pura do plano visual do renderer Remotion.

Sem I/O, rede, PIL ou node: so as constantes do dominio e as checagens da
fronteira que o diretor do plano precisa cumprir. Extraido de `remotion_m4`
para os clientes e os testes importarem a validacao sem arrastar o render;
`remotion_m4` reexporta `_validar_plano`, `_validar_exigencias_de_historia` e
as constantes, entao os imports antigos continuam valendo.
"""
from __future__ import annotations

import re
from typing import Any, TypeGuard

SFX_VALIDOS = ("boom", "knock", "whoosh", "ring")
PALETAS_VALIDAS = ("noir", "paper", "crimson")
ESCALAS_VALIDAS = ("hero", "apoio")
ENTRADAS_VALIDAS = ("slam", "slide", "drift", "zoom")
POSES_VALIDAS = ("espreitando", "revelacao", "ataque", "close_rosto", "de_costas")
POSES_OBRIGATORIAS = ("revelacao", "close_rosto")
COMPOSICOES_VALIDAS = ("solo_close", "lado_a_lado", "entrada_lateral", "objeto_frente", "trio")
GRAFICOS_VALIDOS = ("relogio", "contagem", "linha_do_tempo", "mapa", "diagrama")
BATIDA_MIN_FRAMES = 15
BATIDA_MAX_FRAMES = 120
MAX_APOIO = 2

_ID_ASSET = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


def _e_inteiro(valor: Any) -> TypeGuard[int]:
    return isinstance(valor, int) and not isinstance(valor, bool)


def _validar_plano(plano: Any, total_frames: int, minimo: int = 5) -> None:
    """Recusa na fronteira o plano que o diretor nao consegue executar.

    `minimo` cai para 4 ao reler o plano persistido: recortes sem fundo branco
    sao descartados e o plano em disco guarda so os validos.
    """
    if not isinstance(plano, dict):
        raise RuntimeError("plano visual invalido: JSON nao e um objeto")

    recortes = plano.get("recortes")
    if not isinstance(recortes, list) or not minimo <= len(recortes) <= 9:
        raise RuntimeError(f"plano visual invalido: recortes fora de {minimo}..9")
    ids: set[str] = set()
    for item in recortes:
        if not isinstance(item, dict):
            raise RuntimeError("plano visual invalido: recorte nao e objeto")
        rid = item.get("id")
        if not isinstance(rid, str) or not _ID_ASSET.match(rid) or rid in ids:
            raise RuntimeError(f"plano visual invalido: id de recorte repetido/invalido ({rid!r})")
        if not isinstance(item.get("prompt_sujeito"), str) or not item["prompt_sujeito"].strip():
            raise RuntimeError(f"plano visual invalido: recorte {rid} sem prompt_sujeito")
        if not isinstance(item.get("prompt_suave"), str) or not item["prompt_suave"].strip():
            raise RuntimeError(f"plano visual invalido: recorte {rid} sem prompt_suave")
        ameaca = item.get("ameaca", False)
        if not isinstance(ameaca, bool):
            raise RuntimeError(f"plano visual invalido: ameaca do recorte {rid} nao e booleano")
        pose = item.get("pose")
        if pose is not None and pose not in POSES_VALIDAS:
            raise RuntimeError(
                f"plano visual invalido: pose do recorte {rid} fora de {POSES_VALIDAS}"
            )
        if item.get("aspect") not in ("1:1", "3:4"):
            raise RuntimeError(f"plano visual invalido: aspecto do recorte {rid} fora de 1:1/3:4")
        ids.add(rid)

    fundos = plano.get("fundos")
    if not isinstance(fundos, list) or len(fundos) != 2:
        raise RuntimeError("plano visual invalido: fundos precisa de exatamente 2")
    ids_fundos: set[str] = set()
    for item in fundos:
        if not isinstance(item, dict):
            raise RuntimeError("plano visual invalido: fundo nao e objeto")
        fid = item.get("id")
        if not isinstance(fid, str) or not _ID_ASSET.match(fid) or fid in ids_fundos:
            raise RuntimeError(f"plano visual invalido: id de fundo repetido/invalido ({fid!r})")
        if fid in ids:
            raise RuntimeError(f"plano visual invalido: id de fundo colide com recorte ({fid!r})")
        if not isinstance(item.get("prompt_ambiente"), str) or not item["prompt_ambiente"].strip():
            raise RuntimeError(f"plano visual invalido: fundo {fid} sem prompt_ambiente")
        ids_fundos.add(fid)

    atos = plano.get("atos")
    if not isinstance(atos, list) or not 4 <= len(atos) <= 7:
        raise RuntimeError("plano visual invalido: atos fora de 4..7")
    paletas_usadas: set[str] = set()
    anterior: dict[str, Any] | None = None
    esperado = 0
    for numero, ato in enumerate(atos, 1):
        if not isinstance(ato, dict):
            raise RuntimeError(f"plano visual invalido: ato {numero} nao e objeto")
        inicio, fim = ato.get("inicio_frame"), ato.get("fim_frame")
        if not _e_inteiro(inicio) or not _e_inteiro(fim) or fim <= inicio:
            raise RuntimeError(f"plano visual invalido: frames do ato {numero} invalidos")
        if inicio != esperado:
            raise RuntimeError(
                f"plano visual invalido: ato {numero} comeca em {inicio}, esperado {esperado}"
            )
        if fim > total_frames:
            raise RuntimeError(f"plano visual invalido: ato {numero} passa do fim do video")
        esperado = fim
        if ato.get("paleta") not in PALETAS_VALIDAS:
            raise RuntimeError(f"plano visual invalido: paleta do ato {numero} invalida")
        paletas_usadas.add(ato["paleta"])
        fundo_id = ato.get("fundo_id")
        if fundo_id is not None and (not isinstance(fundo_id, str) or fundo_id not in ids_fundos):
            raise RuntimeError(f"plano visual invalido: fundo desconhecido no ato {numero}")
        if not isinstance(ato.get("titulo"), str):
            raise RuntimeError(f"plano visual invalido: ato {numero} sem titulo")
        batidas = ato.get("batidas")
        if not isinstance(batidas, list) or not batidas:
            raise RuntimeError(f"plano visual invalido: ato {numero} sem batidas")
        esperado_batida = inicio
        for indice, batida in enumerate(batidas, 1):
            onde = f"batida {indice} do ato {numero}"
            if not isinstance(batida, dict):
                raise RuntimeError(f"plano visual invalido: {onde} nao e objeto")
            b_inicio, b_fim = batida.get("inicio_frame"), batida.get("fim_frame")
            if not _e_inteiro(b_inicio) or not _e_inteiro(b_fim) or b_fim <= b_inicio:
                raise RuntimeError(f"plano visual invalido: frames da {onde} invalidos")
            if b_inicio != esperado_batida:
                raise RuntimeError(
                    f"plano visual invalido: {onde} comeca em {b_inicio}, esperado {esperado_batida}"
                )
            duracao = b_fim - b_inicio
            if not BATIDA_MIN_FRAMES <= duracao <= BATIDA_MAX_FRAMES:
                raise RuntimeError(
                    f"plano visual invalido: {onde} dura {duracao} frames "
                    f"(fora de {BATIDA_MIN_FRAMES}..{BATIDA_MAX_FRAMES})"
                )
            esperado_batida = b_fim
            rid = batida.get("recorte")
            if not isinstance(rid, str) or rid not in ids:
                raise RuntimeError(f"plano visual invalido: recorte {rid!r} inexistente na {onde}")
            apoio = batida.get("apoio")
            if apoio is None:
                apoio = []
            if not isinstance(apoio, list) or len(apoio) > MAX_APOIO:
                raise RuntimeError(
                    f"plano visual invalido: apoio da {onde} fora de 0..{MAX_APOIO}"
                )
            for aid in apoio:
                if not isinstance(aid, str) or aid not in ids:
                    raise RuntimeError(
                        f"plano visual invalido: recorte de apoio {aid!r} inexistente na {onde}"
                    )
                if aid == rid:
                    raise RuntimeError(
                        f"plano visual invalido: apoio da {onde} repete o recorte principal"
                    )
            if len(set(apoio)) != len(apoio):
                raise RuntimeError(f"plano visual invalido: apoio da {onde} com id repetido")
            if batida.get("escala") not in ESCALAS_VALIDAS:
                raise RuntimeError(f"plano visual invalido: escala da {onde} invalida")
            if batida.get("entrada") not in ENTRADAS_VALIDAS:
                raise RuntimeError(f"plano visual invalido: entrada da {onde} invalida")
            composicao = batida.get("composicao")
            if composicao is not None and composicao not in COMPOSICOES_VALIDAS:
                raise RuntimeError(f"plano visual invalido: composicao da {onde} invalida")
            if anterior is not None and (
                anterior["recorte"] == rid and anterior["escala"] == batida["escala"]
            ):
                raise RuntimeError(
                    f"plano visual invalido: {onde} repete recorte `{rid}` na escala "
                    f"`{batida['escala']}` da batida anterior"
                )
            documento, carimbo = batida.get("documento"), batida.get("carimbo")
            for campo, valor in (("documento", documento), ("carimbo", carimbo)):
                if valor is not None and not isinstance(valor, str):
                    raise RuntimeError(f"plano visual invalido: {campo} da {onde} invalido")
            if documento is not None and carimbo is not None:
                raise RuntimeError(
                    f"plano visual invalido: {onde} tem documento e carimbo ao mesmo tempo"
                )
            sfx = batida.get("sfx")
            if sfx is None:
                sfx = []
            if not isinstance(sfx, list):
                raise RuntimeError(f"plano visual invalido: sfx da {onde} invalido")
            normalizados = []
            for efeito in sfx:
                if not isinstance(efeito, dict):
                    raise RuntimeError(f"plano visual invalido: sfx da {onde} invalido")
                nome = str(efeito.get("arquivo") or "").removesuffix(".mp3")
                frame = efeito.get("frame")
                if nome not in SFX_VALIDOS:
                    raise RuntimeError(
                        f"plano visual invalido: sfx {efeito.get('arquivo')!r} "
                        f"fora de {SFX_VALIDOS}"
                    )
                if not _e_inteiro(frame) or not b_inicio <= frame <= b_fim:
                    raise RuntimeError(
                        f"plano visual invalido: frame do sfx {nome} fora da {onde}"
                    )
                normalizados.append({"arquivo": f"{nome}.mp3", "frame": frame})
            batida["sfx"] = normalizados
            anterior = batida
        if esperado_batida != fim:
            raise RuntimeError(
                f"plano visual invalido: batidas do ato {numero} cobrem ate "
                f"{esperado_batida}, o ato termina em {fim}"
            )
    if esperado != total_frames:
        raise RuntimeError(
            f"plano visual invalido: atos cobrem ate {esperado}, o video tem {total_frames} frames"
        )
    faltando = [paleta for paleta in PALETAS_VALIDAS if paleta not in paletas_usadas]
    if faltando:
        raise RuntimeError(
            f"plano visual invalido: atos sem as paletas {', '.join(faltando)}"
        )


def _validar_exigencias_de_historia(
    plano: dict[str, Any],
    *,
    apos_descarte: bool = False,
) -> None:
    """Regras de historia que o exemplo antigo do piloto nao cumpre.

    O plano e lido depois da validacao estrutural (`_validar_plano`): aqui vive
    a ameaca como protagonista em varias poses, o fecho nela, a composicao
    variada e o grafico que explica a fala. Em `apos_descarte=True` (releitura
    do plano persistido, espelhando `minimo=4`), bastam 2 poses da ameaca com
    `revelacao` entre elas.
    """
    descricao = plano.get("ameaca_descricao")
    if not isinstance(descricao, str) or not descricao.strip():
        raise RuntimeError("plano visual invalido: ameaca_descricao ausente")

    recortes = plano.get("recortes")
    if not isinstance(recortes, list):
        raise RuntimeError("plano visual invalido: recortes ausentes")
    ameacas = [
        item for item in recortes
        if isinstance(item, dict) and item.get("ameaca") is True
    ]
    min_poses = 2 if apos_descarte else 3
    if not min_poses <= len(ameacas) <= 5:
        raise RuntimeError(
            f"plano visual invalido: a ameaca precisa de {min_poses}..5 poses "
            f"(tem {len(ameacas)})"
        )
    poses: list[str] = []
    for item in ameacas:
        pose = item.get("pose")
        if pose not in POSES_VALIDAS:
            raise RuntimeError(
                f"plano visual invalido: pose {pose!r} da ameaca fora de {POSES_VALIDAS}"
            )
        poses.append(pose)
    if len(set(poses)) != len(poses):
        raise RuntimeError(f"plano visual invalido: poses da ameaca repetidas ({poses})")
    obrigatorias = ("revelacao",) if apos_descarte else POSES_OBRIGATORIAS
    for obrigatoria in obrigatorias:
        if obrigatoria not in poses:
            raise RuntimeError(
                f"plano visual invalido: a ameaca precisa da pose `{obrigatoria}`"
            )

    atos = plano.get("atos")
    if not isinstance(atos, list) or not atos:
        raise RuntimeError("plano visual invalido: atos ausentes")
    ids_ameaca = {item["id"] for item in ameacas}
    ids_fecho = {
        item["id"] for item in ameacas
        if item.get("pose") in POSES_OBRIGATORIAS
    }
    ato_um = atos[0].get("batidas") if isinstance(atos[0], dict) else None
    if not isinstance(ato_um, list) or not any(
        isinstance(b, dict) and b.get("recorte") in ids_ameaca for b in ato_um
    ):
        raise RuntimeError(
            "plano visual invalido: a ameaca nao aparece nas batidas do ato 1"
        )
    ultimo_ato = atos[-1] if isinstance(atos[-1], dict) else {}
    ultimas = ultimo_ato.get("batidas")
    if not isinstance(ultimas, list) or not ultimas:
        raise RuntimeError("plano visual invalido: ultimo ato sem batidas")
    fecho = ultimas[-1]
    if (
        not isinstance(fecho, dict)
        or fecho.get("recorte") not in ids_fecho
        or fecho.get("escala") != "hero"
    ):
        raise RuntimeError(
            "plano visual invalido: a ultima batida do ultimo ato precisa da pose "
            "`revelacao` ou `close_rosto` da ameaca como principal na escala hero"
        )

    batidas = [
        b for ato in atos if isinstance(ato, dict)
        for b in (ato.get("batidas") or []) if isinstance(b, dict)
    ]
    if not batidas:
        raise RuntimeError("plano visual invalido: nenhuma batida")
    for indice, batida in enumerate(batidas):
        onde = f"batida {indice + 1}"
        composicao = batida.get("composicao")
        if composicao not in COMPOSICOES_VALIDAS:
            raise RuntimeError(
                f"plano visual invalido: composicao da {onde} ausente ou invalida"
            )
        if indice and batidas[indice - 1].get("composicao") == composicao:
            raise RuntimeError(
                f"plano visual invalido: composicao `{composicao}` repetida na {onde} "
                "e na anterior"
            )
        apoio = batida.get("apoio") or []
        if composicao in ("solo_close", "entrada_lateral") and apoio:
            raise RuntimeError(
                f"plano visual invalido: {onde} e {composicao} e nao pode ter apoio"
            )
        if composicao in ("lado_a_lado", "objeto_frente") and len(apoio) != 1:
            raise RuntimeError(
                f"plano visual invalido: {onde} e {composicao} e exige exatamente 1 apoio"
            )
        if composicao == "trio" and len(apoio) != 2:
            raise RuntimeError(
                f"plano visual invalido: {onde} e trio e exige exatamente 2 apoios"
            )

    total = len(batidas)
    lado_a_lado = sum(
        1 for b in batidas if b.get("composicao") == "lado_a_lado"
    )
    if lado_a_lado > 0.30 * total:
        raise RuntimeError(
            f"plano visual invalido: lado_a_lado em {lado_a_lado}/{total} batidas "
            "(maximo 30%)"
        )
    solo_close = sum(
        1 for b in batidas if b.get("composicao") == "solo_close"
    )
    if solo_close < 0.20 * total:
        raise RuntimeError(
            f"plano visual invalido: solo_close em {solo_close}/{total} batidas "
            "(minimo 20%)"
        )

    com_grafico = [
        b for b in batidas if b.get("grafico") is not None
    ]
    if not 1 <= len(com_grafico) <= 3:
        raise RuntimeError(
            f"plano visual invalido: o episodio precisa de 1..3 batidas com grafico "
            f"(tem {len(com_grafico)})"
        )
    for indice, batida in enumerate(batidas):
        grafico = batida.get("grafico")
        if grafico is None:
            continue
        onde = f"batida {indice + 1}"
        if not isinstance(grafico, dict):
            raise RuntimeError(f"plano visual invalido: grafico da {onde} nao e objeto")
        if grafico.get("tipo") not in GRAFICOS_VALIDOS:
            raise RuntimeError(
                f"plano visual invalido: tipo do grafico da {onde} fora de {GRAFICOS_VALIDOS}"
            )
        rotulos = grafico.get("rotulos")
        if (
            not isinstance(rotulos, list) or not rotulos
            or not all(isinstance(r, str) and r.strip() for r in rotulos)
        ):
            raise RuntimeError(f"plano visual invalido: rotulos do grafico da {onde} invalidos")
        valor = grafico.get("valor", None)
        if valor is not None and (
            isinstance(valor, bool) or not isinstance(valor, (str, int))
        ):
            raise RuntimeError(f"plano visual invalido: valor do grafico da {onde} invalido")
        if batida.get("documento") is not None or batida.get("carimbo") is not None:
            raise RuntimeError(
                f"plano visual invalido: {onde} tem grafico e documento/carimbo ao mesmo tempo"
            )
        if (
            batida.get("composicao") not in ("solo_close", "entrada_lateral")
            or (batida.get("apoio") or [])
        ):
            raise RuntimeError(
                f"plano visual invalido: {onde} com grafico exige composicao "
                "solo_close ou entrada_lateral (sem apoio)"
            )
