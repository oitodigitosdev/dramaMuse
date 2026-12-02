"""Trilha de fundo: pasta local `musica/` com casamento por humor do roteiro.

Notas honestas:
- O Pixabay nao expoe API publica de musica; o fluxo e baixar faixas gratis em
  pixabay.com/music (Content License) ou CC-BY para `musica/` — no CC-BY, o
  sidecar `<faixa>.credito.txt` alimenta o credito do post.md.
- Cada faixa pode ter sidecar `<faixa>.humor.txt` com um dos HUMORES; sem
  sidecar ela e neutra e serve para qualquer episodio. O humor do roteiro e
  aproveitado do JSON quando reconhecido, com fallback Jev; a faixa vem da rotacao
  deterministica por slug dentro do pool do humor.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
import time
from urllib.parse import quote

import requests

from .utils import executar_http, iterar_http, verificar_http, validar_audio

EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
PREFERIDAS = ("dark", "horror", "terror", "ambient", "suspense", "sombria", "misterio", "ghost", "night", "bump", "crypt", "haunt", "eerie", "noite", "fear", "dread")
HUMORES = ("relato_sobrenatural", "caso_estranho", "terror_psicologico", "noturno_neutro")
NEUTROS = (None, "noturno_neutro")


def humor_da_faixa(faixa: str) -> str | None:
    """Le o sidecar <faixa>.humor.txt; None quando neutro ou rotulo desconhecido."""
    lado = os.path.splitext(faixa)[0] + ".humor.txt"
    if not os.path.exists(lado):
        return None
    with open(lado, encoding="utf-8") as f:
        rotulo = f.readline().strip()
    return rotulo if rotulo in HUMORES else None


CRITERIOS_HUMOR = {
    "relato_sobrenatural": "haunting, the dead returning, haunted house — cold spectral atmosphere",
    "caso_estranho": "mystery or unexplained anomaly — intrigue and distrust",
    "terror_psicologico": "obsession, being followed, paranoia — rising suffocating tension",
    "noturno_neutro": "mix of the three or outside the patterns above",
}


def _rotulo_jev(texto: str, instrucao: str, dry_run: bool = False) -> str:
    from .temas import consultar_jev, jev_offline

    if not texto.strip() or jev_offline(dry_run) or not os.getenv("TYPESAFE_API_KEY"):
        return "noturno_neutro"

    resp = consultar_jev(
        {"content": texto},
        {"humor": {"type": "choice", "instructions": instrucao,
                   "criteria": CRITERIOS_HUMOR}},
    )
    rotulo = (resp.get("humor") or {}).get("choice")
    return rotulo if rotulo in HUMORES else "noturno_neutro"


def classificar_humor(texto: str, *, dry_run: bool = False,
                      humor_roteiro: str | None = None) -> str:
    """Reusa o humor do roteiro; consulta Jev quando o rotulo nao e reconhecido."""
    if humor_roteiro and humor_roteiro.strip():
        rotulo = humor_roteiro.strip().lower()
        if rotulo in HUMORES:
            return rotulo
        mapeado = _mapear_palavras(rotulo)
        if mapeado != "noturno_neutro" or any(c in rotulo for c in CHAVES_HUMOR["noturno_neutro"]):
            return mapeado
    return _rotulo_jev(
        texto,
        ("Which musical mood fits this horror script as a discreet "
         "background track under the narration?"),
        dry_run=dry_run,
    )


def classificar_faixa(texto: str, dry_run: bool = False) -> str:
    """Mood the track conveys (written once into the .humor.txt sidecar)."""
    return _rotulo_jev(
        texto,
        "What atmosphere does this instrumental track convey?",
        dry_run=dry_run,
    )


def escolher(pasta: str = "musica", slug: str = "", humor: str | None = None) -> str | None:
    if not os.path.isdir(pasta):
        return None
    faixas = sorted(f for f in os.listdir(pasta) if f.lower().endswith(EXTS))
    if not faixas:
        return None
    if humor:
        def _h(nome: str) -> str | None:
            return humor_da_faixa(os.path.join(pasta, nome))

        casam = [f for f in faixas if _h(f) == humor]
        neutras = [f for f in faixas if _h(f) in NEUTROS]
        pool = casam or neutras or faixas
    else:
        temas = [f for f in faixas if any(p in f.lower() for p in PREFERIDAS)]
        pool = temas or faixas
    i = int(hashlib.md5(slug.encode()).hexdigest(), 16) % len(pool)
    return os.path.join(pasta, pool[i])


def credito(faixa: str | None) -> str | None:
    """Le o sidecar <faixa>.credito.txt, se existir (ex: exigencia CC-BY)."""
    if not faixa:
        return None
    lado = os.path.splitext(faixa)[0] + ".credito.txt"
    if os.path.exists(lado):
        with open(lado, encoding="utf-8") as f:
            return f.read().strip()
    return None


def credito_para_uso(faixa: str | None) -> str | None:
    """Credito do sidecar validado para uso na geracao, antes de TTS/imagem.

    A regra e a mesma do `artifacts.validar_credito_texto` (autor, fonte e licenca);
    aqui ela roda cedo para a recusa da trilha nao chegar depois do gasto. Trilha
    escolhida sem sidecar e sem evidencia valida levanta: nunca gasta antes disso."""
    if not faixa:
        return None
    nome = os.path.basename(faixa)
    if not os.path.isfile(faixa) or not os.access(faixa, os.R_OK):
        raise RuntimeError(f"trilha {nome}: arquivo ausente ou ilegivel")
    texto = credito(faixa)
    if texto is None:
        raise RuntimeError(f"trilha {nome}: sem credito.txt (evidencia obrigatoria)")
    from .artifacts import validar_credito_texto
    try:
        return validar_credito_texto(texto)
    except RuntimeError as exc:
        raise RuntimeError(f"trilha {nome}: credito incompleto ({exc})") from exc


# --- biblioteca automatica (incompetech: catalogo para agentes + MP3 direto, CC-BY) ---

CATALOGO_URL = "https://incompetech.com/music/royalty-free/pieces.json"
MP3_URL = "https://incompetech.com/music/royalty-free/mp3-royaltyfree/"
CRED_PADRAO = ("Kevin MacLeod (incompetech.com)\n"
               "Licensed under Creative Commons: By Attribution 4.0 License")
MINIMO_POR_HUMOR = 2
DIAS_CACHE_CATALOGO = 7

ESCURAS = ("dark", "eerie", "horror", "ghost", "haunt", "ominous", "unnerv", "dread",
           "mister", "myster", "sinister", "somber", "suspense", "tense", "night",
           "creep", "macabr", "doom", "forebod", "paranoi", "oppress")
CHAVES_HUMOR = {
    "relato_sobrenatural": ("ghost", "haunt", "horror", "spectr", "supernatur",
                            "creep", "macabr", "doom", "eerie", "hell"),
    "caso_estranho": ("myster", "strange", "intrigue", "curious", "odd", "dream",
                      "surreal", "wonder", "eerie", "quirk"),
    "terror_psicologico": ("unnerv", "tense", "suspense", "ominous", "forebod",
                           "dread", "oppress", "anxious", "paranoi", "dark"),
    "noturno_neutro": ("night", "ambient", "somber", "melanch", "calm", "slow"),
}


def _catalogo(pasta: str) -> list[dict]:
    """pieces.json do incompetech (~1.4k faixas com feel/genre/description), cache de 7 dias."""
    cache = os.path.join(pasta, ".catalogo.json")
    if os.path.exists(cache) and \
            time.time() - os.path.getmtime(cache) < DIAS_CACHE_CATALOGO * 86400:
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    r = executar_http(requests.get, CATALOGO_URL, timeout=60, _servico="musica")
    verificar_http(r)
    dados = r.json()
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(dados, f)
    return dados


def _texto_da_peca(peca: dict) -> str:
    return " ".join(str(peca.get(k, "")) for k in ("title", "feel", "description", "instruments"))


def _mapear_palavras(texto: str) -> str:
    baixo = texto.lower()
    notas = {h: sum(1 for c in chaves if c in baixo) for h, chaves in CHAVES_HUMOR.items()}
    melhor = max(notas, key=lambda h: notas[h])
    return melhor if notas[melhor] else "noturno_neutro"


def _arquivo_de(peca: dict) -> str:
    from .utils import slugify

    return slugify(str(peca.get("title") or peca["filename"])) + ".mp3"


def _baixar_faixa(peca: dict, pasta: str) -> str | None:
    """Baixa o MP3 (uma unica vez) e grava os sidecars de credito e humor."""
    destino = os.path.join(pasta, _arquivo_de(peca))
    if os.path.exists(destino):
        return None
    r = executar_http(requests.get, MP3_URL + quote(str(peca["filename"])), stream=True, timeout=300, _servico="musica")
    verificar_http(r)
    temporario = None
    pendentes = []
    try:
        with tempfile.NamedTemporaryFile(dir=pasta, suffix=".mp3.part", delete=False) as f:
            temporario = f.name
            for bloco in iterar_http(r):
                f.write(bloco)
            f.flush()
            os.fsync(f.fileno())
        validar_audio(temporario, "mp3")
        titulo = str(peca.get("title", "")).strip()
        texto = _texto_da_peca(peca)
        rotulo = classificar_faixa(texto) if os.getenv("TYPESAFE_API_KEY") else "noturno_neutro"
        if rotulo == "noturno_neutro":
            rotulo = _mapear_palavras(texto)
        for sufixo, conteudo in ((".credito.txt", f"{titulo} — {CRED_PADRAO}\n"),
                                 (".humor.txt", rotulo + "\n")):
            final = os.path.splitext(destino)[0] + sufixo
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=pasta,
                                             suffix=".part", delete=False) as f:
                pendentes.append((f.name, final))
                f.write(conteudo)
                f.flush()
                os.fsync(f.fileno())
        anteriores = {final: Path(final).read_bytes() if os.path.exists(final) else None
                      for _, final in pendentes}
        promovidos = []
        try:
            for parcial, final in pendentes:
                os.replace(parcial, final)
                promovidos.append(final)
            os.replace(temporario, destino)
        except BaseException:
            for final in promovidos:
                anterior = anteriores[final]
                if anterior is None:
                    os.unlink(final)
                else:
                    with tempfile.NamedTemporaryFile(dir=pasta, delete=False) as f:
                        rollback = f.name
                        f.write(anterior)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(rollback, final)
            raise
    finally:
        for parcial in ([temporario] if temporario else []) + [p for p, _ in pendentes]:
            if os.path.exists(parcial):
                os.unlink(parcial)
    print(f"Baixada [{rotulo}]: {os.path.basename(destino)}")
    return destino


def garantir(pasta: str = "musica", humor: str = "noturno_neutro",
             minimo: int = MINIMO_POR_HUMOR) -> int:
    """Completa o estoque do humor baixando do incompetech; o que ja esta na
    biblioteca fica para reutilizacao (dedupe por arquivo, nunca re-baixa)."""
    os.makedirs(pasta, exist_ok=True)
    existentes = {f for f in os.listdir(pasta) if f.lower().endswith(EXTS)}
    tem = [f for f in existentes if humor_da_faixa(os.path.join(pasta, f)) == humor]
    faltam = minimo - len(tem)
    if faltam <= 0:
        return 0
    candidatos = [p for p in _catalogo(pasta)
                  if (humor == "noturno_neutro"
                      or _mapear_palavras(_texto_da_peca(p)) != "noturno_neutro")
                  and any(c in _texto_da_peca(p).lower() for c in ESCURAS)
                  and _arquivo_de(p) not in existentes]
    candidatos.sort(key=lambda p: (_mapear_palavras(_texto_da_peca(p)) != humor,
                                   -sum(1 for c in CHAVES_HUMOR[humor]
                                        if c in _texto_da_peca(p).lower()),
                                   str(p.get("title", ""))))

    def _estoque() -> int:
        return sum(1 for f in os.listdir(pasta)
                   if f.lower().endswith(EXTS)
                   and humor_da_faixa(os.path.join(pasta, f)) == humor)

    baixados = 0
    for peca in candidatos[:max(faltam * 3, 1)]:  # teto: rotulo do Jev pode divergir
        if _estoque() >= minimo:
            break
        if _baixar_faixa(peca, pasta):
            baixados += 1
    return baixados
