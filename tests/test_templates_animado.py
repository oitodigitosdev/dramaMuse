"""Adaptador do T2 animado: mínimo do EN, retry e props sem render.

Tudo offline: o dry-run monta o mínimo por código e o piloto usa placeholders.
Nenhuma chamada de LLM real, nenhum render de vídeo, nenhum Node.
"""
import json
import subprocess
from pathlib import Path

import pytest

from dramamuse import llm
from dramamuse import recuperacao
from dramamuse.templates import animado

RAIZ = Path(__file__).resolve().parents[1]


def _roteiro() -> dict:
    return {
        "titulo": "The Night Bus",
        "cenas": [
            {"fala": "I took the night shift on the river road."},
            {"fala": "Then a woman in a white dress waved for me to stop."},
            {"fala": "I did not stop, and I never drove that route again."},
        ],
    }


def _minimo_para_llm() -> dict:
    """Mínimo do dry-run sem os campos que o adaptador readiciona."""
    minimo = animado.montar_minimo(_roteiro(), dry_run=True)
    for chave in ("perfil", "formato"):
        minimo.pop(chave)
    return minimo


def _falas(dados: dict) -> str:
    return " ".join(c["fala"] for c in dados["cenas"])


def test_dry_run_monta_minimo_valido_e_preserva_as_falas():
    roteiro = _roteiro()
    minimo = animado.montar_minimo(roteiro, dry_run=True)

    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert minimo["formato"] == "minimo"
    assert minimo["perfil"] == "en_folclore"
    # portátil: sem caminho de template (o piloto usa o padrão do repo)
    assert "template" not in minimo
    assert minimo["titulo"] == "The Night Bus"
    # o mascote (marca do T2) abre e aparece em todas as cenas do dry-run
    assert all(isinstance(c["mascote"], dict) for c in minimo["cenas"])

    # uma cena por fala, palavras intactas
    assert [c["fala"] for c in minimo["cenas"]] == [
        c["fala"] for c in roteiro["cenas"]]
    assert _falas(minimo) == _falas(roteiro)
    assert minimo["cenas"][0]["momento"] == "gancho"
    assert minimo["cenas"][-1]["momento"] == "fim"

    papeis = [a["papel"] for a in minimo["assets"]]
    assert "monstro" in papeis
    assert any(a["tipo"] == "fundo" for a in minimo["assets"])


def test_dry_run_com_uma_cena_so_nao_quebra():
    roteiro = {"titulo": "One", "cenas": [{"fala": "Just one line here."}]}
    minimo = animado.montar_minimo(roteiro, dry_run=True)
    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert len(minimo["cenas"]) == 1
    assert minimo["cenas"][0]["momento"] == "gancho"


def test_parse_tolerante_a_cercas(monkeypatch):
    roteiro = _roteiro()
    valido = _minimo_para_llm()
    respostas = ["```json\n" + json.dumps(valido) + "\n```"]
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return respostas[len(chamadas) - 1]

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(roteiro, dry_run=False)

    assert len(chamadas) == 1
    papeis = [m["role"] for m in chamadas[0]]
    assert papeis[:2] == ["system", "user"]
    assert "SOLVED EXAMPLE" in chamadas[0][1]["content"]
    # as constantes do piloto entram no prompt
    assert "gancho" in chamadas[0][1]["content"]
    assert str(animado.MAX_IMAGENS) in chamadas[0][1]["content"]
    # a regra do mascote vem da fonte única do piloto
    assert "IS THE BRAND" in chamadas[0][1]["content"]
    assert str(animado.PILOTO.MASCOTE_MINIMO_FRACAO) in chamadas[0][1]["content"]

    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert "template" not in minimo
    assert minimo["formato"] == "minimo"
    assert minimo["perfil"] == "en_folclore"
    assert _falas(minimo) == _falas(roteiro)


def test_reprovacao_ganha_uma_correcao(monkeypatch):
    roteiro = _roteiro()
    valido = _minimo_para_llm()
    invalido = json.loads(json.dumps(valido))
    # fundo inexistente: _validar_roteiro_minimo reprova
    invalido["cenas"][0]["fundo"] = "bg_que_nao_existe"
    respostas = [json.dumps(invalido), json.dumps(valido)]
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return respostas[len(chamadas) - 1]

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(roteiro, dry_run=False)

    assert len(chamadas) == 2
    # a segunda chamada leva o assistant anterior e o erro devolvido
    assert chamadas[1][2]["role"] == "assistant"
    assert "bg_que_nao_existe" in chamadas[1][3]["content"]
    assert _falas(minimo) == _falas(roteiro)


def test_reprovacao_dupla_levanta_permanente(monkeypatch):
    valido = _minimo_para_llm()
    invalido = json.loads(json.dumps(valido))
    invalido["cenas"][0]["fundo"] = "bg_que_nao_existe"
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(invalido)

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(recuperacao.Permanente):
        animado.montar_minimo(_roteiro(), dry_run=False)
    # duas tentativas, nunca uma terceira
    assert len(chamadas) == 2


@pytest.mark.parametrize(("cenas_com_mascote", "erro"), [
    ((), "mascote.*ausente na abertura"),
    ((1, 2), "mascote.*ausente na abertura"),
    ((0,), "mínimo é 2"),
])
def test_llm_fora_da_regra_do_mascote_ganha_retry_e_depois_permanente(
    monkeypatch, cenas_com_mascote, erro,
):
    invalido = _minimo_para_llm()
    for indice, cena in enumerate(invalido["cenas"]):
        if indice not in cenas_com_mascote:
            cena.pop("mascote")
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(invalido)

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(recuperacao.Permanente, match=erro):
        animado.montar_minimo(_roteiro(), dry_run=False)
    assert len(chamadas) == 2
    # o erro devolvido ao LLM explica a regra do mascote
    assert "mascote" in chamadas[1][3]["content"]


def test_llm_com_mascote_e_aceito(monkeypatch):
    valido = _minimo_para_llm()
    valido["cenas"][1]["mascote"] = None
    monkeypatch.setattr(llm, "completar", lambda mensagens: json.dumps(valido))
    minimo = animado.montar_minimo(_roteiro(), dry_run=False)
    assert [isinstance(c.get("mascote"), dict) for c in minimo["cenas"]] == [
        True, False, True,
    ]


def test_roteiro_antigo_com_caminho_absoluto_morto_ainda_carrega(tmp_path, monkeypatch):
    """Retomada de artefato antigo: template absoluto inexistente cai no padrão."""
    antigo = animado.montar_minimo(_roteiro(), dry_run=True)
    antigo["template"] = "/tmp/dm-snap-que-sumiu/piloto/template_animado.json"
    pasta_t2 = tmp_path / "t2"
    pasta_t2.mkdir()
    (pasta_t2 / "roteiro_minimo.json").write_text(
        json.dumps(antigo), encoding="utf-8")

    def proibido(mensagens):
        raise AssertionError("LLM não deveria ser chamado com mínimo salvo válido")

    monkeypatch.setattr(llm, "completar", proibido)
    reusado = animado.montar_minimo(_roteiro(), dry_run=False, pasta=str(tmp_path))

    assert _falas(reusado) == _falas(_roteiro())
    assert "template" not in reusado


def test_falas_divergentes_levantam_permanente(monkeypatch):
    roteiro = _roteiro()
    divergente = _minimo_para_llm()
    divergente["cenas"][1]["fala"] = "Something entirely different."
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(divergente)

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(recuperacao.Permanente):
        animado.montar_minimo(roteiro, dry_run=False)
    assert len(chamadas) == 2


def test_montar_minimo_reusa_roteiro_minimo_salvo_quando_falas_batem(tmp_path, monkeypatch):
    roteiro = _roteiro()
    salvo = animado.montar_minimo(roteiro, dry_run=True)
    pasta_t2 = tmp_path / "t2"
    pasta_t2.mkdir()
    (pasta_t2 / "roteiro_minimo.json").write_text(
        json.dumps(salvo), encoding="utf-8")

    def proibido(mensagens):
        raise AssertionError("LLM não deveria ser chamado na retomada")

    monkeypatch.setattr(llm, "completar", proibido)
    reusado = animado.montar_minimo(roteiro, dry_run=False, pasta=str(tmp_path))

    assert _falas(reusado) == _falas(roteiro)
    assert reusado["cenas"] == salvo["cenas"]


def test_montar_minimo_ignora_salvo_com_falas_de_outro_roteiro(tmp_path, monkeypatch):
    salvo = animado.montar_minimo(_roteiro(), dry_run=True)
    pasta_t2 = tmp_path / "t2"
    pasta_t2.mkdir()
    (pasta_t2 / "roteiro_minimo.json").write_text(
        json.dumps(salvo), encoding="utf-8")

    novo = _roteiro()
    novo["cenas"][0]["fala"] = "A completely different opening line."
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(animado._minimo_dry_run(novo))

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(novo, dry_run=False, pasta=str(tmp_path))

    assert len(chamadas) == 1
    assert _falas(minimo) == _falas(novo)


def test_fala_longa_pode_ser_dividida_sem_mudar_palavras(monkeypatch):
    roteiro = _roteiro()
    valido = _minimo_para_llm()
    # divide a 1ª fala em duas cenas: concatenação continua igual
    palavras = roteiro["cenas"][0]["fala"].split()
    valido["cenas"][0]["fala"] = " ".join(palavras[:3])
    valido["cenas"].insert(1, {
        "id": "c01b",
        "fala": " ".join(palavras[3:]),
        "fundo": valido["cenas"][0]["fundo"],
        "presentes": [],
    })
    monkeypatch.setattr(llm, "completar", lambda mensagens: json.dumps(valido))

    minimo = animado.montar_minimo(roteiro, dry_run=False)
    assert _falas(minimo) == _falas(roteiro)
    assert len(minimo["cenas"]) == 4


def test_renderizar_animado_so_props_offline(tmp_path, monkeypatch):
    monkeypatch.setenv(animado.ENV_SO_PROPS, "1")
    # pastas vazias (donas do pipeline); o piloto cai nos placeholders
    monkeypatch.setenv(animado.ENV_MASCOTE_DIR, str(tmp_path / "mascote"))
    sfx = tmp_path / "sfx"
    sfx.mkdir()
    (sfx / "whistle_7.mp3").write_bytes(b"sem sidecar")
    monkeypatch.setenv(animado.ENV_SFX_DIR, str(sfx))

    resultado = animado.renderizar_animado(
        str(tmp_path), _roteiro(), dry_run=True)

    assert resultado["so_props"] is True
    assert resultado["renderer"] == "remotion_t2"
    assert resultado["template"] == "animado"
    assert resultado["metricas"]["cenas"] == 3
    assert resultado["metricas"]["duracao_s"] > 0

    texto_minimo = (tmp_path / "t2" / "roteiro_minimo.json").read_text(encoding="utf-8")
    minimo = json.loads(texto_minimo)
    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert _falas(minimo) == _falas(_roteiro())
    # portátil: nem o template nem qualquer caminho absoluto no artefato
    assert "template" not in minimo
    assert f'"{RAIZ}' not in texto_minimo
    assert str(tmp_path) not in texto_minimo
    assert all(isinstance(c["mascote"], dict) for c in minimo["cenas"])

    assert (tmp_path / "t2" / "props_recortes.json").is_file()
    assert (tmp_path / "legendas.srt").is_file()
    from dramamuse.verificar import _eventos_srt
    assert _eventos_srt(str(tmp_path / "legendas.srt"))
    # SFX real sem proveniência não entra; fica registrado em fontes_audio
    # (a pasta licenciada existe vazia para o piloto não usar a padrão de produção)
    assert list((tmp_path / "t2" / "sfx_licenciado").iterdir()) == []
    assert any("ignorado" in linha and "whistle_7.mp3" in linha
               for linha in resultado["fontes_audio"])
    assert not (tmp_path / "short.mp4").exists()


def test_metricas_e_props_registram_o_provedor_efetivo():
    narracao = {"duracao_s": 1.0, "palavras": [], "cenas": [],
                "provedor_tts": "edge", "voz_tts": "en-US-ChristopherNeural",
                "fallback_tts": "gemini 429", "ppm": 150.0}
    metricas = animado._metricas({
        "narracao": narracao, "roteiro": {"cenas": [], "assets": []}})
    assert metricas["provedor_tts"] == "edge"
    assert metricas["voz_tts"] == "en-US-ChristopherNeural"
    assert metricas["fallback_tts"] == "gemini 429"
    assert metricas["ppm"] == 150.0
    # `--so-props` nunca renderiza: mesmo com renders no retorno do piloto o
    # adaptador só liga o campo depois da cópia do vídeo final.
    assert metricas["renderizado"] is False
    assert animado._metricas({"renders": {"recortes": True}})[
        "renderizado"] is False

    props = animado.PILOTO.montar_props(
        {"cenas": [], "assets": []}, narracao, "recortes")
    assert props["tts"] == {"provedor": "edge",
                            "voz": "en-US-ChristopherNeural",
                            "fallback": "gemini 429", "ppm": 150.0}


def test_mascote_ausente_falha_antes_de_gastar(tmp_path, monkeypatch):
    chamadas: list[str] = []
    monkeypatch.setattr(
        animado.PILOTO, "executar",
        lambda *a, **k: chamadas.append("piloto") or {})
    monkeypatch.setenv(animado.ENV_MASCOTE_DIR, str(tmp_path / "mascote-vazio"))
    monkeypatch.delenv(animado.ENV_SO_PROPS, raising=False)

    with pytest.raises(recuperacao.Permanente, match="mascote do T2"):
        animado.renderizar_animado(str(tmp_path), _roteiro(), dry_run=False)
    assert chamadas == []


@pytest.mark.parametrize("modo", ["ok", "falha", "vazio"])
def test_render_do_t2_com_out_relativo_limpa_workspace(tmp_path, monkeypatch, modo):
    from dramamuse import remotion_executor
    import tempfile

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(animado.ENV_SO_PROPS, raising=False)
    monkeypatch.setenv("DRAMAMUSE_REMOTION_EXECUTOR", "local")
    monkeypatch.setattr(remotion_executor, "pc_ligado", lambda: False)
    monkeypatch.setattr(remotion_executor, "instabox_disponivel", lambda: False)

    def fake_executar(caminho, saida, **kwargs):
        assert kwargs["so_props"] is True
        assert Path(kwargs["sfx_dir"]).name == "sfx_licenciado"
        t2 = Path(saida)
        (t2 / "audio").mkdir(parents=True, exist_ok=True)
        (t2 / "audio" / "mix.mp3").write_bytes(b"mix")
        (t2 / "img").mkdir(parents=True, exist_ok=True)
        (t2 / "img" / "monstro.png").write_bytes(b"png")
        props = t2 / "props_recortes.json"
        props.write_text(json.dumps({"cenas": [{"ini": 0.0, "fim": 1.5}],
                                     "palavras": [{"t": "Hi", "ini": 0.0, "fim": 0.8}]}))
        (t2 / "fontes_audio.txt").write_text("MÚSICA: x\n", encoding="utf-8")
        return {"narracao": {"duracao_s": 1.5,
                             "palavras": [{"t": "Hi", "ini": 0.0, "fim": 0.8}]},
                "roteiro": {"cenas": [{"id": "c1"}], "assets": [{"id": "a"}]},
                "imagens": {"geradas": 1, "reusadas": 0}, "renders": {},
                "props": {"recortes": props}}

    monkeypatch.setattr(animado.PILOTO, "executar", fake_executar)
    chamadas = []
    normalizadas = []

    def normalizar(caminho, contrato=None):
        normalizadas.append(caminho)
        if modo == "vazio":
            # Simula um ffmpeg de loudness que deixou a saída vazia.
            Path(caminho).write_bytes(b"")
        return str(caminho)

    monkeypatch.setattr(animado, "normalizar_loudness", normalizar)

    def rodar(cmd, *, cwd, **kwargs):
        kit = Path(cwd)
        chamadas.append(kit)
        assert not kit.is_relative_to(tmp_path / "out")
        assert (kit / "src" / "piloto" / "index.ts").is_file()
        assert (kit / "public" / "piloto" / "mix.mp3").read_bytes() == b"mix"
        if cmd[:2] == ["npm", "ci"]:
            (kit / "node_modules").mkdir()
            return
        assert "--props=public/piloto/props.json" in cmd
        assert (kit / "public/piloto/props.json").is_file()
        assert (kit / "node_modules").is_dir()
        saida = Path(cmd[cmd.index("PilotoRecortes") + 1])
        assert saida == tmp_path / "out/t2/piloto_recortes.mp4"
        if modo == "falha":
            raise RuntimeError("render interrompido")
        (kit / saida).write_bytes(b"mp4")

    monkeypatch.setattr(remotion_executor, "rodar_comando", rodar)
    pasta_trabalho = Path.home() / "agentes-tmp"
    pasta_trabalho.mkdir(exist_ok=True)
    # Vídeo anterior de uma rodada bem-sucedida: falha ou saída vazia do T2
    # não pode destruí-lo nem deixar um short.mp4 parcial.
    (tmp_path / "out").mkdir()
    anterior = tmp_path / "out" / "short.mp4"
    anterior.write_bytes(b"anterior")
    with tempfile.TemporaryDirectory(dir=pasta_trabalho) as raiz:
        monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", raiz)
        if modo == "falha":
            with pytest.raises(RuntimeError, match="render interrompido"):
                animado.renderizar_animado("out", _roteiro(), dry_run=True)
            assert anterior.read_bytes() == b"anterior"
        elif modo == "vazio":
            # Saída vazia não é vídeo final: falha e não chega ao short.mp4.
            with pytest.raises(RuntimeError, match="vídeo final válido"):
                animado.renderizar_animado("out", _roteiro(), dry_run=True)
            assert normalizadas
            assert anterior.read_bytes() == b"anterior"
        else:
            resultado = animado.renderizar_animado("out", _roteiro(), dry_run=True)
            assert resultado["mp4"] == "short.mp4"
            assert resultado["metricas"]["renderizado"] is True
            assert Path("out/short.mp4").read_bytes() == b"mp4"
            assert Path(normalizadas[0]) == Path("out/t2/piloto_recortes.mp4")
        # cleanup: nenhum temporário de publicação fica para trás
        assert not [p for p in (tmp_path / "out").iterdir()
                    if p.name.startswith("short.mp4.")]
        assert len(chamadas) == 2
        assert chamadas[0] == chamadas[1]
        assert not list(Path(raiz).iterdir())
    assert not Path("out/t2/kit").exists()


def test_publicacao_do_short_mp4_sucesso_e_troca_atomica(tmp_path):
    origem = tmp_path / "t2" / "piloto_recortes.mp4"
    origem.parent.mkdir()
    origem.write_bytes(b"novo")
    destino = tmp_path / "short.mp4"
    destino.write_bytes(b"antigo")

    animado._copiar_video_atomico(origem, destino)

    assert destino.read_bytes() == b"novo"
    # só o destino, nenhum temporário de publicação
    assert sorted(p.name for p in tmp_path.iterdir()) == ["short.mp4", "t2"]


def test_publicacao_do_short_mp4_vazio_preserva_o_anterior(tmp_path):
    origem = tmp_path / "piloto_recortes.mp4"
    origem.write_bytes(b"")
    destino = tmp_path / "short.mp4"
    destino.write_bytes(b"antigo")

    with pytest.raises(RuntimeError, match="vídeo final válido"):
        animado._copiar_video_atomico(origem, destino)

    assert destino.read_bytes() == b"antigo"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("short.mp4.")]


def test_publicacao_do_short_mp4_copia_parcial_preserva_o_anterior(
        tmp_path, monkeypatch):
    origem = tmp_path / "piloto_recortes.mp4"
    origem.write_bytes(b"novo")
    destino = tmp_path / "short.mp4"
    destino.write_bytes(b"antigo")

    def copy2_quebrado(src, dst, **kwargs):
        Path(dst).write_bytes(b"parc")  # metade da cópia antes de falhar
        raise OSError("disco cheio")

    monkeypatch.setattr(animado.shutil, "copy2", copy2_quebrado)
    with pytest.raises(OSError, match="disco cheio"):
        animado._copiar_video_atomico(origem, destino)

    assert destino.read_bytes() == b"antigo"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("short.mp4.")]


def test_publicacao_do_short_mp4_copia_truncada_preserva_o_anterior(
        tmp_path, monkeypatch):
    """copy2 que trunca SEM levantar erro não pode publicar o short.mp4."""
    origem = tmp_path / "piloto_recortes.mp4"
    origem.write_bytes(b"novo-conteudo")
    destino = tmp_path / "short.mp4"
    destino.write_bytes(b"antigo")

    def copy2_truncado(src, dst, **kwargs):
        Path(dst).write_bytes(b"no")  # cópia pela metade, sem exceção
        return dst

    monkeypatch.setattr(animado.shutil, "copy2", copy2_truncado)
    with pytest.raises(RuntimeError, match="diferente da origem"):
        animado._copiar_video_atomico(origem, destino)

    assert destino.read_bytes() == b"antigo"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("short.mp4.")]


def test_publicacao_do_short_mp4_destino_symlink_nao_escreve_no_alvo(tmp_path):
    """Destino symlink: troca a entrada do episódio, o arquivo apontado fica intacto."""
    alvo = tmp_path / "video-compartilhado.mp4"
    alvo.write_bytes(b"alvo intacto")
    destino = tmp_path / "short.mp4"
    destino.symlink_to(alvo)
    origem = tmp_path / "t2" / "piloto_recortes.mp4"
    origem.parent.mkdir()
    origem.write_bytes(b"novo")

    animado._copiar_video_atomico(origem, destino)

    assert alvo.read_bytes() == b"alvo intacto"
    assert not destino.is_symlink()
    assert destino.read_bytes() == b"novo"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("short.mp4.")]


def test_publicacao_do_short_mp4_falha_sem_anterior_nao_cria_destino(tmp_path):
    origem = tmp_path / "piloto_recortes.mp4"
    origem.write_bytes(b"")
    destino = tmp_path / "short.mp4"

    with pytest.raises(RuntimeError, match="vídeo final válido"):
        animado._copiar_video_atomico(origem, destino)

    assert not destino.exists()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("short.mp4.")]


@pytest.mark.parametrize(("texto", "esperado"), [
    ("one two three four five six", ["one two three", "four five six"]),
    ("one two, three four five six", ["one two,", "three four five", "six"]),
])
def test_srt_agrupa_palavras_como_legenda_tsx(tmp_path, texto, esperado):
    from dramamuse.verificar import _eventos_srt

    props = tmp_path / "props.json"
    palavras = [{"t": token, "ini": i * 0.5, "fim": i * 0.5 + 0.4}
                for i, token in enumerate(texto.split())]
    props.write_text(json.dumps({"cenas": [{"ini": 0.0, "fim": 3.0}],
                                 "palavras": palavras}))
    srt = animado._escrever_legendas(tmp_path, {"props": {"recortes": props}})
    eventos = _eventos_srt(srt)
    assert [fala for _, _, fala in eventos] == esperado
    assert eventos[0][0] == 0.0
    assert eventos[-1][1] == 3.0
    assert [fim for _, fim, _ in eventos[:-1]] == [ini for ini, _, _ in eventos[1:]]


def test_sfx_fontes_sidecar_formato_e_filtro(tmp_path):
    # sidecar versionado do repo: vazio e válido (até alguém preencher)
    assert animado.carregar_sfx_fontes() == {}
    dados = {
        "schema": 1,
        "fontes": {
            "whistle_7.mp3": {"pagina": "https://exemplo/p/1",
                              "autor": "Fulano", "licenca": "Pixabay"},
            "bark_4.mp3": {"pagina": "https://exemplo/p/2"},
        },
    }
    caminho = tmp_path / "sfx_fontes.json"
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    fontes = animado.carregar_sfx_fontes(caminho)
    assert list(fontes) == ["whistle_7.mp3"]

    origem = tmp_path / "sfx"
    origem.mkdir()
    (origem / "whistle_7.mp3").write_bytes(b"1")
    (origem / "bark_4.mp3").write_bytes(b"2")
    pasta, ignorados = animado._preparar_sfx_licenciado(
        origem, fontes, tmp_path / "licenciado")
    assert pasta == tmp_path / "licenciado"
    assert [p.name for p in pasta.iterdir()] == ["whistle_7.mp3"]
    assert ignorados == ["bark_4.mp3"]


def test_imagens_do_t2_acumulam_custo_e_nao_caem_no_minimax(tmp_path, monkeypatch):
    from dramamuse import minimax, remotion_m4

    chamadas: dict = {"runware": 0, "minimax": 0}

    def runware(prompt, destino, aspect, custo=None):
        chamadas["runware"] += 1
        assert custo is custo_runware
        Path(destino).write_bytes(b"png")

    def minimax_imagem(*a, **k):
        chamadas["minimax"] += 1
        raise AssertionError("MiniMax não pode ser chamado no T2")

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", runware)
    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax", minimax_imagem)
    monkeypatch.setattr(remotion_m4, "recortes_provedor_ativo", lambda: "runware")
    monkeypatch.setattr(minimax, "chaves_runware", lambda: ["k"])
    monkeypatch.delenv(animado.ENV_SO_PROPS, raising=False)

    custo_runware = {"teto_usd": 1.0, "real_usd": 0.0, "estimado_usd": 0.0,
                     "imagens": {}}

    def fake_executar(caminho, saida, **kwargs):
        t2 = Path(saida)
        assert kwargs["gerar_imagem"]("p", t2 / "a.png", "1:1") is True
        (t2 / "audio").mkdir(parents=True, exist_ok=True)
        (t2 / "audio" / "mix.mp3").write_bytes(b"mix")
        (t2 / "img").mkdir(parents=True, exist_ok=True)
        (t2 / "props_recortes.json").write_text("{}", encoding="utf-8")
        return {"narracao": {"palavras": [], "duracao_s": 1.0},
                "roteiro": {}, "imagens": {}, "renders": {},
                "props": {"recortes": t2 / "props_recortes.json"}}

    monkeypatch.setattr(animado.PILOTO, "executar", fake_executar)
    monkeypatch.setenv(animado.ENV_SO_PROPS, "1")
    resultado = animado.renderizar_animado(
        str(tmp_path), _roteiro(), dry_run=True, custo_runware=custo_runware)

    assert chamadas == {"runware": 1, "minimax": 0}
    assert resultado["custo_runware"] is custo_runware


def _md5_video(caminho: Path) -> str:
    """MD5 dos pacotes do stream de vídeo (prova de `-c:v copy`)."""
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(caminho), "-map", "0:v:0",
         "-c", "copy", "-f", "md5", "-"],
        capture_output=True, text=True, check=True)
    return r.stdout.strip()


def _cor_video(caminho: Path) -> dict:
    resultado = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=color_range,color_space,color_transfer,color_primaries",
         "-of", "json", str(caminho)],
        capture_output=True, text=True, check=True)
    return json.loads(resultado.stdout)["streams"][0]


def test_normalizar_loudness_passa_timeout_ao_ffmpeg(tmp_path, monkeypatch):
    """O passe final do loudnorm do T2 roda o ffmpeg com um teto de tempo finito."""
    from dramamuse import render

    mp4 = tmp_path / "mix.mp4"
    mp4.write_bytes(b"nao importa")
    medicoes = []

    def fake_medido(caminho, **kw):
        medicoes.append(kw)
        return "loudnorm=I=-14"

    monkeypatch.setattr(render, "_loudnorm_medido", fake_medido)
    chamadas = []

    def fake_run(cmd, **kw):
        chamadas.append(kw)
        Path(cmd[-1]).write_bytes(b"saida")  # o ffmpeg gravaria o temporario
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    animado.normalizar_loudness(mp4)

    assert medicoes, "normalizar_loudness nao mediu o loudness"
    assert medicoes[0].get("timeout") == animado.TIMEOUT_LOUDNORM_S
    assert chamadas, "normalizar_loudness nao chamou subprocess.run"
    assert chamadas[0].get("timeout") == animado.TIMEOUT_LOUDNORM_S


def test_normalizar_loudness_timeout_apaga_temporario(tmp_path, monkeypatch):
    """TimeoutExpired apaga o `.loudnorm.mp4` parcial e sobe erro claro em pt-BR."""
    from dramamuse import render

    mp4 = tmp_path / "mix.mp4"
    mp4.write_bytes(b"nao importa")
    medicoes = []

    def fake_medido(caminho, **kw):
        medicoes.append(kw)
        return "loudnorm=I=-14"

    monkeypatch.setattr(render, "_loudnorm_medido", fake_medido)
    tmp = mp4.with_name(mp4.name + ".loudnorm.mp4")

    def fake_run(cmd, **kw):
        tmp.write_bytes(b"parcial")  # ffmpeg travado deixou o arquivo pela metade
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(TimeoutError, match="normalização de loudness"):
        animado.normalizar_loudness(mp4)

    assert medicoes[0].get("timeout") == animado.TIMEOUT_LOUDNORM_S
    assert not tmp.exists(), "o temporario .loudnorm.mp4 deveria ter sido apagado"


def test_normalizar_loudness_timeout_na_medicao_apaga_parcial(
        tmp_path, monkeypatch):
    """Parcial de uma tentativa anterior não sobrevive a um novo timeout."""
    from dramamuse import render

    mp4 = tmp_path / "mix.mp4"
    mp4.write_bytes(b"nao importa")
    tmp = mp4.with_name(mp4.name + ".loudnorm.mp4")
    tmp.write_bytes(b"parcial de tentativa interrompida")

    def fake_medido(caminho, **kw):
        assert not tmp.exists(), "o parcial deveria sumir antes da medição"
        raise TimeoutError("medição estourou")

    monkeypatch.setattr(render, "_loudnorm_medido", fake_medido)
    with pytest.raises(TimeoutError):
        animado.normalizar_loudness(mp4)

    assert not tmp.exists(), "o parcial deveria ter sido apagado"


def test_normalizar_loudness_entrega_faixa_sem_reencodar_video(tmp_path):
    from dramamuse.contrato import perfil
    from dramamuse.verificar import _lufs

    mp4 = tmp_path / "mix-baixo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "color=c=0x202020:s=160x284:r=30:d=3",
         "-f", "lavfi", "-i", "aevalsrc=0.02*sin(2*PI*220*t):s=48000:d=3.3",
         "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", "-colorspace", "bt470bg",
         "-color_primaries", "bt470bg", "-color_trc", "gamma28",
         "-c:a", "aac", "-ar", "48000",
         str(mp4)], check=True)

    contrato = perfil("en_folclore")
    assert _lufs(str(mp4)) < contrato.lufs[0]  # mix do piloto ~-19,5 LUFS
    video_antes = _md5_video(mp4)
    cor_antes = _cor_video(mp4)
    assert cor_antes["color_space"] == "bt470bg"

    animado.normalizar_loudness(mp4, contrato)

    medido = _lufs(str(mp4))
    assert contrato.lufs[0] <= medido <= contrato.lufs[1]
    assert _md5_video(mp4) == video_antes
    assert _cor_video(mp4) == cor_antes
    duracoes = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=duration",
        "-of", "csv=p=0", str(mp4)], text=True)
    video, audio = map(float, duracoes.split())
    assert abs(video - audio) < 1 / 30


def test_slug_do_episodio_ignora_a_pasta_de_staging():
    assert animado._slug_do_episodio(Path("out/o-silbon")) == "o_silbon"
    assert animado._slug_do_episodio(
        Path("out/.o-silbon.staging-ab12cd")) == "o_silbon"
    assert animado._slug_do_episodio(
        Path("out/.o-silbon.staging-preflight")) == "o_silbon"


def test_prompt_do_minimo_veda_recorte_do_narrador():
    regras = animado._regras()
    assert "NARRATOR" in regras
    assert "first person" in regras
    assert "mascot" in regras
    assert "protagonist" in regras
    assert "never create" in regras.lower()
    prompt = animado._prompt_usuario(_roteiro())
    assert "NARRATOR" in prompt


def test_validacao_remove_recorte_do_narrador_no_minimo(capsys):
    minimo = animado.montar_minimo(_roteiro(), dry_run=True)
    ego = {"id": "narrador", "tipo": "recorte", "papel": "personagem",
           "nomes": ["I", "me"], "sujeito": "a boy who tells the story"}
    minimo["assets"].append(ego)
    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert "narrador" not in [a["id"] for a in minimo["assets"]]
    assert "removido" in capsys.readouterr().out


def test_piloto_preserva_ponto_de_vista_e_silencio_entre_cenas(tmp_path):
    roteiro = _roteiro()
    roteiro["roteiro_template"] = {"template": "pesadelo", "variantes": {"pessoa": "segunda"}}
    prompt = animado._prompt_usuario(roteiro)
    assert "first person" not in prompt and "boy about 10" not in prompt
    props = tmp_path / "props.json"
    props.write_text(json.dumps({
        "cenas": [{"ini": 0, "fim": 3}, {"ini": 3, "fim": 6}],
        "palavras": [{"t": "Run", "ini": 0.25, "fim": 0.5},
                     {"t": "now.", "ini": 0.6, "fim": 1.2},
                     {"t": "Wait.", "ini": 3.4, "fim": 4.2}],
    }))
    srt = Path(animado._escrever_legendas(tmp_path, {"props": {"recortes": props}})).read_text()
    assert "00:00:00,000 --> 00:00:03,000" in srt
    assert "00:00:03,400 --> 00:00:06,000" in srt


@pytest.mark.parametrize("formato,quantidade", [("top5", 5), ("duelo", 2)])
def test_elenco_mostra_apenas_nomes_falados_em_ordem_de_entrada(formato, quantidade):
    nomes = ["Headless Horseman", "Curupira", "Boitatá", "Iara", "Mapinguari"][:quantidade]
    roteiro = {"roteiro_template": {"template": formato},
               "cenas": [{"fala": " versus ".join(nomes)}]}
    assets = [{"id": f"id_{i}", "papel": "monstro", "nomes": ["He", nome]}
              for i, nome in enumerate(nomes)]
    minimo = {"assets": assets[::-1]}
    cenas = [{"camadas": [{"id": a["id"], "src": a["id"] + ".png"}]} for a in assets]
    props = {"cenas": cenas + cenas}
    elenco = animado._elenco(roteiro, minimo, props)
    assert elenco["formato"] == formato
    assert [f["nome"] for f in elenco["figuras"]] == nomes
    assert [f["cena"] for f in elenco["figuras"]] == list(range(quantidade))
    assert animado._elenco(roteiro, minimo, {"cenas": cenas[:-1]}) is None
    for nome in ("Ghost", "Curupira", "Id_0"):
        assets[0]["nomes"] = [nome]
        assert animado._elenco(roteiro, minimo, props) is None


def test_duelo_refaz_direcao_incompleta_antes_de_gerar_imagens(monkeypatch):
    roteiro = _roteiro()
    roteiro["roteiro_template"] = {"template": "duelo"}
    respostas = []

    def completar(mensagens):
        respostas.append(mensagens)
        return json.dumps(_minimo_para_llm())

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(recuperacao.Permanente, match="2 distinct monster cutouts"):
        animado.montar_minimo(roteiro, dry_run=False)
    assert len(respostas) == 2
    assert "2 distinct monster cutouts" in respostas[1][-1]["content"]


def _roteiro_roleta() -> dict:
    return {
        "titulo": "Who Is It Tonight",
        "cenas": [
            {"fala": "Who is it tonight?"},
            {"fala": "I heard it outside my window."},
            {"fala": "I never opened the door."},
        ],
    }


def _minimo_roleta_valido() -> dict:
    roteiro = _roteiro_roleta()
    minimo = animado.montar_minimo(roteiro, dry_run=True)
    for chave in ("perfil", "formato"):
        minimo.pop(chave)
    return minimo


def _minimo_roleta_com_dois_monstros() -> dict:
    invalido = _minimo_roleta_valido()
    monstro = next(a for a in invalido["assets"] if a["papel"] == "monstro")
    outro = json.loads(json.dumps(monstro))
    outro["id"] = "monstro2"
    invalido["assets"].append(outro)
    return invalido


def test_roleta_invalida_com_dois_monstros_ganha_retry_e_segunda_valida(monkeypatch):
    respostas = [
        json.dumps(_minimo_roleta_com_dois_monstros()),
        json.dumps(_minimo_roleta_valido()),
    ]
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return respostas[len(chamadas) - 1]

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(_roteiro_roleta(), dry_run=False, roleta=True)

    assert len(chamadas) == 2
    assert "exatamente um asset de monstro" in chamadas[1][-1]["content"]
    assert minimo["roleta"]["pergunta"] == "Who is it tonight?"
    assert len(minimo["roleta"]["criaturas"]) >= animado.PILOTO.ROLETA_MIN_CRIATURAS


def test_roleta_com_dois_monstros_nas_duas_tentativas_levanta_permanente(monkeypatch):
    invalido = json.dumps(_minimo_roleta_com_dois_monstros())
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return invalido

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(
        recuperacao.Permanente, match="exatamente um asset de monstro"):
        animado.montar_minimo(_roteiro_roleta(), dry_run=False, roleta=True)
    assert len(chamadas) == 2


def test_roleta_descarta_cache_incompativel_e_remonta_pelo_llm(tmp_path, monkeypatch):
    pasta_t2 = tmp_path / "t2"
    pasta_t2.mkdir()
    (pasta_t2 / "roteiro_minimo.json").write_text(
        json.dumps(_minimo_roleta_com_dois_monstros()), encoding="utf-8")
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(_minimo_roleta_valido())

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(
        _roteiro_roleta(), dry_run=False, pasta=str(tmp_path), roleta=True)

    assert len(chamadas) == 1
    assert minimo["roleta"]["pergunta"] == "Who is it tonight?"


@pytest.mark.parametrize("aspectos", [[1.07, 0.62], [1.35], [0.4]])
def test_elenco_cabe_no_plano_geral_e_foco_acompanha_criatura(aspectos):
    figuras = [{"src": f"{i}.png", "id": str(i), "aspecto": aspecto, "papel": "monstro",
                "silhueta": True, "altura": 1.05, "x": 0.5, "y": 0.78}
               for i, aspecto in enumerate(aspectos)]
    cena = {"camadas": figuras, "planos": [{"ini": i} for i in range(4)]}
    animado._enquadrar_elenco({"cenas": [cena]}, {"figuras": figuras})
    caixas = []
    for f in figuras:
        raio = f["altura"] * f["aspecto"] * 1920 / 1080 / 2
        caixas.append((f["x"] - raio, f["x"] + raio))
        assert not f["silhueta"]
        assert f["y"] - f["altura"] >= 0.14
    assert all(0.05 <= esq < direita <= 0.95 for esq, direita in caixas)
    assert all(a[1] < b[0] for a, b in zip(caixas, caixas[1:], strict=False))
    assert {plano["alvo"] for plano in cena["planos"]} == {None, *(f["id"] for f in figuras)}


def test_top5_separa_pistas_do_rosto_na_abertura():
    cena = {"camadas": [{"src": "boots.png", "id": "boots", "aspecto": 1.3},
                        {"src": "paper.png", "id": "paper", "aspecto": 0.9}],
            "mascote": {"altura": 0.32, "y": 0.9}, "planos": [{"ini": 0}, {"ini": 3}]}
    animado._enquadrar_elenco({"cenas": [cena]}, {"formato": "top5", "figuras": []})
    m = cena["mascote"]
    assert all(p["y"] < m["y"] - m["altura"] for p in cena["camadas"])
    assert cena["planos"][1]["alvo"] == "boots"
