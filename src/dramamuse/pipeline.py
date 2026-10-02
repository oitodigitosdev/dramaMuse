"""Orquestra um tema: roteiro julgado pelo Jev (so segue com nota >= 8, no maximo
3 tentativas) + voz por cena (ate caber no contrato do perfil) ->
imagens -> legendas -> mp4 + post.md.

Perfil PT: uma imagem por cena (`cena-NN.png`) e voz edge com ajuste de ritmo.
Perfil en_folclore: duas imagens por cena (`imagem-NN.png`), tomadas planejadas no
render, voz Gemini com fallback edge (M5, no maximo 1 reescrita por duracao) e
`tomadas`/`duracoes_cenas` no manifesto (o que o `--verificar` confere). O EN so
gera o proximo episodio da temporada (continuidade do segundo cerebro)."""
from __future__ import annotations

import glob
import json
import os

from . import llm, minimax, musica, render, subs, tts
from .contrato import CONTRATO, perfil_ativo
from .utils import slugify


def escrever_post(pasta: str, meta: dict, dur: float, trilha: str | None = None,
                  ct=None, jev: dict | None = None) -> str:
    ct = ct or perfil_ativo()
    dest = os.path.join(pasta, "post.md")
    tags = " ".join(meta.get("hashtags", []))
    cred = musica.credito(trilha)
    linha_cred = f"\n\n🎵 {cred.splitlines()[0]}" if cred else ""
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
                   aprovado: bool) -> None:
    """Deixa nota e motivo no log da rodada, no roteiro.json e no post.md."""
    roteiro["jev"] = {
        "nota": None if nota is None else round(float(nota), 2),
        "motivo": motivo,
        "tentativa": tentativa,
        "corte": 8,
        "aprovado": aprovado,
    }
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
    """Tolera roteiros legados: cena com `legenda`/`texto` vira `fala`;
    metadados ausentes ganham padroes (post.md nunca quebra). O resultado
    precisa caber no CONTRATO, como o roteiro recem-gerado."""
    cenas = []
    for c in roteiro.get("cenas", []):
        baixo = {str(k).lower(): v for k, v in c.items()}
        fala = baixo.get("fala") or baixo.get("legenda") or baixo.get("texto") or ""
        prompt = (baixo.get("prompt_imagem") or baixo.get("prompt")
                  or baixo.get("imagem") or "")
        if str(fala).strip():
            cenas.append({"fala": str(fala).strip(),
                          "prompt_imagem": str(prompt).strip()})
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
    erros = CONTRATO.erros_roteiro(roteiro)
    if erros:
        raise ValueError(f"roteiro fora do contrato: {'; '.join(erros)}")
    return roteiro


def ler_manifesto(pasta: str) -> dict:
    caminho = os.path.join(pasta, "manifesto.json")
    if not os.path.exists(caminho):
        return {}
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def narrar(falas: list[str], pasta: str, voz: str | None = None,
           dry_run: bool = False, ct=None, estilos: list[str] | None = None) -> dict:
    """Narra no ritmo base e, fora da duracao do contrato (so quando o perfil permite
    ajuste de ritmo), de novo no rate calculado da medicao. Legendas e karaoke usam
    as marcas da sintese final. `estilos` = `estilo_voz` por cena (Gemini, M5)."""
    ct = ct or perfil_ativo()
    voz = voz or tts.voz_padrao(ct)
    for padrao in ("fala-*.mp3", "fala-*.wav"):
        for velho in glob.glob(os.path.join(pasta, padrao)):
            os.remove(velho)
    ritmo = tts.RITMO_PCT
    audio, marcas, sentencas, durs, *resto = tts.sintetizar_cenas(
        falas, pasta, voz, dry_run, ritmo, estilos)
    info = resto[0] if resto else {}
    base = sum(durs)
    lo, hi = ct.duracao_s
    if not dry_run and ct.ajuste_ritmo_max_pct > 0 and not lo <= base <= hi:
        ritmo = tts.ritmo_para(base, ct)
        audio, marcas, sentencas, durs, *resto = tts.sintetizar_cenas(
            falas, pasta, voz, dry_run, ritmo, estilos)
        info = resto[0] if resto else info
    return {"audio": audio, "marcas": marcas, "sentencas": sentencas, "durs": durs,
            "ritmo": ritmo, "duracao_base": base,
            "provedor_tts": info.get("provedor_tts"),
            "sinteses_tts": info.get("sinteses_tts", 0)}


def rodar_tema(tema: str, out_dir: str, voz: str | None = None,
               bgm: str | None = None, dry_run: bool = False,
               duracao_max_teste: float | None = None,
               reaproveitar: bool = False, prep=None) -> dict:
    ct = perfil_ativo()
    if reaproveitar and ct.tomadas:
        raise RuntimeError("--reaproveitar ainda nao existe para o perfil en_folclore")
    continuidade = None
    if ct.tomadas:
        if prep is None:
            from .temporada import preparar_geracao
            prep = preparar_geracao()
        from .temporada import pode_gerar
        pode_gerar(prep.episodio)
        tema = prep.tema
        continuidade = prep.contexto
    slug = slugify(tema)
    pasta = os.path.join(out_dir, slug)
    os.makedirs(pasta, exist_ok=True)
    roteiro_path = os.path.join(pasta, "roteiro.json")

    narracao: dict = {}

    def medir(roteiro: dict) -> str | None:
        narracao.update(narrar([c["fala"] for c in roteiro["cenas"]], pasta, voz, dry_run, ct))
        lo, hi = ct.duracao_s
        if lo <= sum(narracao["durs"]) <= hi:
            return None
        return llm.feedback_duracao(len(roteiro["narracao"].split()),
                                    narracao["duracao_base"], ct)

    def gravar() -> None:
        with open(roteiro_path, "w", encoding="utf-8") as f:
            json.dump(roteiro, f, ensure_ascii=False, indent=2)

    from . import temas

    estado_jev = {"n": 0}

    def _julgar_script(dados: dict, retentar: bool) -> str | None:
        """Gate do roteiro pronto. Retentar no maximo 3; reescrita de duracao julga 1 vez."""
        tentativa = estado_jev["n"] + 1
        if retentar:
            estado_jev["n"] = tentativa
        try:
            nota, motivo = temas.julgar_roteiro(dados.get("narracao") or "")
        except RuntimeError as e:
            _registrar_jev(pasta, dados, None, str(e), tentativa, False)
            raise
        aprovado = nota >= temas.CORTE_QUALIDADE_ROTEIRO
        _registrar_jev(pasta, dados, nota, motivo, tentativa, aprovado)
        if aprovado:
            return None
        if not retentar or tentativa >= 3:
            raise RuntimeError(
                f"roteiro reprovado pelo Jev: {nota:.1f}/10 apos {tentativa} tentativas — {motivo}")
        return llm.feedback_qualidade(nota, motivo, ct)

    def antes_de_medir(dados: dict) -> str | None:
        return _julgar_script(dados, True)

    def antes_da_reescrita(dados: dict) -> str | None:
        return _julgar_script(dados, False)

    if reaproveitar and os.path.exists(roteiro_path):
        with open(roteiro_path, encoding="utf-8") as f:
            roteiro = _normalizar_roteiro(json.load(f), tema)
    else:
        if ct.tomadas:
            # M5: o roteiro EN nao sintetiza durante as tentativas do LLM (sintese
            # paga); a duracao fecha depois, com no maximo 1 reescrita e 2 sinteses.
            # A continuidade da temporada entra no pedido (PR 13).
            # O Jev julga o roteiro antes dessa sintese (e de novo a reescrita, 1 vez).
            roteiro = llm.gerar_roteiro(tema, dry_run=dry_run, medir=None,
                                        continuidade=continuidade,
                                        antes_de_medir=antes_de_medir)
        else:
            roteiro = llm.gerar_roteiro(tema, dry_run=dry_run, medir=medir,
                                        antes_de_medir=antes_de_medir)
        gravar()
    estilos = [c.get("estilo_voz") for c in roteiro["cenas"]] if ct.tomadas else None
    if not narracao:  # fora do medir do PT (dry-run, --reaproveitar e EN) narra aqui
        narracao = narrar([c["fala"] for c in roteiro["cenas"]], pasta, voz, dry_run, ct,
                          estilos=estilos)
    sinteses_tts = narracao.get("sinteses_tts", 0)
    if ct.tomadas and not dry_run:
        # M5: sem loop de ritmo; fora de 61-95s -> 1 reescrita + 1 nova sintese -> rejeita
        lo, hi = ct.duracao_s
        if not lo <= sum(narracao["durs"]) <= hi:
            pedido = llm.feedback_duracao(len(roteiro["narracao"].split()),
                                          sum(narracao["durs"]), ct)
            roteiro = llm.gerar_roteiro(
                tema, dry_run=False, medir=None,
                revisao=(json.dumps(roteiro, ensure_ascii=False), pedido),
                continuidade=continuidade,
                antes_de_medir=antes_da_reescrita)
            gravar()
            estilos = [c.get("estilo_voz") for c in roteiro["cenas"]]
            narracao = narrar([c["fala"] for c in roteiro["cenas"]], pasta, voz, dry_run, ct,
                              estilos=estilos)
            sinteses_tts += narracao.get("sinteses_tts", 0)
            if not lo <= sum(narracao["durs"]) <= hi:
                raise RuntimeError(f"episodio rejeitado: narracao de "
                                   f"{sum(narracao['durs']):.1f}s fora de {lo:g}-{hi:g}s "
                                   "depois da reescrita")

    origens_antigas = ler_manifesto(pasta).get("imagens", []) if reaproveitar else []
    imagens, origens = [], []
    if ct.tomadas:
        for cena in roteiro["cenas"]:
            for img in cena["imagens"]:
                dest = os.path.join(pasta, f"imagem-{len(imagens) + 1:02d}.png")
                origens.append(minimax.gerar_imagem(img["descricao"], dest, dry_run=dry_run))
                imagens.append(dest)
    else:
        for i, cena in enumerate(roteiro["cenas"], 1):
            dest = os.path.join(pasta, f"cena-{i:02d}.png")
            if reaproveitar and os.path.exists(dest):
                origens.append(origens_antigas[i - 1] if i <= len(origens_antigas) else None)
            else:
                origens.append(minimax.gerar_imagem(cena["prompt_imagem"], dest, dry_run=dry_run))
            imagens.append(dest)

    audio, marcas, sentencas, durs = (narracao[k] for k in ("audio", "marcas", "sentencas", "durs"))
    dur = sum(durs)
    if duracao_max_teste:
        dur = min(dur, duracao_max_teste)

    frases = subs.eventos_de_frases(sentencas) if sentencas else subs.agrupar_frases(marcas)
    srt = subs.escrever_srt(frases, os.path.join(pasta, "legendas.srt"))
    ass = subs.escrever_ass(frases, os.path.join(pasta, "legendas.ass"))

    humor = musica.classificar_humor(roteiro.get("narracao") or tema)
    if not dry_run:
        musica.garantir("musica", humor)
    trilha = bgm or musica.escolher("musica", slug, humor=humor)
    if trilha is None:
        print("Aviso: pasta musica/ vazia — episodio sem trilha de fundo.")
    else:
        print(f"Trilha[{humor}]: {os.path.basename(trilha)}")
    tomadas = None
    if ct.tomadas:
        tomadas = render.planejar_tomadas(durs, imagens)
        print(f"Tomadas: {len(tomadas)} em {len(imagens)} imagens")
        mp4 = render.montar_tomadas(pasta, tomadas, audio, ass,
                                    os.path.join(pasta, "short.mp4"), bgm=trilha)
    else:
        mp4 = render.montar(imagens, audio, ass, os.path.join(pasta, "short.mp4"),
                            durs=durs, bgm=trilha)
    post = escrever_post(pasta, roteiro.get("metadados", {}), dur, trilha=trilha, ct=ct,
                         jev=roteiro.get("jev"))
    cred = musica.credito(trilha)
    manifesto = {"perfil": ct.nome, "imagens": origens, "humor": humor,
                 "trilha": os.path.basename(trilha) if trilha else None,
                 "credito": cred.splitlines()[0] if cred else None,
                 "ritmo": f"{narracao['ritmo']:+d}%",
                 "duracao_narracao_s": round(sum(durs), 2),
                 "provedor_tts": narracao.get("provedor_tts"),
                 "chamadas_pagas": {"tts_gemini": sinteses_tts}}
    if tomadas is not None:
        manifesto["tomadas"] = tomadas
        manifesto["duracoes_cenas"] = [round(d, 3) for d in durs]
    with open(os.path.join(pasta, "manifesto.json"), "w", encoding="utf-8") as f:
        json.dump(manifesto, f, ensure_ascii=False, indent=2)
    if prep is not None:
        with open(os.path.join(pasta, "temporada.json"), "w", encoding="utf-8") as f:
            json.dump(prep.recibo(), f, ensure_ascii=False, indent=2)
    return {"pasta": pasta, "mp4": mp4, "srt": srt, "post": post,
            "dur": dur, "cenas": len(imagens), "trilha": trilha}


def rodar_lote(temas_txt: str, out_dir: str, voz: str | None = None,
               bgm: str | None = None, dry_run: bool = False,
               limite: int | None = None, reaproveitar: bool = False) -> list[dict]:
    from .utils import ler_temas

    prep = None
    if perfil_ativo().tomadas:
        # EN: um episodio so, o proximo da temporada. A fila de temas nao escolhe.
        from .temporada import preparar_geracao
        prep = preparar_geracao()
        temas = [prep.tema]
    else:
        temas = ler_temas(temas_txt)[:limite]
    resultados = []
    erros: list[str] = []
    for tema in temas:
        try:
            resultados.append(rodar_tema(tema, out_dir, voz=voz, bgm=bgm,
                                         dry_run=dry_run, reaproveitar=reaproveitar,
                                         prep=prep))
            print(f"OK  {tema}")
        except Exception as e:  # continua o lote, mas registra
            erros.append(f"{tema}: {e}")
            print(f"FALHA  {tema}: {e}")
    if erros:
        raise SystemExit("Falhas:\n" + "\n".join(erros))
    return resultados
