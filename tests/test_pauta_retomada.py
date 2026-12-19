"""Reproducao e regressao: retomada em troca de modo/referencia, REVERIFICAR reprovado e ordenacao numerica."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest
from PIL import Image

from conftest import CRED_PADRAO
from dramamuse import (
    audiovisual,
    capa,
    cli,
    llm,
    minimax,
    modelado,
    musica,
    pipeline,
    recuperacao,
    render,
    subs,
    temas,
    tts,
    turno,
    verificar,
)


def _roteiro_inventado(titulo: str = "The Knock", fala: str = "A dark iron door shook at midnight.") -> dict:
    cenas = [
        {
            "fala": f"{fala} Scene {i} under moonlight.",
            "estilo_voz": "whisper",
            "imagens": [
                {"descricao": f"woodcut dark iron door scene {i} shot 1"},
                {"descricao": f"woodcut dark iron door scene {i} shot 2"},
            ],
        }
        for i in range(1, 9)
    ]
    primeira = fala.rstrip(".")
    return {
        "id": "avulso-teste",
        "avulso": True,
        "titulo": titulo,
        # E1: geracao nova inventada EN com plano causal valido das falas.
        "plano_causal": {
            "fato_central": "a dark iron door that shakes by itself",
            "ameaca": "the shaking iron door",
            "regra": "never open the door that shakes",
            "virada": "the door shakes harder when approached",
            "preco": "the watcher loses the way back",
            "ganchos": [
                {"tipo": "consequencia", "texto": primeira,
                 "prova_visivel": "the shaking dark iron door",
                 "notas": {"especificidade": 5, "prova_visivel": 5,
                           "viabilidade": 5, "vinculo_fecho": 5}},
                {"tipo": "contradicao", "texto": "The sealed door shook by itself",
                 "prova_visivel": "the sealed door moving",
                 "notas": {"especificidade": 3, "prova_visivel": 3,
                           "viabilidade": 3, "vinculo_fecho": 3}},
                {"tipo": "escolha_urgente", "texto": "Open the door or run from it",
                 "prova_visivel": "a hand on the shaking door",
                 "notas": {"especificidade": 3, "prova_visivel": 3,
                           "viabilidade": 4, "vinculo_fecho": 3}},
            ],
            "escolha": {"tipo": "consequencia", "texto": primeira,
                        "justificativa": "the visible shaking opens the story"},
            "continuacao": {"prova_frase": "Scene 1 under moonlight",
                            "preco_frase": "Scene 2 under moonlight"},
            "cenas": [{
                "agente": "the watcher",
                "objetivo": f"understand the shaking door beat {i}",
                "informacao_conhecida": f"the watcher saw the shake {i}",
                "informacao_oculta": f"what moves the door beat {i} stays hidden",
                "acao": f"the watcher circles the dark iron door attempt {i}",
                "mudanca": f"the iron door changes state {i}",
                "consequencia": f"the shaking answers the watcher {i}",
                "ancora_fala": " ".join(c["fala"].split()[:3]),
            } for i, c in enumerate(cenas, 1)],
            "promessas": [{
                "texto": "why does the door shake?",
                "ancora_fala": primeira, "cena_pagamento": 8,
                "ancora_pagamento": " ".join(cenas[-1]["fala"].split()[:3]),
            }],
        },
        "humor_bgm": "noturno_neutro",
        "gancho_tela": {"texto": "NEVER OPEN THE DOOR", "imagem_frame0": "dark iron door"},
        "cenas": cenas,
        "narracao": " ".join(c["fala"] for c in cenas),
        "metadados": {
            "titulo_post": f"{titulo} | Legends in Ink",
            "descricao": "A short folklore tale.",
            "hashtags": ["#folklore", "#horror", "#shorts"],
            "comentario_fixado": "Would you open it?",
        },
    }


def _roteiro_modelado(ref_id: str, fala_base: str = "He heard a whistle in the dark.") -> dict:
    return {
        "modo": "modelado",
        "avulso": True,
        "titulo": f"Legend {ref_id}",
        "humor_bgm": "noturno_neutro",
        "referencia": {"id": ref_id, "autor": "tester", "descricao": "viral desc"},
        "gancho_tela": {"texto": "NEVER ANSWER THE WHISTLE", "imagem_frame0": "dark road"},
        "cenas": [
            {
                "fala": f"{fala_base} Part {i}.",
                "estilo_voz": "tense",
                "imagens": [
                    {"descricao": f"{ref_id} shot {i}a", "ancora": 0.0},
                    {"descricao": f"{ref_id} shot {i}b", "ancora": 0.5},
                ],
            }
            for i in range(1, 4)
        ],
        "metadados": {
            "titulo_post": f"Legend {ref_id} | Legends in Ink",
            "descricao": "A folklore legend.",
            "hashtags": ["#folklore", "#horror", "#shorts"],
            "comentario_fixado": "Did you hear it?",
        },
    }


def _criar_referencia(raiz: Path, ref_id: str, views: int = 500,
                      fala: str = "A traveler walked down the empty road at midnight.") -> dict:
    pasta = raiz / "referencias" / ref_id
    pasta.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": ref_id,
        "plataforma": "tiktok",
        "autor": "criador",
        "url": f"https://example.invalid/video/{ref_id}",
        "views": views,
        "publicado_em": "2026-02-01",
        "duracao_s": 40.0,
        "descricao": f"Story {ref_id}",
        "coletado_em": "2026-11-19T00:00:00+00:00",
    }
    (pasta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    vtt = f"WEBVTT\n\n00:00:00.000 --> 00:00:10.000\n{fala}\n\n00:00:10.000 --> 00:00:20.000\nThen the lantern went out forever.\n"
    (pasta / "transcricao.vtt").write_text(vtt, encoding="utf-8")
    frases = [
        {"inicio_s": 0.0, "fim_s": 10.0, "texto": fala},
        {"inicio_s": 10.0, "fim_s": 20.0, "texto": "Then the lantern went out forever."},
    ]
    (pasta / "frases.json").write_text(json.dumps(frases), encoding="utf-8")
    bruto = [
        {"start_s": 0.0, "end_s": 5.0, "type": "illustration",
         "subject": f"Dark road in forest {ref_id}", "framing": "wide", "camera": "static",
         "on_screen_text": "NEVER WALK ALONE"},
        {"start_s": 5.0, "end_s": 10.0, "type": "illustration",
         "subject": f"Shadow by trees {ref_id}", "framing": "medium", "camera": "static",
         "on_screen_text": ""},
        {"start_s": 10.0, "end_s": 15.0, "type": "illustration",
         "subject": f"Flickering lantern {ref_id}", "framing": "close", "camera": "static",
         "on_screen_text": ""},
        {"start_s": 15.0, "end_s": 20.0, "type": "illustration",
         "subject": f"Empty lane in fog {ref_id}", "framing": "wide", "camera": "static",
         "on_screen_text": ""},
    ]
    from dramamuse import referencias
    storyboard = referencias.normalizar_storyboard(bruto, meta["duracao_s"])
    assert storyboard is not None
    storyboard["narrador_em_camera"] = False
    (pasta / "storyboard.json").write_text(json.dumps(storyboard), encoding="utf-8")
    return {**meta, "pasta": str(pasta)}


def _instalar_dubles_pipeline(monkeypatch, tmp_path: Path, *, tts_log=None, img_log=None,
                              jev_log=None, jev_nota=9.0, llm_roteiros=None,
                              falhar_imagem=None, falhar_tts=None):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("RUNWARE_API_KEY", "fake-runware")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake-jev")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(recuperacao, "_dormir", lambda *_: None)
    monkeypatch.setattr(recuperacao, "ESPERA_S", {})

    faixa = tmp_path / "trilha.mp3"
    faixa.write_bytes(b"trilha")
    (tmp_path / "trilha.credito.txt").write_text(
        "Trilha — " + CRED_PADRAO, encoding="utf-8"
    )
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: str(faixa))

    def julgar(dados, **kwargs):
        if jev_log is not None:
            jev_log.append((dados.get("modo"), (dados.get("referencia") or {}).get("id"), dados.get("titulo")))
        nota = jev_nota(dados) if callable(jev_nota) else jev_nota
        return (nota, "ok" if nota >= 8 else "fraco")

    monkeypatch.setattr(temas, "julgar_roteiro", julgar)

    if llm_roteiros is not None:
        fila = list(llm_roteiros)

        def gerar_llm(tema, dry_run=False, medir=None, antes_de_medir=None, **kwargs):
            dados = copy.deepcopy(fila.pop(0))
            if antes_de_medir:
                antes_de_medir(dados)
            return dados

        monkeypatch.setattr(llm, "gerar_roteiro", gerar_llm)
    else:
        monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: pytest.fail("nao deveria chamar llm"))

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=0, estilos=None, vozes=None, estilos_edge=None):
        if tts_log is not None:
            tts_log.append(list(falas))
        if falhar_tts and falhar_tts(falas):
            raise RuntimeError("tts indisponivel")
        audio = os.path.join(pasta, "narracao.mp3")
        with open(audio, "wb") as f:
            f.write(f"audio:{'|'.join(falas)}".encode("utf-8"))
        durs = [5.0] * len(falas)
        for i in range(1, len(falas) + 1):
            with open(os.path.join(pasta, f"fala-{i:02d}.mp3"), "wb") as f:
                f.write(b"fala")
        marcas = [{"word": w, "start_ms": i * 5000, "end_ms": (i + 1) * 5000}
                  for i, fala in enumerate(falas) for w in fala.split()[:1]]
        return audio, marcas, [], durs, {"provedor_tts": "fake", "sinteses_tts": len(falas)}

    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)

    def gerar_img(prompt, destino, dry_run=False, **kwargs):
        nome = os.path.basename(destino)
        if img_log is not None:
            img_log.append((nome, prompt))
        if falhar_imagem and falhar_imagem(nome, prompt):
            raise recuperacao.Permanente("imagem interrompida")
        Image.new("RGB", (8, 8), (40, 40, 40)).save(destino, "PNG")
        if kwargs.get("custo") is not None:
            kwargs["custo"]["real_usd"] += 0.01
        return "runware"

    monkeypatch.setattr(minimax, "gerar_imagem", gerar_img)
    monkeypatch.setattr(render, "planejar_tomadas", lambda *a, **k: [])

    def montar(pasta, toms, audio, ass, destino, **kwargs):
        with open(destino, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    def queimar(video_in, capa_jpg, video_out):
        with open(video_out, "wb") as f:
            f.write(open(video_in, "rb").read())
        return video_out

    monkeypatch.setattr(render, "montar_tomadas", montar)
    monkeypatch.setattr(capa, "queimar_no_frame0", queimar)
    monkeypatch.setattr(subs, "escrever_srt", lambda frases, dest: (Path(dest).write_text("1\n", encoding="utf-8"), dest)[1])
    monkeypatch.setattr(subs, "escrever_ass", lambda frases, dest, **k: (Path(dest).write_text("Dialogue:\n", encoding="utf-8"), dest)[1])


# --- Bug 1: retomada ao mudar modo ou referencia ----------------------------

def test_retomada_troca_inventado_para_modelado_nao_trava_nem_reusa_midia(tmp_path, monkeypatch):
    tts_log: list = []
    img_log: list = []
    jev_log: list = []
    falhar = {"ativo": True}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        tts_log=tts_log, img_log=img_log, jev_log=jev_log,
        llm_roteiros=[_roteiro_inventado()],
        falhar_imagem=lambda nome, _: falhar["ativo"] and nome == "imagem-02.png",
    )
    out = tmp_path / "out"
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-troca", str(out), teto_usd=1.0)
    assert len(tts_log) == 1
    assert (out / "ep-troca" / "recuperacao.json").is_file()

    # Segunda tentativa entra em modo modelado: nao pode travar no recibo Jev do inventado
    # nem reusar TTS/imagens do inventado.
    falhar["ativo"] = False
    img_log.clear()
    mod = _roteiro_modelado("ref-nova")
    res = pipeline.rodar_tema("ep-troca", str(out), roteiro_avulso=mod, teto_usd=1.0)
    assert Path(res["mp4"]).is_file()
    assert len(tts_log) == 2
    assert len(jev_log) == 2
    assert jev_log[-1][0] == "modelado"
    assert jev_log[-1][1] == "ref-nova"
    assert len(img_log) == 6  # todas as 6 imagens do modelado geradas de novo
    final = json.loads((Path(res["pasta"]) / "roteiro.json").read_text(encoding="utf-8"))
    assert final["modo"] == "modelado"
    assert final["referencia"]["id"] == "ref-nova"
    assert temas.recibo_jev_valido(final["jev"], final, False)
    manifesto = json.loads((Path(res["pasta"]) / "manifesto.json").read_text(encoding="utf-8"))
    # Custo da imagem paga na 1a tentativa (0.01) somado as 6 novas (0.06) = 0.07
    assert manifesto["custo_runware"]["real_usd"] == pytest.approx(0.07)


def test_retomada_troca_referencia_modelada_nao_trava_nem_reusa_midia(tmp_path, monkeypatch):
    tts_log: list = []
    img_log: list = []
    jev_log: list = []
    falhar = {"ativo": True}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        tts_log=tts_log, img_log=img_log, jev_log=jev_log,
        falhar_imagem=lambda nome, _: falhar["ativo"] and nome == "imagem-02.png",
    )
    out = tmp_path / "out"
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-ref", str(out), roteiro_avulso=_roteiro_modelado("ref-a", "Story A."), teto_usd=1.0)
    assert len(tts_log) == 1

    falhar["ativo"] = False
    img_log.clear()
    res = pipeline.rodar_tema("ep-ref", str(out), roteiro_avulso=_roteiro_modelado("ref-b", "Story B."), teto_usd=1.0)
    assert Path(res["mp4"]).is_file()
    assert len(tts_log) == 2
    assert len(jev_log) == 2
    assert len(img_log) == 6
    final = json.loads((Path(res["pasta"]) / "roteiro.json").read_text(encoding="utf-8"))
    assert final["referencia"]["id"] == "ref-b"
    assert temas.recibo_jev_valido(final["jev"], final, False)


def test_retomada_troca_modelado_para_avulso_nao_trava(tmp_path, monkeypatch):
    tts_log: list = []
    img_log: list = []
    falhar = {"ativo": True}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        tts_log=tts_log, img_log=img_log,
        falhar_imagem=lambda nome, _: falhar["ativo"] and nome == "imagem-02.png",
    )
    out = tmp_path / "out"
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-m2a", str(out), roteiro_avulso=_roteiro_modelado("ref-a"), teto_usd=1.0)

    falhar["ativo"] = False
    img_log.clear()
    res = pipeline.rodar_tema("ep-m2a", str(out), roteiro_avulso=_roteiro_inventado("Other Story"), teto_usd=1.0)
    assert Path(res["mp4"]).is_file()
    assert len(tts_log) == 2
    assert len(img_log) == 16
    final = json.loads((Path(res["pasta"]) / "roteiro.json").read_text(encoding="utf-8"))
    assert final.get("modo") != "modelado"
    assert final["titulo"] == "Other Story"


def test_retomada_troca_referencia_recusada_preserva_checkpoint_anterior(tmp_path, monkeypatch):
    falhar = {"ativo": True}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        jev_nota=lambda dados: 9.0 if (dados.get("referencia") or {}).get("id") == "ref-a" else 6.0,
        falhar_imagem=lambda nome, _: falhar["ativo"] and nome == "imagem-02.png",
    )
    out = tmp_path / "out"
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-recusa", str(out), roteiro_avulso=_roteiro_modelado("ref-a"), teto_usd=1.0)

    falhar["ativo"] = False
    with pytest.raises(pipeline.ReferenciaRecusada):
        pipeline.rodar_tema("ep-recusa", str(out), roteiro_avulso=_roteiro_modelado("ref-b"), teto_usd=1.0)

    salvo = json.loads((out / "ep-recusa" / "roteiro.json").read_text(encoding="utf-8"))
    assert salvo["referencia"]["id"] == "ref-a"


# --- Bug 2: REVERIFICAR reprovado nao repete o mesmo roteiro para sempre ----

def test_reverificar_reprovado_nao_repete_mesmo_roteiro_por_recuperacao_promovida(tmp_path, monkeypatch):
    tts_log: list = []
    img_log: list = []
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        tts_log=tts_log, img_log=img_log,
        llm_roteiros=[
            _roteiro_inventado(titulo="Roteiro Ruim", fala="A dark iron door shook first."),
            _roteiro_inventado(titulo="Roteiro Bom", fala="A dark iron door shook second."),
        ],
    )
    out = tmp_path / "out"
    res1 = pipeline.rodar_tema("ep-reprovado", str(out))
    pasta = Path(res1["pasta"])
    assert (pasta / "short.mp4").is_file()
    assert (pasta / "recuperacao.json").is_file()

    # Simula --verificar reprovando o episodio promovido.
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    assert turno.decidir(pasta).acao is turno.Acao.REVERIFICAR

    # Apos REVERIFICAR falhar, o job cai na regeneracao: nao pode reusar o
    # recuperacao.json promovido nem repetir "Roteiro Ruim".
    res2 = pipeline.rodar_tema("ep-reprovado", str(out))
    final = json.loads((Path(res2["pasta"]) / "roteiro.json").read_text(encoding="utf-8"))
    assert final["titulo"] == "Roteiro Bom"
    assert len(tts_log) == 2


def test_reverificar_reprovado_modelado_avanca_para_proxima_referencia(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "ref-a", views=900, fala="First viral story in the dark forest.")
    _criar_referencia(raiz, "ref-b", views=500, fala="Second viral story by the river.")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    _instalar_dubles_pipeline(monkeypatch, tmp_path)
    monkeypatch.setattr(modelado, "cultura_e_trocas", lambda *a, **k: {"cultura": "en", "trocas": []})
    monkeypatch.setattr(modelado, "reescrever_imagens", lambda roteiro, **k: roteiro)

    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["dramamuse", "--modelar", "--tema", "ep-mod", "--out", str(out)])
    cli.main()
    pasta = out / "ep-mod"
    primeiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert primeiro["referencia"]["id"] == "ref-a"
    assert (pasta / "short.mp4").is_file()

    # Simula --verificar reprovando o episodio promovido.
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    assert turno.decidir(pasta).acao is turno.Acao.REVERIFICAR

    # Apos REVERIFICAR falhar, o turno chama --modelar novamente: deve avancar para ref-b.
    monkeypatch.setattr("sys.argv", ["dramamuse", "--modelar", "--tema", "ep-mod", "--out", str(out)])
    cli.main()
    segundo = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert segundo["referencia"]["id"] == "ref-b"


def test_regeracao_apos_reverificar_falhar_preserva_staging_orfao_em_queda(tmp_path, monkeypatch):
    tts_log: list = []
    falhar = {"ativo": False}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        tts_log=tts_log,
        llm_roteiros=[
            _roteiro_inventado(titulo="Roteiro 1", fala="A dark iron door shook first."),
            _roteiro_inventado(titulo="Roteiro 2", fala="A dark iron door shook second."),
        ],
        falhar_imagem=lambda nome, _: falhar["ativo"] and nome == "imagem-02.png",
    )
    out = tmp_path / "out"
    res1 = pipeline.rodar_tema("ep-queda-regen", str(out))
    pasta = Path(res1["pasta"])
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    assert len(tts_log) == 1

    # Regeneracao cai no meio das imagens: nao mistura no destino (short.mp4) e preserva staging.
    falhar["ativo"] = True
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-queda-regen", str(out))
    assert len(tts_log) == 2
    assert json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))["titulo"] == "Roteiro 1"

    # Proxima tentativa adota o staging orfao da regeneracao sem pagar TTS de novo.
    falhar["ativo"] = False
    res2 = pipeline.rodar_tema("ep-queda-regen", str(out))
    assert len(tts_log) == 2
    assert json.loads((Path(res2["pasta"]) / "roteiro.json").read_text(encoding="utf-8"))["titulo"] == "Roteiro 2"


def test_regeracao_apos_reverificar_esgotada_em_tts_preserva_staging_sem_repetir_gasto(tmp_path, monkeypatch):
    tts_log: list = []
    jev_log: list = []
    falhar_tts = {"ativo": False}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        tts_log=tts_log, jev_log=jev_log,
        llm_roteiros=[
            _roteiro_inventado(titulo="Roteiro 1", fala="A dark iron door shook first."),
            _roteiro_inventado(titulo="Roteiro 2", fala="A dark iron door shook second."),
            _roteiro_inventado(titulo="Roteiro 3", fala="A dark iron door shook third."),
        ],
        falhar_tts=lambda _falas: falhar_tts["ativo"],
    )
    out = tmp_path / "out"
    # Rodada 1: promove short.mp4 que depois reprova no --verificar.
    res1 = pipeline.rodar_tema("ep-esgotada", str(out), teto_usd=1.0)
    pasta = Path(res1["pasta"])
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    assert turno.decidir(pasta).acao is turno.Acao.REVERIFICAR
    assert len(jev_log) == 1
    assert len(tts_log) == 1

    # Rodada 2: regeneracao esgota TTS (TETO["tts"] = 2 -> 3 chamadas TTS no total).
    falhar_tts["ativo"] = True
    with pytest.raises(recuperacao.Esgotada, match="recuperacao esgotada na etapa tts") as exc2:
        pipeline.rodar_tema("ep-esgotada", str(out), teto_usd=1.0)
    assert len(jev_log) == 2
    assert len(tts_log) == 3
    stagings = list(out.glob(".ep-esgotada.staging-*"))
    assert len(stagings) == 1
    rec_path = stagings[0] / "recuperacao.json"
    assert rec_path.is_file()
    assert str(rec_path) in str(exc2.value)

    # Rodada 3: para com mensagem de esgotada e NAO faz novas chamadas a Jev nem TTS.
    falhar_tts["ativo"] = False
    with pytest.raises(recuperacao.Esgotada, match="recuperacao esgotada na etapa tts"):
        pipeline.rodar_tema("ep-esgotada", str(out), teto_usd=1.0)
    assert len(jev_log) == 2
    assert len(tts_log) == 3


def test_regeracao_apos_reverificar_herda_custo_runware_no_teto(tmp_path, monkeypatch):
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        llm_roteiros=[
            _roteiro_inventado(titulo="Roteiro 1", fala="A dark iron door shook first."),
            _roteiro_inventado(titulo="Roteiro 2", fala="A dark iron door shook second."),
        ],
    )
    out = tmp_path / "out"
    res1 = pipeline.rodar_tema("ep-teto-regen", str(out), teto_usd=0.50)
    pasta = Path(res1["pasta"])
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    manifesto1 = json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto1["custo_runware"]["real_usd"] == pytest.approx(0.16)

    res2 = pipeline.rodar_tema("ep-teto-regen", str(out), teto_usd=0.50)
    manifesto2 = json.loads((Path(res2["pasta"]) / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto2["custo_runware"]["real_usd"] == pytest.approx(0.32)
    assert manifesto2["custo_runware"]["teto_usd"] == pytest.approx(0.50)


def test_regeracao_apos_reverificar_queda_abrupta_pos_tts_preserva_custo_herdado(tmp_path, monkeypatch):
    """Rodada 1 promove com real_usd=0.40 e reprova no --verificar; rodada 2 conclui TTS
    e morre com os._exit(137) antes da primeira imagem (staging/recuperacao.json sem
    custo_runware); rodada 3 adota o staging orfao e ainda conta os 0.40 no teto de 0.50."""
    out = tmp_path / "out"
    tts_log_path = tmp_path / "tts.log"
    custo_img = 0.025
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        llm_roteiros=[
            _roteiro_inventado(titulo="Roteiro 1", fala="A dark iron door shook first."),
            _roteiro_inventado(titulo="Roteiro 2", fala="A dark iron door shook second."),
        ],
    )
    tts_original = tts.sintetizar_cenas

    def tts_com_log(*a, **k):
        with open(tts_log_path, "a", encoding="utf-8") as f:
            f.write("tts\n")
        return tts_original(*a, **k)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_com_log)

    def gerar_img_com_teto(prompt, destino, dry_run=False, **kwargs):
        custo = kwargs.get("custo")
        if custo is not None:
            teto = custo.get("teto_usd")
            if teto is not None and custo["real_usd"] + custo_img > teto + 1e-12:
                raise recuperacao.Permanente("teto runware excedido")
        Image.new("RGB", (8, 8), (40, 40, 40)).save(destino, "PNG")
        if custo is not None:
            custo["real_usd"] += custo_img
        return "runware"

    monkeypatch.setattr(minimax, "gerar_imagem", gerar_img_com_teto)

    # Rodada 1: 16 imagens * 0.025 = 0.40 <= 0.50; promove short.mp4 e reprova no --verificar.
    res1 = pipeline.rodar_tema("ep-teto-sigkill", str(out), teto_usd=0.50)
    pasta = Path(res1["pasta"])
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    assert recuperacao.carregar(str(pasta))["custo_runware"]["real_usd"] == pytest.approx(0.40)
    assert len(tts_log_path.read_text(encoding="utf-8").splitlines()) == 1

    # Rodada 2: regeneracao conclui TTS e morre sem except (os._exit) antes da 1a imagem.
    marcar_ok_original = recuperacao.marcar_ok

    def marcar_ok_mata_no_tts(pasta_stg, etapa, saida=None):
        estado = marcar_ok_original(pasta_stg, etapa, saida)
        if etapa == "tts":
            os._exit(137)
        return estado

    monkeypatch.setattr(recuperacao, "marcar_ok", marcar_ok_mata_no_tts)
    pid = os.fork()
    if pid == 0:  # pragma: no cover - filho morre com os._exit(137)
        try:
            pipeline.rodar_tema("ep-teto-sigkill", str(out), teto_usd=0.50)
        except BaseException:
            os._exit(139)
        os._exit(0)
    _, status = os.waitpid(pid, 0)
    monkeypatch.setattr(recuperacao, "marcar_ok", marcar_ok_original)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 137

    orfaos = [p for p in out.glob(".ep-teto-sigkill.staging-*") if p.is_dir()]
    assert len(orfaos) == 1
    est_orfao = recuperacao.carregar(str(orfaos[0]))
    assert "tts" in est_orfao["concluidas"]
    assert "custo_runware" not in est_orfao
    assert len(tts_log_path.read_text(encoding="utf-8").splitlines()) == 2

    # Rodada 3: adota o staging orfao (sem repetir TTS), herda 0.40 do destino e
    # trava no teto de 0.50 apos 4 imagens (nao reseta para 0.0 nem gasta 0.90).
    with pytest.raises(recuperacao.Permanente, match="teto runware excedido"):
        pipeline.rodar_tema("ep-teto-sigkill", str(out), teto_usd=0.50)
    assert len(tts_log_path.read_text(encoding="utf-8").splitlines()) == 2
    orfaos_pos = [p for p in out.glob(".ep-teto-sigkill.staging-*") if p.is_dir()]
    assert len(orfaos_pos) == 1
    custo_pos = recuperacao.carregar(str(orfaos_pos[0]))["custo_runware"]
    assert custo_pos["real_usd"] == pytest.approx(0.50)
    assert custo_pos["teto_usd"] == pytest.approx(0.50)


def test_regeracao_apos_reverificar_nao_dobra_custo_quando_staging_ja_persistiu(tmp_path, monkeypatch):
    """Se a rodada 2 ja persistiu custo_runware no staging (ex.: apos registrar_imagem),
    a rodada 3 nao soma o custo do destino promovido uma segunda vez."""
    falhar = {"ativo": False}
    _instalar_dubles_pipeline(
        monkeypatch, tmp_path,
        llm_roteiros=[
            _roteiro_inventado(titulo="Roteiro 1", fala="A dark iron door shook first."),
            _roteiro_inventado(titulo="Roteiro 2", fala="A dark iron door shook second."),
        ],
        falhar_imagem=lambda nome, _: falhar["ativo"] and nome == "imagem-02.png",
    )
    out = tmp_path / "out"
    res1 = pipeline.rodar_tema("ep-sem-dupla", str(out), teto_usd=0.50)
    pasta = Path(res1["pasta"])
    (pasta / "verificacao.json").write_text(
        json.dumps({"schema": 2, "state": "rejected", "ok": False}), encoding="utf-8"
    )
    assert recuperacao.carregar(str(pasta))["custo_runware"]["real_usd"] == pytest.approx(0.16)

    falhar["ativo"] = True
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-sem-dupla", str(out), teto_usd=0.50)

    falhar["ativo"] = False
    res3 = pipeline.rodar_tema("ep-sem-dupla", str(out), teto_usd=0.50)
    manifesto3 = json.loads((Path(res3["pasta"]) / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto3["custo_runware"]["real_usd"] == pytest.approx(0.32)
    assert manifesto3["custo_runware"]["teto_usd"] == pytest.approx(0.50)


# --- Bug 3: verificar ordena imagens numericamente acima de 99 --------------

def test_verificar_ordena_imagens_numericamente_acima_de_99(tmp_path, monkeypatch):
    pasta = tmp_path / "ep-100"
    pasta.mkdir()
    n_imagens = 100
    for i in range(1, n_imagens + 1):
        Image.new("RGB", (8, 8), (20, 20, 20)).save(pasta / f"imagem-{i:02d}.png", "PNG")
    roteiro = {
        "modo": "modelado",
        "avulso": True,
        "titulo": "Hundred Shots",
        "referencia": {"id": "ref-100", "autor": "a", "descricao": "d"},
        "gancho_tela": {"texto": "HUNDRED SHOTS", "imagem_frame0": "shot"},
        "cenas": [
            {
                "fala": "A long folklore story.",
                "imagens": [{"descricao": f"woodcut shot {i}", "ancora": (i - 1) / n_imagens}
                            for i in range(1, n_imagens + 1)],
            }
        ],
        "metadados": {
            "titulo_post": "Hundred Shots | Legends in Ink",
            "descricao": "Folklore.",
            "hashtags": ["#folklore", "#horror", "#shorts"],
            "comentario_fixado": "Comment?",
        },
    }
    (pasta / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    manifesto = {
        "perfil": "en_modelado",
        "imagens": ["runware"] * (n_imagens - 1) + ["placeholder"],
        "duracoes_cenas": [10.0],
        "tomadas": [],
    }
    (pasta / "manifesto.json").write_text(json.dumps(manifesto), encoding="utf-8")
    (pasta / "post.md").write_text("# Hundred Shots | Legends in Ink\n", encoding="utf-8")

    monkeypatch.setattr(audiovisual, "medir", lambda *a, **k: ([], {}))

    rel = verificar._medir(str(pasta))
    por_nome = {c["nome"]: c for c in rel["checagens"]}
    assert por_nome["imagens_cenas"]["ok"] is True, por_nome["imagens_cenas"]
    # A 100a imagem e a que tem origem placeholder: com ordenacao numerica, o erro aponta imagem-100.
    assert "imagem-100 placeholder" in por_nome["imagens"]["valor"], por_nome["imagens"]
