"""Contrato recorrente de direcao visual por batida do M4 (Dossie, E2-E4).

Aditivo ao plano de `plano_visual`: a chave `direcao` fixa, por entidade, a
ficha de identidade (E2), a continuidade de fases/posse/cenario (E3) e a
evidencia preparo-contato-resultado das acoes decisivas (E4). Sem regras de
lenda: entidades, fases, objetos e verbos vem do episodios.

- Nova autoria (`gerar_plano_visual`): `obrigatoria=True`.
- Replay legado: plano persistido SEM `direcao` e aceito como esta.
- `apos_descarte=True`: referencias a recortes descartados apos a geracao de
  imagens sao toleradas; todo recorte presente continua checado.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, TypeGuard

from . import plano_visual, ritmo_revelacao

PAPEIS_VALIDOS = ("narrador", "protagonista", "coadjuvante", "ameaca", "objeto", "cenario")
MAOS_VALIDAS = ("esquerda", "direita", "ambas", "corpo", "nenhuma")
VISIBILIDADES_VALIDAS = ("legivel", "detalhe", "primeiro_plano")
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")


def eh_legado(plano: Any) -> bool:
    return not isinstance(plano, dict) or "direcao" not in plano


def _norm(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto.lower()).strip()


def _ints(valor: Any) -> TypeGuard[int]:
    return isinstance(valor, int) and not isinstance(valor, bool)


def _lista_texto(valor: Any) -> list[str] | None:
    if not isinstance(valor, list) or not all(isinstance(v, str) and v.strip() for v in valor):
        return None
    return valor


def batidas(plano: dict[str, Any]) -> list[dict[str, Any]]:
    """Batidas achatadas com `indice_global` (ordem de execucao)."""
    achatadas: list[dict[str, Any]] = []
    for ato in plano.get("atos") or []:
        if isinstance(ato, dict):
            for batida in ato.get("batidas") or []:
                if isinstance(batida, dict):
                    achatadas.append(batida)
    return achatadas


def _intervalo_real(intervalos: set[tuple[int, int]], inicio: Any, fim: Any) -> bool:
    return _ints(inicio) and _ints(fim) and (inicio, fim) in intervalos


def _objetos_de(recorte: dict[str, Any], onde: str, erros: list[str]) -> list[dict[str, str]]:
    bruto = recorte.get("objetos")
    if bruto is None:
        erros.append(f"{onde}: recorte sem `objetos` carregados na pose")
        return []
    if not isinstance(bruto, list):
        erros.append(f"{onde}: `objetos` do recorte invalido")
        return []
    objetos: list[dict[str, str]] = []
    maos: set[str] = set()
    for item in bruto:
        if isinstance(item, str):
            item = {"nome": item, "mao": "nenhuma"}
        if not isinstance(item, dict) or not str(item.get("nome") or "").strip():
            erros.append(f"{onde}: objeto carregado sem nome")
            continue
        mao = item.get("mao", "nenhuma")
        if mao not in MAOS_VALIDAS:
            erros.append(f"{onde}: mao {mao!r} invalida para {item.get('nome')!r}")
            continue
        if mao in ("esquerda", "direita") and mao in maos:
            erros.append(f"{onde}: mao {mao} ocupada por dois objetos")
        maos.add(mao)
        objetos.append({"nome": str(item["nome"]).strip(), "mao": mao})
    return objetos


def validar_direcao_visual(
    plano: Any,
    captions: list[dict[str, Any]] | None = None,
    total_frames: int | None = None,
    *,
    obrigatoria: bool = True,
    apos_descarte: bool = False,
) -> None:
    """Recusa (antes de gastar com imagens) o plano fora do contrato.

    Levanta `RuntimeError` com todos os achados separados por `; `.
    """
    erros: list[str] = []
    if not isinstance(plano, dict):
        raise RuntimeError("direcao visual invalida: plano nao e objeto")
    if "direcao" not in plano:
        if obrigatoria:
            raise RuntimeError(
                "direcao visual invalida: plano de nova autoria sem `direcao` "
                "(ficha por entidade, fases, ancoras, gancho e acoes decisivas)"
            )
        return
    direcao = plano.get("direcao")
    if not isinstance(direcao, dict):
        raise RuntimeError("direcao visual invalida: `direcao` nao e objeto")

    recortes = {
        r["id"]: r for r in (plano.get("recortes") or [])
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    ids_fundos = {
        f["id"] for f in (plano.get("fundos") or [])
        if isinstance(f, dict) and isinstance(f.get("id"), str)
    }
    todas_batidas = batidas(plano)
    intervalos: set[tuple[int, int]] = {
        (ini_b, fim_b) for b in todas_batidas
        if _ints(ini_b := b.get("inicio_frame")) and _ints(fim_b := b.get("fim_frame"))
    }
    if total_frames is None:
        atos = plano.get("atos") or []
        total_frames = atos[-1].get("fim_frame") if atos and isinstance(atos[-1], dict) else 0
    if not _ints(total_frames) or total_frames <= 0:
        erros.append("direcao visual invalida: total_frames desconhecido")

    def existe(rid: Any, onde: str) -> bool:
        if rid in recortes:
            return True
        if not apos_descarte:
            erros.append(f"{onde}: recorte {rid!r} inexistente")
        return False

    # -- E2/E3: entidades, fichas, fases e posse por pose -------------------
    entidades = direcao.get("entidades")
    mapa_recorte: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}
    entidades_por_id: dict[str, dict[str, Any]] = {}
    if not isinstance(entidades, list) or not entidades:
        erros.append("direcao: `entidades` ausente ou vazia (ficha por entidade)")
        entidades = []
    for pos, ent in enumerate(entidades):
        onde = f"entidade {pos + 1}"
        if not isinstance(ent, dict):
            erros.append(f"{onde}: nao e objeto")
            continue
        eid = ent.get("id")
        if not isinstance(eid, str) or not _ID.match(eid) or eid in entidades_por_id:
            erros.append(f"{onde}: id invalido ou repetido ({eid!r})")
            continue
        onde = f"entidade `{eid}`"
        entidades_por_id[eid] = ent
        papel = ent.get("papel")
        if papel not in PAPEIS_VALIDOS:
            erros.append(f"{onde}: papel {papel!r} fora de {list(PAPEIS_VALIDOS)}")
        ficha = ent.get("ficha")
        if not isinstance(ficha, str) or len(ficha.strip()) < 20:
            erros.append(f"{onde}: ficha de identidade curta/ausente (quem ela e)")
        if isinstance(ficha, str) and _norm(ficha).find("generic") >= 0:
            erros.append(f"{onde}: ficha generica proibida (nunca figura generica)")
        roupa = ent.get("roupa")
        if papel in ("objeto", "cenario"):
            if not isinstance(roupa, str):
                erros.append(f"{onde}: `roupa` deve ser string (vazia p/ objeto/cenario)")
        elif not isinstance(roupa, str) or not roupa.strip():
            erros.append(f"{onde}: sem roupa fixa da entidade")
        fixos = _lista_texto(ent.get("acessorios_fixos"))
        proibidos = _lista_texto(ent.get("acessorios_proibidos"))
        if fixos is None:
            erros.append(f"{onde}: `acessorios_fixos` deve ser lista de textos")
            fixos = []
        if proibidos is None:
            erros.append(f"{onde}: `acessorios_proibidos` deve ser lista de textos")
            proibidos = []
        if {_norm(v) for v in fixos} & {_norm(v) for v in proibidos}:
            erros.append(f"{onde}: acessorio ao mesmo tempo fixo e proibido")
        fases = ent.get("fases")
        if not isinstance(fases, list) or not fases:
            erros.append(f"{onde}: sem `fases` (estado/fase por intervalo de frames)")
            continue
        ultima_fim: int | None = None
        for fase in fases:
            if not isinstance(fase, dict):
                erros.append(f"{onde}: fase nao e objeto")
                continue
            nome = fase.get("nome")
            ini, fim = fase.get("inicio_frame"), fase.get("fim_frame")
            onde_f = f"{onde} fase `{nome}`"
            if not isinstance(nome, str) or not nome.strip():
                erros.append(f"{onde}: fase sem nome")
            if not _ints(ini) or not _ints(fim) or fim <= ini:
                erros.append(f"{onde_f}: intervalo invalido")
                continue
            if ultima_fim is not None and ini < ultima_fim:
                erros.append(f"{onde_f}: fases sobrepostas")
            if _ints(total_frames) and total_frames > 0 and (ini < 0 or fim > total_frames):
                erros.append(f"{onde_f}: intervalo fora de 0..{total_frames}")
            ultima_fim = fim
            permitidos = _lista_texto(fase.get("objetos_permitidos"))
            proibidos_f = _lista_texto(fase.get("objetos_proibidos"))
            if permitidos is None or proibidos_f is None:
                erros.append(f"{onde_f}: `objetos_permitidos/proibidos` devem ser listas")
                permitidos, proibidos_f = permitidos or [], proibidos_f or []
            if {_norm(v) for v in permitidos} & {_norm(v) for v in proibidos_f}:
                erros.append(f"{onde_f}: objeto permitido e proibido na mesma fase")
            fase["_permitidos_norm"] = {_norm(v) for v in permitidos}
            fase["_proibidos_norm"] = {_norm(v) for v in proibidos_f}
            rids = fase.get("recortes")
            if not isinstance(rids, list) or not rids:
                erros.append(f"{onde_f}: fase sem recortes de pose")
                continue
            for rid in rids:
                if rid in mapa_recorte:
                    erros.append(f"{onde_f}: recorte `{rid}` em duas entidades/fases")
                mapa_recorte[rid] = (eid, fase, ent)
                existe(rid, onde_f)
    if entidades_por_id and not any(
        e.get("papel") in ("narrador", "protagonista") for e in entidades_por_id.values()
    ):
        erros.append("direcao: nenhuma entidade `narrador`/`protagonista`")
    for rid, recorte in recortes.items():
        onde = f"recorte `{rid}`"
        if rid not in mapa_recorte:
            erros.append(f"{onde}: sem entidade/fase na ficha")
            continue
        eid, fase, _ent = mapa_recorte[rid]
        if recorte.get("entidade") != eid or recorte.get("fase") != fase.get("nome"):
            erros.append(
                f"{onde}: `entidade`/`fase` do recorte divergem da ficha "
                f"({recorte.get('entidade')!r}/{recorte.get('fase')!r} != {eid}/{fase.get('nome')})"
            )
        for obj in _objetos_de(recorte, onde, erros):
            nome_n = _norm(obj["nome"])
            if nome_n in fase.get("_proibidos_norm", set()):
                erros.append(f"{onde}: objeto proibido `{obj['nome']}` nesta fase")
            permitidos = fase.get("_permitidos_norm", set())
            if permitidos and nome_n not in permitidos:
                erros.append(f"{onde}: objeto `{obj['nome']}` fora dos permitidos da fase")
    # Limpa as chaves temporarias antes de persistir/relervar o plano.
    for ent in entidades_por_id.values():
        for fase in ent.get("fases") or []:
            if isinstance(fase, dict):
                fase.pop("_permitidos_norm", None)
                fase.pop("_proibidos_norm", None)

    # Continuidade por batida: fase cobre o intervalo; objeto nao duplica.
    objetos_por_recorte: dict[str, list[str]] = {}
    for rid, recorte in recortes.items():
        tmp: list[str] = []
        bruto = recorte.get("objetos") or []
        for item in bruto if isinstance(bruto, list) else []:
            nome = item.get("nome") if isinstance(item, dict) else item
            if isinstance(nome, str):
                tmp.append(_norm(nome))
        objetos_por_recorte[rid] = tmp
    for indice, batida in enumerate(todas_batidas, 1):
        b_ini, b_fim = batida.get("inicio_frame"), batida.get("fim_frame")
        presentes = [batida.get("recorte"), *(batida.get("apoio") or [])]
        vistos: dict[str, str] = {}
        for rid in presentes:
            if not isinstance(rid, str) or rid not in mapa_recorte:
                continue
            _eid, fase, _e = mapa_recorte[rid]
            if _ints(b_ini) and _ints(b_fim) and not (
                fase["inicio_frame"] <= b_ini and b_fim <= fase["fim_frame"]
            ):
                erros.append(
                    f"batida {indice}: recorte `{rid}` da fase `{fase.get('nome')}` "
                    f"fora do intervalo da fase ({fase['inicio_frame']}..{fase['fim_frame']})"
                )
            for nome_n in objetos_por_recorte.get(rid, []):
                if nome_n in vistos:
                    erros.append(
                        f"batida {indice}: objeto `{nome_n}` duplicado "
                        f"({vistos[nome_n]} e {rid})"
                    )
                vistos[nome_n] = rid

    # -- E3: cenarios --------------------------------------------------------
    cenarios = direcao.get("cenarios")
    if not isinstance(cenarios, list) or not cenarios:
        erros.append("direcao: `cenarios` ausente (ancoras fixas por fundo)")
        cenarios = []
    cenarios_por_id: dict[str, dict[str, Any]] = {}
    for pos, cen in enumerate(cenarios):
        onde = f"cenario {pos + 1}"
        if not isinstance(cen, dict):
            erros.append(f"{onde}: nao e objeto")
            continue
        cid = cen.get("id")
        if not isinstance(cid, str) or cid not in ids_fundos:
            erros.append(f"{onde}: fundo {cid!r} inexistente")
            continue
        onde = f"cenario `{cid}`"
        cenarios_por_id[cid] = cen
        if not isinstance(cen.get("descricao"), str) or not cen["descricao"].strip():
            erros.append(f"{onde}: sem descricao")
        elementos = _lista_texto(cen.get("elementos_fixos"))
        if not elementos:
            erros.append(f"{onde}: sem `elementos_fixos` (ancoras do fundo)")
            elementos = []
        proibidos_c = _lista_texto(cen.get("elementos_proibidos"))
        if proibidos_c is None:
            erros.append(f"{onde}: `elementos_proibidos` deve ser lista")
            proibidos_c = []
        if {_norm(v) for v in elementos} & {_norm(v) for v in proibidos_c}:
            erros.append(f"{onde}: elemento fixo tambem proibido")
    for ato in plano.get("atos") or []:
        if isinstance(ato, dict) and ato.get("fundo_id") and ato["fundo_id"] not in cenarios_por_id:
            erros.append(
                f"direcao: ato com fundo `{ato['fundo_id']}` sem cenario fixo"
            )

    # -- Ancoras de fala com intervalos reais --------------------------------
    ancoras = direcao.get("ancoras")
    if not isinstance(ancoras, list) or not ancoras:
        erros.append("direcao: `ancoras` de fala ausentes")
        ancoras = []
    ids_ancora: set[str] = set()
    textos_caption = captions or []
    for pos, ancora in enumerate(ancoras):
        onde = f"ancora {pos + 1}"
        if not isinstance(ancora, dict):
            erros.append(f"{onde}: nao e objeto")
            continue
        aid = ancora.get("id")
        if not isinstance(aid, str) or aid in ids_ancora:
            erros.append(f"{onde}: id invalido ou repetido ({aid!r})")
            continue
        ids_ancora.add(aid)
        onde = f"ancora `{aid}`"
        if ancora.get("entidade") not in entidades_por_id:
            erros.append(f"{onde}: entidade inexistente")
        rid = ancora.get("recorte")
        presente_a = existe(rid, onde)
        if presente_a and not apos_descarte:
            dono_a = mapa_recorte.get(rid) if isinstance(rid, str) else None
            if dono_a is None or dono_a[0] != ancora.get("entidade"):
                erros.append(f"{onde}: recorte {rid!r} nao pertence a entidade `{ancora.get('entidade')}`")
        ini, fim = ancora.get("inicio_frame"), ancora.get("fim_frame")
        if not _intervalo_real(intervalos, ini, fim):
            erros.append(f"{onde}: intervalo {ini}..{fim} nao e intervalo real de batida")
            continue
        trecho = ancora.get("trecho")
        if not isinstance(trecho, str) or not trecho.strip():
            erros.append(f"{onde}: `trecho` vazio ou ausente")
        elif textos_caption:
            falas = " ".join(
                str(c.get("text") or "") for c in textos_caption
                if _ints(c.get("startFrame")) and _ints(c.get("endFrame"))
                and c["startFrame"] < fim and c["endFrame"] > ini
            )
            if not falas.strip():
                erros.append(f"{onde}: sem caption no intervalo real")
            elif _norm(trecho) not in _norm(falas):
                erros.append(f"{onde}: trecho nao esta na fala do intervalo")

    # -- Gancho unico com pista visivel e retorno ----------------------------
    gancho = direcao.get("gancho")
    if not isinstance(gancho, dict):
        erros.append("direcao: `gancho` unico ausente")
    else:
        onde = "gancho"
        if gancho.get("entidade") not in entidades_por_id:
            erros.append(f"{onde}: entidade inexistente")
        if not isinstance(gancho.get("id_pista"), str) or not gancho["id_pista"].strip():
            erros.append(f"{onde}: sem `id_pista`")
        if not isinstance(gancho.get("descricao"), str) or not gancho["descricao"].strip():
            erros.append(f"{onde}: pista sem descricao visivel")
        if gancho.get("visibilidade") not in VISIBILIDADES_VALIDAS:
            erros.append(f"{onde}: `visibilidade` fora de {list(VISIBILIDADES_VALIDAS)}")
        rid = gancho.get("recorte")
        presente = existe(rid, onde)
        ini, fim = gancho.get("inicio_frame"), gancho.get("fim_frame")
        if not _intervalo_real(intervalos, ini, fim):
            erros.append(f"{onde}: pista fora de intervalo real de batida")
        elif presente and not any(
            b.get("recorte") == rid and b.get("inicio_frame") == ini and b.get("fim_frame") == fim
            for b in todas_batidas
        ):
            erros.append(f"{onde}: pista nao e o recorte principal da batida")
        retorno = gancho.get("retorno")
        if not isinstance(retorno, dict):
            erros.append(f"{onde}: sem `retorno` da pista")
        else:
            r_ini, r_fim = retorno.get("inicio_frame"), retorno.get("fim_frame")
            if not _intervalo_real(intervalos, r_ini, r_fim):
                erros.append(f"{onde}: retorno fora de intervalo real de batida")
            elif _ints(fim) and _ints(r_ini) and r_ini < fim:
                erros.append(f"{onde}: retorno antes do fim da pista")
            if not isinstance(retorno.get("descricao"), str) or not retorno["descricao"].strip():
                erros.append(f"{onde}: retorno sem descricao")

    # -- E4: acoes decisivas (preparo/contato/resultado + SFX do contato) ----
    acoes = direcao.get("acoes_decisivas")
    if not isinstance(acoes, list) or not acoes:
        erros.append("direcao: `acoes_decisivas` ausentes (preparo/contato/resultado)")
        acoes = []
    ids_acao: set[str] = set()
    for pos, acao in enumerate(acoes):
        onde = f"acao decisiva {pos + 1}"
        if not isinstance(acao, dict):
            erros.append(f"{onde}: nao e objeto")
            continue
        aid = acao.get("id")
        if not isinstance(aid, str) or aid in ids_acao:
            erros.append(f"{onde}: id invalido ou repetido ({aid!r})")
            continue
        ids_acao.add(aid)
        onde = f"acao decisiva `{aid}`"
        if acao.get("entidade") not in entidades_por_id:
            erros.append(f"{onde}: entidade inexistente")
        if not isinstance(acao.get("verbo"), str) or not acao["verbo"].strip():
            erros.append(f"{onde}: sem verbo")
        if acao.get("pose_status") != "adequada":
            erros.append(
                f"{onde}: sem pose adequada exige revisao do plano "
                "(nunca figura generica)"
            )
        preparo, contato, resultado = (
            acao.get("preparo"), acao.get("contato"), acao.get("resultado"))
        if not isinstance(preparo, dict) or not _intervalo_real(
            intervalos, preparo.get("inicio_frame"), preparo.get("fim_frame")
        ):
            erros.append(f"{onde}: preparo sem intervalo real de batida")
            preparo = {}
        if not isinstance(resultado, dict) or not _intervalo_real(
            intervalos, resultado.get("inicio_frame"), resultado.get("fim_frame")
        ):
            erros.append(f"{onde}: resultado sem intervalo real de batida")
            resultado = {}
        frame_contato = contato.get("frame") if isinstance(contato, dict) else None
        batida_contato = next(
            (b for b in todas_batidas
             if _ints(b.get("inicio_frame")) and _ints(frame_contato)
             and b["inicio_frame"] <= frame_contato < b["fim_frame"]),
            None,
        )
        if batida_contato is None:
            erros.append(f"{onde}: contato sem frame dentro de batida real")
        sfx = acao.get("sfx")
        if not isinstance(sfx, dict):
            erros.append(f"{onde}: SFX de contato ausente (arquivo+frame)")
            sfx = {}
        nome_sfx = str(sfx.get("arquivo") or "").removesuffix(".mp3")
        if nome_sfx not in plano_visual.SFX_VALIDOS:
            erros.append(f"{onde}: SFX de contato fora de {list(plano_visual.SFX_VALIDOS)}")
        if sfx.get("frame") != frame_contato:
            erros.append(f"{onde}: SFX de contato sem o frame do contato")
        if batida_contato is not None:
            if not apos_descarte:
                rid_contato = batida_contato.get("recorte")
                dono = mapa_recorte.get(rid_contato) if isinstance(rid_contato, str) else None
                if dono is None or dono[0] != acao.get("entidade"):
                    erros.append(
                        f"{onde}: contato nao e a entidade agindo na batida"
                    )
            if not any(
                str(e.get("arquivo") or "").removesuffix(".mp3") == nome_sfx
                and e.get("frame") == frame_contato
                for e in (batida_contato.get("sfx") or []) if isinstance(e, dict)
            ):
                erros.append(f"{onde}: batida do contato sem o SFX no frame")
        if (
            _ints(preparo.get("fim_frame")) and _ints(frame_contato)
            and preparo["fim_frame"] > frame_contato
        ):
            erros.append(f"{onde}: preparo depois do contato")
        if (
            _ints(resultado.get("inicio_frame")) and _ints(frame_contato)
            and resultado["inicio_frame"] < frame_contato
        ):
            erros.append(f"{onde}: resultado antes do contato")

    # -- E5: ritmo, revelacao e repeticao (aditivo; sem as chaves, sem cobranca)
    if "pistas" in direcao:
        erros.extend(ritmo_revelacao.validar_janelas_pistas(
            direcao.get("pistas"), todas_batidas,
            total_frames=total_frames if _ints(total_frames) else 0))
    if "revelacao_frame" in direcao or "conhece_ameaca_sem_regra" in direcao:
        erros.extend(ritmo_revelacao.validar_nao_voltar_apresentacao(
            direcao, todas_batidas))
    formato_e5 = plano.get("formato") or plano.get("template") or "dossie"
    for achado in ritmo_revelacao.detectar_estagnacao_plano(
            todas_batidas,
            formato=formato_e5 if isinstance(formato_e5, str) else "dossie"):
        erros.append(
            f"estagnacao {achado['inicio_frame']}..{achado['fim_frame']} "
            f"({achado['duracao_s']:.1f}s > {achado['limiar_s']:.1f}s) sem "
            "nova_informacao nem espera_tensao=True: recorte "
            f"`{achado['recorte']}` repetido (mudar so movimento/escala nao "
            "conta como informacao nova)"
        )

    if erros:
        raise RuntimeError("direcao visual invalida: " + "; ".join(erros))


def texto_contrato() -> str:
    """Bloco do contrato para o prompt do M4 (mesma chamada/limites)."""
    return (
        'Every recorte also has "entidade" (ficha id), "fase" (phase name) and '
        '"objetos":[{"nome":"...","mao":"esquerda"|"direita"|"ambas"|"corpo"|"nenhuma"}] '
        "(objects actually carried in that pose; one object per hand). "
        'Top level also has "direcao":{"entidades":[{"id":"snake_case",'
        '"papel":"narrador"|"protagonista"|"coadjuvante"|"ameaca"|"objeto"|"cenario",'
        '"ficha":"fixed identity: age presentation, face, hair, skin, defining marks",'
        '"roupa":"fixed clothes","acessorios_fixos":["..."],'
        '"acessorios_proibidos":["..."],'
        '"fases":[{"nome":"...","inicio_frame":0,"fim_frame":123,'
        '"recortes":["id"],"objetos_permitidos":["..."],'
        '"objetos_proibidos":["..."]}]}],'
        '"cenarios":[{"id":"fundo_id","descricao":"...",'
        '"elementos_fixos":["..."],"elementos_proibidos":["..."]}],'
        '"ancoras":[{"id":"a1","entidade":"id","recorte":"id",'
        '"inicio_frame":0,"fim_frame":60,"trecho":"words spoken there"}],'
        '"gancho":{"id_pista":"snake_case","entidade":"id","descricao":"visible clue",'
        '"recorte":"id","inicio_frame":0,"fim_frame":60,'
        '"visibilidade":"legivel"|"detalhe"|"primeiro_plano",'
        '"retorno":{"inicio_frame":61,"fim_frame":120,"descricao":"clue pays off"}},'
        '"acoes_decisivas":[{"id":"snake_case","verbo":"...","entidade":"id",'
        '"pose_status":"adequada",'
        '"preparo":{"inicio_frame":0,"fim_frame":60},'
        '"contato":{"frame":61},'
        '"resultado":{"inicio_frame":62,"fim_frame":120},'
        '"sfx":{"arquivo":"boom"|"knock"|"whoosh"|"ring","frame":61}}],'
        '"pistas":[{"id":"snake_case","recorte":"id",'
        '"primeiro_instante_permitido":10,"instante_percebido":60,'
        '"funcao_posterior":{"inicio_frame":61,"fim_frame":120,'
        '"descricao":"clue pays off later"}}],'
        '"revelacao_frame":180}.\n'
        "DIRECTION CONTRACT RULES (checked locally before any image spend):\n"
        "- One ficha per entity: keep phases MINIMAL (use a SINGLE phase 0..TOTAL "
        "whenever an entity keeps the same look and allowed props; add a second phase "
        "ONLY when appearance or allowed objects actually change). Each cutout id "
        "belongs to AT MOST ONE phase (phases have disjoint `recortes`), and every "
        "beat showing that cutout must fall strictly inside its phase `[inicio_frame, "
        "fim_frame]` (no monster form in daytime beats, no sleeping pose outside the "
        "sleep phase, no phone/cake before the delivery phase). Keep the JSON concise "
        "so it completes well inside the token budget. Fixed accessories stay fixed; "
        "forbidden ones never appear; "
        "never a generic figure, and if no adequate pose exists say so in `pose_status` "
        "and expect revision instead of inventing a figure.\n"
        "- Carried objects are per pose (`objetos`): the same object never appears "
        "twice in one beat (main + support), one object per hand.\n"
        "- Each background used by an act has a `cenarios` entry with its fixed elements "
        "(a roof is not a bedroom); elements belong to distinct backgrounds.\n"
        "- Every `ancoras`/`gancho`/`preparo`/`resultado` interval must be exactly a "
        "real beat interval; `trecho` must be spoken in that interval.\n"
        "- Exactly one `gancho`: a visible clue (`visibilidade` legivel/detalhe/"
        "primeiro_plano, main cutout of its beat) with a later `retorno`.\n"
        "- Each decisive action shows preparation, contact and result in order, with "
        "the acting entity as the contact beat's main cutout and a contact SFX whose "
        "`frame` equals the contact frame (also listed in that beat's `sfx`). A static "
        "pose of the tool alone never proves the action.\n"
        "- Rhythm/revelation (optional `pistas`/`revelacao_frame`): each `pistas` "
        "entry gives `primeiro_instante_permitido` (never show that recorte earlier), "
        "`instante_percebido` (a beat showing it there) and a real-beat-interval "
        "`funcao_posterior` after it; after `revelacao_frame` no beat returns to "
        "`papel_narrativo`/`estagio` `\"apresentacao\"` (a "
        "`conhece_ameaca_sem_regra` {inicio_frame<fim_frame} window may mark knowing "
        "the threat before its rule). A beat block >8s (format threshold) with the "
        "same recorte/apoios/fase and no `nova_informacao` is stagnation even if "
        "only movimento/escala change; mark an intentional long tense fixed shot "
        "with `espera_tensao=True` on its beats instead of cutting by the clock."
    )
