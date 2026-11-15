"""Orquestra um tema: roteiro julgado pelo Jev (so segue com nota >= 8, no maximo
3 tentativas de qualidade) + voz por cena (ate caber no contrato do perfil) ->
imagens -> legendas -> mp4 + post.md.

O gate de qualidade termina antes de qualquer TTS. A duracao nao consome essas
3 tentativas: se o ritmo (PT) ou a primeira sintese (EN) nao cabe, ha no maximo
1 reescrita so de duracao, julgada de novo (>= 8, na mesma casa do log) antes de
narrar. Nota abaixo de 8 nessa reescrita para sem nova sintese e sem publicar,
e o roteiro que ja tinha passado nao e apagado. `--reaproveitar`
tambem passa pelo gate: nota gravada < 8 nao segue; sem nota, o Jev julga antes
de TTS, imagem ou publish.

Perfil PT: uma imagem por cena (`cena-NN.png`) e voz edge com ajuste de ritmo.
Perfil en_folclore: duas imagens por cena (`imagem-NN.png`), tomadas planejadas no
render, voz Gemini com fallback edge (M5, no maximo 1 reescrita por duracao) e
`tomadas`/`duracoes_cenas` no manifesto (o que o `--verificar` confere). O EN so
gera o proximo episodio da temporada (continuidade do segundo cerebro).

Abertura (EN): o roteiro novo do LLM passa por `abertura.checar_abertura`
(exigindo `gancho_tela`, normalizado do formato do LLM) antes do Jev; ate 2
reescritas e a 3a falha para o episodio sem TTS nem imagem; o aprovado literal e
o modelo placeholder do dry-run nao passam por esse portao.

Roteiro aprovado (EN): se o arquivo do episodio no segundo cerebro traz a narracao
EN aprovada (cenas + narracao continua/JSON), as falas vao literais para o TTS. O
LLM so escreve imagens, estilo de voz e metadados; nenhuma reescrita de qualidade
ou de duracao toca nas falas. Se o aprovado nao cabe na duracao estimada pela taxa
real da voz, falha antes de LLM, Jev, TTS e imagem.

Duracao estimada (EN): `ct.checar_duracao_estimada` roda antes do Jev e antes do
TTS. Roteiro do LLM longo demais volta para reescrita sem gastar TTS.

Episodio pronto (verificacao.json ok com o sha do short.mp4 atual, ou
publicacao.json) nao e sobrescrito: a geracao vai para um staging ao lado e a
pasta so e trocada no fim, com rename atomico, preservando a versao anterior em
`<slug>.anterior-<timestamp>`."""
from __future__ import annotations

import glob
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import json
import math
import os
import re
import shutil
import tempfile
import time

from . import abertura
from . import custo
from . import elenco
from . import imagens as imagens_mod
from . import legenda
from . import llm, minimax, musica, render, subs, tts
from . import seriado
from .contrato import perfil_ativo
from .utils import slugify


def escrever_post(pasta: str, meta: dict, dur: float, trilha: str | None = None,
                  ct=None, jev: dict | None = None) -> str:
    ct = ct or perfil_ativo()
    dest = os.path.join(pasta, "post.md")
    tags = " ".join(meta.get("hashtags", []))
    cred = musica.credito(trilha)
    if trilha and cred:
        from .artifacts import rights
        with open(os.path.join(pasta, "credito.txt"), "w", encoding="utf-8") as evidence:
            evidence.write(cred)
        cred = rights(pasta, {"trilha": os.path.basename(trilha)})
    linha_cred = f"\n\n🎵 {cred}" if cred else ""
    if jev and jev.get("nota") is not None:
        linha_jev = f"Jev: {float(jev['nota']):.1f}/10 — {jev.get('motivo', '')}\n"
    else:
        linha_jev = ""
    if ct.tomadas:
        comentario = f"💬 Pinned: {meta.get('comentario_fixado', '')}"
        checklist = ("Review checklist: story 100% original (never a real event); no gore; "
                     "audio and captions checked; reply to the first comments within 1h.\n"
                     f"Duration {dur:.0f}s: over 60s keeps TikTok Creator Rewards eligibility.")
    else:
        comentario = f"💬 Fixar: {meta.get('comentario_fixado', '')}"
        checklist = ("Checklist pre-post: historia 100% original (nunca fato real); sem gore; "
                     "audio e legenda conferidos; responder os primeiros comentarios em 1h.\n"
                     f"Duracao {dur:.0f}s: abaixo de 60s nao elegivel ao Creator Rewards do TikTok "
                     "(monetiza via YPP-Shorts apos 10M views/90d, afiliados e funil).")
    with open(dest, "w", encoding="utf-8") as f:
        f.write(f"# {meta.get('titulo_post', '')}\n\n{meta.get('descricao', '')}{linha_cred}"
                f"\n\n{tags}\n\n{comentario}\n\n---\n{linha_jev}{checklist}\n")
    return dest



def _registrar_jev(pasta: str, roteiro: dict, nota, motivo: str, tentativa: int,
                   aprovado: bool, *, vinculo: dict | None = None) -> None:
    """Persiste so o vinculo capturado antes do julgamento desta versao."""
    from . import temas

    if nota is not None:
        if not temas._nota_jev_valida(nota):
            raise RuntimeError("nota Jev invalida: esperado numero finito de 0 a 10")
        if vinculo is None:
            raise RuntimeError("vinculo Jev ausente antes do julgamento")
        nota = temas.nota_julgada(nota)
    roteiro["jev"] = {
        "nota": None if nota is None else nota,
        "motivo": motivo,
        "tentativa": tentativa,
        "corte": 8,
        "aprovado": aprovado,
    }
    if nota is not None:
        roteiro["jev"]["vinculo"] = vinculo
    if nota is None:
        linha = f"Jev roteiro: sem nota (tentativa {tentativa}) — {motivo}"
        nota_txt = "sem nota"
    else:
        linha = f"Jev roteiro: {float(nota):.1f}/10 (tentativa {tentativa}) — {motivo}"
        nota_txt = f"{float(nota):.1f}/10"
    print(linha, flush=True)
    os.makedirs(pasta, exist_ok=True)
    with open(os.path.join(pasta, "roteiro.json"), "w", encoding="utf-8") as f:
        json.dump(roteiro, f, ensure_ascii=False, indent=2)
    status = "aprovado" if aprovado else "reprovado"
    with open(os.path.join(pasta, "post.md"), "w", encoding="utf-8") as f:
        f.write(f"Jev: {nota_txt} — {motivo}\nStatus: {status}\nTentativa: {tentativa}\n")


def _normalizar_roteiro(roteiro: dict, tema: str) -> dict:
    """Tolera roteiros legados sem descartar o que o recibo Jev vincula: cena com
    `legenda`/`texto` ganha `fala`; `prompt_imagem` cai de `prompt`/`imagem` quando
    falta; `imagens`, `estilo_voz` e o resto da cena ficam como estao (reconstruir
    a cena invalidava, so por normalizar, um recibo valido da forma EN).
    O resultado precisa caber no perfil ativo, como o roteiro recem-gerado."""
    cenas = []
    for c in roteiro.get("cenas", []):
        baixo = {str(k).lower(): v for k, v in c.items()}
        fala = baixo.get("fala") or baixo.get("legenda") or baixo.get("texto") or ""
        if not str(fala).strip():
            continue
        cena = dict(c)
        cena["fala"] = str(fala).strip()
        if not cena.get("prompt_imagem"):
            prompt = (baixo.get("prompt_imagem") or baixo.get("prompt")
                      or baixo.get("imagem") or "")
            if prompt or ("prompt_imagem" not in cena and not cena.get("imagens")):
                cena["prompt_imagem"] = str(prompt).strip()
        cenas.append(cena)
    roteiro["cenas"] = cenas
    if not cenas:
        raise ValueError("roteiro sem falas aproveitaveis")
    import re as _re
    roteiro["narracao"] = _re.sub(
        r"\s+", " ", " ".join(c["fala"] for c in cenas)).strip()
    meta = roteiro.get("metadados") or {}
    titulo = roteiro.get("titulo", tema)
    meta.setdefault("titulo_post", titulo[:100])
    meta.setdefault("descricao", titulo)
    meta.setdefault("hashtags", ["#terror", "#misterio", "#shorts"])
    meta.setdefault("comentario_fixado", "Voce teria coragem?")
    roteiro["metadados"] = meta
    from .contrato import contrato_do_roteiro
    erros = contrato_do_roteiro(perfil_ativo(), roteiro).erros_roteiro(roteiro)
    if erros:
        raise ValueError(f"roteiro fora do contrato: {'; '.join(erros)}")
    return roteiro


def _exigir_jev_para_reaproveitar(pasta: str, roteiro: dict, dry_run: bool = False,
                                 *, somente_cache: bool = False) -> None:
    """Gate do `--reaproveitar`, antes de TTS/imagem/publish.

    Nota gravada abaixo de 8, ou `aprovado` falso, nao segue e nao gasta midia.
    Sem nota no artefato, julga agora (sem TYPESAFE_API_KEY nao passa).
    So dry_run explicito simula sem rede; a entrada recusa flag conflitante/invalida.
    """
    from . import temas

    jev = roteiro.get("jev")
    nota = jev.get("nota") if isinstance(jev, dict) else None
    if type(nota) in (int, float) and math.isfinite(nota) and (
            not temas.passa_corte(nota) or jev.get("aprovado") is False):
        raise RuntimeError(
            f"roteiro reprovado pelo Jev: {temas.nota_julgada(nota):.1f}/10 — "
            "--reaproveitar nao narra nem publica um roteiro reprovado")
    sem_julgamento = (jev is None or isinstance(jev, dict)
                      and nota is None and "vinculo" not in jev)
    if not sem_julgamento:
        if not temas.recibo_jev_valido(jev, roteiro, dry_run):
            raise RuntimeError(
                "recibo Jev ausente, invalido ou obsoleto: --reaproveitar nao narra nem publica")
        return
    if somente_cache:
        return
    jev = jev or {}
    try:
        tentativa = int(jev.get("tentativa") or 1)
    except (TypeError, ValueError):
        tentativa = 1
    vinculo = temas.vinculo_jev(roteiro, dry_run)
    try:
        nota_j, motivo = temas.julgar_roteiro(roteiro, dry_run=dry_run)
    except RuntimeError as e:
        _registrar_jev(pasta, roteiro, None, str(e), tentativa, False)
        raise
    if not temas._nota_jev_valida(nota_j):
        raise RuntimeError("nota Jev invalida: esperado numero finito de 0 a 10")
    aprovado = temas.passa_corte(nota_j)
    _registrar_jev(pasta, roteiro, nota_j, motivo, tentativa, aprovado, vinculo=vinculo)
    if not aprovado:
        raise RuntimeError(
            f"roteiro reprovado pelo Jev: {nota_j:.1f}/10 — "
            "--reaproveitar nao narra nem publica um roteiro reprovado — "
            f"{motivo}")


def ler_manifesto(pasta: str) -> dict:
    from . import manifesto as manifesto_mod
    return manifesto_mod.ler(pasta)


def narrar(falas: list[str], pasta: str, voz: str | None = None,
           dry_run: bool = False, ct=None, estilos: list[str] | None = None,
           vozes: list[str | None] | None = None) -> dict:
    """Narra no ritmo base e, fora da duracao do contrato (so quando o perfil permite
    ajuste de ritmo), de novo no rate calculado da medicao. Legendas e karaoke usam
    as marcas da sintese final. `estilos` = `estilo_voz` por cena (Gemini, M5);
    `vozes` = `voz_personagem` por cena (OIT-67, fallback para a narracao)."""
    ct = ct or perfil_ativo()
    voz = voz or tts.voz_padrao(ct)
    for padrao in ("fala-*.mp3", "fala-*.wav"):
        for velho in glob.glob(os.path.join(pasta, padrao)):
            os.remove(velho)
    ritmo = tts.RITMO_PCT

    def _sintetizar(ritmo: int):
        if vozes is not None:
            return tts.sintetizar_cenas(falas, pasta, voz, dry_run, ritmo, estilos, vozes)
        return tts.sintetizar_cenas(falas, pasta, voz, dry_run, ritmo, estilos)

    audio, marcas, sentencas, durs, *resto = _sintetizar(ritmo)
    info = resto[0] if resto else {}
    base = sum(durs)
    lo, hi = ct.duracao_s
    if not dry_run and ct.ajuste_ritmo_max_pct > 0 and not lo <= base <= hi:
        ritmo = tts.ritmo_para(base, ct)
        audio, marcas, sentencas, durs, *resto = _sintetizar(ritmo)
        info = resto[0] if resto else info
    return {"audio": audio, "marcas": marcas, "sentencas": sentencas, "durs": durs,
            "ritmo": ritmo, "duracao_base": base,
            "provedor_tts": info.get("provedor_tts"),
            "sinteses_tts": info.get("sinteses_tts", 0)}


def _prompt_com_ficha_elenco(prompt: str, personagens: str = "") -> str:
    prompt = elenco.aplicar_ficha_elenco(prompt, personagens)
    if not elenco.checar_ficha_elenco(prompt, personagens):
        raise RuntimeError("ficha visual canonica ausente no prompt de imagem")
    return prompt


def ler_avulso(caminho: str) -> dict:
    """Le o JSON de cenas de um Markdown independente."""
    with open(caminho, encoding="utf-8") as arquivo:
        texto = arquivo.read()
    blocos = re.findall(r"^```json\s*\n(.*?)^```\s*$", texto, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    if len(blocos) != 1:
        raise ValueError("esperado um bloco JSON de roteiro")
    roteiro = json.loads(blocos[0])
    if not isinstance(roteiro, dict) or not isinstance(roteiro.get("cenas"), list) or not roteiro["cenas"]:
        raise ValueError("roteiro avulso sem cenas")
    for cena in roteiro["cenas"]:
        if not isinstance(cena, dict) or not isinstance(cena.get("imagens"), list):
            raise ValueError("cena avulsa sem imagens")
        if len(cena["imagens"]) != 2:
            raise ValueError("cada cena avulsa exige exatamente 2 imagens")
        for imagem in cena["imagens"]:
            if not isinstance(imagem, dict):
                raise ValueError("imagem avulsa invalida")
            imagem["descricao"] = imagem.get("descricao") or imagem.get("prompt") or ""
            if not str(imagem["descricao"]).strip():
                raise ValueError("imagem avulsa sem descricao")
    roteiro["id"] = os.path.splitext(os.path.basename(caminho))[0]
    roteiro["avulso"] = True
    roteiro["pasta_avulsos"] = os.path.abspath(os.path.dirname(caminho))
    return roteiro


def _opcoes_imagem_avulsa(img: dict, indice: int) -> dict:
    import base64
    from . import acervo_imagens, estilo_xilogravura as estilo

    personagens = img.get("personagens") or []
    if isinstance(personagens, str):
        personagens = [p.strip() for p in personagens.split(",") if p.strip()]
    opcoes = {"model": estilo.MODELO, "width": estilo.LARGURA, "height": estilo.ALTURA,
              "seed": estilo.seed_para(indice)}
    for personagem in personagens:
        ref = acervo_imagens.referencia(acervo_imagens.Necessidade(
            descricao=str(img["descricao"]), personagem=personagem))
        if ref:
            caminho = acervo_imagens._raiz() / ref["arquivo"]
            opcoes["referencia"] = "data:image/jpeg;base64," + base64.b64encode(
                caminho.read_bytes()).decode("ascii")
            break
    return opcoes


def _prompt_da_imagem(descricao: str, personagens: str = "",
                      perfil: str | None = None, *, avulso: bool = False) -> str:
    """Prompt de imagem com as duas camadas: ficha canonica do elenco (OIT-69)
    antes e paleta fixa da temporada (OIT-80) no fim.

    A ficha entra primeiro porque valida os descritores do personagem; a paleta
    e um sufixo de estilo da temporada e nao interfere nessa checagem.
    """
    if avulso:
        from .estilo_xilogravura import prompt_final
        return prompt_final(_prompt_com_ficha_elenco(descricao, personagens))
    return imagens_mod.prompt_com_paleta(
        _prompt_com_ficha_elenco(descricao, personagens), perfil)


def vozes_personagem(roteiro: dict, ct=None) -> list[str | None] | None:
    """`voz_personagem` por cena (OIT-67): None quando nenhuma cena define voz.

    O campo e opcional; ausente em todas as cenas mantem o caminho de voz padrao
    byte a byte (nenhum caractere novo vai para o TTS)."""
    ct = ct or perfil_ativo()
    if not ct.tomadas:
        return None
    valores = [c.get("voz_personagem") for c in roteiro.get("cenas") or []
               if isinstance(c, dict)]
    return valores if any(valores) else None


def _palavras(roteiro: dict) -> int:
    return sum(len(str(c.get("fala", "")).split()) for c in roteiro.get("cenas", []))


def _pedido_duracao_estimada(roteiro: dict, ct) -> str | None:
    """Antes do Jev e do TTS: None se cabe; senao o pedido de reescrita (EN)."""
    chec = ct.checar_duracao_estimada(_palavras(roteiro))
    if chec is None or chec.ok:
        return None
    p_lo, p_hi = ct.palavras_que_cabem()
    lo, hi = ct.duracao_s
    alvo = min(p_hi, max(p_lo, ct.palavras_alvo))
    return (f"At the real narrator voice rate this script ({chec.valor}) would not fit "
            f"{lo:g}-{hi:g}s. Rewrite it with {p_lo}-{p_hi} words in total (aim for "
            f"~{alvo}), keeping the story, the scenes and every rule, and reply with "
            "the complete JSON only.")


def _exigir_duracao_estimada(roteiro: dict, ct, origem: str) -> None:
    """Ultima trava antes do TTS: fora da estimativa nao narra."""
    chec = ct.checar_duracao_estimada(_palavras(roteiro))
    if chec is not None and not chec.ok:
        raise RuntimeError(f"{origem} nao cabe antes do TTS: {chec.motivo}; "
                           "nao narro, nao gero imagem")


def _pedido_abertura(problemas: list[str]) -> str:
    return (
        "The first 5 seconds break the hook rules:\n"
        + "\n".join(f"- {p}" for p in problemas)
        + "\nRewrite the opening only (the first sentence of scenes 1 and 2 and the "
        "on-screen hook), keeping the rest of the story, the scenes and every rule.\n"
        "HOOK RULES (first 5 seconds):\n"
        + abertura.REGRAS_GANCHO
        + "\nReply with the complete JSON only."
    )


def _pedido_coesao(problemas: list[str]) -> str:
    return (
        "This chapter does not continue the previous one as a serial:\n"
        + "\n".join(f"- {p}" for p in problemas)
        + "\nRewrite it as the next chapter of the same series, keeping the same "
        "narrator, the same night cab and the same recorder. The first spoken line "
        "must continue the previous chapter's last spoken hook, advance exactly one "
        "open thread, and the last spoken line must be the hook the next chapter is "
        "required to open. Do not resolve the season and do not repeat an aired "
        "episode.\n"
        "SERIAL RULES:\n"
        + seriado.REGRAS_SERIADO
        + "\nReply with the complete JSON only."
    )


def _normalizar_gancho_tela(dados: dict) -> None:
    """`gancho_tela` do LLM: string vira `{"texto", "imagem_frame0"}` como o pipeline
    grava (o `--verificar` le `texto`); dict fica como veio."""
    gancho = dados.get("gancho_tela")
    if not isinstance(gancho, str):
        return
    frame0 = ""
    cenas = dados.get("cenas")
    if isinstance(cenas, list) and cenas and isinstance(cenas[0], dict):
        imgs = cenas[0].get("imagens")
        if isinstance(imgs, list) and imgs and isinstance(imgs[0], dict):
            frame0 = str(imgs[0].get("descricao") or "").strip()
    dados["gancho_tela"] = {"texto": gancho.strip(), "imagem_frame0": frame0}


def _bloco_aprovado(aprovado) -> str:
    cenas = "\n".join(f"Scene {i}: {f}" for i, f in enumerate(aprovado.falas, 1))
    return (
        "\nAPPROVED NARRATION (locked; the channel owner approved it word for word). "
        "Do NOT write, rewrite, shorten, extend, merge or reorder the narration. "
        f"Use EXACTLY {len(aprovado.falas)} scenes, in this order, and copy each fala "
        "verbatim from the list below. Your job in this run is only: titulo, estrutura, "
        "criatura, local, gancho, tipo_twist, desfecho, abre_do_anterior, "
        "fio_que_avanca, gancho_proximo, estilo_voz per "
        "scene, the 2 imagens per scene illustrating that fala, and metadados.\n"
        f"{cenas}\n"
    )


def _travar_aprovado(dados: dict, aprovado, tema: str, ct) -> str | None:
    """Poe as falas aprovadas literais no roteiro do LLM. Pedido se o LLM errou as cenas."""
    n = len(aprovado.falas)
    cenas = dados.get("cenas") or []
    if len(cenas) != n:
        return (f"You returned {len(cenas)} scenes. The narration is approved and locked: "
                f"return EXACTLY {n} scenes, one per approved fala, copied verbatim, each "
                "with estilo_voz and exactly 2 imagens. Reply with the complete JSON only.")
    for cena, fala in zip(cenas, aprovado.falas):
        cena["fala"] = fala
    frame0 = getattr(aprovado, "imagem_frame0", None)
    if frame0:
        # Frame 0 = 1a imagem da cena 1 (render.planejar_tomadas). Antes do
        # _normalizar_en, para o prompt aprovado passar pelas mesmas regras EN.
        imgs = cenas[0].get("imagens") if isinstance(cenas[0], dict) else None
        if isinstance(imgs, list) and imgs and isinstance(imgs[0], dict):
            for chave in ("prompt_imagem", "prompt"):
                imgs[0].pop(chave, None)
            imgs[0]["descricao"] = frame0
    if aprovado.titulo_post:
        dados.setdefault("metadados", {})["titulo_post"] = aprovado.titulo_post
    try:
        # mesmas regras EN do roteiro do LLM (proibidos, contrato), agora nas falas aprovadas
        llm._normalizar_en(dados, tema, ct)
    except AssertionError as e:
        raise RuntimeError(f"roteiro aprovado quebra regra do perfil: {e}; "
                           "nao reescrevo o aprovado") from e
    dados["roteiro_aprovado"] = {"literal": True, "palavras": aprovado.palavras,
                                 "fontes": list(aprovado.fontes)}
    texto_tela = getattr(aprovado, "texto_tela", None)
    if texto_tela or frame0:
        # o --verificar confere o evento "Gancho" do ASS a partir deste campo
        dados["gancho_tela"] = {"texto": texto_tela, "imagem_frame0": frame0}
    else:
        # aprovado sem texto aprovado: o gancho que o LLM mandou nao vira tela
        dados.pop("gancho_tela", None)
    return None


def pular_jev_do_aprovado_literal(prep) -> bool:
    """Pula o Jev de texto quando o arquivo e o aprovado literal qualificado."""
    texto = getattr(getattr(prep, "episodio", None), "texto", "") or ""
    if not texto:
        return False
    from . import auto_proximo
    return auto_proximo.aprovado_no_segundo_cerebro(texto)


def _capa_do_frame0(pasta: str, roteiro: dict, prep=None) -> str:
    """Grava `capa.jpg` com o texto do gancho (ou o titulo) para o frame 0.

    O texto grande nao vai para o ASS: ele existe so na capa que
    `queimar_no_frame0` troca no primeiro frame do short.mp4.
    """
    from . import capa

    gancho = roteiro.get("gancho_tela")
    texto = (str(gancho.get("texto") or "") if isinstance(gancho, dict)
             else str(gancho or "")).strip()
    texto = texto or str(roteiro.get("titulo") or "THE NIGHT ROAD TAPES")
    if roteiro.get("avulso"):
        return capa.capa_do_gancho(os.path.join(pasta, "capa.jpg"), texto,
                                   identificacao_avulso=str(roteiro.get("id") or "AVULSO").upper())
    numeros = {}
    episodio = getattr(prep, "episodio", None)
    if episodio is not None:
        numeros = {"temporada": int(episodio.temporada),
                   "episodio": int(episodio.numero)}
    else:
        for chave in ("temporada", "episodio"):
            try:
                numeros[chave] = int(roteiro[chave])
            except (KeyError, TypeError, ValueError):
                pass
    return capa.capa_do_gancho(os.path.join(pasta, "capa.jpg"), texto,
                               temporada=int(numeros.get("temporada", 1)),
                               episodio=int(numeros.get("episodio", 17)))


def _queimar_capa_no_frame0(pasta: str, roteiro: dict, mp4: str, prep=None) -> str:
    """Troca SO o frame 0 do video pela capa; do frame 1 em diante fica a cena limpa."""
    from . import capa

    capa_jpg = _capa_do_frame0(pasta, roteiro, prep)
    tmp = mp4 + ".capa.mp4"
    try:
        capa.queimar_no_frame0(mp4, capa_jpg, tmp)
        os.replace(tmp, mp4)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return capa_jpg


def _episodio_pronto(pasta: str) -> str | None:
    """Motivo pelo qual `pasta` ja e um episodio pronto, ou None. Publicado
    (publicacao.json) ou verificado com o mesmo criterio do publicar
    (verificacao.json ok e sha256 igual ao do short.mp4 atual)."""
    if os.path.isfile(os.path.join(pasta, "publicacao.json")):
        return "publicacao.json"
    try:
        from .publicar import exigir_verificacao
        exigir_verificacao(pasta)
    except (RuntimeError, OSError, ValueError):
        return None
    return "verificacao.json ok"


def _nome_livre(caminho: str) -> str:
    if not os.path.exists(caminho):
        return caminho
    n = 2
    while os.path.exists(f"{caminho}-{n}"):
        n += 1
    return f"{caminho}-{n}"


def _promover(staging: str, destino: str, pronto: str) -> str:
    """Troca o episodio pronto pela versao nova do staging, com rename atomico
    (mesmo filesystem). O anterior vira `<slug>.anterior-<timestamp>`; nunca apaga."""
    anterior = _nome_livre(f"{destino}.anterior-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        os.replace(destino, anterior)
    except OSError as e:
        raise RuntimeError(f"{destino}: nao consegui preservar a versao anterior "
                           f"({pronto}) em {anterior}: {e}") from e
    try:
        os.replace(staging, destino)
    except OSError as e:
        raise RuntimeError(f"{destino}: falha ao promover {staging}: {e}; a versao "
                           f"anterior esta em {anterior} (nada foi apagado)") from e
    return anterior


def _trazer_do_pronto(destino: str, staging: str) -> None:
    """Copia para o staging o que o `--reaproveitar` reusa do episodio pronto."""
    for nome in ("roteiro.json", "manifesto.json"):
        origem = os.path.join(destino, nome)
        if os.path.isfile(origem):
            shutil.copy2(origem, os.path.join(staging, nome))
    for padrao in ("cena-*.png", "imagem-*.png"):
        for origem in glob.glob(os.path.join(destino, padrao)):
            shutil.copy2(origem, os.path.join(staging, os.path.basename(origem)))


@custo.geracao
def rodar_tema(tema: str, out_dir: str, voz: str | None = None,
               bgm: str | None = None, dry_run: bool = False,
               duracao_max_teste: float | None = None,
               reaproveitar: bool = False, prep=None, roteiro_avulso: dict | None = None,
               teto_usd: float | None = None) -> dict:
    """Um episodio. Com `out/<slug>` ja pronto, gera em staging e so troca a
    pasta no fim (rename atomico), preservando a versao anterior."""
    from . import temas

    temas.jev_offline(dry_run)
    ct = perfil_ativo()
    if reaproveitar and ct.tomadas:
        raise RuntimeError("--reaproveitar ainda nao existe para o perfil en_folclore")
    continuidade = None
    if ct.tomadas and roteiro_avulso is None:
        if prep is None:
            from .temporada import preparar_geracao
            prep = preparar_geracao()
        from .temporada import pode_gerar
        pode_gerar(prep.episodio)
        tema = prep.tema
        continuidade = prep.contexto
    do_cerebro = getattr(prep, "aprovado", None) if ct.tomadas else None
    if do_cerebro is not None:
        from .temporada import checar_aprovado_cabe
        checar_aprovado_cabe(do_cerebro, ct, prep.episodio.id)  # antes de LLM/Jev/TTS/imagem
        continuidade = (continuidade or "") + _bloco_aprovado(do_cerebro)
    slug = slugify(tema)
    destino = os.path.join(out_dir, slug)
    from . import artifacts
    os.makedirs(out_dir, exist_ok=True)
    with artifacts.slot(destino):
        from .publicar import exigir_sem_publicacao_pendente
        exigir_sem_publicacao_pendente(destino)
        staging = tempfile.mkdtemp(dir=out_dir, prefix=f".{slug}.staging-")
        expected = artifacts.inventory(destino)
        pronto = _episodio_pronto(destino)
        if reaproveitar:
            _trazer_do_pronto(destino, staging)
        from . import recuperacao as rec
        estado_anterior = rec.retomar(destino, staging) if not pronto else None
    custo_restaurado = False
    try:
        extras = {"roteiro_avulso": roteiro_avulso} if roteiro_avulso is not None else {}
        extras["custo_runware"] = {"teto_usd": teto_usd, "real_usd": 0.0,
                                   "estimado_usd": 0.0, "imagens": {}}
        if roteiro_avulso is not None and estado_anterior:
            anterior = estado_anterior.get("custo_runware")
            if anterior is None:
                relatorios = glob.glob(os.path.join(out_dir, f".{slug}.staging-*.custo-runware.json"))
                if len(relatorios) > 1:
                    raise RuntimeError("multiplos relatorios de custo; recusando retomada ambigua")
                if relatorios:
                    with open(relatorios[0], encoding="utf-8") as f:
                        anterior = json.load(f)
                elif teto_usd is not None and (glob.glob(os.path.join(staging, "imagem-*.png"))
                                                or estado_anterior["tentativas"].get("imagens", 0)):
                    raise RuntimeError("custo anterior ausente; recusando retomada")
            if anterior is not None:
                for campo in ("real_usd", "estimado_usd", "maior_custo_usd"):
                    valor = anterior.get(campo, 0.0)
                    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor < 0:
                        raise RuntimeError("relatorio de custo invalido")
                    extras["custo_runware"][campo] = valor
                extras["custo_runware"]["imagens"] = anterior["imagens"]
        custo_restaurado = True
        resultado = _gerar_episodio(staging, tema, voz=voz, bgm=bgm, dry_run=dry_run,
                                    duracao_max_teste=duracao_max_teste,
                                    reaproveitar=reaproveitar, prep=prep, ct=ct,
                                    do_cerebro=do_cerebro, continuidade=continuidade, **extras)
    except BaseException:
        from . import recuperacao as rec
        custos = extras["custo_runware"]
        if custo_restaurado and (custos["real_usd"] or custos["estimado_usd"]):
            relatorio = os.path.join(out_dir, os.path.basename(staging) + ".custo-runware.json")
            with open(relatorio, "w", encoding="utf-8") as f:
                json.dump(custos, f, ensure_ascii=False, indent=2)
        if custo_restaurado and roteiro_avulso is not None and os.path.isfile(rec.caminho(staging)):
            estado = rec.carregar(staging)
            estado["custo_runware"] = custos
            rec.salvar(staging, estado)
        rec.preservar(staging, destino, pronto)
        shutil.rmtree(staging, ignore_errors=True)
        raise
    with artifacts.slot(destino):
        if artifacts.inventory(destino) != expected:
            shutil.rmtree(staging, ignore_errors=True)
            raise RuntimeError("episode changed during generation; refusing promotion")
        try:
            exigir_sem_publicacao_pendente(destino)
        except RuntimeError:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        if os.path.isdir(destino):
            anterior = _promover(staging, destino, pronto or "incomplete")
        else:
            os.rename(staging, destino)
    return {**resultado, "pasta": destino,
            "mp4": os.path.join(destino, os.path.basename(resultado["mp4"])),
            "srt": os.path.join(destino, os.path.basename(resultado["srt"])),
            "post": os.path.join(destino, os.path.basename(resultado["post"]))}


def _saida_tts(n: dict) -> dict:
    """Saida serializavel da etapa tts: o audio vai so com o nome do arquivo."""
    audio = n.get("audio") or "narracao.mp3"
    return {**n, "audio": os.path.basename(audio)}


def _etapa_tts(pasta: str, tema: str, roteiro: dict, estilos: list | None, *,
               ct, voz: str | None, dry_run: bool, roteiro_novo: bool,
               do_cerebro, continuidade: str | None, gravar, antes_da_reescrita,
               escolher_trilha, atualizar_insumos) -> tuple[dict, dict, list | None]:
    """Etapa tts: narra as falas e, se a duracao nao couber, reescreve uma vez.

    E o que roda dentro do seam de `rec.executar`; nada aqui decide retomada. Se
    a narracao cai fora do contrato e ha roteiro novo, o roteiro e reescrito so
    por duracao e narrado de novo (falha de novo = `rec.Permanente`).

    Devolve `(saida, roteiro, estilos)`: a saida serializada e o estado que a
    reescrita mudou, que o chamador guarda para as etapas seguintes.
    """
    from . import recuperacao as rec

    def _narrar_etapa(falas: list[str], estilos: list | None,
                      vozes: list[str | None] | None) -> dict:
        if vozes is not None:
            return narrar(falas, pasta, voz, dry_run, ct, estilos=estilos, vozes=vozes)
        return narrar(falas, pasta, voz, dry_run, ct, estilos=estilos)

    vozes = vozes_personagem(roteiro, ct)
    n = _narrar_etapa([c["fala"] for c in roteiro["cenas"]], estilos, vozes)
    if dry_run:
        return _saida_tts(n), roteiro, estilos
    lo, hi = ct.duracao_s
    if lo <= sum(n["durs"]) <= hi:
        return _saida_tts(n), roteiro, estilos
    if do_cerebro is not None:
        raise rec.Permanente(
            f"roteiro aprovado narrado em {sum(n['durs']):.1f}s, "
            f"fora de {lo:g}-{hi:g}s; nao reescrevo o aprovado")
    estado = rec.carregar(pasta)
    if estado.get("reescrita_duracao") or not roteiro_novo:
        raise rec.Permanente(
            f"episodio rejeitado: narracao de {sum(n['durs']):.1f}s fora de "
            f"{lo:g}-{hi:g}s depois da reescrita")
    rec.registrar_falha(
        pasta, "tts",
        RuntimeError(f"narracao de {sum(n['durs']):.1f}s fora de {lo:g}-{hi:g}s"))
    pedido = llm.feedback_duracao(len(roteiro["narracao"].split()),
                                  n["duracao_base"], ct)
    aprovado_antes = roteiro
    try:
        roteiro = llm.gerar_roteiro(
            tema, dry_run=False, medir=None,
            revisao=(json.dumps(roteiro, ensure_ascii=False), pedido),
            continuidade=continuidade,
            antes_de_medir=antes_da_reescrita)
    except RuntimeError as e:
        if (aprovado_antes.get("jev") or {}).get("aprovado"):
            roteiro = aprovado_antes
            gravar(roteiro)
        raise rec.Permanente(str(e)) from e
    gravar(roteiro)
    estado = rec.carregar(pasta)
    estado["reescrita_duracao"] = True
    rec.salvar(pasta, estado)
    estilos = [c.get("estilo_voz") for c in roteiro["cenas"]] if ct.tomadas else None
    vozes = vozes_personagem(roteiro, ct)
    escolher_trilha(roteiro)  # roteiro reescrito: reescolhe e revalida antes de narrar
    atualizar_insumos(roteiro, estilos)
    n = _narrar_etapa([c["fala"] for c in roteiro["cenas"]], estilos, vozes)
    if not lo <= sum(n["durs"]) <= hi:
        raise rec.Permanente(
            f"episodio rejeitado: narracao de "
            f"{sum(n['durs']):.1f}s fora de {lo:g}-{hi:g}s "
            "depois da reescrita")
    return _saida_tts(n), roteiro, estilos


def _gerar_episodio(pasta: str, tema: str, voz: str | None = None,
                    bgm: str | None = None, dry_run: bool = False,
                    duracao_max_teste: float | None = None,
                    reaproveitar: bool = False, prep=None, ct=None,
                    do_cerebro=None, continuidade: str | None = None,
                    roteiro_avulso: dict | None = None, custo_runware: dict | None = None) -> dict:
    """O pipeline de um episodio em `pasta`: o destino, ou o staging do destino."""
    from . import temas

    slug = slugify(tema)
    roteiro_path = os.path.join(pasta, "roteiro.json")
    from . import recuperacao as rec
    retomando = os.path.isfile(rec.caminho(pasta)) and os.path.isfile(roteiro_path)

    narracao: dict = {}

    def gravar(dados: dict) -> None:
        with open(roteiro_path, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)

    estado_jev = {"n": 0}
    # Abertura (first 5 seconds): so no roteiro novo do LLM do en_folclore; o
    # aprovado literal e o modelo placeholder do dry-run nao passam pelo portao.
    estado_abertura = {"n": 0}
    # Coesao do seriado: portao proprio, depois da abertura e antes do Jev.
    estado_coesao = {"n": 0}
    gate_abertura = ct.tomadas and do_cerebro is None and not dry_run and roteiro_avulso is None

    from . import temporada as temporada_mod

    if ct.tomadas and continuidade:
        # Prova de continuidade: exatamente o texto que foi para o pedido.
        temporada_mod.gravar_continuidade(pasta, continuidade)

    def _aplicar_continuidade(dados: dict) -> None:
        """Fonte da continuidade e gancho do anterior nos campos de topo do roteiro.

        Roda antes do Jev para o recibo valer para a forma gravada. No roteiro
        aprovado o gancho de tela e o aprovado (ou nenhum): nao sobrescreve.
        """
        if ct.tomadas and prep is not None:
            temporada_mod.aplicar_continuidade(
                dados, prep, gancho=do_cerebro is None)

    def _portao_abertura(dados: dict) -> str | None:
        problemas = abertura.checar_abertura(dados, exigir_gancho_tela=True)
        if not problemas:
            return None
        estado_abertura["n"] += 1
        print(f"ABERTURA tentativa {estado_abertura['n']} recusada: "
              f"{'; '.join(problemas)}", flush=True)
        if estado_abertura["n"] >= 3:
            raise rec.Permanente(f"abertura reprovada 3x: {'; '.join(problemas)}")
        return _pedido_abertura(problemas)

    def _portao_coesao(dados: dict) -> str | None:
        anterior = getattr(getattr(prep, "anterior", None), "texto", "")
        problemas = seriado.checar_coesao(dados, anterior)
        if not problemas:
            return None
        estado_coesao["n"] += 1
        print(f"COESAO tentativa {estado_coesao['n']} recusada: "
              f"{'; '.join(problemas)}", flush=True)
        if estado_coesao["n"] >= 3:
            raise rec.Permanente(f"coesao reprovada 3x: {'; '.join(problemas)}")
        return _pedido_coesao(problemas)

    def _julgar_script(dados: dict, retentar: bool) -> str | None:
        """Gate do roteiro pronto. Retentar no maximo 3; reescrita de duracao julga 1 vez."""
        # legenda do post sem o prefixo de estilo do prompt de imagem (S01E15),
        # antes do vinculo Jev: o recibo vale para a legenda que vai ao ar
        legenda.limpar_metadados(dados.get("metadados") or {})
        _normalizar_gancho_tela(dados)
        if gate_abertura:
            pedido = _portao_abertura(dados)
            if pedido:
                return pedido
            pedido = _portao_coesao(dados)
            if pedido:
                return pedido
        tentativa = estado_jev["n"] + 1
        if retentar:
            estado_jev["n"] = tentativa
        vinculo = temas.vinculo_jev(dados, dry_run)
        try:
            nota, motivo = temas.julgar_roteiro(dados, dry_run=dry_run)
        except RuntimeError as e:
            _registrar_jev(pasta, dados, None, str(e), tentativa, False)
            raise
        if not temas._nota_jev_valida(nota):
            raise RuntimeError("nota Jev invalida: esperado numero finito de 0 a 10")
        aprovado = temas.passa_corte(nota)
        _registrar_jev(pasta, dados, nota, motivo, tentativa, aprovado, vinculo=vinculo)
        if aprovado:
            return None
        # Qualidade retenta ate 3. A reescrita de duracao (retentar=False) julga
        # uma vez: so para se a nota exibida ficou abaixo de 8. 8.0 segue.
        if not retentar or tentativa >= 3:
            raise RuntimeError(
                f"roteiro reprovado pelo Jev: {temas.nota_julgada(nota):.1f}/10 "
                f"apos {tentativa} tentativas — {motivo}")
        return llm.feedback_qualidade(nota, motivo, ct)

    def antes_de_medir(dados: dict) -> str | None:
        if do_cerebro is not None:
            pedido = _travar_aprovado(dados, do_cerebro, tema, ct)
            if pedido:
                return pedido
            _aplicar_continuidade(dados)
            # Qualificado (hash da versao exata, ou avo sem hash): sem Jev de texto.
            if pular_jev_do_aprovado_literal(prep):
                return None
            # Aprovado nao qualificado: Jev julga uma vez; abaixo de 8 para
            # sem reescrever as falas.
            try:
                return _julgar_script(dados, False)
            except RuntimeError as e:
                raise RuntimeError(f"{e}; roteiro aprovado nao e reescrito pelo job") from e
        _aplicar_continuidade(dados)
        if not dry_run:
            pedido = _pedido_duracao_estimada(dados, ct)
            if pedido:  # longo/curto demais: reescreve antes de gastar Jev e TTS
                return pedido
        return _julgar_script(dados, True)

    def antes_da_reescrita(dados: dict) -> str | None:
        _aplicar_continuidade(dados)
        return _julgar_script(dados, False)

    # Qualidade fecha (ate 3 roteiros julgados) antes de qualquer TTS. Duracao,
    # se precisar de roteiro novo, e 1 reescrita extra, julgada, fora dessas 3.
    if roteiro_avulso is not None:
        from .juizo_roteiro import aprovacao_avulso
        ok, motivo = aprovacao_avulso(str(roteiro_avulso.get("id") or ""),
                                     str(roteiro_avulso.get("pasta_avulsos") or ""))
        if not ok:
            raise RuntimeError(f"juizes avulsos: {motivo}")
        roteiro = _normalizar_roteiro(dict(roteiro_avulso), tema)
        _julgar_script(roteiro, False)
        gravar(roteiro)
        roteiro_novo = False
    elif (reaproveitar or retomando) and os.path.exists(roteiro_path):
        with open(roteiro_path, encoding="utf-8") as f:
            roteiro = json.load(f)
        # O normalizador preserva os campos da cena: RAW e efetivo ficam
        # equivalentes e o recibo Jev vale nos dois.
        _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run, somente_cache=True)
        roteiro = _normalizar_roteiro(roteiro, tema)
        _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run)
        roteiro_novo = False
    else:
        # EN: continuidade da temporada no pedido (PR 13). Sem `medir` aqui —
        # a sintese so roda depois do corte >= 8.
        roteiro = llm.gerar_roteiro(tema, dry_run=dry_run, medir=None,
                                    continuidade=continuidade,
                                    antes_de_medir=antes_de_medir,
                                    aprovado=do_cerebro)
        gravar(roteiro)
        roteiro_novo = True
    if do_cerebro is not None:
        _exigir_duracao_estimada(roteiro, ct, "roteiro aprovado")
    elif roteiro_novo and not dry_run:
        _exigir_duracao_estimada(roteiro, ct, "roteiro")
    estilos = [c.get("estilo_voz") for c in roteiro["cenas"]] if ct.tomadas else None

    humor = ""
    trilha = bgm

    def _escolher_trilha(dados: dict) -> None:
        """Escolhe a trilha e valida o credito antes de TTS/imagem: evidencia
        incompleta recusa sem gastar (o escrever_post repete a checagem final).
        O provisionamento da biblioteca (`garantir`) nao entra aqui: ele abastece
        os proximos episodios e continua depois das legendas."""
        nonlocal humor, trilha
        humor_roteiro = str(dados.get("humor_bgm") or dados.get("humor") or "").strip()
        if humor_roteiro:
            humor = musica.classificar_humor(
                dados.get("narracao") or tema, dry_run=dry_run, humor_roteiro=humor_roteiro)
        else:
            humor = musica.classificar_humor(dados.get("narracao") or tema, dry_run=dry_run)
        trilha = bgm or musica.escolher("musica", slug, humor=humor)
        if trilha is None:
            print("Aviso: pasta musica/ vazia — episodio sem trilha de fundo.")
        else:
            musica.credito_para_uso(trilha)
            print(f"Trilha[{humor}]: {os.path.basename(trilha)}")

    _escolher_trilha(roteiro)

    def _insumos_roteiro(roteiro, estilos):
        falas = [c["fala"] for c in roteiro["cenas"]]
        imagens = [c.get("imagens") if ct.tomadas else
                   (c.get("prompt_imagem"), c.get("personagens"))
                   for c in roteiro["cenas"]]
        return falas, {"tts": [falas, estilos, vozes_personagem(roteiro, ct), voz, ct.nome, dry_run],
                       "imagens": [imagens, ct.nome, dry_run]}

    falas, insumos = _insumos_roteiro(roteiro, estilos)
    hash_imagens_anterior = rec.carregar(pasta).get("hash_insumos", {}).get("imagens")
    rec.atualizar_insumos(pasta, falas, insumos)
    imagens_compativeis = bool(hash_imagens_anterior and hash_imagens_anterior ==
                               rec.carregar(pasta).get("hash_insumos", {}).get("imagens"))
    if not narracao:  # TTS so com roteiro ja aprovado (ou reaproveitado com nota >= 8)
        def _tts():
            # `rec.executar` persiste a saida da etapa: so o dict volta ao seam.
            # O roteiro/estilos que a reescrita mudou ficam com o chamador.
            nonlocal roteiro, estilos
            saida, roteiro, estilos = _etapa_tts(
                pasta, tema, roteiro, estilos, ct=ct, voz=voz, dry_run=dry_run,
                roteiro_novo=roteiro_novo, do_cerebro=do_cerebro,
                continuidade=continuidade, gravar=gravar,
                antes_da_reescrita=antes_da_reescrita,
                escolher_trilha=_escolher_trilha,
                atualizar_insumos=lambda r, e: rec.atualizar_insumos(
                    pasta, *_insumos_roteiro(r, e)))
            return saida

        bruto = rec.executar(pasta, "tts", _tts)
        if not isinstance(bruto, dict) or "durs" not in bruto:
            raise RuntimeError("tts sem saida serializada; recusando retomar")
        audio_nome = os.path.basename(bruto.get("audio") or "narracao.mp3")
        narracao = {**bruto, "audio": os.path.join(pasta, audio_nome)}
    origens_antigas = ler_manifesto(pasta).get("imagens", []) if reaproveitar else []
    imagens, origens = [], []

    def imagem_valida(dest):
        try:
            from PIL import Image
            with Image.open(dest) as imagem:
                imagem.load()
            return True
        except (OSError, ValueError):
            return False

    if roteiro_avulso is not None:
        estado = rec.carregar(pasta)
        if "imagens" in estado["concluidas"]:
            quantidade = sum(len(c["imagens"]) for c in roteiro["cenas"])
            if not imagens_compativeis or any(
                    not imagem_valida(os.path.join(pasta, f"imagem-{i:02d}.png"))
                    for i in range(1, quantidade + 1)):
                estado["concluidas"].remove("imagens")
                estado["saidas"].pop("imagens", None)
                rec.invalidar_dependentes(pasta, "imagens", estado)
                rec.salvar(pasta, estado)

    def _imagens():
        feitos, orig = [], []
        pedidos = []
        if ct.tomadas:
            for cena in roteiro["cenas"]:
                for img in cena["imagens"]:
                    dest = os.path.join(pasta, f"imagem-{len(feitos) + 1:02d}.png")
                    personagens = img.get("personagens") or ""
                    if roteiro_avulso is not None and isinstance(personagens, list):
                        personagens = ", ".join(personagens)
                    prompt = _prompt_da_imagem(
                        str(img["descricao"]), str(personagens), ct.nome,
                        avulso=roteiro_avulso is not None)
                    kwargs = (_opcoes_imagem_avulsa(img, len(feitos) + 1)
                              if roteiro_avulso is not None else {})
                    valida = (roteiro_avulso is not None and imagens_compativeis
                              and imagem_valida(dest))
                    if not valida:
                        pedidos.append((len(feitos), prompt, dest, kwargs))
                    orig.append("runware" if valida else None)
                    feitos.append(dest)
        else:
            for i, cena in enumerate(roteiro["cenas"], 1):
                dest = os.path.join(pasta, f"cena-{i:02d}.png")
                if reaproveitar and os.path.exists(dest):
                    orig.append(origens_antigas[i - 1] if i <= len(origens_antigas) else None)
                else:
                    prompt = _prompt_da_imagem(
                        str(cena["prompt_imagem"]), str(cena.get("personagens") or ""),
                        ct.nome)
                    pedidos.append((len(feitos), prompt, dest, {}))
                    orig.append(None)
                feitos.append(dest)
        with ThreadPoolExecutor(max_workers=4) as executor:
            futuros = [(i, executor.submit(copy_context().run, minimax.gerar_imagem,
                                          prompt, dest, dry_run=dry_run,
                                          **({"custo": custo_runware} if custo_runware is not None else {}),
                                          **kwargs))
                       for i, prompt, dest, kwargs in pedidos]
            for i, futuro in futuros:
                orig[i] = futuro.result()
        return {"imagens": [os.path.basename(p) for p in feitos], "origens": orig}

    img_saida = rec.executar(pasta, "imagens", _imagens)
    if img_saida and img_saida.get("imagens"):
        imagens = [os.path.join(pasta, n) for n in img_saida["imagens"]]
        origens = img_saida.get("origens") or []
    else:
        padrao = "imagem-*.png" if ct.tomadas else "cena-*.png"
        imagens = sorted(glob.glob(os.path.join(pasta, padrao)))
        origens = origens_antigas

    resumo_visual: dict = {}

    def _pares_visuais(lista: list[str]) -> list[tuple[str, str]]:
        """(arquivo, prompt) na ordem de `lista`; o prompt so serve para regerar."""
        prompts: dict[str, str] = {}
        if ct.tomadas:
            numero = 0
            for cena in roteiro["cenas"]:
                for img in cena["imagens"]:
                    numero += 1
                    prompts[f"imagem-{numero:02d}.png"] = _prompt_da_imagem(
                        str(img.get("descricao") or ""),
                        str(img.get("personagens") or ""), ct.nome)
        else:
            for numero, cena in enumerate(roteiro["cenas"], 1):
                prompts[f"cena-{numero:02d}.png"] = _prompt_da_imagem(
                    str(cena.get("prompt_imagem") or ""),
                    str(cena.get("personagens") or ""), ct.nome)
        return [(caminho, prompts.get(os.path.basename(caminho), "")) for caminho in lista]

    def _julgar_visual(pares, *, capa: bool = False, regenerar=None) -> dict:
        """Resumo curto do juiz visual: sem notas, sem base64, so o veredito."""
        from . import juiz_visual

        saida = juiz_visual.revisar_lote(
            pares, regenerar=regenerar, capa=capa,
            episodio_id=str(roteiro.get("id") or slug), diretorio=pasta,
            dry_run=dry_run)
        return {"ok": bool(saida.get("ok")),
                "pulado": bool(saida.get("pulado")),
                "imagens": len(saida.get("imagens") or []),
                "problemas": [str(p)[:300] for p in (saida.get("problemas") or [])][:5]}

    def _capa_no_disco() -> str | None:
        for nome in ("capa.jpg", "frame0.png"):
            caminho = os.path.join(pasta, nome)
            if os.path.isfile(caminho):
                return caminho
        return None

    if imagens:
        try:
            resumo_visual["imagens"] = _julgar_visual(
                _pares_visuais(imagens),
                regenerar=None)  # OIT-39: shadow, so registra; nao regera imagem
        except Exception as erro:  # juiz nunca derruba a geracao
            print(f"juiz_visual: aviso {type(erro).__name__}", flush=True)

    audio, marcas, sentencas, durs = (narracao[k] for k in ("audio", "marcas", "sentencas", "durs"))
    dur = sum(durs)
    if duracao_max_teste:
        dur = min(dur, duracao_max_teste)

    def _legendas():
        frases = subs.eventos_de_frases(sentencas) if sentencas else subs.agrupar_frases(marcas)
        srt_p = subs.escrever_srt(frases, os.path.join(pasta, "legendas.srt"))
        # O titulo do gancho vive so na capa/frame 0; nenhuma cena recebe "Gancho" no ASS.
        ass_p = subs.escrever_ass(frases, os.path.join(pasta, "legendas.ass"))
        return {"srt": os.path.basename(srt_p), "ass": os.path.basename(ass_p)}

    rec.atualizar_insumos(pasta, [c["fala"] for c in roteiro["cenas"]],
                          {"legendas": [marcas, sentencas]})
    rec.executar(pasta, "legendas", _legendas)
    srt = os.path.join(pasta, "legendas.srt")
    ass = os.path.join(pasta, "legendas.ass")

    if not dry_run:
        musica.garantir("musica", humor)  # abastece a biblioteca para os proximos episodios

    try:  # capa nao entra no MiniMax: e Pillow; falha so registra no resumo
        capa_antes = _capa_no_disco()
        if capa_antes:
            resumo_visual["capa"] = _julgar_visual([(capa_antes, "capa")], capa=True)
    except Exception as erro:
        print(f"juiz_visual: aviso {type(erro).__name__}", flush=True)

    def _render():
        if ct.tomadas:
            assert ct.tomadas is not None
            toms = render.planejar_tomadas(durs, imagens, cenas=roteiro["cenas"],
                                           tomadas_teto=ct.tomadas[1])
            print(f"Tomadas: {len(toms)} em {len(imagens)} imagens")
            mp = render.montar_tomadas(pasta, toms, audio, ass,
                                      os.path.join(pasta, "short.mp4"), bgm=trilha)
        else:
            toms = None
            mp = render.montar(imagens, audio, ass, os.path.join(pasta, "short.mp4"),
                               durs=durs, bgm=trilha)
        # O Buffer nao aceita capa separada: a capa com titulo vai no frame 0 do
        # proprio video. Do frame 1 em diante a cena 1 fica sem texto queimado.
        _queimar_capa_no_frame0(pasta, roteiro, mp, prep=prep)
        return {"mp4": os.path.basename(mp), "tomadas": toms}

    rend = rec.executar(pasta, "render", _render) or {}
    tomadas = rend.get("tomadas")
    mp4 = os.path.join(pasta, rend.get("mp4") or "short.mp4")
    from .artifacts import record_render_rights
    record_render_rights(pasta, trilha)
    post = escrever_post(pasta, roteiro.get("metadados", {}), dur, trilha=trilha, ct=ct,
                         jev=roteiro.get("jev"))
    cred = musica.credito(trilha)
    manifesto = {"perfil": ct.nome, "imagens": origens, "humor": humor,
                 "trilha": os.path.basename(trilha) if trilha else None,
                 "credito": cred if cred else None,
                 "ritmo": f"{narracao['ritmo']:+d}%",
                 "duracao_narracao_s": round(sum(durs), 2),
                 "provedor_tts": narracao.get("provedor_tts"),
                 "requests_provedores": custo.contagens(),
                 "chamadas_pagas": {"tts_gemini": custo.contagens().get("tts_gemini", 0)}}
    if custo_runware is not None:
        manifesto["custo_runware"] = custo_runware
    if tomadas is not None:
        manifesto["tomadas"] = tomadas
        manifesto["duracoes_cenas"] = [round(d, 3) for d in durs]
    if resumo_visual:
        manifesto["juiz_visual"] = resumo_visual
    from . import manifesto as manifesto_mod
    manifesto_mod.criar(pasta, manifesto)
    if prep is not None:
        with open(os.path.join(pasta, "temporada.json"), "w", encoding="utf-8") as f:
            json.dump(prep.recibo(), f, ensure_ascii=False, indent=2)
    # O render ja aconteceu; falha no juiz visual aqui so alerta e entra no
    # manifesto; nao apaga o mp4 nem levanta.
    try:
        capa_depois = _capa_no_disco()
        if capa_depois:
            resumo_visual["capa"] = _julgar_visual([(capa_depois, "capa")], capa=True)
    except Exception as erro:
        print(f"juiz_visual: aviso {type(erro).__name__}", flush=True)
        resumo_visual["capa"] = {"ok": False, "pulado": False,
                                 "problemas": [f"aviso {type(erro).__name__}"]}
    if resumo_visual:
        gravar_juiz_visual(pasta, resumo_visual)
    return {"pasta": pasta, "mp4": mp4, "srt": srt, "post": post,
            "dur": dur, "cenas": len(imagens), "trilha": trilha}


def gravar_juiz_visual(pasta: str, resumo_visual: dict) -> dict:
    """Grava juiz_visual sem apagar o que a cartela_final gravou (OIT-37)."""
    from . import manifesto as manifesto_mod
    return manifesto_mod.atualizar(pasta, juiz_visual=resumo_visual)


def rodar_lote(temas_txt: str, out_dir: str, voz: str | None = None,
               bgm: str | None = None, dry_run: bool = False,
               limite: int | None = None, reaproveitar: bool = False) -> list[dict]:
    from . import temas

    temas.jev_offline(dry_run)
    from .utils import ler_temas

    prep = None
    if perfil_ativo().tomadas:
        # EN: um episodio so, o proximo da temporada. A fila de temas nao escolhe.
        from .temporada import preparar_geracao
        prep = preparar_geracao()  # aprovado que nao cabe ja e Recusa aqui
        temas = [prep.tema]
    else:
        temas = ler_temas(temas_txt)[:limite]
    resultados = []
    erros: list[str] = []
    for tema in temas:
        resultado = None
        try:
            resultado = rodar_tema(tema, out_dir, voz=voz, bgm=bgm,
                                   dry_run=dry_run, reaproveitar=reaproveitar,
                                   prep=prep)
            resultados.append(resultado)
            print(f"OK  {tema}")
        except Exception as e:  # continua o lote, mas registra
            erros.append(f"{tema}: {e}")
            print(f"FALHA  {tema}: {e}")
        # OIT-63 (shadow): sugestao de titulo/tags por demanda real, registrada
        # junto do aviso do job. So le e loga; nunca muda o episodio nem o lote.
        if resultado:
            try:
                from . import busca_titulos
                busca_titulos.registrar(resultado.get("pasta") or "", dry_run=dry_run)
            except Exception as e:
                print(f"titulos(shadow): aviso {type(e).__name__}", flush=True)
    if erros:
        raise SystemExit("Falhas:\n" + "\n".join(erros))
    return resultados
