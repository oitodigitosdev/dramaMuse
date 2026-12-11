import base64
import json

import pytest
import requests

from dramamuse import llm


@pytest.fixture(autouse=True)
def _sem_chaves_reais(monkeypatch, tmp_path):
    """Bloqueia o login real do Codex; testes de Codex apontam o caminho."""
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")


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
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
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
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    pedidos = []
    monkeypatch.setattr(
        llm, "_chamar_llm",
        lambda *a, **k: pedidos.append(a) or json.dumps(_roteiro([_palavras(10)] * 6)))
    dados = llm.gerar_roteiro("tema", dry_run=False)
    from dramamuse.contrato import perfil_ativo
    assert any("palavras: 60" in erro for erro in perfil_ativo().erros_roteiro(dados))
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


def test_chamar_llm_envia_parametros_openai_compativel(monkeypatch):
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
    texto = llm._chamar_llm("https://fixture.invalid/v1", "modelo-x",
                            "chave-fake", [{"role": "user", "content": "oi"}],
                            effort="high", max_tokens=1234)

    assert texto == "{}"
    assert enviados["url"] == "https://fixture.invalid/v1/chat/completions"
    payload = enviados["json"]
    assert payload["model"] == "modelo-x"
    assert payload["messages"] == [{"role": "user", "content": "oi"}]
    assert payload["max_completion_tokens"] == 1234
    assert payload["reasoning_effort"] == "high"
    assert "temperature" not in payload
    assert "max_tokens" not in payload
    assert enviados["timeout"] == 600


def test_config_llm_usa_os_padroes_do_codex(monkeypatch, tmp_path):
    for nome in ("DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL", "DRAMAMUSE_LLM_EFFORT",
                 "DRAMAMUSE_LLM_MAX_TOKENS"):
        monkeypatch.delenv(nome, raising=False)
    token = _jwt({"exp": 9999999999,
                  "https://api.openai.com/auth": {"chatgpt_account_id": "conta"}})
    caminho = tmp_path / "auth.json"
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": "conta"}}), encoding="utf-8")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    cfg = llm._config_llm()
    assert cfg.base == llm.CODEX_BASE
    assert cfg.model == "gpt-6.2-sol"
    assert cfg.effort == "medium"
    assert cfg.max_tokens == 32000
    assert cfg.chave == token
    assert cfg.nome == "openai-codex"


@pytest.fixture
def ambiente_cadeia(monkeypatch, tmp_path):
    for nome in ("DRAMAMUSE_LLM_BASE", "DRAMAMUSE_LLM_MODEL", "DRAMAMUSE_LLM_EFFORT",
                 "DRAMAMUSE_LLM_MAX_TOKENS", "GEMINI_API_KEY"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")
    return monkeypatch


def _auth_codex(tmp_path):
    token = _jwt({"exp": 9999999999,
                  "https://api.openai.com/auth": {"chatgpt_account_id": "conta"}})
    caminho = tmp_path / "auth.json"
    caminho.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": token, "account_id": "conta",
        "refresh_token": "refresh-fixture"}}), encoding="utf-8")
    return caminho, token


def _resposta_codex(texto: str):
    """SSE de `response.completed` como o backend Codex devolve."""
    evento = {"type": "response.completed", "response": {"output": [
        {"type": "message", "content": [{"type": "output_text", "text": texto}]}]}}
    resposta = requests.Response()
    resposta.status_code = 200
    resposta._content = b"\n".join([
        b"event: response.completed",
        b"data: " + json.dumps(evento).encode(),
        b"",
    ])
    resposta._content_consumed = True
    return resposta


@pytest.mark.parametrize("com_gemini, com_codex", [(True, True), (True, False),
                                                   (False, True), (False, False)])
@pytest.mark.parametrize("effort", [None, "off", "low", "medium", "high", "max"])
def test_cadeia_llm_ordena_modelos_e_filtra_por_credencial(
        ambiente_cadeia, tmp_path, com_gemini, com_codex, effort):
    if com_gemini:
        ambiente_cadeia.setenv("GEMINI_API_KEY", "gemini-fake")
    token = ""
    if com_codex:
        caminho, token = _auth_codex(tmp_path)
        ambiente_cadeia.setattr(llm, "CODEX_AUTH_PATH", caminho)
    if effort is not None:
        ambiente_cadeia.setenv("DRAMAMUSE_LLM_EFFORT", effort)
    ambiente_cadeia.setenv("DRAMAMUSE_LLM_MAX_TOKENS", "1234")
    esperado = []
    if com_gemini:
        esperado.append(llm.ConfigLLM(llm.GEMINI_BASE, llm.GEMINI_MODEL, "gemini-fake",
                                      effort or "medium", 1234, "gemini"))
    if com_codex:
        esperado.append(llm.ConfigLLM(llm.CODEX_BASE, llm.CODEX_MODEL, token,
                                      effort or "medium", 1234, "openai-codex"))
    assert llm._cadeia_llm() == esperado


def test_cadeia_llm_override_codex_usa_o_token_do_codex_cli(ambiente_cadeia, tmp_path):
    caminho, token = _auth_codex(tmp_path)
    ambiente_cadeia.setattr(llm, "CODEX_AUTH_PATH", caminho)
    ambiente_cadeia.setenv("DRAMAMUSE_LLM_BASE", llm.CODEX_BASE + "/")
    ambiente_cadeia.setenv("DRAMAMUSE_LLM_MODEL", "gpt-6.2-sol")
    assert llm._cadeia_llm() == [
        llm.ConfigLLM(llm.CODEX_BASE, "gpt-6.2-sol", token, "medium", 32000, "override")]


def test_config_llm_le_o_ambiente(monkeypatch, tmp_path):
    caminho, token = _auth_codex(tmp_path)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    monkeypatch.setenv("DRAMAMUSE_LLM_BASE", llm.CODEX_BASE + "/")
    monkeypatch.setenv("DRAMAMUSE_LLM_MODEL", "modelo-x")
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", "low")
    monkeypatch.setenv("DRAMAMUSE_LLM_MAX_TOKENS", "999")
    cfg = llm._config_llm()
    assert cfg.base == llm.CODEX_BASE
    assert cfg.model == "modelo-x"
    assert cfg.effort == "low"
    assert cfg.max_tokens == 999
    assert cfg.chave == token
    assert cfg.nome == "override"


@pytest.mark.parametrize("valor", ["off", "low", "medium", "high", "max"])
def test_config_llm_aceita_o_registro_de_effort(monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", valor)
    assert llm._config_llm().effort == valor


@pytest.mark.parametrize("valor", ["minimal", "alta", ""])
def test_config_llm_recusa_effort_fora_do_registro(monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_LLM_EFFORT", valor)
    with pytest.raises(RuntimeError, match="DRAMAMUSE_LLM_EFFORT"):
        llm._config_llm()


def test_config_llm_recusa_max_tokens_nao_inteiro(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_LLM_MAX_TOKENS", "muito")
    with pytest.raises(RuntimeError, match="DRAMAMUSE_LLM_MAX_TOKENS"):
        llm._config_llm()


def test_credencial_codex_le_o_access_token_do_login(tmp_path):
    caminho, token = _auth_codex(tmp_path)
    assert llm._credencial_codex(caminho) == (token, llm.CODEX_BASE)


def test_credencial_codex_usa_codex_home_quando_definido(monkeypatch, tmp_path):
    caminho, token = _auth_codex(tmp_path)
    museu = tmp_path / "codex-home"
    museu.mkdir()
    (museu / "auth.json").write_bytes(caminho.read_bytes())
    monkeypatch.setenv("CODEX_HOME", str(museu))
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "nao-usado.json")
    enviados = {}

    def post(url, **kwargs):
        enviados.update(url=url, **kwargs)
        return _resposta_codex("texto do codex")

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "texto do codex"
    assert enviados["url"] == llm.CODEX_BASE + "/responses"
    assert enviados["headers"]["Authorization"] == f"Bearer {token}"
    assert enviados["headers"]["chatgpt-account-id"] == "conta"


def test_codex_home_so_com_espacos_cai_no_caminho_padrao(monkeypatch, tmp_path):
    caminho, token = _auth_codex(tmp_path)
    monkeypatch.setenv("CODEX_HOME", "   ")
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", caminho)
    enviados = {}

    def post(url, **kwargs):
        enviados.update(url=url, **kwargs)
        return _resposta_codex("ok")

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "ok"
    assert enviados["headers"]["Authorization"] == f"Bearer {token}"


def test_codex_home_com_til_resolve_no_home_do_ambiente(monkeypatch, tmp_path):
    caminho, token = _auth_codex(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", "~/alt")
    (tmp_path / "alt").mkdir()
    (tmp_path / "alt" / "auth.json").write_bytes(caminho.read_bytes())
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "nao-usado.json")
    enviados = {}

    def post(url, **kwargs):
        enviados.update(url=url, **kwargs)
        return _resposta_codex("ok")

    monkeypatch.setattr(requests, "post", post)

    assert llm.completar([{"role": "user", "content": "oi"}]) == "ok"
    assert enviados["headers"]["Authorization"] == f"Bearer {token}"


def test_credencial_codex_nao_modifica_o_arquivo(tmp_path):
    caminho, _ = _auth_codex(tmp_path)
    antes = caminho.read_bytes()
    mtime = caminho.stat().st_mtime_ns
    assert llm._credencial_codex(caminho) is not None
    assert llm._conta_do_arquivo_codex(caminho) == "conta"
    assert caminho.read_bytes() == antes
    assert caminho.stat().st_mtime_ns == mtime


@pytest.mark.parametrize("conteudo", [None, "{quebrado", "", "null", "{}",
                                      '{"tokens": {}}', '{"tokens": []}',
                                      '{"tokens": {"access_token": ""}}',
                                      '{"tokens": {"access_token": "   "}}',
                                      '{"tokens": {"access_token": 7}}',
                                      '{"credential_pool": {"openai-codex": '
                                      '[{"access_token": "token-legado"}]}}'])
def test_credencial_codex_ignora_arquivo_sem_token(tmp_path, conteudo):
    caminho = tmp_path / "auth.json"
    if conteudo is not None:
        caminho.write_text(conteudo, encoding="utf-8")
    assert llm._credencial_codex(caminho) is None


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
    with pytest.raises(RuntimeError, match=r"LLM sem conteudo \(finish=length"):
        llm._chamar_llm("https://fixture.invalid/v1", "m", "k", [])


# --- perfil en_folclore (M3): roteiro EN real, validacoes e feedback ---------------

_FALAS_EN = [
    "I took the night shift on the river road because the day bus had stopped running "
    "it, and the dispatcher pays double after dark. The route sheet kept the same old "
    "double pay note.",
    "The first hours are only fog and frogs, until a woman in a white dress waved for "
    "me to stop near the old wooden bridge tonight. Fog closed behind the old bridge "
    "like a door.",
    "She was not standing there anymore when I checked the mirror, but her wet "
    "handprints stayed on the glass all the way to the fork. I kept the wipers off so "
    "the prints would stay.",
    "Every night after that she waited a little closer to the road, and the radio "
    "played one song I had never heard, always at the same bend. The song always started "
    "where the old asphalt cracked.",
    "The older drivers only said the river takes one passenger every year, and that is "
    "exactly why the dispatcher pays double for that route. Nobody in the depot would say "
    "her name out loud.",
    "Last Friday she climbed aboard while I was parked, dripping river water down the "
    "aisle, and told me to drive in my own mother's voice. The aisle light flickered twice "
    "and then held still.",
    "I drove. At the terminal she was gone, the seats were dry, and the radio asked me "
    "in a whisper if I would take the same shift tomorrow. I still park under the same old "
    "terminal lamp.",
]


def _bom_roteiro_en() -> dict:
    """Roteiro EN v2 valido no contrato v2.4 (7 cenas, 245 palavras, 2 imagens/cena)."""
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
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    pedidos = []

    def falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return json.dumps(_bom_roteiro_en())

    monkeypatch.setattr(llm, "_chamar_llm", falso)
    dados = llm.gerar_roteiro("the night bus on the river road", dry_run=False)

    assert pedidos[0][0]["content"] == llm.SYSTEM_EN
    prompt = pedidos[0][1]["content"]
    assert "standalone" in prompt
    assert "270-290 words" in prompt
    assert "6-8 scenes" in prompt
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


def test_en_sem_chave_aborta(monkeypatch, temporada_en, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", tmp_path / "sem-auth.json")
    with pytest.raises(RuntimeError,
                       match=r"GEMINI_API_KEY ausente.*\.codex/auth\.json.*codex login"):
        llm.gerar_roteiro("tema", dry_run=False)


def test_en_poucas_palavras_nao_reprova_por_tamanho(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    def curtas(r):
        for c in r["cenas"]:
            c["fala"] = "too short"

    dados = _en_em(curtas)
    from dramamuse.contrato import perfil_ativo
    assert not any("palavras:" in erro for erro in perfil_ativo().erros_roteiro(dados))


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
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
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
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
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
    assert "The narration lasted 50.0s" in pedido
    assert "do not rewrite solely to fit a time window" in pedido
    assert "must be 61-65s" not in pedido


def test_feedback_duracao_pt_continua_em_portugues():
    from dramamuse.contrato import PT_40S
    pedido = llm.feedback_duracao(120, 30.0, ct=PT_40S)
    assert pedido.startswith("A narracao de 120 palavras durou 30,0s; precisa de 38-42s")


def test_system_en_e_independente_no_canal_legends_in_ink():
    assert "Legends in Ink" in llm.SYSTEM_EN
    assert "The Night Road Tapes" not in llm.SYSTEM_EN
    assert "Brazilian Night" not in llm.SYSTEM_EN
    assert "one complete account" not in llm.SYSTEM_EN
    assert "standalone" in llm.SYSTEM_EN.lower()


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


def _jwt(payload):
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{corpo}.signature"


@pytest.mark.parametrize("payload, esperado", [
    ({"exp": 2000}, False), ({"exp": 1120}, True), ({"exp": 999}, True),
    ({}, False), ({"exp": "invalido"}, False), ([], False),
])
def test_jwt_expiracao(monkeypatch, payload, esperado):
    monkeypatch.setattr(llm.time, "time", lambda: 1000)
    assert llm._jwt_expira_em_breve(_jwt(payload)) is esperado


@pytest.mark.parametrize("token", ["opaco", "a.b", "a.!.c", "a.b.c.d"])
def test_jwt_invalido_nao_e_tratado_como_expirado(token):
    assert llm._jwt_expira_em_breve(token) is False


@pytest.mark.parametrize("status,corpo", [(402, ""), (403, "insufficient credits")])
def test_provedor_sem_credito_vai_para_o_fim_ate_expirar(monkeypatch, status, corpo):
    import requests

    cadeia = [llm.ConfigLLM("https://fixture.invalid", modelo, "fake", "high", 100, nome)
              for nome, modelo in [("sem-saldo", "a"), ("saudavel", "b")]]
    monkeypatch.setattr(llm, "_cadeia_llm", lambda: cadeia)
    agora = [100.0]
    monkeypatch.setattr(llm, "_relogio", lambda: agora[0])
    chamadas = []
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = corpo.encode()

    def chamar(cfg, mensagens, **kwargs):
        chamadas.append(cfg.nome)
        if cfg.nome == "sem-saldo":
            raise requests.HTTPError("credito", response=resposta)
        return "ok"

    monkeypatch.setattr(llm, "_chamar_com_retry", chamar)
    assert llm.completar([]) == "ok"
    assert chamadas == ["sem-saldo", "saudavel"]
    chamadas.clear()
    assert llm.completar([]) == "ok"
    assert chamadas == ["saudavel"]
    agora[0] += llm.TTL_PROVEDOR_FRIO_S
    chamadas.clear()
    assert llm.completar([]) == "ok"
    assert chamadas == ["sem-saldo", "saudavel"]


def test_provedores_todos_frios_continuam_disponiveis(monkeypatch):
    cfg = llm.ConfigLLM("https://fixture.invalid", "a", "fake", "high", 100, "unico")
    monkeypatch.setattr(llm, "_cadeia_llm", lambda: [cfg])
    monkeypatch.setattr(llm, "_relogio", lambda: 100.0)
    llm._PROVEDORES_FRIOS["unico:a"] = 200.0
    monkeypatch.setattr(llm, "_chamar_com_retry", lambda *a, **k: "ok")
    assert llm.completar([]) == "ok"
    llm._PROVEDORES_FRIOS.clear()
    assert llm._PROVEDORES_FRIOS == {}


def test_completar_deixa_stdout_limpo_para_o_seletor(monkeypatch, capsys):
    cfg = llm.ConfigLLM("https://fixture.invalid", "a", "fake", "high", 100, "openai-codex")
    monkeypatch.setattr(llm, "_cadeia_llm", lambda: [cfg])
    monkeypatch.setattr(llm, "_chamar_com_retry", lambda *a, **k: "roteiro")
    assert llm.completar([]) == "roteiro"
    capturado = capsys.readouterr()
    assert capturado.out == ""
    assert "LLM provider openai-codex" in capturado.err


def test_completar_aceita_effort_e_max_tokens_opcionais(monkeypatch):
    cfg = llm.ConfigLLM(
        llm.GEMINI_BASE, llm.GEMINI_MODEL, "fake",
        llm.PADRAO_EFFORT, llm.MAX_TOKENS_LLM_PADRAO, llm.PROVEDOR_GEMINI,
    )
    recebidos: list[tuple[str, int]] = []
    monkeypatch.setattr(llm, "_cadeia_llm", lambda: [cfg])
    monkeypatch.setattr(llm, "_chamar_com_retry",
                        lambda c, m: recebidos.append((c.effort, c.max_tokens)) or "ok")

    assert llm.completar([{"role": "user", "content": "oi"}]) == "ok"
    assert llm.completar([{"role": "user", "content": "oi"}],
                         effort="low", max_tokens=8192) == "ok"
    assert recebidos == [(llm.PADRAO_EFFORT, llm.MAX_TOKENS_LLM_PADRAO), ("low", 8192)]
    with pytest.raises(ValueError, match="effort invalido"):
        llm.completar([{"role": "user", "content": "oi"}], effort="ultra")
    with pytest.raises(ValueError, match="max_tokens exige inteiro positivo"):
        llm.completar([{"role": "user", "content": "oi"}], max_tokens=0)


def test_prompt_do_roteiro_animado_pede_narrador_crianca():
    from dramamuse.contrato import perfil
    ct = perfil("en_folclore")
    animado = llm._prompt_usuario_en("tema", ct, template_video="animado")
    assert "T2 ANIMATED NARRATOR" in animado
    assert "first person" in animado
    assert "boy about 10 years old" in animado
    assert "adult the protagonist" in animado

    dossie = llm._prompt_usuario_en("tema", ct, template_video="dossie")
    assert "T2 ANIMATED NARRATOR" not in dossie
    padrao = llm._prompt_usuario_en("tema", ct)
    assert "T2 ANIMATED NARRATOR" not in padrao


def test_system_do_animado_nao_exige_protagonista_adulto():
    from dramamuse import llm_prompt
    from dramamuse.contrato import perfil

    sistema = llm.SYSTEM_EN_ANIMADO
    assert "adult protagonist" not in sistema
    assert "All humans are adults" not in sistema
    assert "boy about 10 years old" in sistema
    # O T1 continua byte a byte com o sistema antigo.
    assert llm_prompt.SYSTEM_EN != sistema
    assert "All humans are adults" in llm_prompt.SYSTEM_EN
    assert llm.SYSTEM_EN == llm_prompt.SYSTEM_EN

    # O pedido de imagens não exige idade adulta para o narrador do T2.
    ct = perfil("en_folclore")
    prompt = llm._prompt_usuario_en("tema", ct, template_video="animado")
    assert "adult ages for adult characters" in prompt
    assert "never described as a separate character" in prompt
    dossie = llm._prompt_usuario_en("tema", ct, template_video="dossie")
    assert "personagens (adult ages)" in dossie
