"""Fixtures compartilhadas: nenhum teste deve ler o clone real do segundo cerebro."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import settings as _hypothesis_settings

_hypothesis_settings.register_profile(
    "ci",
    max_examples=100,
    derandomize=True,
    deadline=None,
    database=None,
    print_blob=True,
)
_hypothesis_settings.load_profile("ci")

ROOT = Path(__file__).resolve().parents[1]
JOB = ROOT / "scripts" / "dramamuse-job-en.sh"
DURACOES_SLOW = ROOT / "tests" / "duracoes_slow.json"
CRED_PADRAO = ("Kevin MacLeod (incompetech.com)\n"
               "Licensed under Creative Commons: By Attribution 4.0 License")


@pytest.fixture(autouse=True)
def pythonpath_do_src_para_subprocessos(monkeypatch):
    """Subprocesso de teste sempre acha `dramamuse`, mesmo sem PYTHONPATH herdado."""
    resolvido = str(ROOT / "src")
    atual = os.environ.get("PYTHONPATH")
    partes = [resolvido, *([atual] if atual else [])]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(partes))


def _shard_slow():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "shard_slow", ROOT / "scripts" / "shard_slow.py")
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def pytest_addoption(parser):
    parser.addoption(
        "--shard",
        action="store",
        default=None,
        help="roda só a parte I dos testes coletados: --shard=I/N (I começa em 1); "
             "vale para as regressões rápidas e para -m slow; "
             "DRAMAMUSE_SHARD=I/N faz o mesmo",
    )


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Com --shard (ou DRAMAMUSE_SHARD), deseleciona o que não é da parte I/N."""
    valor = config.getoption("--shard") or os.environ.get("DRAMAMUSE_SHARD")
    if not valor:
        return
    shard = _shard_slow()
    try:
        parte, total = shard.parse_shard(valor)
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    duracoes = shard.carregar_duracoes(DURACOES_SLOW)
    escolhidos = shard.selecionar([item.nodeid for item in items], parte, total, duracoes)
    manter, tirar = [], []
    for item in items:
        (manter if item.nodeid in escolhidos else tirar).append(item)
    if tirar:
        config.hook.pytest_deselected(items=tirar)
    items[:] = manter


@pytest.fixture(autouse=True)
def _renderer_ffmpeg(monkeypatch):
    """Os testes existentes esperam o caminho ffmpeg; o padrao novo e remotion_m4.

    Testes do renderer remotion removem a variavel no proprio teste.
    """
    monkeypatch.setenv("DRAMAMUSE_RENDERER", "ffmpeg")


@pytest.fixture
def temporada_en(tmp_path, monkeypatch):
    """Temporada minima para o portao do EN: sem `DRAMAMUSE_TEMPORADA` o app le a
    pasta real do segundo cerebro; o teste nao depende da maquina ter o clone."""
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e11.md").write_text(
        "Status: feito\n\n# S01E11\n- continuity: the shadow by the corral gate\n",
        encoding="utf-8")
    (pasta / "s01e12.md").write_text(
        "Status: proximo\n\n# S01E12 (draft outline)\n"
        "- the night bus on the river road at midnight\n",
        encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    return pasta


@pytest.fixture
def audio_wav():
    import io
    import math
    import struct
    import wave
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        amostras = [int(8000 * math.sin(2 * math.pi * 440 * i / 24000)) for i in range(2400)]
        f.writeframes(struct.pack(f"<{len(amostras)}h", *amostras))
    return out.getvalue()


@pytest.fixture
def audio_mp3(tmp_path):
    import subprocess
    destino = tmp_path / "fixture-audio.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "sine=f=440:d=0.1", "-c:a", "libmp3lame", str(destino)], check=True)
    audio = destino.read_bytes()
    destino.unlink()
    return audio


@pytest.fixture
def trilha_com_credito(tmp_path):
    """Faixa local com sidecar CC-BY valido para geracoes nao-dry-run."""
    faixa = tmp_path / "trilha-fixture.mp3"
    faixa.write_bytes(b"x")
    (tmp_path / "trilha-fixture.credito.txt").write_text(
        "Trilha — " + CRED_PADRAO, encoding="utf-8")
    return str(faixa)


@pytest.fixture
def tentativa(monkeypatch):
    """Observa a tentativa privada sem impedir sua limpeza ou promoção."""
    from pathlib import Path
    from dramamuse import pipeline

    dados, falhas = {}, []
    gerar = pipeline._gerar_episodio

    def arquivos(pasta):
        return {str(p.relative_to(pasta)): p.read_bytes()
                for p in pasta.rglob("*") if p.is_file()}

    def observar(pasta, *args, **kwargs):
        stage = Path(pasta)
        slug = stage.name.split(".staging-", 1)[0][1:]
        canonico = stage.parent / slug
        antes = arquivos(canonico)
        try:
            return gerar(pasta, *args, **kwargs)
        except BaseException:
            tentativa = arquivos(stage)
            dados.update(tentativa)
            falhas.append((stage, canonico, antes, tentativa))
            raise

    monkeypatch.setattr(pipeline, "_gerar_episodio", observar)
    yield dados
    for stage, canonico, antes, tentativa in falhas:
        assert not stage.exists()
        depois = arquivos(canonico)
        assert "publicacao.json" not in depois
        for nome in ("template.json", "roteiro_template.json"):
            if nome in depois and depois[nome] != antes.get(nome):
                assert depois[nome] == tentativa[nome]
                antes[nome] = tentativa[nome]
        permitidos = {"recuperacao.json", "roteiro.json", "post.md", "narracao.mp3",
                      "narracao.json", "legendas.srt", "legendas.ass", "manifesto.json"}

        def da_recuperacao(k, permitidos=permitidos):
            return k in permitidos or k.startswith(("cena-", "imagem-", "fala-"))

        if "recuperacao.json" in depois:
            for k in [k for k in depois if da_recuperacao(k)]:
                depois.pop(k)
            antes = {k: v for k, v in antes.items() if not da_recuperacao(k)}
        else:
            extra = {
                k: v for k, v in depois.items()
                if k not in antes and da_recuperacao(k)
            }
            for k in extra:
                depois.pop(k)
        assert depois == antes

@pytest.fixture(autouse=True)
def dados_em_tmp_por_padrao(monkeypatch, tmp_path):
    """Nenhum teste escreve em `$DRAMAMUSE_DADOS` real (nem `gasto-gemini.jsonl`).

    O teste que precisa de outro destino define a env no proprio corpo, e o que
    exercita o padrao `out/` do cwd a apaga (o monkeypatch do teste roda depois).
    """
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path / "dados"))


@pytest.fixture(autouse=True)
def biblioteca_em_tmp_inexistente(monkeypatch, tmp_path):
    """A suite nao le a biblioteca real do host (padrao `/projetos/...`).

    Sem `DRAMAMUSE_BIBLIOTECA`, `biblioteca.raiz()` cairia na pasta de dados da
    maquina: um asset real mudaria o resultado do teste e o CI nao teria a mesma
    resposta. A raiz padrao da suite e uma pasta temporaria que nao existe (a
    biblioteca fica indisponivel e o catalogo vazio); o teste que precisa de
    assets define `DRAMAMUSE_BIBLIOTECA` no proprio corpo (monkeypatch roda depois).
    """
    from dramamuse import biblioteca

    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(tmp_path / "biblioteca-inexistente"))


@pytest.fixture(autouse=True)
def sem_juiz_visual_por_env(monkeypatch):
    """A suite nao chama o juiz visual (TypeSafe) por acidente.

    Vale para os modulos que redefinem `configuracao_provedores_fake` (o nome
    unico nao e sobrescrito). Os testes do proprio juiz apagam a env no teste,
    e o monkeypatch do teste roda depois deste autouse.
    """
    monkeypatch.setenv("DRAMAMUSE_JUIZ_VISUAL", "0")


@pytest.fixture(autouse=True)
def sem_whisper_por_env(monkeypatch):
    """A suite existente nao dispara whisper real em audios sinteticos."""
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")

def _token_codex_fixture() -> str:
    import base64

    payload = {"exp": 9999999999,
               "https://api.openai.com/auth": {"chatgpt_account_id": "conta-fixture"}}
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


@pytest.fixture(autouse=True)
def configuracao_provedores_fake(monkeypatch, request, tmp_path_factory):

    from dramamuse import llm
    # Os testes optam pelos provedores explicitamente, sem herdar as chaves reais.
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    for nome in ("META_API_KEY", "MINIMAX_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.setenv(nome, "fixture-offline")
    # Credencial Codex de fixture: da um provider ao roteiro sem tocar no login real.
    auth = tmp_path_factory.mktemp("codex-auth") / "auth.json"
    auth.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": _token_codex_fixture(), "account_id": "conta-fixture",
        "refresh_token": "refresh-fixture"}}),
        encoding="utf-8")
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", auth)


@pytest.fixture(autouse=True)
def sem_runware_por_env(monkeypatch):
    """Os testes optam pela Runware explicitamente, sem herdar chave da máquina."""
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    monkeypatch.delenv("RUNWARE_API_KEY_2", raising=False)


@pytest.fixture(autouse=True)
def sem_espera_real_entre_retentativas(monkeypatch):
    """No job a retentativa espera ESPERA_S; na suíte, o teste que precisa
    medir a espera troca `_dormir` de novo no próprio corpo."""
    from dramamuse import recuperacao
    monkeypatch.setattr(recuperacao, "_dormir", lambda _segundos: None)


@pytest.fixture(autouse=True)
def sem_provedores_frios_entre_testes():
    from dramamuse import llm

    llm._PROVEDORES_FRIOS.clear()
    yield
    llm._PROVEDORES_FRIOS.clear()


@pytest.fixture
def job_isolado(tmp_path):
    dados = tmp_path / "dados"
    temporada = tmp_path / "temporada"
    binario = tmp_path / "app" / ".venv" / "bin"
    for pasta in (dados, temporada, binario):
        pasta.mkdir(parents=True)
    (temporada / "s01e20.md").write_text("Status: feito\n", encoding="utf-8")
    (temporada / "s01e21.md").write_text("Status: proximo\n", encoding="utf-8")
    log_aviso = tmp_path / "aviso.log"
    avisar = tmp_path / "avisar.sh"
    avisar.write_text(f'#!/bin/sh\nprintf "%s\\t%s\\n" "$1" "$(cat)" >> "{log_aviso}"\n',
                      encoding="utf-8")
    avisar.chmod(0o755)
    python = binario / "python"
    python.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "with open('chamadas.jsonl', 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'argv': sys.argv[1:]}) + '\\n')\n"
        "from dramamuse import utils\n"
        "def sem_rede(evento, args):\n"
        "    if evento.startswith('socket.'):\n"
        "        raise AssertionError('rede proibida no teste do wrapper')\n"
        "sys.addaudithook(sem_rede)\n"
        "utils.carregar_dotenv = lambda: None\n"
        "if sys.argv[1:3] == ['-m', 'dramamuse.auto_agendar']:\n"
        "    Path('chamada-agenda.json').write_text(json.dumps({\n"
        "        'argv': sys.argv[3:],\n"
        "        'ligado': os.environ.get('DRAMAMUSE_AUTO_AGENDAR'),\n"
        "    }))\n"
        "    if os.environ.get('AGENDA_REAL') == '1':\n"
        "        import importlib.util\n"
        "        spec = importlib.util.spec_from_file_location(\n"
        "            'fakes_agenda', os.environ['AGENDA_FAKES'])\n"
        "        fakes = importlib.util.module_from_spec(spec)\n"
        "        spec.loader.exec_module(fakes)\n"
        "        fakes.instalar()\n"
        "        from dramamuse import auto_agendar\n"
        "        sys.exit(auto_agendar.main(sys.argv[3:]))\n"
        "    sys.exit(int(os.environ.get('AGENDA_RC', '0')))\n"
        "if sys.argv[1:3] == ['-m', 'dramamuse.pendentes']:\n"
        "    Path('chamada-pendentes.json').write_text(json.dumps({'argv': sys.argv[1:]}))\n"
        "    sys.exit(int(os.environ.get('PENDENTES_RC', '0')))\n"
        "if sys.argv[1:3] == ['-m', 'dramamuse.turno']:\n"
        "    import runpy\n"
        "    sys.argv = ['dramamuse.turno'] + sys.argv[3:]\n"
        "    runpy.run_module('dramamuse.turno', run_name='__main__')\n"
        "if sys.argv[1:2] == ['-c']:\n"
        "    codigo = sys.argv[2]\n"
        "    sys.argv = ['-c'] + sys.argv[3:]\n"
        "    exec(compile(codigo, '<aviso-wrapper>', 'exec'))\n"
        "    sys.exit(int(os.environ.get('AVISO_PY_RC', '0')))\n"
        "sys.argv = ['-'] + sys.argv[2:]\n"
        "exec(compile(sys.stdin.read(), '<seletor-wrapper>', 'exec'))\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    cli = binario / "dramamuse"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "with open('chamadas.jsonl', 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'argv': argv}) + '\\n')\n"
        "marca = 'chamada-gerar.json' if '--modelar' in argv else 'chamada-cli.json'\n"
        "Path(marca).write_text(json.dumps({\n"
        "    'argv': argv, 'capa': os.environ.get('DRAMAMUSE_CAPA'),\n"
        "}))\n"
        "if '--verificar' in argv:\n"
        "    sys.exit(int(os.environ.get('VERIFICAR_RC', '0')))\n"
        "ep = argv[argv.index('--tema') + 1]\n"
        "pasta = Path('out') / ep\n"
        "pasta.mkdir(parents=True, exist_ok=True)\n"
        "(pasta / 'temporada.json').write_text(json.dumps({'id': ep}))\n"
        "(pasta / 'short.mp4').write_bytes(b'video')\n"
        "sys.exit(int(os.environ.get('GERAR_RC', '0')))\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    fakes = tmp_path / "fakes_agenda.py"
    fakes.write_text(
        "import json, os\n"
        "from pathlib import Path\n"
        "from dramamuse import publicar\n"
        "\n"
        "def instalar():\n"
        "    posts = Path(os.environ['FAKES_POSTS'])\n"
        "    falhas = Path(os.environ['FAKES_FALHAS'])\n"
        "    uploads = Path(os.environ['FAKES_UPLOADS'])\n"
        "    canais = [\n"
        "        {'id': 'yt1', 'service': 'youtube', 'name': 'YT', 'isDisconnected': False, 'isLocked': False},\n"
        "        {'id': 'ig1', 'service': 'instagram', 'name': 'IG', 'isDisconnected': False, 'isLocked': False},\n"
        "        {'id': 'tt1', 'service': 'tiktok', 'name': 'TT', 'isDisconnected': False, 'isLocked': False},\n"
        "    ]\n"
        "    def anotar(caminho, dado):\n"
        "        with caminho.open('a', encoding='utf-8') as f:\n"
        "            f.write(json.dumps(dado) + '\\n')\n"
        "    def graphql(token, query, variaveis=None):\n"
        "        if 'organizations' in query:\n"
        "            return {'account': {'organizations': [{'id': 'org1'}]}}\n"
        "        if 'channels' in query:\n"
        "            return {'channels': canais}\n"
        "        entrada = variaveis['input']\n"
        "        servico = next(iter(entrada['metadata']))\n"
        "        anotar(falhas, {'evento': 'create', 'servico': servico})\n"
        "        marca = falhas.parent / ('recusou-' + servico)\n"
        "        if os.environ.get('FAKES_RECUSAR') == servico and not marca.exists():\n"
        "            marca.write_text('1', encoding='utf-8')\n"
        "            return {'createPost': {'message': servico + ' recusou o video'}}\n"
        "        anotar(posts, {'servico': servico, 'channelId': entrada['channelId'],\n"
        "                       'dueAt': entrada.get('dueAt')})\n"
        "        return {'createPost': {'post': {'id': 'p-' + servico, 'text': '',\n"
        "                'channelId': entrada['channelId'], 'status': 'scheduled',\n"
        "                'dueAt': entrada.get('dueAt')}}}\n"
        "    def host(path, sha):\n"
        "        marca = falhas.parent / 'host-falhou'\n"
        "        if os.environ.get('FAKES_HOST') == 'falha-uma-vez' and not marca.exists():\n"
        "            marca.write_text('1', encoding='utf-8')\n"
        "            raise RuntimeError('Cloudinary indisponivel (fake)')\n"
        "        anotar(uploads, {'sha': sha})\n"
        "        return publicar.HostedMedia(sha, 'version-1', 'https://cdn.fake/x.mp4')\n"
        "    publicar._graphql = graphql\n"
        "    publicar._host_verified = host\n"
        "    from dramamuse import auto_agendar\n"
        "    auto_agendar._verificar_episodio = lambda pasta: {'ok': True, 'motivos': []}\n",
        encoding="utf-8",
    )
    texto = JOB.read_text(encoding="utf-8")
    trava = tmp_path / "job.lock"
    assert texto.count("APP=/projetos/dramaMuse-prod\n") == 1
    assert texto.count("exec 9>/tmp/dramamuse.lock\n") == 1
    # O lock de producao espera ate 15 min; no teste o mesmo comando espera 1 s.
    assert texto.count("flock -w 900 9") == 1, "o job precisa travar o lock com flock -w"

    def isolar(script: str) -> str:
        script = script.replace("APP=/projetos/dramaMuse-prod\n",
                                f'APP="{binario.parents[1]}"\n')
        script = script.replace("flock -w 900 9", "flock -w 1 9")
        return script.replace("exec 9>/tmp/dramamuse.lock\n", f'exec 9>"{trava}"\n')
    ambiente = {
        "PATH": os.defpath,
        "PYTHONPATH": str(ROOT / "src"),
        "DRAMAMUSE_DADOS": str(dados),
        "DRAMAMUSE_TEMPORADA": str(temporada),
        "DRAMAMUSE_PERFIL": "en_folclore",
        # O caminho historico do job publica direto; a espera remotion tem testes
        # proprios (test_auto_agendar) e nao deve segurar os fakes de host/Buffer.
        "DRAMAMUSE_LIBERACOES_MIN": "0",
        # o aviso externo (avisar.sh real) tem teste proprio em test_auto_agendar
        "DRAMAMUSE_AVISO": "0",
        "DRAMAMUSE_AVISAR": str(avisar),
        "AGENDA_FAKES": str(fakes),
        "FAKES_POSTS": str(dados / "posts.jsonl"),
        "FAKES_FALHAS": str(dados / "falhas.jsonl"),
        "FAKES_UPLOADS": str(dados / "uploads.jsonl"),
        "BUFFER_API_KEY": "fake",
        "BUFFER_CHANNEL_YOUTUBE": "yt1",
        "BUFFER_CHANNEL_INSTAGRAM": "ig1",
        "BUFFER_CHANNEL_TIKTOK": "tt1",
    }

    def rodar(turno="noite", script=None, **variaveis):
        codigo = isolar(texto if script is None else script)
        return subprocess.run(
            ["sh", "-c", codigo, "job", turno], cwd=tmp_path,
            env={**ambiente, **variaveis}, capture_output=True, text=True, timeout=10,
        )

    rodar.lock = trava
    return dados, temporada, rodar
