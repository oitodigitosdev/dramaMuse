"""Durable publication authority. Caller holds the canonical artifact slot lease."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone
from typing import Literal, cast, get_args

from . import artifacts

Resumo = Literal["preparado", "incerto", "retirado", "parcial", "rascunho", "agendado", "no_ar", "aceito"]
RESUMOS: frozenset[str] = frozenset(get_args(Resumo))

TRANSICOES: dict[tuple[str, str], str] = {
    ('preparado', 'prepare'): 'preparado',
    # Recibo aprovado novo (re-verificacao/deploy) sobre intencao congelada sem
    # envio: nada saiu, entao o destino continua preparado e a intencao anterior
    # fica no historico da operacao (Journal.rebind).
    ('preparado', 'rebind'): 'preparado',
    ('preparado', 'create'): 'tentando',
    ('confirmado', 'edit'): 'tentando',
    ('incerto', 'edit'): 'tentando',
    ('confirmado', 'delete'): 'tentando',
    ('incerto', 'delete'): 'tentando',
    ('tentando', 'refused'): 'preparado',
    ('tentando', 'delete_refused'): 'confirmado',
    ('tentando', 'delete_refused_incerto'): 'incerto',
    ('tentando', 'uncertain'): 'incerto',
    ('confirmado', 'uncertain'): 'incerto',
    ('incerto', 'uncertain'): 'incerto',
    ('tentando', 'confirmed'): 'confirmado',
    ('incerto', 'confirmed'): 'confirmado',
    ('confirmado', 'confirmed'): 'confirmado',
    ('confirmado', 'retired'): 'retirado',
    ('tentando', 'retired'): 'retirado',
    ('incerto', 'retired'): 'retirado',
    ('tentando', 'reload'): 'incerto',
}

STATES = {estado for (estado, _) in TRANSICOES} | set(TRANSICOES.values())


def now():
    return datetime.now(timezone.utc).isoformat()


def _schedule_instant(valor) -> datetime:
    """Instante ISO 8601 com fuso; sem comparar com o relogio (quem publica valida)."""
    if not isinstance(valor, str) or not valor.strip():
        raise RuntimeError('horario novo ilegivel; reprogramacao recusada')
    try:
        quando = datetime.fromisoformat(valor.replace('Z', '+00:00'))
    except ValueError:
        raise RuntimeError('horario novo ilegivel; reprogramacao recusada') from None
    if quando.tzinfo is None:
        raise RuntimeError('horario novo sem fuso; reprogramacao recusada')
    return quando


def _read(path: Path) -> dict:
    try:
        if path.is_symlink():
            raise ValueError('symlink')
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise RuntimeError(
            f'journal de publicacao ({path.name}) ilegivel; nenhuma mutacao autorizada'
        ) from None
    if not isinstance(data, dict):
        raise RuntimeError(
            f'journal de publicacao ({path.name}) invalido; nenhuma mutacao autorizada'
        )
    return data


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


def _summary(op) -> Resumo:
    states = [d['estado'] for d in op['destinos'].values()]
    tipos = {s['tipo'] for s in states}
    if any(t in {'incerto', 'tentando'} for t in tipos):
        return 'incerto'
    if tipos == {'retirado'}:
        return 'retirado'
    if tipos == {'preparado'}:
        return 'preparado'
    if tipos != {'confirmado'}:
        return 'parcial'
    editorial = {s['post'].get('estado_editorial', 'aceito') for s in states}
    return cast(Resumo, editorial.pop()) if len(editorial) == 1 else 'parcial'


def edit_tem_origem_confirmada(tentativas: list, post_id: str, wire_sha256: str) -> bool:
    """Confere cadeia continua de tentativas `edit` identicas ate um `confirmado` do mesmo post_id."""
    if not isinstance(tentativas, list) or not tentativas:
        return False
    for tent in reversed(tentativas):
        if not isinstance(tent, dict) or tent.get('acao') != 'edit':
            return False
        if tent.get('post_id') != post_id or tent.get('wire_sha256') != wire_sha256:
            return False
        anterior = tent.get('anterior')
        if not isinstance(anterior, dict):
            return False
        if anterior.get('tipo') == 'confirmado':
            post = anterior.get('post')
            return isinstance(post, dict) and post.get('id') == post_id
        if anterior.get('tipo') != 'incerto' or anterior.get('post_id') != post_id:
            return False
    return False


@dataclass(frozen=True)
class HistoricalObservation:
    post_id: str
    service: str
    channel: str
    organization: str
    profile: str
    text: str
    media_url: str
    wire: dict


class Journal:
    def __init__(self, pasta):
        self.path = Path(pasta) / 'publicacao.json'
        self.marker = Path(pasta) / 'publicacao-tentativa.json'
        self.data = _read(self.path) if self.path.is_symlink() or self.path.exists() else None
        if self.data and 'schema_version' in self.data:
            _validate(self.data)
        if self.data is not None and 'schema' in self.data and 'schema_version' not in self.data:
            raise RuntimeError('journal de esquema desconhecido')
        self.legacy = self.data is not None and 'schema_version' not in self.data
        if self.marker.is_symlink() or self.marker.exists():
            marker = _read(self.marker)
            if self.data and not self.legacy and not self.data.get('migracao_marker'):
                raise RuntimeError('journal concorrente legado exige reconciliacao')
            self.legacy_marker = marker
        else:
            self.legacy_marker = None
        if self.data and not self.legacy:
            changed = False
            for service, dest in self.operation['destinos'].items():
                if dest['estado']['tipo'] == 'tentando':
                    self._transitar(
                        service,
                        'reload',
                        {
                            'tipo': 'incerto',
                            'motivo': 'processo interrompido durante mutacao',
                            'post_id': dest['estado'].get('post_id'),
                        },
                        salvar=False,
                    )
                    changed = True
            if changed:
                self.save()

    @property
    def operation(self):
        return self.data['operacoes'][0]

    def observation(self, service):
        """Historical evidence permits exact-ID observation, never a new mutation."""
        try:
            if not self.data or self.legacy or self.legacy_marker is not None:
                raise ValueError()
            op = self.operation
            intent = op['intencao']
            if intent.get('legacy'):
                raise ValueError()
            for key in ('organization', 'perfil', 'bundle_id', 'receipt_sha256', 'short_sha256'):
                if not isinstance(intent[key], str) or not intent[key]:
                    raise ValueError()
            for key in ('receipt_sha256', 'short_sha256'):
                if len(intent[key]) != 64 or any(c not in '0123456789abcdef' for c in intent[key]):
                    raise ValueError()
            dest = op['destinos'][service]
            state = dest['estado']
            if state['tipo'] not in {'incerto', 'confirmado'}:
                raise ValueError()
            post_id = (state.get('post') or {}).get('id') or state.get('post_id')
            if not isinstance(post_id, str) or not post_id:
                raise ValueError()
            hosted = op['hosted']
            if (not isinstance(hosted['resource_version'], str) or not hosted['resource_version'] or
                    not isinstance(hosted['url'], str) or not hosted['url'].startswith('https://')):
                raise ValueError()
            wire = dest['wire']
            attempt = dest['tentativas'][-1]
            if attempt['wire_sha256'] != artifacts.digest(wire):
                raise ValueError()
            if attempt['acao'] == 'create':
                expected = json.loads(json.dumps(intent['templates'][service]))
                expected['assets'][0]['video']['url'] = hosted['url']
                if wire != expected:
                    raise ValueError()
            elif attempt['acao'] == 'edit':
                schedule = dest['agendamento']
                expected = {'id': post_id, 'mode': 'customScheduled', 'dueAt': schedule['dueAt'],
                            'saveToDraft': False, 'schedulingType': 'automatic'}
                if (wire != expected or attempt['post_id'] != post_id or schedule['post_id'] != post_id or
                        schedule['wire_sha256'] != artifacts.digest(wire) or
                        not edit_tem_origem_confirmada(dest['tentativas'], post_id, schedule['wire_sha256'])):
                    raise ValueError()
            else:
                raise ValueError()
            return HistoricalObservation(post_id, service, dest['canal'], intent['organization'],
                intent['perfil'], intent['templates'][service]['text'], hosted['url'], wire)
        except (KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError('incerto: journal sem vinculacao historica causal completa') from None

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

    def _transitar(self, service: str, evento: str, novo_estado_dict: dict,
                   *, preparar=None, salvar: bool = True) -> None:
        if not self.data or self.legacy:
            raise RuntimeError(
                'journal sem operacao v2 para transitar; ver journal_publicacao.TRANSICOES'
            )
        destinos = self.operation['destinos']
        if service not in destinos:
            raise RuntimeError(
                f'destino {service} ausente do journal; ver journal_publicacao.TRANSICOES'
            )
        dest = destinos[service]
        atual = dest['estado']['tipo']
        alvo = novo_estado_dict.get('tipo')
        esperado = TRANSICOES.get((atual, evento))
        if esperado is None or esperado != alvo:
            raise RuntimeError(
                f'transicao proibida {atual} --{evento}--> {alvo} em {service}; '
                'ver journal_publicacao.TRANSICOES'
            )
        if preparar is not None:
            preparar(dest)
        dest['estado'] = novo_estado_dict
        if salvar:
            self.save()

    def prepare(self, intention):
        if self.legacy or self.legacy_marker is not None:
            raise RuntimeError(
                'journal legado exige migracao antes de prepare; ver journal_publicacao.TRANSICOES'
            )
        if self.data is not None:
            for service in list(self.operation['destinos']):
                self._transitar(service, 'prepare', {'tipo': 'preparado'}, salvar=False)
        self.data = {'schema_version': 2, 'revisao': 0, 'short_sha256': intention['short_sha256'],
                     'bundle_id': intention['bundle_id'], 'posts': {},
                     'operacoes': [{'id': uuid.uuid4().hex, 'intencao': intention,
                         'intencao_sha256': artifacts.digest(intention),
                         'destinos': {s: {'canal': channel, 'estado': {'tipo': 'preparado'}, 'tentativas': []}
                                      for s, channel in intention['destinations'].items()}}]}
        self.save()

    def rebind(self, intention, motivo: str) -> None:
        """Troca o recibo de um journal `preparado` (nada enviado) sem perder o historico.

        So destino `preparado` re-vincula (`('preparado', 'rebind')` em
        TRANSICOES); a intencao anterior fica em `intencoes_anteriores` com o
        motivo. A midia (`short_sha256`), o perfil, a organizacao, os destinos
        e os canais da intencao congelada nao mudam: recibo novo com outro
        video ou destino e outra publicacao.
        """
        if not self.data or self.legacy or self.legacy_marker is not None:
            raise RuntimeError(
                'journal legado/sem operacao exige migracao antes de rebind; '
                'ver journal_publicacao.TRANSICOES'
            )
        op = self.operation
        anterior = op['intencao']
        if anterior.get('legacy') or anterior['short_sha256'] != intention['short_sha256']:
            raise RuntimeError('re-vinculo exige o mesmo short.mp4 da intencao congelada')
        if not anterior.get('perfil') or anterior.get('perfil') != intention.get('perfil'):
            raise RuntimeError('re-vinculo exige o mesmo perfil da intencao congelada')
        if not anterior.get('organization') or anterior.get('organization') != intention.get('organization'):
            raise RuntimeError('re-vinculo exige a mesma organizacao da intencao congelada')
        if set(op['destinos']) != set(intention['destinations']):
            raise RuntimeError('re-vinculo exige os mesmos destinos da intencao congelada')
        for service, dest in op['destinos'].items():
            if dest['canal'] != intention['destinations'][service]:
                raise RuntimeError('re-vinculo exige os mesmos canais da intencao congelada')
        for service in list(op['destinos']):
            self._transitar(service, 'rebind', {'tipo': 'preparado'}, salvar=False)
        op.setdefault('intencoes_anteriores', []).append({
            'intencao': anterior, 'intencao_sha256': op['intencao_sha256'],
            'substituida_em': now(), 'motivo': motivo,
            'receipt_sha256_novo': intention.get('receipt_sha256'),
        })
        op['intencao'] = intention
        op['intencao_sha256'] = artifacts.digest(intention)
        self.data['short_sha256'] = intention['short_sha256']
        self.data['bundle_id'] = intention['bundle_id']
        self.save()

    def reprogramar_pendentes(self, intention, motivo: str) -> None:
        """Reprograma so os destinos pendentes de uma operacao parcial vencida.

        Exige ao menos um destino `confirmado` (que fica intocado, inclusive no
        wire/ID) e os demais estritamente `preparado`, sem tentativa, wire ou
        transicao: nada foi tentado naquelas redes. A intencao anterior vai para
        `intencoes_anteriores`; midia, recibo, perfis, organizacao, destinos e
        canais congelados nao mudam. Nao transita estado de destino nenhum.
        """
        if not self.data or self.legacy or self.legacy_marker is not None:
            raise RuntimeError(
                'journal legado/sem operacao exige migracao antes de reprogramar; '
                'ver journal_publicacao.TRANSICOES'
            )
        op = self.operation
        anterior = op['intencao']
        if anterior.get('legacy') or anterior.get('draft') or intention.get('draft'):
            raise RuntimeError('reprogramacao de pendentes exige operacao nao draft')
        for chave in ('short_sha256', 'bundle_id', 'receipt_sha256', 'perfil', 'organization'):
            if not anterior.get(chave) or anterior.get(chave) != intention.get(chave):
                raise RuntimeError(
                    f'reprogramacao exige o mesmo {chave} da intencao congelada'
                )
        inventario_anterior = anterior.get('inventory_sha256')
        if (isinstance(inventario_anterior, str) and inventario_anterior and
                inventario_anterior != intention.get('inventory_sha256')):
            raise RuntimeError('reprogramacao exige o mesmo inventario da intencao congelada')
        if set(op['destinos']) != set(intention['destinations']):
            raise RuntimeError('reprogramacao exige os mesmos destinos da intencao congelada')
        confirmados = []
        for service, dest in op['destinos'].items():
            if dest['canal'] != intention['destinations'][service]:
                raise RuntimeError('reprogramacao exige os mesmos canais da intencao congelada')
            tipo = dest['estado']['tipo']
            if tipo == 'confirmado':
                confirmados.append(service)
                continue
            if (tipo != 'preparado' or dest.get('tentativas') or 'wire' in dest or
                    'wire_sha256' in dest or 'agendamento' in dest):
                raise RuntimeError(
                    f'destino {service} nao esta estritamente preparado sem tentativa; '
                    'reprogramacao recusada'
                )
        if not confirmados:
            raise RuntimeError('reprogramacao de pendentes exige ao menos uma rede confirmada')
        if len(confirmados) == len(op['destinos']):
            raise RuntimeError('reprogramacao de pendentes exige rede ainda pendente')
        novo = json.loads(json.dumps(intention))
        if _schedule_instant(novo.get('schedule')) == _schedule_instant(anterior.get('schedule')):
            raise RuntimeError('reprogramacao exige horario novo')
        for service in confirmados:
            # A rede confirmada mantem o wire congelado: o template dela nao muda.
            novo['templates'][service] = json.loads(json.dumps(anterior['templates'][service]))
        for service, dest in op['destinos'].items():
            if service in confirmados:
                continue
            # Rede pendente: o conteudo aprovado fica igual; so o dueAt muda.
            template = json.loads(json.dumps(anterior['templates'][service]))
            template['dueAt'] = novo['schedule']
            novo['templates'][service] = template
        op.setdefault('intencoes_anteriores', []).append({
            'intencao': anterior, 'intencao_sha256': op['intencao_sha256'],
            'substituida_em': now(), 'motivo': motivo,
            'receipt_sha256_novo': novo.get('receipt_sha256'),
        })
        op['intencao'] = novo
        op['intencao_sha256'] = artifacts.digest(novo)
        self.data['short_sha256'] = novo['short_sha256']
        self.data['bundle_id'] = novo['bundle_id']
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
        attempt = {'id': uuid.uuid4().hex, 'iniciada_em': now(), 'acao': action,
                   'wire_sha256': artifacts.digest(wire), 'post_id': post_id}

        def _aplicar(dest):
            attempt['anterior'] = dest['estado']
            dest.update(wire=wire, wire_sha256=attempt['wire_sha256'])
            dest['tentativas'].append(attempt)

        self._transitar(
            service, action,
            {'tipo': 'tentando', 'tentativa_id': attempt['id'], 'post_id': post_id},
            preparar=_aplicar,
        )

    def refused(self, service, reason):
        """O Buffer recusou a criacao: nenhum post existe; volta a preparado."""
        destinos = self.operation['destinos'] if self.data and not self.legacy else {}
        tentativas = (destinos.get(service) or {}).get('tentativas') or []
        # Recusa de edit/delete nao prova ausencia de post; evento fora da tabela de proposito.
        ultima_acao = tentativas[-1].get('acao') if tentativas else None
        evento = 'refused' if not tentativas or ultima_acao == 'create' else f'refused_{ultima_acao}'

        def _aplicar(dest):
            if dest['tentativas']:
                dest['tentativas'][-1]['recusa'] = reason

        self._transitar(service, evento, {'tipo': 'preparado'}, preparar=_aplicar)

    def delete_refused(self, service, reason):
        """O Buffer recusou o deletePost sem apagar; restaura estado anterior."""
        destinos = self.operation['destinos'] if self.data and not self.legacy else {}
        dest = destinos.get(service) or {}
        tentativas = dest.get('tentativas') or []
        ultima = tentativas[-1] if tentativas else None
        anterior = (
            ultima.get('anterior')
            if isinstance(ultima, dict) and isinstance(ultima.get('anterior'), dict)
            else dest.get('estado', {'tipo': None})
        )
        if not isinstance(ultima, dict) or ultima.get('acao') != 'delete':
            evento = 'delete_refused_nao_delete'
        elif anterior.get('tipo') == 'incerto':
            evento = 'delete_refused_incerto'
        else:
            evento = 'delete_refused'

        def _aplicar(d):
            if d['tentativas']:
                d['tentativas'][-1]['recusa'] = reason

        self._transitar(service, evento, anterior, preparar=_aplicar)

    def uncertain(self, service, reason, post_id=None):
        conhecido = post_id
        if self.data and not self.legacy and service in self.operation['destinos']:
            estado = self.operation['destinos'][service]['estado']
            conhecido = post_id or (estado.get('post') or {}).get('id') or estado.get('post_id')
        self._transitar(
            service, 'uncertain',
            {'tipo': 'incerto', 'motivo': reason, 'post_id': conhecido},
        )

    def confirmed(self, service, post):
        self._transitar(service, 'confirmed', {'tipo': 'confirmado', 'post': post})

    def retired(self, service, post_id, reason):
        """O post saiu do Buffer (deletePost confirmado); o destino nao conta mais."""
        self._transitar(
            service, 'retired',
            {'tipo': 'retirado', 'post_id': post_id, 'retirado_em': now(), 'motivo': reason},
        )

    def pending(self):
        if self.legacy or self.legacy_marker is not None:
            return True
        if not self.data:
            return False
        tipos = {d['estado']['tipo'] for d in self.operation['destinos'].values()}
        return tipos not in ({'confirmado'}, {'retirado'})


def exigir_sem_publicacao_pendente(pasta: str) -> None:
    if Journal(pasta).pending():
        raise RuntimeError("publicacao incerto ou pendente exige reconciliacao antes de alterar episodio")
