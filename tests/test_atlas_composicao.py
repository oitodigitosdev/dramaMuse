"""Composicao do template T4 Atlas: profundidade, paleta por ato e transicoes.

Testes estaticos sobre os fontes do kit (sem render/encode).
"""
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
KIT = RAIZ / "src" / "dramamuse" / "remotion_kit"
ATLAS = KIT / "src" / "templates" / "atlas"
TSC = KIT / "node_modules" / ".bin" / "tsc"


def _ler(nome: str) -> str:
    return (ATLAS / nome).read_text(encoding="utf-8")


def test_paleta_muda_ao_longo_dos_atos():
    ceu = _ler("Ceu.tsx")
    assert "paletaDoAto" in ceu
    assert "PARADAS" in ceu
    assert len(re.findall(r'ato:\s*[0-9.]+', ceu)) >= 4
    assert _ler("Atlas.tsx").count("paletaDoAto") >= 2


def test_cenario_em_camadas_svg_com_parallax():
    cenario = _ler("Cenario.tsx")
    assert "relevo" in cenario and "vegetacao" in cenario
    assert cenario.count("translate(${drift(") >= 3
    assert "<svg" in cenario
    assert "Cenario" in _ler("Atlas.tsx")
    # A ceu nao usa mais nuvem preta gigante.
    ceu = _ler("Ceu.tsx")
    assert 'fill="#2a0a10"' not in ceu


def test_silhuetas_ancoradas_sem_sombra_e_sem_sumi_comeco():
    sil = _ler("Silhuetas.tsx")
    assert "drop-shadow" not in sil
    assert "overflow: \"hidden\"" in sil
    assert "translateY(${(1 - entrada) * 100}%)" in sil
    assert "opacity" not in sil
    # Variacao deterministica para nao repetir figuras identicas.
    assert "espelho" in sil and "inclinacao" in sil


def test_corte_organico_com_crossfade_e_sem_apagar_no_fim():
    atlas = _ler("Atlas.tsx")
    assert "entradaFrames" in atlas
    assert "overlap" in atlas
    # O veu preto de corte sumiu e a cena nova entra por opacidade.
    assert "backgroundColor: \"#000000\"" not in atlas
    fecho = atlas[atlas.index("const Fecho"):atlas.index("const CenaAtlas")]
    assert "rgba(0,0,0,0)" in fecho
    assert 'backgroundColor: "#000000"' not in fecho
    assert "0.88" not in fecho


def test_abertura_nao_repetir_ordem_nem_sinal_inteiros():
    atlas = _ler("Atlas.tsx")
    abertura = atlas[atlas.index("const Abertura"):atlas.index("const Sinal")]
    assert "ordem:" not in abertura
    assert "resumirSinal" in atlas
    assert "{ordem}" not in abertura
    assert "{sinal}" not in abertura
    assert "A LEGEND FROM" in atlas


def test_textos_limitam_fonte_para_nao_colidir():
    ordem = _ler("Ordem.tsx")
    legenda = _ler("Legenda.tsx")
    assert "porAltura" in ordem and "porLargura" in ordem
    assert "porLargura" in legenda


def test_camera_vai_alem_do_zoom():
    cam = _ler("Camera.tsx")
    for termo in ("panIni", "panFim", "tiltIni", "tiltFim", "rotIni", "rotFim"):
        assert termo in cam
    assert "rotate(" in cam


def test_sem_emoji_nos_fontes_do_atlas():
    padrao = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")
    for arquivo in sorted(ATLAS.glob("*.ts*")):
        assert not padrao.search(arquivo.read_text(encoding="utf-8")), arquivo.name


def test_tsconfig_do_atlas_compila_sem_erro():
    if not TSC.is_file():
        pytest.skip("tsc nao instalado no remotion_kit (rode npm ci)")
    proc = subprocess.run(
        [str(TSC), "-p", "tsconfig.atlas.json", "--noEmit"],
        cwd=KIT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"tsc falhou:\n{proc.stdout}\n{proc.stderr}"
