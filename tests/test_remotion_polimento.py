"""Testes offline das regras de acabamento do Remotion (docs/remotion-polimento.md).

Cobrem as travas mecanicas que nao dependem de render: zonas e colisao do
palco, janela do cabecalho, legendas presas a frase, limpeza de alfa dos
recortes, flash e easing.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from PIL import Image

from dramamuse import remotion_m4

KIT = (
    Path(__file__).resolve().parents[1]
    / "src/dramamuse/remotion_kit/src/components/HorrorKit.tsx"
)


def _srt(tmp_path: Path, blocos: list[tuple[float, float, str]]) -> str:
    def _ts(segundos: float) -> str:
        total_ms = int(round(segundos * 1000))
        h, resto = divmod(total_ms, 3_600_000)
        m, resto = divmod(resto, 60_000)
        s, ms = divmod(resto, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    linhas = [
        f"{indice}\n{_ts(inicio)} --> {_ts(fim)}\n{texto}\n"
        for indice, (inicio, fim, texto) in enumerate(blocos, 1)
    ]
    caminho = tmp_path / "legendas.srt"
    caminho.write_text("\n".join(linhas), encoding="utf-8")
    return str(caminho)


def _batida(recorte: str, apoio: list[str] | None = None, **extra):
    dados = {
        "inicio_frame": 0,
        "fim_frame": 60,
        "recorte": recorte,
        "apoio": apoio or [],
        "escala": "hero",
        "entrada": "drift",
        "composicao": "solo_close",
    }
    dados.update(extra)
    return dados


# --- regra 1: zonas fixas, sem corte e sem colisao --------------------------

def test_layout_fica_na_zona_do_palco_e_nao_colide():
    arquivos = {rid: f"assets/{rid}.png" for rid in ("a", "b", "c")}
    dimensoes = {"a": (512, 512), "b": (512, 768), "c": (512, 640)}
    casos = [
        _batida("a", ["b"], composicao="lado_a_lado"),
        _batida("a", ["b"], composicao="objeto_frente"),
        _batida("a", ["b", "c"], composicao="trio"),
        _batida("a", composicao="entrada_lateral", entrada="slide"),
    ]
    for batida in casos:
        stickers = remotion_m4._layout_batida(
            batida, arquivos, indice_global=0, eh_fecho=False,
            dimensoes=dimensoes,
        )
        caixas = []
        for sticker in stickers:
            caixa = remotion_m4._caixa_elemento(
                sticker["x"], sticker["y"],
                sticker["width"], sticker["height"],
            )
            caixas.append(caixa)
            # nada cortado pela borda: margem de 24 px na horizontal
            assert caixa[0] >= remotion_m4.MARGEM_X_RECORTE - 0.01
            assert caixa[2] <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE + 0.01
            # nada cortado pela borda vertical: zona do palco inteira
            assert caixa[1] >= remotion_m4.FAIXA_PALCO_TOPO - 0.01
            assert caixa[3] <= remotion_m4.FAIXA_PALCO_BASE + 0.01
        for i, primeira in enumerate(caixas):
            for segunda in caixas[i + 1:]:
                assert (
                    remotion_m4._sobreposicao_fracao(primeira, segunda)
                    <= remotion_m4.MAX_SOBREPOSICAO + 1e-9
                ), f"elementos sobrepostos em {batida['composicao']}"


def test_layout_usa_altura_real_do_asset():
    dimensoes = {"alto": (500, 1000)}
    stickers = remotion_m4._layout_batida(
        _batida("alto"), {"alto": "assets/alto.png"},
        indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    assert stickers[0]["height"] == 2 * stickers[0]["width"]


def test_layout_sem_dimensoes_estima_altura_conservadora():
    stickers = remotion_m4._layout_batida(
        _batida("x"), {"x": "assets/x.png"},
        indice_global=0, eh_fecho=False,
    )
    assert stickers[0]["height"] == round(stickers[0]["width"] * 1.25)


def test_x_oposto_nao_cobre_o_recorte():
    for x_recorte in (150, 400, 540, 800, 950):
        x_card = remotion_m4._x_oposto(x_recorte, 560)
        # cartao sempre do outro lado do eixo central do recorte
        assert (x_card - 540) * (x_recorte - 540) <= 0
        assert remotion_m4.MARGEM_X_RECORTE <= x_card - 280
        assert x_card + 280 <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE


# --- regra 2: janela de entrada/saida do cabecalho -------------------------

def test_kit_limita_janela_do_cabecalho():
    kit = KIT.read_text(encoding="utf-8")
    assert "export const TITLE_HOLD_FRAMES = 45;" in kit
    assert "export const TITLE_GANCHO_HOLD_FRAMES = 75;" in kit
    assert "export const TITLE_EXIT_FRAMES = 6;" in kit
    inicio = kit.index("export const KineticTitle")
    fim = kit.index("export const DocumentCard")
    titulo = kit[inicio:fim]
    assert "local > hold + TITLE_EXIT_FRAMES" in titulo
    assert "holdFrames = TITLE_HOLD_FRAMES" in titulo
    # sobretitulo pequeno nao e mais renderizado
    assert "{_kicker}" not in titulo


def test_tsx_deterministico_so_tem_titulo_no_gancho_e_nas_viradas():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [],
    }
    # 3 atos sem carimbo no inicio: cada virada ganha um cabecalho de 45 quadros.
    for indice in range(3):
        plano["atos"].append({
            "inicio_frame": indice * 120,
            "fim_frame": (indice + 1) * 120,
            "paleta": "noir",
            "fundo_id": None,
            "titulo": f"ATO {indice + 1}",
            "batidas": [_batida("a", inicio_frame=indice * 120, fim_frame=(indice + 1) * 120)],
        })
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=360)
    assert tsx.count("<KineticTitle") == 3
    assert "holdFrames={75}" in tsx  # gancho <= 2,5 s
    assert "holdFrames={45}" in tsx  # virada ~1,5 s
    # nenhum titulo usa y fora da faixa do cabecalho
    assert "y={175}" not in tsx
    assert "y={250}" in tsx


def test_tsx_deterministico_nao_poe_titulo_junto_do_carimbo():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0,
            "fim_frame": 120,
            "paleta": "noir",
            "fundo_id": None,
            "titulo": "ATO",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=120, carimbo="NALE BA")],
        }],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=120)
    assert "<KineticTitle" not in tsx
    assert "<ChalkStamp" in tsx


# --- regra 4: tipografia ----------------------------------------------------

def test_kit_usa_no_maximo_duas_familias_e_sem_serifada():
    kit = KIT.read_text(encoding="utf-8")
    familias = set(re.findall(r"fontFamily: \"'([A-Za-z]+)", kit))
    assert familias <= {"BebasNeueCustom", "MontserratExtraBoldCustom"}
    assert "Georgia" not in kit
    assert "faixaDoTitulo" in kit
    assert "faixaDaLegenda" in kit


def _constante_do_kit(kit: str, nome: str):
    """Valor numerico de uma constante do kit (resolve referencias a outras)."""
    achado = re.search(
        rf"^(?:export )?const {nome} = ([^;]+);", kit, flags=re.M,
    )
    assert achado, f"constante {nome} ausente no kit"
    expressao = achado.group(1).strip()

    def _trocar(ref: re.Match[str]) -> str:
        return str(_constante_do_kit(kit, ref.group(0)))

    return eval(
        re.sub(r"\b[A-Z][A-Z0-9_]*\b", _trocar, expressao),
        {"__builtins__": {}}, {},
    )


def _unidades_bebas(kit: str, texto: str) -> float:
    """Soma dos avancos reais da BebasNeue (tabela LETRA_BEBAS do kit)."""
    bloco = kit[kit.index("const LETRA_BEBAS"):]
    bloco = bloco[: bloco.index("};")]
    tabela = {
        chave: float(valor)
        for chave, valor in re.findall(r'"?(.)"?:\s*(\d\.\d+)', bloco)
    }
    fallback = float(re.search(r"LARGURA_FALLBACK_BEBAS = (\d\.\d+)", kit).group(1))
    return sum(tabela.get(caractere.upper(), fallback) for caractere in texto)


def _caixa_do_titulo(kit: str, texto: str, size: int = 110, y: int = 250):
    """Caixa real (topo, base) do KineticTitle, com o sublinhado, pelo kit."""
    largura_util = (
        _constante_do_kit(kit, "STAGE_WIDTH") - 2 * _constante_do_kit(kit, "SAFE_MARGIN")
    )
    topo_faixa = _constante_do_kit(kit, "HEADER_BAND_TOP")
    base_faixa = _constante_do_kit(kit, "HEADER_BAND_BOTTOM")
    espaco = _constante_do_kit(kit, "ESPACO_TITULO_PX")
    limpo = texto.strip()
    alvo = largura_util * _constante_do_kit(kit, "TITLE_TARGET_WIDTH")
    fonte_largura = int(
        (alvo - max(0, len(limpo) - 1) * espaco) / _unidades_bebas(kit, limpo)
    )
    fonte_maxima = min(
        max(round(size * 1.12), _constante_do_kit(kit, "TITLE_MIN_FONT")), 110,
    )
    fonte = min(fonte_maxima, fonte_largura)
    fonte = max(34, min(fonte, int((base_faixa - topo_faixa) / 0.92)))
    altura_texto = fonte * 0.92
    topo = min(max(y, topo_faixa), base_faixa - altura_texto)
    base = (
        topo + altura_texto
        + _constante_do_kit(kit, "TITLE_UNDERLINE_GAP")
        + _constante_do_kit(kit, "TITLE_UNDERLINE_HEIGHT")
    )
    return topo, base


def test_kit_empilha_carimbo_abaixo_do_titulo_sem_sobreposicao():
    kit = KIT.read_text(encoding="utf-8")
    # Titulo "THE DOOR" em y=250: a caixa real (com sublinhado) chega a 379,2
    # px, nao a 360. A faixa 250..360 antiga deixava o carimbo em 376, por cima.
    _, base_titulo = _caixa_do_titulo(kit, "THE DOOR", size=110, y=250)
    assert base_titulo == pytest.approx(379.2, abs=0.2)
    assert _constante_do_kit(kit, "STAMP_STACK_TOP") >= base_titulo
    # Sem `abaixoDoTitulo`, o clamp antigo (base 360) cruzava o titulo.
    assert _constante_do_kit(kit, "STAMP_BAND_BOTTOM") + 16 < base_titulo
    assert "abaixoDoTitulo?: boolean;" in kit
    carimbo = kit[kit.index("export const ChalkStamp"):]
    trecho = carimbo[carimbo.index("const alturaTexto"):]
    trecho = trecho[:trecho.index("return (")]
    assert "abaixoDoTitulo" in trecho and "STAMP_STACK_TOP" in trecho
    # Sem titulo (modo deterministico), a faixa e o clamp antigos continuam.
    assert "STAMP_BAND_TOP = 250;" in kit
    assert "STAMP_BAND_BOTTOM = 360;" in kit


def test_tsx_do_llm_sem_abaixo_do_titulo_nao_cruza_a_caixa_do_titulo():
    kit = KIT.read_text(encoding="utf-8")
    topo_titulo, base_titulo = _caixa_do_titulo(kit, "THE DOOR", size=110, y=250)
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <KineticTitle title={\"THE DOOR\"} y={250} size={110} />\n"
        "    <ChalkStamp\n"
        "      text={\"NAO ABRA\"}\n"
        "      y={330}\n"
        "      width={900}\n"
        "      enterFrame={4}\n"
        "    />\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    assert "abaixoDoTitulo" not in tsx
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    carimbo = corrigido[corrigido.index("<ChalkStamp"):]
    carimbo = carimbo[: carimbo.index("/>")]
    # O pos-processador injeta a prop: o carimbo empilha abaixo do titulo.
    assert "abaixoDoTitulo={true}" in carimbo
    topo_carimbo = _constante_do_kit(kit, "STAMP_STACK_TOP")
    assert topo_carimbo >= base_titulo
    assert topo_titulo < base_titulo
    # Idempotente e sem titulo nao mexe.
    assert remotion_m4._injetar_abaixo_do_titulo(corrigido) == corrigido
    sem_titulo = tsx.replace(
        '    <KineticTitle title={"THE DOOR"} y={250} size={110} />\n', "",
    )
    assert "abaixoDoTitulo" not in remotion_m4._injetar_abaixo_do_titulo(sem_titulo)


def test_tsx_deterministico_empilha_carimbo_abaixo_do_titulo():
    # Titulo do ato no gancho e carimbo numa batida seguinte dentro da janela:
    # o gerador marca o carimbo para empilhar abaixo da caixa do titulo.
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 150, "paleta": "noir",
            "fundo_id": None, "titulo": "THE DOOR",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=60),
                _batida("a", inicio_frame=60, fim_frame=150, carimbo="NAO ABRA"),
            ],
        }],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], 150)
    assert "<KineticTitle" in tsx and "<ChalkStamp" in tsx
    carimbo = tsx[tsx.index("<ChalkStamp"):]
    carimbo = carimbo[: carimbo.index("/>")]
    assert "abaixoDoTitulo={true}" in carimbo


def test_tsx_do_llm_com_false_empilha_quando_o_titulo_esta_na_mesma_janela():
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Sequence from={0} durationInFrames={60}>\n"
        "      <KineticTitle title={\"THE DOOR\"} y={250} size={110} />\n"
        "      <ChalkStamp\n"
        "        text={\"NAO ABRA\"}\n"
        "        abaixoDoTitulo={false}\n"
        "        y={330}\n"
        "      />\n"
        "    </Sequence>\n"
        "    <Sequence from={60} durationInFrames={60}>\n"
        "      <ChalkStamp\n"
        "        text={\"FECHE\"}\n"
        "        y={330}\n"
        "      />\n"
        "    </Sequence>\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    carimbos = corrigido[corrigido.index("<ChalkStamp"):]
    primeiro = carimbos[: carimbos.index("/>")]
    resto = carimbos[carimbos.index("</Sequence>") :]
    segundo = resto[resto.index("<ChalkStamp") :]
    segundo = segundo[: segundo.index("/>")]
    # `={false}` com titulo na mesma janela vira `true`; a cena sem titulo
    # (janela seguinte) fica intacta.
    assert "abaixoDoTitulo={true}" in primeiro
    assert "abaixoDoTitulo" not in segundo


def test_tsx_do_llm_abaixo_do_titulo_aceita_espacos_e_prop_sozinha():
    # (a) Qualquer espaco vale: `={ false }`, ` = {false}` e a prop sozinha
    # (que ja vale true no kit; so a forma explicita `={false}` e corrigida).
    for tag, esperado in (
        ('<ChalkStamp text={"A"} abaixoDoTitulo={ false } y={330} />',
         "abaixoDoTitulo={true}"),
        ('<ChalkStamp text={"A"} abaixoDoTitulo = {false} y={330} />',
         "abaixoDoTitulo={true}"),
    ):
        assert esperado in remotion_m4._forcar_abaixo_do_titulo(tag)
    # Prosa da prop sozinha nao vira `={true}` duplicado.
    sozinha = '<ChalkStamp text={"A"} abaixoDoTitulo y={330} />'
    assert remotion_m4._forcar_abaixo_do_titulo(sozinha) == sozinha
    # E o pos-processador que injeta a prop usa a mesma tolerancia.
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <KineticTitle title={\"THE DOOR\"} y={250} />\n"
        "    <ChalkStamp\n"
        "      text={\"NAO ABRA\"}\n"
        "      abaixoDoTitulo = {false}\n"
        "      y={330}\n"
        "    />\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    assert "abaixoDoTitulo={true}" in corrigido
    assert "abaixoDoTitulo = {false}" not in corrigido


def test_tsx_do_llm_titulo_limitado_pelo_fim_da_sequence_pai():
    # (b) A janela do KineticTitle acaba no fim da Sequence pai (from +
    # durationInFrames, com offsets aninhados), nunca no hold declarado: o
    # carimbo da cena seguinte, sem titulo, NAO e deslocado.
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Sequence from={60} durationInFrames={60}>\n"
        "      <Sequence from={0} durationInFrames={30}>\n"
        "        <KineticTitle title={\"THE DOOR\"} y={250} holdFrames={600} />\n"
        "      </Sequence>\n"
        "    </Sequence>\n"
        "    <Sequence from={300} durationInFrames={90}>\n"
        "      <ChalkStamp\n"
        "        text={\"FECHE\"}\n"
        "        y={330}\n"
        "      />\n"
        "    </Sequence>\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    carimbo = corrigido[corrigido.index("<ChalkStamp"):]
    carimbo = carimbo[: carimbo.index("/>")]
    # Titulo visivel em 60..120 (fim da Sequence pai), cena do carimbo em
    # 300..390: sem sobreposicao, o carimbo fica como estava.
    assert "abaixoDoTitulo" not in carimbo


def test_tsx_do_llm_titulo_limitado_pelo_menor_fim_das_sequences_ancestrais():
    # (c) Titulo numa Sequence interna que termina DEPOIS da externa: a janela
    # acaba na externa (menor fim entre todas as ancestrais), e o carimbo da
    # cena seguinte nao desce.
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Sequence from={0} durationInFrames={60}>\n"
        "      <Sequence from={0} durationInFrames={600}>\n"
        "        <KineticTitle title={\"THE DOOR\"} y={250} holdFrames={600} />\n"
        "      </Sequence>\n"
        "    </Sequence>\n"
        "    <Sequence from={100} durationInFrames={90}>\n"
        "      <ChalkStamp\n"
        "        text={\"FECHE\"}\n"
        "        y={330}\n"
        "      />\n"
        "    </Sequence>\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    carimbo = corrigido[corrigido.index("<ChalkStamp"):]
    carimbo = carimbo[: carimbo.index("/>")]
    # Titulo visivel em 0..60 (fim da Sequence externa), carimbo em 100..190:
    # sem sobreposicao, o carimbo fica como estava.
    assert "abaixoDoTitulo" not in carimbo


def test_tsx_do_llm_aceita_espacos_em_from_e_duration():
    # (d) Espacos/quebras de linha em volta do `=` e das chaves nao podem
    # derrubar a leitura de `durationInFrames`: sem ela o fim da Sequence
    # externa some e o carimbo da cena seguinte (quadro 100) desceria.
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Sequence from = { 0 } durationInFrames = { 60 }>\n"
        "      <KineticTitle title={\"THE DOOR\"} y={250} holdFrames={600} />\n"
        "    </Sequence>\n"
        "    <Sequence from = { 100 }\n"
        "               durationInFrames = { 90 }>\n"
        "      <ChalkStamp\n"
        "        text={\"FECHE\"}\n"
        "        y={330}\n"
        "      />\n"
        "    </Sequence>\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    assert remotion_m4._atributo_numerico("<Sequence from = { 40 }>", "from") == 40
    assert remotion_m4._atributo_numerico(
        "<Sequence durationInFrames = { 60 }>", "durationInFrames",
    ) == 60
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    carimbo = corrigido[corrigido.index("<ChalkStamp"):]
    carimbo = carimbo[: carimbo.index("/>")]
    # Titulo visivel em 0..60, carimbo em 100..190: sem sobreposicao.
    assert "abaixoDoTitulo" not in carimbo


def test_tsx_do_llm_titulo_no_mesmo_frame_do_carimbo_empilha():
    # Contraponto: quando as janelas se tocam de verdade, o carimbo desce.
    tsx = (
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Sequence from={0} durationInFrames={300}>\n"
        "      <KineticTitle title={\"THE DOOR\"} y={250} holdFrames={600} />\n"
        "      <ChalkStamp text={\"NAO ABRA\"} y={330} />\n"
        "    </Sequence>\n"
        "  </AbsoluteFill>\n"
        ");\n"
    )
    corrigido = remotion_m4._injetar_abaixo_do_titulo(tsx)
    assert corrigido.count("abaixoDoTitulo={true}") == 1


# --- regra 6: flash ---------------------------------------------------------

def test_kit_e_montagem_limitam_o_flash():
    kit = KIT.read_text(encoding="utf-8")
    assert "export const FLASH_MAX_OPACITY = 0.6;" in kit
    assert "fullColorFrames?: number[]" in kit
    inicio = kit.index("export const ImpactFlash")
    fim = kit.index("export type CaptionCue")
    flash = kit[inicio:fim]
    assert "corteParaPreto ? 1 : FLASH_MAX_OPACITY" in flash
    assert 'corteParaPreto ? "#000000" : color' in flash

    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [
            {
                "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
                "fundo_id": None, "titulo": "A",
                "batidas": [_batida("a", inicio_frame=0, fim_frame=120)],
            },
            {
                "inicio_frame": 120, "fim_frame": 240, "paleta": "noir",
                "fundo_id": None, "titulo": "B",
                "batidas": [_batida("a", inicio_frame=120, fim_frame=240)],
            },
        ],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=240)
    assert "fullColorFrames={[120]}" in tsx


# --- regra 7: legenda presa a frase ---------------------------------------

def test_legenda_nunca_atravessa_fim_de_frase(tmp_path):
    srt = _srt(tmp_path, [
        (0.0, 1.0, "Fog on the water"),
        (1.01, 2.0, "Then you see her."),
        (2.01, 3.0, "She waits. She never"),
        (3.01, 4.0, "blinks!"),
    ])
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    for cue in cues:
        # nenhum . ! ? seguido de espaco dentro de um grupo
        assert not re.search(r"[.!?]\s", cue["text"]), cue["text"]
        assert cue["startFrame"] < cue["endFrame"]
    # as frases seguem presentes e na ordem
    assert "Fog on the water" in {c["text"] for c in cues}
    assert "Then you see her." in {c["text"] for c in cues}
    assert "She waits." in {c["text"] for c in cues}
    assert "She never blinks!" in {c["text"] for c in cues}
    # tempo total preservado e sem sobreposicao
    assert cues[0]["startFrame"] == 0
    assert cues[-1]["endFrame"] == int(round(4.0 * 30))
    for anterior, seguinte in zip(cues, cues[1:], strict=False):
        assert anterior["endFrame"] <= seguinte["startFrame"]


def test_pontuacao_do_roteiro_restaura_frase_do_srt(tmp_path):
    # TTS entrega "Fog on the water Then you" sem ponto; o roteiro tem a frase.
    srt = _srt(tmp_path, [
        (0.0, 1.0, "Fog on the"),
        (1.01, 2.0, "water Then you"),
    ])
    cues = remotion_m4.converter_srt_para_cues(
        srt, fps=30,
        texto_referencia="Fog on the water. Then you.",
    )
    textos = [c["text"] for c in cues]
    assert "Fog on the water." in textos
    assert not any(re.search(r"[.!?]\s", t) for t in textos)
    assert "Then you." in textos


def test_pontuacao_nao_e_alterada_quando_contagem_diverge(tmp_path):
    srt = _srt(tmp_path, [(0.0, 1.0, "one two three")])
    cues = remotion_m4.converter_srt_para_cues(
        srt, fps=30, texto_referencia="uma frase completamente diferente.",
    )
    assert cues[0]["text"] == "one two three"


def test_legenda_nao_emenda_duas_frases_curtas(tmp_path):
    srt = _srt(tmp_path, [
        (0.0, 1.0, "Run."),
        (1.01, 2.0, "Hide now."),
    ])
    cues = remotion_m4.converter_srt_para_cues(srt, fps=30)
    assert [c["text"] for c in cues] == ["Run.", "Hide now."]


# --- regra 3: limpeza de alfa dos recortes --------------------------------

def _sujeito_com_furo(destino: Path, tamanho: int = 120) -> None:
    img = Image.new("RGB", (tamanho, tamanho), (255, 255, 255))
    for x in range(20, tamanho - 20):
        for y in range(20, tamanho - 20):
            img.putpixel((x, y), (25, 15, 10))
    # furo branco interno: a regra manda fechar (fica opaco, nao vaza)
    for x in range(55, 65):
        for y in range(55, 65):
            img.putpixel((x, y), (255, 255, 255))
    img.save(destino)


def test_limpeza_de_alfa_erode_e_suaviza():
    mascara = Image.new("L", (60, 60), 0)
    for x in range(10, 50):
        for y in range(10, 50):
            mascara.putpixel((x, y), 255)
    limpa = remotion_m4._limpar_mascara_alfa(mascara)
    antes = sum(mascara.tobytes())
    depois = sum(limpa.tobytes())
    assert depois < antes, "erosao de 1 px deveria encolher a mascara"
    alfas = set(limpa.tobytes())
    # a suavizacao produz bordas intermediarias (nao so 0/255)
    assert any(0 < v < 255 for v in alfas)


def test_recortar_sticker_fecha_furo_e_contorno_de_6px(tmp_path):
    origem = tmp_path / "bruto.png"
    destino = tmp_path / "sticker.png"
    _sujeito_com_furo(origem)

    remotion_m4.recortar_sticker(origem, destino, borda_px=6)
    with Image.open(destino) as im:
        rgba = im.convert("RGBA")
        largura, altura = rgba.size
        meio = altura // 2
        # o furo interno virou opaco (fechado)
        assert rgba.getpixel((largura // 2, meio))[3] == 255
        # contorno unico em torno do sujeito, cor clara uniforme
        linha = [rgba.getpixel((x, meio)) for x in range(largura)]
    contorno = [
        p for p in linha
        if p[3] >= 240 and min(p[:3]) >= 230 and max(p[:3]) - min(p[:3]) <= 20
    ]
    assert contorno, "contorno off-white ausente"
    # a banda clara e fina (~6 px), nunca os 16 px do contorno antigo
    opacos = [i for i, p in enumerate(linha) if p[3] > 128]
    escuros = [i for i, p in enumerate(linha) if p[:3] == (25, 15, 10)]
    grossura = escuros[0] - opacos[0]
    assert 1 <= grossura <= 12, f"contorno com {grossura} px"


# --- regra 8: easing --------------------------------------------------------

def test_kit_usa_easing_e_nenhuma_animacao_linear():
    kit = KIT.read_text(encoding="utf-8")
    assert 'from "remotion"' in kit and "Easing" in kit
    assert "Easing.linear" not in kit and 'type="linear"' not in kit
    # entradas principais por spring/bezier
    assert "spring({" in kit
    assert kit.count("easing: Easing") >= 8


def test_tsx_deterministico_entrega_camadas_coerentes():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
            "fundo_id": None, "titulo": "A",
            "batidas": [_batida(
                "a", inicio_frame=0, fim_frame=120,
                documento="CASE — quote / sub", grafico={"tipo": "mapa"},
            )],
        }],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=120)
    # regra 5: no maximo um cartao/grafico por batida (grafico vence)
    assert tsx.count("<ExplainerGraphic") == 1
    assert "<DocumentCard" not in tsx
    # regra 1: o recorte recebe height explicito para o clamp vertical
    assert "height={" in tsx


# --- regra 9: escala de heroi e profundidade da dupla ----------------------

def _plano_um_ato(batidas: list[dict]) -> dict:
    return {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 240, "paleta": "noir",
            "fundo_id": None, "titulo": "", "batidas": batidas,
        }],
    }


def test_heroi_ocupa_de_55_a_98_por_cento_da_altura_do_palco():
    faixa = remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO
    dimensoes = {"a": (512, 640), "b": (512, 512)}
    casos = [
        _batida("a", composicao="solo_close"),
        _batida("a", composicao="entrada_lateral", entrada="slide"),
        _batida("a", ["b"], composicao="lado_a_lado"),
        _batida("a", ["b"], composicao="objeto_frente"),
        _batida("a", ["b", "a"], composicao="trio"),
        _batida("a", composicao="solo_close", escala="apoio"),
    ]
    for batida in casos:
        stickers = remotion_m4._layout_batida(
            batida, {"a": "assets/a.png", "b": "assets/b.png"},
            indice_global=0, eh_fecho=False, dimensoes=dimensoes,
        )
        principal = stickers[0]
        fracao = principal["height"] / faixa
        assert 0.55 - 1e-9 <= fracao <= 0.98 + 1e-9, (
            f"heroi em {fracao:.2f} do palco ({batida['composicao']})"
        )
    # com um asset tipico a area coberta pelo heroi passa do piso de 0,30
    stickers = remotion_m4._layout_batida(
        _batida("a", composicao="solo_close"), {"a": "assets/a.png"},
        indice_global=0, eh_fecho=False, dimensoes={"a": (800, 1000)},
    )
    assert remotion_m4._ocupacao_palco(stickers) >= 0.30


def test_dupla_tem_profundidade_segundo_plano_menor_mais_alto_e_apagado():
    dimensoes = {"a": (512, 640), "b": (512, 640)}
    stickers = remotion_m4._layout_batida(
        _batida("a", ["b"], composicao="lado_a_lado"),
        {"a": "assets/a.png", "b": "assets/b.png"},
        indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    principal, segundo = stickers[0], stickers[1]
    assert segundo["height"] < principal["height"] * 0.8
    # "mais alto" na tela = centro com y menor
    assert segundo["y"] < principal["y"]
    assert segundo.get("background") is True
    assert segundo.get("blurPx", 0) >= 1.5
    assert segundo.get("darken", 1) < 1


# --- regra 12: cartao na maior regiao livre, ou fora ----------------------

def test_cartao_vai_para_regiao_livre_sem_cobrir_recorte():
    dimensoes = {"a": (512, 640), "b": (512, 640)}
    stickers = remotion_m4._layout_batida(
        _batida("a", ["b"], composicao="lado_a_lado", documento="CASE — quote"),
        {"a": "assets/a.png", "b": "assets/b.png"},
        indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    regiao = remotion_m4._maior_regiao_livre(stickers, 620, 250)
    assert regiao is not None
    x_card, y_card = regiao
    cartao = remotion_m4._caixa_elemento(x_card, y_card, 620, 250)
    for sticker in stickers:
        caixa = remotion_m4._caixa_elemento(
            sticker["x"], sticker["y"], sticker["width"], sticker["height"],
        )
        assert remotion_m4._sobreposicao_fracao(cartao, caixa) == 0.0


def test_cartao_omitido_quando_palco_nao_tem_regiao_livre(monkeypatch):
    plano = _plano_um_ato([
        _batida("a", documento="CASE — the quote / sub"),
    ])
    # Sem regiao livre, nem cartao nem grafico entram (regra 12).
    # A composicao deterministica mora em `remotion_tsx` (split da staging);
    # o patch tem que mirar quem chama a funcao.
    monkeypatch.setattr(
        remotion_m4.remotion_tsx, "_maior_regiao_livre", lambda *a, **k: None,
    )
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=240)
    assert "<DocumentCard" not in tsx
    assert "<CutoutSticker" in tsx


def test_maior_regiao_livre_devolve_none_quando_recorte_cobre_o_palco():
    cobertura = [{
        "_id": "x",
        "x": remotion_m4.WIDTH / 2,
        "y": (remotion_m4.FAIXA_PALCO_TOPO + remotion_m4.FAIXA_PALCO_BASE) / 2,
        "width": remotion_m4.WIDTH - 2 * remotion_m4.MARGEM_X_RECORTE,
        "height": remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO,
    }]
    assert remotion_m4._maior_regiao_livre(cobertura, 620, 300) is None


# --- regra 10: continuidade do recorte entre batidas ----------------------

CUTOUT_RE = re.compile(r"<CutoutSticker\n(.*?)\n\s*/>", re.S)


def _campos_cutout(bloco: str) -> dict[str, float]:
    campos = {}
    for nome in ("x", "y", "width", "height"):
        achado = re.search(rf"\b{nome}=\{{(-?[\d.]+)\}}", bloco)
        assert achado, f"{nome} ausente no CutoutSticker"
        campos[nome] = float(achado.group(1))
    return campos


def test_recorte_que_continua_anima_com_flip_em_vez_de_cortar():
    primeiro = _batida(
        "a", inicio_frame=0, fim_frame=120,
        composicao="entrada_lateral", entrada="slide",
    )
    segundo = _batida(
        "a", inicio_frame=120, fim_frame=240, composicao="solo_close",
    )
    # terceira batida so para a segunda nao ser o fecho (o fecho repete o
    # enquadramento do primeiro plano e nao faz FLIP)
    terceiro = _batida(
        "a", inicio_frame=240, fim_frame=360, composicao="solo_close",
    )
    plano = _plano_um_ato([primeiro, segundo, terceiro])
    plano["atos"][0]["fim_frame"] = 360
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=360)
    blocos = CUTOUT_RE.findall(tsx)
    assert len(blocos) == 3
    antes = _campos_cutout(blocos[0])
    assert "continuous={true}" not in blocos[0]
    assert "continuous={true}" in blocos[1]
    assert f"fromX={{{antes['x']:.0f}}}" in blocos[1] or (
        f"fromX={{{antes['x']}}}" in blocos[1]
    )
    assert f"fromWidth={{{antes['width']:.0f}}}" in blocos[1] or (
        f"fromWidth={{{antes['width']}}}" in blocos[1]
    )
    # valores numericos do FLIP batem com a caixa anterior
    for campo in ("x", "y", "width", "height"):
        achado = re.search(rf"from{campo.capitalize()}=\{{(-?[\d.]+)\}}", blocos[1])
        assert achado and float(achado.group(1)) == antes[campo]


def test_mesmo_recorte_entrando_na_dupla_anima_com_flip_sem_corte():
    # Regressao do FLIP (commit f2a1be9): mesmo recorte sem reenquadro
    # intermediario entrando numa composicao em dupla (848 -> 692 px) anima
    # a partir da caixa do ultimo trecho exibido. Nao e corte e nao entra no
    # registro.
    primeiro = _batida(
        "a", inicio_frame=0, fim_frame=120,
        composicao="entrada_lateral", entrada="slide",
    )
    segundo = _batida(
        "a", inicio_frame=120, fim_frame=240, composicao="lado_a_lado",
    )
    terceiro = _batida(
        "a", inicio_frame=240, fim_frame=360, composicao="solo_close",
    )
    plano = _plano_um_ato([primeiro, segundo, terceiro])
    plano["atos"][0]["fim_frame"] = 360
    registro: list[dict] = []
    tsx = remotion_m4.gerar_tsx_deterministico(
        plano, [], total_frames=360, registro_cortes=registro,
    )
    blocos = CUTOUT_RE.findall(tsx)
    assert round(_campos_cutout(blocos[0])["width"]) == 848
    assert round(_campos_cutout(blocos[1])["width"]) == 692
    assert "continuous={true}" in blocos[1]
    assert "fromWidth={848}" in blocos[1]
    assert 120 not in [c["frame"] for c in registro], "FLIP virou corte"


def test_fecho_repete_a_composicao_do_primeiro_plano():
    primeiro = _batida(
        "a", inicio_frame=0, fim_frame=120,
        composicao="entrada_lateral", entrada="slide",
    )
    fecho = _batida(
        "a", inicio_frame=120, fim_frame=240,
        composicao="solo_close", entrada="zoom",
    )
    plano = _plano_um_ato([primeiro, fecho])
    plano["atos"][0]["fim_frame"] = 240
    tsx = remotion_m4.gerar_tsx_deterministico(
        plano, [], total_frames=240,
    )
    blocos = CUTOUT_RE.findall(tsx)
    assert _campos_cutout(blocos[0]) == _campos_cutout(blocos[-1])


def test_fecho_da_ameaca_nao_e_trocado_pelo_protagonista_nem_por_punch():
    # Protagonista abre o video; a revelacao da ameaca (close_rosto) fecha o
    # plano. Legendas disparam reenquadramento/punch ate a ultima batida.
    plano = {
        "recortes": [
            {"id": "p", "ameaca": False},
            {"id": "t", "ameaca": True, "pose": "close_rosto"},
        ],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 240, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("p", inicio_frame=0, fim_frame=120),
                _batida(
                    "t", inicio_frame=120, fim_frame=240,
                    composicao="solo_close", entrada="zoom",
                ),
            ],
        }],
    }
    assets = [
        {"id": "p", "kind": "cutout", "file": "assets/p.png", "w": 512, "h": 640},
        {"id": "t", "kind": "cutout", "file": "assets/t.png", "w": 512, "h": 640},
    ]
    captions = [{"words": _palavras_por_segundo(0, 240)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, 240, captions)
    blocos = CUTOUT_RE.findall(tsx)
    # O ultimo trecho (fecho) continua sendo o recorte da ameaca, nao o
    # protagonista da abertura, e nao foi reenquadrado por punch.
    assert 'src={"assets/t.png"}' in blocos[-1]
    assert 'src={"assets/p.png"}' not in blocos[-1]
    assert "reframe={true}" not in blocos[-1]


def test_nenhuma_batida_fica_sem_recorte_por_mais_de_12_quadros():
    batidas = [
        _batida("a", inicio_frame=0, fim_frame=60),
        _batida("a", inicio_frame=60, fim_frame=140, composicao="lado_a_lado", apoio=["b"]),
        _batida("a", inicio_frame=140, fim_frame=240, composicao="entrada_lateral"),
    ]
    plano = _plano_um_ato(batidas)
    plano["recortes"].append({"id": "b", "ameaca": False})
    assets = [
        {"id": "a", "kind": "cutout", "file": "assets/a.png", "w": 512, "h": 640},
        {"id": "b", "kind": "cutout", "file": "assets/b.png", "w": 512, "h": 640},
    ]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=240)
    # todo trecho do plano com recorte emite pelo menos um cutout visivel
    sequencias = re.findall(
        r"<Sequence from=\{\d+\} durationInFrames=\{\d+\}>(.*?)</Sequence>",
        tsx, re.S,
    )
    com_recorte = [s for s in sequencias if "<CutoutSticker" in s]
    assert len(com_recorte) == len(batidas)
    # as entradas nunca comecam depois do quadro 0 da batida (sem buraco de fundo)
    assert len(re.findall(r"enterFrame=\{0\}", tsx)) >= len(batidas)
    # nenhuma entrada comeca fora da tela: o deslocamento e limitado pela
    # folga real entre a caixa e a borda (regra 1)
    kit = KIT.read_text(encoding="utf-8")
    assert "folgaEsq" in kit and "Math.min(180, folgaEsq)" in kit
    assert "folgaDir" in kit and "Math.min(180, folgaDir)" in kit


# --- regra 13: titulo em uma linha e entrada por mascara ------------------

def test_titulo_uma_linha_com_fonte_ajustada_e_mascara():
    kit = KIT.read_text(encoding="utf-8")
    assert "TITLE_TARGET_WIDTH = 0.72" in kit
    assert "TITLE_MIN_FONT = 44" in kit
    assert "Duas linhas so quando a fonte de uma linha fica abaixo do minimo" in kit
    inicio = kit.index("export function faixaDoTitulo")
    fim = kit.index("/** Legenda dentro da faixa dela")
    funcao = kit[inicio:fim]
    assert "larguraAlvo = largura * TITLE_TARGET_WIDTH" in funcao
    assert "fontSize < TITLE_MIN_FONT" in funcao
    # entrada por revelacao de baixo para cima, nao por fade
    titulo = kit[kit.index("export const KineticTitle"):kit.index("export const DocumentCard")]
    assert "clipPath" in titulo and "alturaRevelada" in titulo
    assert "opacity: p * (1 - saida)" not in titulo


# --- regra 11: fundo desfocado, camera e impacto curto --------------------

def test_kit_aplica_profundidade_camera_e_impacto_de_6_quadros():
    kit = KIT.read_text(encoding="utf-8")
    assert "blur(${BG_BLUR_PX}px)" in kit
    assert "const BG_BLUR_PX = 3;" in kit
    assert "CAMERA_ZOOM_MAX = 1.04" in kit
    assert "BG_ZOOM_MAX = 1.02" in kit
    assert "dt <= 6" in kit
    assert "drop-shadow(0 0 16px rgba(201,42,42,0.34))" in kit
    plano = _plano_um_ato([_batida("a", inicio_frame=0, fim_frame=120)])
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=120)
    assert "cameraFrames={240}" in tsx
    assert "cameraStart={0}" in tsx


# --- regra 14: legenda sem pilula, com fundo vermelho deslizante ----------

def test_legenda_sem_pilula_e_destaque_deslizante():
    kit = KIT.read_text(encoding="utf-8")
    assert "rgba(8,8,12,0.84)" not in kit
    assert "WebkitTextStroke" in kit
    assert "palavraAtiva" in kit
    # a caixa mede a palavra inteira no layout e desliza; nunca scaleX parcial
    assert "getBoundingClientRect()" in kit
    assert "palavrasTempo" in kit
    assert "scaleX(" not in kit
    legenda = kit[kit.index("export const SyncedCaptions"):]
    assert "borderRadius: 12" not in legenda
    assert "backgroundColor: \"rgba(8,8,12,0.84)\"" not in legenda


# --- regra 15: abertura morfologica na metade de baixo --------------------

def test_abertura_corta_escorrido_fino_sem_apagar_o_corpo():
    mascara = Image.new("L", (160, 160), 0)
    # corpo largo na parte de cima
    for x in range(40, 120):
        for y in range(20, 100):
            mascara.putpixel((x, y), 255)
    # escorrido fino (5 px de largura) descendo pela metade de baixo
    for x in range(78, 83):
        for y in range(100, 155):
            mascara.putpixel((x, y), 255)
    assert mascara.getpixel((80, 140)) == 255
    aberta = remotion_m4._abertura_metade_inferior(mascara, largura_px=6)
    # o escorrido some e o corpo continua
    assert aberta.getpixel((80, 140)) == 0
    assert aberta.getpixel((80, 60)) == 255
    # a limpeza de alfa usa a abertura antes do blur/contorno
    kit_py = Path(remotion_m4.__file__).read_text(encoding="utf-8")
    inicio = kit_py.index("def _limpar_mascara_alfa")
    fim = kit_py.index("def recortar_sticker")
    assert "_abertura_metade_inferior" in kit_py[inicio:fim]
    assert "_remover_ilhas_alfa" in kit_py[inicio:fim]


def test_ilhas_soltas_da_mascara_somem():
    mascara = Image.new("L", (200, 200), 0)
    for x in range(20, 160):
        for y in range(20, 160):
            mascara.putpixel((x, y), 255)
    # ilha solta de 12x12 px, como os pingos que sobram na borda
    for x in range(182, 194):
        for y in range(182, 194):
            mascara.putpixel((x, y), 255)
    limpa = remotion_m4._remover_ilhas_alfa(mascara)
    assert limpa.getpixel((188, 188)) == 0
    assert limpa.getpixel((80, 80)) == 255


# --- rodada 3: tempos por palavra do ASS ------------------------------------

def _ass(tmp_path: Path, falas: list[tuple[float, float, str]]) -> str:
    def _ts(segundos: float) -> str:
        total_cs = int(round(segundos * 100))
        h, resto = divmod(total_cs, 360000)
        m, resto = divmod(resto, 6000)
        s, cs = divmod(resto, 100)
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

    linhas = [
        "[Script Info]",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "[Events]",
        "Format: Layer, Start, End, Style, Text",
    ]
    linhas += [
        f"Dialogue: 0,{_ts(ini)},{_ts(fim)},TikTok,{texto}"
        for ini, fim, texto in falas
    ]
    caminho = tmp_path / "legendas.ass"
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return str(caminho)


def test_ass_por_palavra_define_inicio_no_quadro_mais_proximo(tmp_path):
    srt = _srt(tmp_path, [(0.0, 1.0, "hello brave world")])
    ass = _ass(tmp_path, [
        (0.0, 1.0, r"{\q2}{\k20}hello{\k1} {\k30}brave{\k2} {\k47}world"),
    ])
    cues = remotion_m4.converter_srt_para_cues(
        srt, fps=30, texto_referencia="hello brave world.", ass_path=ass,
    )
    assert len(cues) == 1
    cue = cues[0]
    palavras = cue["words"]
    assert [p["text"] for p in palavras] == ["hello", "brave", "world."]
    # 0.00 s, 0.21 s e 0.53 s do ASS em 30 fps
    for palavra, segundos in zip(palavras, (0.0, 0.21, 0.53), strict=True):
        assert abs(palavra["startFrame"] - round(segundos * 30)) <= 1
    # a caixa so troca de palavra quando a anterior termina
    for anterior, seguinte in zip(palavras, palavras[1:], strict=False):
        assert anterior["endFrame"] <= seguinte["startFrame"]


def test_ass_sem_karaoke_ou_contagem_divergente_cai_no_srt(tmp_path):
    srt = _srt(tmp_path, [(0.0, 1.0, "hello brave world")])
    ass = _ass(tmp_path, [(0.0, 1.0, r"{\q2}{\k20}hello {\k80}different")])
    cues = remotion_m4.converter_srt_para_cues(
        srt, fps=30, texto_referencia="hello brave world.", ass_path=ass,
    )
    assert cues and "words" not in cues[0]
    assert cues[0]["text"] == "hello brave world."


def test_kit_desliza_caixa_da_palavra_inteira_sem_scale_parcial():
    kit = KIT.read_text(encoding="utf-8")
    legenda = kit[kit.index("export const SyncedCaptions"):]
    # a caixa unica e medida pela palavra real e desliza entre as duas
    assert "data-palavra" in legenda
    assert "getBoundingClientRect()" in legenda
    assert "anterior.width + (atual.width - anterior.width) * p" in legenda
    assert "scaleX(" not in legenda


# --- rodada 3: margem real do recorte (rotacao + zoom) ----------------------

def test_caixa_real_do_recorte_respeita_24px_com_rotacao_e_zoom():
    dimensoes = {"a": (512, 640), "b": (512, 512), "c": (500, 900)}
    casos = [
        _batida("a", composicao="solo_close"),
        _batida("a", composicao="entrada_lateral"),
        _batida("a", ["b"], composicao="lado_a_lado"),
        _batida("a", ["b"], composicao="objeto_frente"),
        _batida("a", ["b", "c"], composicao="trio"),
    ]
    import math as _math

    for batida in casos:
        stickers = remotion_m4._layout_batida(
            batida, {"a": "assets/a.png", "b": "assets/b.png", "c": "assets/c.png"},
            indice_global=0, eh_fecho=False, dimensoes=dimensoes,
        )
        for sticker in stickers:
            rad = _math.radians(abs(sticker["rotateDeg"]) + 1.6)
            bbox = (
                sticker["width"] * _math.cos(rad)
                + sticker["height"] * _math.sin(rad)
            ) * remotion_m4.CAMERA_ZOOM_MAX
            centro = min(
                max(sticker["x"], remotion_m4.MARGEM_X_RECORTE + bbox / 2),
                remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE - bbox / 2,
            )
            esquerda = centro - bbox / 2
            direita = centro + bbox / 2
            assert esquerda >= remotion_m4.MARGEM_X_RECORTE - 0.51
            assert direita <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE + 0.51
    # a entrada lateral nao comeca fora da tela: anda so a folga disponivel
    kit = KIT.read_text(encoding="utf-8")
    assert "Math.min(180, folgaEsq)" in kit and "Math.min(180, folgaDir)" in kit


# --- rodada 3: titulo preenche 60-80% com a medida da BebasNeue ------------

def test_titulo_preenche_de_60_a_80_por_cento_da_largura_util():
    import re as _re

    kit = KIT.read_text(encoding="utf-8")
    assert "const LETRA_BEBAS" in kit and "unidadesBebas" in kit
    titulo_kit = kit[kit.index("export function faixaDoTitulo"):kit.index("/** Legenda dentro da faixa dela")]
    assert "fator = 0.62" not in titulo_kit
    bloco = kit[kit.index("const LETRA_BEBAS"):kit.index("const ESPACO_TITULO_PX")]
    tabela = {
        chave: float(valor)
        for chave, valor in _re.findall(r'"?([A-Z0-9 .,:;!?—\'-])"?:\s*([0-9.]+)', bloco)
    }
    assert abs(tabela["T"] - 0.364) < 1e-6

    def _largura(texto: str, fonte: int) -> float:
        unidades = sum(tabela.get(c, 0.40) for c in texto.upper())
        return unidades * fonte + max(0, len(texto) - 1) * 6

    largura_util = 952
    alvo = largura_util * 0.72
    for titulo, _tamanho in (
        ("THE WASHERWOMAN", 110),
        ("FOR THE NEXT DEATH", 96),
        ("WET CLOTH ON STONE", 84),
    ):
        espacos = (len(titulo) - 1) * 6
        unidades = sum(tabela.get(c, 0.40) for c in titulo)
        fonte = min(110, int((alvo - espacos) // unidades))
        fracao = _largura(titulo, fonte) / largura_util
        assert 0.60 <= fracao <= 0.80, f"{titulo}: {fracao:.3f}"


# --- rodada 3: textura de papel e cartoes de papel/ink --------------------

def test_ato_paper_sem_fundo_ganha_textura_procedural():
    kit = KIT.read_text(encoding="utf-8")
    assert "const PaperGrain" in kit
    assert "feTurbulence" in kit
    assert "hachura-" in kit
    assert "papelProcedural = palette === \"paper\" && !bgImage" in kit
    assert "{papelProcedural && (" in kit
    assert "{rings && !papelProcedural && (" in kit


def test_cartoes_viram_papel_envelhecido_com_carimbo_e_tinta():
    kit = KIT.read_text(encoding="utf-8")
    assert "const CardPaper" in kit
    assert kit.count("<CardPaper />") >= 2
    assert 'backgroundColor: "#E9DDC2"' in kit
    assert 'color: "#A22222"' in kit or "accentColor = \"#A22222\"" in kit
    # bussola desenhada a traco de tinta, sem widget arredondado
    grafico = kit[kit.index("export const ExplainerGraphic"):kit.index("export const ImpactFlash")]
    assert "tipo === \"mapa\"" in grafico
    assert "rotate(18 110 106)" in grafico
    assert "borderRadius: 14" not in grafico
    assert "borderRadius: 2" in grafico
    # cartao de documento tambem tem papel e rotacao leve
    documento = kit[kit.index("export const DocumentCard"):kit.index("export const EvidenceTag")]
    assert "rotate(${inclinacao}deg)" in documento
    assert "CardPaper" in documento


# --- rodada 3: fecho com recorte e composicao do primeiro plano -----------

def test_fecho_ultimo_plano_tem_recorte_e_mesma_composicao():
    primeiro = _batida(
        "a", inicio_frame=0, fim_frame=120,
        composicao="entrada_lateral", entrada="slide",
    )
    fecho = _batida(
        "b", inicio_frame=120, fim_frame=240,
        composicao="solo_close", entrada="zoom",
    )
    plano = _plano_um_ato([primeiro, fecho])
    plano["recortes"].append({"id": "b", "ameaca": False})
    assets = [
        {"id": "a", "kind": "cutout", "file": "assets/a.png", "w": 512, "h": 640},
        {"id": "b", "kind": "cutout", "file": "assets/b.png", "w": 512, "h": 640},
    ]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=240)
    blocos = CUTOUT_RE.findall(tsx)
    assert len(blocos) == 2
    # o fecho tem recorte e repete enquadramento/entrada do primeiro plano
    assert _campos_cutout(blocos[-1]) == _campos_cutout(blocos[0])
    despacho = remotion_m4._from_para_entrada("slide", 0, "entrada_lateral")
    assert f'from="{despacho}"' in blocos[-1]


# --- rodada 4: fundo sem moldura, cartao com conteudo, papel visivel --------


def test_fundo_cobre_o_quadro_apesar_do_blur_e_da_camera():
    kit = KIT.read_text(encoding="utf-8")
    blur = int(re.search(r"const BG_BLUR_PX = (\d+);", kit).group(1))
    margem = int(
        re.search(
            r"const BG_MARGEM_PX = Math\.ceil\(BG_BLUR_PX \* 3\) \+ (\d+);",
            kit,
        ).group(1)
    )
    # o fringe do blur chega a ~3 sigma; a margem tem de ser maior que ele
    assert blur >= 2 and blur <= 4
    assert margem >= 3 * blur
    # o fundo e desenhado num retangulo maior que o quadro, com clip
    fundo = kit[kit.index("{bgImage && ("):kit.index("{rings && !papelProcedural && (")]
    assert "inset: `-${BG_MARGEM_PX}px`" in fundo
    assert 'overflow: "hidden"' in fundo
    assert "Math.max(1, bgScale)" in fundo
    assert "blur(${BG_BLUR_PX}px)" in fundo


def test_cartao_sem_conteudo_visivel_nao_entra():
    kit = KIT.read_text(encoding="utf-8")
    grafico = kit[kit.index("export const ExplainerGraphic"):kit.index("export const ImpactFlash")]
    # o valor do grafico de linha do tempo e desenhado (era o cartao vazio do
    # "Fog on the water.")
    assert 'tipo === "linha_do_tempo"' in grafico
    assert "fill={accentColor}" in grafico and "fontSize={52}" in grafico
    assert "Boolean(textoValor) || rotulos.some((r) => String(r).trim())" in grafico
    assert "if (!temConteudo) return null;" in grafico
    documento = kit[kit.index("export const DocumentCard"):kit.index("export const EvidenceTag")]
    assert "if (!label.trim() && !quote.trim()) return null;" in documento


def test_ato_paper_textura_visivel_e_sem_moldura():
    kit = KIT.read_text(encoding="utf-8")
    papel = kit[kit.index("const PaperGrain"):kit.index("export const Stage")]
    # a moldura uniforme de 90 px (borda escura) saiu
    assert 'strokeWidth="90"' not in papel
    assert "strokeWidth=\"90\"" not in kit
    # grao, fibra, hachura e manchas fortes o bastante para 1080x1920
    assert "filter={`url(#grao-${uid})`}" in papel
    assert "opacity={Math.min(1, opacity)}" in papel
    assert "filter={`url(#fibra-${uid})`}" in papel
    assert 'stroke="rgba(236,222,192,0.3)"' in papel
    assert "rgba(214,190,150,0.20)" in papel
    # marcas de tinta irregulares nas bordas, sem retangulo fechado
    assert papel.count("strokeLinecap=\"round\"") >= 1
    assert "<path" in papel


def test_caixa_da_legenda_chega_em_tres_quadros_e_para():
    kit = KIT.read_text(encoding="utf-8")
    assert "const CAPTION_SLIDE_FRAMES = 3;" in kit
    legenda = kit[kit.index("export const SyncedCaptions"):]
    assert "quadrosNaPalavra / CAPTION_SLIDE_FRAMES" in legenda
    assert "1 - Math.pow(1 - t, 3)" in legenda
    # o spring antigo levava ~15 quadros e deixava a caixa entre duas palavras
    assert "config: { damping: 26, stiffness: 380, mass: 0.45 }" not in legenda

    def progresso(quadros: int) -> float:
        t = min(1.0, max(0.0, quadros / 3))
        return 1 - (1 - t) ** 3

    assert progresso(0) == 0
    assert progresso(3) == 1 and progresso(4) == 1 and progresso(30) == 1


# --- rodada 4 (A-E): ato paper com cenario, cartao, heroi, loop e titulo ----

def _plano_paper_entre_noir() -> dict:
    return {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [
            {
                "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
                "fundo_id": "stream", "titulo": "A",
                "batidas": [_batida("a", inicio_frame=0, fim_frame=120)],
            },
            {
                "inicio_frame": 120, "fim_frame": 240, "paleta": "paper",
                "fundo_id": None, "titulo": "B",
                "batidas": [_batida("a", inicio_frame=120, fim_frame=240)],
            },
        ],
    }


def test_ato_paper_sem_fundo_reaproveita_o_bg_do_vizinho():
    plano = _plano_paper_entre_noir()
    assets = [
        {"id": "a", "kind": "cutout", "file": "assets/a.png", "w": 512, "h": 640},
        {"id": "stream", "kind": "bg", "file": "assets/stream.png", "w": 768, "h": 1344},
    ]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=240)
    ato_paper = tsx.split('<Stage palette="paper"')[1].split("</Stage>")[0]
    assert 'bgImage={"assets/stream.png"}' in ato_paper
    # o fundo reaproveitado nao acende os aneis procedurais
    assert "rings" not in tsx.split('<Stage palette="paper"')[1].split(">")[0]


def test_kit_trata_o_fundo_reaproveitado_como_papel_e_grao_por_cima():
    kit = KIT.read_text(encoding="utf-8")
    stage = kit[kit.index("export const Stage"):kit.index("export const CutoutSticker")]
    assert "sepia(0.62)" in stage and "saturate(0.5)" in stage
    # Rodada 9: o papel escurece mais no corte de camera do fundo.
    assert "brightness(" in stage and "0.56" in stage and "0.7" in stage
    assert "{papel && <PaperGrain opacity={papelProcedural ? 1 : 0.85} />}" in stage
    # grao/vinheta depois da imagem de fundo, na ordem do palco
    assert stage.index("{bgImage && (") < stage.index("{papel && <PaperGrain")


def test_heroi_solo_usa_o_bbox_do_alfa_para_atingir_55_por_cento():
    plano = _plano_um_ato([_batida("a", composicao="solo_close")])
    # PNG 800x1000 com o sujeito ocupando 85% da altura (borda transparente)
    assets = [{
        "id": "a", "kind": "cutout", "file": "assets/a.png", "w": 800, "h": 1000,
        "bbox_alpha": [0, 75, 800, 925],
    }]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=240)
    bloco = CUTOUT_RE.findall(tsx)[0]
    caixa = _campos_cutout(bloco)
    faixa = remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO
    fracao_alfa = (925 - 75) / 1000
    # a caixa cresce para o desenho (bbox do alfa) cumprir o piso de heroi
    assert caixa["height"] * fracao_alfa >= 0.55 * faixa - 1e-6
    # e a caixa real nao invade a margem de 24 px
    assert caixa["width"] <= remotion_m4.WIDTH - 2 * remotion_m4.MARGEM_X_RECORTE
    assert caixa["x"] - caixa["width"] / 2 >= remotion_m4.MARGEM_X_RECORTE - 1e-6
    assert caixa["x"] + caixa["width"] / 2 <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE + 1e-6


def test_png_com_muita_borda_transparente_ainda_rende_heroi_de_55_por_cento(tmp_path):
    # PNG 900x1200 com o desenho so no miolo: a borda transparente e enorme.
    from PIL import ImageDraw

    caminho = tmp_path / "a.png"
    img = Image.new("RGBA", (900, 1200), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(img)
    desenho.ellipse((250, 300, 650, 900), fill=(200, 200, 200, 255))
    img.save(caminho)
    bbox = Image.open(caminho).convert("RGBA").getchannel("A").getbbox()
    assert bbox == (250, 300, 651, 901), bbox

    plano = _plano_um_ato([_batida("a", composicao="solo_close")])
    assets = [{
        "id": "a", "kind": "cutout", "file": "assets/a.png", "w": 900, "h": 1200,
        "bbox_alpha": list(bbox),
    }]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=240)
    bloco = CUTOUT_RE.findall(tsx)[0]
    caixa = _campos_cutout(bloco)
    faixa = remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO
    # a caixa entregue ao kit ja e a altura visivel do desenho
    assert caixa["height"] / faixa >= 0.55 - 1e-6
    assert caixa["height"] / faixa <= remotion_m4.FRACAO_HERO_MAX + 1e-6
    # o bbox do alfa vai junto: o kit infla o PNG para tras da caixa visivel
    alfa = re.search(r"alphaBox=\{\[([^\]]+)\]\}", bloco)
    assert alfa, "alphaBox ausente no CutoutSticker"
    valores = [float(v) for v in alfa.group(1).split(",")]
    esperado = [250 / 900, 300 / 1200, 651 / 900, 901 / 1200]
    assert all(abs(a - b) < 1e-4 for a, b in zip(valores, esperado, strict=True)), valores
    # altura visivel nao invade a margem nem a faixa da legenda
    assert caixa["y"] - caixa["height"] / 2 >= remotion_m4.FAIXA_PALCO_TOPO - 1e-6
    assert caixa["y"] + caixa["height"] / 2 <= remotion_m4.FAIXA_PALCO_BASE + 1e-6


def test_impacto_so_na_virada_de_ato_nao_escurece_troca_de_batida():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [
            {"inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
             "fundo_id": None, "titulo": "A",
             "batidas": [
                 _batida("a", inicio_frame=0, fim_frame=60),
                 _batida("a", inicio_frame=60, fim_frame=120),
             ]},
            {"inicio_frame": 120, "fim_frame": 240, "paleta": "noir",
             "fundo_id": None, "titulo": "B",
             "batidas": [_batida("a", inicio_frame=120, fim_frame=240)]},
        ],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], total_frames=240)
    flash = re.search(r"<ImpactFlash atFrames=\{\[([^\]]*)\]\}", tsx)
    assert flash, "virada de ato sem ImpactFlash"
    assert [int(v) for v in flash.group(1).split(",")] == [120]


def test_flash_de_virada_e_preto_cheio_nos_quadros_da_mesma_batida():
    kit = KIT.read_text(encoding="utf-8")
    flash = kit[kit.index("export const ImpactFlash"):kit.index("type CaptionWord")]
    # o mesmo impulso escurece (ou corta para preto) o mesmo por 3 quadros
    assert "atFrames.find(" in flash
    assert "frame < f + FLASH_FRAMES" in flash
    assert "fullColorFrames.includes(inicio)" in flash
    assert "opacity: corteParaPreto ? 1 : FLASH_MAX_OPACITY" in flash


def test_titulo_entra_e_sai_por_mascara_com_opacidade_cheia():
    kit = KIT.read_text(encoding="utf-8")
    titulo = kit[kit.index("export const KineticTitle"):kit.index("export const DocumentCard")]
    assert "opacity: 1," in titulo
    # a saida fecha a mesma mascara por cima, sem fade
    assert "alturaEscondida" in titulo
    assert "inset(${alturaEscondida}% 0 ${Math.max(0, alturaRevelada)}% 0)" in titulo

    # curva: 6 quadros de entrada + 6 de saida = no maximo 12 parciais
    entrada, saida = 6, 6
    parciais_entrada = [
        q for q in range(entrada + 1)
        if 0 < (1 - max(0.0, 1 - q / entrada) ** 3) < 1
    ]
    parciais_saida = [
        q for q in range(saida + 1)
        if 0 < (q / saida) ** 3 < 1
    ]
    assert len(parciais_entrada) <= 5
    assert len(parciais_saida) <= 5
    assert len(parciais_entrada) + len(parciais_saida) <= 12


def test_fecho_repete_o_recorte_do_primeiro_e_nao_leva_flash():
    primeiro = _batida(
        "a", inicio_frame=0, fim_frame=120,
        composicao="entrada_lateral", entrada="slide",
    )
    fecho = _batida(
        "b", inicio_frame=120, fim_frame=240,
        composicao="solo_close", entrada="zoom",
    )
    primeiro["ameaca"] = False
    plano = _plano_um_ato([primeiro, fecho])
    plano["recortes"].extend([
        {"id": "a", "ameaca": True, "pose": "revelacao"},
        {"id": "b", "ameaca": True, "pose": "ataque"},
    ])
    assets = [
        {"id": "a", "kind": "cutout", "file": "assets/a.png", "w": 512, "h": 640},
        {"id": "b", "kind": "cutout", "file": "assets/b.png", "w": 512, "h": 640},
    ]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, total_frames=240)
    blocos = CUTOUT_RE.findall(tsx)
    assert len(blocos) == 2
    assert 'src={"assets/a.png"}' in blocos[-1]
    assert _campos_cutout(blocos[-1]) == _campos_cutout(blocos[0])
    # a troca de pose no fecho nao acende flash no ultimo plano
    assert "<ImpactFlash" not in tsx


def test_titulo_de_ato_entra_e_sai_em_no_maximo_6_quadros():
    kit = KIT.read_text(encoding="utf-8")
    # rodada 5: entrada e saida de 6 quadros, 12 quadros parciais no total
    assert "export const TITLE_ENTRY_FRAMES = 6;" in kit
    titulo = kit[kit.index("export const KineticTitle"):kit.index("export const DocumentCard")]
    assert "interpolate(local, [0, TITLE_ENTRY_FRAMES], [0, 1]" in titulo
    assert "spring({ frame: local" not in titulo
    assert "local > hold + TITLE_EXIT_FRAMES" in titulo


def test_grafico_nao_mostra_moldura_antes_do_conteudo():
    kit = KIT.read_text(encoding="utf-8")
    grafico = kit[kit.index("export const ExplainerGraphic"):kit.index("export const ImpactFlash")]
    assert "const prontidao = interpolate(local, [0, 8], [0, 1]" in grafico
    assert "opacity: opacity * prontidao" in grafico
    assert 'rotulos.length === 0' in grafico


def test_fundo_com_moldura_clara_e_aparado_antes_do_render(tmp_path):
    from PIL import Image as _Image

    caminho = tmp_path / "fundo-borda.png"
    base = _Image.new("RGB", (200, 300), (18, 16, 14))
    borda = 12
    for x in range(200):
        for y in range(borda):
            base.putpixel((x, y), (205, 204, 200))
            base.putpixel((x, 299 - y), (205, 204, 200))
    for y in range(300):
        for x in range(borda):
            base.putpixel((x, y), (205, 204, 200))
            base.putpixel((199 - x, y), (205, 204, 200))
    base.save(caminho)

    with _Image.open(caminho) as im:
        aparado = remotion_m4._aparar_borda_clara(im)

    assert aparado.size == (200 - 2 * borda, 300 - 2 * borda)
    canto = aparado.getpixel((0, 0))
    assert max(canto) < 60, canto


# --- rodada 7 (A): ritmo de corte ancorado nas palavras -------------------

def _palavras_por_segundo(inicio_frame: int, fim_frame: int, passo: int = 12):
    return [
        {"text": f"palavra{indice}", "startFrame": frame, "endFrame": frame + 8}
        for indice, frame in enumerate(range(inicio_frame, fim_frame, passo))
    ]


def test_agendar_cortes_ancora_em_palavras_e_respeita_espacamento():
    palavras = _palavras_por_segundo(0, 900)
    cortes = remotion_m4.agendar_cortes(0, 900, palavras)
    inicios = {palavra["startFrame"] for palavra in palavras}
    assert cortes, "nenhum corte agendado para 30 s de fala continua"
    assert all(corte in inicios for corte in cortes)
    # ritmo: nenhum vazio maior que o intervalo maximo (mais a meia janela de
    # procura) e nenhum corte colado no anterior
    maximo = (
        remotion_m4.INTERVALO_MAX_SEM_CORTE_S
        + remotion_m4.INTERVALO_MAX_SEM_CORTE_S * 0.35
    ) * remotion_m4.FPS
    minimo = remotion_m4.ESPACAMENTO_MIN_CORTE_S * remotion_m4.FPS
    pontos = [0, *cortes, 900]
    intervalos = [b - a for a, b in zip(pontos, pontos[1:], strict=False)]
    assert max(intervalos) <= maximo + remotion_m4.FPS
    # o ultimo trecho e o resto do video (pode ser menor que o espacamento)
    assert min(intervalos[:-1]) >= minimo
    # Cada corte agendado vira close do fundo (2 deteccoes no scdet); 3 cortes
    # em 30 s ja viram >= 12/min no video somadas as viradas de ato.
    assert len(cortes) >= 3


def test_agendar_cortes_prefere_palavra_enfatizada_do_plano():
    # alvo em 60 quadros (2 s): as duas palavras estao na janela e a enfase
    # do plano decide, mesmo com a outra um pouco mais perto do alvo.
    palavras = [
        {"text": "bleached", "startFrame": 58, "endFrame": 70},
        {"text": "e", "startFrame": 61, "endFrame": 70},
    ]
    cortes = remotion_m4.agendar_cortes(
        0, 200, palavras, intervalo_max_s=2.0, espacamento_min_s=1.0,
        enfatizadas=frozenset({"bleached"}),
    )
    assert 58 in cortes


def test_tsx_corta_batida_longa_com_reenquadro_seco_sem_flash():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 300, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=300)],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 300)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], 300, captions)
    blocos = CUTOUT_RE.findall(tsx)
    assert len(blocos) > 1, "batida de 10 s sem nenhum corte seco"
    assert tsx.count("<Sequence") == len(blocos) + 1  # + a Sequence do ato
    # corte seco: o recorte do corte entra ja na caixa nova, SEM
    # `continuous`/`from*` (o kit nao faz FLIP nem animacao de entrada) e sem
    # flash/escurecimento
    for bloco in blocos[1:]:
        assert "reframe={true}" in bloco
        assert "continuous={true}" not in bloco
        assert "fromX" not in bloco
        assert "fromWidth" not in bloco
        assert 'from="none"' in bloco
    assert "<ImpactFlash" not in tsx
    assert "opacity={0." not in tsx


def test_tsx_de_punch_corta_seco_sem_continuous():
    # O reenquadro punch (olho do heroi) tem de ser corte seco de verdade: sem
    # `continuous={true}`, senao o kit anima o FLIP e o video desliza enquanto
    # o cortes_montagem.json registra um corte instantaneo.
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 300, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=300)],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 300)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], 300, captions)
    blocos = CUTOUT_RE.findall(tsx)
    punchs = [
        bloco for bloco in blocos
        if "reframe={true}" in bloco and "alphaBox=" in bloco
    ]
    assert punchs, "nenhum punch emitido"
    for bloco in punchs:
        assert "continuous={true}" not in bloco
        assert "fromX" not in bloco
        assert 'from="none"' in bloco


# --- rodada 7 (B): apoio nunca em miniatura -------------------------------

def test_apoio_nao_entra_menor_que_22_por_cento_do_palco():
    # apoio muito largo: no espaco lateral ele ficaria com poucos pixels de
    # altura (a "figurinha" da 09-manha). Nao entra.
    dimensoes = {"a": (512, 1024), "largo": (2048, 256)}
    stickers = remotion_m4._layout_batida(
        _batida("a", ["largo"], composicao="lado_a_lado"),
        {"a": "assets/a.png", "largo": "assets/largo.png"},
        indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    faixa = remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO
    assert [sticker["_id"] for sticker in stickers] == ["a"]
    assert stickers[0]["height"] >= remotion_m4.FRACAO_HERO_MIN * faixa


def test_apoio_que_cabe_entra_com_altura_minima_e_heroi_cede():
    dimensoes = {"a": (512, 640), "b": (512, 640)}
    stickers = remotion_m4._layout_batida(
        _batida("a", ["b"], composicao="lado_a_lado"),
        {"a": "assets/a.png", "b": "assets/b.png"},
        indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    faixa = remotion_m4.FAIXA_PALCO_BASE - remotion_m4.FAIXA_PALCO_TOPO
    assert len(stickers) == 2
    apoio = stickers[1]
    assert apoio["height"] >= remotion_m4.ALTURA_MINIMA_APOIO
    assert apoio["height"] <= faixa * 0.62 + 1
    # o heroi continua com presenca de heroi (regra 9)
    assert stickers[0]["height"] >= remotion_m4.FRACAO_HERO_MIN * faixa


# --- rodada 7 (C): fundo branco preso sob os pes --------------------------

def _sujeito_com_fundo_preso(destino: Path) -> None:
    """Pernas e sombra de chao fecham um bolsao de fundo branco embaixo."""
    img = Image.new("RGB", (200, 200), (255, 255, 255))
    for x in range(40, 160):          # tronco
        for y in range(20, 120):
            img.putpixel((x, y), (25, 15, 10))
    for x in range(50, 80):           # perna esquerda
        for y in range(120, 175):
            img.putpixel((x, y), (25, 15, 10))
    for x in range(120, 150):         # perna direita
        for y in range(120, 175):
            img.putpixel((x, y), (25, 15, 10))
    for x in range(40, 160):          # sombra do chao (linha fina)
        for y in range(175, 181):
            img.putpixel((x, y), (60, 55, 50))
    for x in range(92, 100):          # detalhe claro INTERNO (deve ficar)
        for y in range(60, 68):
            img.putpixel((x, y), (255, 255, 255))
    img.save(destino)


def _branco_opaco(rgba: Image.Image) -> int:
    largura, altura = rgba.size
    pixels = rgba.load()
    total = 0
    for y in range(altura):
        for x in range(largura):
            r, g, b, a = pixels[x, y]
            if a > 200 and min(r, g, b) >= 250:
                total += 1
    return total


def test_recortar_sticker_remove_fundo_branco_preso_sob_os_pes(tmp_path):
    origem = tmp_path / "bruto.png"
    destino = tmp_path / "sticker.png"
    _sujeito_com_fundo_preso(origem)
    remotion_m4.recortar_sticker(origem, destino)
    with Image.open(destino) as im:
        rgba = im.convert("RGBA")
        branco = _branco_opaco(rgba)
    # so o detalhe interno (8x8) continua branco opaco
    assert 20 <= branco <= 200, branco


def test_buraco_de_fundo_pequeno_ou_no_meio_continua_opaco(tmp_path):
    origem = tmp_path / "bruto.png"
    _sujeito_com_furo(origem)
    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(origem, destino)
    with Image.open(destino) as im:
        rgba = im.convert("RGBA")
    largura, altura = rgba.size
    assert rgba.getpixel((largura // 2, altura // 2))[3] == 255


# --- rodada 8 (A): reenquadro respeita zonas e nao cobre cartao -----------

def _sticker_reenquadro(**extra):
    dados = {
        "_id": "a",
        "src": "assets/a.png",
        "x": 540.0,
        "y": 1000.0,
        "width": 600.0,
        "height": 900.0,
        "alphaBox": [0.10, 0.05, 0.90, 0.95],
        "rotateDeg": -2.0,
        "zIndex": 5,
        "from": "bottom",
        "enterFrame": 0,
        "floatAmp": 8.0,
    }
    dados.update(extra)
    return dados


def _caixa_reframe(sticker):
    return remotion_m4._caixa_visivel(sticker)


def test_reenquadro_respeita_zonas_para_punch_lado_e_espelho():
    sticker = _sticker_reenquadro()
    topo = remotion_m4.FAIXA_CABECALHO_BASE + remotion_m4.FOLGA_TITULO_RECORTE
    for variante in ("punch", "lado", "espelho"):
        caixa = remotion_m4._reenquadrar_sticker(
            sticker, variante, topo_minimo=topo,
        )
        assert caixa is not None, variante
        esquerda, cima, direita, base = _caixa_reframe(caixa)
        # nunca entra na faixa da legenda
        assert base <= remotion_m4.FAIXA_PALCO_BASE + 0.01, variante
        # respeita a faixa do cabecalho quando ha titulo/carimbo
        assert cima >= topo - 0.01, variante
        # margem de 24 px (o punch e sangria lateral declarada)
        if variante == "punch":
            assert esquerda >= -0.01 and direita <= remotion_m4.WIDTH + 0.01
        else:
            assert esquerda >= remotion_m4.MARGEM_X_RECORTE - 0.01, variante
            assert direita <= (
                remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE + 0.01
            ), variante


def test_reenquadro_com_cartao_e_legenda_para_cada_variante():
    sticker = _sticker_reenquadro()
    topo = remotion_m4.FAIXA_CABECALHO_BASE + remotion_m4.FOLGA_TITULO_RECORTE
    cartao = (0.0, 250.0, 420.0, 900.0)
    for variante in ("punch", "lado", "espelho"):
        caixa = remotion_m4._reenquadrar_sticker(
            sticker, variante, topo_minimo=topo, evitar=[cartao],
        )
        # ou a variante nao cabe (corte nao acontece), ou sai das zonas e
        # nunca fica sob o cartao
        if caixa is None:
            continue
        visivel = _caixa_reframe(caixa)
        assert not remotion_m4._colide_com(visivel, [cartao]), variante
        assert visivel[1] >= topo - 0.01, variante
        assert visivel[3] <= remotion_m4.FAIXA_PALCO_BASE + 0.01, variante


def test_reenquadro_sem_cabecalho_ainda_nao_entra_na_legenda():
    sticker = _sticker_reenquadro(y=1400.0)
    for variante in ("punch", "lado", "espelho"):
        caixa = remotion_m4._reenquadrar_sticker(sticker, variante)
        esquerda, cima, _direita, base = _caixa_reframe(caixa)
        assert base <= remotion_m4.FAIXA_PALCO_BASE + 0.01
        assert cima >= remotion_m4.TOPO_MAXIMO_REENQUADRO - 0.01


def test_reenquadro_escolhe_outra_variante_quando_cartao_colide():
    sticker = _sticker_reenquadro()
    card = (0.0, 250.0, 200.0, 400.0)
    # o punch, centrado, cobriria o cartao; o lado desloca para a direita.
    escolha = remotion_m4._reenquadrar_ou_nada(
        sticker, "punch", topo_minimo=remotion_m4.TOPO_MAXIMO_REENQUADRO,
        evitar=[card],
    )
    assert escolha is not None
    caixa, _variante = escolha
    assert not remotion_m4._colide_com(_caixa_reframe(caixa), [card])


def test_punch_rejeitado_quando_anterior_ja_tem_o_mesmo_alphabox():
    # Heroi que ja ocupa a faixa livre: o punch fecharia no mesmo alphaBox que
    # o trecho anterior (close do rosto). Nesse caso o punch e um nao-corte e
    # precisa ser rejeitado; outra variante pode assumir.
    topo = remotion_m4.TOPO_MAXIMO_REENQUADRO
    heroi = _sticker_reenquadro(
        x=540.0, y=650.0, width=500.0, height=700.0, alphaBox=None,
    )
    alvo = remotion_m4._reenquadrar_sticker(heroi, "punch", topo_minimo=topo)
    assert alvo is not None
    assert alvo["alphaBox"] == [0.0, 0.0, 1.0, 0.62]
    # `anterior` e exatamente o resultado do punch: mesmo alphaBox, entao o
    # punch nao pode ser escolhido de novo.
    escolha = remotion_m4._reenquadrar_ou_nada(
        heroi, "punch", topo_minimo=topo, evitar=None, anterior=alvo,
    )
    assert escolha is None or escolha[1] != "punch"


def test_punch_aceito_quando_alphabox_muda_em_relacao_ao_anterior():
    # A troca do alphaBox (close do rosto) ja e um corte real, mesmo quando a
    # caixa visivel fica praticamente igual a anterior.
    topo = remotion_m4.TOPO_MAXIMO_REENQUADRO
    heroi = _sticker_reenquadro(
        x=540.0, y=650.0, width=500.0, height=700.0, alphaBox=None,
    )
    alvo = remotion_m4._reenquadrar_sticker(heroi, "punch", topo_minimo=topo)
    assert alvo is not None
    anterior = dict(alvo)
    anterior["alphaBox"] = [0.0, 0.0, 0.4, 0.5]
    escolha = remotion_m4._reenquadrar_ou_nada(
        heroi, "punch", topo_minimo=topo, evitar=None, anterior=anterior,
    )
    assert escolha is not None
    caixa, variante = escolha
    assert variante == "punch"
    assert caixa["alphaBox"] == [0.0, 0.0, 1.0, 0.62]


def test_reenquadro_nao_acontece_quando_nenhuma_variante_cabe():
    sticker = _sticker_reenquadro()
    palco_inteiro = ((
        0.0, float(remotion_m4.TOPO_MAXIMO_REENQUADRO),
        float(remotion_m4.WIDTH), float(remotion_m4.FAIXA_PALCO_BASE),
    ),)
    assert remotion_m4._reenquadrar_ou_nada(
        sticker, "punch", topo_minimo=remotion_m4.TOPO_MAXIMO_REENQUADRO,
        evitar=list(palco_inteiro),
    ) is None


def test_reenquadro_espelho_desloca_e_nunca_encolhe_o_heroi():
    sticker = _sticker_reenquadro(x=280.0)
    caixa = remotion_m4._reenquadrar_sticker(sticker, "espelho")
    assert caixa is not None
    assert caixa["espelhado"] is True
    base = _caixa_reframe(sticker)
    nova = _caixa_reframe(caixa)
    # sai do lugar (nao e um espelho parado) e a altura nao diminui
    assert abs(nova[0] - base[0]) >= 40.0
    assert (nova[3] - nova[1]) >= (base[3] - base[1]) - 0.01
    assert nova[0] >= remotion_m4.MARGEM_X_RECORTE - 1.01
    assert nova[2] <= remotion_m4.WIDTH - remotion_m4.MARGEM_X_RECORTE + 1.01
    assert nova[3] <= remotion_m4.FAIXA_PALCO_BASE + 0.01
    assert nova[1] >= remotion_m4.TOPO_MAXIMO_REENQUADRO - 0.01


def test_cortes_seguidos_trocam_de_variante_para_nao_repetir_caixa():
    sticker = _sticker_reenquadro()
    topo = remotion_m4.TOPO_MAXIMO_REENQUADRO
    primeiro = remotion_m4._reenquadrar_ou_nada(
        sticker, "espelho", topo_minimo=topo, evitar=None,
    )
    assert primeiro is not None
    segundo = remotion_m4._reenquadrar_ou_nada(
        sticker, "espelho", topo_minimo=topo, evitar=None,
        anterior=primeiro[0],
    )
    assert segundo is not None
    a = _caixa_reframe(primeiro[0])
    b = _caixa_reframe(segundo[0])
    assert any(abs(x - y) >= 6 for x, y in zip(a, b, strict=False)), (a, b)


def test_tsx_reenquadro_nao_cobre_cartao_nem_legenda():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [{"id": "bg1"}],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 300, "paleta": "noir",
            "fundo_id": "bg1", "titulo": "",
            "batidas": [_batida(
                "a", inicio_frame=0, fim_frame=300,
                documento="CASE FILE — short quote / sub",
            )],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 300)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], 300, captions)
    card = re.search(r"<DocumentCard\n(.*?)\n\s*/>", tsx, re.S)
    assert card, "cartao nao entrou na batida"
    bloco_card = card.group(1)
    x_card = float(re.search(r"x=\{(-?[\d.]+)\}", bloco_card).group(1))
    y_card = float(re.search(r"y=\{(-?[\d.]+)\}", bloco_card).group(1))
    largura_card = float(
        re.search(r"width=\{(-?[\d.]+)\}", bloco_card).group(1)
    )
    # altura do cartao de papel (DocumentCard): 150 + linhas * 50
    linhas = max(1, -(-len("short quote") // 28))
    altura_card = 150 + linhas * 50
    caixa_card = remotion_m4._caixa_elemento(
        x_card, y_card, largura_card, altura_card,
    )
    reframes = [
        bloco for bloco in CUTOUT_RE.findall(tsx) if "reframe={true}" in bloco
    ]
    # Rodada 11: o corte e sempre sobre a figura (nunca close do fundo) e tem
    # de respeitar as zonas e o cartao.
    assert reframes, "nenhum corte na batida"
    assert "<BackgroundClose" not in tsx
    for bloco in reframes:
        campos = _campos_cutout(bloco)
        caixa = remotion_m4._caixa_elemento(
            campos["x"], campos["y"], campos["width"], campos["height"],
        )
        assert caixa[3] <= remotion_m4.FAIXA_PALCO_BASE + 0.01
        assert caixa[1] >= remotion_m4.TOPO_MAXIMO_REENQUADRO - 0.01
        assert not remotion_m4._colide_com(caixa, [caixa_card])


# --- rodada 8 (B): ritmo entre 16 e 24 cortes/min -------------------------

def test_agendar_cortes_fica_na_faixa_de_ritmo_aprovada():
    quadro = 30 * 60  # 60 s de fala continua
    palavras = _palavras_por_segundo(0, quadro)
    cortes = remotion_m4.agendar_cortes(0, quadro, palavras)
    assert cortes, "nenhum corte em 60 s de fala continua"
    cortes_por_min = len(cortes) / (quadro / remotion_m4.FPS) * 60
    # Rodada 11: cada corte agendado vira UMA deteccao no scdet (o corte e o
    # proprio reenquadro da figura, sem close do fundo de entrada/saida). Por
    # isso o agendador precisa ficar perto do piso do portao (14/min): fica em
    # ~15-17/min para a medida final cair em >= 14/min.
    assert 12.0 <= cortes_por_min <= 19.0, cortes_por_min
    pontos = [0, *cortes, quadro]
    maior_vazio = max(b - a for a, b in zip(pontos, pontos[1:], strict=False))
    # o alvo da rodada e <= 8 s; o agendador fica bem abaixo disso
    assert maior_vazio <= 8 * remotion_m4.FPS


# --- rodada 9: close do fundo, espelho deslocado e cartao curado -----------

def test_tsx_corte_usa_punch_da_figura_e_alterna_sem_close_de_fundo():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [{"id": "bg1"}],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": "bg1", "titulo": "",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=600)],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 600)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], 600, captions)
    # Rodada 11: nenhum close do fundo em tela cheia; o corte e a figura.
    assert "<BackgroundClose" not in tsx
    assert "BackgroundClose" not in tsx
    blocos = CUTOUT_RE.findall(tsx)
    reframes = [bloco for bloco in blocos if "reframe={true}" in bloco]
    assert reframes, "nenhum corte na batida"
    # o punch fecha o bbox do alfa no rosto/topo (alphaBox recortado)
    assert any("alphaBox=" in bloco for bloco in reframes)
    assert "recuo" not in tsx
    assert "<ImpactFlash" not in tsx


def test_tsx_registro_de_montagem_marca_virada_batida_e_reenquadro():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [{"id": "bg1"}],
        "atos": [
            {
                "inicio_frame": 0, "fim_frame": 300, "paleta": "noir",
                "fundo_id": "bg1", "titulo": "",
                "batidas": [
                    _batida("a", inicio_frame=0, fim_frame=150),
                    _batida("a", inicio_frame=150, fim_frame=300),
                ],
            },
            {
                "inicio_frame": 300, "fim_frame": 600, "paleta": "crimson",
                "fundo_id": "bg1", "titulo": "",
                "batidas": [
                    _batida("a", inicio_frame=300, fim_frame=450),
                    _batida("a", inicio_frame=450, fim_frame=600),
                ],
            },
        ],
    }
    captions = [{"words": _palavras_por_segundo(0, 600)}]
    registro: list[dict] = []
    remotion_m4.gerar_tsx_deterministico(
        plano, [], 600, captions, registro_cortes=registro,
    )
    frames = [c["frame"] for c in registro]
    assert frames == sorted(frames)
    assert len(frames) == len(set(frames)), "frame duplicado no registro"
    assert 0 not in frames, "frame 0 nao conta"
    assert {"frame": 300, "tipo": "virada"} in registro
    # Rodada 12: a batida anterior terminou num reenquadro (punch/lado), entao
    # a batida seguinte volta para a caixa-base: e troca real de enquadramento
    # e entra no registro, mesmo com o mesmo recorte.
    assert {"frame": 150, "tipo": "batida"} in registro
    assert {"frame": 450, "tipo": "batida"} in registro
    tipos = {c["tipo"] for c in registro}
    assert tipos & set(remotion_m4.TIPOS_CORTE), "nenhum reenquadro registrado"


def test_registro_de_batida_so_quando_o_enquadramento_muda():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}, {"id": "b", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 480, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                # Mesma composicao: o enquadramento nao muda (FLIP puro).
                _batida("a", inicio_frame=0, fim_frame=120),
                _batida("a", inicio_frame=120, fim_frame=240),
                # Recorte novo.
                _batida("b", inicio_frame=240, fim_frame=360),
                _batida("b", inicio_frame=360, fim_frame=480),
            ],
        }],
    }
    registro: list[dict] = []
    remotion_m4.gerar_tsx_deterministico(
        plano, [], 480, registro_cortes=registro,
    )
    frames = [c["frame"] for c in registro]
    # Mesmo recorte E mesma caixa: FLIP, nao corte.
    assert 120 not in frames, "continuacao pura (FLIP) virou corte"
    # Recorte novo: corte de batida.
    assert {"frame": 240, "tipo": "batida"} in registro


def _cortes_do_plano(plano, total_frames, captions=None, assets=None):
    trechos = remotion_m4.plano_de_trechos(
        plano, assets or [], total_frames, captions,
    )
    return [(c["frame"], c["tipo"]) for c in remotion_m4.cortes_dos_trechos(trechos)]


def test_invariante_cortes_dos_trechos_bate_com_o_esperado_a_mao():
    """O registro derivado da lista de trechos bate com o esperado a mao.

    O esperado de cada cenario e escrito aqui (nao e o proprio registro nem a
    funcao comparada com ela mesma): cada caso cobre um dos enquadramentos que
    ja divergiram entre o registro e o FLIP do video.
    """
    um_recorte = [{"id": "a", "ameaca": False}]

    # (1) Fecho volta da dupla (692 px) para a caixa do primeiro plano (848 px)
    #     no quadro 240. O ultimo trecho era a base da dupla (nao era reenquadro
    #     punch/lado/espelho), entao vale a mesma regra das batidas: FLIP com
    #     `continuous`, SEM corte.
    fecho_dupla = {
        "recortes": um_recorte,
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 360, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=120,
                        composicao="entrada_lateral", entrada="slide"),
                _batida("a", inicio_frame=120, fim_frame=240,
                        composicao="lado_a_lado"),
                _batida("a", inicio_frame=240, fim_frame=360),
            ],
        }],
    }
    tsx = remotion_m4.gerar_tsx_deterministico(fecho_dupla, [], 360)
    blocos = CUTOUT_RE.findall(tsx)
    assert round(_campos_cutout(blocos[1])["width"]) == 692
    assert round(_campos_cutout(blocos[2])["width"]) == 848
    assert "continuous={true}" in blocos[2]
    assert _cortes_do_plano(fecho_dupla, 360) == []

    # (2) Entrada em dupla 848 -> 692 no quadro 120: FLIP, sem corte.
    entrada_dupla = {
        "recortes": um_recorte,
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 360, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=120,
                        composicao="entrada_lateral", entrada="slide"),
                _batida("a", inicio_frame=120, fim_frame=240,
                        composicao="lado_a_lado"),
                _batida("a", inicio_frame=240, fim_frame=360,
                        composicao="lado_a_lado"),
            ],
        }],
    }
    blocos = CUTOUT_RE.findall(
        remotion_m4.gerar_tsx_deterministico(entrada_dupla, [], 360),
    )
    assert round(_campos_cutout(blocos[0])["width"]) == 848
    assert round(_campos_cutout(blocos[1])["width"]) == 692
    assert "continuous={true}" in blocos[1]
    assert 120 not in [frame for frame, _ in _cortes_do_plano(entrada_dupla, 360)]

    # (3) Volta de um reenquadro (924 px) para a caixa-base (848 px) no quadro
    #     240: o ultimo trecho era reenquadro, entao e corte seco registrado.
    #     Os reenquadros internos (punch/lado/espelho) tambem sao corte.
    volta_reenquadro = {
        "recortes": um_recorte,
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=240),
                _batida("a", inicio_frame=240, fim_frame=420),
                _batida("a", inicio_frame=420, fim_frame=600),
            ],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 600)}]
    esperado_volta = [
        (108, "punch"),
        (216, "lado"),
        (240, "batida"),  # 924 -> 848: corte seco, nao FLIP
        (324, "espelho"),
        (420, "batida"),
        (444, "punch"),
        (552, "lado"),
    ]
    assert _cortes_do_plano(volta_reenquadro, 600, captions) == esperado_volta

    # (4) Fecho com a revelacao da ameaca: recorte muda em 120 (corte de
    #     batida) e o fecho nao leva punch por cima da revelacao.
    fecho_revelacao = {
        "recortes": [
            {"id": "p", "ameaca": False},
            {"id": "t", "ameaca": True, "pose": "close_rosto"},
        ],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 240, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("p", inicio_frame=0, fim_frame=120),
                _batida("t", inicio_frame=120, fim_frame=240,
                        composicao="solo_close", entrada="zoom"),
            ],
        }],
    }
    assets = [
        {"id": "p", "kind": "cutout", "file": "assets/p.png", "w": 512, "h": 640},
        {"id": "t", "kind": "cutout", "file": "assets/t.png", "w": 512, "h": 640},
    ]
    esperado_revelacao = [
        (96, "punch"),
        (120, "batida"),  # p -> t: troca real de recorte
    ]
    assert _cortes_do_plano(
        fecho_revelacao, 240, captions, assets,
    ) == esperado_revelacao


def _from_do_bloco(bloco: str) -> tuple[float, float, float, float] | None:
    valores = []
    for nome in ("fromX", "fromY", "fromWidth", "fromHeight"):
        achado = re.search(rf"\b{nome}=\{{(-?[\d.]+)\}}", bloco)
        if not achado:
            return None
        valores.append(round(float(achado.group(1)), 2))
    return (valores[0], valores[1], valores[2], valores[3])


def test_tsx_continuous_so_onde_a_lista_anima_flip():
    # Fonte unica: um CutoutSticker (heroi) por trecho da lista. Onde o trecho
    # anima FLIP de verdade (`continuidade` com from* diferente da caixa nova)
    # o TSX escreve `continuous={true}` e o from* da caixa anterior; nos demais
    # o bloco entra seco ou, sendo reenquadro interno, anima de si mesmo.
    fecho_dupla = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 360, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=120,
                        composicao="entrada_lateral", entrada="slide"),
                _batida("a", inicio_frame=120, fim_frame=240,
                        composicao="lado_a_lado"),
                _batida("a", inicio_frame=240, fim_frame=360),
            ],
        }],
    }
    trechos = remotion_m4.plano_de_trechos(fecho_dupla, [], 360)
    tsx = remotion_m4.gerar_tsx_deterministico(fecho_dupla, [], 360)
    blocos = CUTOUT_RE.findall(tsx)
    assert len(blocos) == len(trechos)
    flips = 0
    for trecho, bloco in zip(trechos, blocos, strict=True):
        caixa = tuple(round(float(v), 2) for v in trecho.caixa)
        anima = (
            trecho.continuidade
            and trecho.flip_origem is not None
            and trecho.flip_origem != caixa
        )
        if anima:
            flips += 1
            assert "continuous={true}" in bloco
            assert _from_do_bloco(bloco) == trecho.flip_origem
        elif trecho.reframe:
            # Reenquadro interno: corte seco, sem `continuous`/`from*` (o kit
            # entra direto na caixa nova).
            assert "continuous={true}" not in bloco
            assert _from_do_bloco(bloco) is None
        else:
            assert "continuous={true}" not in bloco
            assert _from_do_bloco(bloco) is None
    # O cenario tem dois FLIPs reais: 692 -> 848 (fecho) e 848 -> 692 (dupla).
    assert flips == 2


def test_trecho_com_alphabox_diferente_conta_como_corte():
    # Punch aceito so pela troca do alphaBox: a caixa visivel e a mesma, mas o
    # enquadramento exibido muda. `cortes_dos_trechos` precisa registrar.
    comuns = {
        "ato_indice": 0, "ato_inicio": 0, "ato_dur": 120, "recorte_id": "a",
    }
    caixa = (540.0, 800.0, 500.0, 600.0)
    primeiro = remotion_m4.Trecho(
        frame_inicio=0, frame_fim=60, caixa=caixa, **comuns,
    )
    segundo = remotion_m4.Trecho(
        frame_inicio=60, frame_fim=120, caixa=caixa,
        continuidade=True, flip_origem=caixa,
        alpha_box=(0.0, 0.0, 1.0, 0.62),
        **comuns,
    )
    cortes = remotion_m4.cortes_dos_trechos([primeiro, segundo])
    assert [(c["frame"], c["tipo"]) for c in cortes] == [(60, "batida")]


# --- travas estruturais: props do kit x literais emitidos -------------------

def _bloco_de_props(codigo: str, componente: str) -> str:
    inicio = codigo.index(f"export const {componente}: React.FC<{{")
    fim = codigo.index("}> = (", inicio)
    return codigo[inicio:fim]


def _uniao_da_prop(codigo: str, componente: str, prop: str) -> set[str]:
    """Valores de string aceitos por `prop` na declaracao de props do kit."""
    bloco = _bloco_de_props(codigo, componente)
    achado = re.search(rf"\n\s*{prop}\??:\s*([^;]+);", bloco)
    assert achado, f"{componente}.{prop} sem declaracao de props"
    tipo = achado.group(1).strip()
    if '"' not in tipo and "'" not in tipo:
        alias = re.search(
            rf"export type {re.escape(tipo)} =\s*(.*?);", codigo, re.S,
        )
        assert alias, f"tipo {tipo} de {componente}.{prop} nao encontrado no kit"
        tipo = alias.group(1)
    valores = set(re.findall(r'"([^"]+)"', tipo))
    valores.update(re.findall(r"'([^']+)'", tipo))
    return valores


# Props de string literal que o gerador emite no TSX deterministico.
_PROPS_LITERAIS_EMITIDAS = (
    ("CutoutSticker", "from"),
    ("Stage", "palette"),
    ("ExplainerGraphic", "palette"),
    ("ExplainerGraphic", "tipo"),
)


def _literais_emitidos(tsx: str, componente: str, prop: str) -> list[str]:
    valores = []
    for bloco in re.findall(rf"<{componente}\b([^>]*)>", tsx, re.S):
        valores.extend(re.findall(rf'\b{prop}="([^"]*)"', bloco))
    return valores


def test_literais_emitidos_pelo_gerador_cabem_nas_unions_do_kit():
    """Todo literal de prop emitido pertence a union declarada no HorrorKit.

    Trava a regressao do `from="none"` no corte seco: o gerador pode emitir
    `none` (entrada sem animacao) e o kit precisa aceitar; com `strict`, um
    valor fora da union quebra o `tsc` de todo episodio.
    """
    codigo = KIT.read_text(encoding="utf-8")
    recorte = {"id": "a", "ameaca": False}
    # (1) tres batidas seguidas do mesmo recorte: punch/lado/espelho internos.
    reenquadro = {
        "recortes": [recorte],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=240),
                _batida("a", inicio_frame=240, fim_frame=420),
                _batida("a", inicio_frame=420, fim_frame=600),
            ],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 600)}]
    # (2) dupla com FLIP e um grafico (`tipo`/`palette` do ExplainerGraphic).
    dupla = _plano_um_ato([
        _batida("a", inicio_frame=0, fim_frame=120,
                composicao="entrada_lateral", entrada="slide"),
        _batida("a", inicio_frame=120, fim_frame=240,
                composicao="lado_a_lado",
                grafico={"tipo": "relogio", "rotulos": ["03:00"], "valor": "03:00"}),
        _batida("a", inicio_frame=240, fim_frame=360,
                composicao="lado_a_lado"),
    ])
    dupla["atos"][0]["fim_frame"] = 360
    dupla["atos"][0]["paleta"] = "crimson"
    captions_dupla = [{"words": _palavras_por_segundo(0, 360)}]
    # (3) fecho (repete o primeiro plano) em outro ato, com palette paper.
    fecho = {
        "recortes": [recorte],
        "fundos": [],
        "atos": [
            {
                "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
                "fundo_id": None, "titulo": "ABERTURA",
                "batidas": [_batida("a", inicio_frame=0, fim_frame=120)],
            },
            {
                "inicio_frame": 120, "fim_frame": 240, "paleta": "paper",
                "fundo_id": None, "titulo": "FECHO",
                "batidas": [_batida("a", inicio_frame=120, fim_frame=240)],
            },
        ],
    }
    captions_fecho = [{"words": _palavras_por_segundo(0, 240)}]

    saidas = [
        remotion_m4.gerar_tsx_deterministico(reenquadro, [], 600, captions),
        remotion_m4.gerar_tsx_deterministico(dupla, [], 360, captions_dupla),
        remotion_m4.gerar_tsx_deterministico(fecho, [], 240, captions_fecho),
    ]
    unions = {
        (componente, prop): _uniao_da_prop(codigo, componente, prop)
        for componente, prop in _PROPS_LITERAIS_EMITIDAS
    }
    vistos: dict[tuple[str, str], set[str]] = {}
    for tsx in saidas:
        for componente, prop in _PROPS_LITERAIS_EMITIDAS:
            for valor in _literais_emitidos(tsx, componente, prop):
                vistos.setdefault((componente, prop), set()).add(valor)
                assert valor in unions[(componente, prop)], (
                    f'{componente} recebe {prop}="{valor}", fora da union '
                    f"{sorted(unions[(componente, prop)])}"
                )
    # O cenario de reenquadro precisa realmente exercitar `from="none"`.
    assert "none" in vistos[("CutoutSticker", "from")]


def test_trecho_com_from_sem_continuous_conta_como_corte():
    # O kit so faz FLIP com `continuous` ativo. Um trecho com `from*`
    # preenchido mas `continuidade` desligada nao anima: corte seco.
    comuns = {
        "ato_indice": 0, "ato_inicio": 0, "ato_dur": 120, "recorte_id": "a",
    }
    primeiro = remotion_m4.Trecho(
        frame_inicio=0, frame_fim=60, caixa=(540.0, 800.0, 500.0, 600.0),
        **comuns,
    )
    segundo = remotion_m4.Trecho(
        frame_inicio=60, frame_fim=120, caixa=(540.0, 780.0, 700.0, 840.0),
        continuidade=False,
        flip_origem=(540.0, 800.0, 500.0, 600.0),
        **comuns,
    )
    cortes = remotion_m4.cortes_dos_trechos([primeiro, segundo])
    assert [(c["frame"], c["tipo"]) for c in cortes] == [(60, "batida")]


def test_batida_que_volta_a_caixa_base_depois_de_reenquadro_e_corte():
    # Caso real: a batida termina num reenquadro "lado" de 924 px e a batida
    # seguinte, com o MESMO recorte, volta para a caixa-base de 848 px no
    # quadro 240. Antes o registro so olhava o id do recorte e perdia esse
    # corte; o FLIP ainda partia da caixa-base da batida anterior.
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=240),
                _batida("a", inicio_frame=240, fim_frame=420),
                _batida("a", inicio_frame=420, fim_frame=600),
            ],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 600)}]
    registro: list[dict] = []
    tsx = remotion_m4.gerar_tsx_deterministico(
        plano, [], 600, captions, registro_cortes=registro,
    )
    assert {"frame": 240, "tipo": "batida"} in registro
    blocos = CUTOUT_RE.findall(tsx)
    larguras = [_campos_cutout(bloco)["width"] for bloco in blocos]
    # O ultimo trecho exibido antes do quadro 240 e o reenquadro de ~924 px.
    indice_base = next(
        i for i, bloco in enumerate(blocos)
        if "reframe={true}" not in bloco
        and _campos_cutout(bloco)["width"] < 900
    )
    assert round(larguras[indice_base - 1]) == 924
    assert larguras[indice_base] == 848
    # Troca real de enquadramento: corte seco, sem FLIP da caixa antiga.
    bloco_base = blocos[indice_base]
    assert "continuous={true}" not in bloco_base
    assert "fromWidth" not in bloco_base


def test_tsx_nenhuma_batida_gera_close_de_fundo_sem_figura():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [{"id": "bg", "path": "assets/bg.png"}],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 900, "paleta": "noir",
            "fundo_id": "bg", "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=450),
                _batida("a", inicio_frame=450, fim_frame=900),
            ],
        }],
    }
    assets = [
        {"id": "a", "kind": "cutout", "file": "assets/a.png"},
        {"id": "bg", "kind": "bg", "file": "assets/bg.png"},
    ]
    captions = [{"words": _palavras_por_segundo(0, 900)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, assets, 900, captions)
    # O fundo continua so como fundo do Stage, atras das figuras.
    assert "<BackgroundClose" not in tsx
    assert "<Stage" in tsx
    assert 'bgImage=' in tsx
    kit = KIT.read_text(encoding="utf-8")
    assert "export const BackgroundClose" not in kit
    # Todo trecho interno (batidas e cortes) tem recorte; nenhum trecho e so
    # fundo ampliado. As Sequences internas sao indentadas com 8 espacos.
    trechos = re.findall(
        r'\n        <Sequence from=\{[^\n]*\n(.*?)\n        </Sequence>',
        tsx,
        re.S,
    )
    assert len(trechos) >= 3
    for trecho in trechos:
        assert "<CutoutSticker" in trecho


def test_cartao_tem_duracao_maxima_e_espacamento():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("a", inicio_frame=0, fim_frame=60,
                        documento="CASE A — lorem ipsum / sub"),
                _batida("a", inicio_frame=60, fim_frame=120,
                        documento="CASE B — dolor sit amet / sub"),
            ],
        }],
    }
    captions = [{"words": _palavras_por_segundo(0, 120)}]
    tsx = remotion_m4.gerar_tsx_deterministico(plano, [], 120, captions)
    cards = re.findall(r"<DocumentCard", tsx)
    assert len(cards) == 1, "dois cartoes em menos de 7 s"
    assert (
        f"durationInFrames={{{remotion_m4.CARD_DURACAO_MAX_FRAMES}}}"
        in tsx
    )
