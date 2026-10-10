"""Selecione e confira uma versao S3 dos bytes aprovados, sem ativar recursos."""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import logging
import math
import multiprocessing
import os
import re
import signal
import stat
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import requests

from . import custo

# This adapter intentionally supports commercial general-purpose buckets only.
_REGIONS = frozenset('us-east-1 us-east-2 us-west-1 us-west-2 af-south-1 ap-east-1 ap-east-2 ap-south-1 ap-south-2 ap-southeast-1 ap-southeast-2 ap-southeast-3 ap-southeast-4 ap-southeast-5 ap-southeast-6 ap-southeast-7 ap-northeast-1 ap-northeast-2 ap-northeast-3 ca-central-1 ca-west-1 eu-central-1 eu-central-2 eu-west-1 eu-west-2 eu-west-3 eu-north-1 eu-south-1 eu-south-2 il-central-1 me-south-1 me-central-1 mx-central-1 sa-east-1'.split())
_MAX_BYTES = 5 * 1024**3


def _location(bucket, region, key=None, version=None):
    if (not isinstance(bucket, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,61}[a-z0-9]', bucket)
            or bucket.startswith(('xn--', 'sthree-', 'amzn-s3-demo-'))
            or bucket.endswith(('--x-s3', '--ol-s3', '-s3alias', '.mrap', '--table-s3'))
            or region not in _REGIONS):
        raise ValueError('unsupported S3 location')
    if key is not None and (not isinstance(key,str) or not key or len(key.encode())>1024
            or any(part in {'', '.', '..'} for part in key.split('/'))
            or any(ord(c)<32 for c in key)):
        raise ValueError('invalid S3 key')
    if version is not None and (not isinstance(version,str) or not version or version=='null'
            or len(version)>1024 or any(ord(c)<32 for c in version)):
        raise ValueError('invalid S3 version')


@dataclass(frozen=True)
class ConfigS3:
    bucket: str
    region: str
    prefix: str
    timeout_total_s: float
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    session_token: str | None = field(default=None, repr=False)

    def __post_init__(self):
        _location(self.bucket,self.region,self.prefix)
        if (not math.isfinite(self.timeout_total_s) or self.timeout_total_s<=0
                or not self.access_key or not self.secret_key
                or any(c.isspace() for c in self.access_key+self.secret_key)
                or self.session_token is not None and (not self.session_token or any(c.isspace() for c in self.session_token))):
            raise ValueError('invalid S3 configuration')


def configurar_do_ambiente() -> ConfigS3:
    try:
        from botocore.auth import SigV4Auth  # pure signing, never credential discovery
        return ConfigS3(os.environ['DRAMAMUSE_S3_BUCKET'],os.environ['DRAMAMUSE_S3_REGION'],
            os.getenv('DRAMAMUSE_S3_PREFIX','dramamuse'),float(os.getenv('DRAMAMUSE_S3_TIMEOUT_S','120')),
            os.environ['DRAMAMUSE_S3_ACCESS_KEY_ID'],os.environ['DRAMAMUSE_S3_SECRET_ACCESS_KEY'],
            os.getenv('DRAMAMUSE_S3_SESSION_TOKEN'))
    except (ImportError,KeyError,ValueError,TypeError):
        raise RuntimeError('DRAMAMUSE_S3 exige extra s3, bucket, regiao e credenciais explicitas validas') from None


@dataclass(frozen=True)
class _Version:
    bucket: str
    region: str
    key: str
    version_id: str

    def __post_init__(self):
        _location(self.bucket,self.region,self.key,self.version_id)

    @property
    def url(self):
        return f'https://{self.bucket}.s3.{self.region}.amazonaws.com/{quote(self.key,safe="/")}?versionId={quote(self.version_id,safe="")}'

    @property
    def binding(self):
        return json.dumps({'s3_version':1,'bucket':self.bucket,'region':self.region,
            'key':self.key,'version_id':self.version_id},sort_keys=True,separators=(',',':'))


def _parse_version(binding):
    obj=json.loads(binding)
    if set(obj)!={'s3_version','bucket','region','key','version_id'} or type(obj['s3_version']) is not int or obj['s3_version']!=1:
        raise ValueError('invalid resource binding')
    version=_Version(obj['bucket'],obj['region'],obj['key'],obj['version_id'])
    if binding!=version.binding:
        raise ValueError('noncanonical resource binding')
    return version


@dataclass(frozen=True)
class HostedMedia:
    video_sha256: str
    resource_version: str
    url: str

    def __post_init__(self):
        try:
            if not isinstance(self.video_sha256,str) or not re.fullmatch('[0-9a-f]{64}',self.video_sha256):
                raise ValueError()
            if _parse_version(self.resource_version).url != self.url:
                raise ValueError()
        except (ValueError,TypeError,KeyError):
            raise ValueError('invalid immutable S3 binding') from None


def parse_binding(data) -> HostedMedia:
    try:
        if not isinstance(data,dict) or set(data)!={'video_sha256','resource_version','url'}:
            raise ValueError()
        return HostedMedia(**data)
    except (ValueError,TypeError,KeyError):
        raise RuntimeError('binding S3 persistido invalido; nenhuma mutacao autorizada') from None


def _sign(method,url,headers,body,config):
    from botocore.auth import S3SigV4Auth
    from botocore.awsrequest import AWSRequest
    from botocore.credentials import Credentials
    request=AWSRequest(method=method,url=url,data=body,headers=headers)
    # The official S3 signer hashes the same descriptor and restores its position.
    S3SigV4Auth(Credentials(config.access_key,config.secret_key,config.session_token),'s3',config.region).add_auth(request)
    return dict(request.headers.items())


def _send(session,pipe,config,method,url,*,headers=None,body=None,signed=True):
    headers={'Accept-Encoding':'identity',**(headers or {})}
    if signed:
        headers.setdefault('x-amz-content-sha256',hashlib.sha256(b'').hexdigest())
        headers=_sign(method,url,headers,body,config)
    request=requests.Request(method,url,headers=headers,data=body).prepare()
    pipe.send(('reserve','s3'))
    if pipe.recv()!=('grant',):
        raise RuntimeError('no grant')
    return session.send(request,stream=True,allow_redirects=False,
        timeout=(min(10,config.timeout_total_s),min(10,config.timeout_total_s)))


def _small_xml(response):
    if response.status_code!=200 or response.headers.get('Content-Encoding','identity')!='identity':
        raise ValueError('bucket response')
    data=response.raw.read(16385,decode_content=False)
    if len(data)>16384 or b'<!' in data:
        raise ValueError('bucket XML')
    root=ET.fromstring(data)
    if root.tag!='{http://s3.amazonaws.com/doc/2006-03-01/}VersioningConfiguration':
        raise ValueError('bucket XML')
    statuses=root.findall('{http://s3.amazonaws.com/doc/2006-03-01/}Status')
    if len(statuses)!=1 or statuses[0].text!='Enabled':
        raise ValueError('versioning not enabled')


def _read_version(response,version,sha,length):
    if (response.status_code!=200 or response.headers.get('x-amz-version-id')!=version.version_id
            or response.headers.get('Content-Encoding','identity')!='identity'
            or response.headers.get('Content-Type','').split(';')[0].strip().lower()!='video/mp4'
            or response.headers.get('Content-Length')!=str(length)):
        raise ValueError('version response')
    digest=hashlib.sha256(); consumed=0
    while True:
        chunk=response.raw.read(min(65536,length-consumed+1),decode_content=False)
        if not chunk: break
        consumed+=len(chunk)
        if consumed>length: raise ValueError('excess bytes')
        digest.update(chunk)
    if consumed!=length or digest.hexdigest()!=sha:
        raise ValueError('version bytes')


def _protocol(path,expected_sha,config,pipe):
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(descriptor,'rb') as source:
        st=os.fstat(source.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=_MAX_BYTES:
            raise ValueError('source file')
        sha=hashlib.sha256()
        while chunk:=source.read(65536): sha.update(chunk)
        if sha.hexdigest()!=expected_sha or source.tell()!=st.st_size:
            raise ValueError('approved bytes changed')
        source.seek(0)
        key=f'{config.prefix}/{expected_sha}/{uuid.uuid4().hex}.mp4'
        endpoint=f'https://{config.bucket}.s3.{config.region}.amazonaws.com'
        with requests.Session() as session:
            session.trust_env=False
            session.mount('https://',requests.adapters.HTTPAdapter(max_retries=0))
            with _send(session,pipe,config,'GET',endpoint+'/?versioning') as r:
                _small_xml(r)
            with _send(session,pipe,config,'PUT',endpoint+'/'+quote(key,safe='/'),body=source,
                    headers={'Content-Type':'video/mp4','Content-Length':str(st.st_size),'x-amz-content-sha256':expected_sha}) as r:
                if r.status_code!=200: raise ValueError('upload response')
                version=_Version(config.bucket,config.region,key,r.headers.get('x-amz-version-id'))
            if source.tell()!=st.st_size or (os.fstat(source.fileno()).st_size, os.fstat(source.fileno()).st_mtime_ns)!=(st.st_size,st.st_mtime_ns):
                raise ValueError('source changed during upload')
            with _send(session,pipe,config,'GET',version.url) as r:
                _read_version(r,version,expected_sha,st.st_size)
            with _send(session,pipe,config,'GET',version.url,signed=False) as r:
                _read_version(r,version,expected_sha,st.st_size)
            return HostedMedia(expected_sha,version.binding,version.url)


def _worker(pipe,parent_pipe,path,expected_sha,config,parent_pid):
    parent_pipe.close()
    # Linux target. Parent death kills local sockets even after a SIGKILL.
    if ctypes.CDLL(None,use_errno=True).prctl(1,signal.SIGKILL,0,0,0)!=0 or os.getppid()!=parent_pid:
        os._exit(1)
    logging.disable(logging.CRITICAL)
    devnull=os.open(os.devnull,os.O_WRONLY)
    os.dup2(devnull,1); os.dup2(devnull,2); os.close(devnull)
    try:
        result=_protocol(path,expected_sha,config,pipe)
        pipe.send(('done',result.__dict__))
    except BaseException:
        with contextlib.suppress(BrokenPipeError,EOFError,OSError): pipe.send(('failed',))
    finally:
        pipe.close()


def hospedar(bundle_path: Path, *, expected_sha: str, config: ConfigS3) -> HostedMedia:
    if not custo.ativo():
        raise RuntimeError('hosting exige owner de orcamento ativo')
    if not isinstance(expected_sha,str) or not re.fullmatch('[0-9a-f]{64}',expected_sha):
        raise RuntimeError('SHA aprovado invalido')
    if os.name!='posix' or not hasattr(os,'O_NOFOLLOW'):
        raise RuntimeError('hosting exige runtime Linux supervisionado')
    context=multiprocessing.get_context('fork')
    parent,child=context.Pipe()
    worker=context.Process(target=_worker,args=(child,parent,str(bundle_path),expected_sha,config,os.getpid()))
    deadline=time.monotonic()+config.timeout_total_s
    try:
        worker.start(); child.close()
        count=0
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0 or not parent.poll(remaining):
                raise RuntimeError('deadline S3 excedido; worker encerrado')
            message=parent.recv()
            if message==('reserve','s3') and count<4:
                custo.reservar('s3'); count+=1
                parent.send(('grant',))
            elif len(message)==2 and message[0]=='done' and count==4:
                return parse_binding(message[1])
            else:
                raise RuntimeError('S3 recusou prova da versao e dos bytes aprovados')
    except (EOFError,BrokenPipeError,OSError):
        raise RuntimeError('S3 encerrou transporte sem prova dos bytes') from None
    finally:
        parent.close(); child.close()
        if worker.pid is not None:
            if worker.is_alive(): worker.terminate()
            worker.join(timeout=0.25)
            if worker.is_alive(): worker.kill(); worker.join()
            worker.close()
