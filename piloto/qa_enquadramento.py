"""QA de enquadramento do T2 (vale para qualquer episódio).

Regras verificadas com as props (sem rede):
  1. a janela visível fica 100% dentro do fundo em 5 instantes de cada plano;
  2. em close/detalhe, a zona de rosto do alvo aparece em >=80% e com o centro
     entre 25% e 60% da altura da janela;
  3. a camada-alvo está visível durante todo o plano;
  4. nenhuma cena passa de 12 frames (0,4 s) com flash acima de 30%.

Com `--qa-frames N`, renderiza até N stills reais (um por plano) e mede borda
preta, branco e quadro vazio com PIL, gravando `qa_frames.json` e
`qa_frames.jpg` na saída.

Uso:
    python piloto/qa_enquadramento.py props_recortes.json --saida /root/piloto-recortes
    python piloto/qa_enquadramento.py props_recortes.json --qa-frames 51 --concorrencia 1
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import enquadramento as enq  # noqa: E402

KIT_ORIGEM = _RAIZ / "src" / "dramamuse" / "remotion_kit"


# --------------------------------------------------------------------------
# regras 1-4
# --------------------------------------------------------------------------
def _item(cena: dict, alvo: str | None) -> dict | None:
    return enq._item_alvo(cena, alvo)


def _erro_geometria(cena: dict, plano: dict) -> str | None:
    for t in enq.tempos_do_plano(cena, plano):
        zoom, fx, fy = enq.camera_no_instante(cena, plano, t)
        rect = enq.janela(zoom, fx, fy)
        # O fundo renderizado ocupa 108% da caixa. A folga absorve o
        # deslocamento curto do parallax aplicado só à camada de fundo.
        margem = (enq.SOBRA_FUNDO - 1) / 2
        if not enq.dentro_do_fundo(tuple(
                (limite + margem) / enq.SOBRA_FUNDO for limite in rect)):
            return (f"cena {cena['id']} plano {plano['ini']:.2f}-{plano['fim']:.2f}: "
                    f"janela {rect} fora do fundo em t={t:.2f}")
    return None


def _erro_alvo(cena: dict, plano: dict) -> str | None:
    if plano.get("enquadramento") not in enq.ENQUADRAMENTOS_COM_ROSTO:
        return None
    item = _item(cena, plano.get("alvo"))
    if item is None or item.get("deitado"):
        return None
    zona = enq.zona_rosto(item)
    for t in enq.tempos_do_plano(cena, plano):
        zoom, fx, fy = enq.camera_no_instante(cena, plano, t)
        cobertura = enq.visibilidade_rosto(item, zoom, fx, fy)
        if cobertura < enq.BANDA_ROSTO[1] - 1e-6:
            return (f"cena {cena['id']} plano {plano['ini']:.2f}: zona de rosto "
                    f"visível {cobertura:.1%} em t={t:.2f}")
        cy = (zona[1] + zona[3]) / 2 / enq.ALTURA
        tela_y = (cy - fy) * zoom + enq.ANCORA_Y
        if not 0.25 <= tela_y <= 0.60:
            return (f"cena {cena['id']} plano {plano['ini']:.2f}: centro do rosto "
                    f"a {tela_y:.0%} da altura da janela")
    return None


def _erro_presenca(cena: dict, plano: dict) -> str | None:
    alvo = plano.get("alvo")
    if not alvo:
        return None
    item = _item(cena, alvo)
    if item is None:
        return f"cena {cena['id']}: alvo {alvo!r} não existe na cena"
    inicio = enq.inicio_visivel(cena, item)
    fim = enq.fim_visivel(cena, item)
    if plano["ini"] < inicio - 1e-3 or plano["fim"] > fim + 1e-3:
        return (f"cena {cena['id']} plano {plano['ini']:.2f}-{plano['fim']:.2f}: "
                f"alvo {alvo!r} só visível em {inicio:.2f}-{fim:.2f}")
    return None


# -- v7: ação em quadro, mascote × pessoa, plano vazio e fim -----------------
def _plano_no_instante(cena: dict, t: float) -> dict | None:
    """Plano ativo: `ini <= t < fim` (no corte, vale o que começa em t)."""
    planos = cena.get("planos") or []
    for plano in planos:
        if plano["ini"] - 1e-6 <= t < plano["fim"] - 1e-6:
            return plano
    for plano in reversed(planos):
        if abs(t - plano["fim"]) <= 1e-6:
            return plano
    return None


def _cobertura_efeito(cena: dict, item: dict, plano: dict, t: float) -> float:
    """Ação em quadro: zona de rosto para quem tem rosto; caixa para objeto."""
    if item.get("papel") in ("personagem", "animal") or not item.get("papel"):
        return enq.cobertura_zona(cena, item, plano, t)
    return enq.cobertura_item(cena, item, plano, t)


def _erro_efeito_alvo(cena: dict) -> str | None:
    """Efeito com alvo (chicote, olhos, treme) exige >=60% da caixa em quadro."""
    if not cena.get("composicao_auto"):
        return None  # roteiro rico dirigido à mão: direção do autor
    for efeito in cena.get("efeitos") or []:
        alvo = efeito.get("alvo")
        tipo = efeito.get("tipo")
        if not alvo or tipo not in ("rastro_chicote", "pulsa_olhos", "tremor"):
            continue
        item = _item(cena, alvo)
        if item is None:
            return f"cena {cena['id']}: efeito {tipo} aponta para {alvo!r} inexistente"
        t = float(efeito["t"])
        if enq.inicio_visivel(cena, item) > t + 0.5:
            continue  # o alvo ainda não entrou: o efeito cai fora do desenho
        plano = _plano_no_instante(cena, t)
        if plano is None:
            continue
        cobertura = _cobertura_efeito(cena, item, plano, t)
        if cobertura < 0.60 - 1e-6:
            return (f"cena {cena['id']} t={t:.2f}: efeito {tipo} com alvo "
                    f"{alvo!r} só {cobertura:.0%} em quadro")
    return None


def _intersecao(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    largura = min(a[2], b[2]) - max(a[0], b[0])
    altura = min(a[3], b[3]) - max(a[1], b[1])
    return largura * altura if largura > 0 and altura > 0 else 0.0


def _sobreposicoes_mascote(cena: dict) -> list[tuple[str, float, bool]]:
    """(id da pessoa, fração sobreposta, rosto coberto) para cada pessoa.

    A fração usa a MENOR das duas caixas: um mascote pequeno inteiro na frente
    da avó cobre 100% do próprio corpo mesmo cobrindo só 19% do dela.
    """
    mascote = cena.get("mascote")
    if not mascote:
        return []
    caixa_m = enq._caixa(mascote)  # noqa: SLF001
    area_m = max(1.0, (caixa_m[2] - caixa_m[0]) * (caixa_m[3] - caixa_m[1]))
    z_m = float(mascote.get("z", 0))
    saida: list[tuple[str, float, bool]] = []
    for camada in cena.get("camadas") or []:
        if camada.get("papel") != "personagem" or camada.get("silhueta"):
            continue
        if float(camada.get("z", 0)) > z_m:
            continue
        caixa = enq._caixa(camada)  # noqa: SLF001
        area = max(1.0, (caixa[2] - caixa[0]) * (caixa[3] - caixa[1]))
        inter = _intersecao(caixa_m, caixa)
        rosto = _intersecao(caixa_m, enq.zona_rosto(camada)) > 0
        saida.append((str(camada.get("id") or camada.get("src")),
                      inter / min(area, area_m), rosto))
    return saida


def _rostos_da_cena(cena: dict) -> list[tuple[str, dict]]:
    """(nome, item) das figuras de pessoa/animal com rosto na cena."""
    rostos: list[tuple[str, dict]] = []
    for camada in cena.get("camadas") or []:
        if camada.get("papel") not in ("personagem", "animal"):
            continue
        if camada.get("silhueta") or camada.get("deitado"):
            continue
        rostos.append((str(camada.get("id") or camada.get("src")), camada))
    if cena.get("mascote"):
        rostos.append(("mascote", cena["mascote"]))
    return rostos


def _erro_animal_rosto(cena: dict) -> str | None:
    """Animal na frente nunca cobre o rosto de ninguém."""
    if not cena.get("composicao_auto"):
        return None
    rostos = _rostos_da_cena(cena)
    for camada in cena.get("camadas") or []:
        if camada.get("papel") != "animal" or camada.get("silhueta"):
            continue
        z = float(camada.get("z", 0))
        caixa = enq._caixa(camada)  # noqa: SLF001
        nome = str(camada.get("id") or camada.get("src"))
        for outro_nome, outro in rostos:
            if outro is camada or outro_nome == nome:
                continue
            if z < float(outro.get("z", 0)):
                continue  # o animal está atrás
            if _intersecao(caixa, enq.zona_rosto(outro)) > 0:
                return (f"cena {cena['id']}: animal {nome!r} cobre o rosto "
                        f"de {outro_nome!r}")
    return None


def _erro_mascote_pessoa(cena: dict) -> str | None:
    if not cena.get("composicao_auto"):
        return None
    for nome, fracao, rosto in _sobreposicoes_mascote(cena):
        if rosto and fracao > 0:
            return f"cena {cena['id']}: mascote cobre o rosto de {nome!r}"
    return None


def _avisos_mascote_pessoa(cena: dict) -> list[str]:
    if not cena.get("composicao_auto"):
        return []
    return [f"cena {cena['id']}: mascote cobre {fracao:.0%} da caixa de {nome!r}"
            for nome, fracao, rosto in _sobreposicoes_mascote(cena)
            if fracao > 0.20 + 1e-6]


def _erro_fim(cena: dict) -> str | None:
    """Caveira do fim 100% no quadro e sem encostar na cabeça do menino."""
    if not cena.get("composicao_auto"):
        return None
    caveiras = [c for c in cena.get("camadas") or [] if c.get("sobre_escuro")]
    if not caveiras:
        return None
    mascote = cena.get("mascote")
    for caveira in caveiras:
        x0, y0, x1, y1 = enq._caixa(caveira)  # noqa: SLF001
        area = max(1.0, (x1 - x0) * (y1 - y0))
        for plano in cena.get("planos") or []:
            for t in enq.tempos_do_plano(cena, plano):
                zoom, fx, fy = enq.camera_no_instante(cena, plano, t)
                jan = enq.janela(zoom, fx, fy)
                jan_px = (jan[0] * enq.LARGURA, jan[1] * enq.ALTURA,
                          jan[2] * enq.LARGURA, jan[3] * enq.ALTURA)
                if _intersecao((x0, y0, x1, y1), jan_px) / area < 0.98 - 1e-6:
                    return (f"cena {cena['id']}: caveira do fim só "
                            f"{_intersecao((x0, y0, x1, y1), jan_px) / area:.0%} "
                            f"dentro do quadro em t={t:.2f}")
        if mascote:
            topo = (float(mascote.get("y", 0.96))
                    - float(mascote.get("altura", 0.34))) * enq.ALTURA
            if topo - y1 < 0.04 * enq.ALTURA - 1e-6:
                return (f"cena {cena['id']}: caveira do fim encosta na cabeça "
                        f"do menino (vão {topo - y1:.0f} px)")
    return None


def _erro_plano_vazio(cena: dict) -> str | None:
    """Plano sem figura e sem luz por mais de 1,5 s = quadro vazio (respiro isento)."""
    if cena.get("brilho"):
        return None
    figuras = [c for c in cena.get("camadas") or []
               if c.get("plano") in ("meio", "frente")]
    if cena.get("mascote"):
        figuras.append(cena["mascote"])
    if not figuras:
        return None  # cena de fundo sem figura é escolha do roteiro, não do plano
    for plano in cena.get("planos") or []:
        if plano.get("respiro"):
            continue
        if plano["fim"] - plano["ini"] <= 1.5 + 1e-6:
            continue
        tem = False
        for t in (plano["ini"], (plano["ini"] + plano["fim"]) / 2, plano["fim"]):
            if any(enq.inicio_visivel(cena, item) - 1e-3 <= t
                   <= enq.fim_visivel(cena, item) + 1e-3 for item in figuras):
                tem = True
                break
            zoom, fx, fy = enq.camera_no_instante(cena, plano, (plano["ini"] + plano["fim"]) / 2)
            jan = enq.janela(zoom, fx, fy)
            jan_px = (jan[0] * enq.LARGURA, jan[1] * enq.ALTURA,
                      jan[2] * enq.LARGURA, jan[3] * enq.ALTURA)
            if any(_intersecao(enq._caixa(item), jan_px) > 0  # noqa: SLF001
                   for item in figuras):
                tem = True
                break
        if not tem:
            return (f"cena {cena['id']} plano {plano['ini']:.2f}-{plano['fim']:.2f}: "
                    "sem figura e sem luz")
    return None


def _opacidade_flash_cena(cena: dict, frame: int, fps: int) -> float:
    tempo = cena["ini"] + frame / fps
    op = 0.0
    if cena.get("transicao") == "flash":
        op = max(op, enq.opacidade_flash(frame / fps))
    for efeito in cena.get("efeitos") or []:
        if efeito.get("tipo") == "flash":
            op = max(op, enq.opacidade_flash(tempo - float(efeito["t"])))
    return op


FONTE_BILHETE = 40      # px, como o kit desenha
PADDING_BILHETE = 34    # px


def _avisos_bilhete(cena: dict) -> list[str]:
    """O cartão do bilhete precisa caber inteiro, com fonte >= 40 px."""
    ins = cena.get("insercao") or {}
    if ins.get("tipo") != "bilhete":
        return []
    avisos: list[str] = []
    largura = float(ins.get("largura") or 0.46)
    altura = float(ins.get("altura") or 0.2)
    x = float(ins.get("x") or 0.5)
    y = float(ins.get("y") or 0.5)
    x0, x1 = x * enq.LARGURA - largura * enq.LARGURA / 2, \
        x * enq.LARGURA + largura * enq.LARGURA / 2
    y0, y1 = y * enq.ALTURA - altura * enq.ALTURA / 2, \
        y * enq.ALTURA + altura * enq.ALTURA / 2
    if x0 < 0 or x1 > enq.LARGURA or y0 < 0 or y1 > enq.ALTURA:
        avisos.append(f"cena {cena['id']}: caixa do bilhete fora do quadro")
    interna = largura * enq.LARGURA - 2 * PADDING_BILHETE
    for linha in ins.get("linhas") or []:
        if len(str(linha)) * FONTE_BILHETE * 0.58 > interna:
            avisos.append(f"cena {cena['id']}: linha do bilhete passa da largura")
            break
    linhas = len(ins.get("linhas") or [])
    precisa = (FONTE_BILHETE + PADDING_BILHETE + 12
               + linhas * FONTE_BILHETE * 1.55) / enq.ALTURA
    if altura + 1e-6 < precisa:
        avisos.append(f"cena {cena['id']}: altura do bilhete não cabe o texto")
    return avisos


def avisos_props(props: dict) -> list[str]:
    """Avisos (não erros): bilhete mal ajustado e rosto cortado entre 15-85%."""
    avisos: list[str] = []
    for cena in props.get("cenas") or []:
        avisos.extend(_avisos_bilhete(cena))
        avisos.extend(_avisos_mascote_pessoa(cena))
        vistos: set[str] = set()
        for plano in cena.get("planos") or []:
            for t in enq.tempos_do_plano(cena, plano):
                zoom, fx, fy = enq.camera_no_instante(cena, plano, t)
                for nome in enq.rostos_na_banda(
                        cena, zoom, fx, fy, plano.get("alvo"),
                        estrito=bool(cena.get("composicao_auto"))):
                    if nome in vistos:
                        continue
                    vistos.add(nome)
                    avisos.append(
                        f"cena {cena['id']} plano {plano['ini']:.2f}: rosto de "
                        f"{nome!r} cortado entre 15% e 85%")
    return avisos


def validar_props(props: dict, fps: int | None = None) -> list[str]:
    fps = fps or int(props.get("fps") or enq.FPS)
    erros: list[str] = []
    for cena in props.get("cenas") or []:
        for plano in cena.get("planos") or []:
            erro = _erro_geometria(cena, plano)
            if erro:
                erros.append(erro)
            erro = _erro_alvo(cena, plano)
            if erro:
                erros.append(erro)
            erro = _erro_presenca(cena, plano)
            if erro:
                erros.append(erro)
        duracao = cena["fim"] - cena["ini"]
        frames = int(round(duracao * fps))
        acima = sum(1 for f in range(frames)
                    if _opacidade_flash_cena(cena, f, fps) > 0.30)
        if acima > enq.LIMITE_FLASH_FRAMES:
            erros.append(f"cena {cena['id']}: {acima} frames de flash "
                         f"(máximo {enq.LIMITE_FLASH_FRAMES})")
        if acima / fps > enq.LIMITE_BRANCO_S + 1e-6:
            erros.append(f"cena {cena['id']}: {acima / fps:.2f}s de branco "
                         f"(máximo {enq.LIMITE_BRANCO_S:.2f}s)")
        for extra in (_erro_efeito_alvo(cena), _erro_mascote_pessoa(cena),
                      _erro_animal_rosto(cena), _erro_fim(cena),
                      _erro_plano_vazio(cena)):
            if extra:
                erros.append(extra)
    return erros


# --------------------------------------------------------------------------
# regra 5: stills reais
# --------------------------------------------------------------------------
def _preparar_kit(saida: Path) -> Path:
    destino = saida / "qa_kit"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(KIT_ORIGEM, destino,
                    ignore=shutil.ignore_patterns("node_modules", ".remotion", "public"))
    (destino / "node_modules").symlink_to(KIT_ORIGEM / "node_modules",
                                          target_is_directory=True)
    public = destino / "public" / "piloto"
    public.mkdir(parents=True)
    (public / "img").symlink_to(saida / "img", target_is_directory=True)
    mix = saida / "audio" / "mix.mp3"
    if mix.is_file():
        shutil.copy2(mix, public / "mix.mp3")
    return destino


def _render_still(props_path: Path, kit: Path, frame: int, destino: Path,
                  concorrencia: int = 1) -> Path:
    """Um still real do kit no frame pedido."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    comando = [
        "npx", "remotion", "still", "src/piloto/index.ts", "PilotoRecortes",
        str(destino.resolve()), f"--props={Path(props_path).resolve()}",
        f"--frame={frame}", f"--concurrency={max(1, concorrencia)}", "--overwrite",
    ]
    subprocess.run(comando, cwd=kit, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    return destino


def _stills(props: dict, saida: Path, kit: Path, limite: int,
            concorrencia: int, props_path: Path | None = None) -> list[dict]:
    frames_dir = saida / "qa_frames"
    frames_dir.mkdir(exist_ok=True)
    trabalhos: list[tuple[dict, dict, int, Path]] = []
    for cena in props.get("cenas") or []:
        for plano in cena.get("planos") or []:
            if len(trabalhos) >= limite:
                break
            meio = plano["ini"] + (plano["fim"] - plano["ini"]) * 0.5
            frame = max(0, int(round(meio * props["fps"])))
            nome = f"{cena['id']}_{frame:05d}.png"
            trabalhos.append((cena, plano, frame, frames_dir / nome))

    props_path = (props_path or (saida / "props_recortes.json")).resolve()
    resultados: list[dict] = []
    for cena, plano, frame, destino in trabalhos:
        _render_still(props_path, kit, frame, destino, concorrencia)
        item = _medir_still(destino, cena, plano, frame)
        resultados.append(item)
    return resultados


def _medir_still(caminho: Path, cena: dict, plano: dict, frame: int) -> dict:
    from PIL import Image, ImageStat

    with Image.open(caminho) as imagem:
        cinza = imagem.convert("L")
        largura, altura = cinza.size
        estatistica = ImageStat.Stat(cinza)
        media = float(estatistica.mean[0])
        desvio = float(estatistica.stddev[0])
        borda = 8
        caixas = [(0, 0, largura, borda), (0, altura - borda, largura, altura),
                  (0, 0, borda, altura), (largura - borda, 0, largura, altura)]
        total = largura * altura
        escuros = 0
        for caixa in caixas:
            histograma = cinza.crop(caixa).histogram()
            escuros += sum(histograma[:8])
    borda_preta = escuros / max(1, total)
    erros = []
    if borda_preta > 0.02:
        erros.append(f"borda preta em {borda_preta:.1%} do quadro")
    if media > 235:
        erros.append(f"quadro quase branco (média {media:.1f})")
    if desvio < 12:
        erros.append(f"quadro quase vazio (desvio {desvio:.1f})")
    return {
        "cena": cena["id"], "plano": [plano["ini"], plano["fim"]],
        "frame": frame, "arquivo": str(caminho),
        "media": round(media, 2), "desvio": round(desvio, 2),
        "borda_preta": round(borda_preta, 4), "erros": erros,
    }


def _folha_de_contato(resultados: list[dict], saida: Path,
                      nome: str = "qa_frames.jpg") -> Path:
    from PIL import Image, ImageDraw

    if not resultados:
        return saida / nome
    largura, altura = 135, 240
    colunas = 6
    linhas = (len(resultados) + colunas - 1) // colunas
    folha = Image.new("RGB", (colunas * largura, linhas * (altura + 18)), "#101010")
    desenho = ImageDraw.Draw(folha)
    for i, item in enumerate(resultados):
        x = (i % colunas) * largura
        y = (i // colunas) * (altura + 18)
        try:
            with Image.open(item["arquivo"]) as img:
                img.thumbnail((largura, altura))
                folha.paste(img.convert("RGB"), (x, y))
        except OSError:
            pass
        desenho.text((x + 4, y + altura + 2),
                     f"{item['cena']} {item['frame']}", fill="#dddddd")
    destino = saida / nome
    folha.save(destino, "JPEG", quality=88)
    return destino


CORES_CAIXAS = ("#39d353", "#ffd23b", "#ff6b6b", "#4dc3ff", "#d783ff", "#ff9d3b")


def _anotar_caixas(origem: Path, destino: Path, cena: dict) -> None:
    """Cópia do still com as caixas calculadas de cada figura por cima."""
    from PIL import Image, ImageDraw

    with Image.open(origem) as imagem:
        base = imagem.convert("RGB")
    desenho = ImageDraw.Draw(base)
    itens: list[tuple[str, dict]] = []
    for camada in cena.get("camadas") or []:
        if camada.get("plano") not in ("meio", "frente"):
            continue
        itens.append((str(camada.get("id") or camada.get("src")), camada))
    if cena.get("mascote"):
        itens.append(("mascote", cena["mascote"]))
    for i, (nome, item) in enumerate(itens):
        x0, y0, x1, y1 = enq.caixa_no_quadro(item)
        caixa = (x0 * enq.LARGURA, y0 * enq.ALTURA,
                 x1 * enq.LARGURA, y1 * enq.ALTURA)
        cor = CORES_CAIXAS[i % len(CORES_CAIXAS)]
        desenho.rectangle(caixa, outline=cor, width=6)
        desenho.text((caixa[0] + 8, caixa[1] + 6), nome, fill=cor)
    destino.parent.mkdir(parents=True, exist_ok=True)
    base.save(destino, "JPEG", quality=88)


def qa_frames(props: dict, saida: Path, limite: int,
              concorrencia: int = 1, props_path: Path | None = None) -> dict:
    saida = Path(saida).resolve()
    kit = _preparar_kit(saida)
    resultados = _stills(props, saida, kit, limite, concorrencia, props_path)
    folha = _folha_de_contato(resultados, saida)
    cenas = {cena["id"]: cena for cena in props.get("cenas") or []}
    caixas_dir = saida / "qa_frames" / "caixas"
    anotados: list[dict] = []
    for item in resultados:
        destino = caixas_dir / (Path(item["arquivo"]).stem + ".jpg")
        _anotar_caixas(Path(item["arquivo"]), destino, cenas[item["cena"]])
        anotados.append({**item, "arquivo": str(destino)})
    folha_caixas = _folha_de_contato(anotados, saida, "qa_frames_caixas.jpg")
    erros = [f"{r['cena']} frame {r['frame']}: {', '.join(r['erros'])}"
             for r in resultados if r["erros"]]
    relatorio = {
        "total": len(resultados),
        "com_erro": len(erros),
        "erros": erros,
        "folha": str(folha),
        "folha_caixas": str(folha_caixas),
        "stills": resultados,
    }
    (saida / "qa_frames.json").write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
    return relatorio


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("props", type=Path)
    parser.add_argument("--saida", type=Path, default=None)
    parser.add_argument("--qa-aviso", action="store_true",
                        help="só avisa; não falha quando há erro")
    parser.add_argument("--qa-frames", type=int, default=0,
                        help="renderiza N stills reais (um por plano, até N)")
    parser.add_argument("--concorrencia", type=int, default=1)
    args = parser.parse_args(argv)
    props = json.loads(args.props.read_text(encoding="utf-8"))
    saida = (args.saida or args.props.resolve().parent).resolve()

    erros = validar_props(props)
    for erro in erros:
        print(f"qa: {erro}", flush=True)
    if not erros:
        print("qa: enquadramento ok (regras 1-4)", flush=True)
    for aviso in avisos_props(props):
        print(f"qa: aviso: {aviso}", flush=True)

    if args.qa_frames:
        relatorio = qa_frames(props, saida, args.qa_frames,
                              concorrencia=args.concorrencia,
                              props_path=args.props)
        print(f"qa frames: {relatorio['total']} stills; "
              f"{relatorio['com_erro']} com erro; folha {relatorio['folha']}",
              flush=True)
        print(f"qa frames: caixas por cima em {relatorio['folha_caixas']}",
              flush=True)
        erros += relatorio["erros"]

    if erros and not args.qa_aviso:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
