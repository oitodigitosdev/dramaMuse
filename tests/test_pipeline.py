import pytest
"""Pipeline ponta a ponta em dry-run, com video curto para o teste ser rapido."""
import json
import os
from pathlib import Path

from pytest import mark

from dramamuse import pipeline


@pytest.mark.parametrize(
    ("falhas_remotion", "falhas_ffmpeg", "renderer", "codigo"),
    [
        (("loudness",), (), "ffmpeg", 0),
        (("imagens",), (), "remotion_m4", 1),
        (("loudness", "palavras"), (), "remotion_m4", 1),
        (("quadro_ilegivel",), (), "ffmpeg", 0),
        (("mp4_ilegivel",), (), "ffmpeg", 0),
        (("loudness",), ("loudness",), "ffmpeg", 1),
    ],
)
def test_fallback_do_remotion_e_portao_final(
    tmp_path, monkeypatch, falhas_remotion, falhas_ffmpeg, renderer, codigo,
):
    import json
    import sys
    from dataclasses import asdict

    from PIL import UnidentifiedImageError

    from conftest import CRED_PADRAO
    from dramamuse import artifacts, cli, llm, minimax, remotion_m4, render, verificar
    from dramamuse.contrato import Checagem

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("DRAMAMUSE_RENDERER", "remotion_m4")
    monkeypatch.setenv("GEMINI_API_KEY", "chave-ficticia-do-preflight")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr("dramamuse.temas.jev_offline", lambda *_: None)
    trilha = tmp_path / "trilha.mp3"
    trilha.write_bytes(b"trilha de teste")
    trilha.with_suffix(".credito.txt").write_text(CRED_PADRAO, encoding="utf-8")
    chamadas = []

    def roteiro(*args, **kwargs):
        chamadas.append("roteiro")
        return json.loads(_roteiro_json(22))

    def narrar(falas, pasta, *args, **kwargs):
        chamadas.append("voz")
        audio = Path(pasta) / "narracao.mp3"
        audio.write_bytes(b"voz de teste")
        for i in range(len(falas)):
            (Path(pasta) / f"fala-{i + 1:02d}.mp3").write_bytes(b"fala de teste")
        marcas = [
            {"word": palavra, "start_ms": i * 6700 + j * 250, "end_ms": i * 6700 + j * 250 + 220}
            for i, fala in enumerate(falas) for j, palavra in enumerate(fala.split())
        ]
        return {"audio": str(audio), "durs": [6.7] * len(falas), "ritmo": 10,
                "marcas": marcas, "sentencas": []}

    def imagem(prompt, destino, **kwargs):
        Path(destino).write_bytes(b"imagem de teste")
        return "minimax"

    entradas_remotion = {}

    def remotion(pasta, roteiro, imagens, audio, srt, destino, **kwargs):
        chamadas.append("remotion_m4")
        entradas_remotion.update({Path(p): Path(p).read_bytes() for p in
                                  [*imagens, audio, srt, str(Path(pasta) / "legendas.ass"),
                                   str(Path(pasta) / "roteiro.json")]})
        Path(destino).write_bytes(b"remotion_m4")
        (Path(pasta) / "remotion_episode.tsx").write_text("export {}", encoding="utf-8")
        return {"renderer": "remotion_m4", "mp4": "short.mp4",
                "m4_usage": [{"etapa": "geracao"}]}

    def ffmpeg(imagens, audio, ass, destino, **kwargs):
        chamadas.append("ffmpeg")
        assert all(Path(p) in entradas_remotion for p in [*imagens, audio, ass])
        assert all(p.read_bytes() == conteudo for p, conteudo in entradas_remotion.items())
        Path(destino).write_bytes(b"ffmpeg")
        return destino

    medir_real = verificar._medir

    def medir(pasta, *, gerar_prova=True):
        conteudo = (Path(pasta) / "short.mp4").read_text()
        atual = pipeline.ler_manifesto(pasta)["renderer"]
        assert atual == conteudo
        sha = artifacts.sha(Path(pasta) / "short.mp4")
        capa = json.loads((Path(pasta) / "capa.json").read_text())
        assert capa["short_sha256"] == sha
        falhas = falhas_remotion if atual == "remotion_m4" else falhas_ffmpeg
        if "mp4_ilegivel" in falhas:
            chamadas.append("candidato")
            return medir_real(pasta, gerar_prova=gerar_prova)
        checagens = [Checagem(nome, False, "medida de teste", "dentro do limite")
                     for nome in falhas if nome != "quadro_ilegivel"]
        if "quadro_ilegivel" in falhas:
            def quadro_incompleto(*_args):
                raise UnidentifiedImageError("ffmpeg nao devolveu um quadro")

            eventos = verificar._eventos_srt(str(Path(pasta) / "legendas.srt"))
            with monkeypatch.context() as m:
                m.setattr(verificar, "_quadro", quadro_incompleto)
                checagens.append(verificar._checar_legendas(
                    str(Path(pasta) / "short.mp4"), eventos, remotion=True))
        chamadas.append("portão" if gerar_prova else "candidato")
        return {"ok": not falhas, "perfil": "pt_40s", "short_sha256": sha,
                "checagens": [asdict(c) for c in checagens], "motivos": [c.motivo for c in checagens]}

    monkeypatch.setattr(llm, "gerar_roteiro", roteiro)
    monkeypatch.setattr(pipeline, "narrar", narrar)
    monkeypatch.setattr(pipeline, "_capa_do_frame0", lambda *_: None)
    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    monkeypatch.setattr(remotion_m4, "montar_remotion_m4", remotion)
    monkeypatch.setattr(render, "montar", ffmpeg)
    monkeypatch.setattr(verificar, "_medir", medir)

    episodio = pipeline.rodar_tema("tema", str(tmp_path / "out"), bgm=str(trilha))
    pasta = Path(episodio["pasta"])
    assert not (pasta / "verificacao.json").exists()
    assert not (pasta / "prova.jpg").exists()
    manifesto = pipeline.ler_manifesto(str(pasta))
    assert manifesto["renderer"] == renderer
    # O template entra no manifesto antes do render; sem env, o padrao e dossie.
    assert manifesto["template"] == "dossie"
    assert json.loads((pasta / "template.json").read_text())["origem"] == "padrao"
    if renderer == "ffmpeg":
        motivo = ("quadro de legenda ilegivel" if "quadro_ilegivel" in falhas_remotion
                  else "loudness: medida de teste")
        if "mp4_ilegivel" in falhas_remotion:
            motivo = "ffprobe nao leu o MP4"
        assert motivo in manifesto["renderer_fallback"]
    else:
        assert "renderer_fallback" not in manifesto

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--verificar", str(pasta)])
    with pytest.raises(SystemExit) as saida:
        cli.main()
    assert saida.value.code == codigo
    assert chamadas == ["roteiro", "voz", "remotion_m4", "candidato",
                        *(["ffmpeg"] if renderer == "ffmpeg" else []), "portão"]
    recibo = artifacts.matching_report(pasta)
    assert recibo["state"] == ("approved" if codigo == 0 else "rejected")


def test_reaproveitar_roteiro_legado(tmp_path):
    from dramamuse.pipeline import _normalizar_roteiro
    fala = " ".join(["palavra"] * 18)
    legado = {"titulo": "O poco", "narracao": "x",
              "cenas": [{"prompt_imagem": "p", "legenda": "Ninguem acreditou " + fala}]
              + [{"prompt_imagem": "p2", "texto": fala}] * 5}
    r = _normalizar_roteiro(legado, "tema")
    assert r["cenas"][0]["fala"] == "Ninguem acreditou " + fala
    assert r["cenas"][1]["fala"] == fala
    assert r["metadados"]["titulo_post"] == "O poco"


def test_reaproveitar_recusa_roteiro_fora_do_contrato():
    import pytest
    from dramamuse.pipeline import _normalizar_roteiro
    curto = {"titulo": "O poco", "cenas": [{"prompt_imagem": "p", "fala": "Ninguem acreditou"}]}
    with pytest.raises(ValueError) as e:
        _normalizar_roteiro(curto, "tema")
    assert str(e.value) == ("roteiro fora do contrato: cenas: 1 (esperado 5 a 7); "
                            "palavras: 2 (esperado 90 a 140)")


PALAVRAS_POR_SEGUNDO = 3.25  # no ritmo base (+10%) do edge-tts


def _tts_falso(chamadas, pps=PALAVRAS_POR_SEGUNDO):
    """Duracao proporcional as palavras e a 1/velocidade, como o edge-tts."""
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        chamadas.append(ritmo)
        durs = [len(f.split()) / pps * 1.10 / (1 + ritmo / 100) for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}
    return sintetizar


def test_rate_ajustado_leva_narracao_de_36s_para_o_contrato(monkeypatch, tmp_path):
    from dramamuse import pipeline, tts
    chamadas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(chamadas))
    falas = [" ".join(["noite"] * 19)] * 6 + [" ".join(["noite"] * 3)]  # 117 palavras = 36,0s

    n = pipeline.narrar(falas, str(tmp_path))

    assert chamadas == [10, 0]
    assert round(n["duracao_base"], 1) == 36.0
    assert round(sum(n["durs"]), 1) == 39.6
    assert {s["ritmo"] for s in n["sentencas"]} == {0}


def _roteiro_json(palavras_por_cena):
    import json
    return json.dumps({"titulo": "t", "metadados": {"titulo_post": "O porteiro abriu a caixa"},
                       "cenas": [{"fala": " ".join(["noite"] * palavras_por_cena),
                                  "prompt_imagem": "a 40-year-old man"}] * 6})


def test_narracao_fora_da_faixa_para_sem_imagem_e_sem_reescrever(monkeypatch, tmp_path):
    from dramamuse import llm, minimax, pipeline, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso([]))
    pedidos = []

    def llm_falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return _roteiro_json(18)  # 108 palavras; o ajuste de ritmo do PT nao chega em 38s
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    imagens = []
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))

    import pytest
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))

    assert len(pedidos) == 1
    assert imagens == []


def test_duracao_fora_na_reescrita_falha_antes_do_minimax(monkeypatch, tmp_path):
    """Duracao nao consome as 3 tentativas de qualidade: 1 roteiro aprovado + 1
    reescrita julgada. Se ainda nao cabe, rejeita sem imagem (e sem publicar)."""
    from dramamuse import llm, minimax, pipeline, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    julgamentos = []
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro",
                        lambda *a, **k: julgamentos.append(a[0] if a else None) or (9.0, "ok"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso([]))
    pedidos = []
    monkeypatch.setattr(llm, "_chamar_llm",
                        lambda *a, **k: pedidos.append(a) or _roteiro_json(17))  # 102 palavras
    imagens = []
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))

    import pytest
    with pytest.raises(RuntimeError, match=r"voz medida 34\.5s fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert imagens == []
    assert len(pedidos) == 1
    assert len(julgamentos) == 1


def test_narrar_lista_de_estilos_vazia_e_ausencia_de_presets(monkeypatch, tmp_path):
    from dramamuse import pipeline, tts
    from dramamuse.contrato import EN_FOLCLORE

    vistos = []

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10,
                   estilos=None, *, estilos_edge=None):
        vistos.append((list(estilos or []), estilos_edge))
        return "narracao.mp3", [], [], [1.0] * len(falas), {"provedor_tts": "edge"}

    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    n = pipeline.narrar(["one two three", "four five six"], str(tmp_path),
                        ct=EN_FOLCLORE, estilos=[])

    assert len(n["durs"]) == 2
    assert len(vistos) == 1
    estilos, estilos_edge = vistos[0]
    assert len(estilos) == 2 and all(estilos)
    assert estilos_edge is None


def test_roteiro_de_98_palavras_que_cabe_com_rate_passa_sem_reescrita(monkeypatch, tmp_path):
    import json
    from dramamuse import llm, minimax, pipeline, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    chamadas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(chamadas, pps=2.6))  # 37,7s
    pedidos = []
    roteiro = json.dumps({"titulo": "t", "metadados": {"titulo_post": "O motorista olhou o banco"},
                          "cenas": [{"fala": " ".join(["noite"] * 14),
                                     "prompt_imagem": "a 40-year-old man"}] * 7})
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: pedidos.append(a) or roteiro)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError("parou nas imagens")))

    import pytest
    with pytest.raises(RuntimeError, match="parou nas imagens"):
        pipeline.rodar_tema("tema", str(tmp_path))

    assert len(pedidos) == 1
    assert chamadas == [10, 4]


import pytest

@pytest.fixture(autouse=True)
def configuracao_provedores_fake(monkeypatch, request):
    for nome in ("META_API_KEY", "MINIMAX_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.setenv(nome, "fixture-offline")


def test_etapa_tts_narra_uma_vez_sem_reescrever(monkeypatch, tmp_path):
    """A reescrita de duracao troca roteiro/estilos: a etapa devolve esse estado e
    `gravar`/trilha recebem o roteiro novo, nao o de antes da reescrita."""
    from dramamuse import llm, pipeline, recuperacao
    from dramamuse.contrato import CONTRATO

    def roteiro_de(cenas: int, palavras: int) -> dict:
        return {"titulo": "t", "narracao": " ".join(["noite"] * (cenas * palavras)),
                "cenas": [{"fala": " ".join(["noite"] * palavras)} for _ in range(cenas)]}

    novo = roteiro_de(7, 22)
    duracoes = iter(([33.2], [40.0]))
    eventos = []

    def narrar_falso(falas, pasta, voz=None, dry_run=False, ct=None, estilos=None):
        eventos.append("narrar")
        return {"audio": os.path.join(pasta, "narracao.mp3"), "marcas": [],
                "sentencas": [], "durs": next(duracoes), "ritmo": 10,
                "duracao_base": 33.2}

    monkeypatch.setattr(pipeline, "narrar", narrar_falso)
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: novo)

    saida, roteiro, estilos = pipeline._etapa_tts(
        str(tmp_path), roteiro_de(6, 18), None, ct=CONTRATO, voz=None,
        dry_run=False)

    assert eventos == ["narrar"]
    assert saida["audio"] == "narracao.mp3"
    assert saida["durs"] == [33.2]
    assert roteiro is not novo
    assert estilos is None
    assert "reescrita_duracao" not in recuperacao.carregar(str(tmp_path))


@pytest.mark.parametrize("modo", ["feliz", "erro_remotion", "reprovacao_remotion"])
def test_remotion_m4_gera_so_imagem01_e_completa_no_fallback_ffmpeg(
        tmp_path, monkeypatch, modo):
    """No remotion_m4 so a capa/frame 0 (imagem-01.png) e paga antes do render;
    o resto das imagens do plano visual so entra quando o ffmpeg assume."""
    from pathlib import Path

    from PIL import Image

    from conftest import CRED_PADRAO
    from dramamuse import llm, minimax, pipeline, remotion_m4, render, tts, verificar
    from dramamuse.contrato import EN_FOLCLORE

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_RENDERER", "remotion_m4")
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-ficticia")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-ficticia")

    trilha = tmp_path / "trilha.mp3"
    trilha.write_bytes(b"trilha de teste")
    trilha.with_suffix(".credito.txt").write_text(CRED_PADRAO, encoding="utf-8")

    roteiro = llm._modelo_local_en("tema")
    roteiro["humor_bgm"] = "noturno_neutro"
    # O modelo local nasce para o dry-run (que pula os portoes de abertura); com
    # dry_run=False ele precisa do gancho_tela do episodio real para nao parar
    # antes da etapa de imagens.
    roteiro["gancho_tela"] = {
        "texto": "THE NIGHT BUS",
        "imagem_frame0": roteiro["cenas"][0]["imagens"][0]["descricao"],
    }
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: roteiro)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))

    def narrar(falas, pasta, *args, **kwargs):
        audio = Path(pasta) / "narracao.mp3"
        audio.write_bytes(b"voz de teste")
        durs = [9.0] * len(falas)
        marcas, sentencas, inicio = [], [], 0.0
        for fala, dur in zip(falas, durs, strict=True):
            palavras = tts.distribuir_palavras(
                fala, round(inicio * 1000), round((inicio + dur) * 1000))
            marcas.extend(palavras)
            sentencas.append({"inicio": inicio, "fim": inicio + dur,
                              "palavras": palavras, "ritmo": 10})
            inicio += dur
        return {"audio": str(audio), "durs": durs, "ritmo": 10,
                "marcas": marcas, "sentencas": sentencas}

    monkeypatch.setattr(pipeline, "narrar", narrar)
    monkeypatch.setattr(pipeline, "_capa_do_frame0", lambda *_: None)

    geradas = []

    def gerar_imagem(prompt, destino, **kwargs):
        Image.new("RGB", (8, 8), (12, 12, 12)).save(destino)
        geradas.append(Path(destino).name)
        return "runware"

    monkeypatch.setattr(minimax, "gerar_imagem", gerar_imagem)

    antes_do_remotion = {}

    def remotion(pasta, roteiro, imagens, audio, srt, destino, **kwargs):
        antes_do_remotion["imagens"] = sorted(Path(p).name for p in imagens)
        if modo == "erro_remotion":
            raise RuntimeError("remotion quebrou de proposito")
        Path(destino).write_bytes(b"remotion_m4")
        (Path(pasta) / "remotion_episode.tsx").write_text(
            "export const Episode = () => null;", encoding="utf-8")
        return {"renderer": "remotion_m4", "mp4": "short.mp4",
                "m4_usage": [{"etapa": "geracao"}]}

    monkeypatch.setattr(remotion_m4, "montar_remotion_m4", remotion)

    def planejar_tomadas(durs, imagens, **kwargs):
        return [{"imagem": str(p), "duracao_s": 3.0,
                 "movimento": ("zoom", "pan")[i % 2]}
                for i, p in enumerate(imagens)]

    def montar_tomadas(pasta, tomadas, audio, ass, destino, **kwargs):
        Path(destino).write_bytes(b"ffmpeg")
        return destino

    monkeypatch.setattr(render, "planejar_tomadas", planejar_tomadas)
    monkeypatch.setattr(render, "montar_tomadas", montar_tomadas)

    motivo = ("portao de teste reprovou o remotion"
              if modo == "reprovacao_remotion" else None)
    monkeypatch.setattr(verificar, "motivo_fallback_remotion", lambda pasta: motivo)

    pipeline._gerar_episodio(str(tmp_path), "tema", bgm=str(trilha),
                             ct=EN_FOLCLORE)

    total = sum(len(c["imagens"]) for c in roteiro["cenas"])
    completas = [f"imagem-{i:02d}.png" for i in range(1, total + 1)]
    manifesto = pipeline.ler_manifesto(str(tmp_path))
    # Em qualquer modo, o remotion so recebe (e so existe) a imagem-01.png.
    assert antes_do_remotion["imagens"] == ["imagem-01.png"]
    if modo == "feliz":
        assert geradas == ["imagem-01.png"]
        assert sorted(p.name for p in tmp_path.glob("imagem-*.png")) == [
            "imagem-01.png"]
        assert manifesto["renderer"] == "remotion_m4"
        assert manifesto["imagens"] == ["runware"]
    else:
        assert geradas.count("imagem-01.png") == 1
        assert sorted(geradas) == completas
        assert sorted(p.name for p in tmp_path.glob("imagem-*.png")) == completas
        assert manifesto["renderer"] == "ffmpeg"
        assert manifesto["imagens"] == ["runware"] * total


@mark.parametrize("perfil, campo, valor, esperado", [
    ("pt_40s", "humor_bgm", "terror_psicologico", "terror_psicologico"),
    ("en_folclore", "humor", "relato_sobrenatural", "relato_sobrenatural"),
    ("pt_40s", "humor", "", "noturno_neutro"),
])
def test_imagens_paralelas_preservam_ordem_e_humor(
        monkeypatch, tmp_path, perfil, campo, valor, esperado):
    import threading
    from pathlib import Path
    import pytest
    from dramamuse import custo, llm, minimax, musica, recuperacao
    from dramamuse.contrato import PERFIS

    ct = PERFIS[perfil]
    monkeypatch.setenv("DRAMAMUSE_PERFIL", perfil)
    roteiro = llm._modelo_local_en("tema") if ct.tomadas else llm._modelo_local("tema")
    if campo != "humor_bgm":
        roteiro.pop("humor_bgm", None)
    roteiro[campo] = valor
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: roteiro)
    escolhido = []
    monkeypatch.setattr(musica, "escolher",
                        lambda *a, **k: escolhido.append(k.get("humor")) or None)
    barreira = threading.Barrier(4, timeout=2)
    saidas = []

    def gerar(prompt, destino, dry_run=False, **kwargs):
        assert custo.ativo()
        if int(Path(destino).stem.split("-")[-1]) <= 4:
            barreira.wait()
        Path(destino).write_bytes(b"imagem de teste")
        return Path(destino).name

    class FimDasImagens(Exception):
        pass

    def executar(pasta, etapa, funcao):
        if etapa == "tts":
            return {"audio": "narracao.mp3", "durs": [7.0] * 6}
        resultado = funcao()
        saidas.append(resultado)
        raise FimDasImagens

    monkeypatch.setattr(minimax, "gerar_imagem", gerar)
    monkeypatch.setattr(recuperacao, "executar", executar)
    with custo.execucao(tmp_path / "orcamento"), pytest.raises(FimDasImagens):
        pipeline._gerar_episodio(str(tmp_path), "tema", dry_run=True, ct=ct)
    prefixo = "imagem" if ct.tomadas else "cena"
    quantidade = sum(len(c["imagens"]) for c in roteiro["cenas"]) if ct.tomadas else len(roteiro["cenas"])
    nomes = [f"{prefixo}-{i:02d}.png" for i in range(1, quantidade + 1)]
    assert saidas == [{"imagens": nomes, "origens": nomes}]
    assert escolhido == [esperado]


@mark.parametrize("valor, erro", [
    ("inexistente", "desconhecido"),
    ("amostra", "não está ativo"),
])
def test_template_fixo_invalido_falha_antes_do_tts(tmp_path, monkeypatch, valor, erro):
    """A escolha do template vem antes de qualquer etapa paga: env ruim recusa
    o episodio sem chamar o TTS (nem imagem, nem roteiro)."""
    from dramamuse import tts
    from dramamuse.templates import registro

    # `animado` virou "ativo"; a regra de piloto fica com um template fictício.
    monkeypatch.setattr(registro, "REGISTRO", registro.REGISTRO + (
        registro.Template("amostra", "T9 Amostra", "piloto"),))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", valor)
    chamadas = []

    def sintetizar(*args, **kwargs):
        chamadas.append("tts")
        raise AssertionError("TTS nao deveria ser chamado")

    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)

    with pytest.raises(ValueError, match=erro):
        pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)

    assert chamadas == []


def test_dry_run_grava_template_dossie(tmp_path, monkeypatch):
    """Sem env de template, o dry-run continua gravando "template": "dossie"."""
    import json
    from pathlib import Path

    from dramamuse import capa, musica, render, tts

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_TEMPLATES_ROTACAO", raising=False)

    chamadas_t1 = []

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10,
                   estilos=None, estilos_edge=None):
        chamadas_t1.append("tts")
        durs = [6.6] * len(falas)
        sentencas = [{"inicio": i * 6.6, "fim": (i + 1) * 6.6, "palavras": [],
                      "ritmo": ritmo} for i in range(len(falas))]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "dry"}

    def imagem(prompt, destino, dry_run=False, **kwargs):
        chamadas_t1.append("imagem")
        Path(destino).write_bytes(b"png")
        return "placeholder"

    def montar(imagens, audio, ass, saida, **kwargs):
        chamadas_t1.append("render")
        Path(saida).write_bytes(b"short")
        return saida

    def queimar(video_in, capa_jpg, video_out):
        Path(video_out).write_bytes(Path(video_in).read_bytes())
        return video_out

    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(pipeline.minimax, "gerar_imagem", imagem)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)
    monkeypatch.setattr(render, "montar", montar)
    monkeypatch.setattr(capa, "queimar_no_frame0", queimar)

    episodio = pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)
    pasta = Path(episodio["pasta"])
    manifesto = pipeline.ler_manifesto(str(pasta))
    assert manifesto["template"] == "dossie"
    # O dossie continua rodando TTS, imagens e render do T1.
    assert chamadas_t1[0] == "tts"
    assert "imagem" in chamadas_t1
    assert chamadas_t1[-1] == "render"
    assert json.loads((pasta / "template.json").read_text()) == {
        "template": "dossie", "origem": "padrao"}


def _roteiro_en(cenas: int = 6) -> dict:
    falas = [" ".join(["word"] * 18) + "." for _ in range(cenas)]
    return {"titulo": "The Night Bus",
            "cenas": [{"fala": fala} for fala in falas],
            "metadados": {"titulo_post": "The Night Bus"}}

def _preparar_t2(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_PILOTO", "1")
    monkeypatch.setenv("DRAMAMUSE_T2_SO_PROPS", "1")
    monkeypatch.delenv("DRAMAMUSE_TEMPLATES_ROTACAO", raising=False)
    from dramamuse import musica, tts
    from dramamuse.templates import animado

    monkeypatch.setenv(animado.ENV_MASCOTE_DIR, str(tmp_path / "mascote"))
    monkeypatch.setenv(animado.ENV_SFX_DIR, str(tmp_path / "sfx"))
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)

    chamadas = []

    def proibido(*args, **kwargs):
        chamadas.append("t1")
        raise AssertionError("etapa do T1 nao deveria rodar no template animado")

    monkeypatch.setattr(pipeline, "narrar", proibido)
    monkeypatch.setattr(tts, "sintetizar_cenas", proibido)
    monkeypatch.setattr(pipeline.minimax, "gerar_imagem", proibido)
    return chamadas


def test_template_animado_nao_roda_etapas_do_t1(tmp_path, monkeypatch):
    """`animado` + flag do piloto: sem TTS/Runware do T1, manifesto T2."""
    chamadas = _preparar_t2(monkeypatch, tmp_path)
    roteiro = _roteiro_en()
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro",
                        lambda *a, **k: json.loads(json.dumps(roteiro)))

    episodio = pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)
    pasta = Path(episodio["pasta"])
    manifesto = pipeline.ler_manifesto(str(pasta))

    assert chamadas == []
    assert manifesto["template"] == "animado"
    assert manifesto["renderer"] == "remotion_t2"
    # telemetria da voz efetiva do T2 (dry-run narra sem provedor pago)
    assert manifesto["provedor_tts"] == "dry"
    assert episodio["mp4"] is None  # amostra --so-props: sem render de video
    assert json.loads((pasta / "template.json").read_text()) == {
        "template": "animado", "origem": "fixo"}
    assert (pasta / "t2" / "roteiro_minimo.json").is_file()
    # nenhum artefato do T1 foi gerado
    assert not (pasta / "narracao.mp3").exists()
    assert not list(pasta.glob("cena-*.png"))
    assert not list(pasta.glob("imagem-*.png"))
    assert (pasta / "post.md").is_file()


def test_animado_sem_mascote_para_antes_do_llm(tmp_path, monkeypatch):
    from dramamuse import recuperacao as rec
    from unittest.mock import Mock

    _preparar_t2(monkeypatch, tmp_path)
    monkeypatch.setattr(pipeline.custo, "preflight", lambda *a, **k: None)
    gerar_roteiro = Mock()
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro", gerar_roteiro)
    with pytest.raises(rec.Permanente, match="mascote do T2 ausente"):
        pipeline.rodar_tema("tema", str(tmp_path / "out"))
    gerar_roteiro.assert_not_called()


@pytest.mark.parametrize(("env", "teto_usd", "esperado"), [
    (None, None, 1.0),
    ("0.25", None, 0.25),
    ("0.25", 0.0, 0.0),
])
def test_animado_orcamento_runware_e_permanente_sem_tentativa(
        tmp_path, monkeypatch, env, teto_usd, esperado):
    from dramamuse import recuperacao as rec, remotion_m4
    from dramamuse.templates import animado

    _preparar_t2(monkeypatch, tmp_path)
    if env is None:
        monkeypatch.delenv("DRAMAMUSE_T2_TETO_USD", raising=False)
    else:
        monkeypatch.setenv("DRAMAMUSE_T2_TETO_USD", env)
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro", lambda *a, **k: _roteiro_en())
    monkeypatch.setattr(remotion_m4, "recortes_provedor_ativo", lambda: "runware")
    monkeypatch.setattr(pipeline.minimax, "chaves_runware", lambda: ["offline"])
    monkeypatch.setattr(remotion_m4, "_gerar_imagem_minimax",
                        lambda *a, **k: pytest.fail("MiniMax chamado"))
    rodadas = []
    gerar_runware = remotion_m4._gerar_imagem_runware

    def esgotar(prompt, destino, aspect, *, custo):
        assert custo["teto_usd"] == esperado
        custo["real_usd"] = esperado
        return gerar_runware(prompt, destino, aspect, custo=custo)

    def piloto(caminho, *, saida, gerar_imagem, **kwargs):
        rodadas.append(1)
        roteiro = {"assets": [{"id": "fundo", "tipo": "fundo", "sujeito": "rua"}]}
        animado.PILOTO.preparar_imagens(roteiro, Path(saida), False, gerar_imagem=gerar_imagem)

    monkeypatch.setattr(remotion_m4, "_gerar_imagem_runware", esgotar)
    monkeypatch.setattr(animado.PILOTO, "executar", piloto)
    out = tmp_path / "out"
    with pytest.raises(rec.Permanente, match="T2 animado: orçamento esgotado.*Runware"):
        pipeline.rodar_tema("tema", str(out), dry_run=True, teto_usd=teto_usd)
    assert rodadas == [1]
    estado = rec.carregar(str(out / "tema"))
    assert estado["tentativas"]["t2"] == 0
    assert estado["custo_runware"]["teto_usd"] == esperado
    assert not (out / "tema/short.mp4").exists()


def test_manter_staging_t2_considera_tentativa_e_midia_paga(tmp_path):
    staging = tmp_path / ".ep.staging-x"
    staging.mkdir()
    # sem marcador: staging vazio pode sair
    assert pipeline._estado_justifica_manter_staging({}, str(staging), False) is False
    # tentativa do T2 no sidecar já basta para preservar
    assert pipeline._estado_justifica_manter_staging(
        {"tentativas": {"t2": 1}}, str(staging), False) is True
    # mídia paga do piloto no t2/ também basta (TTS real no cache de tempos)
    t2 = staging / "t2"
    (t2 / "audio").mkdir(parents=True)
    (t2 / "audio" / "tempos.json").write_text("{}", encoding="utf-8")
    assert pipeline._estado_justifica_manter_staging({}, str(staging), False) is True
    # imagens reais no cache do piloto contam mesmo sem tempos
    (t2 / "audio" / "tempos.json").unlink()
    (t2 / "img" / "_cache_real").mkdir(parents=True)
    (t2 / "img" / "_cache_real" / "a.png").write_bytes(b"png")
    assert pipeline._estado_justifica_manter_staging({}, str(staging), False) is True


def test_template_animado_retomada_reusa_roteiro_minimo_preservado(tmp_path, monkeypatch):
    """Falha do piloto preserva roteiro/template/t2; a próxima rodada retoma
    sem chamar o LLM do roteiro nem o Jev e reaproveita o roteiro mínimo."""
    from dramamuse import recuperacao as rec
    from dramamuse import temas
    from dramamuse.templates import animado

    chamadas_t1 = _preparar_t2(monkeypatch, tmp_path)
    roteiros: list[str] = []
    real_gerar = pipeline.llm.gerar_roteiro

    def gerar(*args, **kwargs):
        roteiros.append("gerar")
        return real_gerar(*args, **kwargs)

    monkeypatch.setattr(pipeline.llm, "gerar_roteiro", gerar)
    jev: list[str] = []
    real_julgar = temas.julgar_roteiro

    def julgar(roteiro, *args, **kwargs):
        jev.append("jev")
        return real_julgar(roteiro, *args, **kwargs)

    monkeypatch.setattr(temas, "julgar_roteiro", julgar)

    real_executar = animado.PILOTO.executar

    def cai(*args, **kwargs):
        raise RuntimeError("piloto caiu")

    monkeypatch.setattr(animado.PILOTO, "executar", cai)

    saida = tmp_path / "out"
    with pytest.raises(RuntimeError, match="piloto caiu"):
        pipeline.rodar_tema("tema", str(saida), dry_run=True)

    destino = saida / "tema"
    # O staging incompleto FOI guardado pelo próprio pipeline (sidecar + t2/).
    assert (destino / "roteiro.json").is_file()
    assert (destino / "template.json").is_file()
    assert (destino / rec.ARQUIVO).is_file()
    assert (destino / "t2" / "roteiro_minimo.json").is_file()
    assert chamadas_t1 == []
    assert roteiros == ["gerar"] and jev == ["jev"]

    # Sentinela no roteiro mínimo preservado: só sobrevive se a retomada relê
    # o arquivo salvo em vez de remontar (o dry-run até remontaria por código).
    caminho_minimo = destino / "t2" / "roteiro_minimo.json"
    minimo = json.loads(caminho_minimo.read_text(encoding="utf-8"))
    minimo["teste_reuso"] = "preservado"
    caminho_minimo.write_text(json.dumps(minimo), encoding="utf-8")

    monkeypatch.setattr(animado.PILOTO, "executar", real_executar)
    roteiros.clear()
    jev.clear()

    episodio = pipeline.rodar_tema("tema", str(saida), dry_run=True)

    assert roteiros == [] and jev == [], "retomada não pode repagar roteiro/Jev"
    reusado = json.loads(
        (Path(episodio["pasta"]) / "t2" / "roteiro_minimo.json").read_text(encoding="utf-8"))
    assert reusado["teste_reuso"] == "preservado"
    assert chamadas_t1 == []


def test_template_animado_falhas_repetidas_param_no_teto_sem_avancar(tmp_path, monkeypatch):
    """Falha do piloto conta tentativa em `t2`; no teto levanta Esgotada, não
    avança para promoção e a rodada seguinte não tenta de novo."""
    from dramamuse import recuperacao as rec
    from dramamuse.templates import animado

    _preparar_t2(monkeypatch, tmp_path)
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro",
                        lambda *a, **k: json.loads(json.dumps(_roteiro_en())))
    tentativas: list[int] = []

    def cai(*args, **kwargs):
        tentativas.append(1)
        raise RuntimeError("piloto caiu")

    monkeypatch.setattr(animado.PILOTO, "executar", cai)
    saida = tmp_path / "out"

    with pytest.raises(RuntimeError, match="tentativa 1/2"):
        pipeline.rodar_tema("tema", str(saida), dry_run=True)
    with pytest.raises(rec.Esgotada, match="etapa t2"):
        pipeline.rodar_tema("tema", str(saida), dry_run=True)
    assert not list((saida / "tema").glob("short.mp4"))

    # Terceira rodada: esgotada no sidecar, para antes de chamar o piloto.
    with pytest.raises(rec.Esgotada, match="etapa t2"):
        pipeline.rodar_tema("tema", str(saida), dry_run=True)
    assert len(tentativas) == rec.TETO["t2"]


def test_todo_id_do_registro_tem_caminho_no_pipeline():
    """`dossie` fica no miolo normal e `animado` no desvio; id novo reprova."""
    from dramamuse.templates import registro

    assert list(pipeline.TEMPLATES_TRATADOS) == [t.id for t in registro.REGISTRO]
    assert callable(pipeline._render_animado)
    # O caminho normal do dossie tem teste proprio: test_dry_run_grava_template_dossie.
    assert "dossie" in pipeline.TEMPLATES_TRATADOS


def test_template_novo_no_registro_sem_tratamento_falha_cedo(tmp_path, monkeypatch):
    from dramamuse.templates import registro

    monkeypatch.setattr(
        registro, "REGISTRO",
        registro.REGISTRO + (registro.Template("novo", "T9 Novo", "piloto"),))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "novo")
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    monkeypatch.delenv("DRAMAMUSE_TEMPLATES_ROTACAO", raising=False)
    with pytest.raises(NotImplementedError):
        pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)


def _faixa_com_credito(pasta: Path) -> str:
    """WAV decodificável (o piloto mixa de verdade) + sidecar CC-BY válido."""
    import wave

    pasta.mkdir(parents=True, exist_ok=True)
    faixa = pasta / "trilha-t2.wav"
    with wave.open(str(faixa), "wb") as arq:
        arq.setnchannels(1)
        arq.setsampwidth(2)
        arq.setframerate(44100)
        arq.writeframes(b"\x00\x00" * 44100 * 2)
    (pasta / "trilha-t2.credito.txt").write_text(
        "Trilha T2 — Marcos Teste\nhttps://example.com/trilha-t2\nCC-BY 4.0\n",
        encoding="utf-8")
    return str(faixa)


def test_animado_usa_a_trilha_do_prologo_e_registra_o_credito(tmp_path, monkeypatch):
    """O desvio do T2 não perde a trilha: o piloto mixa a faixa do prólogo."""
    _preparar_t2(monkeypatch, tmp_path)
    from dramamuse import musica

    faixa = _faixa_com_credito(tmp_path / "musica")
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: faixa)
    roteiro = _roteiro_en()
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro",
                        lambda *a, **k: json.loads(json.dumps(roteiro)))

    episodio = pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)
    pasta = Path(episodio["pasta"])
    minimo = json.loads((pasta / "t2" / "roteiro_minimo.json").read_text())
    assert minimo["musica_faixa"] == os.path.basename(faixa)
    manifesto = pipeline.ler_manifesto(str(pasta))
    assert manifesto["trilha"] == os.path.basename(faixa)
    assert manifesto["credito"] == musica.credito(faixa)
    assert "Marcos Teste" in (pasta / "post.md").read_text(encoding="utf-8")
    assert episodio["trilha"] == faixa
    # auditoria dos SFX/ambientes do piloto
    assert manifesto["fontes_audio"]


def test_animado_recusa_trilha_sem_credito_antes_do_t2(tmp_path, monkeypatch):
    _preparar_t2(monkeypatch, tmp_path)
    from dramamuse import musica
    from dramamuse import recuperacao as rec

    faixa = _faixa_com_credito(tmp_path / "musica")
    (tmp_path / "musica" / "trilha-t2.credito.txt").unlink()  # sem evidência
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: faixa)
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro",
                        lambda *a, **k: json.loads(json.dumps(_roteiro_en())))

    with pytest.raises(rec.Permanente):
        pipeline.rodar_tema("tema", str(tmp_path / "out"), dry_run=True)
    assert not list((tmp_path / "out").glob("*/t2"))


@pytest.mark.parametrize("template", ["animado", "ficha", "atlas", "roleta"])
def test_kit_retomado_limpa_erro_sem_perder_custo(tmp_path, monkeypatch, template):
    from dramamuse import recuperacao as rec

    pasta = str(tmp_path)
    rec.registrar_falha(pasta, "t2", "provedor recusou imagem")

    def renderizar(*args, **kwargs):
        estado = rec.carregar(pasta)
        estado["custo_runware"] = {"real_usd": 0.0065}
        rec.salvar(pasta, estado)
        return {"mp4": str(tmp_path / "short.mp4")}

    monkeypatch.setattr(pipeline, "_render_animado", renderizar)
    pipeline._render_animado_com_teto(
        pasta, {}, template=template, trilha=None, ct=None, dry_run=False)
    estado = rec.carregar(pasta)
    assert estado["ultimo_erro"] is None
    assert estado["concluidas"] == ["t2"]
    assert estado["tentativas"]["t2"] == 1
    assert estado["custo_runware"]["real_usd"] == 0.0065
