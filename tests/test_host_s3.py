import hashlib
import io
import json
import multiprocessing
import os
import time
from pathlib import Path

import pytest

from dramamuse import custo, host_s3, publicar

BODY = b'approved mp4 offline bytes'
SHA = hashlib.sha256(BODY).hexdigest()
VERSION = 'first/+ version='


def env(monkeypatch, **extra):
    for key, value in {'DRAMAMUSE_S3_BUCKET':'offline-approved', 'DRAMAMUSE_S3_REGION':'us-east-1',
        'DRAMAMUSE_S3_ACCESS_KEY_ID':'fictional-access-id', 'DRAMAMUSE_S3_SECRET_ACCESS_KEY':'fictional-secret',
        'DRAMAMUSE_S3_TIMEOUT_S':'2', **extra}.items():
        monkeypatch.setenv(key, value)


def response(body=b'', *, version=None, status=200, **headers):
    import requests
    r = requests.Response()
    r.status_code = status
    class Raw(io.BytesIO):
        def read(self,n=-1,decode_content=False): return super().read(n)
    r.raw = Raw(body)
    r.headers.update(headers)
    if version is not None:
        r.headers['x-amz-version-id'] = version
    return r


def transport(monkeypatch, tmp_path, *, broken=None):
    sends = tmp_path/'sends.jsonl'
    def send(self, request, **kwargs):
        rows = sends.read_text().splitlines() if sends.exists() else []
        n = len(rows)
        with sends.open('a') as f:
            f.write(json.dumps({'method':request.method,'url':request.url,
                'authorized': 'Authorization' in request.headers,
                'hash':request.headers.get('x-amz-content-sha256'),
                'redirects':kwargs.get('allow_redirects'), 'trust_env':self.trust_env,
                'body':request.body.read().decode() if hasattr(request.body,'read') else None})+'\n')
        if broken == 'stall':
            time.sleep(30)
        if n == 0:
            return response(b'<VersioningConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Status>'+ (b'Suspended' if broken=='suspended' else b'Enabled')+b'</Status></VersioningConfiguration>')
        if n == 1:
            return response(version='null' if broken=='null' else VERSION)
        return response(BODY if broken!='bytes' else b'wrong', version='other' if broken=='version' else VERSION,
            status=302 if broken=='redirect' else 200,
            **{'Content-Length':str(len(BODY)), 'Content-Type':'video/mp4'})
    monkeypatch.setattr('requests.Session.send', send)
    return sends


def approved(tmp_path):
    p=tmp_path/'short.mp4'; p.write_bytes(BODY); return p


def test_config_missing_is_local(monkeypatch):
    for k in tuple(os.environ):
        if k.startswith('DRAMAMUSE_S3_'): monkeypatch.delenv(k)
    with pytest.raises(RuntimeError, match='DRAMAMUSE_S3'):
        host_s3.configurar_do_ambiente()
    monkeypatch.setenv('DRAMAMUSE_HOST', 's3')
    with pytest.raises(RuntimeError, match='DRAMAMUSE_S3'):
        publicar._host_verified('short.mp4', '0' * 64)


@pytest.mark.parametrize('key,value', [('DRAMAMUSE_S3_BUCKET','bad.bucket'), ('DRAMAMUSE_S3_REGION','x'),
    ('DRAMAMUSE_S3_TIMEOUT_S','nan'), ('DRAMAMUSE_S3_TIMEOUT_S','0'), ('DRAMAMUSE_S3_PREFIX','../escape'),
    ('DRAMAMUSE_S3_ACCESS_KEY_ID','')])
def test_invalid_config(monkeypatch,key,value):
    env(monkeypatch, **{key:value})
    with pytest.raises(RuntimeError): host_s3.configurar_do_ambiente()


def test_real_signer_four_requests_and_durable_count(monkeypatch,tmp_path):
    pytest.importorskip('botocore')
    env(monkeypatch)
    sends=transport(monkeypatch,tmp_path)
    p=approved(tmp_path)
    with custo.execucao(tmp_path/'operation'):
        result=host_s3.hospedar(p, expected_sha=SHA, config=host_s3.configurar_do_ambiente())
        assert custo.contagens()=={'s3':4}
    rows=[json.loads(s) for s in sends.read_text().splitlines()]
    assert [r['method'] for r in rows]==['GET','PUT','GET','GET']
    assert [r['authorized'] for r in rows]==[True,True,True,False]
    assert rows[1]['body']==BODY.decode()
    assert rows[1]['hash']==SHA
    assert all(r['redirects'] is False and r['trust_env'] is False for r in rows)
    assert result.url.endswith('?versionId=first%2F%2B%20version%3D')
    assert host_s3.parse_binding(result.__dict__)==result
    assert 'fictional' not in repr(host_s3.configurar_do_ambiente())


@pytest.mark.parametrize('broken,count',[('suspended',1),('null',2),('bytes',3),('version',3),('redirect',3)])
def test_protocol_rejects_without_binding(monkeypatch,tmp_path,broken,count):
    pytest.importorskip('botocore')
    env(monkeypatch); sends=transport(monkeypatch,tmp_path,broken=broken)
    with custo.execucao(tmp_path/'operation'):
        with pytest.raises(RuntimeError): host_s3.hospedar(approved(tmp_path),expected_sha=SHA,config=host_s3.configurar_do_ambiente())
        assert custo.contagens()=={'s3':count}
    assert len(sends.read_text().splitlines())==count


def test_hash_and_symlink_before_send(monkeypatch,tmp_path):
    pytest.importorskip('botocore')
    env(monkeypatch); sends=transport(monkeypatch,tmp_path); p=approved(tmp_path)
    with custo.execucao(tmp_path/'operation'):
        with pytest.raises(RuntimeError): host_s3.hospedar(p,expected_sha='0'*64,config=host_s3.configurar_do_ambiente())
        q=tmp_path/'link'; q.symlink_to(p)
        with pytest.raises(RuntimeError): host_s3.hospedar(q,expected_sha=SHA,config=host_s3.configurar_do_ambiente())
        assert custo.contagens()=={}
    assert not sends.exists()


def test_budget_exhaustion_prevents_physical_send(monkeypatch,tmp_path):
    pytest.importorskip('botocore')
    env(monkeypatch); sends=transport(monkeypatch,tmp_path)
    with custo.execucao(tmp_path/'operation',limite=3):
        with pytest.raises(custo.OrcamentoEsgotado): host_s3.hospedar(approved(tmp_path),expected_sha=SHA,config=host_s3.configurar_do_ambiente())
        assert custo.contagens()=={'s3':3}
    assert len(sends.read_text().splitlines())==3
    with custo.execucao(tmp_path/'operation',limite=100):
        with pytest.raises(custo.OrcamentoEsgotado): host_s3.hospedar(tmp_path/'short.mp4',expected_sha=SHA,config=host_s3.configurar_do_ambiente())
        assert custo.contagens()=={'s3':3}


def test_deadline_reaps_worker(monkeypatch,tmp_path):
    pytest.importorskip('botocore')
    env(monkeypatch,DRAMAMUSE_S3_TIMEOUT_S='0.2'); transport(monkeypatch,tmp_path,broken='stall')
    prior={p.pid for p in multiprocessing.active_children()}
    started=time.monotonic()
    with custo.execucao(tmp_path/'operation'):
        with pytest.raises(RuntimeError,match='deadline'): host_s3.hospedar(approved(tmp_path),expected_sha=SHA,config=host_s3.configurar_do_ambiente())
        assert custo.contagens()=={'s3':1}
    assert time.monotonic()-started < 2
    assert {p.pid for p in multiprocessing.active_children()}==prior
    (tmp_path/'short.mp4').unlink()


def test_owner_required(monkeypatch,tmp_path):
    pytest.importorskip('botocore')
    env(monkeypatch); sends=transport(monkeypatch,tmp_path)
    with pytest.raises(RuntimeError,match='orcamento'): host_s3.hospedar(approved(tmp_path),expected_sha=SHA,config=host_s3.configurar_do_ambiente())
    assert not sends.exists()
