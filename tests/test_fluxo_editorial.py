"""Fluxo diario: uma autora, no maximo duas correcoes, voz medida antes da imagem."""
import json

import pytest

from dramamuse import pipeline, temas
from dramamuse.contrato import EN_FOLCLORE


def _roteiro_en(palavras_cena=40):
    fala = " ".join(["night"] * palavras_cena)
    return {
        "titulo": "The mile",
        "criatura": "boiuna",
        "humor_bgm": "noturno_neutro",
        "abre_do_anterior": "The shadow at the corral gate answered.",
        "fio_que_avanca": "The driver follows the river road.",
        "gancho_proximo": "The recorder asks who is driving.",
        "gancho_tela": {"texto": "She is already here",
                        "imagem_frame0": "close-up of the boiuna's red eye in the cab"},
        "cenas": [
            {"fala": "I stopped the truck. The shadow at the corral gate answered. " + fala,
             "estilo_voz": "hushed",
             "imagens": [
                 {"ancora": 0.0, "descricao": "close-up of the boiuna's red eye in the cab",
                  "personagens": "none", "enquadramento": "close-up"},
                 {"ancora": 0.5, "descricao": "empty road behind the truck",
                  "personagens": "none", "enquadramento": "wide"},
             ]},
        ] + [
            {"fala": fala, "estilo_voz": "hushed",
             "imagens": [
                 {"ancora": 0.0, "descricao": f"scene {i} wide",
                  "personagens": "none", "enquadramento": "wide"},
                 {"ancora": 0.5, "descricao": f"scene {i} close",
                  "personagens": "none", "enquadramento": "close-up"},
             ]}
            for i in range(2, 7)
        ] + [{
            "fala": "At the next bend, the recorder asks who is driving.",
            "estilo_voz": "hushed",
            "imagens": [
                {"ancora": 0.0, "descricao": "recorder on the dash",
                 "personagens": "none", "enquadramento": "close-up"},
                {"ancora": 0.6, "descricao": "dark bend ahead",
                 "personagens": "none", "enquadramento": "wide"},
            ],
        }],
        "metadados": {"titulo_post": "The mile", "descricao": "d",
                      "hashtags": ["#horror"], "comentario_fixado": "?"},
    }


def test_prompt_de_imagem_mutado_invalida_o_recibo(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    dados = _roteiro_en()
    recibo = temas.vinculo_jev(dados)
    dados["jev"] = {"nota": 9.0, "motivo": "ok", "tentativa": 1, "corte": 8.0,
                    "aprovado": True, "vinculo": recibo}
    assert temas.recibo_jev_valido(dados["jev"], dados) is True
    dados["cenas"][0]["imagens"][0]["descricao"] = "a different threat"
    assert temas.recibo_jev_valido(dados["jev"], dados) is False
    sem = dict(dados)
    sem["jev"] = None
    assert temas.recibo_jev_valido(None, sem) is False


def test_duas_correcoes_no_maximo_e_sem_imagem(monkeypatch, tmp_path):
    from dramamuse import llm, minimax
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    pedidos = []

    def llm_falso(*_a, **_k):
        pedidos.append(1)
        return json.dumps({
            "titulo": "t",
            "metadados": {"titulo_post": "O porteiro abriu a caixa"},
            "cenas": [{"fala": "curto demais", "prompt_imagem": "a 40-year-old man"}] * 6,
        })

    imagens = []
    jev = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: jev.append(1) or (9.0, "ok"))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(1))
    with pytest.raises(RuntimeError, match="apos 2 correcoes"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 3
    assert jev == []
    assert imagens == []


@pytest.mark.parametrize("duracao", [55.0, 70.0, 104.467, 130.0])
def test_voz_fora_da_meta_com_roteiro_aprovado_segue_para_imagens(monkeypatch, tmp_path, duracao):
    from dramamuse import llm, minimax, recuperacao, tts
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    roteiro = _roteiro_en()
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: roteiro)
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (9.0, "ok"))

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=0, estilos=None, vozes=None):
        durs = [duracao / len(falas)] * len(falas)
        return "narracao.mp3", [], [], durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    def parar_na_imagem(*a, **k):
        imagens.append(1)
        raise recuperacao.Permanente("imagem liberada")
    monkeypatch.setattr(minimax, "gerar_imagem", parar_na_imagem)
    with pytest.raises(recuperacao.Permanente, match="imagem liberada"):
        pipeline._gerar_episodio(str(tmp_path), "tema curto", ct=EN_FOLCLORE)
    assert imagens


def test_pre_pass_diario_nao_chama_juizes(monkeypatch, tmp_path):
    from dramamuse import auto_proximo, juizo_roteiro
    monkeypatch.setattr(juizo_roteiro, "aprovar", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("pre-pass nao pode julgar")))
    caminho = tmp_path / "s01e21.md"
    texto = "Status: nao-produzido.\n"
    caminho.write_text(texto)
    monkeypatch.setattr(auto_proximo, "escolher", lambda *a, **k: type(
        "C", (), {"id": "s01e21", "numero": 21, "fonte": "fixture",
                  "episodio": type("E", (), {"caminho": str(caminho), "texto": texto})()})())
    rel = auto_proximo.rodar(str(tmp_path), commit=False)
    assert rel["ok"] is True
    assert caminho.read_text() == "Status: proximo\n"


def test_temas_entra_na_politica_do_verificador():
    from dramamuse.artifacts import verifier_policy
    assert "temas.py" in verifier_policy()["source"]
    assert verifier_policy()["source"]["temas.py"]


def test_reuso_de_recibo_aprovado_nao_remede(monkeypatch, tmp_path):
    from dramamuse import artifacts, verificar
    pasta = tmp_path / "ep"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"video")
    (pasta / "roteiro.json").write_text("{}", encoding="utf-8")
    (pasta / "manifesto.json").write_text(json.dumps({"perfil": "pt_40s"}), encoding="utf-8")
    (pasta / "post.md").write_text("post", encoding="utf-8")
    (pasta / "legendas.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
    (pasta / "legendas.ass").write_text("[Script Info]\n", encoding="utf-8")
    bundle, identity = artifacts.snapshot(pasta)
    attempt = "tentativa-fixa"
    artifacts.atomic_json(pasta / ".verificacao-attempt.json", {"attempt": attempt})
    relatorio = {**identity, "ok": True, "schema": 2, "state": "approved",
                 "policy": artifacts.POLICY, "attempt": attempt,
                 "short_sha256": identity["inventory"]["short.mp4"],
                 "perfil": "pt_40s", "checagens": []}
    artifacts.atomic_json(pasta / "verificacao.json", relatorio)
    medicoes = []
    monkeypatch.setattr(verificar, "_medir", lambda pasta: medicoes.append(pasta) or {"ok": False})
    saida = verificar.verificar(str(pasta))
    assert medicoes == []
    assert saida["state"] == "approved"
    assert saida["ok"] is True


def test_ocr_removido_nao_aprova_texto_no_mp4(tmp_path, monkeypatch):
    import subprocess
    from dramamuse.audiovisual import MOTIVO_OCR_REMOVIDO, PoliticaAV, medir
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=gray:s=64x64:r=10:d=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(tmp_path / "short.mp4")], check=True)
    real = subprocess.run

    def vigia(cmd, *args, **kwargs):
        argv = cmd if isinstance(cmd, (list, tuple)) else [cmd]
        assert not any("tesseract" in str(parte) for parte in argv), argv
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", vigia)
    checks, detalhes = medir(str(tmp_path), {}, {"tomadas": [{"duracao_s": 2}]},
                             [(0, 1, "cheese farm.")], PoliticaAV())
    por = {c.nome: c for c in checks}
    for nome in ("texto_no_mp4", "legibilidade_amostrada"):
        assert por[nome].estado == "NOT_MEASURED"
        assert por[nome].obrigatoria is False
        assert por[nome].valor == MOTIVO_OCR_REMOVIDO
        assert por[nome].estado != "PASS"
    assert detalhes["amostras_texto"] == []
    assert por["movimento_no_mp4"].estado == "FAIL"


def test_referencia_nao_e_taxa_medida():
    assert EN_FOLCLORE.regras.referencia_palavras_por_s == (4.5, 4.8)
    assert EN_FOLCLORE.palavras_por_s is None
    assert EN_FOLCLORE.duracao_s == (61.0, 65.0)


def test_verificador_usa_perfil_do_artefato_e_contexto_no_snapshot(monkeypatch, tmp_path):
    from dramamuse import artifacts, verificar
    dados = _roteiro_en()
    contexto = 'Previous chapter: the shadow waits at the corral gate.'
    vinculo = temas.vinculo_jev(dados, continuidade=contexto, contrato=EN_FOLCLORE)
    dados['jev'] = {'nota': 9.0, 'corte': 8.0, 'aprovado': True, 'vinculo': vinculo}
    monkeypatch.delenv('DRAMAMUSE_PERFIL', raising=False)
    (tmp_path / 'continuidade.txt').write_text(contexto)
    (tmp_path / 'roteiro.json').write_text(json.dumps(dados))
    (tmp_path / 'manifesto.json').write_text(json.dumps({'perfil': 'en_folclore'}))
    bundle, identity = artifacts.snapshot(tmp_path)
    assert (bundle / 'continuidade.txt').read_text() == contexto
    assert identity['inventory']['continuidade.txt']
    assert verificar._checar_recibo_jev(str(bundle), dados, EN_FOLCLORE).ok
    (bundle / 'continuidade.txt').write_text('Different continuity')
    assert not verificar._checar_recibo_jev(str(bundle), dados, EN_FOLCLORE).ok


def test_pedido_tts_distribui_tempo_por_cena_mesmo_sem_estilo(monkeypatch, tmp_path):
    from dramamuse import tts
    estilos_enviados = []
    def sintetizar(falas, pasta, voz, dry_run, ritmo, estilos):
        estilos_enviados.extend(estilos)
        return 'narracao.mp3', [], [], [21.0, 42.0], {}
    monkeypatch.setattr(tts, 'sintetizar_cenas', sintetizar)
    pipeline.narrar(['one two', 'three four five six'], str(tmp_path), ct=EN_FOLCLORE)
    assert 'about 21.0 seconds' in estilos_enviados[0]
    assert 'about 42.0 seconds' in estilos_enviados[1]
    assert all('full episode' not in estilo for estilo in estilos_enviados)


def test_avulso_chega_ao_jev_sem_consultar_painel(monkeypatch, tmp_path):
    from dramamuse import juizo_roteiro
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setattr(juizo_roteiro, 'aprovacao_avulso', lambda *a: pytest.fail('painel chamado'))
    dados = _roteiro_en(42)
    dados.update(avulso=True, id='ep01')
    def julgar(*a, **k):
        raise RuntimeError('jev alcançado')
    monkeypatch.setattr(temas, 'julgar_roteiro', julgar)
    with pytest.raises(RuntimeError, match='jev alcançado'):
        pipeline._gerar_episodio(str(tmp_path), 'ep01', ct=EN_FOLCLORE, roteiro_avulso=dados)


def test_retomada_nao_reusa_audio_alterado(tmp_path):
    from dramamuse import recuperacao as rec
    audio = tmp_path / 'narracao.mp3'
    audio.write_bytes(b'original audio')
    rec.marcar_ok(str(tmp_path), 'tts', {'audio': 'narracao.mp3', 'durs': [63.0]})
    assert rec.pode_pular(str(tmp_path), 'tts')
    audio.write_bytes(b'different audio')
    assert not rec.pode_pular(str(tmp_path), 'tts')
