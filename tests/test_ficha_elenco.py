import io
from types import SimpleNamespace

import pytest
from PIL import Image

from dramamuse import elenco, minimax, pipeline
from dramamuse.contrato import EN_FOLCLORE

CAMPOS = ("idade_aparente", "rosto", "cabelo", "roupa_base", "paleta")


def test_aplica_ficha_pelo_nome_na_tomada_sem_duplicar():
    ficha = elenco.FICHA_ELENCO_S01["ze_arlindo"]
    prompt = elenco.aplicar_ficha_elenco("The trucker waits beside his cab")

    assert prompt.startswith("The trucker waits beside his cab")
    assert all(ficha[campo] in prompt for campo in CAMPOS)
    assert elenco.aplicar_ficha_elenco(prompt, "ze_arlindo") == prompt
    assert prompt.count(ficha["rosto"]) == 1


def test_aplica_e_checa_todos_os_personagens_listados():
    prompt = elenco.aplicar_ficha_elenco(
        "Two people at a doorway", "ze_arlindo, Dona Benedita")

    assert elenco.checar_ficha_elenco(prompt, "ze_arlindo, dona_benedita")
    for nome in ("ze_arlindo", "dona_benedita"):
        ficha = elenco.FICHA_ELENCO_S01[nome]
        assert all(ficha[campo] in prompt for campo in CAMPOS)
        for campo in CAMPOS:
            incompleto = prompt.replace(ficha[campo], "")
            assert not elenco.checar_ficha_elenco(incompleto, nome)
    assert elenco.checar_ficha_elenco("Empty road at night", "none")


def test_pipeline_avulso_nao_injeta_ficha_do_elenco_da_serie(monkeypatch, tmp_path):
    cenas = []
    for indice in range(6):
        imagens = [
            {"ancora": 0.2, "descricao": f"empty night road {indice} a",
             "personagens": "none"},
            {"ancora": 0.7, "descricao": f"empty night road {indice} b",
             "personagens": "none"},
        ]
        if indice == 0:
            imagens[0] = {"ancora": 0.2, "descricao": "The trucker waits beside his cab",
                          "personagens": "ze_arlindo"}
            imagens[1] = {"ancora": 0.7, "descricao": "Dona Benedita watches from the porch",
                          "personagens": "dona_benedita"}
        cenas.append({"fala": " ".join(["night"] * 18), "estilo_voz": "hushed",
                      "imagens": imagens})
    roteiro = {"titulo": "The Night Road", "narracao": " ".join(c["fala"] for c in cenas),
               "cenas": cenas}
    monkeypatch.setattr(pipeline.llm, "gerar_roteiro", lambda *a, **k: roteiro)
    monkeypatch.setattr(pipeline, "narrar", lambda *a, **k: {
        "audio": "narracao.mp3", "marcas": [], "sentencas": [], "durs": [12.0] * 6,
        "ritmo": 10, "duracao_base": 72.0,
    })
    monkeypatch.setattr(pipeline.musica, "classificar_humor", lambda *a, **k: "noturno")
    monkeypatch.setattr(pipeline.musica, "escolher", lambda *a, **k: None)
    prompts = {}

    def imagem(prompt, destino, dry_run=False, **kwargs):
        nome = destino.rsplit("/", 1)[-1]
        prompts[nome] = prompt
        if nome == "imagem-02.png":
            raise RuntimeError("parou depois das tomadas com elenco")
        with open(destino, "wb") as arquivo:
            arquivo.write(b"imagem de teste")
        return "minimax"

    monkeypatch.setattr(pipeline.minimax, "gerar_imagem", imagem)
    pasta = tmp_path / "episodio"
    pasta.mkdir()
    with pytest.raises(RuntimeError, match="parou depois das tomadas com elenco"):
        pipeline._gerar_episodio(str(pasta), "The Night Road", dry_run=True, ct=EN_FOLCLORE)

    assert not elenco.checar_ficha_elenco(prompts["imagem-01.png"], "ze_arlindo")
    assert not elenco.checar_ficha_elenco(prompts["imagem-02.png"], "dona_benedita")
    from dramamuse.estilo_xilogravura import ESTILO
    assert all(ESTILO in prompt for prompt in prompts.values())


def test_gerar_imagem_encaminha_seed_e_subject_reference(monkeypatch, tmp_path):
    monkeypatch.setenv("MINIMAX_API_KEY", "fake")
    referencia = [{"type": "character", "image_file": "https://fixture.invalid/ze.png"}]
    chamada = {}

    def gerar(*args, **kwargs):
        chamada["args"] = args
        chamada["kwargs"] = kwargs

    monkeypatch.setattr(minimax, "_gerar_minimax", gerar)
    assert minimax.gerar_imagem("prompt", str(tmp_path / "ze.png"), seed=23,
                                subject_reference=referencia) == "minimax"
    assert chamada["kwargs"] == {"seed": 23, "subject_reference": referencia}


def _payload_minimax(monkeypatch, tmp_path, **opcoes):
    pedidos = []
    imagem = io.BytesIO()
    Image.new("RGB", (2, 2)).save(imagem, format="PNG")

    def executar(metodo, url, **kwargs):
        pedidos.append((metodo, url, kwargs))
        if metodo is minimax.requests.post:
            return SimpleNamespace(
                json=lambda: {"images": ["https://fixture.invalid/generated.png"]})
        return SimpleNamespace(content=imagem.getvalue())

    monkeypatch.setattr(minimax, "executar_http", executar)
    monkeypatch.setattr(minimax, "verificar_http", lambda resposta: None)
    minimax._gerar_minimax("prompt", str(tmp_path / "saida.png"),
                           "https://fixture.invalid", "image-01", "fake", **opcoes)
    return pedidos[0][2]["json"]


def test_minimax_omite_parametros_opcionais_nao_informados(monkeypatch, tmp_path):
    payload = _payload_minimax(monkeypatch, tmp_path)
    assert "seed" not in payload
    assert "subject_reference" not in payload


@pytest.mark.parametrize("seed,referencia,esperada", [
    (0, "https://fixture.invalid/ze.png",
     [{"type": "character", "image_file": "https://fixture.invalid/ze.png"}]),
    (41, [{"type": "character", "image_file": "https://fixture.invalid/benedita.png"}],
     [{"type": "character", "image_file": "https://fixture.invalid/benedita.png"}]),
])
def test_minimax_envia_seed_e_subject_reference(monkeypatch, tmp_path,
                                                seed, referencia, esperada):
    payload = _payload_minimax(monkeypatch, tmp_path, seed=seed,
                               subject_reference=referencia)
    assert payload["seed"] == seed
    assert payload["subject_reference"] == esperada
