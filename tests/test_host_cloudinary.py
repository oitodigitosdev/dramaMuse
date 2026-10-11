import hashlib
import io
import json
import os
import time
import traceback
from dataclasses import asdict

import pytest
import requests

from dramamuse import custo, host_cloudinary, host_s3, publicar

BODY = b'approved mp4 offline bytes'
SHA = hashlib.sha256(BODY).hexdigest()
CLOUD = 'offline-cloud'
API_KEY = 'fictional-key'
SEGREDO = 'credencial-falsa-cloudinary-nao-usar'
VERSION = 1700000000
PUBLIC_ID = 'dramamuse/short'
SECURE_URL = f'https://res.cloudinary.com/{CLOUD}/video/upload/v{VERSION}/{PUBLIC_ID}.mp4'
BINDING = json.dumps({'cloudinary_version': 1, 'cloud': CLOUD, 'public_id': PUBLIC_ID,
                      'version': VERSION}, sort_keys=True, separators=(',', ':'))


def env(monkeypatch, **extra):
    for key, value in {'CLOUDINARY_CLOUD_NAME': CLOUD, 'CLOUDINARY_API_KEY': API_KEY,
                       'CLOUDINARY_API_SECRET': SEGREDO, **extra}.items():
        monkeypatch.setenv(key, value)
    for key in ('DRAMAMUSE_HOST', 'DRAMAMUSE_CLOUDINARY_TIMEOUT_S'):
        if key not in extra:
            monkeypatch.delenv(key, raising=False)


def limpar_s3(monkeypatch):
    for key in tuple(os.environ):
        if key.startswith('DRAMAMUSE_S3_'):
            monkeypatch.delenv(key, raising=False)


def upload_bytes(**extra):
    return {'secure_url': SECURE_URL, 'public_id': PUBLIC_ID, 'version': VERSION,
            'bytes': len(BODY), **extra}


def resposta(corpo=b'', *, status=200):
    r = requests.Response()
    r.status_code = status
    r.url = SECURE_URL
    r._content = json.dumps(corpo).encode() if isinstance(corpo, dict) else corpo
    r._content_consumed = True
    return r


def transporte(monkeypatch, *, upload=None, download=None):
    registros = []

    def post(url, **kwargs):
        registros.append(('POST', url, kwargs))
        return upload if upload is not None else resposta(upload_bytes())

    def get(url, **kwargs):
        registros.append(('GET', url, kwargs))
        return download if download is not None else resposta(BODY)

    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', get)
    return registros


def rede_proibida(monkeypatch):
    monkeypatch.setattr(requests, 'post', lambda *a, **k: pytest.fail('HTTP inesperado'))
    monkeypatch.setattr(requests, 'get', lambda *a, **k: pytest.fail('HTTP inesperado'))


def aprovado(tmp_path):
    p = tmp_path / 'short.mp4'
    p.write_bytes(BODY)
    return p


@pytest.mark.parametrize('valor', [None, 'cloudinary'])
def test_config_escolhe_cloudinary_com_prova_de_bytes(monkeypatch, tmp_path, valor):
    env(monkeypatch)
    if valor is not None:
        monkeypatch.setenv('DRAMAMUSE_HOST', valor)
    registros = transporte(monkeypatch)
    with custo.execucao(tmp_path / 'operacao'):
        hosted = publicar._host_verified(str(aprovado(tmp_path)), SHA)
        assert custo.contagens() == {'cloudinary': 2}
    assert isinstance(hosted, publicar.HostedMedia)
    assert (hosted.video_sha256, hosted.url) == (SHA, SECURE_URL)
    assert hosted.resource_version == BINDING
    assert publicar.parse_binding(asdict(hosted)) == hosted
    posto, baixado = registros
    assert posto[0] == 'POST' and posto[1] == f'https://api.cloudinary.com/v1_1/{CLOUD}/video/upload'
    assert posto[2]['allow_redirects'] is False
    dados = posto[2]['data']
    assert dados['api_key'] == API_KEY
    assert dados['signature'] == hashlib.sha1(f"timestamp={dados['timestamp']}{SEGREDO}".encode()).hexdigest()
    assert len(posto[2]['files']['file']) == len(BODY)
    assert baixado[0] == 'GET' and baixado[1] == SECURE_URL
    assert baixado[2]['stream'] is True


def test_s3_explicito_continua_selecionado(monkeypatch, tmp_path):
    env(monkeypatch)
    monkeypatch.setenv('DRAMAMUSE_HOST', 's3')
    limpar_s3(monkeypatch)
    rede_proibida(monkeypatch)
    with pytest.raises(RuntimeError, match='DRAMAMUSE_S3'):
        publicar._host_verified(str(aprovado(tmp_path)), SHA)


def test_s3_por_config_usa_o_adapter_s3_e_binding_antigo(monkeypatch, tmp_path):
    pytest.importorskip('botocore')
    from test_host_s3 import SHA as S3_SHA
    from test_host_s3 import approved as s3_approved
    from test_host_s3 import env as s3_env
    from test_host_s3 import transport as s3_transport
    s3_env(monkeypatch)
    monkeypatch.setenv('DRAMAMUSE_HOST', 's3')
    s3_transport(monkeypatch, tmp_path)
    with custo.execucao(tmp_path / 'operacao-s3'):
        hosted = publicar._host_verified(str(s3_approved(tmp_path)), S3_SHA)
        assert custo.contagens() == {'s3': 4}
    assert json.loads(hosted.resource_version)['s3_version'] == 1
    assert publicar.parse_binding(asdict(hosted)) == hosted


def test_host_desconhecido_falha_antes_de_qualquer_http(monkeypatch, tmp_path):
    env(monkeypatch)
    monkeypatch.setenv('DRAMAMUSE_HOST', 'ftp')
    rede_proibida(monkeypatch)
    with pytest.raises(RuntimeError, match='DRAMAMUSE_HOST'):
        publicar._host_verified(str(aprovado(tmp_path)), SHA)


def test_credencial_ausente_cita_apenas_nomes(monkeypatch, tmp_path):
    for key in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET', 'DRAMAMUSE_HOST'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('CLOUDINARY_API_KEY', SEGREDO)
    rede_proibida(monkeypatch)
    with pytest.raises(RuntimeError) as erro:
        publicar._host_verified(str(aprovado(tmp_path)), SHA)
    msg = str(erro.value)
    assert 'CLOUDINARY_CLOUD_NAME' in msg and 'CLOUDINARY_API_SECRET' in msg
    assert SEGREDO not in msg


def test_timeout_configuravel_e_invalido(monkeypatch, tmp_path):
    env(monkeypatch)
    config = host_cloudinary.configurar_do_ambiente()
    assert config.timeout_total_s == 600.0
    assert SEGREDO not in repr(config) and API_KEY not in repr(config)
    monkeypatch.setenv('DRAMAMUSE_CLOUDINARY_TIMEOUT_S', '12.5')
    assert host_cloudinary.configurar_do_ambiente().timeout_total_s == 12.5
    for valor in ('nan', 'inf', '0', '-1', 'abc'):
        monkeypatch.setenv('DRAMAMUSE_CLOUDINARY_TIMEOUT_S', valor)
        with pytest.raises(RuntimeError, match='DRAMAMUSE_CLOUDINARY_TIMEOUT_S'):
            host_cloudinary.configurar_do_ambiente()


def test_sha_local_divergente_e_symlink_nao_enviam(monkeypatch, tmp_path):
    env(monkeypatch)
    registros = transporte(monkeypatch)
    p = aprovado(tmp_path)
    with custo.execucao(tmp_path / 'operacao'):
        with pytest.raises(RuntimeError, match='mudaram'):
            host_cloudinary.hospedar(p, expected_sha='0' * 64)
        q = tmp_path / 'link'
        q.symlink_to(p)
        with pytest.raises(RuntimeError):
            host_cloudinary.hospedar(q, expected_sha=SHA)
    assert registros == []
    assert custo.contagens() == {}


def test_orcamento_ativo_e_obrigatorio(monkeypatch, tmp_path):
    env(monkeypatch)
    registros = transporte(monkeypatch)
    with pytest.raises(RuntimeError, match='orcamento'):
        host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
    assert registros == []


def test_orcamento_esgotado_interrompe_antes_do_download(monkeypatch, tmp_path):
    env(monkeypatch)
    registros = transporte(monkeypatch)
    with custo.execucao(tmp_path / 'operacao', limite=1):
        with pytest.raises(custo.OrcamentoEsgotado):
            host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
        assert custo.contagens() == {'cloudinary': 1}
    assert [r[0] for r in registros] == ['POST']


def test_bytes_divergentes_na_resposta_falham_sem_baixar(monkeypatch, tmp_path):
    env(monkeypatch)
    registros = transporte(monkeypatch, upload=resposta(upload_bytes(bytes=len(BODY) + 1)))
    with custo.execucao(tmp_path / 'operacao'):
        with pytest.raises(RuntimeError, match='bytes'):
            host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
    assert [r[0] for r in registros] == ['POST']


@pytest.mark.parametrize('caso', ['sem_secure_url', 'sem_public_id', 'sem_version', 'sem_bytes',
                                  'version_texto', 'bytes_texto', 'url_http', 'url_sem_versao'])
def test_resposta_sem_prova_da_versao_nao_baixa(monkeypatch, tmp_path, caso):
    env(monkeypatch)
    dados = upload_bytes()
    if caso == 'sem_secure_url':
        dados.pop('secure_url')
    elif caso == 'sem_public_id':
        dados.pop('public_id')
    elif caso == 'sem_version':
        dados.pop('version')
    elif caso == 'sem_bytes':
        dados.pop('bytes')
    elif caso == 'version_texto':
        dados['version'] = str(VERSION)
    elif caso == 'bytes_texto':
        dados['bytes'] = str(len(BODY))
    elif caso == 'url_http':
        dados['secure_url'] = SECURE_URL.replace('https://', 'http://')
    else:
        dados['secure_url'] = f'https://res.cloudinary.com/{CLOUD}/video/upload/{PUBLIC_ID}.mp4'
    registros = transporte(monkeypatch, upload=resposta(dados))
    with custo.execucao(tmp_path / 'operacao'):
        with pytest.raises(RuntimeError):
            host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
    assert [r[0] for r in registros] == ['POST']


@pytest.mark.parametrize('corpo', [b'x' * len(BODY), BODY[:5], BODY + b'extra'])
def test_download_sem_sha_aprovado_recusa(monkeypatch, tmp_path, corpo):
    env(monkeypatch)
    registros = transporte(monkeypatch, download=resposta(corpo))
    with custo.execucao(tmp_path / 'operacao'):
        with pytest.raises(RuntimeError, match='bytes'):
            host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
    assert [r[0] for r in registros] == ['POST', 'GET']


def test_deadline_total_aborta_antes_do_download(monkeypatch, tmp_path):
    env(monkeypatch, DRAMAMUSE_CLOUDINARY_TIMEOUT_S='0.05')
    registros = []

    def post(url, **kwargs):
        registros.append(('POST', url, kwargs))
        time.sleep(0.1)
        return resposta(upload_bytes())

    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: pytest.fail('download apos o prazo'))
    with custo.execucao(tmp_path / 'operacao'):
        with pytest.raises(RuntimeError, match='deadline'):
            host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
    assert [r[0] for r in registros] == ['POST']


def test_corpo_com_prazo_aborta_leitura_vencida():
    vencido = host_cloudinary._CorpoComPrazo(io.BytesIO(BODY), time.monotonic() - 1, len(BODY))
    assert len(vencido) == len(BODY)
    with pytest.raises(RuntimeError, match='deadline'):
        vencido.read(8)
    vivo = host_cloudinary._CorpoComPrazo(io.BytesIO(BODY), time.monotonic() + 5, len(BODY))
    assert vivo.read(4) == BODY[:4]
    assert vivo.read(4) == BODY[4:8]


def test_transporte_nao_expoe_segredo(monkeypatch, tmp_path):
    env(monkeypatch)

    def post(url, **kwargs):
        raise requests.ConnectionError(f'transporte indisponivel https://exemplo.invalid/?key={SEGREDO}')

    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(requests, 'get', lambda *a, **k: pytest.fail('GET apos falha de transporte'))
    with custo.execucao(tmp_path / 'operacao'):
        with pytest.raises(requests.ConnectionError) as erro:
            host_cloudinary.hospedar(aprovado(tmp_path), expected_sha=SHA)
    exibido = ''.join(traceback.format_exception(erro.type, erro.value, erro.tb))
    assert SEGREDO not in str(erro.value) and SEGREDO not in exibido
    assert '***' in str(erro.value)


def test_parse_binding_aceita_cloudinary_e_s3_antigo_e_recusa_desconhecido():
    cloudinary = {'video_sha256': SHA, 'resource_version': BINDING, 'url': SECURE_URL}
    assert publicar.parse_binding(cloudinary) == publicar.HostedMedia(SHA, BINDING, SECURE_URL)
    versao = host_s3._Version('offline-approved', 'us-east-1', f'dramamuse/{SHA}/x.mp4', 'first/+ version=')
    s3 = {'video_sha256': SHA, 'resource_version': versao.binding, 'url': versao.url}
    assert publicar.parse_binding(s3) == publicar.HostedMedia(SHA, versao.binding, versao.url)
    nao_canonico = json.dumps({'public_id': PUBLIC_ID, 'version': VERSION, 'cloud': CLOUD,
                               'cloudinary_version': 1})
    desconhecido = json.dumps({'other_version': 1}, sort_keys=True, separators=(',', ':'))
    for data in [{'video_sha256': SHA, 'resource_version': nao_canonico, 'url': SECURE_URL},
                 {'video_sha256': SHA, 'resource_version': desconhecido, 'url': SECURE_URL},
                 {'video_sha256': SHA, 'resource_version': 'immutable-17', 'url': SECURE_URL},
                 {'video_sha256': SHA, 'resource_version': BINDING, 'url': 'https://other.invalid/x.mp4'},
                 {'video_sha256': SHA, 'resource_version': BINDING},
                 {'video_sha256': SHA, 'resource_version': BINDING, 'url': SECURE_URL, 'extra': 1}]:
        with pytest.raises(RuntimeError):
            publicar.parse_binding(data)
