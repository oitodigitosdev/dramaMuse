import json

import pytest

from dramamuse import llm


def test_extrair_json_com_cerca():
    dados = llm._extrair_json('```json\n{"narracao": "x", "cenas": []}\n```')
    assert dados["narracao"] == "x"


def test_modelo_local_no_novo_contrato():
    dados = llm.gerar_roteiro("tema teste", dry_run=True)
    assert 5 <= len(dados["cenas"]) <= 7
    for c in dados["cenas"]:
        assert c["fala"] and c["prompt_imagem"]
    # narracao deriva das falas; metadados para post.md presentes
    assert dados["narracao"] == " ".join(c["fala"] for c in dados["cenas"])
    assert 60 <= len(dados["narracao"].split()) <= 120
    assert dados["metadados"]["hashtags"] and dados["metadados"]["titulo_post"]


def test_ban_metalinguagem_na_narracao():
    from dramamuse.llm import _normalizar
    import pytest
    ruim = {"titulo": "t", "narracao": "",
            "cenas": [{"fala": "Era uma noite fria.", "prompt_imagem": "x"}] * 5
            + [{"fala": "Historia inventada para arrepiar. Voce entraria?",
                "prompt_imagem": "x"}],
            "metadados": {}}
    with pytest.raises(ValueError):
        _normalizar(ruim, "tema")


def _roteiro(falas, prompt="a 40-year-old man, dark hallway"):
    return {"titulo": "t", "metadados": {"titulo_post": "O porteiro abriu a caixa"},
            "cenas": [{"fala": f, "prompt_imagem": prompt} for f in falas]}


def _palavras(n):
    return " ".join(["noite"] * n)


def test_roteiro_curto_falha_na_primeira_resposta_sem_reescrita(monkeypatch):
    """Contrato fora da faixa nao vira pedido de reescrita: falha permanente, 1 chamada."""
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    curto = json.dumps(_roteiro([_palavras(24)] * 3 + [_palavras(25)]))
    pedidos = []

    def falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return curto
    monkeypatch.setattr(llm, "_chamar_llm", falso)

    with pytest.raises(RuntimeError, match=r"cenas: 4 \(esperado 5 a 7\)"):
        llm.gerar_roteiro("tema", dry_run=False)
    assert len(pedidos) == 1


def test_roteiro_fora_do_contrato_falha_com_o_erro_medido(monkeypatch):
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    pedidos = []
    monkeypatch.setattr(
        llm, "_chamar_llm",
        lambda *a, **k: pedidos.append(a) or json.dumps(_roteiro([_palavras(10)] * 6)))
    with pytest.raises(RuntimeError, match=r"palavras: 60 \(esperado 90 a 140\)"):
        llm.gerar_roteiro("tema", dry_run=False)
    assert len(pedidos) == 1


@pytest.mark.parametrize("fala, prompt, violacao", [
    ("A menina bateu na porta", "a 30-year-old woman", "(menor de idade): 'menina'"),
    ("Ela bateu na porta", "a young girl at the door", "(menor de idade): 'young girl'"),
    ("A criança chorou no corredor", "a 30-year-old woman", "(menor de idade): 'crianca'"),
    ("Eu voltei de manhã para ver", "a 30-year-old woman", "(cena de dia): 'de manha'"),
    ("Isso aconteceu de verdade comigo", "a 30-year-old woman",
     "(alegacao de caso real): 'aconteceu de verdade'"),
])
def test_regras_de_idade_horario_e_caso_real(fala, prompt, violacao):
    falas = [f"{fala} {_palavras(13)}"] + [_palavras(18)] * 5
    with pytest.raises(ValueError) as e:
        llm._normalizar(_roteiro(falas, prompt=prompt), "tema")
    assert str(e.value) == f"LLM quebrou regra {violacao}"


def test_noite_adultos_e_baba_passam():
    fala = "A babá atendeu às três da manhã, já tarde da noite, e realmente ouviu alguém chamar"
    falas = [f"{fala} {_palavras(3)}"] + [_palavras(18)] * 5
    dados = llm._normalizar(_roteiro(falas, prompt="a 35-year-old nanny near the canteen"), "t")
    assert dados["narracao"].startswith("A babá atendeu às três da manhã")


def test_chamar_llm_envia_parametros_do_deepseek(monkeypatch):
    import requests

    enviados = {}

    def transporte(url, **kwargs):
        enviados["url"] = url
        enviados.update(kwargs)
        resposta = requests.Response()
        resposta.status_code = 200
        resposta._content = json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode()
        return resposta

    monkeypatch.setattr(requests, "post", transporte)
    texto = llm._chamar_llm("https://fixture.invalid/v1", "deepseek/deepseek-v4.1-flash",
                            "chave-fake", [{"role": "user", "content": "oi"}],
                            effort="high", max_tokens=1234)

    assert texto == "{}"
    assert enviados["url"] == "https://fixture.invalid/v1/chat/completions"
    payload = enviados["json"]
    assert payload["model"] == "deepseek/deepseek-v4.1-flash"
    assert payload["messages"] == [{"role": "user", "content": "oi"}]
    assert payload["max_completion_tokens"] == 1234
    assert payload["reasoning_effort"] == "high"
    assert "temperature" not in payload
    assert "max_tokens" not in payload
    assert enviados["timeout"] == 600


def test_config_llm_usa_os_padroes_do_grok(monkeypatch):
    for nome in ("DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL", "DRAMAMUSE_LLM_EFFORT",
                 "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.delenv("OPENCODE_GO_API_KEY", raising=False)
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    cfg = llm._config_llm()
    assert cfg.base == "https://api.commandcode.ai/provider/v1"
    assert cfg.model == "xai/grok-4.7"
    assert cfg.effort == "high"
    assert cfg.max_tokens == 32000
    assert cfg.chave == "fake"
    assert cfg.nome == "commandcode"


@pytest.fixture
def ambiente_cadeia(monkeypatch):
    for nome in ("DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL", "DRAMAMUSE_LLM_EFFORT",
                 "DRAMAMUSE_LLM_MAX_TOKENS", "COMMANDCODE_API_KEY", "COMMAND_CODE_API_KEY",
                 "OPENCODE_GO_API_KEY"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(llm, "_chave_do_arquivo", lambda: "")
    return monkeypatch


@pytest.mark.parametrize("com_cc, com_oc", [(True, True), (True, False), (False, True),
                                          (False, False)])
@pytest.mark.parametrize("effort", [None, "off", "low", "high", "max"])
def test_cadeia_llm_ordena_modelos_e_filtra_por_credencial(ambiente_cadeia, com_cc, com_oc,
                                                       effort):
    if com_cc:
        ambiente_cadeia.setenv("COMMANDCODE_API_KEY", "cc-fake")
    if com_oc:
        ambiente_cadeia.setenv("OPENCODE_GO_API_KEY", "oc-fake")
    if effort is not None:
        ambiente_cadeia.setenv("DRAMAMUSE_LLM_EFFORT", effort)
    ambiente_cadeia.setenv("DRAMAMUSE_LLM_MAX_TOKENS", "1234")
    cc = "https://api.commandcode.ai/provider/v1"
    oc = "https://opencode.ai/inference/go/openai/v1"
    modelos = [
        ("commandcode", cc, "xai/grok-4.7", "high", "cc-fake"),
        ("opencode-go", oc, "kimi-k3.1-pro", "high", "oc-fake"),
        ("commandcode", cc, "moonshotai/Kimi-K3.1-Pro", "high", "cc-fake"),
        ("opencode-go", oc, "glm-5.3", "high", "oc-fake"),
        ("commandcode", cc, "zai-org/GLM-5.3", "high", "cc-fake"),
        ("opencode-go", oc, "deepseek-v4.1-flash", "max", "oc-fake"),
        ("commandcode", cc, "deepseek/deepseek-v4.1-flash", "max", "cc-fake"),
    ]
    esperado = [llm.ConfigLLM(base, model, chave, effort or padrao, 1234, nome)
                for nome, base, model, padrao, chave in modelos
                if (nome == "commandcode" and com_cc) or (nome == "opencode-go" and com_oc)]
    assert llm._cadeia_llm() == esperado


@pytest.mark.parametrize("variavel, valor, base, model", [
    ("DRAMAMUSE_LLM_BASE", "https://opencode.ai/custom/v1/",
     "https://opencode.ai/custom/v1", "xai/grok-4.7"),
    ("DRAMAMUSE_LLM_MODEL", "modelo-x", "https://api.commandcode.ai/provider/v1", "modelo-x"),
])
@pytest.mark.parametrize("com_cc", [True, False])
def test_cadeia_llm_override_unico(ambiente_cadeia, variavel, valor, base, model, com_cc):
    ambiente_cadeia.setenv(variavel, valor)
    ambiente_cadeia.setenv("OPENCODE_GO_API_KEY", "oc-fake")
    if com_cc:
        ambiente_cadeia.setenv("COMMANDCODE_API_KEY", "cc-fake")
    assert llm._cadeia_llm() == [
        llm.ConfigLLM(base, model, "cc-fake" if com_cc else "oc-fake", "high", 32000,
                      "override")]


def test_config_llm_le_o_ambiente(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_LLM_BASE", "https://outro.invalid/v1/")
    monkeypatch.setenv("DRAMAMUSE_LLM_MODEL", "modelo-x")
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", "low")
    monkeypatch.setenv("DRAMAMUSE_LLM_MAX_TOKENS", "999")
    monkeypatch.delenv("OPENCODE_GO_API_KEY", raising=False)
    monkeypatch.delenv("COMMANDCODE_API_KEY", raising=False)
    monkeypatch.setenv("COMMAND_CODE_API_KEY", "Bearer fake-2")
    cfg = llm._config_llm()
    assert cfg.base == "https://outro.invalid/v1"
    assert cfg.model == "modelo-x"
    assert cfg.effort == "low"
    assert cfg.max_tokens == 999
    assert cfg.chave == "fake-2"
    assert cfg.nome == "override"


@pytest.mark.parametrize("valor", ["off", "low", "high", "max"])
def test_config_llm_aceita_o_registro_de_effort(monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", valor)
    assert llm._config_llm().effort == valor


@pytest.mark.parametrize("valor", ["medium", "minimal", "alta", ""])
def test_config_llm_recusa_effort_fora_do_registro(monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", valor)
    with pytest.raises(RuntimeError, match="DRAMAMUSE_LLM_EFFORT"):
        llm._config_llm()


def test_config_llm_recusa_max_tokens_nao_inteiro(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_LLM_MAX_TOKENS", "muito")
    with pytest.raises(RuntimeError, match="DRAMAMUSE_LLM_MAX_TOKENS"):
        llm._config_llm()


def test_chave_llm_prefere_o_env_e_cai_no_auth_json(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    pasta = tmp_path / ".commandcode"
    pasta.mkdir()
    (pasta / "auth.json").write_text(json.dumps({"apiKey": "do-arquivo"}), encoding="utf-8")
    monkeypatch.delenv("COMMANDCODE_API_KEY", raising=False)
    monkeypatch.delenv("COMMAND_CODE_API_KEY", raising=False)
    assert llm._chave_llm() == "do-arquivo"
    monkeypatch.setenv("COMMAND_CODE_API_KEY", "Bearer do-alias")
    assert llm._chave_llm() == "do-alias"
    monkeypatch.setenv("COMMANDCODE_API_KEY", "do-principal")
    assert llm._chave_llm() == "do-principal"


@pytest.mark.parametrize("conteudo", ["{quebrado", "", "null"])
def test_chave_llm_ignora_auth_json_invalido(monkeypatch, tmp_path, conteudo):
    monkeypatch.setenv("HOME", str(tmp_path))
    pasta = tmp_path / ".commandcode"
    pasta.mkdir()
    (pasta / "auth.json").write_text(conteudo, encoding="utf-8")
    monkeypatch.delenv("COMMANDCODE_API_KEY", raising=False)
    monkeypatch.delenv("COMMAND_CODE_API_KEY", raising=False)
    assert llm._chave_llm() == ""


def test_chamar_llm_usa_so_content_e_ignora_reasoning(monkeypatch):
    import requests

    def transporte(url, **kwargs):
        resposta = requests.Response()
        resposta.status_code = 200
        resposta._content = json.dumps({"choices": [{"message": {
            "reasoning_content": "pensando...", "content": '{"ok": true}'}}]}).encode()
        return resposta

    monkeypatch.setattr(requests, "post", transporte)
    assert llm._chamar_llm("https://fixture.invalid/v1", "m", "k", []) == '{"ok": true}'


def test_chamar_llm_sem_content_aborta_com_finish_e_usage(monkeypatch):
    import requests

    def transporte(url, **kwargs):
        resposta = requests.Response()
        resposta.status_code = 200
        resposta._content = json.dumps({"choices": [{
            "message": {"reasoning_content": "so raciocinio", "content": ""},
            "finish_reason": "length"}], "usage": {"completion_tokens": 10}}).encode()
        return resposta

    monkeypatch.setattr(requests, "post", transporte)
    with pytest.raises(RuntimeError, match=r"DeepSeek sem conteudo \(finish=length"):
        llm._chamar_llm("https://fixture.invalid/v1", "m", "k", [])


# --- perfil en_folclore (M3): roteiro EN real, validacoes e feedback ---------------

_FALAS_EN = [
    "I took the night shift on the river road because the day bus had stopped running "
    "it, and the dispatcher pays double after dark.",
    "The first hours are only fog and frogs, until a woman in a white dress waved for "
    "me to stop near the old wooden bridge tonight.",
    "She was not standing there anymore when I checked the mirror, but her wet "
    "handprints stayed on the glass all the way to the fork.",
    "Every night after that she waited a little closer to the road, and the radio "
    "played one song I had never heard, always at the same bend.",
    "The older drivers only said the river takes one passenger every year, and that is "
    "exactly why the dispatcher pays double for that route.",
    "Last Friday she climbed aboard while I was parked, dripping river water down the "
    "aisle, and told me to drive in my own mother's voice.",
    "I drove. At the terminal she was gone, the seats were dry, and the radio asked me "
    "in a whisper if I would take the same shift tomorrow.",
]


def _bom_roteiro_en() -> dict:
    """Roteiro EN v2 valido no contrato en_folclore (7 cenas, ~179 palavras, 2 imagens/cena)."""
    cenas = []
    for i, fala in enumerate(_FALAS_EN):
        cenas.append({
            "fala": fala,
            "estilo_voz": "hushed and close",
            "imagens": [
                {"ancora": 0.3, "descricao": f"river road at night, frame {i}-a",
                 "personagens": "one 40-year-old bus driver", "enquadramento": "wide shot"},
                {"ancora": 0.65, "descricao": f"bus cab at night, frame {i}-b",
                 "personagens": "none", "enquadramento": "close-up"},
            ],
        })
    return {
        "titulo": "The Night Bus", "estrutura": "found_diary", "criatura": "matinta_perera",
        "local": "Belem, Para (river road at night)", "gancho": "gancho", "tipo_twist": "twist",
        "desfecho": "desfecho", "continuidade": "continuidade",
        "cenas": cenas,
        "metadados": {
            "titulo_post": "The night bus that stops for nobody",
            "descricao": "A driver's route log.\nOriginal fiction inspired by Brazilian folklore.",
            "hashtags": ["#horror", "#folklore", "#shorts"],
            "comentario_fixado": "Would you take the same shift?",
            "formato_titulo": "place + creature",
            "folklore_note": "Told along the riverbanks where the night bus route runs.",
        },
    }


def _en_em(mudanca) -> dict:
    """Copia do roteiro EN valido com uma perturbacao; normaliza (o erro sobe)."""
    r = json.loads(json.dumps(_bom_roteiro_en()))
    mudanca(r)
    return llm._normalizar(r, "tema")


def test_en_geracao_real_usa_system_e_prompt_proprios(monkeypatch, temporada_en):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    pedidos = []

    def falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return json.dumps(_bom_roteiro_en())

    monkeypatch.setattr(llm, "_chamar_llm", falso)
    dados = llm.gerar_roteiro("the night bus on the river road", dry_run=False)

    assert pedidos[0][0]["content"] == llm.SYSTEM_EN
    prompt = pedidos[0][1]["content"]
    assert "first_person_confession" in prompt
    assert "106-230 words" in prompt
    assert "~18 words" in prompt  # alvo 127 palavras ~ 75s na voz Gemini medida
    assert 6 <= len(dados["cenas"]) <= 8
    assert all(len(c["imagens"]) == 2 for c in dados["cenas"])
    assert all(c["estilo_voz"] for c in dados["cenas"])
    assert all(isinstance(i["ancora"], float) and 0.0 <= i["ancora"] <= 1.0
               for c in dados["cenas"] for i in c["imagens"])
    assert dados["estrutura"] == "found_diary"
    assert dados["metadados"]["folklore_note"]
    assert dados["narracao"] == " ".join(c["fala"] for c in dados["cenas"])


def test_en_dry_run_modelo_no_contrato(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    dados = llm.gerar_roteiro("tema teste", dry_run=True)
    assert 6 <= len(dados["cenas"]) <= 8
    assert all(len(c["imagens"]) == 2 for c in dados["cenas"])
    assert all(c["estilo_voz"] for c in dados["cenas"])
    assert all(0.0 <= i["ancora"] <= 1.0 for c in dados["cenas"] for i in c["imagens"])


def test_en_sem_chave_aborta(monkeypatch, temporada_en):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("COMMANDCODE_API_KEY", raising=False)
    monkeypatch.delenv("COMMAND_CODE_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_chave_do_arquivo", lambda: "")
    with pytest.raises(RuntimeError, match="COMMANDCODE_API_KEY ausente"):
        llm.gerar_roteiro("tema", dry_run=False)


def test_en_poucas_palavras_reprova(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def curtas(r):
        for c in r["cenas"]:
            c["fala"] = "too short"

    with pytest.raises(ValueError, match="palavras: 14"):
        _en_em(curtas)


def test_en_cenas_de_menos_reprova(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def menos(r):
        r["cenas"] = r["cenas"][:4]

    with pytest.raises(ValueError, match="cenas: 4"):
        _en_em(menos)


def test_en_cena_sem_duas_imagens_reprova(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def uma(r):
        r["cenas"][0]["imagens"] = r["cenas"][0]["imagens"][:1]

    with pytest.raises(ValueError, match="exatamente 2 imagens"):
        _en_em(uma)


@pytest.mark.parametrize("valor", [1.5, -0.01, "0.5", None])
def test_en_ancora_invalida_reprova(monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def ruina(r):
        if valor is None:
            del r["cenas"][2]["imagens"][1]["ancora"]
        else:
            r["cenas"][2]["imagens"][1]["ancora"] = valor

    with pytest.raises(ValueError, match="ancora"):
        _en_em(ruina)


def test_en_cena_sem_estilo_voz_reprova(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def sem_estilo(r):
        del r["cenas"][0]["estilo_voz"]

    with pytest.raises(ValueError, match="estilo_voz"):
        _en_em(sem_estilo)


@pytest.mark.parametrize("valor, esperado", [
    (["one 40-year-old bus driver", "one 30-year-old woman"],
     "one 40-year-old bus driver, one 30-year-old woman"),
    (None, ""),
    (40, "40"),
])
def test_en_personagens_nao_texto_vira_texto(monkeypatch, valor, esperado):
    """Job de 2026-10-19 (S01E16): o modelo devolveu `personagens` fora do texto e o
    episodio inteiro caiu. O campo nao alimenta imagem nenhuma (a imagem nasce da
    `descricao`), entao vira texto em vez de reprovar o roteiro."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def ruina(r):
        for c in r["cenas"]:
            c["imagens"][0]["personagens"] = valor

    dados = _en_em(ruina)
    assert dados["cenas"][0]["imagens"][0]["personagens"] == esperado
    assert dados["cenas"][0]["imagens"][0]["descricao"] == "river road at night, frame 0-a"


def test_en_enquadramento_lista_vira_texto(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def ruina(r):
        r["cenas"][1]["imagens"][1]["enquadramento"] = ["close-up", "wide shot"]

    dados = _en_em(ruina)
    assert dados["cenas"][1]["imagens"][1]["enquadramento"] == "close-up, wide shot"


@pytest.mark.parametrize("valor", [[], None, 1.5])
def test_en_descricao_nao_texto_ainda_reprova(monkeypatch, valor):
    """A `descricao` e o prompt da imagem: continua exigindo texto."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def ruina(r):
        r["cenas"][0]["imagens"][0]["descricao"] = valor

    with pytest.raises(ValueError, match="imagem descricao exige texto"):
        _en_em(ruina)


def test_en_personagens_lista_nao_gasta_tentativa(monkeypatch, temporada_en):
    """O mesmo payload do job de 2026-10-19 volta na primeira tentativa, sem reescrita."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    roteiro = json.loads(json.dumps(_bom_roteiro_en()))
    for c in roteiro["cenas"]:
        c["imagens"][0]["personagens"] = ["one 40-year-old bus driver"]
    chamadas = []

    def falso(base, model, chave, mensagens, **k):
        chamadas.append(mensagens)
        return json.dumps(roteiro)

    monkeypatch.setattr(llm, "_chamar_llm", falso)
    dados = llm.gerar_roteiro("the night bus on the river road", dry_run=False)
    assert len(chamadas) == 1
    assert dados["cenas"][0]["imagens"][0]["personagens"] == "one 40-year-old bus driver"


@pytest.mark.parametrize("injecao, regra", [
    ("This is a true story", "alegacao de fato real"),
    ("A little boy watched from the door", "menor de idade"),
    ("There was gore on the wall", "gore"),
    ("It happened in 1987", "ano explicito"),
    ("Just a story", "metalinguagem"),
])
def test_en_proibidos_reprovam(monkeypatch, injecao, regra):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def injetar(r):
        r["cenas"][0]["fala"] += " " + injecao

    with pytest.raises(ValueError, match=regra):
        _en_em(injetar)


def test_en_ano_no_folklore_note_reprova(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def nota(r):
        r["metadados"]["folklore_note"] = "First recorded in 1917 along the coast."

    with pytest.raises(ValueError, match="ano explicito"):
        _en_em(nota)


def test_en_contrato_invalido_falha_na_primeira_resposta(monkeypatch, temporada_en):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    ruim = json.loads(json.dumps(_bom_roteiro_en()))
    ruim["cenas"] = ruim["cenas"][:4]
    pedidos = []

    def falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return json.dumps(ruim)

    monkeypatch.setattr(llm, "_chamar_llm", falso)
    with pytest.raises(RuntimeError, match="cenas: 4"):
        llm.gerar_roteiro("tema", dry_run=False)

    assert len(pedidos) == 1


def test_en_feedback_duracao_em_ingles():
    from dramamuse.contrato import EN_FOLCLORE
    pedido = llm.feedback_duracao(160, 50.0, ct=EN_FOLCLORE)
    assert pedido.startswith("The narration of 160 words lasted 50.0s; it must be 61-95s")
    assert "~230 words (about 33 per scene)" in pedido


def test_feedback_duracao_pt_continua_em_portugues():
    from dramamuse.contrato import PT_40S
    pedido = llm.feedback_duracao(120, 30.0, ct=PT_40S)
    assert pedido.startswith("A narracao de 120 palavras durou 30,0s; precisa de 38-42s")


def test_system_en_e_da_temporada_night_road_tapes():
    assert "The Night Road Tapes" in llm.SYSTEM_EN
    assert "Brazilian Night" not in llm.SYSTEM_EN
    assert "one complete account" not in llm.SYSTEM_EN
    assert "next chapter" in llm.SYSTEM_EN.lower()


def test_en_prompt_pede_o_titulo_com_a_temporada():
    from dramamuse.contrato import EN_FOLCLORE
    pedido = llm._prompt_usuario_en("s01e14 season outline", EN_FOLCLORE)
    assert "<Title> | The Night Road Tapes S01ENN" in pedido


def test_en_prompt_pede_os_campos_de_continuidade_do_seriado():
    from dramamuse.contrato import EN_FOLCLORE
    pedido = llm._prompt_usuario_en("s01e16 season outline", EN_FOLCLORE)
    assert "abre_do_anterior" in pedido
    assert "fio_que_avanca" in pedido
    assert "gancho_proximo" in pedido
    assert "last sentence of the narration must be gancho_proximo" in pedido
    assert "first fala continues abre_do_anterior" in pedido


def test_en_campos_do_seriado_sao_preservados_e_precisam_ser_texto(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    r = _bom_roteiro_en()
    r["abre_do_anterior"] = "The shadow by the corral gate returned."
    r["fio_que_avanca"] = "The bus follows the river road."
    r["gancho_proximo"] = "The recorder asks who is driving."
    dados = llm._normalizar(r, "tema")
    assert dados["abre_do_anterior"] == "The shadow by the corral gate returned."
    assert dados["fio_que_avanca"] == "The bus follows the river road."
    assert dados["gancho_proximo"] == "The recorder asks who is driving."

    def nao_texto(ruim):
        ruim["gancho_proximo"] = 3

    with pytest.raises(ValueError, match="gancho_proximo exige texto"):
        _en_em(nao_texto)
