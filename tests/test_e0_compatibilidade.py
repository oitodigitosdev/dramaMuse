"""E0: combinacoes incompativeis recusadas antes de midia paga (offline)."""
import json
from unittest.mock import Mock

import pytest

from dramamuse import pipeline
from dramamuse.contrato import EN_FOLCLORE
from dramamuse.roteiros import registro
from dramamuse.templates import props_validacao

FICHA = {"template": "sobreviva", "versao": 1,
         "variantes": {"gancho": "would_you", "fecho": "pergunta"}}
ROLETA = dict(FICHA)


def _formato(video="ficha"):
    return registro.formato_para_prompt(FICHA, video)


def _roteiro(palavras=160, *, ultimo="Would you survive?", **extra):
    base = palavras // 6
    contagens = [base] * 6
    contagens[-1] = palavras - 5 * base
    cenas = []
    for i, total in enumerate(contagens):
        if i == 5:
            fala = " ".join(["word"] * (total - len(ultimo.split()))) + " " + ultimo
        else:
            fala = " ".join(["word"] * total)
        cenas.append({"fala": fala})
    dados = {"titulo": "T", "cenas": cenas, "roteiro_template": dict(FICHA),
             "metadados": {"titulo_post": "T"}}
    dados.update(extra)
    return dados


def test_e0_ficha_sem_pergunta_final_e_recusada():
    dados = _roteiro(ultimo="You did not survive.")
    problemas = pipeline.problemas_e0(dados, "ficha", _formato(), EN_FOLCLORE)
    assert any("survival question" in p for p in problemas)


def test_e0_ficha_valida_nos_limites_da_faixa():
    alvo = registro.alvo_palavras(_formato())
    for palavras in (alvo[0], alvo[1]):
        assert pipeline.problemas_e0(
            _roteiro(palavras), "ficha", _formato(), EN_FOLCLORE) == []


def test_e0_roleta_duelo_de_abertura_e_recusado():
    dados = _roteiro()
    dados["cenas"][0]["fala"] = ("Curupira versus the legendary Headless "
                                 "Horseman ride tonight alone. Who wins? "
                                 + " ".join(["word"] * 20))
    problemas = pipeline.problemas_e0(dados, "roleta", _formato("roleta"), EN_FOLCLORE)
    assert any("ten words" in p for p in problemas)


def test_e0_duracao_longa_demais_e_recusada():
    dados = _roteiro(380)  # ~138 s na faixa editorial: adaptacao fora do contrato
    problemas = pipeline.problemas_e0(dados, "ficha", _formato(), EN_FOLCLORE)
    assert any("duracao_formato" in p for p in problemas)


def test_e0_idioma_declarado_conflita_com_perfil():
    dados = _roteiro(idioma="pt")
    problemas = pipeline.problemas_e0(dados, "ficha", _formato(), EN_FOLCLORE)
    assert any("idioma declarado" in p for p in problemas)
    assert pipeline.problemas_e0(_roteiro(idioma="en-US"), "ficha",
                                 _formato(), EN_FOLCLORE) == []
    assert pipeline.problemas_e0(_roteiro(), "ficha", _formato(), EN_FOLCLORE) == []


def test_e0_estimativa_usa_velocidade_da_voz_quando_disponivel():
    from dataclasses import replace

    # Voz mais rapida que o ritmo editorial (155/min): 200 palavras cabem
    # pela voz (64-67 s) ainda que a faixa editorial as recuse.
    ct = replace(EN_FOLCLORE, palavras_por_s=(3.0, 3.1))
    assert pipeline.problemas_e0(_roteiro(200), "ficha", _formato(), ct) == []
    assert pipeline.problemas_e0(
        _roteiro(200), "ficha", _formato(), EN_FOLCLORE)
    problemas = pipeline.problemas_e0(_roteiro(220), "ficha", _formato(), ct)
    assert any("pela voz" in p for p in problemas)


def _preparar_retomada(tmp_path, monkeypatch, dados):
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    (pasta / "template.json").write_text(json.dumps(
        {"template": "ficha", "origem": "fixo"}), encoding="utf-8")
    (pasta / "roteiro_template.json").write_text(json.dumps(
        {**FICHA, "origem": "fixo"}), encoding="utf-8")
    (pasta / "roteiro.json").write_text(json.dumps(dados), encoding="utf-8")
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIROS_ROTACAO", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIRO", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIROS_ROTACAO", raising=False)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    return pasta


def _rodar(tmp_path, pasta, monkeypatch):
    marker = RuntimeError("checou depois do gate")
    insumos = Mock(side_effect=marker)
    monkeypatch.setattr(pipeline, "_insumos_roteiro", insumos)
    monkeypatch.setattr(pipeline.musica, "escolher",
                        lambda *a, **k: str(tmp_path / "trilha.mp3"))
    monkeypatch.setattr(pipeline.musica, "credito_para_uso", lambda p: "credito")
    return insumos, marker


def test_retomada_incompativel_recusa_antes_de_tts_e_imagem(tmp_path, monkeypatch):
    dados = _roteiro(ultimo="You did not survive.", humor_bgm="noturno_neutro")
    dados.pop("roteiro_template")  # retomada sem prova no proprio roteiro.json
    dados["cenas"] = [{**c, "imagens": [{"descricao": "a"}, {"descricao": "b"}]}
                      for c in dados["cenas"]]
    pasta = _preparar_retomada(tmp_path, monkeypatch, dados)
    insumos, _ = _rodar(tmp_path, pasta, monkeypatch)
    narrar = Mock()
    monkeypatch.setattr(pipeline, "narrar", narrar)

    with pytest.raises(RuntimeError, match="compatibilidade recusada"):
        pipeline._gerar_episodio_corpo(str(pasta), "ep", dry_run=False, ct=EN_FOLCLORE)

    insumos.assert_not_called()
    narrar.assert_not_called()
    # Sem prova de compatibilidade, o roteiro nao e promovido (carimbado).
    salvo = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert "roteiro_template" not in salvo


def test_retomada_valida_passa_do_gate(tmp_path, monkeypatch):
    dados = _roteiro(humor_bgm="noturno_neutro")
    dados["cenas"] = [{**c, "imagens": [{"descricao": "a"}, {"descricao": "b"}]}
                      for c in dados["cenas"]]
    pasta = _preparar_retomada(tmp_path, monkeypatch, dados)
    insumos, _marker = _rodar(tmp_path, pasta, monkeypatch)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro",
                        lambda *a, **k: (9.0, "ok"))

    with pytest.raises(RuntimeError, match="checou depois do gate"):
        pipeline._gerar_episodio_corpo(str(pasta), "ep", dry_run=False, ct=EN_FOLCLORE)

    insumos.assert_called_once()


def test_retomada_conflito_roteiro_template_recusa_antes_do_jev_e_de_gravar(
        tmp_path, monkeypatch):
    # Sem recibo Jev e com roteiro_template conflitante com o registro: o
    # conflito (hoje so detectado em `gravar`, apos o Jev) recusa antes.
    dados = _roteiro(humor_bgm="noturno_neutro")
    dados.pop("jev", None)
    conflito = {"template": "espelho", "versao": 1, "variantes": {}}
    dados["roteiro_template"] = conflito
    pasta = _preparar_retomada(tmp_path, monkeypatch, dados)
    _rodar(tmp_path, pasta, monkeypatch)
    jev = Mock(side_effect=AssertionError("Jev nao deveria ser chamado"))
    monkeypatch.setattr(pipeline, "_exigir_jev_para_reaproveitar", jev)
    gravar_roteiro = Mock()
    monkeypatch.setattr(pipeline, "gravar_roteiro", gravar_roteiro)

    with pytest.raises(ValueError, match="conflitam em roteiro_template"):
        pipeline._gerar_episodio_corpo(str(pasta), "ep", dry_run=False, ct=EN_FOLCLORE)

    jev.assert_not_called()
    gravar_roteiro.assert_not_called()
    salvo = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert salvo["roteiro_template"] == conflito


def _props_cenas(pares, duracao, *, com_duracao_s=False):
    """Props sinteticas representativas: marcas distribuidas pelas cenas."""
    cenas, palavras = [], []
    n = len(pares)
    for i, (tipo, texto) in enumerate(pares):
        ini = round(duracao * i / n, 3)
        fim = round(duracao * (i + 1) / n, 3)
        cena = {"tipo": tipo, "inicio_s": ini, "fim_s": fim} \
            if tipo else {"ini": ini, "fim": fim}
        cenas.append(cena)
        nomes = texto.split()
        for j, nome in enumerate(nomes):
            pi = ini + (fim - ini) * j / len(nomes)
            pf = ini + (fim - ini) * (j + 1) / len(nomes) - 0.05
            if tipo:
                palavras.append({"palavra": nome, "inicio_s": round(pi, 3),
                                 "fim_s": round(pf, 3)})
            else:
                palavras.append({"t": nome, "ini": round(pi, 3),
                                 "fim": round(pf, 3)})
    props = {"cenas": cenas, "palavras": palavras}
    if com_duracao_s:
        props["duracao_s"] = duracao
    return props


def _props_ficha(duracao=65.0, *, ultima="At the gate you jump the gap. "
                    "Would you have survived?", pergunta="Would you have survived?"):
    props = _props_cenas([
        ("abertura", "Fire coils around your boots. Would you survive this?"),
        ("ficha", "It is the Fire Snake of the cane fields."),
        ("sinais", "It hunts by heat. Blue footprints glow behind you."),
        ("regra", "If you hear that crackle leave both boots. "
                  "Never step off the cold stones."),
        ("pergunta", ultima),
    ], duracao)
    props.update({"titulo": "The Fire Snake",
                  "regra": "Never step off the cold stones.",
                  "pergunta": pergunta})
    return props


def _props_atlas(duracao=70.0, *, abertura="In Brazil, if you hear a whistle, "
                   "DO NOT ANSWER WITH YOUR NAME. The Saci learns your voice.",
                 ordem_fala="Throw the knotted rope. DO NOT ANSWER WITH YOUR NAME."):
    props = _props_cenas([
        ("abertura", abertura),
        ("sinal", "A whistle spins in the dust without a body."),
        ("lenda", "Between the banana trees you hear your brother calling."),
        ("lenda", "He calls back and nothing comes out."),
        ("lenda", "From the porch his voice begs you closer."),
        ("ordem", ordem_fala),
        ("fecho", "THE ROPE TIGHTENS. Do not untie it."),
    ], duracao, com_duracao_s=True)
    props.update({"pais": "Brazil", "sinal": "a whistle spinning in the dust",
                  "ordem": "DO NOT ANSWER WITH YOUR NAME"})
    return props


def _props_piloto(duracao, *, roleta=False, elenco=None, com_duracao_s=True):
    props = _props_cenas([(None, " ".join(["word"] * 12))], duracao,
                         com_duracao_s=com_duracao_s)
    props["cenas"][-1]["fim"] = round(duracao - 0.4, 3)
    props["palavras"][-1]["fim"] = round(duracao - 0.5, 3)
    if roleta:
        props["roleta"] = {"pergunta": "Would you survive?",
                           "escolhida": {"id": "criatura"}}
    if elenco is not None:
        props["elenco"] = elenco
    return props


def test_e0_idioma_espelho_sem_formato():
    # Roteiro novo espelho (formato None) tambem e conferido antes do Jev.
    problemas = pipeline.problemas_e0(
        _roteiro(idioma="pt"), "dossie", None, EN_FOLCLORE)
    assert any("idioma declarado" in p for p in problemas)


def test_props_de_outra_narracao_recusadas_antes_do_render():
    props = _props_ficha(65.0)
    with pytest.raises(ValueError, match="narracao medida"):
        props_validacao.validar_props_antes_do_render(
            props, duracao_narracao_s=60.0,
            palavras_esperadas=len(props["palavras"]),
            template="ficha", faixa_s=(55.0, 75.0))


def test_props_roleta_sem_bloco_recusadas():
    props = _props_piloto(65.0)
    props["roleta"] = None
    with pytest.raises(ValueError, match="roleta sem bloco"):
        # template roleta explicito forca o bloco mesmo sem o dict nas props
        props_validacao.validar_props_antes_do_render(
            props, template="roleta")


@pytest.mark.parametrize("template,duracao,esperado,builder", [
    # replicas dos kits reais aceitos/recusados (T3B/T4B/T5B fora da faixa;
    # T2 sem faixa unica; T5A no total com cauda)
    ("ficha", 72.4, "ok", _props_ficha),
    ("ficha", 138.2, "fora", _props_ficha),
    ("atlas", 61.5, "ok", _props_atlas),
    ("atlas", 138.2, "fora", _props_atlas),
    ("atlas", 71.6, "ok", _props_atlas),
    ("piloto", 71.6, "ok", lambda d: _props_piloto(d)),
    ("piloto", 99.7, "ok", lambda d: _props_piloto(d)),
    ("piloto", 138.2, "ok", lambda d: _props_piloto(d)),
])
def test_props_kit_real_replica_faixa_por_template(template, duracao, esperado, builder):
    faixa = {"ficha": (55.0, 75.0), "atlas": (60.0, 90.0)}.get(template)
    if esperado == "ok":
        props_validacao.validar_props_antes_do_render(
            builder(duracao), template=template, faixa_s=faixa)
    else:
        with pytest.raises(ValueError, match="fora de"):
            props_validacao.validar_props_antes_do_render(
                builder(duracao), template=template, faixa_s=faixa)


def test_props_ficha_pergunta_fora_da_ultima_cena_recusa():
    # Replica T3C: duracao na faixa, mas a pergunta do cartao nao e falada
    # na ultima cena (a narracao fecha com a ordem do Atlas).
    props = _props_ficha(
        61.5, ultima="Tie one tight knot. THE ROPE TIGHTENS. DONT UNTIE IT",
        pergunta="Would you untie the knot?")
    with pytest.raises(ValueError, match="ultima cena"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0))
    # Cartao sem "?" tambem recusa, mesmo falado na ultima cena.
    props = _props_ficha(pergunta="Would you have survived")
    with pytest.raises(ValueError, match=r"terminando em \?"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0))
    # Regra do cartao fora da penultima cena recusa (`direcao._compor`).
    props = _props_ficha()
    props["regra"] = "Answer your own voice at the window."
    with pytest.raises(ValueError, match="penultima cena"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0))


def test_props_atlas_ordem_fora_da_abertura_recusa():
    # Replica T4C: ordem so na fala de ordem, nunca dita na abertura.
    props = _props_atlas(71.6, abertura="Fire coils around your boots. "
                         "Would you survive this?")
    with pytest.raises(ValueError, match="abertura"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0))
    # Ordem na abertura mas ausente da fala de ordem tambem recusa.
    props = _props_atlas(ordem_fala="Throw the knotted rope into the dust.")
    with pytest.raises(ValueError, match="fala de ordem"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0))
    # Tipos fora do formato (menos de 3 beats de lenda) recusam.
    props = _props_cenas([
        ("abertura", "In Brazil, DO NOT ANSWER WITH YOUR NAME comes the warning."),
        ("sinal", "A whistle spins in the dust."),
        ("lenda", "One beat only."),
        ("lenda", "Another beat."),
        ("ordem", "DO NOT ANSWER WITH YOUR NAME and throw the rope."),
        ("fecho", "The rope tightens."),
    ], 70.0, com_duracao_s=True)
    props.update({"pais": "Brazil", "sinal": "a whistle in the dust",
                  "ordem": "DO NOT ANSWER WITH YOUR NAME"})
    with pytest.raises(ValueError, match="tipos de cena do atlas"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0), composicao=True)


def test_props_roleta_duelo_recusa_mesmo_com_duracao_na_faixa():
    props = _props_piloto(65.0, roleta=True,
                          elenco={"formato": "duelo", "figuras": []})
    with pytest.raises(ValueError, match="incompativel com roleta"):
        props_validacao.validar_props_antes_do_render(props, template="piloto")


def test_props_roleta_limpa_na_faixa_passa():
    props_validacao.validar_props_antes_do_render(
        _props_piloto(71.6, roleta=True), template="piloto")


def test_props_roleta_teto_total_com_cauda():
    # O teto do catalogo vale no total (duracao_s final, com a cauda de 0,4s):
    # narracao de 74,8s + cauda estoura os 75s do total.
    with pytest.raises(ValueError, match="fora de 55-75s para roleta"):
        props_validacao.validar_props_antes_do_render(
            _props_piloto(75.2, roleta=True), template="piloto")


def test_props_duracao_s_longa_cenas_curtas_recusa():
    # 138s declarados com cenas so ate ~65s nao se mascaram entre si.
    props = _props_piloto(65.0)
    props["duracao_s"] = 138.2
    with pytest.raises(ValueError, match="nao bate com as cenas"):
        props_validacao.validar_props_antes_do_render(props, template="piloto")
    props = _props_piloto(138.2, roleta=True)
    with pytest.raises(ValueError, match="narracao medida"):
        props_validacao.validar_props_antes_do_render(
            props, duracao_narracao_s=65.0, template="piloto")


def test_props_pausa_natural_nao_invalida():
    # Silencio apos a ultima palavra e pausas entre marcas sao naturais.
    props = _props_ficha(72.4)
    props["palavras"][-1]["fim_s"] = round(props["cenas"][-1]["fim_s"] - 0.9, 3)
    props_validacao.validar_props_antes_do_render(
        props, template="ficha", faixa_s=(55.0, 75.0))


def test_props_recurso_so_por_basename_recusa(tmp_path):
    publica = tmp_path / "public"
    (publica / "atlas" / "img").mkdir(parents=True)
    (publica / "atlas" / "img" / "criatura.png").write_bytes(b"png")
    props = _props_ficha(65.0)
    props["imagens"] = {"criatura": "ficha/img/criatura.png"}
    with pytest.raises(ValueError, match="caminho real"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0), raiz_public=publica)
    (publica / "ficha" / "img").mkdir(parents=True)
    (publica / "ficha" / "img" / "criatura.png").write_bytes(b"png")
    props_validacao.validar_props_antes_do_render(
        props, template="ficha", faixa_s=(55.0, 75.0), raiz_public=publica)


def test_props_validacao_real_recusa_roleta_sem_bloco():
    # Funcao real do modulo neutro (sem alias em `animado`).
    with pytest.raises(ValueError, match="roleta sem bloco"):
        props_validacao.validar_props_antes_do_render(
            _props_piloto(65.0), template="roleta")


def test_contem_palavra_contigua_sem_casar_dentro_de_palavra_maior():
    contem = props_validacao._contem
    # Negativo: substring dentro de palavra maior nao e palavra contigua.
    assert not contem("RUN", "Eat brunch now")
    assert not contem("RUN", "Running late")
    assert not contem("RUN FAST", "Eat brunch fast")
    # Positivo: palavra inteira contigua, com tolerancia a
    # apostrofo/hifen e a juncao/divisao entre cartao e fala.
    assert contem("RUN", "Run now")
    assert contem("DON'T RUN", "Please don't run now")
    assert contem("DON'T RUN", "Please dont run now")
    assert contem("WELL-KNOWN FIRE", "a well known fire burns")
    assert contem("WELLKNOWN FIRE", "a well-known fire burns")


def test_props_cartao_so_dentro_de_palavra_maior_recusa_e_inteiro_passa():
    # Negativo integrado: ordem RUN so aparece dentro de BRUNCH/RUNNING.
    props = _props_atlas(
        abertura="At brunch the table waits. Stay seated there.",
        ordem_fala="Throw the rope. BRUNCH WAITS THERE NOW.")
    props["ordem"] = "RUN"
    with pytest.raises(ValueError, match="abertura"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0))
    # Positivo integrado: RUN como palavra inteira na abertura e na ordem.
    props = _props_atlas(
        abertura="On the run through cane you hear it calling.",
        ordem_fala="Throw the rope. RUN THROUGH THE CANE.")
    props["ordem"] = "RUN"
    props_validacao.validar_props_antes_do_render(
        props, template="atlas", faixa_s=(60.0, 90.0))


@pytest.mark.parametrize("invalida", [0.0, float("nan"), False, -5.0, "65"])
def test_props_duracao_s_explicita_invalida_recusa(invalida):
    # Cenas dentro da faixa com duracao_s falso/NaN/zero nao passam caladas.
    props = _props_ficha(65.0)
    props["duracao_s"] = invalida
    with pytest.raises(ValueError, match="duracao_s invalido"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0))
    props = _props_atlas(70.0)
    props["duracao_s"] = invalida
    with pytest.raises(ValueError, match="duracao_s invalido"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0))


def test_props_duracao_s_fora_das_cenas_recusa_em_ficha_e_atlas():
    props = _props_ficha(138.2)
    props["duracao_s"] = 65.0  # dentro da faixa, cenas ate 138,2s
    with pytest.raises(ValueError, match="nao bate com as cenas"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0))
    props = _props_atlas(70.0)
    props["duracao_s"] = 138.2  # cenas so ate 70s
    with pytest.raises(ValueError, match="nao bate com as cenas"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0))


def test_props_palavra_alem_das_cenas_nao_se_esconde_atras_de_duracao_s():
    # duracao_s/cenas dentro da faixa, mas marca de palavra muito alem do
    # fim das cenas: material fora dos limites nao pode passar.
    props = _props_ficha(65.0)
    props["duracao_s"] = 65.0
    props["palavras"].append(
        {"palavra": "extra", "inicio_s": 120.0, "fim_s": 138.0})
    with pytest.raises(ValueError, match="fora dos limites das cenas"):
        props_validacao.validar_props_antes_do_render(
            props, template="ficha", faixa_s=(55.0, 75.0))
    props = _props_atlas(70.0)  # atlas real sempre traz duracao_s
    props["palavras"].append({"palavra": "t", "ini": 120.0, "fim": 138.0})
    with pytest.raises(ValueError, match="fora dos limites das cenas"):
        props_validacao.validar_props_antes_do_render(
            props, template="atlas", faixa_s=(60.0, 90.0))
    # Nem atras da narracao externa medida (caminho do ilustrado).
    props = _props_ficha(65.0)
    props["palavras"].append(
        {"palavra": "extra", "inicio_s": 120.0, "fim_s": 138.0})
    with pytest.raises(ValueError, match="fora dos limites das cenas"):
        props_validacao.validar_props_antes_do_render(
            props, duracao_narracao_s=65.0, template="ficha",
            faixa_s=(55.0, 75.0), composicao=False)


@pytest.mark.parametrize("invalida", [0.0, float("nan"), False])
def test_props_duracao_narracao_invalida_recusa(invalida):
    with pytest.raises(ValueError, match="narracao invalida"):
        props_validacao.validar_props_antes_do_render(
            _props_ficha(65.0), duracao_narracao_s=invalida,
            template="ficha", faixa_s=(55.0, 75.0))


def test_props_piloto_duracao_explicita_com_cauda_sem_nova_cauda():
    # duracao_s explicito (74,9s) ja inclui a cauda de 0,4s sobre cenas ate
    # 74,5s: somar a cauda de novo estouraria o teto de 75s da roleta.
    props_validacao.validar_props_antes_do_render(
        _props_piloto(74.9, roleta=True), template="piloto")
