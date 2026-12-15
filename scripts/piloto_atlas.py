"""Piloto do template T4 "atlas" (Short de 60-90 s).

"In <PAIS>, if you ever hear <SINAL>... <ORDEM EM CAPS>": abertura com o nome do
pais e a bandeira estilizada (SVG de faixas, nunca imagem de bandeira real), o
sinal, a lenda em 3-5 beats, a ordem em caixa alta vermelha pulsando e o fecho
com a ameaca.

Fluxo:
  1. valida o roteiro (`pais`, `bandeira`, `sinal`, `ordem`, `silhuetas`, `falas`);
  2. narra cada fala e leva as marcas de palavra para tempos absolutos;
  3. gera/reaproveita as silhuetas (PNG preto em fundo transparente);
  4. monta `props.json`;
  5. sem `--so-props`, copia o kit para `<saida>/kit` e renderiza `AtlasT4`.

Prepare o kit com `npm ci --prefix src/dramamuse/remotion_kit`. Execute o
piloto com render via `testa`, com Remotion e navegador ja preparados:
`testa -- .venv/bin/python scripts/piloto_atlas.py --roteiro piloto/atlas_exemplo.json --saida out/atlas --dry-run`.
`--dry-run` nao faz chamada paga nem de rede: a narracao vira silencio com
tempos estimados a 155 palavras/min e as silhuetas viram placeholders Pillow.
Nada aqui toca em producao: a saida e sempre a pasta `--saida`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ / "src") not in sys.path:
    sys.path.insert(0, str(_RAIZ / "src"))

from dramamuse.tts import sincronizar_cenas  # noqa: E402
from dramamuse.utils import linha_concat  # noqa: E402

from PIL import Image, ImageDraw  # noqa: E402

FPS = 30
LARGURA = 1080
ALTURA = 1920
PALAVRAS_POR_MINUTO_DRY = 155
PAUSA_CENAS_S = 0.35
RITMO_PILOTO = -23
SR = 44100
BITRATE_FALA = "128k"
# Short de 60-90 s: 155 palavras/min bota 150-220 palavras em ~58-85 s.
MIN_PALAVRAS = 140
MAX_PALAVRAS = 230
MIN_DURACAO_S = 60
MAX_DURACAO_S = 90
TIPOS_VALIDOS = ("abertura", "sinal", "lenda", "ordem", "fecho")
ORIENTACOES_VALIDAS = ("h", "v")
COR_FAIXA = re.compile(r"^#[0-9a-fA-F]{6}$")
ID_SILHUETA = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
COMPOSICAO = "AtlasT4"
AUDIO_PUBLICO = "atlas/voz.mp3"

# Layout deterministico das silhuetas no quadro (base no chao, centro em x).
XS_SILHUETA = (0.5, 0.3, 0.7, 0.17, 0.83, 0.4, 0.6)
ALTURAS_SILHUETA = (0.62, 0.46, 0.54, 0.4, 0.58, 0.44, 0.5)
TOTAL_IMAGENS_MAX = 8
# Prompt do caminho real: silhueta preta solida em fundo branco, recortada.
PREFIXO_SILHUETA = (
    "solid pure black silhouette of {sujeito}, full body, pure white background, "
    "hard edge, high contrast, no interior detail, no shading, no color, "
    "centered with generous margins, vertical composition"
)
NEGATIVO = "no text, no letters, no watermark, no background scene"


# --------------------------------------------------------------------------
# roteiro
# --------------------------------------------------------------------------
def carregar_roteiro(caminho: str | Path) -> dict:
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def _exigir(cond: bool, mensagem: str) -> None:
    if not cond:
        raise ValueError(mensagem)


def contar_palavras(roteiro: dict) -> int:
    return sum(len(str(f.get("fala", "")).split()) for f in roteiro.get("falas") or [])


def nome_exibicao_pais(roteiro: dict) -> str:
    """Nome do pais na abertura: `pais_exibicao` quando o roteiro traz o artigo."""
    exibicao = roteiro.get("pais_exibicao")
    if isinstance(exibicao, str) and exibicao.strip():
        return exibicao.strip().upper()
    return str(roteiro["pais"]).strip().upper()


def _normalizar_palavra(palavra: str) -> str:
    return re.sub(r"^[^a-z0-9]+|[^a-z0-9]+$", "", str(palavra).lower())


def _validar_bandeira(bandeira) -> None:
    _exigir(isinstance(bandeira, dict), "`bandeira` precisa ser objeto")
    faixas = bandeira.get("faixas")
    _exigir(isinstance(faixas, list) and 2 <= len(faixas) <= 3,
            "`bandeira.faixas` precisa ter 2 ou 3 cores")
    for i, cor in enumerate(faixas):
        _exigir(isinstance(cor, str) and COR_FAIXA.match(cor),
                f"`bandeira.faixas[{i}]` invalida: use #rrggbb")
    _exigir(bandeira.get("orientacao") in ORIENTACOES_VALIDAS,
            "`bandeira.orientacao` precisa ser 'h' ou 'v'")


def validar_roteiro(roteiro: dict) -> None:
    """Recusa o roteiro malformado antes de qualquer geracao."""
    _exigir(isinstance(roteiro, dict), "roteiro precisa ser um objeto JSON")
    pais = roteiro.get("pais")
    _exigir(isinstance(pais, str) and pais.strip(), "roteiro sem `pais`")
    exibicao = roteiro.get("pais_exibicao")
    if exibicao is not None:
        _exigir(isinstance(exibicao, str) and exibicao.strip(),
                "`pais_exibicao` precisa ser texto nao vazio")
    _validar_bandeira(roteiro.get("bandeira"))
    for chave in ("sinal", "ordem"):
        valor = roteiro.get(chave)
        _exigir(isinstance(valor, str) and valor.strip(), f"roteiro sem `{chave}`")
    ordem = roteiro["ordem"].strip()
    _exigir(ordem == ordem.upper() and any(c.isalpha() for c in ordem),
            "`ordem` precisa estar em CAIXA ALTA")

    silhuetas = roteiro.get("silhuetas")
    _exigir(isinstance(silhuetas, list) and silhuetas, "roteiro sem `silhuetas`")
    _exigir(len(silhuetas) <= TOTAL_IMAGENS_MAX,
            f"roteiro pede {len(silhuetas)} silhuetas; o teto e {TOTAL_IMAGENS_MAX}")
    ids: dict[str, dict] = {}
    for silhueta in silhuetas:
        _exigir(isinstance(silhueta, dict), "silhueta precisa ser objeto")
        sid = silhueta.get("id")
        _exigir(isinstance(sid, str) and len(sid) <= 64 and ID_SILHUETA.fullmatch(sid),
                f"silhueta com `id` invalido: {sid!r}; use ate 64 letras minusculas, "
                "digitos, hifens e sublinhados")
        _exigir(sid not in ids, f"silhueta repetida: {sid!r}")
        _exigir(isinstance(silhueta.get("sujeito"), str) and silhueta["sujeito"].strip(),
                f"silhueta {sid}: `sujeito` vazio")
        ids[sid] = silhueta

    falas = roteiro.get("falas")
    _exigir(isinstance(falas, list) and falas, "roteiro sem `falas`")
    for i, fala in enumerate(falas, 1):
        _exigir(isinstance(fala, dict), f"fala {i} nao e objeto")
        _exigir(fala.get("tipo") in TIPOS_VALIDOS,
                f"fala {i}: tipo invalido (use {TIPOS_VALIDOS})")
        texto = fala.get("fala")
        _exigir(isinstance(texto, str) and texto.strip(), f"fala {i}: `fala` vazia")
        presentes = fala.get("silhuetas")
        _exigir(isinstance(presentes, list), f"fala {i}: `silhuetas` deve ser lista")
        for sid in presentes:
            _exigir(isinstance(sid, str) and sid in ids,
                    f"fala {i}: silhueta {sid!r} inexistente")

    tipos = [f["tipo"] for f in falas]
    _exigir(tipos[0] == "abertura", "a primeira fala precisa ser a `abertura`")
    _exigir(tipos[-1] == "fecho", "a ultima fala precisa ser o `fecho`")
    _exigir(tipos.count("abertura") == 1, "o roteiro tem mais de uma `abertura`")
    _exigir(tipos.count("sinal") >= 1, "o roteiro precisa de uma fala `sinal`")
    _exigir(tipos.count("ordem") >= 1, "o roteiro precisa de uma fala `ordem`")
    beats = tipos.count("lenda")
    _exigir(3 <= beats <= 5, f"a lenda precisa de 3 a 5 beats; o roteiro tem {beats}")

    palavras = contar_palavras(roteiro)
    _exigir(MIN_PALAVRAS <= palavras <= MAX_PALAVRAS,
            f"narracao com {palavras} palavras; o Short de 60-90 s pede "
            f"{MIN_PALAVRAS}-{MAX_PALAVRAS}")

    # A ordem tem de ser dita em voz alta em alguma fala `ordem`.
    normalizada = {_normalizar_palavra(t) for t in " ".join(
        f["fala"] for f in falas if f["tipo"] == "ordem").split()}
    faltando = [p for p in ordem.split() if _normalizar_palavra(p) not in normalizada]
    _exigir(not faltando, f"a narracao da `ordem` nao diz: {' '.join(faltando)!r}")

    abertura = " ".join(re.findall(r"\w+", falas[0]["fala"].casefold()))
    for campo in ("pais", "sinal", "ordem"):
        trecho = " ".join(re.findall(r"\w+", roteiro[campo].casefold()))
        _exigir(bool(trecho) and f" {trecho} " in f" {abertura} ",
                f"a abertura precisa dizer `{campo}`: {roteiro[campo]!r}")
    _exigir_duracao(estimar_narracao(roteiro)["duracao_s"], "estimada")


# --------------------------------------------------------------------------
# narracao
# --------------------------------------------------------------------------
def distribuir_palavras(fala: str, dur_s: float) -> list[dict]:
    """Divide a duracao entre as palavras, proporcional ao tamanho (dry-run)."""
    palavras = fala.split()
    if not palavras:
        return []
    pesos = [max(1, len(p)) for p in palavras]
    total = sum(pesos)
    dur_ms = max(1, int(dur_s * 1000))
    marcas, t = [], 0
    for i, (palavra, peso) in enumerate(zip(palavras, pesos, strict=True)):
        fim = dur_ms if i == len(palavras) - 1 else t + dur_ms * peso // total
        marcas.append({"word": palavra, "start_ms": t, "end_ms": max(t + 1, fim)})
        t = fim
    return marcas


def _silencio_mp3(destino: str | Path, dur: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"anullsrc=r={SR}:cl=mono:d={dur:.3f}",
         "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(destino)],
        check=True,
    )


def _duracao(caminho: str | Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(caminho)],
        capture_output=True, text=True, check=True,
    )
    return round(float(proc.stdout.strip()), 3)


def _padronizar_fala(origem: str | Path, destino: str | Path | None = None) -> Path:
    """MP3 mono 44,1 kHz: o mesmo formato unico do piloto do T2."""
    origem = Path(origem)
    destino = Path(destino) if destino is not None else origem
    temporario = destino.with_name(f".{destino.stem}.tmp{destino.suffix}")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(origem),
         "-ac", "1", "-ar", str(SR), "-c:a", "libmp3lame",
         "-b:a", BITRATE_FALA, str(temporario)],
        check=True, timeout=180,
    )
    temporario.replace(destino)
    return destino


def _concatenar_narracao(partes: list[Path], destino: Path, pausa_s: float) -> None:
    """Concatena as falas com a pausa entre cenas, com reencode explicito."""
    if len(partes) == 1 and pausa_s <= 0:
        shutil.copyfile(partes[0], destino)
        return
    lista = destino.with_name("concat.txt")
    pausa = destino.with_name("pausa.mp3")
    try:
        if pausa_s > 0:
            _silencio_mp3(pausa, pausa_s)
        linhas: list[str] = []
        for i, parte in enumerate(partes):
            linhas.append(linha_concat(parte))
            if i < len(partes) - 1 and pausa_s > 0:
                linhas.append(linha_concat(pausa))
        lista.write_text("".join(linhas), encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", str(lista), "-ac", "1", "-ar", str(SR),
             "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(destino)],
            check=True, timeout=180,
        )
    finally:
        lista.unlink(missing_ok=True)
        pausa.unlink(missing_ok=True)


def _voz_edge() -> str:
    """Voz do perfil EN do piloto do T2 (Edge TTS)."""
    from dramamuse import contrato, tts

    perfil = contrato.perfil("en_folclore")
    return tts.voz_padrao(perfil)


def _sintetizar_edge(fala: str, destino: Path) -> list[dict]:
    """Edge TTS no ritmo do piloto; devolve as marcas de palavra."""
    from dramamuse import tts

    sentencas, _dur = tts._sintetizar_um(  # noqa: SLF001 - helper sem wrapper com ritmo
        fala, str(destino), _voz_edge(), False, RITMO_PILOTO,
        boundary="WordBoundary",
    )
    _padronizar_fala(destino)
    return [p for sentenca in sentencas for p in sentenca["palavras"]]


def estimar_narracao(roteiro: dict) -> dict:
    """Estimativa do dry-run: 155 palavras/min por fala + pausa entre cenas."""
    cenas: list[dict] = []
    palavras: list[dict] = []
    duracao = 0.0
    for fala in roteiro["falas"]:
        n = len(fala["fala"].split())
        dur = max(1.0, n / PALAVRAS_POR_MINUTO_DRY * 60)
        cenas.append({"inicio_s": round(duracao, 3), "fim_s": round(duracao + dur, 3)})
        for marca in distribuir_palavras(fala["fala"], dur):
            palavras.append({
                "palavra": marca["word"],
                "inicio_s": round(duracao + marca["start_ms"] / 1000, 3),
                "fim_s": round(duracao + marca["end_ms"] / 1000, 3),
            })
        duracao += dur + PAUSA_CENAS_S
    total = round(max(0.1, duracao - PAUSA_CENAS_S), 3)
    return {"duracao_s": total, "cenas": cenas, "palavras": palavras}


def _exigir_duracao(duracao: float, medida: str) -> None:
    _exigir(MIN_DURACAO_S <= duracao <= MAX_DURACAO_S,
            f"narracao {medida} em {duracao:.3f} s; o Atlas exige 60-90 s")


def preparar_narracao(roteiro: dict, saida: Path, dry_run: bool) -> dict:
    """Uma faixa de narracao e as marcas de todas as palavras em tempo absoluto."""
    pasta = saida / "audio"
    pasta.mkdir(parents=True, exist_ok=True)
    narracao = pasta / "narracao.mp3"
    cenas: list[dict] = []
    palavras: list[dict] = []

    if dry_run:
        estimativa = estimar_narracao(roteiro)
        _silencio_mp3(narracao, estimativa["duracao_s"])
        return estimativa

    partes: list[Path] = []
    deslocamento = 0.0
    marcas_por_cena: list[list[dict]] = []
    duracoes: list[float] = []
    for i, fala in enumerate(roteiro["falas"], 1):
        destino = pasta / f"fala-{i:02d}.mp3"
        marcas = _sintetizar_edge(fala["fala"], destino)
        dur = _duracao(destino)
        if not marcas:
            marcas = distribuir_palavras(fala["fala"], dur)
        marcas_por_cena.append(marcas)
        partes.append(destino)
        duracoes.append(dur)
    _concatenar_narracao(partes, narracao, PAUSA_CENAS_S)
    for dur, marcas in zip(duracoes, marcas_por_cena, strict=True):
        cenas.append({"inicio_s": round(deslocamento, 3),
                      "fim_s": round(deslocamento + dur, 3)})
        for marca in marcas:
            inicio = deslocamento + marca.get("start_ms", 0) / 1000
            fim = deslocamento + marca.get("end_ms", marca.get("start_ms", 0)) / 1000
            palavras.append({
                "palavra": marca.get("t") or marca.get("word") or "",
                "inicio_s": round(inicio, 3),
                "fim_s": round(max(inicio, fim), 3),
            })
        deslocamento += dur + PAUSA_CENAS_S
    resultado = {"duracao_s": _duracao(narracao), "cenas": cenas, "palavras": palavras}
    _exigir_duracao(resultado["duracao_s"], "medida")
    sincronizar_cenas(cenas, palavras, resultado["duracao_s"])
    return resultado


# --------------------------------------------------------------------------
# silhuetas
# --------------------------------------------------------------------------
def _placeholder_silhueta(silhueta: dict, destino: Path) -> None:
    """Silhueta chapada preta em fundo transparente; so para exercitar o fluxo."""
    largura, altura = 520, 920
    img = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(img)
    preto = (0, 0, 0, 255)
    semente = int(hashlib.sha256(str(silhueta["id"]).encode()).hexdigest()[:8], 16)
    criatura = semente % 2 == 0
    # Cabeca.
    desenho.ellipse([210, 70, 310, 176], fill=preto)
    # Tronco.
    desenho.polygon([(214, 166), (306, 166), (330, 520), (190, 520)], fill=preto)
    # Pernas.
    desenho.rectangle([206, 510, 250, 900], fill=preto)
    desenho.rectangle([270, 510, 314, 900], fill=preto)
    # Bracos longos (a criatura do folclore tem membros compridos).
    braco = 760 if criatura else 620
    desenho.rectangle([168, 190, 206, braco], fill=preto)
    desenho.rectangle([314, 190, 352, braco], fill=preto)
    if criatura:
        desenho.polygon([(214, 60), (250, 10), (286, 60)], fill=preto)
    img.save(destino, "PNG")


def _gerar_silhueta_real(sid: str, prompt: str, destino: Path, raws: Path, *, custo=None) -> None:
    """Silhueta preta em fundo branco + recorte (mesma funcao do piloto do T2)."""
    from dramamuse import remotion_m4

    opcoes = {"custo": custo, "permitir_minimax": False} if custo is not None else {}
    raw = raws / f"{destino.stem}.png"
    try:
        if not remotion_m4._tentar_gerar_imagem(prompt, raw, "1:1", **opcoes):
            raise RuntimeError(f"provedor de imagem recusou a silhueta {sid!r}")
        if not remotion_m4.borda_clara(raw):
            raise ValueError(f"silhueta {sid!r} sem borda clara para recorte")
        remotion_m4.recortar_sticker(raw, destino, borda_px=1)
    finally:
        raw.unlink(missing_ok=True)


def preparar_silhuetas(roteiro: dict, saida: Path, dry_run: bool, *, custo=None) -> list[dict]:
    """PNGs das silhuetas + o layout (x/altura) que vai nas props."""
    pasta = saida / "img"
    pasta.mkdir(parents=True, exist_ok=True)
    cache = pasta / ("_cache_dry" if dry_run else "_cache_real")
    raws = cache / "_raw"
    raws.mkdir(parents=True, exist_ok=True)
    props: list[dict] = []
    for i, silhueta in enumerate(roteiro["silhuetas"]):
        sid = silhueta["id"]
        prompt = f"{PREFIXO_SILHUETA.format(sujeito=silhueta['sujeito'].strip())}, {NEGATIVO}"
        chave = sid if dry_run else f"{sid}-{hashlib.sha256(prompt.encode()).hexdigest()}"
        caminho = cache / f"{chave}.png"
        if not caminho.is_file():
            temporario = cache / f"{chave}.parcial.png"
            if dry_run:
                _placeholder_silhueta(silhueta, temporario)
            else:
                _gerar_silhueta_real(sid, prompt, temporario, raws, **({"custo": custo} if custo is not None else {}))
            temporario.replace(caminho)
        shutil.copyfile(caminho, pasta / f"{sid}.png")
        props.append({
            "imagem": f"atlas/img/{sid}.png",
            "x": XS_SILHUETA[i % len(XS_SILHUETA)],
            "altura": ALTURAS_SILHUETA[i % len(ALTURAS_SILHUETA)],
        })
    return props


# --------------------------------------------------------------------------
# props + kit + render
# --------------------------------------------------------------------------
def montar_props(roteiro: dict, narracao: dict, silhuetas: list[dict]) -> dict:
    indices = {s["id"]: i for i, s in enumerate(roteiro["silhuetas"])}
    cenas = []
    for fala, tempos in zip(roteiro["falas"], narracao["cenas"], strict=True):
        cenas.append({
            "inicio_s": tempos["inicio_s"],
            "fim_s": tempos["fim_s"],
            "tipo": fala["tipo"],
            "silhuetas": [indices[sid] for sid in fala.get("silhuetas") or []],
        })
    # A pausa entre falas continua na cena anterior: nunca ha quadro preto entre
    # duas cenas, e a ultima termina na duracao exata da narracao.
    for atual, seguinte in pairwise(cenas):
        atual["fim_s"] = seguinte["inicio_s"]
    if cenas:
        cenas[-1]["fim_s"] = narracao["duracao_s"]
    return {
        "pais": roteiro["pais"].strip(),
        "pais_exibicao": nome_exibicao_pais(roteiro),
        "bandeira": {
            "faixas": list(roteiro["bandeira"]["faixas"]),
            "orientacao": roteiro["bandeira"]["orientacao"],
        },
        "sinal": roteiro["sinal"].strip(),
        "ordem": roteiro["ordem"].strip().upper(),
        "narracao_mp3": AUDIO_PUBLICO,
        "palavras": narracao["palavras"],
        "silhuetas": silhuetas,
        "cenas": cenas,
        "duracao_s": narracao["duracao_s"],
        "fps": FPS,
        "largura": LARGURA,
        "altura": ALTURA,
    }


def _kit_preparado() -> Path:
    from dramamuse import remotion_m4

    origem = Path(remotion_m4.KIT_DIR).resolve()
    if not (origem / "node_modules").is_dir():
        raise FileNotFoundError(f'kit sem node_modules; prepare com npm ci --prefix "{origem}"')
    return origem


def montar_kit(saida: Path, origem: Path) -> Path:
    """Copia o kit e liga o node_modules preparado no checkout."""
    destino = saida / "kit"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(origem, destino, ignore=shutil.ignore_patterns(
        "node_modules", ".remotion", "out"))
    (destino / "node_modules").symlink_to(origem / "node_modules", target_is_directory=True)
    public = destino / "public" / "atlas" / "img"
    public.mkdir(parents=True, exist_ok=True)
    for png in sorted((saida / "img").glob("*.png")):
        shutil.copy2(png, public / png.name)
    shutil.copy2(saida / "audio" / "narracao.mp3", destino / "public" / AUDIO_PUBLICO)
    return destino


def _composicao_existe(kit: Path) -> bool:
    pasta = kit / "src" / "templates" / "atlas"
    if not (pasta / "index.ts").is_file():
        return False
    return any(
        COMPOSICAO in arquivo.read_text(encoding="utf-8", errors="ignore")
        for arquivo in pasta.glob("*.tsx") if arquivo.is_file()
    )


def comando_render(saida: Path, props: Path, concorrencia: int = 2,
                   browser_executable: str | None = None) -> list[str]:
    mp4 = saida / "atlas.mp4"
    comando = [
        "npx", "--no-install", "remotion", "render", "src/templates/atlas/index.ts", COMPOSICAO,
        str(mp4), f"--props={props}", f"--concurrency={concorrencia}",
        "--codec=h264", "--pixel-format=yuv420p", "--crf=20",
    ]
    if browser_executable:
        comando.append(f"--browser-executable={browser_executable}")
    return comando


def renderizar(kit: Path, saida: Path, props: Path, concorrencia: int = 2,
               browser_executable: str | None = None) -> bool:
    """Mesmo caminho do `renderizar` do piloto do T2 (npx remotion render)."""
    if not _composicao_existe(kit):
        print(f"render atlas: composicao {COMPOSICAO} ainda nao existe; pulando",
              flush=True)
        return False
    comando = comando_render(saida, props, concorrencia, browser_executable)
    print(f"render atlas: {' '.join(comando)}", flush=True)
    subprocess.run(comando, cwd=kit, check=True)
    return True


def executar(roteiro_caminho: str | Path, saida: str | Path,
             dry_run: bool = False, so_props: bool = False,
             concorrencia: int = 2,
             browser_executable: str | None = None) -> dict:
    roteiro = carregar_roteiro(roteiro_caminho)
    validar_roteiro(roteiro)
    origem_kit = None if so_props else _kit_preparado()

    saida = Path(saida).resolve()
    saida.mkdir(parents=True, exist_ok=True)

    trilha = _RAIZ / "musica" / "dark-ambient-scp-unseen-presence.mp3"
    if origem_kit is not None and not dry_run:
        from dramamuse import artifacts, musica

        artifacts.gravar_credito(saida, musica.credito_para_uso(str(trilha)))

    narracao = preparar_narracao(roteiro, saida, dry_run)
    silhuetas = preparar_silhuetas(roteiro, saida, dry_run)
    props = montar_props(roteiro, narracao, silhuetas)
    caminho_props = saida / "props.json"
    caminho_props.write_text(
        json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    resumo = {
        "props": str(caminho_props),
        "duracao_s": props["duracao_s"],
        "palavras": len(props["palavras"]),
        "palavras_roteiro": contar_palavras(roteiro),
        "cenas": len(props["cenas"]),
        "silhuetas": len(props["silhuetas"]),
        "renderizado": False,
    }
    if origem_kit is None:
        return resumo

    kit = montar_kit(saida, origem_kit)
    resumo["renderizado"] = renderizar(kit, saida, caminho_props, concorrencia,
                                       browser_executable)
    if not dry_run and resumo["renderizado"]:
        from dramamuse.remotion_m4 import finalizar_mp4_com_audio

        mp4 = saida / "atlas.mp4"
        finalizar_mp4_com_audio(mp4, mp4, bgm=str(trilha), total_s=narracao["duracao_s"])
    return resumo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Piloto do template T4 atlas (Short de 60-90 s).")
    parser.add_argument("--roteiro", required=True, help="JSON do roteiro")
    parser.add_argument("--saida", required=True, help="pasta de saida")
    parser.add_argument("--dry-run", action="store_true",
                        help="silencio + placeholders, sem rede nem gasto")
    parser.add_argument("--so-props", action="store_true",
                        help="para nas props (nao roda o render)")
    parser.add_argument("--concorrencia", type=int, default=2)
    parser.add_argument("--browser-executable", default=None)
    args = parser.parse_args(argv)
    try:
        resumo = executar(args.roteiro, args.saida, dry_run=args.dry_run,
                          so_props=args.so_props, concorrencia=args.concorrencia,
                          browser_executable=args.browser_executable)
    except (OSError, ValueError, subprocess.SubprocessError) as erro:
        print(f"erro: {erro}", file=sys.stderr, flush=True)
        return 2
    print(json.dumps(resumo, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
