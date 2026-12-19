"""E5 · Ritmo, revelacao e repeticao (puro, sem rede/midia paga).

Duas preocupacoes:

- Cada pista importante tem uma janela explicita: so pode aparecer a partir de
  `primeiro_instante_permitido`, precisa estar visivel em
  `instante_percebido` e ter uma `funcao_posterior` real depois disso. Apos
  `revelacao_frame`, nenhuma batida volta a ser `apresentacao`.
- Repeticao/estagnacao na area da acao: um bloco continuo sem informacao nova
  (mesmo recorte principal, mesmos apoios ordenados, mesma fase) acima do
  limiar do formato (padrao 8s) e achado. Mudar so `movimento`/`escala`
  (zoom/pan/particulas) nao conta como informacao nova. Um plano demorado
  intencional marcado `espera_tensao=True` nunca e achado, e nada aqui forca
  corte por cronometro: so sinaliza/rejeita o bloco sem informacao.

As funcoes `validar_*` devolvem a lista de problemas (vazia = valido), no
mesmo estilo de `plano_causal.validar_plano_causal`; quem chama decide como
agregar (ex.: `direcao_visual.validar_direcao_visual`).
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypeGuard

from PIL import Image, ImageChops, ImageStat

LIMIAR_ESTAGNACAO_PADRAO_S = 8.0
LIMIAR_ESTAGNACAO_POR_FORMATO: dict[str, float] = {
    "dossie": 8.0,
    "animado": 8.0,
    "ficha": 7.0,
    "atlas": 8.0,
    "roleta": 7.0,
}

_MINI_LARGURA = 64
_MINI_ALTURA = 36
_CROP_CENTRAL = 0.80  # fracao central mantida: absorve zoom/shift pequenos


def _eh_int(valor: Any) -> TypeGuard[int]:
    return isinstance(valor, int) and not isinstance(valor, bool)


def _texto(valor: Any) -> str:
    return valor.strip() if isinstance(valor, str) else ""


def _apoios(batida: dict[str, Any]) -> tuple[str, ...]:
    valores: list[str] = []
    for chave in ("apoio", "apoios"):
        bruto = batida.get(chave)
        if isinstance(bruto, list):
            valores.extend(str(v) for v in bruto if isinstance(v, str))
        elif isinstance(bruto, str) and bruto:
            valores.append(bruto)
    return tuple(valores)


def _recortes_da_batida(batida: dict[str, Any]) -> tuple[str, ...]:
    principal = batida.get("recorte")
    recortes: list[str] = []
    if isinstance(principal, str) and principal:
        recortes.append(principal)
    recortes.extend(_apoios(batida))
    return tuple(recortes)


def _intervalo(batida: dict[str, Any]) -> tuple[int, int] | None:
    ini, fim = batida.get("inicio_frame"), batida.get("fim_frame")
    if _eh_int(ini) and _eh_int(fim):
        return int(ini), int(fim)
    return None


def _tem_info_nova(batida: dict[str, Any]) -> bool:
    valor = batida.get("nova_informacao")
    if isinstance(valor, str):
        return bool(valor.strip())
    if isinstance(valor, (list, tuple, dict, set)):
        return bool(valor)
    return bool(valor)


def _espera_tensao(batida: dict[str, Any]) -> bool:
    valor = batida.get("espera_tensao")
    if isinstance(valor, str):
        return valor.strip().lower() not in ("", "false", "nao", "não", "0")
    return bool(valor)


def validar_janelas_pistas(
    pistas: Any,
    batidas: Sequence[dict[str, Any]],
    *,
    total_frames: int,
    fps: int = 30,
) -> list[str]:
    """Problemas das janelas de cada pista (vazia = pista nao declarada).

    `pistas` e a lista de `direcao.pistas`; quando a chave esta presente, o
    contrato e obrigado por pista. `fps` entra so na mensagem (os campos sao
    frames); a validacao e em frames.
    """
    problemas: list[str] = []
    if not isinstance(pistas, list):
        return ["pistas: deve ser lista de pistas (primeiro_instante_permitido, "
                "instante_percebido, funcao_posterior)"]
    total_ok = _eh_int(total_frames) and total_frames > 0
    intervalos_reais: set[tuple[int, int]] = set()
    batidas_validas: list[tuple[int, int, dict[str, Any]]] = []
    for batida in batidas:
        if not isinstance(batida, dict):
            continue
        intervalo = _intervalo(batida)
        if intervalo is not None:
            intervalos_reais.add(intervalo)
            batidas_validas.append((intervalo[0], intervalo[1], batida))

    vistos: set[str] = set()
    for pos, pista in enumerate(pistas, 1):
        onde = f"pista {pos}"
        if not isinstance(pista, dict):
            problemas.append(f"{onde}: nao e objeto")
            continue
        pid = _texto(pista.get("id"))
        recorte = _texto(pista.get("recorte"))
        if pid:
            onde = f"pista `{pid}`"
            if pid in vistos:
                problemas.append(f"{onde}: id repetido")
            vistos.add(pid)
        else:
            problemas.append(f"{onde}: sem `id`")
        if not recorte:
            problemas.append(f"{onde}: sem `recorte`")
            recorte = ""

        permitido = pista.get("primeiro_instante_permitido")
        percebido = pista.get("instante_percebido")
        if not _eh_int(permitido) or permitido < 0:
            problemas.append(
                f"{onde}: `primeiro_instante_permitido` invalido ({permitido!r}); "
                "frame >= 0 exigido")
            permitido = None
        elif total_ok and permitido > total_frames:
            problemas.append(
                f"{onde}: `primeiro_instante_permitido`={permitido} fora de "
                f"0..{total_frames}")
        if not _eh_int(percebido) or percebido < 0:
            problemas.append(
                f"{onde}: `instante_percebido` invalido ({percebido!r}); "
                "frame >= 0 exigido")
            percebido = None
        elif _eh_int(permitido) and percebido < permitido:
            problemas.append(
                f"{onde}: `instante_percebido`={percebido} antes de "
                f"`primeiro_instante_permitido`={permitido} "
                f"({percebido / fps:.2f}s < {permitido / fps:.2f}s a {fps}fps)")

        if recorte and _eh_int(permitido):
            for ini, _fim, batida in batidas_validas:
                if ini < permitido and recorte in _recortes_da_batida(batida):
                    problemas.append(
                        f"{onde}: antecipacao involuntaria — recorte `{recorte}` "
                        f"aparece na batida {ini}..{_fim} antes de "
                        f"`primeiro_instante_permitido`={permitido}")
                    break
        if recorte and _eh_int(percebido):
            coberto = any(
                ini <= percebido < fim and recorte in _recortes_da_batida(b)
                for ini, fim, b in batidas_validas
            )
            if not coberto:
                problemas.append(
                    f"{onde}: `instante_percebido`={percebido} nao coberto por "
                    f"nenhuma batida com recorte `{recorte}`")

        posterior = pista.get("funcao_posterior")
        if not isinstance(posterior, dict):
            problemas.append(f"{onde}: sem `funcao_posterior` (inicio_frame, "
                             "fim_frame, descricao)")
            continue
        p_ini, p_fim = posterior.get("inicio_frame"), posterior.get("fim_frame")
        if not _texto(posterior.get("descricao")):
            problemas.append(f"{onde}: `funcao_posterior` sem descricao nao-vazia")
        if not _eh_int(p_ini) or not _eh_int(p_fim) or p_fim <= p_ini:
            problemas.append(
                f"{onde}: `funcao_posterior` intervalo invalido ({p_ini!r}..{p_fim!r})")
            continue
        if _eh_int(percebido) and p_ini < percebido:
            problemas.append(
                f"{onde}: `funcao_posterior` comeca em {p_ini} antes de "
                f"`instante_percebido`={percebido}")
        if total_ok and (p_ini < 0 or p_fim > total_frames):
            problemas.append(
                f"{onde}: `funcao_posterior` {p_ini}..{p_fim} fora de "
                f"0..{total_frames}")
        if (p_ini, p_fim) not in intervalos_reais:
            problemas.append(
                f"{onde}: `funcao_posterior` {p_ini}..{p_fim} nao e intervalo "
                "real de batida apos `instante_percebido`")
    return problemas


def validar_nao_voltar_apresentacao(
    direcao: Any,
    batidas: Sequence[dict[str, Any]],
) -> list[str]:
    """Problemas de voltar a apresentacao depois da revelacao.

    Sem `revelacao_frame`/`conhece_ameaca_sem_regra` declarados, nao ha nada a
    cobrar (retrocompativel com planos anteriores).
    """
    problemas: list[str] = []
    if not isinstance(direcao, dict):
        return ["direcao: nao e objeto (revelacao_frame/conhece_ameaca_sem_regra)"]
    if "revelacao_frame" in direcao:
        revelacao = direcao.get("revelacao_frame")
        if not _eh_int(revelacao) or revelacao < 0:
            problemas.append(
                f"direcao: `revelacao_frame` invalido ({revelacao!r}); frame >= 0 exigido")
        else:
            for pos, batida in enumerate(batidas, 1):
                if not isinstance(batida, dict):
                    continue
                intervalo = _intervalo(batida)
                if intervalo is None or intervalo[0] < revelacao:
                    continue
                papel = batida.get("papel_narrativo")
                estagio = batida.get("estagio")
                if papel == "apresentacao" or estagio == "apresentacao":
                    problemas.append(
                        f"batida {pos}: volta a `apresentacao` apos "
                        f"`revelacao_frame`={revelacao} (inicio_frame="
                        f"{intervalo[0]}); nao voltar a apresentacao depois "
                        "da revelacao")
    if "conhece_ameaca_sem_regra" in direcao:
        janela = direcao.get("conhece_ameaca_sem_regra")
        if not isinstance(janela, dict):
            problemas.append(
                "direcao: `conhece_ameaca_sem_regra` deve ser objeto com "
                "inicio_frame/fim_frame")
        else:
            ini, fim = janela.get("inicio_frame"), janela.get("fim_frame")
            if not _eh_int(ini) or not _eh_int(fim) or ini < 0 or not ini < fim:
                problemas.append(
                    "direcao: `conhece_ameaca_sem_regra` exige "
                    f"inicio_frame < fim_frame (veio {ini!r}..{fim!r})")
    return problemas


def limiar_estagnacao_s(formato: str = "dossie", limiar_s: float | None = None) -> float:
    """Limiar vigente: explicito vence; senao o da tabela do formato."""
    if limiar_s is not None:
        return float(limiar_s)
    return LIMIAR_ESTAGNACAO_POR_FORMATO.get(formato, LIMIAR_ESTAGNACAO_PADRAO_S)


def _assinatura(batida: dict[str, Any]) -> tuple[str, tuple[str, ...], str]:
    principal = batida.get("recorte")
    recorte = principal if isinstance(principal, str) else ""
    fase_bruta = batida.get("fase")
    if not isinstance(fase_bruta, str) or not fase_bruta:
        fase_bruta = batida.get("estagio")
    fase = fase_bruta if isinstance(fase_bruta, str) else ""
    return (recorte, _apoios(batida), fase)


def detectar_estagnacao_plano(
    batidas: Sequence[dict[str, Any]],
    *,
    fps: int = 30,
    formato: str = "dossie",
    limiar_s: float | None = None,
) -> list[dict[str, Any]]:
    """Achados de bloco continuo sem informacao nova acima do limiar.

    Bloco = batidas consecutivas com mesma assinatura (recorte principal,
    apoios ordenados, fase), nenhuma com `nova_informacao` nem
    `espera_tensao=True`. Mudar so `movimento`/`escala` (zoom/pan/
    particulas) nao quebra o bloco. Cada achado traz `inicio_frame`,
    `fim_frame`, `duracao_s`, `recorte` e `motivo`.
    """
    achados: list[dict[str, Any]] = []
    limiar = limiar_estagnacao_s(formato, limiar_s)
    if fps <= 0:
        return achados

    def fechar(ini_frame: int | None, fim_frame: int | None,
               assinatura: tuple[str, tuple[str, ...], str]) -> None:
        if ini_frame is None or fim_frame is None:
            return
        duracao_s = (fim_frame - ini_frame) / fps
        if duracao_s > limiar + 1e-9:
            achados.append({
                "inicio_frame": ini_frame,
                "fim_frame": fim_frame,
                "duracao_s": duracao_s,
                "limiar_s": limiar,
                "formato": formato,
                "recorte": assinatura[0],
                "apoios": list(assinatura[1]),
                "fase": assinatura[2],
                "motivo": (
                    f"estagnacao de {duracao_s:.1f}s (>{limiar:.1f}s) sem "
                    f"nova_informacao nem espera_tensao=True no recorte "
                    f"`{assinatura[0]}`; mudar so movimento/escala "
                    "(zoom/pan/particulas) nao conta como informacao nova"
                ),
            })

    assinatura_atual: tuple[str, tuple[str, ...], str] | None = None
    ini_bloco: int | None = None
    fim_bloco: int | None = None
    for batida in batidas:
        if not isinstance(batida, dict):
            fechar(ini_bloco, fim_bloco, assinatura_atual or ("", (), ""))
            assinatura_atual, ini_bloco, fim_bloco = None, None, None
            continue
        intervalo = _intervalo(batida)
        if intervalo is None or intervalo[1] <= intervalo[0]:
            fechar(ini_bloco, fim_bloco, assinatura_atual or ("", (), ""))
            assinatura_atual, ini_bloco, fim_bloco = None, None, None
            continue
        if _tem_info_nova(batida) or _espera_tensao(batida):
            fechar(ini_bloco, fim_bloco, assinatura_atual or ("", (), ""))
            assinatura_atual, ini_bloco, fim_bloco = None, None, None
            continue
        assinatura = _assinatura(batida)
        if assinatura_atual == assinatura and fim_bloco is not None:
            fim_bloco = intervalo[1]
        else:
            fechar(ini_bloco, fim_bloco, assinatura_atual or ("", (), ""))
            assinatura_atual = assinatura
            ini_bloco, fim_bloco = intervalo
    fechar(ini_bloco, fim_bloco, assinatura_atual or ("", (), ""))
    return achados


def _miniatura_acao(imagem: Image.Image,
                    faixa_acao: tuple[float, float]) -> Image.Image:
    cinza = imagem.convert("L")
    largura, altura = cinza.size
    topo = max(0, min(altura - 1, int(round(altura * faixa_acao[0]))))
    base = max(topo + 1, min(altura, int(round(altura * faixa_acao[1]))))
    acao = cinza.crop((0, topo, largura, base))
    # Crop central: um zoom/shift pequeno desloca pouco o centro, entao a
    # comparacao em miniatura normalizada nao acusa movimento cosmetico.
    margem_x = int(round(acao.width * (1.0 - _CROP_CENTRAL) / 2))
    margem_y = int(round(acao.height * (1.0 - _CROP_CENTRAL) / 2))
    central = acao.crop((
        margem_x, margem_y,
        max(margem_x + 1, acao.width - margem_x),
        max(margem_y + 1, acao.height - margem_y),
    ))
    return central.resize((_MINI_LARGURA, _MINI_ALTURA), Image.Resampling.BILINEAR)


def medir_estagnacao_quadros(
    quadros: Sequence[Image.Image],
    *,
    fps_amostra: float = 1.0,
    limiar_s: float = 8.0,
    faixa_acao: tuple[float, float] = (0.15, 0.72),
    limiar_diff: float = 3.0,
) -> list[dict[str, Any]]:
    """Achados de estagnacao visual real na area da acao entre quadros.

    Recorta a faixa da acao (fora do titulo no topo e da legenda embaixo),
    reduz ao centro normalizado e mede a diferenca media entre quadros
    consecutivos. Mudanca so na legenda/particulas fora da faixa (ou zoom
    pequeno absorvido pelo crop central) nao quebra o bloco. Um bloco de
    passos com diferenca <= `limiar_diff` cuja duracao
    (`passos / fps_amostra`) excede `limiar_s` vira achado.
    """
    if fps_amostra <= 0:
        raise ValueError("fps_amostra deve ser > 0")
    if limiar_s < 0 or limiar_diff < 0:
        raise ValueError("limiar_s e limiar_diff devem ser >= 0")
    if not (0.0 <= faixa_acao[0] < faixa_acao[1] <= 1.0):
        raise ValueError("faixa_acao deve ser (topo, base) em [0, 1] com topo < base")
    if len(quadros) < 2:
        return []

    miniaturas = [_miniatura_acao(q, faixa_acao) for q in quadros]
    diffs: list[float] = []
    for anterior, atual in zip(miniaturas, miniaturas[1:], strict=False):
        diff = ImageChops.difference(atual, anterior)
        diffs.append(float(ImageStat.Stat(diff).mean[0]))

    achados: list[dict[str, Any]] = []

    def fechar(inicio_passo: int | None, fim_passo: int | None) -> None:
        if inicio_passo is None or fim_passo is None:
            return
        passos = fim_passo - inicio_passo + 1
        duracao_s = passos / fps_amostra
        if duracao_s > limiar_s + 1e-9:
            achados.append({
                "inicio_indice": inicio_passo,
                "fim_indice": fim_passo + 1,
                "inicio_s": inicio_passo / fps_amostra,
                "fim_s": (fim_passo + 1) / fps_amostra,
                "duracao_s": duracao_s,
                "limiar_s": limiar_s,
                "motivo": (
                    f"estagnacao visual de {duracao_s:.1f}s (>{limiar_s:.1f}s) "
                    "na area da acao: diferenca entre quadros consecutivos "
                    f"<= {limiar_diff} (legenda/particulas/zoom nao contam)"
                ),
            })

    inicio_passo: int | None = None
    fim_passo: int | None = None
    for indice, diff in enumerate(diffs):
        if diff <= limiar_diff:
            if inicio_passo is None:
                inicio_passo = indice
            fim_passo = indice
        else:
            fechar(inicio_passo, fim_passo)
            inicio_passo, fim_passo = None, None
    fechar(inicio_passo, fim_passo)
    return achados
