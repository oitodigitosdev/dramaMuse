"""Sobe os bytes aprovados ao Cloudinary e prova a versao imutavel por versao.

Sem custo reservado e sem owner de orcamento ativo, nada sai do processo. O
upload e assinado, exige bytes e versao na resposta e baixa a `secure_url`
de volta para conferir o SHA-256 aprovado antes de devolver o binding.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests

from . import custo
from .utils import executar_http, iterar_http, verificar_http


@dataclass(frozen=True)
class ConfigCloudinary:
    cloud: str
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    timeout_total_s: float

    def __post_init__(self):
        if (not isinstance(self.cloud, str) or not self.cloud or len(self.cloud) > 63
                or any(c.isspace() or c == '/' for c in self.cloud)
                or not isinstance(self.api_key, str) or not self.api_key
                or any(c.isspace() for c in self.api_key)
                or not isinstance(self.api_secret, str) or not self.api_secret
                or any(c.isspace() for c in self.api_secret)
                or not math.isfinite(self.timeout_total_s) or self.timeout_total_s <= 0):
            raise ValueError('invalid Cloudinary configuration')


def configurar_do_ambiente() -> ConfigCloudinary:
    faltando = [nome for nome in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET')
                if not os.environ.get(nome)]
    if faltando:
        raise RuntimeError('credenciais do Cloudinary ausentes: ' + ', '.join(faltando))
    try:
        return ConfigCloudinary(os.environ['CLOUDINARY_CLOUD_NAME'], os.environ['CLOUDINARY_API_KEY'],
            os.environ['CLOUDINARY_API_SECRET'], float(os.getenv('DRAMAMUSE_CLOUDINARY_TIMEOUT_S', '600')))
    except (ValueError, TypeError):
        raise RuntimeError('credenciais do Cloudinary ou DRAMAMUSE_CLOUDINARY_TIMEOUT_S invalidos') from None


def _canonical(cloud, public_id, version):
    return json.dumps({'cloudinary_version': 1, 'cloud': cloud, 'public_id': public_id,
                       'version': version}, sort_keys=True, separators=(',', ':'))


def _parse_version(binding):
    obj = json.loads(binding)
    if (not isinstance(obj, dict) or set(obj) != {'cloudinary_version', 'cloud', 'public_id', 'version'}
            or type(obj['cloudinary_version']) is not int or obj['cloudinary_version'] != 1):
        raise ValueError('invalid resource binding')
    cloud, public_id, version = obj['cloud'], obj['public_id'], obj['version']
    if (not isinstance(cloud, str) or not cloud or len(cloud) > 63
            or any(c.isspace() or c == '/' for c in cloud)
            or not isinstance(public_id, str) or not public_id or any(ord(c) < 32 for c in public_id)
            or type(version) is not int or version <= 0):
        raise ValueError('invalid resource binding')
    if binding != _canonical(cloud, public_id, version):
        raise ValueError('noncanonical resource binding')
    return cloud, public_id, version


@dataclass(frozen=True)
class HostedMedia:
    video_sha256: str
    resource_version: str
    url: str

    def __post_init__(self):
        try:
            if not isinstance(self.video_sha256, str) or not re.fullmatch('[0-9a-f]{64}', self.video_sha256):
                raise ValueError()
            _, _, version = _parse_version(self.resource_version)
            if (not isinstance(self.url, str) or not self.url.startswith('https://')
                    or f'/v{version}/' not in self.url):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise ValueError('invalid immutable Cloudinary binding') from None


def parse_binding(data) -> HostedMedia:
    try:
        if not isinstance(data, dict) or set(data) != {'video_sha256', 'resource_version', 'url'}:
            raise ValueError()
        return HostedMedia(**data)
    except (ValueError, TypeError, KeyError):
        raise RuntimeError('binding Cloudinary persistido invalido; nenhuma mutacao autorizada') from None


class _CorpoComPrazo:
    """Corpo do upload que interrompe a leitura se o prazo total expirar."""

    def __init__(self, fonte, deadline, tamanho):
        self._fonte, self._deadline, self._tamanho = fonte, deadline, tamanho

    def read(self, n=-1):
        if time.monotonic() > self._deadline:
            raise RuntimeError('deadline Cloudinary excedido; upload interrompido')
        return self._fonte.read(n)

    def __len__(self):
        return self._tamanho


def _restante(deadline):
    restante = deadline - time.monotonic()
    if restante <= 0:
        raise RuntimeError('deadline Cloudinary excedido antes da prova dos bytes')
    return restante


def _campos(resposta, tamanho):
    try:
        corpo = resposta.json()
    except ValueError:
        raise RuntimeError('resposta do Cloudinary sem JSON valido') from None
    if not isinstance(corpo, dict):
        raise RuntimeError('resposta do Cloudinary sem JSON valido')
    secure_url, public_id, version = corpo.get('secure_url'), corpo.get('public_id'), corpo.get('version')
    if not isinstance(secure_url, str) or not secure_url.startswith('https://'):
        raise RuntimeError('resposta do Cloudinary sem secure_url https')
    if not isinstance(public_id, str) or not public_id:
        raise RuntimeError('resposta do Cloudinary sem public_id')
    if type(version) is not int or version <= 0:
        raise RuntimeError('resposta do Cloudinary sem version valida')
    if f'/v{version}/' not in secure_url:
        raise RuntimeError('resposta do Cloudinary sem URL imutavel por versao')
    if type(corpo.get('bytes')) is not int or corpo['bytes'] != tamanho:
        raise RuntimeError('Cloudinary confirmou bytes diferentes do arquivo aprovado')
    return secure_url, public_id, version


def _conferir_bytes(resposta, expected_sha, tamanho, deadline):
    digest = hashlib.sha256()
    consumidos = 0
    for bloco in iterar_http(resposta):
        if time.monotonic() > deadline:
            raise RuntimeError('deadline Cloudinary excedido durante a conferencia dos bytes')
        consumidos += len(bloco)
        if consumidos > tamanho:
            raise RuntimeError('Cloudinary devolveu bytes a mais que o arquivo aprovado')
        digest.update(bloco)
    if consumidos != tamanho or digest.hexdigest() != expected_sha:
        raise RuntimeError('Cloudinary devolveu bytes diferentes do arquivo aprovado')


def hospedar(bundle_path: Path, *, expected_sha: str, config: ConfigCloudinary | None = None) -> HostedMedia:
    if config is None:
        config = configurar_do_ambiente()
    if not custo.ativo():
        raise RuntimeError('hosting exige owner de orcamento ativo')
    if not isinstance(expected_sha, str) or not re.fullmatch('[0-9a-f]{64}', expected_sha):
        raise RuntimeError('SHA aprovado invalido')
    if os.name != 'posix' or not hasattr(os, 'O_NOFOLLOW'):
        raise RuntimeError('hosting exige runtime Linux supervisionado')
    deadline = time.monotonic() + config.timeout_total_s
    try:
        descriptor = os.open(os.fspath(bundle_path), os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        raise RuntimeError('arquivo aprovado ilegivel ou com link proibido') from None
    with os.fdopen(descriptor, 'rb') as fonte:
        st = os.fstat(fonte.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0:
            raise RuntimeError('arquivo aprovado invalido')
        sha = hashlib.sha256()
        while bloco := fonte.read(65536):
            sha.update(bloco)
        if sha.hexdigest() != expected_sha:
            raise RuntimeError('bytes aprovados mudaram antes do upload')
        fonte.seek(0)
        timestamp = int(time.time())
        assinatura = hashlib.sha1(f'timestamp={timestamp}{config.api_secret}'.encode()).hexdigest()
        resposta = executar_http(requests.post,
            f'https://api.cloudinary.com/v1_1/{config.cloud}/video/upload',
            files={'file': _CorpoComPrazo(fonte, deadline, st.st_size)},
            data={'api_key': config.api_key, 'timestamp': timestamp, 'signature': assinatura},
            timeout=_restante(deadline), _servico='cloudinary')
        verificar_http(resposta)
        secure_url, public_id, version = _campos(resposta, st.st_size)
        conferida = executar_http(requests.get, secure_url, stream=True,
            timeout=_restante(deadline), _servico='cloudinary')
        verificar_http(conferida)
        _conferir_bytes(conferida, expected_sha, st.st_size, deadline)
    return HostedMedia(expected_sha, _canonical(config.cloud, public_id, version), secure_url)
