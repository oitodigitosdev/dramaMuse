"""Auto agendar: o episodio gerado e verificado entra no proximo horario livre.

O job so pede uma coisa a este modulo depois do `--verificar` aprovar: o proximo
horario sem episodio agendado/publicado, dentre os slots do canal (08:30 e 21:00
BRT por padrao), e o `publicar.publicar_episodio(pasta, agendar=<ISO>)` — o mesmo
caminho da CLI, com o journal (`publicacao.json`), o Buffer e o Cloudinary de
sempre.

Regras que este modulo garante:

- **um episodio por horario**: os horarios ocupados saem dos journals em
  `DRAMAMUSE_DADOS/out/*/publicacao.json` (`intencao.schedule`, `dueAt` dos posts e
  `agendamento` de rascunho); so conta o horario que ainda der a margem do Buffer
  (30 min) a partir de agora;
- **um episodio distinto por dia civil de Sao Paulo**: nos turnos automaticos e na
  liberacao manual, a decisao e tomada dentro da trava da agenda com releitura dos
  journals. Se o dia civil de hoje ja tem episodio de outro id, devolve
  `motivo="dia_ocupado"` sem upload/Buffer, sem empurrar para amanha, sem contar
  liberacao e sem apagar a espera; retomada do mesmo id (journal `preparado`) e
  horarios congelados continuam valendo. `proximo_slot_livre`/`proximo_horario`
  seguem genericos para outros usos;
- **nada de episodio congelado ou republicado**: E11-E16 e o E20 (todos no ar) e
  pasta com `publicacao-tentativa.json` ou journal fora de "preparado" (historico)
  recusam, antes de qualquer chamada; journal "preparado" (nada saiu) retoma a
  intencao congelada e agenda no horario dela ou no proximo slot livre;
- **nada sem verificacao**: o `--verificar` roda antes de gastar Buffer; reprovou,
  avisa e nao publica (o recibo atual ainda e conferido por `artifacts.verified`);
- **avulso**: a pasta avulsa se identifica pelo `roteiro.json` (`avulso: true`,
  `id`); pasta antiga com `temporada.json` segue pelo id `s01eNN`; a faixa
  congelada E11-E16/E20 vale para as duas formas;
- **journal ilegivel bloqueia**: sem saber os horarios ocupados, nao agendo (recusa;
  erro de acesso e horario explicito invalido — sem fuso, numero legado, vazio —
  tambem bloqueiam, citando o registro);
- **link simbolico**: a leitura (`horarios_ocupados`) aceita link que resolve — um
  `publicacao.json` ou uma pasta de episodio com link valido conta a reserva
  normalmente; link quebrado, do journal ou da propria pasta, recusa citando a
  pasta, e nome solto que nao e pasta segue ignorado. Ja a escrita de historico
  (`publicacao.json`/`publicacao-tentativa.json`) por link e recusada: gravar
  atraves do link escreveria fora da pasta do episodio;
- **dry-run offline**: so le journals e imprime `AGENDARIA <id> <ISO>`, sem LLM,
  sem upload, sem Buffer; congelado/E20 tambem recusa no dry-run, e dia civil de
  Sao Paulo ja ocupado por outro id imprime `NAO_AGENDADO <id> dia_ocupado`,
  como o `agendar`;
- **agenda desligada por padrao**: so `DRAMAMUSE_AUTO_AGENDAR=1` (ou
  true/sim/yes/on) agenda; ausente, vazia ou qualquer outro valor so gera e
  verifica. `DRAMAMUSE_AUTO_AGENDAR_SLOTS=HH:MM,...` troca a lista de horarios
  (padrao `08:30,21:00`);
- **espera pelo dono**: episodio aprovado no `--verificar` pode ficar segurado
  antes de qualquer Cloudinary/Buffer. O render ffmpeg (slideshow) e qualquer
  renderer desconhecido sempre esperam. As cinco composições esperam enquanto o
  Marcos nao liberou `DRAMAMUSE_LIBERACOES_MIN` episodios daquele renderer
  seguidos (padrao 3; 0 desliga so esta regra). Cada renderer tem contador
  proprio em `<out>/liberacoes.json`: `seguidas` no topo e o do `remotion_m4` e
  `por_renderer["remotion_t2"].seguidas` o do T2; liberacoes de um nao contam
  para o outro. A espera grava `espera_marcos.json` na pasta do episodio e avisa
  uma vez; `--liberar` e `--recusar` na CLI atualizam `liberacoes.json` e os
  marcadores.

O upload ao Cloudinary exige dono de orcamento ativo, como na CLI: a chamada ao
Buffer roda dentro de `custo.execucao(pasta)`.

Codigo de saida do `main`: 0 agendado/desligado, 1 falha, `CODIGO_ESPERA` (3)
quando o episodio ficou em espera pelo Marcos. O wrapper do job trata 3 como
sucesso do turno: espera nao e erro.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import stat
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Callable

from . import aviso, congelados, custo, publicar

VARIAVEL = "DRAMAMUSE_AUTO_AGENDAR"
VARIAVEL_SLOTS = "DRAMAMUSE_AUTO_AGENDAR_SLOTS"
VARIAVEL_MIN = "DRAMAMUSE_LIBERACOES_MIN"
SLOTS_PADRAO = "08:30,21:00"
MIN_PADRAO = 3
_FORMATO_SLOT = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_NUMERO = re.compile(r"e(\d+)\s*$", re.IGNORECASE)
LIGADOS = ("1", "true", "sim", "yes", "on")
MARCA_HISTORICO = ("publicacao.json", "publicacao-tentativa.json")
RENDERER_REMOTION = "remotion_m4"
RENDERER_REMOTION_T2 = "remotion_t2"
RENDERERS_REMOTION = (RENDERER_REMOTION, RENDERER_REMOTION_T2,
                      "remotion_t3", "remotion_t4", "remotion_t5")
ARQUIVO_ESPERA = "espera_marcos.json"
ARQUIVO_RECUSA = "recusado_marcos.json"
ARQUIVO_LIBERACOES = "liberacoes.json"
CODIGO_ESPERA = 3  # o wrapper do job converte em sucesso do turno
MOTIVO_DIA_OCUPADO = "dia_ocupado"


def pasta_out(explicito: str | None = None) -> str:
    """`DRAMAMUSE_DADOS/out`, ou `out/` quando a pasta de dados nao esta setada."""
    if explicito:
        return explicito
    dados = os.environ.get("DRAMAMUSE_DADOS", "").strip()
    return os.path.join(dados, "out") if dados else "out"


def _numero_de(episodio_id: str) -> int | None:
    """Numero do episodio de um id `s01eNN`/`eNN`; None para id avulso."""
    m = _NUMERO.search(str(episodio_id or ""))
    return int(m.group(1)) if m else None


class RecusaAgenda(RuntimeError):
    """Nao da para agendar: congelado, com historico, journal ilegivel, sem id."""


# --- configuracao -------------------------------------------------------------

def ligado() -> bool:
    """So `DRAMAMUSE_AUTO_AGENDAR=1` (true/sim/yes/on) liga; ausente ou outro valor desliga."""
    return os.environ.get(VARIAVEL, "").strip().lower() in LIGADOS


def minimo_liberacoes() -> int:
    """Liberacoes remotion seguidas que o Marcos exige (`DRAMAMUSE_LIBERACOES_MIN`).

    Ausente ou invalida usa o padrao 3; 0 desliga a regra dos renderers remotion
    (`remotion_m4` e `remotion_t2`, contadores separados). O fallback ffmpeg e
    renderers desconhecidos continuam sempre esperando.
    """
    bruto = (os.environ.get(VARIAVEL_MIN) or "").strip()
    if not bruto:
        return MIN_PADRAO
    try:
        valor = int(bruto)
    except ValueError:
        return MIN_PADRAO
    return valor if valor >= 0 else MIN_PADRAO


def renderer_de(pasta: str | os.PathLike[str]) -> str:
    """`manifesto.json["renderer"]`; ausente conta como o fallback ffmpeg."""
    dado = _ler_json(os.path.join(str(pasta), "manifesto.json"))
    return str(dado.get("renderer") or "ffmpeg")


def _caminho_liberacoes(out: str) -> Path:
    return Path(out) / ARQUIVO_LIBERACOES


def ler_liberacoes(out: str | None = None) -> dict:
    """Contadores de `<out>/liberacoes.json`, tolerante a arquivo ausente ou corrompido.

    `seguidas` no topo e o contador do `remotion_m4` (formato que ja existe em
    producao); `por_renderer` guarda os contadores dos demais renderers remotion
    (T2 a T5). `por_renderer` ausente ou malformado vira `{}`.
    """
    dado = _ler_json(str(_caminho_liberacoes(out or pasta_out())))
    try:
        seguidas = int(dado.get("seguidas") or 0)
    except (TypeError, ValueError):
        seguidas = 0
    historico = dado.get("historico")
    por_renderer: dict[str, dict] = {}
    bruto = dado.get("por_renderer")
    if isinstance(bruto, dict):
        for nome, valor in bruto.items():
            if not isinstance(valor, dict):
                continue
            try:
                contador = int(valor.get("seguidas") or 0)
            except (TypeError, ValueError):
                contador = 0
            por_renderer[str(nome)] = {"seguidas": max(contador, 0)}
    return {"seguidas": max(seguidas, 0),
            "historico": historico if isinstance(historico, list) else [],
            "por_renderer": por_renderer}


def _seguidas_de(dados: dict, renderer: str) -> int:
    """Contador de liberacoes do `renderer` dentro do estado de `ler_liberacoes`."""
    if renderer == RENDERER_REMOTION:
        return dados["seguidas"]
    return dados["por_renderer"].get(renderer, {}).get("seguidas", 0)


def _definir_seguidas(dados: dict, renderer: str, valor: int) -> None:
    """Grava o contador do `renderer`; `remotion_m4` fica no topo, os outros em `por_renderer`."""
    if renderer == RENDERER_REMOTION:
        dados["seguidas"] = max(valor, 0)
        return
    dados["por_renderer"].setdefault(renderer, {"seguidas": 0})["seguidas"] = max(valor, 0)


def _gravar_liberacoes(out: str, dados: dict) -> None:
    from . import artifacts
    _caminho_liberacoes(out).parent.mkdir(parents=True, exist_ok=True)
    artifacts.atomic_json(_caminho_liberacoes(out), dados)


def _remover(caminho: Path) -> None:
    try:
        caminho.unlink()
    except FileNotFoundError:
        pass


def _estado_espera(pasta: str, out: str) -> tuple[str, int, int] | None:
    """Espera por fallback, liberações pendentes ou revisão visual."""
    minimo = minimo_liberacoes()
    dados = ler_liberacoes(out)
    renderer = renderer_de(pasta)
    if renderer not in RENDERERS_REMOTION:
        return "fallback_ffmpeg", dados["seguidas"], minimo
    seguidas = _seguidas_de(dados, renderer)
    if minimo > 0 and seguidas < minimo:
        return "liberacoes_pendentes", seguidas, minimo
    if renderer in ("remotion_t2", "remotion_t5"):
        manifesto = _ler_json(os.path.join(pasta, "manifesto.json"))
        metricas = manifesto.get("metricas") or {}
        if metricas.get("estilo_aprovado") is False:
            return "revisao_visual", seguidas, minimo
    return None


def _registrar_espera(pasta: str, ident: str, motivo: str, seguidas: int,
                      minimo: int, agora: datetime | None) -> bool:
    """Grava `espera_marcos.json` e avisa; devolve True quando entregou o aviso."""
    from . import artifacts
    caminho = Path(pasta) / ARQUIVO_ESPERA
    existente = _ler_json(str(caminho)) if caminho.exists() else None
    if existente is not None and existente.get("avisado") is True:
        return False
    raiz = Path(pasta).resolve()
    entregue = bool(aviso.enviar(
        f"dramamuse espera Marcos: {ident} segurou o agendamento ({motivo}); "
        f"short {raiz / 'short.mp4'}; prova {raiz / 'prova.jpg'}"))
    quando = (agora or datetime.now(publicar.FUSO_PADRAO)).astimezone(publicar.FUSO_PADRAO)
    desde = (str(existente["desde"])
             if existente and isinstance(existente.get("desde"), str) and existente["desde"]
             else quando.isoformat())
    artifacts.atomic_json(caminho, {
        "motivo": motivo,
        "desde": desde,
        "liberacoes_seguidas": seguidas,
        "minimo": minimo,
        "avisado": entregue,
    })
    return entregue


def _verificar_episodio(pasta: str) -> dict:
    """Roda o mesmo `--verificar` da CLI, no processo, antes de agendar."""
    from . import verificar
    return verificar.verificar(pasta)


def _recibo_aprovado_vigente(pasta: str, verificacao: object) -> bool:
    """True quando o retorno de `verificar()` ja comprova o recibo aprovado atual."""
    from . import artifacts
    if not isinstance(verificacao, dict):
        return False
    attempt = verificacao.get("attempt")
    bundle = verificacao.get("bundle")
    bundle_id = verificacao.get("bundle_id")
    if (verificacao.get("ok") is not True
            or verificacao.get("state") != "approved"
            or verificacao.get("schema") != 2
            or verificacao.get("policy") != artifacts.POLICY
            or not isinstance(attempt, str) or not attempt
            or not isinstance(bundle, str) or not bundle or Path(bundle).name != bundle
            or not isinstance(bundle_id, str) or not bundle_id
            or not isinstance(verificacao.get("inventory"), dict)
            or not isinstance(verificacao.get("contract"), dict)
            or not isinstance(verificacao.get("verifier_policy"), dict)):
        return False
    raiz = Path(pasta)
    ativo = _ler_json(str(raiz / ".verificacao-attempt.json"))
    if ativo.get("attempt") != attempt:
        return False
    caminho_bundle = raiz.parent / ".bundles" / bundle
    return not caminho_bundle.is_symlink() and caminho_bundle.is_dir()


def _recusar_por_verificacao(ident: str, motivo: str) -> None:
    """Loga, avisa no canal externo e recusa; nunca deixa o Buffer ser tocado."""
    print(f"VERIFICAR_REPROVOU {ident}: {motivo}", file=sys.stderr, flush=True)
    aviso.enviar(f"dramamuse auto agendar: {ident} reprovado no --verificar: "
                 f"{motivo}; nada agendado")
    raise RecusaAgenda(f"{ident}: --verificar reprovou ({motivo}); nada agendado")


def slots() -> list[time]:
    """Horarios locais do canal (`DRAMAMUSE_AUTO_AGENDAR_SLOTS`, padrao 08:30,21:00)."""
    bruto = os.environ.get(VARIAVEL_SLOTS, "").strip() or SLOTS_PADRAO
    horarios: list[time] = []
    for item in bruto.split(","):
        achado = _FORMATO_SLOT.fullmatch(item.strip())
        if achado is None:
            raise RecusaAgenda(
                f"{VARIAVEL_SLOTS}={bruto!r} invalido: use HH:MM separado por "
                f"virgula (padrao {SLOTS_PADRAO})")
        horario = time(int(achado.group(1)), int(achado.group(2)))
        if horario not in horarios:
            horarios.append(horario)
    return sorted(horarios)


# --- o que ja esta na agenda (so leitura) -------------------------------------

def _ler_json(caminho: str) -> dict:
    try:
        with open(caminho, encoding="utf-8") as f:
            dado = json.load(f)
    except (OSError, ValueError):
        return {}
    return dado if isinstance(dado, dict) else {}


def _existe_sem_seguir(caminho: str) -> bool:
    """True se o nome existe, mesmo symlink quebrado; erro de inspecao tambem conta.

    `os.path.exists` segue o link: um `publicacao.json` quebrado sumiria da
    checagem de historico e liberaria a recusa/agendamento.
    """
    try:
        os.lstat(caminho)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _link_simbolico(caminho: str) -> bool:
    """True se o nome e symlink, quebrado ou nao (usa `lstat`, nunca segue)."""
    try:
        return stat.S_ISLNK(os.lstat(caminho).st_mode)
    except OSError:
        return False


def _identidade(pasta: str) -> tuple[str | None, bool]:
    """(id, avulso): `temporada.json` para a temporada; `roteiro.json` avulso senao."""
    ident = _ler_json(os.path.join(pasta, "temporada.json")).get("id")
    if ident:
        return str(ident), False
    roteiro = _ler_json(os.path.join(pasta, "roteiro.json"))
    if roteiro.get("avulso") is True and roteiro.get("id"):
        return str(roteiro["id"]), True
    return None, False


def _id_da_pasta(pasta: str) -> str | None:
    return _identidade(pasta)[0]


def _agendas_do_journal(dado: dict) -> list[object]:
    """Todos os horarios que o journal afirma (intencao, edicao e posts).

    Destino `retirado` saiu do Buffer: nem o horario dele nem o post antigo
    ocupam a agenda. Ausencia (`None`) e rascunho ou retirada sem horario e fica
    de fora; valor explicito volta como veio (numero legado, string vazia, texto
    sem fuso) para `horarios_ocupados` recusar — nunca para supor livre.
    """
    achados: list[object] = []
    retirados: set[str] = set()
    operacoes = dado.get("operacoes")
    if isinstance(operacoes, list):
        for op in operacoes:
            if not isinstance(op, dict):
                continue
            intencao = op.get("intencao")
            destinos = op.get("destinos")
            if not isinstance(destinos, dict):
                if isinstance(intencao, dict):
                    achados.append(intencao.get("schedule"))
                continue
            ativos = []
            for service, destino in destinos.items():
                if not isinstance(destino, dict):
                    continue
                estado = destino.get("estado")
                if isinstance(estado, dict) and estado.get("tipo") == "retirado":
                    retirados.add(service)
                    continue
                ativos.append(service)
                agendamento = destino.get("agendamento")
                if isinstance(agendamento, dict):
                    achados.append(agendamento.get("dueAt"))
                post = estado.get("post") if isinstance(estado, dict) else None
                if isinstance(post, dict):
                    achados.append(post.get("dueAt"))
            if isinstance(intencao, dict) and (ativos or not destinos):
                achados.append(intencao.get("schedule"))
    posts = dado.get("posts")
    if isinstance(posts, dict):
        for service, post in posts.items():
            if service in retirados:
                continue
            if isinstance(post, dict):
                achados.append(post.get("dueAt"))
    return [valor for valor in achados if valor is not None]


def _horario_de(valor: str) -> datetime | None:
    """Horario local (Sao Paulo) de um ISO 8601 com fuso; None se nao der."""
    try:
        quando = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    if quando.tzinfo is None:
        return None
    return quando.astimezone(publicar.FUSO_PADRAO)


def horarios_ocupados(out: str | None = None,
                      ignorar: str | None = None) -> dict[datetime, list[str]]:
    """{horario: [ids]} dos episodios com journal de publicacao em `out/`.

    `ignorar` e a pasta do episodio que esta sendo agendado: a intencao dela nao
    ocupa horario contra ela mesma. Journal ilegivel e recusa: sem os horarios
    ocupados o modulo nao consegue prometer "um episodio por horario". Pasta `out`
    inexistente e primeiro uso (agenda vazia); erro de acesso (`OSError` que nao
    seja ausencia) e recusa. Horario explicito invalido — numero legado, string
    vazia/so espacos, texto sem fuso — tambem recusa, citando a pasta do journal:
    nao da para supor que o horario esta livre.

    Leitura e link simbolico: journal ou pasta de episodio com link valido conta
    a reserva normalmente; link quebrado — do journal ou da propria pasta — recusa
    citando a pasta; nome solto que nao e pasta continua livre. So a escrita de
    historico recusa link (`_conferir_sem_historico`), para nao gravar fora da
    pasta do episodio.
    """
    out = out or pasta_out()
    alvo = os.path.abspath(ignorar) if ignorar else None
    ocupados: dict[datetime, list[str]] = {}
    try:
        nomes = sorted(os.listdir(out))
    except FileNotFoundError:
        return ocupados  # primeiro uso: a pasta de dados ainda nao existe
    except OSError as exc:
        raise RecusaAgenda(f"agenda ilegivel em {out}: erro de acesso "
                           f"({type(exc).__name__}); nada agendado") from exc
    for nome in nomes:
        pasta = os.path.join(out, nome)
        if alvo is not None and os.path.abspath(pasta) == alvo:
            continue
        caminho = os.path.join(pasta, "publicacao.json")
        try:
            modo = os.stat(caminho).st_mode
        except (FileNotFoundError, NotADirectoryError):
            if _link_simbolico(caminho):
                raise RecusaAgenda(
                    f"journal de publicacao ilegivel em {pasta}: link simbolico "
                    "quebrado; nada agendado") from None
            if _link_simbolico(pasta) and not os.path.isdir(pasta):
                raise RecusaAgenda(
                    f"pasta de episodio ilegivel em {pasta}: link simbolico "
                    "quebrado; nada agendado") from None
            continue  # sem journal, ou um nome solto que nem e pasta
        except OSError as exc:
            raise RecusaAgenda(f"journal de publicacao ilegivel em {pasta}: "
                               f"erro de acesso ({type(exc).__name__})") from exc
        if not stat.S_ISREG(modo):
            raise RecusaAgenda(f"journal de publicacao invalido em {pasta}: arquivo irregular")
        try:
            with open(caminho, encoding="utf-8") as f:
                dado = json.load(f)
        except (OSError, ValueError) as exc:
            raise RecusaAgenda(f"journal de publicacao ilegivel em {pasta}: "
                               f"{type(exc).__name__}") from exc
        if not isinstance(dado, dict):
            raise RecusaAgenda(f"journal de publicacao invalido em {pasta}")
        ident = _id_da_pasta(pasta) or nome
        for valor in _agendas_do_journal(dado):
            if not isinstance(valor, str) or not valor.strip():
                raise RecusaAgenda(
                    f"reserva em {pasta} declara horario explicito invalido "
                    f"({valor!r}: esperado ISO 8601 com fuso); confira o "
                    "publicacao.json desse episodio")
            horario = _horario_de(valor)
            if horario is None:
                raise RecusaAgenda(
                    f"reserva em {pasta} tem horario sem fuso ou invalido "
                    f"({valor!r}); confira o publicacao.json desse episodio")
            marcados = ocupados.setdefault(horario, [])
            if ident not in marcados:
                marcados.append(ident)
    return ocupados


# --- escolha do horario -------------------------------------------------------

def proximo_slot_livre(*, out: str | None = None, agora: datetime | None = None,
                       ocupados: dict[datetime, list[str]] | None = None) -> datetime:
    """Primeiro horario livre, em ordem, a partir de agora + margem do Buffer."""
    agora = (agora or datetime.now(publicar.FUSO_PADRAO)).astimezone(publicar.FUSO_PADRAO)
    horarios = slots()
    ocupados = horarios_ocupados(out) if ocupados is None else ocupados
    dia = agora.date()
    while True:
        for horario in horarios:
            alvo = datetime.combine(dia, horario, tzinfo=publicar.FUSO_PADRAO)
            if alvo - agora >= publicar.MARGEM_PADRAO and alvo not in ocupados:
                return alvo
        dia += timedelta(days=1)


def proximo_horario(*, out: str | None = None, agora: datetime | None = None,
                    ocupados: dict[datetime, list[str]] | None = None) -> str:
    """O `agendar=<ISO>` do proximo horario livre."""
    return proximo_slot_livre(out=out, agora=agora, ocupados=ocupados).isoformat()


def _schedule_congelado(pasta: str) -> str | None:
    """Horario da intencao ja gravada no journal do episodio, se houver."""
    dado = _ler_json(os.path.join(pasta, "publicacao.json"))
    for op in dado.get("operacoes") or []:
        intencao = op.get("intencao") if isinstance(op, dict) else None
        if isinstance(intencao, dict) and isinstance(intencao.get("schedule"), str):
            return intencao["schedule"]
    return None


def _ocupantes_do_dia(ocupados: dict[datetime, list[str]], ident: str,
                      agora: datetime) -> list[str]:
    """Ids distintos do episodio que ja ocupam o dia civil de `agora` em Sao Paulo."""
    dia = agora.astimezone(publicar.FUSO_PADRAO).date()
    achados: list[str] = []
    for horario, ids in ocupados.items():
        if horario.astimezone(publicar.FUSO_PADRAO).date() != dia:
            continue
        for outro in ids:
            if outro != ident and outro not in achados:
                achados.append(outro)
    return sorted(achados)


def _dia_tem_outro(quando: datetime, ocupados: dict[datetime, list[str]],
                   ident: str) -> bool:
    """True se o dia civil de `quando` ja tem episodio de outro id."""
    dia = quando.astimezone(publicar.FUSO_PADRAO).date()
    return any(
        horario.astimezone(publicar.FUSO_PADRAO).date() == dia
        and any(outro != ident for outro in ids)
        for horario, ids in ocupados.items())


def _ocupados_um_por_dia(ocupados: dict[datetime, list[str]],
                         ident: str) -> dict[datetime, list[str]]:
    """`ocupados` com todos os slots de dias ja ocupados por outro id marcados.

    Usado so na escolha de agendamento; `proximo_slot_livre` continua generico.
    """
    if not ocupados:
        return {}
    bloqueados = dict(ocupados)
    horarios = slots()
    dias = {
        horario.astimezone(publicar.FUSO_PADRAO).date()
        for horario, ids in ocupados.items()
        if any(outro != ident for outro in ids)
    }
    for dia in dias:
        for horario in horarios:
            alvo = datetime.combine(dia, horario, tzinfo=publicar.FUSO_PADRAO)
            bloqueados.setdefault(alvo, [])
    return bloqueados


def _quando_agendar(pasta: str, *, out: str, agora: datetime | None,
                    ocupados: dict[datetime, list[str]] | None = None) -> str:
    """Horario congelado ainda valido e livre, senao o proximo slot livre."""
    agora = (agora or datetime.now(publicar.FUSO_PADRAO)).astimezone(publicar.FUSO_PADRAO)
    if ocupados is None:
        ocupados = horarios_ocupados(out, ignorar=pasta)
    ident = _id_da_pasta(pasta) or ""
    if publicar.estado_publicacao(pasta) == "preparado":
        congelado = _schedule_congelado(pasta)
        quando = _horario_de(congelado) if congelado else None
        if (congelado and quando is not None and quando - agora >= publicar.MARGEM_PADRAO
                and quando not in ocupados
                and not _dia_tem_outro(quando, ocupados, ident)):
            return congelado
    return proximo_horario(out=out, agora=agora,
                           ocupados=_ocupados_um_por_dia(ocupados, ident))


@contextlib.contextmanager
def _trava_agenda(out: str):
    """Serializa a escolha do horario e a publicacao entre agendadores."""
    pasta = Path(out)
    pasta.mkdir(parents=True, exist_ok=True)
    with open(pasta / ".agenda.lock", "a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(trava, fcntl.LOCK_UN)


# --- agendamento --------------------------------------------------------------

def _conferir_congelado(ident: str) -> int:
    numero = _numero_de(ident)
    if numero is None:
        raise RecusaAgenda(f"{ident}: id sem numero de episodio; nao agendo")
    # E20 ja esta no ar desde 30/10; o resto da faixa E11-E16 vem de `congelados`.
    if congelados.eh_congelado(numero) or numero == 20:
        raise RecusaAgenda(f"{ident}: E11-E16 e E20 estao no ar (congelados); "
                           "nao agendo de novo")
    return numero


def _conferir_sem_historico(pasta: str, ident: str, *, recusando: bool = False) -> None:
    """Recusa quando ha historico de publicacao na pasta do episodio.

    Marca em link simbolico — quebrado ou nao — recusa antes de qualquer leitura
    ou escrita: o journal nao e confiavel, e gravar `recusado_marcos.json` pela
    pasta seria aceitavel, mas retomar/reagendar via link escreveria fora da pasta
    do episodio. So `horarios_ocupados` (leitura) aceita link valido.
    """
    marcas = [nome for nome in MARCA_HISTORICO
              if _existe_sem_seguir(os.path.join(pasta, nome))]
    if not marcas:
        return
    links = [nome for nome in marcas if _link_simbolico(os.path.join(pasta, nome))]
    if links:
        raise RecusaAgenda(
            f"{ident}: {pasta} tem {', '.join(links)} como link simbolico "
            "(journal nao confiavel: link quebrado ou alheio); nao mexo")
    # Preparado sem envio (host recusou antes do createPost) pode retomar.
    if marcas == ["publicacao.json"] and publicar.estado_publicacao(pasta) == "preparado":
        return
    if recusando:
        raise RecusaAgenda(
            f"{ident}: {pasta} ja tem historico de publicacao ({', '.join(marcas)}); "
            "um agendamento exige retirada explicita, nao recusa")
    raise RecusaAgenda(f"{ident}: {pasta} ja tem historico de publicacao "
                       f"({', '.join(marcas)}); nao reagendo")


def agendar(pasta: str, *, agora: datetime | None = None,
            canais: tuple[str, ...] | list[str] | None = None,
            publicar_fn: Callable[..., list[dict]] | None = None,
            out: str | None = None, ignorar_espera: bool = False,
            exigir_ligado: bool = True,
            _ao_agendar: Callable[[str], None] | None = None) -> dict:
    """Agenda o episodio verificado no proximo horario livre.

    Devolve `{"ok", "motivo", "id", "agendar", "resultados"}`. Desligado por env
    devolve `ok=False`/`desligado` sem tocar em nada (a menos que
    `exigir_ligado=False`, usado pelo `--liberar`); congelado (E11-E16, E20),
    recusado pelo Marcos (sem `ignorar_espera`), com historico, sem verificacao,
    journal ilegivel ou Buffer/Cloudinary recusando levantam (`RecusaAgenda` ou o
    `RuntimeError` do `publicar`).

    O `--verificar` roda AQUI, no processo, antes de gastar Buffer: reprovou,
    loga o motivo, avisa no canal de avisos e nao publica. Todas as checagens
    obrigatorias precisam passar.

    Aprovado, ainda antes de Cloudinary/Buffer, episodio em espera pelo Marcos
    (`_estado_espera`) devolve `ok=False`/`esperando=True`, grava
    `espera_marcos.json` e avisa so enquanto nao foi entregue. `ignorar_espera=True`
    (usado pelo `--liberar`) segue adiante sem criar/consultar a espera nem bloquear
    por `recusado_marcos.json`; a verificacao continua obrigatoria.

    Sob a trava da agenda, relendo os journals, se o dia civil de Sao Paulo de
    `agora` ja tem episodio de outro id devolve `ok=False`/`motivo="dia_ocupado"`
    sem chamar o Buffer, sem contar liberacao e sem apagar a espera.
    """
    ident, avulso = _identidade(pasta)
    if not ident:
        raise RecusaAgenda(f"{pasta}: sem id de episodio (temporada.json ou "
                           "roteiro.json avulso)")
    if exigir_ligado and not ligado():
        return {"ok": False, "motivo": "desligado", "id": ident, "agendar": None,
                "resultados": []}
    if not avulso:
        _conferir_congelado(ident)
    _conferir_sem_historico(pasta, ident)
    if not ignorar_espera and (Path(pasta) / ARQUIVO_RECUSA).exists():
        raise RecusaAgenda(f"{ident}: recusado pelo Marcos ({ARQUIVO_RECUSA}); "
                           "use --liberar para agendar")
    try:
        verificacao = _verificar_episodio(pasta)
    except Exception as exc:  # verificacao quebrada nunca agenda
        _recusar_por_verificacao(ident, f"{type(exc).__name__}: {exc}")
    if not verificacao.get("ok"):
        motivos = [str(m) for m in verificacao.get("motivos") or [] if str(m).strip()]
        _recusar_por_verificacao(ident, "; ".join(motivos[:4]) or
                                 "verificacao reprovada")
    if not _recibo_aprovado_vigente(pasta, verificacao):
        from . import artifacts
        artifacts.verified(pasta)  # recibo atual do verificar, sem TOCTOU
    out = out or pasta_out()
    with _trava_agenda(out):
        momento = (agora or datetime.now(publicar.FUSO_PADRAO)).astimezone(
            publicar.FUSO_PADRAO)
        if not ignorar_espera:
            if (Path(pasta) / ARQUIVO_RECUSA).exists():
                raise RecusaAgenda(f"{ident}: recusado pelo Marcos ({ARQUIVO_RECUSA}); "
                                   "use --liberar para agendar")
            estado = _estado_espera(pasta, out)
            if estado is not None:
                motivo, seguidas, minimo = estado
                avisado = _registrar_espera(pasta, ident, motivo, seguidas, minimo,
                                            momento)
                return {"ok": False, "motivo": motivo, "id": ident, "agendar": None,
                        "resultados": [], "esperando": True, "aviso": avisado,
                        "liberacoes_seguidas": seguidas, "minimo": minimo}
        ocupados = horarios_ocupados(out, ignorar=pasta)
        if _ocupantes_do_dia(ocupados, ident, momento):
            return {"ok": False, "motivo": MOTIVO_DIA_OCUPADO, "id": ident,
                    "agendar": None, "resultados": []}
        quando = _quando_agendar(pasta, out=out, agora=momento, ocupados=ocupados)
        with custo.execucao(Path(pasta)):
            resultados = (publicar_fn or publicar.publicar_episodio)(
                pasta, servicos=canais, agendar=quando)
            custo.concluir()
        _remover(Path(pasta) / ARQUIVO_ESPERA)
        if _ao_agendar is not None:
            _ao_agendar(ident)
    return {"ok": True, "motivo": None, "id": ident, "agendar": quando,
            "resultados": list(resultados or [])}


def liberar(pasta: str, *, agora: datetime | None = None,
            canais: tuple[str, ...] | list[str] | None = None,
            publicar_fn: Callable[..., list[dict]] | None = None,
            out: str | None = None) -> dict:
    """Libera um episodio em espera ou recusado: agenda ignorando a espera.

    Acao manual explicita: funciona mesmo com `DRAMAMUSE_AUTO_AGENDAR` desligada.
    A verificacao continua obrigatoria (mesmo caminho de `agendar`). No sucesso,
    remove `espera_marcos.json` e `recusado_marcos.json`; quando o renderer e
    remotion (`remotion_m4` ou `remotion_t2`), incrementa o contador daquele
    renderer em `<out>/liberacoes.json` dentro da mesma trava de agenda (o do
    `remotion_t2` mora em `por_renderer`). Liberar um ffmpeg ou renderer
    desconhecido agenda, mas nao conta. Se o dia civil de Sao Paulo ja tem outro
    episodio, devolve `motivo="dia_ocupado"` sem contar nem apagar marcadores.
    """
    out = out or pasta_out()
    renderer = renderer_de(pasta)

    def _pos_liberar(ident: str) -> None:
        _remover(Path(pasta) / ARQUIVO_RECUSA)
        if renderer in RENDERERS_REMOTION:
            dados = ler_liberacoes(out)
            _definir_seguidas(dados, renderer, _seguidas_de(dados, renderer) + 1)
            dados["historico"].append({
                "id": ident, "acao": "liberado",
                "quando": (agora or datetime.now(publicar.FUSO_PADRAO)).astimezone(
                    publicar.FUSO_PADRAO).isoformat(),
                "renderer": renderer})
            _gravar_liberacoes(out, dados)

    rel = agendar(pasta, agora=agora, canais=canais, publicar_fn=publicar_fn,
                  out=out, ignorar_espera=True, exigir_ligado=False,
                  _ao_agendar=_pos_liberar)
    if not rel.get("ok"):
        return rel
    return {**rel, "liberado": True, "renderer": renderer}


def recusar(pasta: str, *, motivo: str = "", agora: datetime | None = None,
            out: str | None = None) -> dict:
    """Recusa de vez: grava `recusado_marcos.json`, zera o contador e nao publica.

    Sob a trava da agenda, confere o historico antes de gravar: episodio com envio
    (parcial, incerto, agendado, no ar, retirado ou legado) recusa — um agendamento
    exige retirada explicita, nunca cancelamento automatico. `preparado` (nada saiu)
    e o caso normal de espera; o contador so e zerado depois da conferencia.

    `remotion_t2` zera so o proprio contador (`por_renderer`); os outros
    renderers mantem o comportamento atual, zerando `seguidas` do topo.
    """
    from . import artifacts
    ident, _ = _identidade(pasta)
    if not ident:
        raise RecusaAgenda(f"{pasta}: sem id de episodio (temporada.json ou "
                           "roteiro.json avulso)")
    out = out or pasta_out()
    quando = (agora or datetime.now(publicar.FUSO_PADRAO)).astimezone(
        publicar.FUSO_PADRAO).isoformat()
    renderer = renderer_de(pasta)
    with _trava_agenda(out):
        # Sob a trava: a liberacao pode ter terminado enquanto a recusa esperava.
        _conferir_sem_historico(pasta, ident, recusando=True)
        artifacts.atomic_json(Path(pasta) / ARQUIVO_RECUSA, {
            "id": ident, "motivo": str(motivo or ""), "quando": quando,
            "renderer": renderer})
        _remover(Path(pasta) / ARQUIVO_ESPERA)
        dados = ler_liberacoes(out)
        if renderer in RENDERERS_REMOTION and renderer != RENDERER_REMOTION:
            _definir_seguidas(dados, renderer, 0)
        else:
            dados["seguidas"] = 0
        dados["historico"].append({
            "id": ident, "acao": "recusado", "quando": quando, "renderer": renderer})
        _gravar_liberacoes(out, dados)
    return {"id": ident, "motivo": str(motivo or ""), "quando": quando}


# --- CLI do job ---------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    from .utils import carregar_dotenv

    carregar_dotenv()  # mesma origem de chaves da CLI (job roda com cwd em DRAMAMUSE_DADOS)
    ap = argparse.ArgumentParser(
        description="agenda o episodio verificado no proximo horario livre (08:30 e "
                    "21:00 BRT por padrao); sem --dry-run, chama "
                    "publicar_episodio(agendar=ISO)")
    ap.add_argument("pasta", nargs="?", default=None,
                    help="pasta do episodio gerado e verificado (out/<slug>)")
    ap.add_argument("--episodio", default=None,
                    help="id do episodio; com --dry-run, antes de a pasta existir")
    ap.add_argument("--out", default=None,
                    help="pasta de saida com os journals (padrao DRAMAMUSE_DADOS/out)")
    ap.add_argument("--dry-run", action="store_true",
                    help="so imprime id e horario calculado; sem upload, sem Buffer")
    args = ap.parse_args(argv)
    try:
        if args.dry_run:
            ident, avulso = (args.episodio, False) if args.episodio else (
                _identidade(args.pasta) if args.pasta else (None, False))
            if not ident:
                raise RecusaAgenda("--dry-run exige --episodio ou a pasta do episodio")
            if not avulso:
                _conferir_congelado(ident)
            ocupados = horarios_ocupados(args.out)
            momento = datetime.now(publicar.FUSO_PADRAO)
            if _ocupantes_do_dia(ocupados, ident, momento):
                print(f"NAO_AGENDADO {ident} {MOTIVO_DIA_OCUPADO}: nada agendado")
                return 0
            quando = proximo_horario(
                out=args.out, agora=momento,
                ocupados=_ocupados_um_por_dia(ocupados, ident))
            nota = "" if ligado() else f" ({VARIAVEL}=0: nao agenda)"
            print(f"AGENDARIA {ident} {quando}{nota}")
            return 0
        if not args.pasta:
            raise RecusaAgenda("agendar exige a pasta do episodio verificado")
        rel = agendar(args.pasta, out=args.out, canais=None)
        if rel.get("esperando"):
            print(f"ESPERA_MARCOS {rel['id']} {rel['motivo']}: nada agendado")
            return CODIGO_ESPERA
        if not rel["ok"]:
            if rel["motivo"] == "desligado":
                print(f"AGENDAR_DESLIGADO {rel['id']} {VARIAVEL}=0: nada agendado")
            else:
                print(f"NAO_AGENDADO {rel['id']} {rel['motivo']}: nada agendado")
            return 0
        print(f"AGENDADO {rel['id']} {rel['agendar']}")
        for resultado in rel["resultados"]:
            estado = resultado.get("estado_editorial") or "aceito"
            quando = resultado.get("dueAt") or ""
            print(f"{resultado.get('servico')}: {estado} {quando}".strip())
        return 0
    except (RecusaAgenda, RuntimeError, OSError, ValueError) as exc:
        print(f"FALHA auto agendar: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
