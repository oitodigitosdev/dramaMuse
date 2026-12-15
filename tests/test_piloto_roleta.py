"""T5 Roleta: sorteio offline da criatura, abertura animada e relato em 2ª pessoa.

Tudo em `--dry-run`: placeholders do Pillow e silêncio, sem rede e sem gasto.
"""
import importlib.util
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_recortes.py"
ROTEIRO = RAIZ / "piloto" / "roleta_minimo.json"


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("piloto_recortes", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


piloto = _carregar_modulo()


def _roteiro() -> dict:
    return json.loads(ROTEIRO.read_text(encoding="utf-8"))


def _variante(tmp_path: Path, **mudancas) -> Path:
    dados = _roteiro()
    dados["template"] = str(RAIZ / "piloto" / "template_animado.json")
    roleta = dados["roleta"]
    roleta.update(mudancas)
    destino = tmp_path / "roleta_minimo.json"
    destino.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return destino


def _rodar(roteiro: Path, saida: Path) -> dict:
    piloto.executar(roteiro, saida, dry_run=True, so_props=True,
                    estilos=("recortes",))
    return json.loads(
        (saida / "props_recortes.json").read_text(encoding="utf-8"))


def test_roleta_minimo_e_segunda_pessoa():
    roteiro = _roteiro()
    piloto._validar_roteiro_minimo(roteiro)
    roleta = roteiro["roleta"]
    assert roleta["pergunta"] == "Who is it tonight?"
    assert len(roleta["criaturas"]) >= piloto.ROLETA_MIN_CRIATURAS
    assert len({c["id"] for c in roleta["criaturas"]}) == len(roleta["criaturas"])
    # O relato é em segunda pessoa: "you"/"your" aparecem, "I" sozinho não.
    falas = " ".join(cena["fala"] for cena in roteiro["cenas"]).lower()
    assert "you" in falas and "your" in falas
    assert " i " not in f" {falas} "
    assert isinstance(roteiro["cenas"][0].get("mascote"), dict)


def test_sorteio_com_seed_e_reproduzivel():
    roleta = _roteiro()["roleta"]
    assert piloto._escolha_da_roleta(roleta) == piloto._escolha_da_roleta(roleta)
    assert piloto._escolha_da_roleta(roleta) == "lechuza"
    assert piloto._escolha_da_roleta(roleta, anterior="cadejo") == "cadejo"
    roleta_fixa = {**roleta, "escolhida": "silbon"}
    assert piloto._escolha_da_roleta(roleta_fixa) == "silbon"


def test_dry_run_offline_gera_abertura_e_revela_criatura(tmp_path):
    saida = tmp_path / "out"
    props = _rodar(ROTEIRO, saida)
    roleta = props["roleta"]

    assert roleta["escolhida"]["id"] == "lechuza"
    assert roleta["indice"] == 0
    assert 0 <= roleta["ini"] < roleta["revelar_em"]
    assert 0 < roleta["revelar_em"] < roleta["fim"] <= props["duracao_s"]
    assert roleta["fim"] <= roleta["revelar_em"] + piloto.ROLETA_REVELACAO_S + 1e-6
    assert [c["nome"] for c in roleta["criaturas"]] == [
        "La Lechuza", "El Silbón", "La Llorona", "El Cadejo"]
    assert (saida / "img" / "criatura_noite.png").is_file()
    assert (saida / roleta["imagem"].removeprefix("piloto/")).is_file()

    # A pergunta é a primeira frase falada; o sorteio revela ao fim dela.
    palavras = props["palavras"]
    assert palavras[0]["t"] == "Who"
    assert roleta["revelar_em"] == pytest.approx(
        next(p["fim"] for p in palavras if p["t"].endswith("?")), abs=0.01)

    salvo = json.loads((saida / "roleta.json").read_text(encoding="utf-8"))
    assert salvo["escolhida"] == "lechuza"
    assert salvo["origem"] == "sorteio"


def test_resolver_troca_o_corpo_do_monstro(tmp_path):
    minimo = _roteiro()
    resolvido, bloco = piloto._resolver_roleta(minimo, tmp_path)
    lechuza = next(c for c in minimo["roleta"]["criaturas"]
                   if c["id"] == "lechuza")
    corpo = next(a for a in resolvido["assets"]
                 if a["papel"] == "monstro")
    assert corpo["sujeito"] == lechuza["sujeito"]
    assert corpo["ficha"]["titulo"] == "LA LECHUZA"
    assert bloco["asset"] == "criatura_noite"
    assert bloco["escolhida"]["nome"] == "La Lechuza"


def test_retomada_mantem_a_criatura_mesmo_com_outra_seed(tmp_path):
    saida = tmp_path / "out"
    _rodar(ROTEIRO, saida)
    outra = _variante(tmp_path, seed="teste")  # seed "teste" sorteia El Silbón
    props = _rodar(outra, saida)
    assert props["roleta"]["escolhida"]["id"] == "lechuza"
    salvo = json.loads((saida / "roleta.json").read_text(encoding="utf-8"))
    assert salvo["origem"] == "retomada"


def test_escolhida_fixa_troca_o_corpo_do_monstro(tmp_path):
    roteiro = _variante(tmp_path, escolhida="cadejo")
    saida = tmp_path / "out"
    props = _rodar(roteiro, saida)
    assert props["roleta"]["escolhida"]["nome"] == "El Cadejo"
    assert props["roleta"]["escolhida"]["epiteto"] == "the black dog"
    corpo = next(c for c in props["cenas"] if c["id"] == "r04")["camadas"]
    assert any(camada["id"] == "criatura_noite" for camada in corpo)
    salvo = json.loads((saida / "roleta.json").read_text(encoding="utf-8"))
    assert salvo["escolhida"] == "cadejo"
    assert salvo["origem"] == "fixa"


@pytest.mark.parametrize("mudanca", [
    {"pergunta": ""},
    {"criaturas": []},
    {"escolhida": "inexistente"},
    {"criaturas": [{"id": "x", "nome": "X"}]},
])
def test_roleta_invalida_falha_na_validacao(tmp_path, mudanca):
    roteiro = _variante(tmp_path, **mudanca)
    dados = json.loads(roteiro.read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        piloto._validar_roteiro_minimo(dados)


def test_roleta_com_duas_criaturas_iguais_falha(tmp_path):
    dados = _roteiro()
    dados["roleta"]["criaturas"][1]["id"] = dados["roleta"]["criaturas"][0]["id"]
    with pytest.raises(ValueError, match="repetida"):
        piloto._validar_roteiro_minimo(dados)


@pytest.mark.parametrize("conteudo", ["{", "{}", '{"escolhida": "ausente"}'])
def test_retomada_invalida_nao_sorteia_de_novo(tmp_path, conteudo):
    arquivo = tmp_path / "roleta.json"
    arquivo.write_text(conteudo, encoding="utf-8")
    with pytest.raises(ValueError):
        piloto._resolver_roleta(_roteiro(), tmp_path)
    assert arquivo.read_text(encoding="utf-8") == conteudo


def test_roleta_sem_pontuacao_nas_marcas():
    bloco = {"pergunta": "Who is it tonight?", "asset": "owl"}
    palavras = [{"t": t, "fim": i / 2}
                for i, t in enumerate("Who is it tonight You hear".split(), 1)]
    props = piloto._props_roleta(bloco, {"palavras": palavras}, 3)
    assert props["revelar_em"] == 2
    assert props["fim"] <= 3


def test_roleta_recusa_pergunta_diferente_da_fala():
    dados = _roteiro()
    dados["roleta"]["pergunta"] = "Where are you?"
    with pytest.raises(ValueError, match="primeira fala"):
        piloto._validar_roleta(dados)


def test_abertura_da_roleta_nunca_passa_de_3s():
    bloco = {"pergunta": "Who is it tonight here with us now?", "asset": "owl"}
    palavras = [{"t": t, "fim": i * 0.5}
                for i, t in enumerate("Who is it tonight here with us now".split(), 1)]
    props = piloto._props_roleta(bloco, {"palavras": palavras}, 10)
    assert props["fim"] - props["ini"] <= piloto.ROLETA_ABERTURA_MAX_S
    assert props["revelar_em"] == 4
    assert props["revelar_em"] <= props["fim"] - 1.0


def _roteiro_adaptador() -> dict:
    return {
        "titulo": "Who is it tonight?",
        "cenas": [
            {"fala": "Who is it tonight?"},
            {"fala": "You hear something breathing behind the fence."},
        ],
    }


def test_adaptador_monta_roleta_da_criatura_real_sem_trocar_falas():
    from dramamuse.templates import animado

    roteiro = _roteiro_adaptador()
    minimo = animado.montar_minimo(roteiro, dry_run=True, roleta=True)

    assert minimo["roleta"]["pergunta"] == roteiro["cenas"][0]["fala"]
    monstro = next(a for a in minimo["assets"] if a["papel"] == "monstro")
    escolhida = next(c for c in minimo["roleta"]["criaturas"]
                     if c["id"] == minimo["roleta"]["escolhida"])
    # A escolha é explícita e é o próprio monstro aprovado, sem reescrever nada.
    assert escolhida["sujeito"] == monstro["sujeito"]
    assert len(minimo["roleta"]["criaturas"]) >= piloto.ROLETA_MIN_CRIATURAS
    assert [c["fala"] for c in minimo["cenas"]] == [
        c["fala"] for c in roteiro["cenas"]]
    # A roda não impõe as criaturas do exemplo do piloto.
    nomes = {c["nome"] for c in minimo["roleta"]["criaturas"]}
    assert "La Lechuza" not in nomes and "El Silbón" not in nomes


def test_adaptador_sem_roleta_nao_inventa_bloco():
    from dramamuse.templates import animado

    minimo = animado.montar_minimo(_roteiro_adaptador(), dry_run=True)
    assert "roleta" not in minimo

def test_giro_aguarda_nome_completo_sem_confundir_fogo_do_gancho():
    bloco = {"pergunta": "Fire coils. Would you survive?", "asset": "cobra",
             "escolhida": {"nome": "Fire Snake"}}
    palavras = [{"t": t, "ini": i * 0.5, "fim": i * 0.5 + 0.4}
                for i, t in enumerate("Fire coils Would you survive It's the Fire Snake".split())]
    props = piloto._props_roleta(bloco, {"palavras": palavras}, 20)
    assert props["revelar_em"] == palavras[7]["ini"]
    assert props["fim"] - props["ini"] == 3
