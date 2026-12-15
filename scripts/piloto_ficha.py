"""Piloto do template T3 "ficha" (monster files).

Transforma um roteiro curto de folclore em narração, placeholders/imagens,
props JSON para a composição Remotion `<kit>/src/templates/ficha` e, sem
`--so-props`, no mp4 do piloto. Nada aqui toca em produção: a saída é sempre a
pasta `--saida`. Para renderizar, prepare o kit com
`npm ci --prefix src/dramamuse/remotion_kit --no-audit --no-fund` no executor e
chame o piloto via `testa`. Com `--so-props`, o kit não é necessário.

`--dry-run` não faz chamada de rede nem paga: as imagens viram placeholders com
Pillow e a narração vira silêncio com tempos estimados a 155 palavras/min.
O caminho real usa Edge TTS (voz do perfil EN) e a mesma função de imagem do
piloto T2 (`_gerar_imagem_real`), mas não é exercitado neste piloto offline.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ / "src") not in sys.path:
    sys.path.insert(0, str(_RAIZ / "src"))

from dramamuse.tts import sincronizar_cenas  # noqa: E402
from dramamuse.utils import linha_concat  # noqa: E402

NOME_AUDIO = "voz-ficha.mp3"
FPS = 30
LARGURA = 1080
ALTURA = 1920
PALAVRAS_POR_MINUTO_DRY = 155
PAUSA_CENAS_S = 0.35
DURACAO_MINIMA_FALA_S = 0.8
SR = 44100
BITRATE_FALA = "128k"
RITMO_EDGE = -28
VOZ_EN_PADRAO = "en-US-ChristopherNeural"
TIPOS_CENA = ("abertura", "ficha", "sinais", "regra", "pergunta")
# Duração do short do formato (R1 "Você Sobreviveria?"): 55-75 s.
MIN_DURACAO_S = 55
MAX_DURACAO_S = 75
# Tempos de revelação das linhas em FichaCard.tsx (1,6 s + 0,75 s por linha,
# 0,35 s de fade). Linha que não fecha a revelação antes do fim da cena é
# descartada pela composição.
FICHA_ATRASO_LINHA_S = 1.6
FICHA_PASSO_LINHA_S = 0.75
FADE_LINHA_S = 0.35
# O mesmo fade no bloco "SIGNS IT IS NEAR" de Cena.tsx.
SINAIS_ATRASO_LINHA_S = 0.5

# Estética do canal: xilogravura sombria em preto/off-white.
PREFIXO_FUNDO = (
    "dark woodcut engraving illustration, coarse carved black ink lines, "
    "high contrast, eerie folklore atmosphere, off-white and charcoal palette "
    "with one deep red accent, ominous night scene, empty setting with no "
    "people and no creatures, no text, no letters, vertical 9:16"
)
PREFIXO_RECORTE = (
    "single isolated creature on pure off-white background, dark woodcut "
    "engraving illustration, coarse carved ink lines, high contrast, "
    "no text, no letters, no shadow on background"
)
NEGATIVO = "no text, no letters, no watermark"


class ErroRoteiro(ValueError):
    """Roteiro de entrada inválido."""


class ErroKit(RuntimeError):
    """Dependências do kit de render ausentes."""


# --------------------------------------------------------------------------
# roteiro
# --------------------------------------------------------------------------
def carregar_roteiro(caminho: str | Path) -> dict:
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ErroRoteiro(f"roteiro não encontrado: {caminho}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ErroRoteiro(f"roteiro não é JSON válido: {exc}") from exc
    except OSError as exc:
        raise ErroRoteiro(f"não foi possível ler o roteiro: {exc}") from exc
    return dados


def _exigir(condicao: bool, mensagem: str) -> None:
    if not condicao:
        raise ErroRoteiro(mensagem)


def _texto(valor: object) -> bool:
    return isinstance(valor, str) and bool(valor.strip())


def _validar_fundos(valor: object) -> list[str]:
    """3 a 4 fundos ilustrados distintos, sem repetição."""
    _exigir(isinstance(valor, list) and 3 <= len(valor) <= 4,
            "fundos precisa ser lista de 3 a 4 cenários")
    _exigir(all(_texto(item) for item in valor),
            "cada item de fundos precisa ser texto não vazio")
    limpos = [item.strip() for item in valor]
    _exigir(len({item.casefold() for item in limpos}) == len(limpos),
            "fundos precisam ser distintos")
    return limpos


def _fundos_e_mapa(roteiro: dict) -> tuple[list[str], list[int]]:
    """Sujeitos dos fundos e o índice de fundo dirigido por cada fala."""
    if roteiro.get("fundos") is not None:
        fundos = _validar_fundos(roteiro["fundos"])
        mapa = [int(fala.get("fundo", 0)) for fala in roteiro.get("falas") or []]
        return fundos, mapa
    return [roteiro["fundo_sujeito"]], [0 for _ in roteiro.get("falas") or []]


def validar_roteiro(roteiro: dict) -> None:
    """Campos obrigatórios, ameaça 1-5 e falas com tipo conhecido."""
    _exigir(isinstance(roteiro, dict), "roteiro precisa ser um objeto JSON")
    _exigir(_texto(roteiro.get("titulo")), "titulo obrigatório")

    criatura = roteiro.get("criatura")
    _exigir(isinstance(criatura, dict), "criatura obrigatória")
    _exigir(_texto(criatura.get("nome")), "criatura.nome obrigatório")
    _exigir(_texto(criatura.get("origem")), "criatura.origem obrigatória")
    ameaca = criatura.get("ameaca")
    _exigir(isinstance(ameaca, int) and not isinstance(ameaca, bool)
            and 1 <= ameaca <= 5, "criatura.ameaca precisa ser inteiro de 1 a 5")
    linhas = criatura.get("linhas")
    _exigir(isinstance(linhas, list) and bool(linhas)
            and all(_texto(linha) for linha in linhas),
            "criatura.linhas precisa ser lista de textos não vazios")
    _exigir(len(linhas) <= 5 and all(len(linha) <= 64 for linha in linhas),
            "criatura.linhas aceita até 5 linhas de 64 caracteres")
    _exigir(_texto(criatura.get("sujeito_imagem")),
            "criatura.sujeito_imagem obrigatório")

    tem_fundos = "fundos" in roteiro
    if tem_fundos:
        fundos = _validar_fundos(roteiro.get("fundos"))
        if "fundo_sujeito" in roteiro:
            _exigir(_texto(roteiro.get("fundo_sujeito")),
                    "fundo_sujeito precisa ser texto não vazio")
    else:
        _exigir(_texto(roteiro.get("fundo_sujeito")), "fundo_sujeito obrigatório")
        fundos = None
    _exigir(_texto(roteiro.get("regra")), "regra obrigatória")
    _exigir(_texto(roteiro.get("pergunta")), "pergunta obrigatória")

    falas = roteiro.get("falas")
    _exigir(isinstance(falas, list) and bool(falas), "falas precisa ser lista não vazia")
    for i, fala in enumerate(falas):
        _exigir(isinstance(fala, dict), f"fala {i} precisa ser objeto")
        _exigir(fala.get("tipo") in TIPOS_CENA,
                f"fala {i}: tipo inválido (use {', '.join(TIPOS_CENA)})")
        _exigir(_texto(fala.get("fala")), f"fala {i} vazia")
        if tem_fundos:
            indice = fala.get("fundo")
            _exigir(isinstance(indice, int) and not isinstance(indice, bool)
                    and 0 <= indice < len(fundos),
                    f"fala {i}: fundo precisa ser índice de 0 a {len(fundos) - 1}")
        elif "fundo" in fala:
            raise ErroRoteiro(f"fala {i}: fundo exige roteiro com fundos")
    if tem_fundos:
        usados = {fala["fundo"] for fala in falas}
        _exigir(usados == set(range(len(fundos))),
                "cada fundo precisa dirigir pelo menos uma fala")
    # Toda cena narrativa do formato precisa aparecer pelo menos uma vez.
    tipos = [fala["tipo"] for fala in falas]
    _exigir(tipos[0] == "abertura", "a primeira fala precisa ser a abertura")
    _exigir(tipos[-1] == "pergunta", "a última fala precisa ser a pergunta")
    _exigir(len(set(tipos)) == len(TIPOS_CENA),
            f"as falas precisam cobrir os tipos {TIPOS_CENA}")
    estimada = sum(estimar_duracao(f["fala"]) for f in falas)
    _exigir_duracao(estimada + (len(falas) - 1) * PAUSA_CENAS_S, "estimada")


# --------------------------------------------------------------------------
# áudio
# --------------------------------------------------------------------------
def _duracao(caminho: str | Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(caminho)],
        capture_output=True, text=True, check=True,
    )
    return round(float(proc.stdout.strip()), 3)


def _silencio_mp3(destino: str | Path, dur: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"anullsrc=r={SR}:cl=mono:d={dur:.3f}",
         "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(destino)],
        check=True,
    )


def _padronizar_fala(origem: str | Path, destino: str | Path | None = None) -> Path:
    """Converte a fala para MP3 mono 44,1 kHz 128k (formato único da série)."""
    origem = Path(origem)
    destino = Path(destino) if destino is not None else origem
    temporario = destino.with_name(f".{destino.stem}.tmp{destino.suffix}")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(origem),
             "-ac", "1", "-ar", str(SR), "-c:a", "libmp3lame",
             "-b:a", BITRATE_FALA, str(temporario)],
            check=True, timeout=180,
        )
        os.replace(temporario, destino)
    finally:
        temporario.unlink(missing_ok=True)
    return destino


def distribuir_palavras(fala: str, dur_s: float) -> list[dict]:
    """Divide a duração entre as palavras, proporcional ao tamanho (dry-run)."""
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


def estimar_duracao(fala: str) -> float:
    """Duração estimada a 155 palavras/min, com piso curto para falas de 1-2."""
    palavras = len(fala.split())
    if palavras <= 0:
        return DURACAO_MINIMA_FALA_S
    return max(DURACAO_MINIMA_FALA_S,
               palavras * 60.0 / PALAVRAS_POR_MINUTO_DRY)


def _sintetizar_fala(fala: str, destino: Path, voz: str) -> tuple[float, list[dict]]:
    """Fala real no Edge TTS, como o piloto T2 (voz do perfil EN)."""
    from dramamuse import tts

    sentencas, _ = tts._sintetizar_um(  # noqa: SLF001 - helper do piloto T2
        fala, str(destino), voz, False, RITMO_EDGE, boundary="WordBoundary",
    )
    _padronizar_fala(destino)
    dur = _duracao(destino)
    marcas = [p for sentenca in sentencas for p in sentenca.get("palavras") or []]
    if not marcas:
        marcas = distribuir_palavras(fala, dur)
    return dur, marcas


def _concatenar(partes: list[Path], destino: Path) -> None:
    lista = destino.with_name(f".{destino.stem}.concat.txt")
    try:
        lista.write_text(
            "".join(linha_concat(parte) for parte in partes),
            encoding="utf-8",
        )
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", str(lista), "-ac", "1", "-ar", str(SR),
             "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(destino)],
            check=True, timeout=300,
        )
    finally:
        lista.unlink(missing_ok=True)


def _duracao_da_cena(narracao: dict, tipo: str) -> float:
    for cena in narracao["cenas"]:
        if cena["tipo"] == tipo:
            return cena["fim_s"] - cena["inicio_s"]
    raise ErroRoteiro(f"narração sem cena {tipo!r}")


def linhas_visiveis(quantidade: int, duracao_s: float) -> int:
    """Linhas que a ficha revela inteiras na duração da cena."""
    visiveis = 0
    while visiveis < quantidade and (
        FICHA_ATRASO_LINHA_S + visiveis * FICHA_PASSO_LINHA_S
        + FADE_LINHA_S <= duracao_s
    ):
        visiveis += 1
    return visiveis


def linhas_visiveis_sinais(quantidade: int, duracao_s: float) -> int:
    """Linhas que o bloco de sinais revela inteiras na duração da cena."""
    if quantidade <= 0:
        return 0
    passo = min(1.2, max(0.7, duracao_s / (quantidade + 1)))
    visiveis = 0
    while visiveis < quantidade and (
        SINAIS_ATRASO_LINHA_S + visiveis * passo + FADE_LINHA_S <= duracao_s
    ):
        visiveis += 1
    return visiveis


def validar_linhas_visiveis(roteiro: dict, narracao: dict) -> None:
    """Recusa linhas que a composição descartaria por falta de tempo."""
    quantidade = len(roteiro["criatura"]["linhas"])
    for tipo, contar in (("ficha", linhas_visiveis),
                         ("sinais", linhas_visiveis_sinais)):
        duracao = _duracao_da_cena(narracao, tipo)
        cabem = contar(quantidade, duracao)
        _exigir(cabem == quantidade,
                f"criatura.linhas: {quantidade} linha(s); a cena {tipo} de "
                f"{duracao:.3f} s mostra no máximo {cabem}")


def _exigir_duracao(duracao: float, medida: str) -> None:
    _exigir(MIN_DURACAO_S <= duracao <= MAX_DURACAO_S,
            f"narração {medida} em {duracao:.3f} s; o formato ficha exige "
            f"{MIN_DURACAO_S}-{MAX_DURACAO_S} s")


def preparar_narracao(roteiro: dict, saida: Path,
                      dry_run: bool) -> dict:
    """Gera uma fala por cena, concatena e devolve cenas/palavras absolutas."""
    audio = saida / "audio"
    audio.mkdir(parents=True, exist_ok=True)
    falas = roteiro["falas"]
    partes: list[Path] = []
    cenas: list[dict] = []
    palavras: list[dict] = []
    t = 0.0

    for i, item in enumerate(falas):
        fala = item["fala"].strip()
        destino = audio / f"fala-{i:02d}.mp3"
        if dry_run:
            dur = estimar_duracao(fala)
            _silencio_mp3(destino, dur)
            marcas = distribuir_palavras(fala, dur)
        else:
            dur, marcas = _sintetizar_fala(fala, destino, VOZ_EN_PADRAO)
            dur = float(dur)
        pausa = PAUSA_CENAS_S if i < len(falas) - 1 else 0.0
        cenas.append({
            "inicio_s": round(t, 3),
            "fim_s": round(t + dur + pausa, 3),
            "tipo": item["tipo"],
        })
        for marca in marcas:
            ini = t + marca["start_ms"] / 1000.0
            fim = t + marca["end_ms"] / 1000.0
            palavras.append({
                "palavra": marca["word"],
                "inicio_s": round(ini, 3),
                "fim_s": round(fim, 3),
            })
        partes.append(destino)
        t += dur + pausa
        if pausa > 0:
            pausa_mp3 = audio / f"pausa-{i:02d}.mp3"
            _silencio_mp3(pausa_mp3, pausa)
            partes.append(pausa_mp3)

    narracao = audio / NOME_AUDIO
    _concatenar(partes, narracao)
    duracao = round(_duracao(narracao), 3)
    sincronizar_cenas(cenas, palavras, duracao)
    return {
        "audio": narracao,
        "duracao_s": duracao,
        "cenas": cenas,
        "palavras": palavras,
    }


# --------------------------------------------------------------------------
# imagens
# --------------------------------------------------------------------------
def _fonte(tamanho: int):
    try:
        return ImageFont.load_default(size=tamanho)
    except (TypeError, ValueError, OSError):
        return ImageFont.load_default()


_PALETA_DRY = ("#2b3a55", "#36524a", "#4a3b5a", "#553a35", "#2f4a5a")


def _cor_do_id(asset_id: str) -> str:
    indice = int(hashlib.sha256(asset_id.encode()).hexdigest(), 16) % len(_PALETA_DRY)
    return _PALETA_DRY[indice]


def prompt_do_asset(sujeito: str, tipo: str) -> str:
    prefixo = PREFIXO_FUNDO if tipo == "fundo" else PREFIXO_RECORTE
    return f"{prefixo}, {sujeito.strip()}, {NEGATIVO}"


def _placeholder_criatura(nome: str, destino: Path) -> None:
    """Silhueta chapada com olhos vermelhos; só exercita o fluxo sem rede."""
    largura, altura = 560, 960
    img = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(img)
    cor = _cor_do_id(nome)
    # Corpo disforme com traços de xilogravura.
    desenho.polygon(
        [(280, 90), (360, 60), (430, 150), (470, 380), (520, 620),
         (470, 940), (360, 950), (300, 760), (230, 950), (90, 940),
         (120, 620), (150, 340), (180, 140)],
        fill=cor, outline=(12, 12, 12, 255),
    )
    for i in range(9):
        y = 220 + i * 70
        desenho.line([(170, y), (460, y - 30)], fill=(10, 10, 10, 120), width=5)
    desenho.ellipse([228, 180, 288, 236], fill=(193, 18, 31, 255))
    desenho.ellipse([324, 180, 384, 236], fill=(193, 18, 31, 255))
    fonte = _fonte(20)
    desenho.text((14, altura - 40), "criatura (placeholder)", font=fonte,
                 fill=(20, 20, 20, 255))
    img.save(destino, "PNG")


def _placeholder_fundo(nome: str, destino: Path) -> None:
    """Cenário chapado escuro com textura; placeholder determinístico."""
    largura, altura = 540, 960
    cor = _cor_do_id(nome)
    img = Image.new("RGB", (largura, altura), cor)
    desenho = ImageDraw.Draw(img)
    desenho.rectangle([0, int(altura * 0.62), largura, altura], fill="#191712")
    semente = int(hashlib.sha256(nome.encode()).hexdigest()[:8], 16)
    for i in range(500):
        s = (semente + i * 2654435761 + 12345) % 4294967296
        x = (s % 1000) / 1000 * largura
        y = int(altura * (0.5 + ((s >> 10) % 1000) / 1000 * 0.5))
        comprimento = 6 + (s >> 4) % 46
        desenho.line([x, y, x + comprimento, y - 5 - (s % 14)],
                     fill=(20 + (s >> 20) % 90,) * 3, width=2 + (s % 4))
    desenho.ellipse([int(largura * 0.66), int(altura * 0.1),
                     int(largura * 0.66) + 76, int(altura * 0.1) + 76],
                    fill=(198, 190, 172))
    desenho.line([0, int(altura * 0.66), largura, int(altura * 0.58)],
                 fill=(120, 110, 96), width=6)
    fonte = _fonte(18)
    desenho.text((14, altura - 34), "fundo (placeholder)", font=fonte,
                 fill=(230, 224, 210))
    img.save(destino, "PNG")


def _gerar_imagem_real(sujeito: str, tipo: str, destino: Path, raws: Path, *, custo=None) -> None:
    """Mesma função de imagem do piloto T2 (não roda no piloto offline)."""
    from dramamuse import remotion_m4

    opcoes = {"custo": custo, "permitir_minimax": False} if custo is not None else {}
    raw = raws / f"{destino.stem}.png"
    if not remotion_m4._tentar_gerar_imagem(  # noqa: SLF001 - helper do pipeline
        prompt_do_asset(sujeito, tipo), raw,
        "9:16" if tipo == "fundo" else "1:1", **opcoes,
    ):
        raise RuntimeError(f"provedor de imagem recusou o asset {destino.stem!r}")
    if tipo == "fundo":
        with Image.open(raw) as imagem:
            imagem.convert("RGB").save(destino, "PNG")
    else:
        remotion_m4.recortar_sticker(raw, destino, borda_px=1)
    raw.unlink(missing_ok=True)


def preparar_imagens(roteiro: dict, saida: Path, dry_run: bool, *, custo=None) -> dict:
    pasta = saida / "img"
    pasta.mkdir(parents=True, exist_ok=True)
    cache = pasta / ("_cache_dry" if dry_run else "_cache_real")
    cache.mkdir(parents=True, exist_ok=True)
    criatura = roteiro["criatura"]
    fundos, _ = _fundos_e_mapa(roteiro)
    if len(fundos) == 1:
        itens_fundo = (("fundo", fundos[0], "fundo"),)
    else:
        itens_fundo = tuple(
            (f"fundo-{i + 1:02d}", sujeito, "fundo")
            for i, sujeito in enumerate(fundos)
        )
    assets = (("criatura", criatura["sujeito_imagem"], "recorte"), *itens_fundo)
    geradas = 0
    for nome, sujeito, tipo in assets:
        chave = hashlib.sha256(prompt_do_asset(sujeito, tipo).encode()).hexdigest()
        caminho = cache / f"{nome}-{chave}.png"
        if not caminho.is_file():
            with tempfile.TemporaryDirectory(dir=cache) as pasta_temporaria:
                trabalho = Path(pasta_temporaria)
                temporario = trabalho / f"{nome}.png"
                if not dry_run:
                    raws = trabalho / "raw"
                    raws.mkdir()
                    _gerar_imagem_real(sujeito, tipo, temporario, raws, **({"custo": custo} if custo is not None else {}))
                elif tipo == "fundo":
                    _placeholder_fundo(nome, temporario)
                else:
                    _placeholder_criatura(nome, temporario)
                temporario.replace(caminho)
            geradas += 1
        shutil.copyfile(caminho, pasta / f"{nome}.png")
    return {"geradas": geradas}


# --------------------------------------------------------------------------
# props
# --------------------------------------------------------------------------
def montar_props(roteiro: dict, narracao: dict) -> dict:
    criatura = roteiro["criatura"]
    fundos, mapa = _fundos_e_mapa(roteiro)
    if len(fundos) == 1:
        nomes = ["fundo.png"]
    else:
        nomes = [f"fundo-{i + 1:02d}.png" for i in range(len(fundos))]
    caminhos = [f"ficha/img/{nome}" for nome in nomes]
    cenas = []
    for i, cena in enumerate(narracao["cenas"]):
        indice = mapa[i] if i < len(mapa) else 0
        if not 0 <= indice < len(caminhos):
            raise ErroRoteiro(f"cena {i}: fundo {indice!r} fora da lista")
        cenas.append({**cena, "fundo": caminhos[indice]})
    return {
        "titulo": roteiro["titulo"],
        "criatura": {
            "nome": criatura["nome"],
            "origem": criatura["origem"],
            "ameaca": criatura["ameaca"],
            "linhas": list(criatura["linhas"]),
        },
        "regra": roteiro["regra"],
        "pergunta": roteiro["pergunta"],
        "narracao_mp3": f"ficha/{NOME_AUDIO}",
        "palavras": narracao["palavras"],
        "imagens": {
            "criatura": "ficha/img/criatura.png",
            "fundo": caminhos[0],
            "fundos": caminhos,
        },
        "cenas": cenas,
    }


def validar_props(props: dict) -> None:
    """Contrato mínimo das props (mesmo que o TypeScript espera)."""
    _exigir(isinstance(props, dict), "props precisa ser objeto")
    for chave in ("titulo", "regra", "pergunta", "narracao_mp3"):
        _exigir(_texto(props.get(chave)), f"props.{chave} obrigatório")
    _exigir(isinstance(props.get("palavras"), list), "props.palavras precisa ser lista")
    cenas = props.get("cenas")
    _exigir(isinstance(cenas, list) and bool(cenas), "props.cenas precisa ser lista não vazia")
    for i, cena in enumerate(cenas):
        _exigir(isinstance(cena, dict), f"props.cenas[{i}] precisa ser objeto")
        _exigir(cena.get("tipo") in TIPOS_CENA,
                f"props.cenas[{i}].tipo inválido")
        ini, fim = cena.get("inicio_s"), cena.get("fim_s")
        _exigir(isinstance(ini, (int, float)) and isinstance(fim, (int, float))
                and fim > ini >= 0, f"props.cenas[{i}] tem tempos inválidos")
    for anterior, seguinte in zip(cenas, cenas[1:], strict=False):
        _exigir(abs(anterior["fim_s"] - seguinte["inicio_s"]) <= 1e-3,
                "props.cenas tem buraco entre cenas")
    _exigir(props["cenas"][0]["inicio_s"] == 0, "a primeira cena precisa começar em 0")
    imagens = props.get("imagens")
    _exigir(isinstance(imagens, dict)
            and _texto(imagens.get("criatura")) and _texto(imagens.get("fundo")),
            "props.imagens precisa de criatura e fundo")
    fundos = imagens.get("fundos")
    if fundos is not None:
        _exigir(isinstance(fundos, list) and bool(fundos)
                and all(_texto(fundo) for fundo in fundos)
                and len(set(fundos)) == len(fundos),
                "props.imagens.fundos precisa de caminhos distintos")
        _exigir(imagens["fundo"] == fundos[0],
                "props.imagens.fundo precisa ser o primeiro de fundos")
        usados = []
        for i, cena in enumerate(cenas):
            if len(fundos) > 1:
                _exigir(_texto(cena.get("fundo")),
                        f"props.cenas[{i}].fundo obrigatório")
            if "fundo" in cena:
                _exigir(cena["fundo"] in fundos,
                        f"props.cenas[{i}].fundo fora de props.imagens.fundos")
                usados.append(cena["fundo"])
        if len(fundos) > 1:
            _exigir(set(usados) == set(fundos),
                    "cada fundo precisa aparecer em pelo menos uma cena")


# --------------------------------------------------------------------------
# kit e render
# --------------------------------------------------------------------------
def _kit_preparado() -> Path:
    from dramamuse import remotion_m4

    origem = Path(remotion_m4.KIT_DIR)
    if not (origem / "node_modules" / ".bin" / "remotion").is_file():
        raise ErroKit(
            "dependências do kit ausentes. Na raiz do repo, execute "
            "'npm ci --prefix src/dramamuse/remotion_kit --no-audit --no-fund' "
            "no executor do render."
        )
    return origem


def montar_kit(saida: Path, origem: Path) -> Path:
    """Copia o kit e liga o node_modules preparado no executor."""
    destino = saida / "kit"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(
        origem, destino,
        ignore=shutil.ignore_patterns("node_modules", ".remotion"),
    )
    (destino / "node_modules").symlink_to(
        origem / "node_modules", target_is_directory=True)
    public = destino / "public" / "ficha"
    (public / "img").mkdir(parents=True, exist_ok=True)
    for png in sorted((saida / "img").glob("*.png")):
        shutil.copy2(png, public / "img" / png.name)
    shutil.copy2(saida / "audio" / NOME_AUDIO, public / NOME_AUDIO)
    return destino


def renderizar(kit: Path, saida: Path, props: Path, concorrencia: int = 2,
               browser_executable: str | None = None) -> bool:
    """Render do Remotion igual ao piloto T2, apontando para a composição Ficha.

    O render roda com cwd no kit: mp4 e props vão absolutos para não caírem
    dentro da cópia do kit.
    """
    pasta = kit / "src" / "templates" / "ficha"
    if not (pasta / "index.ts").is_file():
        print("render ficha: composição Ficha ainda não existe; pulando", flush=True)
        return False
    mp4 = Path(saida).resolve() / "ficha.mp4"
    comando = [
        str(kit.resolve() / "node_modules" / ".bin" / "remotion"), "render",
        "src/templates/ficha/index.ts", "Ficha",
        str(mp4), f"--props={Path(props).resolve()}", f"--concurrency={concorrencia}",
        "--codec=h264", "--pixel-format=yuv420p", "--crf=20",
    ]
    if browser_executable:
        comando.append(f"--browser-executable={browser_executable}")
    print(f"render ficha: {' '.join(comando)}", flush=True)
    subprocess.run(comando, cwd=kit, check=True)
    return True


def _carregar_ambiente() -> None:
    """Chaves de /projetos/dramaMuse-dados/.env, como o pipeline (sem imprimir)."""
    from dramamuse import utils

    dados = os.environ.get("DRAMAMUSE_DADOS", "/projetos/dramaMuse-dados")
    env = Path(dados) / ".env"
    utils.carregar_dotenv(str(env) if env.is_file() else None)


# --------------------------------------------------------------------------
# entrada
# --------------------------------------------------------------------------
def executar(roteiro_caminho: str | Path, saida: str | Path,
             dry_run: bool = False, so_props: bool = False,
             concorrencia: int = 2,
             browser_executable: str | None = None) -> dict:
    roteiro = carregar_roteiro(roteiro_caminho)
    validar_roteiro(roteiro)
    origem_kit = None if so_props else _kit_preparado()
    if not dry_run:
        _carregar_ambiente()

    saida = Path(saida).resolve()
    saida.mkdir(parents=True, exist_ok=True)
    print(f"roteiro: {roteiro.get('titulo', '')!r} "
          f"({len(roteiro['falas'])} falas)", flush=True)

    trilha = _RAIZ / "musica" / "inner-sanctum.mp3"
    if origem_kit is not None and not dry_run:
        from dramamuse import artifacts, musica

        artifacts.gravar_credito(saida, musica.credito_para_uso(str(trilha)))

    narracao = preparar_narracao(roteiro, saida, dry_run)
    _exigir_duracao(narracao["duracao_s"], "estimada" if dry_run else "medida")
    validar_linhas_visiveis(roteiro, narracao)
    imagens = preparar_imagens(roteiro, saida, dry_run)
    props = montar_props(roteiro, narracao)
    validar_props(props)

    caminho_props = saida / "props_ficha.json"
    with caminho_props.open("w", encoding="utf-8") as arquivo:
        json.dump(props, arquivo, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"narração: {narracao['duracao_s']:.2f}s; "
          f"cenas: {len(props['cenas'])}; palavras: {len(props['palavras'])}; "
          f"imagens: {imagens['geradas']} gerada(s)", flush=True)
    print(f"props ficha: {caminho_props}", flush=True)

    resultado = {
        "props": caminho_props,
        "props_dados": props,
        "narracao": narracao,
        "imagens": imagens,
        "render": None,
    }
    if origem_kit is None:
        return resultado

    kit = montar_kit(saida, origem_kit)
    resultado["render"] = renderizar(
        kit, saida, caminho_props, concorrencia=max(1, concorrencia),
        browser_executable=browser_executable)
    if not dry_run and resultado["render"]:
        from dramamuse.remotion_m4 import finalizar_mp4_com_audio

        mp4 = saida / "ficha.mp4"
        finalizar_mp4_com_audio(mp4, mp4, bgm=str(trilha), total_s=narracao["duracao_s"])
    return resultado


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--roteiro", default="piloto/ficha_exemplo.json")
    parser.add_argument("--saida", default="out/piloto-ficha")
    parser.add_argument("--dry-run", action="store_true",
                        help="sem rede e sem gasto: placeholders + silêncio")
    parser.add_argument("--so-props", action="store_true",
                        help="para depois de gravar os props (não renderiza)")
    parser.add_argument("--concorrencia", type=int, default=2,
                        help="concorrência do render Remotion (padrão 2)")
    parser.add_argument("--browser-executable", default=None,
                        help="navegador do Remotion (sem ele o render falha "
                             "com 'No browser found')")
    args = parser.parse_args(argv)

    try:
        executar(
            args.roteiro, args.saida,
            dry_run=args.dry_run,
            so_props=args.so_props,
            concorrencia=max(1, args.concorrencia),
            browser_executable=args.browser_executable,
        )
    except (ErroRoteiro, ErroKit, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
