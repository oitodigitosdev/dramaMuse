"""Continuidade M4: contador, espelho/identidade, fecho, apoio e sombra.

Offline e sem render: so o TSX deterministico (`remotion_tsx`) e helpers
puros. O contrato novo e o de `direcao_visual` (worker 185126), lido aqui
numa versao minima; planos sem `direcao` (legado) mantem o comportamento
historico de espelho/loop.
"""
from __future__ import annotations

import re

from dramamuse import remotion_tsx as rx

CUTOUT_RE = re.compile(r"<CutoutSticker\b.*?/>", re.S)


def _batida(recorte, apoio=None, **extra):
    dados = {
        "inicio_frame": 0,
        "fim_frame": 120,
        "recorte": recorte,
        "apoio": apoio or [],
        "escala": "hero",
        "entrada": "drift",
        "composicao": "solo_close",
        "documento": None,
        "carimbo": None,
        "grafico": None,
        "sfx": [],
    }
    dados.update(extra)
    return dados


def _palavras(inicio: int, fim: int, passo: int = 15):
    return [
        {"text": f"palavra{frame}", "startFrame": frame, "endFrame": frame + passo}
        for frame in range(inicio, fim, passo)
    ]


def _sticker(**extra):
    dados = {
        "_id": "a",
        "src": "assets/a.png",
        "x": 540.0,
        "y": 1000.0,
        "width": 600.0,
        "height": 900.0,
        "alphaBox": [0.10, 0.05, 0.90, 0.95],
        "rotateDeg": -2.0,
        "zIndex": 12,
        "from": "bottom",
        "enterFrame": 0,
        "floatAmp": 8.0,
    }
    dados.update(extra)
    return dados


def _plano_contrato(**kw):
    """Plano minimo com `direcao`: gancho da ameaca, acao final do prot."""
    recortes = kw.pop("recortes", [
        {"id": "gancho_rec", "ameaca": True, "pose": "espreitando",
         "entidade": "ameaca", "fase": "pista", "objetos": []},
        {"id": "final_rec", "ameaca": False, "pose": None,
         "entidade": "prot", "fase": "acao",
         "objetos": [{"nome": "lanterna", "mao": "direita"}]},
        {"id": "apoio_dup", "ameaca": False, "pose": None,
         "entidade": "prot", "fase": "acao",
         "objetos": [{"nome": "lanterna", "mao": "nenhuma"}]},
        {"id": "apoio_ok", "ameaca": False, "pose": None,
         "entidade": "prot", "fase": "acao",
         "objetos": [{"nome": "cesta", "mao": "nenhuma"}]},
    ])
    direcao = {
        "entidades": [
            {
                "id": "ameaca", "papel": "ameaca",
                "ficha": "slender figure with a crescent scar at the left temple",
                "roupa": "rust dress",
                "acessorios_fixos": ["shell charm at the collar"],
                "acessorios_proibidos": [],
                "fases": [{"nome": "pista", "inicio_frame": 0, "fim_frame": 120,
                           "recortes": ["gancho_rec"],
                           "objetos_permitidos": [], "objetos_proibidos": []}],
            },
            {
                "id": "prot", "papel": "protagonista",
                "ficha": "young man with a small mole below the right eye",
                "roupa": "blue shirt",
                "acessorios_fixos": [], "acessorios_proibidos": [],
                "fases": [{"nome": "acao", "inicio_frame": 120, "fim_frame": 720,
                           "recortes": ["final_rec", "apoio_dup", "apoio_ok"],
                           "objetos_permitidos": ["lanterna", "cesta"],
                           "objetos_proibidos": []}],
            },
        ],
        "cenarios": [],
        "ancoras": [],
        "gancho": {
            "entidade": "ameaca", "id_pista": "olhos", "descricao": "olhos",
            "recorte": "gancho_rec", "inicio_frame": 0, "fim_frame": 120,
            "visibilidade": "legivel",
            "retorno": {"inicio_frame": 240, "fim_frame": 360,
                        "descricao": "a pista volta"},
        },
        "acoes_decisivas": [{
            "entidade": "prot", "verbo": "acender",
            "preparo": {"inicio_frame": 120, "fim_frame": 180},
            "contato": {"frame": 200},
            "resultado": {"inicio_frame": 240, "fim_frame": 360},
        }],
    }
    direcao.update(kw.pop("direcao_extra", {}))
    return {"recortes": recortes, "fundos": [], "direcao": direcao, **kw}


# --- contador: "2 / FIRST" nao pode sair -----------------------------------

def test_contagem_helper_suprime_rotulos_e_gera_valor_coerente():
    rx_norm = rx._normalizar_contagem
    # O caso do episodio 14-manha: valor 2 com rotulos sequenciais.
    assert rx_norm(["FIRST", "SECOND"], 2) == ([], 2)
    assert rx_norm(["ONE", "TWO", "THREE"], None) == ([], 3)
    assert rx_norm([], "3") == ([], 3)
    assert rx_norm(["nights"], 3) == ([], 3)
    assert rx_norm([], None) == ([], None)
    assert rx_norm(["FIRST"], "sem numero") == ([], 1)


def test_contagem_legada_no_tsx_sem_first_nem_rotulos():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}, {"id": "b", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida(
                "a", ["b"], composicao="lado_a_lado",
                grafico={"tipo": "contagem",
                         "rotulos": ["FIRST", "SECOND"], "valor": 2},
            )],
        }],
    }
    tsx = rx.gerar_tsx_deterministico(plano, [], 120)
    assert 'tipo="contagem"' in tsx
    assert "rotulos={[]}" in tsx
    assert "valor={2}" in tsx
    assert "FIRST" not in tsx and "SECOND" not in tsx


def test_contagem_sem_valor_nem_rotulos_nao_emite_grafico():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}, {"id": "b", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida(
                "a", ["b"], composicao="lado_a_lado",
                grafico={"tipo": "contagem", "rotulos": [], "valor": None},
            )],
        }],
    }
    tsx = rx.gerar_tsx_deterministico(plano, [], 120)
    assert "<ExplainerGraphic" not in tsx


# --- espelho: identidade/plano critico (contrato) x legado ------------------

def test_espelho_recusado_para_heroi_sensivel_ou_critico():
    assert rx._reenquadrar_sticker(_sticker(), "espelho") is not None
    assert rx._reenquadrar_sticker(
        _sticker(_identidade_sensivel=True), "espelho",
    ) is None
    assert rx._reenquadrar_sticker(
        _sticker(_plano_critico=True), "espelho",
    ) is None
    escolha = rx._reenquadrar_ou_nada(
        _sticker(_identidade_sensivel=True), "espelho",
        topo_minimo=rx.TOPO_MAXIMO_REENQUADRO, evitar=None,
    )
    assert escolha is None or escolha[1] != "espelho"


def test_tsx_contrato_sensivel_sem_espelho_mas_com_ritmo_de_cortes():
    # final_rec: entidade `prot` (pinta no olho direito) + lanterna na mao
    # direita — espelhar inverte os dois sinais.
    plano = _plano_contrato()
    plano["atos"] = [{
        "inicio_frame": 120, "fim_frame": 720, "paleta": "noir",
        "fundo_id": None, "titulo": "",
        "batidas": [_batida(
            "final_rec", inicio_frame=120, fim_frame=720,
            composicao="solo_close",
        )],
    }]
    # A batida do gancho (0-120) entra so para o intervalo ser real.
    plano["atos"][0]["batidas"].insert(
        0, _batida("gancho_rec", inicio_frame=0, fim_frame=120),
    )
    plano["atos"][0]["inicio_frame"] = 0
    captions = [{"words": _palavras(0, 720)}]
    registro: list[dict] = []
    tsx = rx.gerar_tsx_deterministico(
        plano, [], 720, captions, registro_cortes=registro,
    )
    assert "espelhado={true}" not in tsx
    assert "corte:espelho" not in tsx
    # Ritmo preservado: punch/lado continuam cortando a mesma batida.
    assert "reframe={true}" in tsx
    assert any(c["tipo"] in ("punch", "lado") for c in registro)


def test_tsx_legado_sem_contrato_ainda_espelha():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=600)],
        }],
    }
    captions = [{"words": _palavras(0, 600)}]
    tsx = rx.gerar_tsx_deterministico(plano, [], 600, captions)
    assert "corte:espelho" in tsx or "espelhado={true}" in tsx


# --- fecho: acao final nao vira o gancho quando muda o estado ---------------

def test_fecho_contrato_nao_troca_acao_final_pelo_gancho():
    plano = _plano_contrato()
    plano["atos"] = [{
        "inicio_frame": 0, "fim_frame": 360, "paleta": "noir",
        "fundo_id": None, "titulo": "",
        "batidas": [
            _batida("gancho_rec", inicio_frame=0, fim_frame=120),
            _batida("final_rec", inicio_frame=240, fim_frame=360),
        ],
    }]
    tsx = rx.gerar_tsx_deterministico(plano, [], 360)
    blocos = CUTOUT_RE.findall(tsx)
    assert 'src={"assets/final_rec.png"}' in blocos[-1]
    assert 'src={"assets/gancho_rec.png"}' not in blocos[-1]


def test_fecho_legado_e_mesma_fase_contrato_mantem_loop():
    # Mesma entidade+fase do primeiro plano e sem evidencia final sobreposta:
    # o loop historico (repetir a abertura) continua valendo.
    plano = {
        "recortes": [
            {"id": "heroi_a", "ameaca": False, "entidade": "prot",
             "fase": "abertura", "objetos": []},
            {"id": "heroi_b", "ameaca": False, "entidade": "prot",
             "fase": "abertura", "objetos": []},
        ],
        "fundos": [],
        "direcao": {
            "entidades": [{
                "id": "prot", "papel": "protagonista",
                "ficha": "jovem de camisa azul, rosto neutro e calmo",
                "roupa": "camisa azul",
                "acessorios_fixos": [], "acessorios_proibidos": [],
                "fases": [{"nome": "abertura", "inicio_frame": 0,
                           "fim_frame": 240,
                           "recortes": ["heroi_a", "heroi_b"],
                           "objetos_permitidos": [], "objetos_proibidos": []}],
            }],
            "cenarios": [], "ancoras": [], "gancho": {},
            "acoes_decisivas": [],
        },
        "atos": [{
            "inicio_frame": 0, "fim_frame": 240, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [
                _batida("heroi_a", inicio_frame=0, fim_frame=120),
                _batida("heroi_b", inicio_frame=120, fim_frame=240),
            ],
        }],
    }
    tsx = rx.gerar_tsx_deterministico(plano, [], 240)
    blocos = CUTOUT_RE.findall(tsx)
    assert 'src={"assets/heroi_a.png"}' in blocos[-1]


# --- apoio duplicado ---------------------------------------------------------

def test_layout_apoio_igual_ao_heroi_nao_entra():
    arquivos = {"a": "assets/a.png", "b": "assets/b.png"}
    dimensoes = {"a": (512, 640), "b": (512, 640)}
    stickers = rx._layout_batida(
        _batida("a", ["a"], composicao="lado_a_lado"),
        arquivos, indice_global=0, eh_fecho=False, dimensoes=dimensoes,
    )
    assert [s["_id"] for s in stickers] == ["a"]


def test_filtrar_apoio_por_id_e_por_objeto_carregado():
    objetos = {
        "heroi": {"lanterna"},
        "dup": {"lanterna"},
        "ok": {"cesta"},
        "dup_do_ok": {"cesta"},
    }
    assert rx._filtrar_apoio_duplicado(
        "heroi", ["heroi", "dup", "ok", "ok", "dup_do_ok"], objetos,
    ) == ["ok"]


def test_tsx_apoio_com_mesmo_objeto_do_heroi_nao_sobrepoe():
    plano = _plano_contrato()
    plano["atos"] = [{
        "inicio_frame": 120, "fim_frame": 240, "paleta": "noir",
        "fundo_id": None, "titulo": "",
        "batidas": [_batida(
            "final_rec", ["apoio_dup", "apoio_ok"],
            inicio_frame=120, fim_frame=240, composicao="lado_a_lado",
        )],
    }]
    tsx = rx.gerar_tsx_deterministico(plano, [], 240)
    assert "apoio_dup.png" not in tsx
    assert "apoio_ok.png" in tsx


# --- sombra inferior: corpo cortado flutuando --------------------------------

def test_precisa_sombra_so_quando_base_flutua_e_nao_e_fundo():
    flutuando = _sticker(y=800.0, height=900.0)  # base em 1250, palco em 1506
    apoiado = _sticker(y=1000.0, height=1012.0)  # base em 1506
    assert rx._precisa_sombra_inferior(flutuando) is True
    assert rx._precisa_sombra_inferior(apoiado) is False
    assert rx._precisa_sombra_inferior(
        {**flutuando, "background": True},
    ) is False


def test_tsx_punch_flutuante_ganha_sombra_gradual_e_apoiado_nao():
    plano = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 600, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=600)],
        }],
    }
    captions = [{"words": _palavras(0, 600)}]
    tsx = rx.gerar_tsx_deterministico(plano, [], 600, captions)
    assert 'data-sombra-inferior="true"' in tsx
    assert "linear-gradient(to top, rgba(0,0,0,0.55)" in tsx

    plano_curto = {
        "recortes": [{"id": "a", "ameaca": False}],
        "fundos": [],
        "atos": [{
            "inicio_frame": 0, "fim_frame": 120, "paleta": "noir",
            "fundo_id": None, "titulo": "",
            "batidas": [_batida("a", inicio_frame=0, fim_frame=120)],
        }],
    }
    tsx_curto = rx.gerar_tsx_deterministico(plano_curto, [], 120)
    assert "data-sombra-inferior" not in tsx_curto
