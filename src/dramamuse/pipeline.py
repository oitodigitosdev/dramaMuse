"""Gera um episódio com autora, regras locais e Jev antes da mídia.

O EN usa o contrato editorial corrente, no máximo duas correções de roteiro e
voz medida antes de imagens. Roteiro aprovado literal não é reescrito. A retomada
preserva artefatos válidos e contabiliza o custo acumulado. Publicação é separada.
"""
from __future__ import annotations

import glob
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
import json
import math
import os
import re
import shutil
import stat
import tempfile
import time

from . import abertura
from . import alinhamento
from . import custo
from . import elenco
from . import imagens as imagens_mod
from . import legenda
from . import llm, minimax, musica, render, subs, tts
from . import seriado
from .contrato import eh_modelado, para_roteiro, perfil_ativo
from .utils import slugify


class ReferenciaRecusada(RuntimeError):
    """Modelado abaixo do corte: a referencia e recusada antes de TTS/imagem.

    O texto veio do viral e nao e reescrito, entao nao ha correcao possivel:
    a referencia inteira fica fora e o turno tenta a proxima.
    """

    def __init__(self, nota: float, motivo: str, referencia_id: str = ""):
        self.nota = nota
        self.motivo = motivo
        self.referencia_id = referencia_id
        super().__init__(
            f"referencia {referencia_id or '?'} recusada pelo Jev: "
            f"{float(nota):.1f}/10 — {motivo}")


def gravar_roteiro(pasta: str, dados: dict) -> str:
    """Grava `roteiro.json` na pasta do episodio (dono unico)."""
    os.makedirs(pasta, exist_ok=True)
    destino = os.path.join(pasta, "roteiro.json")
    try:
        modo = stat.S_IMODE(os.stat(destino).st_mode)
    except FileNotFoundError:
        modo = 0o644
    tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=pasta, prefix=".roteiro-", suffix=".tmp",
            delete=False, encoding="utf-8",
        ) as f:
            tmp = f.name
            json.dump(dados, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, modo)
        os.replace(tmp, destino)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    return destino


def escrever_post(pasta: str, meta: dict, dur: float, trilha: str | None = None,
                  ct=None, jev: dict | None = None) -> str:
    ct = ct or perfil_ativo()
    dest = os.path.join(pasta, "post.md")
    tags = " ".join(meta.get("hashtags", []))
    cred = None
    if trilha:
        from .artifacts import gravar_credito, rights
        evidencia = os.path.join(pasta, "credito.txt")
        if not os.path.isfile(evidencia):
            cred = musica.credito(trilha)
            if not cred:
                raise RuntimeError("credito da trilha ausente para escrever o post")
            gravar_credito(pasta, cred)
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
    else:
        linha = f"Jev roteiro: {float(nota):.1f}/10 (tentativa {tentativa}) — {motivo}"
    print(linha, flush=True)
    gravar_roteiro(pasta, roteiro)



def _validar_modelado(roteiro: dict) -> None:
    """Roteiro modelado: cena com N >= 1 imagens e ancoras que abrem planos.

    A primeira ancora e 0.0 e as demais sao estritamente crescentes em [0, 1).
    A descricao aceita `prompt`/`imagem` como fallback, igual ao avulso."""
    referencia = roteiro.get("referencia")
    if referencia is not None and not isinstance(referencia, dict):
        raise ValueError("roteiro modelado: referencia exige objeto")
    for numero, cena in enumerate(roteiro.get("cenas") or [], 1):
        if not isinstance(cena, dict):
            raise ValueError(f"cena {numero} modelada exige objeto")
        imagens = cena.get("imagens")
        if not isinstance(imagens, list) or not imagens:
            raise ValueError(f"cena {numero} modelada exige pelo menos 1 imagem")
        anteriores: list[float] = []
        normalizadas = []
        for indice, imagem in enumerate(imagens, 1):
            if not isinstance(imagem, dict):
                raise ValueError(f"cena {numero} imagem {indice}: objeto esperado")
            descricao = imagem.get("descricao") or imagem.get("prompt") or ""
            if not str(descricao).strip():
                raise ValueError(f"cena {numero} imagem {indice}: descricao ausente")
            imagem = {**imagem, "descricao": str(descricao).strip()}
            ancora = imagem.get("ancora")
            if (isinstance(ancora, bool) or not isinstance(ancora, (int, float))
                    or not math.isfinite(float(ancora))
                    or not 0.0 <= float(ancora) < 1.0):
                raise ValueError(
                    f"cena {numero} imagem {indice}: ancora invalida "
                    f"(esperado numero em [0, 1))")
            if indice == 1 and float(ancora) != 0.0:
                raise ValueError(
                    f"cena {numero}: a primeira imagem modelada exige ancora 0.0")
            if anteriores and float(ancora) <= anteriores[-1]:
                raise ValueError(
                    f"cena {numero} imagem {indice}: ancoras precisam ser "
                    "estritamente crescentes")
            anteriores.append(float(ancora))
            normalizadas.append(imagem)
        cena["imagens"] = normalizadas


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
    if eh_modelado(roteiro):
        _validar_modelado(roteiro)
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
    erros = para_roteiro(roteiro).erros_roteiro(roteiro)
    if erros:
        raise ValueError(f"roteiro fora do contrato: {'; '.join(erros)}")
    return roteiro


def _id_da_referencia(roteiro: dict) -> str:
    referencia = roteiro.get("referencia")
    return (str(referencia.get("id") or "")
            if isinstance(referencia, dict) else "")


def _referencia_do_roteiro(roteiro: dict) -> dict | None:
    """Referencia completa do roteiro, quando ainda esta na raiz de dados."""
    identificador = _id_da_referencia(roteiro)
    if not identificador:
        return None
    try:
        from . import referencias
        return next((item for item in referencias.listar()
                     if str(item.get("id") or "") == identificador), None)
    except (OSError, ValueError):
        return None


def _mesma_referencia_modelada(novo: dict, salvo: dict) -> bool:
    """O roteiro salvo e o mesmo modelado (mesma referencia.id) do roteiro novo."""
    identificador = _id_da_referencia(novo)
    return bool(identificador and eh_modelado(novo) and eh_modelado(salvo)
                and identificador == _id_da_referencia(salvo))


def roteiro_salvo_na_retomada(tema: str, out_dir: str,
                              referencia_id: str | None = None) -> dict | None:
    """Roteiro modelado salvo (destino ou staging orfao) que `rodar_tema` vai reusar."""
    slug = slugify(tema)
    destino = os.path.join(out_dir, slug)
    if _episodio_pronto(destino):
        return None
    from . import recuperacao as rec
    pasta = rec.pasta_retomada(out_dir, slug)
    if not pasta:
        return None
    roteiro_path = os.path.join(pasta, "roteiro.json")
    if not os.path.isfile(roteiro_path):
        return None
    try:
        with open(roteiro_path, encoding="utf-8") as arquivo:
            salvo = json.load(arquivo)
    except (OSError, ValueError):
        return None
    if (not isinstance(salvo, dict) or not eh_modelado(salvo)
            or not isinstance(salvo.get("cenas"), list) or not salvo["cenas"]):
        return None
    if referencia_id is not None:
        alvo = {"modo": "modelado", "referencia": {"id": referencia_id}}
        if not _mesma_referencia_modelada(alvo, salvo):
            return None
    elif not _id_da_referencia(salvo):
        return None
    return salvo


def _exigir_jev_para_reaproveitar(pasta: str, roteiro: dict, dry_run: bool = False,
                                 *, somente_cache: bool = False) -> None:
    """Gate do `--reaproveitar`, antes de TTS/imagem/publish.

    Nota gravada abaixo de 8, ou `aprovado` falso, nao segue e nao gasta midia.
    No modelado a recusa e da referencia inteira (`ReferenciaRecusada`). Sem
    nota no artefato, julga agora (sem TYPESAFE_API_KEY nao passa). So dry_run
    explicito simula sem rede; a entrada recusa flag conflitante/invalida.
    """
    from . import temas

    modelado = eh_modelado(roteiro)
    jev = roteiro.get("jev")
    nota = jev.get("nota") if isinstance(jev, dict) else None
    if (isinstance(jev, dict) and isinstance(nota, (int, float))
            and type(nota) is not bool and math.isfinite(nota)
            and (not temas.passa_corte(nota) or jev.get("aprovado") is False)):
        if modelado:
            raise ReferenciaRecusada(
                temas.nota_julgada(nota),
                str(jev.get("motivo") or "recibo abaixo do corte"),
                _id_da_referencia(roteiro))
        raise RuntimeError(
            f"roteiro reprovado pelo Jev: {temas.nota_julgada(nota):.1f}/10 — "
            "--reaproveitar nao narra nem publica um roteiro reprovado")
    sem_julgamento = (jev is None or isinstance(jev, dict)
                      and nota is None and "vinculo" not in jev)
    continuidade = _continuidade_da_pasta(pasta)
    if not sem_julgamento:
        valido = temas.recibo_jev_valido(
            jev, roteiro, dry_run, continuidade=continuidade)
        if not valido:
            raise RuntimeError(
                "recibo Jev ausente, invalido ou obsoleto: --reaproveitar nao narra nem publica")
        return
    if somente_cache:
        # Pre-checagem: recibo ruim ja levantou. Sem recibo, o chamador que
        # ainda vai julgar segue. Quem nao julga depois tem de recusar.
        return
    jev = jev or {}
    try:
        tentativa = int(jev.get("tentativa") or 1)
    except (TypeError, ValueError):
        tentativa = 1
    vinculo = temas.vinculo_jev(roteiro, dry_run, continuidade=continuidade)
    try:
        nota_j, motivo = temas.julgar_roteiro(
            roteiro, dry_run=dry_run, continuidade=continuidade)
    except RuntimeError as e:
        _registrar_jev(pasta, roteiro, None, str(e), tentativa, False)
        raise
    if not temas._nota_jev_valida(nota_j):
        raise RuntimeError("nota Jev invalida: esperado numero finito de 0 a 10")
    aprovado = temas.passa_corte(nota_j)
    _registrar_jev(pasta, roteiro, nota_j, motivo, tentativa, aprovado, vinculo=vinculo)
    if not aprovado:
        if modelado:
            raise ReferenciaRecusada(
                temas.nota_julgada(nota_j), motivo, _id_da_referencia(roteiro))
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
    if ct.regras.entrega_voz:
        estilos = estilos or [""] * len(falas)
        total = sum(len(fala.split()) for fala in falas)
        estilos = [
            f"{str(item or '').rstrip('.')}. {ct.regras.entrega_voz} "
            f"Aim for about {ct.duracao_alvo_s * len(fala.split()) / max(1, total):.1f} seconds for this excerpt, preserving natural pacing and coherence."
            for fala, item in zip(falas, estilos, strict=True)
        ]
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
    if (not dry_run and not ct.regras.duracao_flexivel
            and ct.ajuste_ritmo_max_pct > 0 and not lo <= base <= hi):
        ritmo = tts.ritmo_para(base, ct)
        audio, marcas, sentencas, durs, *resto = _sintetizar(ritmo)
        info = resto[0] if resto else info
    ext_padrao = "wav" if info.get("provedor_tts") == "gemini" else "mp3"
    alinhamento_cenas = (
        info.get("alinhamento_cenas")
        or tts.resumo_alinhamento_cenas(falas, sentencas, ext_padrao)
    )
    return {"audio": audio, "marcas": marcas, "sentencas": sentencas, "durs": durs,
            "ritmo": ritmo, "duracao_base": base,
            "provedor_tts": info.get("provedor_tts"),
            "sinteses_tts": info.get("sinteses_tts", 0),
            "pausas_cortadas_s": info.get("pausas_cortadas_s", 0.0),
            "alinhamento_cenas": alinhamento_cenas}


def _prompt_com_ficha_elenco(prompt: str, personagens: str = "") -> str:
    prompt = elenco.aplicar_ficha_elenco(prompt, personagens)
    if not elenco.checar_ficha_elenco(prompt, personagens):
        raise RuntimeError("ficha visual canonica ausente no prompt de imagem")
    return prompt


def _referencia_obrigatoria(roteiro: dict) -> dict:
    """Referencia modelada pelo id: sem a transcricao do viral nao ha o que conferir."""
    referencia = roteiro.get("referencia")
    identificador = (str(referencia.get("id") or "").strip()
                     if isinstance(referencia, dict) else "")
    if not identificador:
        raise ValueError(
            "roteiro modelado sem referencia com id: informe o viral de origem; "
            "a fala precisa ser a transcricao literal")
    from . import referencias
    raiz = referencias.raiz_padrao()
    for ref in referencias.listar(raiz):
        if str(ref.get("id") or "") == identificador:
            return ref
    raise ValueError(
        f"roteiro modelado: referencia {identificador} nao encontrada em "
        f"{referencias.pasta_referencias(raiz)}")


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
    modelado = eh_modelado(roteiro)
    for cena in roteiro["cenas"]:
        if not isinstance(cena, dict) or not isinstance(cena.get("imagens"), list):
            raise ValueError("cena avulsa sem imagens")
        if modelado:
            if not cena["imagens"]:
                raise ValueError("cena modelada exige pelo menos 1 imagem")
        elif len(cena["imagens"]) != 2:
            raise ValueError("cada cena avulsa exige exatamente 2 imagens")
        for imagem in cena["imagens"]:
            if not isinstance(imagem, dict):
                raise ValueError("imagem avulsa invalida")
            imagem["descricao"] = imagem.get("descricao") or imagem.get("prompt") or ""
            if not str(imagem["descricao"]).strip():
                raise ValueError("imagem avulsa sem descricao")
    if modelado:
        _validar_modelado(roteiro)
        from . import modelado as modelado_mod
        modelado_mod.conferir_literal(_referencia_obrigatoria(roteiro), roteiro)
    roteiro["id"] = os.path.splitext(os.path.basename(caminho))[0]
    roteiro["avulso"] = True
    roteiro["pasta_avulsos"] = os.path.abspath(os.path.dirname(caminho))
    return roteiro


def _opcoes_imagem_avulsa(img: dict, indice: int) -> dict:
    from . import estilo_xilogravura as estilo
    return {"model": estilo.MODELO, "width": estilo.LARGURA, "height": estilo.ALTURA,
            "seed": estilo.seed_para(indice)}


def _prompt_da_imagem(descricao: str, personagens: str = "",
                      perfil: str | None = None, *, avulso: bool | None = None) -> str:
    """Prompt de imagem com as duas camadas: ficha canonica do elenco (OIT-69)
    antes e paleta fixa da temporada (OIT-80) no fim.

    A ficha entra primeiro porque valida os descritores do personagem; a paleta
    e um sufixo de estilo da temporada e nao interfere nessa checagem.
    """
    if avulso or (avulso is None and perfil == "en_folclore"):
        from .estilo_xilogravura import prompt_final
        return prompt_final(descricao)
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
        "must keep the standalone opening sentence, speak the previous chapter's last "
        "hook after that sentence, advance exactly one "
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


HUMOR_PADRAO_LITERAL = "noturno_neutro"
MAX_CORRECOES = 2


def humor_explicito(dados: dict, *, literal: bool = False, exigir: bool = False) -> str:
    """Humor do autor, sem modelo. Literal antigo sem o campo usa o padrao fixo."""
    bruto = str(dados.get("humor_bgm") or dados.get("humor") or "").strip().lower()
    if bruto in musica.HUMORES:
        return bruto
    if bruto:
        raise RuntimeError(f"humor_bgm {bruto!r} fora de {', '.join(musica.HUMORES)}")
    if literal or not exigir:
        return HUMOR_PADRAO_LITERAL
    raise RuntimeError(
        "humor_bgm ausente: use um de " + ", ".join(musica.HUMORES))


def cena_virada_efetiva(dados: dict) -> int | None:
    """Cena (1-based) da virada declarada pelo roteiro; ausente/invalida usa 70%.

    O campo `cena_virada` e do roteiro (o texto diz onde a reviravolta cai); so
    vale inteiro entre 2 e o total de cenas. Roteiro antigo sem o campo continua
    funcionando pelo padrao calculado, o mesmo do render.
    """
    if not isinstance(dados, dict):
        return None
    cenas = dados.get("cenas")
    n_cenas = len(cenas) if isinstance(cenas, list) else 0
    if n_cenas < 2:
        return None
    declarada = dados.get("cena_virada")
    if (isinstance(declarada, float) and math.isfinite(declarada)
            and declarada.is_integer()):
        declarada = int(declarada)
    if (isinstance(declarada, int) and not isinstance(declarada, bool)
            and 2 <= declarada <= n_cenas):
        return declarada
    return render.cena_virada_padrao(n_cenas)


def _continuidade_da_pasta(pasta: str, fallback: str | None = None) -> str:
    caminho = os.path.join(pasta, "continuidade.txt")
    if os.path.isfile(caminho):
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    return fallback or ""


def _capa_do_frame0(pasta: str, roteiro: dict, prep=None) -> str:
    """Grava `capa.jpg` com o texto do gancho (ou o titulo) para o inicio do video.

    O texto grande nao vai para o ASS: ele existe so na capa que
    `queimar_no_frame0` sobrepoe aos primeiros `capa.CAPA_INICIO_S` s do short.mp4.
    O selo do avulso nunca mostra o id interno (`capa.texto_do_selo`).
    """
    from . import capa

    gancho = roteiro.get("gancho_tela")
    texto = (str(gancho.get("texto") or "") if isinstance(gancho, dict)
             else str(gancho or "")).strip()
    texto = texto or str(roteiro.get("titulo") or capa.SERIE_PADRAO.upper())
    # A 1a imagem da cena 1 mostra a ameaca (regra de abertura); o frame 0 a usa
    # de fundo para o gancho em tela nao abrir sobre um quadro sem o episodio.
    primeira = os.path.join(pasta, "imagem-01.png")
    imagem = primeira if os.path.isfile(primeira) else ""
    episodio = getattr(prep, "episodio", None)
    identificador = str(roteiro.get("id") or "")
    if not identificador and episodio is not None:
        identificador = str(getattr(episodio, "id", "") or "")
    avulso = (roteiro.get("avulso") is True
              or identificador.casefold().startswith("avulso-"))
    selo = capa.texto_do_selo(roteiro, identificador) if avulso else None
    numeros = {}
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
                               episodio=int(numeros.get("episodio", 17)),
                               selo=selo, imagem=imagem)


def _queimar_capa_no_frame0(pasta: str, roteiro: dict, mp4: str, prep=None) -> str:
    """Cobre os primeiros `capa.CAPA_INICIO_S` s do video com a capa; depois a cena fica limpa.

    Grava `capa.json` com offset 0 e o sha256 do mp4 final: e esse offset que o
    publicar manda ao Instagram/TikTok como capa do post.
    """
    from . import capa

    capa_jpg = _capa_do_frame0(pasta, roteiro, prep)
    tmp = mp4 + ".capa.mp4"
    try:
        capa.queimar_no_frame0(mp4, capa_jpg, tmp)
        os.replace(tmp, mp4)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    capa.gravar_capa_json(pasta, mp4, offset_ms=0, segundos=0)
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


def _carregar_checkpoint_staging(out_dir: str, slug: str, destino: str,
                                 staging: str, *, pronto: bool) -> dict | None:
    """Decide de onde carregar o checkpoint ao abrir um staging (destino ou órfão)."""
    if pronto:
        return None
    from . import recuperacao as rec
    orfao, candidatos = rec._escolher_orfao_para_retomada(
        out_dir, slug, destino, excluir=staging)
    if orfao is not None:
        return rec.adotar_orfao(out_dir, slug, staging, origem=orfao)
    estado = rec.retomar(destino, staging)
    if estado is not None and candidatos:
        rec._limpar_orfaos(candidatos, vencedor=staging)
    return estado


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
    ct = para_roteiro(roteiro_avulso)
    if reaproveitar and ct.tomadas:
        raise RuntimeError(f"--reaproveitar ainda nao existe para o perfil {ct.nome}")
    continuidade = None
    if ct.tomadas and roteiro_avulso is None and prep is not None:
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
        from . import recuperacao as rec
        trava_staging = rec.travar_staging(staging)
        expected = artifacts.inventory(destino)
        pronto = _episodio_pronto(destino)
        if reaproveitar:
            _trazer_do_pronto(destino, staging)
        estado_anterior = _carregar_checkpoint_staging(
            out_dir, slug, destino, staging, pronto=bool(pronto))
    custo_restaurado = False
    try:
        extras = {"roteiro_avulso": roteiro_avulso} if roteiro_avulso is not None else {}
        extras["custo_runware"] = {"teto_usd": teto_usd, "real_usd": 0.0,
                                   "estimado_usd": 0.0, "imagens": {}}
        if estado_anterior:
            anterior = estado_anterior.get("custo_runware")
            if anterior is None:
                relatorio_staging = staging + ".custo-runware.json"
                if os.path.isfile(relatorio_staging):
                    with open(relatorio_staging, encoding="utf-8") as f:
                        anterior = json.load(f)
                elif roteiro_avulso is not None:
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
                anterior_teto = anterior.get("teto_usd")
                extras["custo_runware"]["teto_usd"] = (
                    min(anterior_teto, teto_usd) if anterior_teto is not None and teto_usd is not None
                    else anterior_teto if anterior_teto is not None else teto_usd)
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
    except BaseException as erro:
        from . import recuperacao as rec
        custos = extras["custo_runware"]
        if custo_restaurado and (custos["real_usd"] or custos["estimado_usd"]):
            relatorio = os.path.join(out_dir, os.path.basename(staging) + ".custo-runware.json")
            with open(relatorio, "w", encoding="utf-8") as f:
                json.dump(custos, f, ensure_ascii=False, indent=2)
        if custo_restaurado and (os.path.isfile(rec.caminho(staging))
                                 or custos["real_usd"] or custos["estimado_usd"]):
            estado = rec.carregar(staging)
            estado["custo_runware"] = custos
            rec.salvar(staging, estado)
        rec.preservar(staging, destino, pronto)
        shutil.rmtree(staging, ignore_errors=True)
        os.close(trava_staging)
        if isinstance(erro, rec.Esgotada):
            # A mensagem nasce no staging, que acaba de ser apagado; o sidecar
            # preservado no destino é o caminho que a pessoa precisa editar.
            try:
                estado = rec.carregar(destino)
            except RuntimeError:
                estado = {}
            if estado.get("esgotada"):
                raise rec.Esgotada(rec.mensagem_esgotada(destino, estado)) from erro
        raise
    try:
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
            rec.limpar_orfaos_pos_promocao(out_dir, slug)
    finally:
        os.close(trava_staging)
    return {**resultado, "pasta": destino,
            "mp4": os.path.join(destino, os.path.basename(resultado["mp4"])),
            "srt": os.path.join(destino, os.path.basename(resultado["srt"])),
            "post": os.path.join(destino, os.path.basename(resultado["post"]))}


def _saida_tts(n: dict) -> dict:
    """Saida serializavel da etapa tts: o audio vai so com o nome do arquivo."""
    audio = n.get("audio") or "narracao.mp3"
    return {**n, "audio": os.path.basename(audio)}


def _etapa_tts(pasta: str, roteiro: dict, estilos: list | None, *,
               ct, voz: str | None, dry_run: bool) -> tuple[dict, dict, list | None]:
    """Narra uma vez, sem reescrever o roteiro nem acelerar o áudio."""
    def _narrar_etapa(falas: list[str], estilos: list | None,
                      vozes: list[str | None] | None) -> dict:
        if vozes is not None:
            return narrar(falas, pasta, voz, dry_run, ct, estilos=estilos, vozes=vozes)
        return narrar(falas, pasta, voz, dry_run, ct, estilos=estilos)

    vozes = vozes_personagem(roteiro, ct)
    n = _narrar_etapa([c["fala"] for c in roteiro["cenas"]], estilos, vozes)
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
        gravar_roteiro(pasta, dados)

    correcoes = {"n": 0}
    # Abertura e coesao: roteiro novo do en_folclore. O aprovado literal e
    # recusado sem reescrita. O dry-run nao passa por esses portoes.
    avulso = bool(ct.tomadas and prep is None)
    gate_local = ct.tomadas and do_cerebro is None and not dry_run and roteiro_avulso is None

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

    def _contexto_jev() -> str:
        return _continuidade_da_pasta(pasta, continuidade)

    def _pedir_correcao(rotulo: str, problemas: list[str], pedido: str) -> str:
        if correcoes["n"] >= MAX_CORRECOES:
            raise rec.Permanente(
                f"{rotulo} reprovado apos {MAX_CORRECOES} correcoes: "
                f"{'; '.join(problemas)}")
        correcoes["n"] += 1
        print(f"{rotulo} correcao {correcoes['n']}/{MAX_CORRECOES}: "
              f"{'; '.join(problemas)}", flush=True)
        return pedido

    def _recusar_literal(rotulo: str, problemas: list[str]) -> None:
        if problemas:
            raise rec.Permanente(
                f"roteiro aprovado fora de {rotulo}: {'; '.join(problemas)}; "
                "nao reescrevo")

    def _problemas_palavras(dados: dict) -> list[str]:
        return [c.motivo for c in ct.checar_roteiro(dados)
                if not c.ok and c.nome == "palavras"]

    def _problemas_humor(dados: dict) -> list[str]:
        try:
            humor_explicito(dados, literal=do_cerebro is not None,
                            exigir=bool(ct.tomadas) and do_cerebro is None)
        except RuntimeError as exc:
            return [str(exc)]
        return []

    def _problemas_locais(dados: dict) -> list[str]:
        problemas = _problemas_palavras(dados)
        if do_cerebro is not None:
            return problemas
        if ct.tomadas:
            problemas += _problemas_humor(dados)
        if gate_local:
            problemas += abertura.checar_abertura(dados, exigir_gancho_tela=True)
            problemas += abertura.checar_gancho_forte(dados)
            gancho = dados.get("gancho_tela")
            texto_gancho = (str(gancho.get("texto") or "").strip()
                            if isinstance(gancho, dict)
                            else str(gancho or "").strip())
            if texto_gancho:
                from . import modelado as modelado_mod
                erro_capa = modelado_mod.problema_capa_frase_inteira(texto_gancho)
                if erro_capa:
                    problemas.append(f"gancho_tela: {erro_capa}")
            anterior = getattr(getattr(prep, "anterior", None), "texto", "")
            if not avulso:
                problemas += seriado.checar_coesao(dados, anterior)
        return problemas

    def _julgar_script(dados: dict, retentar: bool) -> str | None:
        """Autora ja rodou. No maximo duas correcoes no total, depois o Jev."""
        if avulso:
            from .avulsos import marcar
            marcar(dados, tema)
        legenda.limpar_metadados(dados.get("metadados") or {})
        _normalizar_gancho_tela(dados)
        if avulso and roteiro_avulso is None and isinstance(dados.get("gancho_tela"), dict):
            from . import modelado as modelado_mod
            dados["gancho_tela"]["politica_capa"] = modelado_mod.POLITICA_CAPA
        modelado = eh_modelado(dados)
        if not dry_run:
            if modelado:
                # Texto do viral nao e reescrito: so falta fala na cena 1 ou
                # gancho_tela.texto, e isso se conserta na origem, nao no job.
                minimos = abertura.checar_abertura(dados, exigir_gancho_tela=True)
                if minimos:
                    raise rec.Permanente(
                        "roteiro modelado fora da abertura minima: "
                        + "; ".join(minimos))
            else:
                locais = _problemas_locais(dados)
                if locais:
                    if do_cerebro is not None:
                        _recusar_literal("regras", locais)
                    if not retentar:
                        raise rec.Permanente(
                            f"roteiro fora das regras: {'; '.join(locais)}")
                    pedido = ("Fix these checks and reply with the complete JSON only:\n"
                              + "\n".join(f"- {p}" for p in locais))
                    if any(p.startswith("cena ") or "gancho_tela" in p for p in locais):
                        pedido += "\nHOOK RULES (first 5 seconds):\n" + abertura.REGRAS_GANCHO
                    if any("abre_do_anterior" in p or "fio_que_avanca" in p
                           or "gancho_proximo" in p for p in locais):
                        pedido += "\n" + seriado.REGRAS_SERIADO
                    return _pedir_correcao("ROTEIRO", locais, pedido)
        tentativa = correcoes["n"] + 1
        ctx = _contexto_jev()
        vinculo = temas.vinculo_jev(dados, dry_run, continuidade=ctx)
        try:
            nota, motivo = temas.julgar_roteiro(
                dados, dry_run=dry_run, continuidade=ctx)
        except RuntimeError as e:
            _registrar_jev(pasta, dados, None, str(e), tentativa, False)
            raise
        if not temas._nota_jev_valida(nota):
            raise RuntimeError("nota Jev invalida: esperado numero finito de 0 a 10")
        aprovado = temas.passa_corte(nota)
        _registrar_jev(pasta, dados, nota, motivo, tentativa, aprovado, vinculo=vinculo)
        if aprovado:
            return None
        if modelado:
            # A fala e a transcricao do viral: nao ha correcao por LLM. A
            # referencia inteira cai antes de TTS/imagem; o turno tenta a proxima.
            raise ReferenciaRecusada(
                temas.nota_julgada(nota), motivo, _id_da_referencia(dados))
        if not retentar or do_cerebro is not None or correcoes["n"] >= MAX_CORRECOES:
            raise RuntimeError(
                f"roteiro reprovado pelo Jev: {temas.nota_julgada(nota):.1f}/10 "
                f"apos {correcoes['n']} correcoes — {motivo}")
        return _pedir_correcao(
            "JEV", [motivo], llm.feedback_qualidade(nota, motivo, ct))

    def antes_de_medir(dados: dict) -> str | None:
        if do_cerebro is not None:
            pedido = _travar_aprovado(dados, do_cerebro, tema, ct)
            if pedido:
                return pedido
            _aplicar_continuidade(dados)
            try:
                return _julgar_script(dados, False)
            except RuntimeError as e:
                raise RuntimeError(
                    f"{e}; roteiro aprovado nao e reescrito pelo job") from e
        _aplicar_continuidade(dados)
        return _julgar_script(dados, True)

    if roteiro_avulso is not None:
        roteiro = _normalizar_roteiro(dict(roteiro_avulso), tema)
        if avulso:
            from .avulsos import marcar
            marcar(roteiro, tema)
        if retomando and os.path.exists(roteiro_path):
            with open(roteiro_path, encoding="utf-8") as f:
                salvo = json.load(f)
            if _mesma_referencia_modelada(roteiro, salvo):
                # Regra 12: o recibo vincula o roteiro como o app gravou; a forma
                # remontada pela release nova nao pode invalidar a voz ja paga.
                referencia = _referencia_do_roteiro(salvo)
                if referencia is not None:
                    from . import modelado
                    modelado.conferir_literal(referencia, salvo)
                roteiro = salvo
            else:
                legenda.limpar_metadados(roteiro.get("metadados") or {})
                _normalizar_gancho_tela(roteiro)
                roteiro["jev"] = salvo.get("jev")
            _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run, somente_cache=True)
            if not temas.recibo_jev_valido(
                    roteiro.get("jev"), roteiro, dry_run,
                    continuidade=_continuidade_da_pasta(pasta)):
                raise RuntimeError(
                    "recibo Jev ausente, invalido ou obsoleto: "
                    "--reaproveitar nao narra nem publica")
        else:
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
    if eh_modelado(roteiro):
        ct = para_roteiro(roteiro)
    if do_cerebro is not None:
        _exigir_duracao_estimada(roteiro, ct, "roteiro aprovado")
    elif roteiro_novo and not dry_run:
        _exigir_duracao_estimada(roteiro, ct, "roteiro")
    estilos = [c.get("estilo_voz") for c in roteiro["cenas"]] if ct.tomadas else None
    virada = cena_virada_efetiva(roteiro)

    humor = ""
    trilha = bgm

    def _escolher_trilha(dados: dict) -> None:
        """Escolhe a trilha e valida o credito antes de TTS/imagem: evidencia
        incompleta recusa sem gastar (o escrever_post repete a checagem final).
        A manutenção da biblioteca acontece fora da geração."""
        nonlocal humor, trilha
        humor = humor_explicito(
            dados, literal=do_cerebro is not None,
            exigir=(bool(ct.tomadas) and do_cerebro is None and not dry_run
                    and not eh_modelado(dados)))
        trilha = bgm or musica.escolher("musica", slug, humor=humor)
        if trilha is None:
            if not dry_run:
                raise rec.Permanente(
                    f"sem trilha com credito para o humor {humor}; recusando antes de "
                    "TTS/imagem: musica/ sem faixa (confira musica.escolher)")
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
        from dataclasses import asdict
        from . import tts_gemini
        config_voz = {"modelo": os.getenv("GEMINI_TTS_MODELO", tts_gemini.MODELO_PADRAO),
                      "voz": os.getenv("GEMINI_TTS_VOZ", tts_gemini.VOZ_PADRAO),
                      "vozes_personagem": tts.VOZES_PERSONAGEM, "ritmo": tts.RITMO_PCT}
        return falas, {"tts": [falas, estilos, vozes_personagem(roteiro, ct), voz,
                               ct.nome, dry_run, asdict(ct.regras), config_voz],
                       "imagens": [imagens, ct.nome, dry_run, ct.regras.versao]}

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
                pasta, roteiro, estilos, ct=ct, voz=voz, dry_run=dry_run)
            return saida

        bruto = rec.executar(pasta, "tts", _tts)
        if not isinstance(bruto, dict) or "durs" not in bruto:
            raise RuntimeError("tts sem saida serializada; recusando retomar")
        audio_nome = os.path.basename(bruto.get("audio") or "narracao.mp3")
        narracao = {**bruto, "audio": os.path.join(pasta, audio_nome)}
    if not dry_run:
        duracao = ct.checar_duracao(sum(narracao["durs"]))
        if not duracao.ok:
            if not ct.regras.duracao_flexivel:
                lo, hi = ct.duracao_s
                raise rec.Permanente(
                    f"episodio rejeitado: voz medida {sum(narracao['durs']):.1f}s fora de "
                    f"{lo:g}-{hi:g}s; paro sem imagens e sem reescrever o roteiro")
            raise rec.Permanente(f"voz medida invalida: {duracao.motivo}")
        print(f"Voz medida: {duracao.valor} ({duracao.esperado})", flush=True)
    origens_antigas = ler_manifesto(pasta).get("imagens", []) if reaproveitar else []
    imagens, origens = [], []
    # Recibos gravados por esta execucao: a retentativa no mesmo job pode pular
    # a imagem sem exigir o hash de uma execucao anterior.
    imagens_desta_execucao: set[str] = set()

    def imagem_valida(dest):
        try:
            from PIL import Image
            with Image.open(dest) as imagem:
                imagem.load()
            return True
        except (OSError, ValueError):
            return False

    if ct.tomadas:
        estado = rec.carregar(pasta)
        if "imagens" in estado["concluidas"]:
            quantidade = sum(len(c.get("imagens") or []) for c in roteiro["cenas"])
            if not imagens_compativeis or any(
                    (not imagem_valida(os.path.join(pasta, f"imagem-{i:02d}.png"))
                     or rec.origem_imagem(pasta, f"imagem-{i:02d}.png") is None)
                    for i in range(1, quantidade + 1)):
                estado["concluidas"].remove("imagens")
                estado["saidas"].pop("imagens", None)
                rec.invalidar_dependentes(pasta, "imagens", estado)
                rec.salvar(pasta, estado)

    def _imagens():
        feitos, orig = [], []
        pedidos = []
        if ct.tomadas:
            from . import capa as capa_mod
            from . import modelado as modelado_mod
            for cena in roteiro["cenas"]:
                for img in cena["imagens"]:
                    dest = os.path.join(pasta, f"imagem-{len(feitos) + 1:02d}.png")
                    if str(img.get("tipo") or "") == "cartela":
                        texto = modelado_mod._texto_de_cartela(img.get("texto"))
                        if texto is not None:
                            capa_mod.desenhar_cartela(dest, texto)
                            rec.registrar_imagem(pasta, os.path.basename(dest), "cartela")
                            imagens_desta_execucao.add(os.path.basename(dest))
                            orig.append("cartela")
                            feitos.append(dest)
                            continue
                        # Cartela gravada antes da regra (longa ou com marca do viral):
                        # vira ilustracao comum, como `modelado.montar_roteiro` ja faz
                        # no roteiro novo. O dict fica coerente em memoria para o render
                        # nao marcar `estatico` nesta imagem.
                        img.pop("tipo", None)
                        img.pop("texto", None)
                        print(f"Cartela fora da regra vira ilustracao: "
                              f"{os.path.basename(dest)}", flush=True)
                    personagens = img.get("personagens") or ""
                    if roteiro_avulso is not None and isinstance(personagens, list):
                        personagens = ", ".join(personagens)
                    prompt = _prompt_da_imagem(
                        str(img["descricao"]), str(personagens), ct.nome,
                        avulso=avulso)
                    kwargs = (_opcoes_imagem_avulsa(img, len(feitos) + 1)
                              if avulso else {})
                    negativo = img.get("negativo")
                    if negativo:
                        # Roteiro sem o campo mantem o payload identico (retomada
                        # de imagens ja pagas nao deve mudar por causa da novidade).
                        kwargs["negativo"] = str(negativo)
                    pedidos.append((len(feitos), prompt, dest, kwargs))
                    orig.append(None)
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
        pendentes = []
        for i, prompt, dest, kwargs in pedidos:
            nome = os.path.basename(dest)
            origem = rec.origem_imagem(pasta, nome)
            if origem is not None and (
                    roteiro_avulso is None or nome in imagens_desta_execucao
                    or (imagens_compativeis and imagem_valida(dest))):
                orig[i] = origem
            else:
                pendentes.append((i, prompt, dest, kwargs))
        if not dry_run and os.getenv("RUNWARE_API_KEY"):
            # A inferencia Runware ja usa um slot; nao enfileire outras imagens
            # depois de esgotar a espera ou o orcamento da primeira falha.
            for i, prompt, dest, kwargs in pendentes:
                orig[i] = minimax.gerar_imagem(
                    prompt, dest, dry_run=dry_run,
                    **({"custo": custo_runware} if custo_runware is not None else {}),
                    **kwargs)
                rec.registrar_imagem(pasta, os.path.basename(dest), orig[i], custo=custo_runware)
                imagens_desta_execucao.add(os.path.basename(dest))
        else:
            erro = None
            with ThreadPoolExecutor(max_workers=4) as executor:
                futuros = {executor.submit(copy_context().run, minimax.gerar_imagem,
                                              prompt, dest, dry_run=dry_run,
                                              **({"custo": custo_runware} if custo_runware is not None else {}),
                                              **kwargs): (i, dest)
                           for i, prompt, dest, kwargs in pendentes}
                for futuro in as_completed(futuros):
                    i, dest = futuros[futuro]
                    try:
                        orig[i] = futuro.result()
                        # Ramo sem Runware (dry_run ou sem RUNWARE_API_KEY): não há cobrança
                        # nem leitura concorrente de `custo_runware` com workers em andamento.
                        rec.registrar_imagem(pasta, os.path.basename(dest), orig[i], custo=None)
                        imagens_desta_execucao.add(os.path.basename(dest))
                    except Exception as falha:
                        if erro is None:
                            erro = falha
            if erro is not None:
                raise erro
        return {"imagens": [os.path.basename(p) for p in feitos], "origens": orig}

    try:
        img_saida = rec.executar(pasta, "imagens", _imagens)
    finally:
        if custo_runware is not None:
            estado = rec.carregar(pasta)
            estado["custo_runware"] = custo_runware
            rec.salvar(pasta, estado)
    if img_saida and img_saida.get("imagens"):
        imagens = [os.path.join(pasta, n) for n in img_saida["imagens"]]
        origens = img_saida.get("origens") or []
    else:
        padrao = "imagem-*.png" if ct.tomadas else "cena-*.png"
        imagens = sorted(glob.glob(os.path.join(pasta, padrao)))
        origens = origens_antigas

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
    cenas_alinhamento = narracao.get("alinhamento_cenas")
    if not isinstance(cenas_alinhamento, list) or len(cenas_alinhamento) != len(roteiro["cenas"]):
        cenas_alinhamento = []
        for idx in range(1, len(roteiro["cenas"]) + 1):
            wav_nome = f"fala-{idx:02d}.wav"
            mp3_nome = f"fala-{idx:02d}.mp3"
            if os.path.isfile(os.path.join(pasta, wav_nome)):
                arq_nome: str | None = wav_nome
            elif os.path.isfile(os.path.join(pasta, mp3_nome)):
                arq_nome = mp3_nome
            else:
                arq_nome = None
            origem = "unknown"
            if idx - 1 < len(sentencas) and isinstance(sentencas[idx - 1], dict):
                origem = str(sentencas[idx - 1].get("origem_tempos") or "unknown")
            cenas_alinhamento.append({
                "cena": idx,
                "arquivo_audio": arq_nome,
                "origem_tempos": origem,
                "fracao_casamento": None,
            })
    alinhamento.gravar_alinhamento(pasta, cenas_alinhamento)

    def _render():
        if ct.tomadas:
            assert ct.tomadas is not None
            modelado = eh_modelado(roteiro)
            por_cena = [len(c.get("imagens") or []) for c in roteiro["cenas"]] if modelado else None
            ancoras = ([[float(img["ancora"]) for img in c["imagens"]]
                        for c in roteiro["cenas"]] if modelado else None)
            cartelas = ([[str(img.get("tipo") or "") == "cartela" for img in c["imagens"]]
                         for c in roteiro["cenas"]] if modelado else None)
            toms = render.planejar_tomadas(durs, imagens, cenas=roteiro["cenas"],
                                           ancoras=ancoras, imagens_por_cena=por_cena,
                                           cartelas=cartelas,
                                           tomadas_teto=ct.limites_tomadas(sum(durs))[1],
                                           cena_virada=virada)
            print(f"Tomadas: {len(toms)} em {len(imagens)} imagens")
            mp = render.montar_tomadas(pasta, toms, audio, ass,
                                      os.path.join(pasta, "short.mp4"), bgm=trilha,
                                      cena_virada=virada)
        else:
            toms = None
            mp = render.montar(imagens, audio, ass, os.path.join(pasta, "short.mp4"),
                               durs=durs, bgm=trilha, cena_virada=virada)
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
                 "pausas_cortadas_s": round(
                     float(narracao.get("pausas_cortadas_s") or 0.0), 2),
                 "provedor_tts": narracao.get("provedor_tts"),
                 "requests_provedores": custo.contagens(),
                 "chamadas_pagas": {"tts_gemini": custo.contagens().get("tts_gemini", 0)}}
    if custo_runware is not None:
        manifesto["custo_runware"] = custo_runware
    if tomadas is not None:
        manifesto["tomadas"] = tomadas
        manifesto["duracoes_cenas"] = [round(d, 3) for d in durs]
    from . import manifesto as manifesto_mod
    manifesto_mod.criar(pasta, manifesto)
    if prep is not None:
        temporada_mod.gravar_recibo(pasta, prep.recibo())
    return {"pasta": pasta, "mp4": mp4, "srt": srt, "post": post,
            "dur": dur, "cenas": len(imagens), "trilha": trilha}


def rodar_lote(temas_txt: str, out_dir: str, voz: str | None = None,
               bgm: str | None = None, dry_run: bool = False,
               limite: int | None = None, reaproveitar: bool = False,
               teto_usd: float | None = None) -> list[dict]:
    from . import temas

    temas.jev_offline(dry_run)
    from .utils import ler_temas

    prep = None
    if perfil_ativo().tomadas:
        from .avulsos import tema_do_dia
        temas = [tema_do_dia()]
    else:
        temas = ler_temas(temas_txt)[:limite]
    resultados = []
    erros: list[str] = []
    for tema in temas:
        try:
            resultado = rodar_tema(tema, out_dir, voz=voz, bgm=bgm,
                                   dry_run=dry_run, reaproveitar=reaproveitar,
                                   prep=prep, teto_usd=teto_usd)
            resultados.append(resultado)
            print(f"OK  {tema}")
        except Exception as e:  # continua o lote, mas registra
            erros.append(f"{tema}: {e}")
            print(f"FALHA  {tema}: {e}")
    if erros:
        raise SystemExit("Falhas:\n" + "\n".join(erros))
    return resultados
