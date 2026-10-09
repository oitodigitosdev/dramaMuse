"""Durable publication authority. Caller holds the canonical artifact slot lease."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from datetime import datetime, timezone

from . import artifacts

STATES = {'preparado', 'tentando', 'confirmado', 'incerto'}


def now():
    return datetime.now(timezone.utc).isoformat()


def _read(path):
    try:
        if path.is_symlink():
            raise ValueError('symlink')
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise RuntimeError('journal de publicacao ilegivel; nenhuma mutacao autorizada') from None


def _validate(data):
    try:
        if data['schema_version'] != 2 or type(data['revisao']) is not int:
            raise ValueError()
        operations = data['operacoes']
        if not isinstance(operations, list) or len(operations) != 1:
            raise ValueError()
        op = operations[0]
        if artifacts.digest(op['intencao']) != op['intencao_sha256'] or not op['destinos']:
            raise ValueError()
        if set(op['destinos']) != set(op['intencao']['destinations']):
            raise ValueError()
        intention = op['intencao']
        if not intention.get('legacy'):
            if (type(intention['draft']) is not bool or
                    (intention['draft'] and intention['schedule'] is not None) or
                    set(intention['templates']) != set(intention['destinations']) or
                    any(not isinstance(v, str) or not v for v in intention['destinations'].values())):
                raise ValueError()
        for service, dest in op['destinos'].items():
            state = dest['estado']
            if state['tipo'] not in STATES or dest['canal'] != op['intencao']['destinations'][service]:
                raise ValueError()
            if not isinstance(dest['tentativas'], list):
                raise ValueError()
            if state['tipo'] == 'confirmado' and not state.get('post', {}).get('id'):
                raise ValueError()
            if 'wire' in dest and artifacts.digest(dest['wire']) != dest['wire_sha256']:
                raise ValueError()
        if op.get('hosted') and (op['hosted']['video_sha256'] != op['intencao']['short_sha256'] or artifacts.digest(op['hosted']) != op.get('hosted_sha256')):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise RuntimeError('journal de publicacao invalido; nenhuma mutacao autorizada') from None


def _summary(op):
    states = [d['estado'] for d in op['destinos'].values()]
    if any(s['tipo'] in {'incerto', 'tentando'} for s in states):
        return 'incerto'
    if any(s['tipo'] != 'confirmado' for s in states):
        return 'parcial' if any(s['tipo'] == 'confirmado' for s in states) else 'preparado'
    editorial = {s['post'].get('estado_editorial', 'aceito') for s in states}
    return next(iter(editorial)) if len(editorial) == 1 else 'parcial'


class Journal:
    def __init__(self, pasta):
        self.path = Path(pasta) / 'publicacao.json'
        self.marker = Path(pasta) / 'publicacao-tentativa.json'
        self.data = _read(self.path) if self.path.exists() or self.path.is_symlink() else None
        if self.data is not None and not isinstance(self.data, dict):
            raise RuntimeError('journal de publicacao invalido')
        if self.data and 'schema_version' in self.data:
            _validate(self.data)
        if self.data is not None and 'schema' in self.data and 'schema_version' not in self.data:
            raise RuntimeError('journal de esquema desconhecido')
        self.legacy = self.data is not None and 'schema_version' not in self.data
        if self.marker.exists():
            marker = _read(self.marker)
            if self.data and not self.legacy and not self.data.get('migracao_marker'):
                raise RuntimeError('journal concorrente legado exige reconciliacao')
            self.legacy_marker = marker
        else:
            self.legacy_marker = None
        if self.data and not self.legacy:
            changed = False
            for dest in self.operation['destinos'].values():
                if dest['estado']['tipo'] == 'tentando':
                    dest['estado'] = {'tipo': 'incerto', 'motivo': 'processo interrompido durante mutacao',
                                      'post_id': dest['estado'].get('post_id')}
                    changed = True
            if changed:
                self.save()

    @property
    def operation(self):
        return self.data['operacoes'][0]

    def migrate(self, requested, short_sha):
        if not self.legacy and self.legacy_marker is None:
            return
        legacy = self.data or {}
        posts = legacy.get('posts', {})
        if not isinstance(posts, dict) or any(not isinstance(post, dict) for post in posts.values()):
            raise RuntimeError('journal legado invalido; IDs nao podem ser inferidos')
        services = set(requested) | set((legacy.get('posts') or {}).keys())
        marker = self.legacy_marker or {}
        services |= set((marker.get('destinations') or {}).keys())
        intent = {'legacy': True, 'short_sha256': legacy.get('short_sha256', marker.get('short_sha256')),
                  'current_short_sha256': short_sha,
                  'destinations': {s: (legacy.get('posts') or {}).get(s, {}).get('canal') for s in sorted(services)}}
        backup = self.path.with_name('publicacao.legacy-' + artifacts.digest(legacy) + '.json')
        if not backup.exists():
            artifacts.atomic_json(backup, legacy)
        self.data = {'schema_version': 2, 'revisao': 0, 'short_sha256': intent['short_sha256'],
                     'legacy': legacy, 'posts': legacy.get('posts', {}), 'migracao_marker': marker,
                     'operacoes': [{'id': uuid.uuid4().hex, 'intencao': intent,
                                   'intencao_sha256': artifacts.digest(intent),
                                   'destinos': {s: {'canal': intent['destinations'][s], 'tentativas': [],
                                      'estado': {'tipo': 'incerto', 'motivo': 'legacy sem prova causal',
                                                 'post_id': (legacy.get('posts') or {}).get(s, {}).get('id')}}
                                                for s in services}}]}
        self.legacy = False
        self.save()
        if self.marker.exists():
            self.marker.unlink()
        raise RuntimeError('publicacao legada incerto: IDs e SHA preservados; reconciliacao causal necessaria')

    def prepare(self, intention):
        self.data = {'schema_version': 2, 'revisao': 0, 'short_sha256': intention['short_sha256'],
                     'bundle_id': intention['bundle_id'], 'posts': {},
                     'operacoes': [{'id': uuid.uuid4().hex, 'intencao': intention,
                         'intencao_sha256': artifacts.digest(intention),
                         'destinos': {s: {'canal': channel, 'estado': {'tipo': 'preparado'}, 'tentativas': []}
                                      for s, channel in intention['destinations'].items()}}]}
        self.save()

    def save(self):
        op = self.operation
        summary = _summary(op)
        op['estado'] = {'tipo': summary}
        self.data['resumo'] = summary
        self.data['revisao'] += 1
        posts = dict(self.data.get('posts', {}))
        for service, dest in op['destinos'].items():
            if dest['estado']['tipo'] == 'confirmado':
                posts[service] = dest['estado']['post']
        self.data['posts'] = posts
        _validate(self.data)
        artifacts.atomic_json(self.path, self.data)

    def attempting(self, service, wire, action='create', post_id=None):
        dest = self.operation['destinos'][service]
        attempt = {'id': uuid.uuid4().hex, 'iniciada_em': now(), 'acao': action,
                   'wire_sha256': artifacts.digest(wire), 'post_id': post_id}
        dest.update(wire=wire, wire_sha256=attempt['wire_sha256'])
        attempt['anterior'] = dest['estado']
        dest['tentativas'].append(attempt)
        dest['estado'] = {'tipo': 'tentando', 'tentativa_id': attempt['id'], 'post_id': post_id}
        self.save()

    def uncertain(self, service, reason, post_id=None):
        dest = self.operation['destinos'][service]
        dest['estado'] = {'tipo': 'incerto', 'motivo': reason,
                          'post_id': post_id or (dest['estado'].get('post') or {}).get('id') or dest['estado'].get('post_id')}
        self.save()

    def confirmed(self, service, post):
        self.operation['destinos'][service]['estado'] = {'tipo': 'confirmado', 'post': post}
        self.save()

    def pending(self):
        return self.legacy or self.legacy_marker is not None or bool(self.data and any(
            d['estado']['tipo'] != 'confirmado' for d in self.operation['destinos'].values()))
