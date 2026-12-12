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
from . import legenda
from . import llm, minimax, musica, render, subs, tts
from .contrato import eh_modelado, para_roteiro, perfil_ativo
from .manifesto import ler_manifesto as ler_manifesto
from .templates import registro as templates_registro
from .roteiros import registro as roteiros_registro
from .utils import redigir, slugify


RECIBO_INVALIDO = ("recibo Jev ausente, invalido ou obsoleto: "
                   "--reaproveitar nao narra nem publica")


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
        validado = musica.credito_para_uso(trilha)
        if not validado:
            raise RuntimeError("credito da trilha ausente para escrever o post")
        gravar_credito(pasta, validado)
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


def _mudou_modo_ou_referencia(novo: dict, salvo: dict) -> bool:
    """True quando a retomada troca modo (inventado <-> modelado) ou referencia modelada."""
    if eh_modelado(novo) != eh_modelado(salvo):
        return True
    return eh_modelado(novo) and _id_da_referencia(novo) != _id_da_referencia(salvo)


def _t2_modelado_adulto(template: str | None, roteiro: dict) -> bool:
    """O T2 (animado) nao reusa modelado com fala em 1a pessoa de vida adulta."""
    if template != "animado" or not eh_modelado(roteiro):
        return False
    from . import modelado as modelado_mod
    return bool(modelado_mod.falas_com_marca_de_adulto(roteiro))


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


def exigir_mascote_antes_de_modelar(tema: str, out_dir: str) -> None:
    """Aplica o pré-requisito do T2 antes do LLM que prepara a referência viral."""
    from . import recuperacao as rec

    slug = slugify(tema)
    destino = os.path.join(out_dir, slug)
    pasta = None if _episodio_pronto(destino) else rec.pasta_retomada(out_dir, slug)
    # Um episódio concluído não transfere seu template para um staging novo.
    pasta = pasta or os.path.join(out_dir, f".{slug}.staging-preflight")
    if templates_registro.escolher(out_dir, pasta, persistir=False) == "animado":
        from .templates import animado

        animado.exigir_mascote(dry_run=False)


def _exigir_jev_para_reaproveitar(pasta: str, roteiro: dict, dry_run: bool = False,
                                 *, somente_cache: bool = False) -> None:
    """Gate do `--reaproveitar`, antes de TTS/imagem/publish.

    Nota gravada abaixo de 8, ou `aprovado` falso, nao segue e nao gasta midia.
    No modelado a recusa e da referencia inteira (`ReferenciaRecusada`). Sem
    nota no artefato, julga agora (sem TYPESAFE_API_KEY nao passa). Recibo de
    mapeamento antigo tambem e rejulgado agora, preservando a midia paga. So
    dry_run explicito simula sem rede; a entrada recusa flag conflitante/invalida.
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
    obsoleto = False
    if not sem_julgamento:
        valido = temas.recibo_jev_valido(
            jev, roteiro, dry_run, continuidade=continuidade)
        if valido:
            return
        obsoleto = temas.recibo_jev_obsoleto(
            jev, roteiro, dry_run, continuidade=continuidade)
        if not obsoleto:
            raise RuntimeError(RECIBO_INVALIDO)
        # Mapeamento antigo: o veredito nao vale, mas roteiro e midia paga sao
        # os mesmos. Cai no julgamento novo abaixo; somente_cache sai sem gastar
        # e quem nao julgar depois tem de recusar.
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
        if not obsoleto:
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


def _exigir_recibo_vigente(pasta: str, roteiro: dict, dry_run: bool) -> None:
    """Retomada do roteiro salvo: exige recibo, mas rejulga o de mapeamento antigo.

    Recibo abaixo do corte levanta no proprio gate; sem recibo, ou com recibo
    invalido por outro motivo, recusa sem gastar. So o mapeamento antigo vira
    julgamento novo: roteiro e midia ja paga continuam valendo.
    """
    from . import temas

    _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run, somente_cache=True)
    continuidade = _continuidade_da_pasta(pasta)
    if temas.recibo_jev_valido(roteiro.get("jev"), roteiro, dry_run,
                               continuidade=continuidade):
        return
    if not temas.recibo_jev_obsoleto(roteiro.get("jev"), roteiro, dry_run,
                                     continuidade=continuidade):
        raise RuntimeError(RECIBO_INVALIDO)
    _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run)


def _estilo_entrega_voz(fala: str, item: str | None, ct) -> str:
    """Expande o preset de `estilo_voz` com a diretriz de entrega do contrato.

    O alvo em segundos depende só desta cena e da taxa alvo do contrato
    (`palavras_alvo / duracao_alvo_s`), nunca do total de palavras das demais
    cenas — editar uma cena não muda o insumo nem repaga as outras.
    """
    prefixo = f"{str(item or '').rstrip('.')}. {ct.regras.entrega_voz}"
    if ct.palavras_alvo > 0 and ct.duracao_alvo_s > 0:
        alvo_s = ct.duracao_alvo_s * len(fala.split()) / ct.palavras_alvo
        return (
            f"{prefixo} Aim for about {alvo_s:.1f} seconds for this excerpt, "
            "preserving natural pacing and coherence."
        )
    return prefixo


def narrar(falas: list[str], pasta: str, voz: str | None = None,
           dry_run: bool = False, ct=None, estilos: list[str] | None = None,
           vozes: list[str | None] | None = None) -> dict:
    """Narra no ritmo base e, fora da duracao do contrato (so quando o perfil permite
    ajuste de ritmo), de novo no rate calculado da medicao. Legendas e karaoke usam
    as marcas da sintese final. `estilos` = `estilo_voz` por cena (Gemini, M5);
    `vozes` = `voz_personagem` por cena (OIT-67, fallback para a narracao)."""
    ct = ct or perfil_ativo()
    voz = voz or tts.voz_padrao(ct)
    # Lista vazia é ausência de presets: sem isso o `zip(strict=True)` abaixo
    # reclamaria de tamanho e derrubaria a narração.
    estilos_originais = list(estilos) if estilos else None
    if ct.regras.entrega_voz:
        base_estilos = estilos_originais if estilos_originais is not None else [""] * len(falas)
        estilos = [
            _estilo_entrega_voz(fala, item, ct)
            for fala, item in zip(falas, base_estilos, strict=True)
        ]
    # O TTS EN guarda recibo por cena e reaproveita o wav pago; aqui só sai o
    # mp3 do edge de uma rodada anterior (quem re-sintetiza no edge apaga o resto).
    for velho in glob.glob(os.path.join(pasta, "fala-*.mp3")):
        os.remove(velho)
    ritmo = tts.RITMO_PCT
    passar_edge = estilos_originais is not None and bool(ct.regras.entrega_voz)

    def _sintetizar(ritmo: int):
        if vozes is not None:
            if passar_edge:
                return tts.sintetizar_cenas(
                    falas, pasta, voz, dry_run, ritmo, estilos, vozes,
                    estilos_edge=estilos_originais)
            return tts.sintetizar_cenas(falas, pasta, voz, dry_run, ritmo, estilos, vozes)
        if passar_edge:
            return tts.sintetizar_cenas(
                falas, pasta, voz, dry_run, ritmo, estilos,
                estilos_edge=estilos_originais)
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
    """Prompt de imagem do episodio: xilogravura sombria (`estilo_xilogravura`).

    `personagens`, `perfil` e `avulso` ficam na assinatura dos chamadores
    historicos; o estilo nao muda com o perfil.
    """
    from .estilo_xilogravura import prompt_final
    return prompt_final(descricao)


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


def _exigir_duracao_estimada(roteiro: dict, ct, origem: str) -> None:
    """Fora da estimativa de duracao nao narra."""
    chec = ct.checar_duracao_estimada(_palavras(roteiro))
    if chec is not None and not chec.ok:
        raise RuntimeError(f"{origem} nao cabe antes do TTS: {chec.motivo}; "
                           "nao narro, nao gero imagem")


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


MAX_CORRECOES = 2


def humor_explicito(dados: dict, *, exigir: bool = False) -> str:
    """Humor do autor, sem modelo. Sem o campo e com exigir=False usa o padrao fixo."""
    bruto = str(dados.get("humor_bgm") or dados.get("humor") or "").strip().lower()
    if bruto in musica.HUMORES:
        return bruto
    if bruto:
        raise RuntimeError(f"humor_bgm {bruto!r} fora de {', '.join(musica.HUMORES)}")
    if not exigir:
        return "noturno_neutro"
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


def _continuidade_da_pasta(pasta: str) -> str:
    """Texto de `continuidade.txt` (episodios antigos); vazio no episodio independente."""
    caminho = os.path.join(pasta, "continuidade.txt")
    if os.path.isfile(caminho):
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    return ""


def escolher_render_short(*, dry_run: bool, tentar_remotion, tentar_ffmpeg) -> dict:
    """Renderer padrao `remotion_m4`; `DRAMAMUSE_RENDERER=ffmpeg` e dry_run usam ffmpeg.

    Qualquer falha do remotion_m4 (sem chave, sem node, erro HTTP, tsc, render,
    timeout) vira aviso e cai no caminho ffmpeg, sem derrubar o episodio. A funcao
    e pequena para ser testada sem rodar o episodio inteiro. `OrcamentoEsgotado`
    nao e falha de renderer: sobe sem fallback, senao o teto Runware viraria
    gasto pago (MiniMax ou imagens do ffmpeg). `Permanente` (ex.: falha ao
    persistir o custo no checkpoint) tambem sobe sem fallback.
    """
    from . import recuperacao, remotion_m4

    if dry_run or remotion_m4.renderer_ativo() != "remotion_m4":
        meta = dict(tentar_ffmpeg() or {})
        meta.setdefault("renderer", "ffmpeg")
        return meta
    try:
        meta = dict(tentar_remotion() or {})
        meta.setdefault("renderer", "remotion_m4")
        return meta
    except (custo.OrcamentoEsgotado, recuperacao.Permanente):
        raise
    except Exception as exc:
        motivo = redigir(str(exc)) or type(exc).__name__
        print(f"Aviso: remotion_m4 falhou ({type(exc).__name__}: {motivo}); "
              "caindo no ffmpeg", flush=True)
        meta = dict(tentar_ffmpeg() or {})
        meta["renderer"] = "ffmpeg"
        meta["renderer_fallback"] = motivo
        return meta


def _gravar_render(pasta: str, rend: dict, manifesto: dict, trilha: str | None,
                   *, vincular_arquivo: bool = True) -> str:
    from . import artifacts, capa, gastos, manifesto as manifesto_mod

    mp4 = os.path.join(pasta, rend.get("mp4") or "short.mp4")
    if vincular_arquivo:
        # O offset da capa precisa ficar vinculado aos bytes do render escolhido.
        capa.gravar_capa_json(pasta, mp4, offset_ms=0, segundos=0)
        artifacts.record_render_rights(pasta, trilha)
    # O dict devolvido pelo renderer e a fonte unica dos metadados do render:
    # toda chave dele entra no manifesto (menos `mp4`), sem lista paralela onde
    # um campo novo pode ser esquecido. Valor None nao vai; renderer padrao ffmpeg.
    metadados = {campo: valor for campo, valor in rend.items()
                 if campo != "mp4" and valor is not None}
    metadados["renderer"] = metadados.get("renderer") or "ffmpeg"
    # Totais lidos do ledger na hora de gravar: depois do fallback o manifesto
    # recebe o agregado deduplicado sem perder `m4_usage`/`custo_m4_usd`.
    if gastos.existe(pasta):
        metadados["gastos"] = gastos.agregar(pasta)
    manifesto_mod.criar(pasta, {**manifesto, **metadados})
    return mp4


def _fallback_por_reprovacao(pasta: str, rend: dict, tentar_ffmpeg) -> dict:
    from . import recuperacao, verificar

    motivo = verificar.motivo_fallback_remotion(pasta)
    if motivo is None:
        return rend
    motivo = redigir(motivo)
    print(f"Aviso: verificador reprovou o Remotion ({motivo}); caindo no ffmpeg",
          flush=True)
    try:
        fallback = tentar_ffmpeg()
    except custo.OrcamentoEsgotado:
        raise
    except Exception as exc:
        raise recuperacao.Permanente(redigir(f"fallback ffmpeg falhou: {exc}")) from None
    custo_m4 = {campo: rend[campo] for campo in ("m4_usage", "custo_m4_usd")
                if campo in rend}
    return {**fallback, **custo_m4, "renderer": "ffmpeg", "renderer_fallback": motivo}


def _capa_do_frame0(pasta: str, roteiro: dict) -> str:
    """Grava `capa.jpg` com o texto do gancho (ou o titulo) para o inicio do video.

    O texto grande nao vai para o ASS: ele existe so na capa, que o render
    sobrepoe aos primeiros `capa.CAPA_INICIO_S` s do short.mp4 na mesma passada
    final do `ass` (parametro `capa` de `render.montar`/`montar_tomadas`).
    O selo do avulso nunca mostra o id interno (`capa.texto_do_selo`).
    """
    from . import capa
    from . import gradacao

    gancho = roteiro.get("gancho_tela")
    texto = (str(gancho.get("texto") or "") if isinstance(gancho, dict)
             else str(gancho or "")).strip()
    texto = texto or str(roteiro.get("titulo") or capa.SERIE_PADRAO.upper())
    # A 1a imagem da cena 1 mostra a ameaca (regra de abertura); o frame 0 a usa
    # de fundo para o gancho em tela nao abrir sobre um quadro sem o episodio.
    primeira = os.path.join(pasta, "imagem-01.png")
    imagem = primeira if os.path.isfile(primeira) else ""
    identificador = str(roteiro.get("id") or "")
    avulso = (roteiro.get("avulso") is True
              or identificador.casefold().startswith("avulso-"))
    selo = capa.texto_do_selo(roteiro, identificador) if avulso else None
    numeros = {}
    for chave in ("temporada", "episodio"):
        try:
            numeros[chave] = int(roteiro[chave])
        except (KeyError, TypeError, ValueError):
            pass
    # A capa e o frame 0 do video: usa a mesma imagem graduada das tomadas.
    graduadas, temp_gradacao = gradacao.graduadas([imagem] if imagem else [])
    try:
        return capa.capa_do_gancho(os.path.join(pasta, "capa.jpg"), texto,
                                   temporada=int(numeros.get("temporada", 1)),
                                   episodio=int(numeros.get("episodio", 17)),
                                   selo=selo, imagem=graduadas.get(imagem, imagem))
    finally:
        gradacao.limpar(temp_gradacao)


def _episodio_pronto(pasta: str) -> str | None:
    """Motivo pelo qual `pasta` ja e um episodio pronto, ou None. Publicado
    (publicacao.json) ou verificado com o mesmo criterio do publicar
    (verificacao.json ok e sha256 igual ao do short.mp4 atual)."""
    if os.path.isfile(os.path.join(pasta, "publicacao.json")):
        return "publicacao.json"
    try:
        from .artifacts import verified
        verified(pasta)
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
    estado = None if rec._destino_concluido(destino) else rec.retomar(destino, staging)
    if estado is not None and candidatos:
        rec._limpar_orfaos(candidatos, vencedor=staging)
    return estado


def _trazer_do_pronto(destino: str, staging: str) -> None:
    """Copia para o staging o que o `--reaproveitar` reusa do episodio pronto."""
    for nome in ("roteiro.json", roteiros_registro.ARQUIVO, "manifesto.json"):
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
               reaproveitar: bool = False, roteiro_avulso: dict | None = None,
               teto_usd: float | None = None) -> dict:
    """Um episodio. Com `out/<slug>` ja pronto, gera em staging e so troca a
    pasta no fim (rename atomico), preservando a versao anterior."""
    from . import temas

    temas.jev_offline(dry_run)
    ct = para_roteiro(roteiro_avulso)
    if reaproveitar and ct.tomadas:
        raise RuntimeError(f"--reaproveitar ainda nao existe para o perfil {ct.nome}")
    slug = slugify(tema)
    destino = os.path.join(out_dir, slug)
    from . import artifacts
    os.makedirs(out_dir, exist_ok=True)
    with artifacts.slot(destino):
        from .journal_publicacao import exigir_sem_publicacao_pendente
        exigir_sem_publicacao_pendente(destino)
        staging = tempfile.mkdtemp(dir=out_dir, prefix=f".{slug}.staging-")
        from . import recuperacao as rec
        trava_staging: int | None = None
        try:
            trava_staging = rec.travar_staging(staging)
            expected = artifacts.inventory(destino)
            pronto = _episodio_pronto(destino)
            if reaproveitar:
                _trazer_do_pronto(destino, staging)
            estado_anterior = _carregar_checkpoint_staging(
                out_dir, slug, destino, staging, pronto=bool(pronto))
        except BaseException:
            if trava_staging is not None:
                os.close(trava_staging)
            shutil.rmtree(staging, ignore_errors=True)
            relatorio_staging = staging + ".custo-runware.json"
            try:
                os.remove(relatorio_staging)
            except OSError:
                pass
            raise
    custo_restaurado = False
    custo_herdado_destino = (0.0, 0.0)
    terminal_esgotada: Exception | None = None
    try:
        extras = {"roteiro_avulso": roteiro_avulso} if roteiro_avulso is not None else {}
        extras["custo_runware"] = {"teto_usd": teto_usd, "real_usd": 0.0,
                                   "estimado_usd": 0.0, "imagens": {}}
        anterior = None
        herdado_de_promovido = False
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
        if (anterior is None and not dry_run and not pronto
                and rec._destino_concluido(destino)
                and os.path.isfile(rec.caminho(destino))):
            # Regeneracao apos episodio promovido reprovar no --verificar:
            # o teto do episodio continua contando o gasto Runware ja feito.
            try:
                candidato = rec.carregar(destino).get("custo_runware")
                if isinstance(candidato, dict):
                    anterior = candidato
                    herdado_de_promovido = True
            except (OSError, ValueError, RuntimeError):
                anterior = None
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
            if not herdado_de_promovido:
                extras["custo_runware"]["imagens"] = anterior["imagens"]
            else:
                custo_herdado_destino = (
                    extras["custo_runware"]["real_usd"],
                    extras["custo_runware"]["estimado_usd"],
                )
        custo_restaurado = True
        resultado = _gerar_episodio(staging, tema, voz=voz, bgm=bgm, dry_run=dry_run,
                                    duracao_max_teste=duracao_max_teste,
                                    reaproveitar=reaproveitar, ct=ct,
                                    teto_usd=teto_usd, **extras)
    except BaseException as erro:
        from . import recuperacao as rec
        custos = extras["custo_runware"]
        houve_custo = (custos["real_usd"], custos["estimado_usd"]) != custo_herdado_destino
        if custo_restaurado and houve_custo:
            relatorio = os.path.join(out_dir, os.path.basename(staging) + ".custo-runware.json")
            with open(relatorio, "w", encoding="utf-8") as f:
                json.dump(custos, f, ensure_ascii=False, indent=2)
        if custo_restaurado and (os.path.isfile(rec.caminho(staging)) or houve_custo):
            estado = rec.carregar(staging)
            estado["custo_runware"] = custos
            rec.salvar(staging, estado)
        rec.preservar(staging, destino, pronto)
        # Se o destino já tinha um short.mp4 promovido (ex.: reprovado no --verificar),
        # `preservar` não mistura a regeneração parcial nele; manter o staging como órfão
        # quando já houve etapa paga, esgotamento ou custo preserva a retomada para a próxima rodada.
        manter_staging = False
        if (not dry_run and not pronto and rec._destino_concluido(destino)
                and os.path.isfile(rec.caminho(staging))):
            try:
                manter_staging = _estado_justifica_manter_staging(
                    rec.carregar(staging), staging, houve_custo)
            except RuntimeError:
                manter_staging = False
        if not manter_staging:
            shutil.rmtree(staging, ignore_errors=True)
        os.close(trava_staging)
        if isinstance(erro, rec.Esgotada):
            pasta_esgotada = staging if manter_staging else destino
            try:
                estado = rec.carregar(pasta_esgotada)
            except RuntimeError:
                estado = {}
            if estado.get("esgotada"):
                terminal_esgotada = rec.Esgotada(
                    rec.mensagem_esgotada(pasta_esgotada, estado))
            else:
                raise
        else:
            raise
    if terminal_esgotada is not None:
        # Fora do `except`: a exceção tratada não entra em `__context__` com a
        # causa crua (que pode carregar segredo). A mensagem já vai redigida.
        rec.relancar_sem_causa(terminal_esgotada)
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

    def _no_destino(chave: str) -> str | None:
        # O T2 em modo amostra (`DRAMAMUSE_T2_SO_PROPS=1`) nao gera mp4/srt;
        # o caminho so existe quando o render devolveu o arquivo.
        valor = resultado.get(chave)
        return os.path.join(destino, os.path.basename(valor)) if valor else None

    return {**resultado, "pasta": destino,
            "mp4": _no_destino("mp4"),
            "srt": _no_destino("srt"),
            "post": _no_destino("post")}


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


def _insumos_roteiro(roteiro: dict, estilos: list | None, *, ct, voz: str | None,
                     dry_run: bool) -> tuple[list[str], dict]:
    """Insumos das etapas pagas (hash que invalida a etapa quando muda).

    A base do endpoint TTS só entra no hash da etapa quando difere da padrão:
    com a base padrão o hash volta a ser o mesmo de antes do recibo por cena, e
    um checkpoint legado com TTS íntegro continua pulando a síntese. A base
    continua no insumo POR CENA (`tts._insumo_fala`), que é novo e não tem
    legado para preservar."""
    falas = [c["fala"] for c in roteiro["cenas"]]
    imagens = [c.get("imagens") if ct.tomadas else
               (c.get("prompt_imagem"), c.get("personagens"))
               for c in roteiro["cenas"]]
    from dataclasses import asdict
    from . import tts_gemini
    config_voz = {"modelo": tts_gemini.modelo_ativo(),
                  "voz": tts_gemini.voz_ativa(),
                  "vozes_personagem": tts.VOZES_PERSONAGEM, "ritmo": tts.RITMO_PCT}
    base = tts_gemini.base_ativa()
    if base != tts_gemini.BASE_PADRAO:
        config_voz["base"] = base
    provedor_tts = tts.provedor_tts_en() if ct.tomadas and not dry_run else "gemini"
    if provedor_tts != "gemini":
        config_voz["provedor"] = provedor_tts
    return falas, {"tts": [falas, estilos, vozes_personagem(roteiro, ct), voz,
                           ct.nome, dry_run, asdict(ct.regras), config_voz],
                   "imagens": [imagens, ct.nome, dry_run, ct.regras.versao]}


def _mesma_faixa(um: str, outro: str, sha256: str) -> bool:
    """Mesmo arquivo pelo caminho resolvido ou pelo conteudo (o sha da epoca)."""
    from . import recuperacao as rec
    if os.path.realpath(um) == os.path.realpath(outro):
        return True
    return os.path.isfile(um) and rec._digest_arquivo(um) == sha256


def _trilha_da_retomada(gravada: dict, bgm: str | None) -> str:
    """Resolve e valida a faixa gravada no checkpoint antes de gastar.

    A pasta registrada manda: um `--musica` com outra faixa e conflito explicito
    (nunca troca silenciosa), e o mesmo basename em outro diretorio nao pode
    acusar a faixa original de alterada. Checkpoint legado sem `pasta` procura a
    faixa pelo sha entre os caminhos conhecidos (diretorio do `--musica` e
    `musica/`), entao a original intacta na biblioteca tambem vence o homonimo."""
    from . import recuperacao as rec
    nome = gravada["nome"]
    sha256 = gravada["sha256"]
    pasta_salva = gravada.get("pasta")
    if isinstance(pasta_salva, str) and pasta_salva:
        candidato = os.path.join(pasta_salva, nome)
        if not os.path.isfile(candidato):
            raise rec.Permanente(f"trilha da retomada ausente: {nome}")
        if rec._digest_arquivo(candidato) != sha256:
            raise rec.Permanente(
                f"trilha da retomada alterada: {nome} (sha256 divergente)")
        origem = candidato
    else:
        conhecidos = []
        if bgm is not None:
            conhecidos.append(os.path.join(os.path.dirname(os.path.abspath(bgm)), nome))
        caminho_padrao = os.path.join("musica", nome)
        if caminho_padrao not in conhecidos:
            conhecidos.append(caminho_padrao)
        achada = next((c for c in conhecidos
                       if os.path.isfile(c) and rec._digest_arquivo(c) == sha256), None)
        if achada is None:
            if any(os.path.isfile(c) for c in conhecidos):
                raise rec.Permanente(
                    f"trilha da retomada alterada: {nome} (sha256 divergente)")
            raise rec.Permanente(f"trilha da retomada ausente: {nome}")
        origem = achada
    if bgm is not None and not _mesma_faixa(bgm, origem, sha256):
        raise rec.Permanente(
            f"trilha da retomada diverge de --musica: registrada {nome} em {origem}; "
            f"--musica aponta para {os.path.abspath(bgm)}")
    return origem


# Templates com caminho no pipeline: `dossie` segue o miolo daqui e `animado`
# desvia para `_render_animado` logo depois do prologo comum (roteiro, Jev,
# trilha). O teste de despacho garante que todo id do registro esta nesta lista;
# um id novo no registro sem tratamento reprova o teste, nao o job.
TEMPLATES_TRATADOS = ("dossie", "animado")


def _render_animado_com_teto(pasta: str, roteiro: dict, *, trilha: str | None,
                             humor: str = "", ct, dry_run: bool,
                             custo_runware: dict | None = None) -> dict:
    """Aciona o piloto do T2 com o checkpoint de recuperação do episódio.

    O sidecar (`recuperacao.json`) já foi criado/atualizado antes da chamada:
    uma falha aqui conta tentativa na etapa `t2` e o staging é preservado pelo
    tratador de `rodar_tema`, então a próxima rodada retoma o `t2/` sem repagar
    roteiro, Jev, TTS nem imagens. No teto, levanta `Esgotada`; o episódio não
    avança nem publica.
    """
    from . import recuperacao as rec

    estado = rec.carregar(pasta)
    if estado.get("esgotada"):
        raise rec.Esgotada(rec.mensagem_esgotada(pasta, estado))
    try:
        return _render_animado(pasta, roteiro, trilha=trilha, humor=humor,
                               ct=ct, dry_run=dry_run,
                               custo_runware=custo_runware)
    except custo.OrcamentoEsgotado as erro:
        raise rec.Permanente(f"T2 animado: orçamento esgotado ({redigir(str(erro))})") from None
    except (rec.Esgotada, rec.Permanente):
        raise
    except Exception as erro:
        mensagem = redigir(str(erro))
    # Fora do `except`: `registrar_falha` pode levantar `Esgotada` sem encadear
    # a causa crua do piloto (que pode carregar segredo).
    estado = rec.registrar_falha(pasta, "t2", mensagem)
    raise RuntimeError(
        f"T2 animado: tentativa {estado['tentativas']['t2']}/"
        f"{estado['teto']['t2']} falhou: {mensagem}") from None


def _render_animado(pasta: str, roteiro: dict, *, trilha: str | None,
                    humor: str = "", ct, dry_run: bool,
                    custo_runware: dict | None = None) -> dict:
    """T2 Animado: o piloto faz narracao, imagens, mix e legenda proprios.

    Nao roda o TTS Gemini, as imagens Runware nem as legendas ASS/ffmpeg do T1.
    O prologo do pipeline (roteiro, Jev, trilha + credito) roda igual ao T1: a
    trilha ja escolhida e validada viaja ao piloto em `roteiro_minimo.json`
    (`musica_faixa`, que o piloto respeita no mix) e o credito sai no manifesto
    e no post.md como no dossie. A retomada usa o checkpoint do episodio: o
    sidecar e a pasta `t2/` (roteiro minimo + midia paga) sao preservados e
    copiados de volta pelo `recuperacao.py`; `montar_minimo` reusa o roteiro
    minimo salvo quando as falas batem, sem nova chamada de LLM.
    """
    from .templates import animado

    rend = dict(animado.renderizar_animado(
        pasta, roteiro, trilha=trilha, dry_run=dry_run,
        custo_runware=custo_runware, contrato=ct) or {})
    metricas = rend.get("metricas") or {}
    dur = float(metricas.get("duracao_s") or 0.0)
    post = escrever_post(pasta, roteiro.get("metadados") or {}, dur, trilha=trilha,
                         ct=ct, jev=roteiro.get("jev"))
    cred = musica.credito(trilha)
    manifesto = {"perfil": ct.nome, "template": animado.TEMPLATE_NOME, "humor": humor,
                 "trilha": os.path.basename(trilha) if trilha else None,
                 "credito": cred if cred else None,
                 "roteiro_template": roteiro.get("roteiro_template"),
                 "duracao_narracao_s": round(dur, 2),
                 "requests_provedores": custo.contagens()}
    if metricas.get("provedor_tts"):
        # Provedor efetivo da narração do T2 (gemini ou edge por fallback).
        manifesto["provedor_tts"] = metricas["provedor_tts"]
        manifesto["voz_tts"] = metricas.get("voz_tts")
        if metricas.get("fallback_tts"):
            manifesto["fallback_tts"] = metricas["fallback_tts"]
    if metricas.get("ppm") is not None:
        # Ritmo final da narração (palavras/min), a mesma medida do log.
        manifesto["ppm"] = metricas["ppm"]
    if custo_runware is not None:
        manifesto["custo_runware"] = custo_runware
        from . import recuperacao as rec
        estado = rec.carregar(pasta)
        estado["custo_runware"] = custo_runware
        rec.salvar(pasta, estado)
    if rend.get("mp4"):
        _gravar_render(pasta, rend, manifesto, trilha)
    else:
        # Amostra offline (`DRAMAMUSE_T2_SO_PROPS=1`): sem MP4 nao ha capa nem
        # direitos a vincular; o manifesto sai pelo mesmo `_gravar_render`,
        # so sem o arquivo.
        _gravar_render(pasta, rend, manifesto, trilha, vincular_arquivo=False)
    return {"pasta": pasta,
            "mp4": os.path.join(pasta, "short.mp4") if rend.get("mp4") else None,
            "srt": None, "post": post, "dur": dur,
            "cenas": len(roteiro.get("cenas") or []), "trilha": trilha}


def _tem_midia_paga_t2(staging: str) -> bool:
    """Marca de mídia paga do piloto T2 (TTS real ou imagens no cache real)."""
    t2 = os.path.join(staging, "t2")
    if os.path.isfile(os.path.join(t2, "audio", "tempos.json")):
        return True
    cache = os.path.join(t2, "img", "_cache_real")
    for _, _, arquivos in os.walk(cache):
        if arquivos:
            return True
    return False


def _estado_justifica_manter_staging(
    estado: dict, staging: str, houve_custo: bool,
) -> bool:
    """Staging com etapa paga (T1 ou T2), esgotamento ou custo não pode sumir."""
    tentativas = estado.get("tentativas")
    tentativas = tentativas if isinstance(tentativas, dict) else {}
    return bool(
        estado.get("concluidas")
        or estado.get("imagens_parciais")
        or estado.get("falas_parciais")
        or estado.get("falas_candidatas")
        or estado.get("esgotada")
        or tentativas.get("t2")
        or _tem_midia_paga_t2(staging)
        or houve_custo
    )


def _gerar_episodio(pasta: str, tema: str, voz: str | None = None,
                    bgm: str | None = None, dry_run: bool = False,
                    duracao_max_teste: float | None = None,
                    reaproveitar: bool = False, ct=None,
                    roteiro_avulso: dict | None = None, custo_runware: dict | None = None,
                    teto_usd: float | None = None) -> dict:
    """Abre o contexto de gastos do episodio e roda o miolo do pipeline."""
    from . import gastos

    with gastos.contexto(pasta):
        return _gerar_episodio_corpo(
            pasta, tema, voz=voz, bgm=bgm, dry_run=dry_run,
            duracao_max_teste=duracao_max_teste, reaproveitar=reaproveitar,
            ct=ct, roteiro_avulso=roteiro_avulso, custo_runware=custo_runware,
            teto_usd=teto_usd,
        )


def _gerar_episodio_corpo(pasta: str, tema: str, voz: str | None = None,
                          bgm: str | None = None, dry_run: bool = False,
                          duracao_max_teste: float | None = None,
                          reaproveitar: bool = False, ct=None,
                          roteiro_avulso: dict | None = None,
                          custo_runware: dict | None = None,
                          teto_usd: float | None = None) -> dict:
    """O pipeline de um episodio em `pasta`: o destino, ou o staging do destino."""
    from . import temas

    slug = slugify(tema)
    # Template do episodio: retomada mantem o de template.json; senao fixo,
    # rotacao ou o padrao "dossie". Decidido antes de qualquer etapa paga
    # (TTS/imagens) para falhar cedo quando o id nao tem adaptador.
    template = templates_registro.escolher(
        os.path.dirname(os.path.abspath(pasta)), pasta)
    if template not in TEMPLATES_TRATADOS:
        raise NotImplementedError(
            f"template {template} ainda não tem adaptador no pipeline")
    roteiro_template = roteiros_registro.escolher(
        os.path.dirname(os.path.abspath(pasta)), pasta, template)
    if roteiro_template["template"] != roteiros_registro.PADRAO:
        raise NotImplementedError(
            f"template de roteiro {roteiro_template['template']} ainda nao "
            f"tem gerador no pipeline")
    roteiro_template_info = {
        "template": roteiro_template["template"],
        "versao": roteiro_template["versao"],
        "variantes": roteiro_template["variantes"],
    }
    roteiro_path = os.path.join(pasta, "roteiro.json")
    from . import recuperacao as rec
    if template == "animado":
        from .templates import animado

        animado.exigir_mascote(dry_run=dry_run)
        if teto_usd is None:
            chave_teto = "DRAMAMUSE_T2_TETO_USD"
            try:
                teto_usd = float(os.getenv(chave_teto, "1.00"))
            except ValueError:
                raise rec.Permanente(f"{chave_teto} deve ser um número finito e não negativo") from None
            if not math.isfinite(teto_usd) or teto_usd < 0:
                raise rec.Permanente(f"{chave_teto} deve ser um número finito e não negativo")
        if custo_runware is None:
            custo_runware = {}
        teto_anterior = custo_runware.get("teto_usd")
        custo_runware["teto_usd"] = (
            teto_usd if teto_anterior is None else min(teto_anterior, teto_usd))
    # T2 retomada: usa o mesmo checkpoint do T1 (`recuperacao.py`), com a
    # etapa `t2` contada no teto pelo `_render_animado_com_teto`; o roteiro
    # aprovado em `roteiro.json` e o cache em `<pasta>/t2` evitam repagar.
    retomando = os.path.isfile(roteiro_path) and (
        os.path.isfile(rec.caminho(pasta)) or template == "animado")

    narracao: dict = {}

    def gravar(dados: dict) -> None:
        dados["roteiro_template"] = roteiro_template_info
        gravar_roteiro(pasta, dados)

    correcoes = {"n": 0}
    # Abertura: roteiro novo do en_folclore. O dry-run nao passa por esses portoes.
    avulso = bool(ct.tomadas)
    gate_local = ct.tomadas and not dry_run and roteiro_avulso is None

    def _contexto_jev() -> str:
        return _continuidade_da_pasta(pasta)

    def _pedir_correcao(rotulo: str, problemas: list[str], pedido: str) -> str:
        if correcoes["n"] >= MAX_CORRECOES:
            raise rec.Permanente(
                f"{rotulo} reprovado apos {MAX_CORRECOES} correcoes: "
                f"{'; '.join(problemas)}")
        correcoes["n"] += 1
        print(f"{rotulo} correcao {correcoes['n']}/{MAX_CORRECOES}: "
              f"{'; '.join(problemas)}", flush=True)
        return pedido

    def _problemas_palavras(dados: dict) -> list[str]:
        return [c.motivo for c in ct.checar_roteiro(dados)
                if not c.ok and c.nome == "palavras"]

    def _problemas_humor(dados: dict) -> list[str]:
        try:
            humor_explicito(dados, exigir=bool(ct.tomadas))
        except RuntimeError as exc:
            return [str(exc)]
        return []

    def _problemas_locais(dados: dict) -> list[str]:
        problemas = _problemas_palavras(dados)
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
                    if not retentar:
                        raise rec.Permanente(
                            f"roteiro fora das regras: {'; '.join(locais)}")
                    pedido = ("Fix these checks and reply with the complete JSON only:\n"
                              + "\n".join(f"- {p}" for p in locais))
                    if any(p.startswith("cena ") or "gancho_tela" in p for p in locais):
                        pedido += "\nHOOK RULES (first 5 seconds):\n" + abertura.REGRAS_GANCHO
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
        if not retentar or correcoes["n"] >= MAX_CORRECOES:
            raise RuntimeError(
                f"roteiro reprovado pelo Jev: {temas.nota_julgada(nota):.1f}/10 "
                f"apos {correcoes['n']} correcoes — {motivo}")
        return _pedir_correcao(
            "JEV", [motivo], llm.feedback_qualidade(nota, motivo, ct))

    def antes_de_medir(dados: dict, tentativa: int | None = None) -> str | None:
        if tentativa is not None and tentativa > correcoes["n"]:
            correcoes["n"] = tentativa
        return _julgar_script(dados, True)

    if roteiro_avulso is not None:
        roteiro = _normalizar_roteiro(dict(roteiro_avulso), tema)
        if avulso:
            from .avulsos import marcar
            marcar(roteiro, tema)
        if retomando and os.path.exists(roteiro_path):
            with open(roteiro_path, encoding="utf-8") as f:
                salvo = json.load(f)
            if (_mesma_referencia_modelada(roteiro, salvo)
                    and not _t2_modelado_adulto(template, salvo)):
                # Regra 12: o recibo vincula o roteiro como o app gravou; a forma
                # remontada pela release nova nao pode invalidar a voz ja paga.
                referencia = _referencia_do_roteiro(salvo)
                if referencia is not None:
                    from . import modelado
                    modelado.conferir_literal(referencia, salvo)
                roteiro = salvo
                _exigir_recibo_vigente(pasta, roteiro, dry_run)
            elif (_mudou_modo_ou_referencia(roteiro, salvo)
                    or _t2_modelado_adulto(template, salvo)):
                # Troca de modo (inventado <-> modelado) ou de referencia modelada:
                # julga o roteiro novo do zero sem copiar o recibo antigo; `atualizar_insumos`
                # invalida e apaga a midia dos insumos anteriores preservando o custo gasto.
                try:
                    _julgar_script(roteiro, False)
                except BaseException:
                    gravar(salvo)
                    raise
            else:
                legenda.limpar_metadados(roteiro.get("metadados") or {})
                _normalizar_gancho_tela(roteiro)
                roteiro["jev"] = salvo.get("jev")
                _exigir_recibo_vigente(pasta, roteiro, dry_run)
        else:
            _julgar_script(roteiro, False)
        gravar(roteiro)
        roteiro_novo = False
    elif (reaproveitar or retomando) and os.path.exists(roteiro_path):
        with open(roteiro_path, encoding="utf-8") as f:
            roteiro = json.load(f)
        if _t2_modelado_adulto(template, roteiro):
            # T2 nao reabre um modelado recusado por fala adulta: gera inventado.
            print("NARRADOR_ADULTO — roteiro modelado salvo tem fala adulta em 1a "
                  "pessoa; T2 gera roteiro inventado", flush=True)
            roteiro = llm.gerar_roteiro(tema, dry_run=dry_run, medir=None,
                                        antes_de_medir=antes_de_medir,
                                        template_video=template)
            gravar(roteiro)
            roteiro_novo = True
        else:
            # O normalizador preserva os campos da cena: RAW e efetivo ficam
            # equivalentes e o recibo Jev vale nos dois.
            _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run, somente_cache=True)
            roteiro = _normalizar_roteiro(roteiro, tema)
            _exigir_jev_para_reaproveitar(pasta, roteiro, dry_run=dry_run)
            if roteiro.get("roteiro_template") != roteiro_template_info:
                gravar(roteiro)
            roteiro_novo = False
    else:
        # Sem `medir` aqui — a sintese so roda depois do corte >= 8.
        roteiro = llm.gerar_roteiro(tema, dry_run=dry_run, medir=None,
                                    antes_de_medir=antes_de_medir,
                                    template_video=template)
        gravar(roteiro)
        roteiro_novo = True
    if eh_modelado(roteiro):
        ct = para_roteiro(roteiro)
    if roteiro_novo and not dry_run:
        _exigir_duracao_estimada(roteiro, ct, "roteiro")
    estilos = [c.get("estilo_voz") for c in roteiro["cenas"]] if ct.tomadas else None
    virada = cena_virada_efetiva(roteiro)

    humor = ""
    trilha = bgm

    def _escolher_trilha(dados: dict) -> None:
        """Escolhe a trilha e valida o credito antes de TTS/imagem: evidencia
        incompleta recusa sem gastar (o escrever_post repete a checagem final).
        Na retomada, reutiliza e valida (existencia + sha256) a trilha gravada
        no sidecar para nao trocar a faixa se a biblioteca mudou.
        A manutencao da biblioteca acontece fora da geracao."""
        nonlocal humor, trilha
        humor = humor_explicito(
            dados, exigir=(bool(ct.tomadas) and not dry_run
                           and not eh_modelado(dados)))
        gravada = rec.trilha_registrada(pasta)
        if gravada is not None:
            trilha = _trilha_da_retomada(gravada, bgm)
        else:
            trilha = bgm or musica.escolher("musica", slug, humor=humor)
        if trilha is None:
            if not dry_run:
                raise rec.Permanente(
                    f"sem trilha com credito para o humor {humor}; recusando antes de "
                    "TTS/imagem: musica/ sem faixa (confira musica.escolher)")
            print("Aviso: pasta musica/ vazia — episodio sem trilha de fundo.")
        else:
            try:
                musica.credito_para_uso(trilha)
            except (RuntimeError, OSError) as exc:
                raise rec.Permanente(str(exc)) from exc
            print(f"Trilha[{humor}]: {os.path.basename(trilha)}")

    _escolher_trilha(roteiro)

    # Desvio do T2: o piloto assume do roteiro aprovado em diante. O estado do
    # episódio é registrado como no T1 (sidecar + trilha + insumos) ANTES da
    # chamada paga, para que uma falha do piloto preserve `roteiro.json`,
    # `template.json` e a pasta `t2/` e a próxima rodada retome sem repagar.
    # A trilha já escolhida e validada acima vai junto (credito no manifesto/post).
    if template == "animado":
        falas_t2, insumos_t2 = _insumos_roteiro(roteiro, estilos, ct=ct, voz=voz,
                                                dry_run=dry_run)
        rec.atualizar_insumos(pasta, falas_t2, insumos_t2)
        if trilha is not None and rec.trilha_registrada(pasta) is None:
            rec.registrar_trilha(pasta, trilha)
        return _render_animado_com_teto(pasta, roteiro, trilha=trilha, humor=humor,
                                        ct=ct, dry_run=dry_run,
                                        custo_runware=custo_runware)

    falas, insumos = _insumos_roteiro(roteiro, estilos, ct=ct, voz=voz, dry_run=dry_run)
    hash_imagens_anterior = rec.carregar(pasta).get("hash_insumos", {}).get("imagens")
    rec.atualizar_insumos(pasta, falas, insumos)
    if trilha is not None and rec.trilha_registrada(pasta) is None:
        rec.registrar_trilha(pasta, trilha)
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

    from . import remotion_m4
    remotion_ativo = bool(ct.tomadas) and not dry_run and remotion_m4.renderer_ativo() == "remotion_m4"
    total_imagens_tomadas = (
        sum(len(c.get("imagens") or []) for c in roteiro["cenas"])
        if ct.tomadas else 0
    )

    if ct.tomadas:
        estado = rec.carregar(pasta)
        if "imagens" in estado["concluidas"]:
            quantidade = min(1, total_imagens_tomadas) if remotion_ativo else total_imagens_tomadas
            if not imagens_compativeis or any(
                    (not imagem_valida(os.path.join(pasta, f"imagem-{i:02d}.png"))
                     or rec.origem_imagem(pasta, f"imagem-{i:02d}.png") is None)
                    for i in range(1, quantidade + 1)):
                estado["concluidas"].remove("imagens")
                estado["saidas"].pop("imagens", None)
                rec.invalidar_dependentes(pasta, "imagens", estado)
                rec.salvar(pasta, estado)

    def _gerar_lote_imagens(limite: int | None = None):
        feitos: list[str] = []
        orig: list[str | None] = []
        pedidos: list[tuple[int, str, str, dict[str, object]]] = []
        if ct.tomadas:
            from . import capa as capa_mod
            from . import modelado as modelado_mod
            for cena in roteiro["cenas"]:
                for img in cena["imagens"]:
                    if limite is not None and len(feitos) >= limite:
                        break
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
                    kwargs: dict[str, object] = (
                        _opcoes_imagem_avulsa(img, len(feitos) + 1)
                        if avulso else {})
                    negativo = img.get("negativo")
                    if negativo:
                        # Roteiro sem o campo mantem o payload identico (retomada
                        # de imagens ja pagas nao deve mudar por causa da novidade).
                        kwargs["negativo"] = str(negativo)
                    pedidos.append((len(feitos), prompt, dest, kwargs))
                    orig.append(None)
                    feitos.append(dest)
                if limite is not None and len(feitos) >= limite:
                    break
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
                chamada: dict = dict(kwargs)
                if custo_runware is not None:
                    chamada["custo"] = custo_runware
                origem_gerada = minimax.gerar_imagem(
                    prompt, dest, dry_run=dry_run, **chamada)
                orig[i] = origem_gerada
                rec.registrar_imagem(pasta, os.path.basename(dest), origem_gerada, custo=custo_runware)
                imagens_desta_execucao.add(os.path.basename(dest))
        else:
            erro = None
            def _rodar_img(p: str, d: str, ch: dict) -> str:
                return minimax.gerar_imagem(p, d, dry_run=dry_run, **ch)
            with ThreadPoolExecutor(max_workers=4) as executor:
                futuros = {}
                for i, prompt, dest, kwargs in pendentes:
                    chamada = dict(kwargs)
                    if custo_runware is not None:
                        chamada["custo"] = custo_runware
                    futuros[executor.submit(
                        copy_context().run, _rodar_img,
                        prompt, dest, chamada)] = (i, dest)
                for futuro in as_completed(futuros):
                    i, dest = futuros[futuro]
                    try:
                        origem_gerada = futuro.result()
                        orig[i] = origem_gerada
                        # Ramo sem Runware (dry_run ou sem RUNWARE_API_KEY): não há cobrança
                        # nem leitura concorrente de `custo_runware` com workers em andamento.
                        rec.registrar_imagem(pasta, os.path.basename(dest), origem_gerada, custo=None)
                        imagens_desta_execucao.add(os.path.basename(dest))
                    except Exception as falha:
                        if erro is None:
                            erro = falha
            if erro is not None:
                raise erro
        return {"imagens": [os.path.basename(p) for p in feitos], "origens": orig}

    def _imagens():
        # No modo remotion_m4, gera inicialmente so imagem-01.png (capa do frame 0);
        # imagem-02..NN ficam sob demanda no fallback _ffmpeg().
        return _gerar_lote_imagens(limite=1 if remotion_ativo else None)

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

    post = escrever_post(pasta, roteiro.get("metadados", {}), dur, trilha=trilha, ct=ct,
                         jev=roteiro.get("jev"))
    cred = musica.credito(trilha)
    manifesto = {"perfil": ct.nome, "template": template, "imagens": origens, "humor": humor,
                 "trilha": os.path.basename(trilha) if trilha else None,
                 "credito": cred if cred else None,
                 "roteiro_template": roteiro.get("roteiro_template"),
                 "ritmo": f"{narracao['ritmo']:+d}%",
                 "duracao_narracao_s": round(sum(durs), 2),
                 "pausas_cortadas_s": round(
                     float(narracao.get("pausas_cortadas_s") or 0.0), 2),
                 "provedor_tts": narracao.get("provedor_tts"),
                 "requests_provedores": custo.contagens(),
                 "chamadas_pagas": {"tts_gemini": custo.contagens().get("tts_gemini", 0)}}
    if custo_runware is not None:
        manifesto["custo_runware"] = custo_runware
    if durs:
        manifesto["duracoes_cenas"] = [round(d, 3) for d in durs]

    def _render():
        # A capa e o still do frame 0: gera antes do render (so Pillow) e entrega
        # as imagens; ela entra na MESMA passada final do `ass`, sem re-encodar
        # o short.mp4 inteiro depois. Do frame 1 em diante a cena fica limpa.
        from . import remotion_m4

        capa_jpg = _capa_do_frame0(pasta, roteiro)
        destino = os.path.join(pasta, "short.mp4")

        def _ffmpeg() -> dict:
            nonlocal imagens, origens
            if ct.tomadas:
                assert ct.tomadas is not None
                if remotion_ativo and len(imagens) < total_imagens_tomadas:
                    try:
                        lote = _gerar_lote_imagens(limite=None)
                    finally:
                        if custo_runware is not None:
                            estado = rec.carregar(pasta)
                            estado["custo_runware"] = custo_runware
                            rec.salvar(pasta, estado)
                    imagens = [os.path.join(pasta, n) for n in lote["imagens"]]
                    origens = lote.get("origens") or []
                    manifesto["imagens"] = origens
                    manifesto["requests_provedores"] = custo.contagens()
                    estado = rec.carregar(pasta)
                    estado["saidas"]["imagens"] = lote
                    rec.salvar(pasta, estado)
                modelado = eh_modelado(roteiro)
                por_cena = ([len(c.get("imagens") or []) for c in roteiro["cenas"]]
                            if modelado else None)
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
                mp = render.montar_tomadas(pasta, toms, audio, ass, destino, bgm=trilha,
                                           cena_virada=virada, capa=capa_jpg)
            else:
                toms = None
                mp = render.montar(imagens, audio, ass, destino, durs=durs, bgm=trilha,
                                   cena_virada=virada, capa=capa_jpg)
            return {"mp4": os.path.basename(mp), "tomadas": toms, "renderer": "ffmpeg"}

        def _remotion() -> dict:
            return remotion_m4.montar_remotion_m4(
                pasta, roteiro, imagens, audio, srt, destino,
                bgm=trilha, capa=capa_jpg, duracao_s=sum(durs), dry_run=dry_run,
                custo_runware=custo_runware,
            )

        rend = escolher_render_short(
            dry_run=dry_run, tentar_remotion=_remotion, tentar_ffmpeg=_ffmpeg,
        )
        if rend["renderer"] == "remotion_m4":
            _gravar_render(pasta, rend, manifesto, trilha)
            escolhido = _fallback_por_reprovacao(pasta, rend, _ffmpeg)
            if escolhido is rend:
                return rend
            rend = escolhido
        _gravar_render(pasta, rend, manifesto, trilha)
        return rend

    rend = rec.executar(pasta, "render", _render) or {}
    mp4 = os.path.join(pasta, rend.get("mp4") or "short.mp4")
    return {"pasta": pasta, "mp4": mp4, "srt": srt, "post": post,
            "dur": dur, "cenas": len(imagens), "trilha": trilha}


def rodar_lote(temas_txt: str, out_dir: str, voz: str | None = None,
               bgm: str | None = None, dry_run: bool = False,
               limite: int | None = None, reaproveitar: bool = False,
               teto_usd: float | None = None) -> list[dict]:
    from . import temas

    temas.jev_offline(dry_run)
    from .utils import ler_temas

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
                                   teto_usd=teto_usd)
            resultados.append(resultado)
            print(f"OK  {tema}")
        except Exception as e:  # continua o lote, mas registra
            erros.append(f"{tema}: {e}")
            print(f"FALHA  {tema}: {e}")
    if erros:
        raise SystemExit("Falhas:\n" + "\n".join(erros))
    return resultados
