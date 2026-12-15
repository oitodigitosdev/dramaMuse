"""Registro de templates de roteiro e a escolha do roteiro de cada episodio.

O catalogo (`catalogo.json`, neste pacote) lista os formatos de roteiro (R0
Espelho do Viral, R1 Voce Sobreviveria, R2 Top 5, R3 Duelo, R4 Pesadelo). R5
nao e uma entrada propria: e a variante de R1 com `gancho=atlas` e
`fecho=ordem`. Cada entrada declara status, versao, duracao alvo, templates de
video compativeis, batidas, variantes de slot, as variantes obrigatorias por
template de video (`variantes_obrigatorias`) e a metrica extra que a analise de
desempenho acompanha. O id escolhido vai para `roteiro_template.json` na pasta
do episodio (retomada mantem) e para o campo `roteiro_template` do
`manifesto.json` e do `roteiro.json`.

Formato + variantes: `ficha` (T3), `atlas` (T4) e `roleta` (T5) so aceitam
`sobreviva`; `atlas` exige `gancho=atlas` e `fecho=ordem` (R5), enquanto
`ficha` e `roleta` exigem `gancho=would_you` e `fecho=pergunta`. `roleta` nao
aparece em nenhum outro roteiro.

Ordem da escolha (`escolher`): retomada > fixo (`DRAMAMUSE_ROTEIRO`) >
rotacao (`DRAMAMUSE_ROTEIROS_ROTACAO`) > padrao `espelho`. A rotacao so
considera templates com status "ativo" e prefere o que tem menos escolhas no
turno, com desempate pela contagem global e pela ordem configurada. So contam
pastas canonicas com `origem == "rotacao"` nos ultimos 14 dias. A contagem e a
gravacao reusam os helpers de `templates.registro`.

Se o template escolhido nao for compativel com o template de video do episodio,
cai para o primeiro ativo compativel (ou `espelho` quando ativo e compativel) e grava
`origem == "compatibilidade"`. Sem nenhum compativel, `escolher` levanta
ValueError. Uma rotacao explicita que nao tenha nenhum roteiro compativel tambem
falha com ValueError acionavel, em vez de cair no padrao em silencio.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import os

from ..templates import registro as video_registro

ARQUIVO = "roteiro_template.json"
PADRAO = "espelho"
METRICAS_EXTRA = (None, "comentarios", "shares")
JANELA_DIAS = video_registro.JANELA_DIAS
STATUS_VALIDOS = video_registro.STATUS_VALIDOS
ENV_FIXO = "DRAMAMUSE_ROTEIRO"
ENV_ROTACAO = "DRAMAMUSE_ROTEIROS_ROTACAO"
ENV_PILOTO = "DRAMAMUSE_ROTEIROS_PILOTO"
CATALOGO_PADRAO = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "catalogo.json")


@dataclass(frozen=True)
class TemplateRoteiro:
    id: str
    nome: str
    status: str
    versao: int
    duracao_s: tuple[float, float] | None
    videos_compativeis: tuple[str, ...]
    batidas: tuple[str, ...]
    variantes: dict[str, tuple[str, ...]]
    metrica_extra: str | None = None
    variantes_obrigatorias: dict[str, dict[str, str]] = field(
        default_factory=dict)


def _erro(mensagem: str) -> ValueError:
    return ValueError(f"catalogo de roteiro invalido: {mensagem}")


def _duracao(valor, id_: str) -> tuple[float, float] | None:
    if valor is None:
        return None
    if not isinstance(valor, list) or len(valor) != 2:
        raise _erro(f"{id_}: duracao_s deve ser null ou [min, max]")
    minimo, maximo = valor
    if (isinstance(minimo, bool) or isinstance(maximo, bool)
            or not isinstance(minimo, (int, float))
            or not isinstance(maximo, (int, float))
            or not math.isfinite(minimo) or not math.isfinite(maximo)
            or minimo <= 0 or maximo < minimo):
        raise _erro(f"{id_}: duracao_s invalida")
    return (float(minimo), float(maximo))


def _textos(valor, id_: str, campo: str) -> tuple[str, ...]:
    if not isinstance(valor, list) or not valor:
        raise _erro(f"{id_}: {campo} deve ser uma lista nao vazia")
    textos: list[str] = []
    for item in valor:
        if not isinstance(item, str) or not item.strip():
            raise _erro(f"{id_}: {campo} so aceita strings nao vazias")
        textos.append(item.strip())
    return tuple(textos)


def _variantes(valor, id_: str) -> dict[str, tuple[str, ...]]:
    if not isinstance(valor, dict):
        raise _erro(f"{id_}: variantes deve ser um objeto")
    saida: dict[str, tuple[str, ...]] = {}
    for slot, opcoes in valor.items():
        if not isinstance(slot, str) or not slot.strip():
            raise _erro(f"{id_}: slot de variante invalido")
        if not isinstance(opcoes, list) or not opcoes:
            raise _erro(f"{id_}: variante {slot} deve ter opcoes nao vazias")
        for opcao in opcoes:
            if not isinstance(opcao, str) or not opcao.strip():
                raise _erro(f"{id_}: variante {slot} so aceita strings")
        saida[slot.strip()] = tuple(opcao.strip() for opcao in opcoes)
    return saida


def _metrica_extra(valor, id_: str) -> str | None:
    if valor not in METRICAS_EXTRA:
        raise _erro(
            f"{id_}: metrica_extra {valor!r} invalida; use {METRICAS_EXTRA}")
    return valor


def _variantes_obrigatorias(
    valor, id_: str, variantes: dict[str, tuple[str, ...]],
    videos_compativeis: tuple[str, ...],
) -> dict[str, dict[str, str]]:
    """Exigencias de variante por template de video (ex.: R5 para T4 atlas).

    Cada chave e um template de video declarado em `videos_compativeis`; os
    valores exigidos precisam existir nas opcoes de `variantes`. O JSON aceita
    `null`/ausente como "nenhuma exigencia".
    """
    if valor is None:
        return {}
    if not isinstance(valor, dict):
        raise _erro(f"{id_}: variantes_obrigatorias deve ser um objeto")
    saida: dict[str, dict[str, str]] = {}
    for video, exigidas in valor.items():
        if not isinstance(video, str) or not video.strip():
            raise _erro(f"{id_}: variantes_obrigatorias com video invalido")
        video = video.strip()
        if video not in videos_compativeis:
            aceitos = ", ".join(videos_compativeis)
            raise _erro(
                f"{id_}: variantes_obrigatorias usa o video {video!r}, que nao "
                f"esta em videos_compativeis; aceitos: {aceitos}")
        if not isinstance(exigidas, dict) or not exigidas:
            raise _erro(
                f"{id_}: variantes_obrigatorias[{video!r}] deve ser um objeto "
                "nao vazio")
        mapeado: dict[str, str] = {}
        for slot, opcao in exigidas.items():
            if slot not in variantes:
                conhecidos = ", ".join(variantes) or "nenhum"
                raise _erro(
                    f"{id_}: variantes_obrigatorias[{video!r}] usa o slot "
                    f"{slot!r}, que nao existe; slots validos: {conhecidos}")
            if opcao not in variantes[slot]:
                opcoes = ", ".join(variantes[slot])
                raise _erro(
                    f"{id_}: variantes_obrigatorias[{video!r}] {slot}={opcao!r} "
                    f"invalida; use {opcoes}")
            mapeado[slot] = opcao
        saida[video] = mapeado
    return saida


def carregar(caminho: str = CATALOGO_PADRAO) -> tuple[TemplateRoteiro, ...]:
    """Le e valida o catalogo; ValueError claro quando algum campo quebra."""
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
    except OSError as erro:
        raise _erro(f"nao foi possivel ler {caminho}: {erro}") from None
    except ValueError as erro:
        raise _erro(f"JSON invalido em {caminho}: {erro}") from None
    if not isinstance(dados, list) or not dados:
        raise _erro("o catalogo deve ser uma lista nao vazia")

    templates: list[TemplateRoteiro] = []
    vistos: set[str] = set()
    for bruto in dados:
        if not isinstance(bruto, dict):
            raise _erro("cada template deve ser um objeto")
        id_ = bruto.get("id")
        nome = bruto.get("nome")
        status = bruto.get("status")
        versao = bruto.get("versao")
        if not isinstance(id_, str) or not id_.strip():
            raise _erro("id ausente ou invalido")
        id_ = id_.strip()
        if id_ in vistos:
            raise _erro(f"id duplicado: {id_!r}")
        vistos.add(id_)
        if not isinstance(nome, str) or not nome.strip():
            raise _erro(f"{id_}: nome ausente ou invalido")
        if status not in STATUS_VALIDOS:
            raise _erro(f"{id_}: status {status!r} invalido; use {STATUS_VALIDOS}")
        if isinstance(versao, bool) or not isinstance(versao, int) or versao < 1:
            raise _erro(f"{id_}: versao deve ser um inteiro >= 1")
        compat = bruto.get("videos_compativeis")
        if not isinstance(compat, list) or not compat:
            raise _erro(f"{id_}: videos_compativeis deve ser uma lista nao vazia")
        if any(not isinstance(v, str) or not v.strip() for v in compat):
            raise _erro(f"{id_}: videos_compativeis so aceita strings")
        videos = tuple(v.strip() for v in compat)
        variantes = _variantes(bruto.get("variantes"), id_)
        templates.append(TemplateRoteiro(
            id=id_,
            nome=nome.strip(),
            status=status,
            versao=versao,
            duracao_s=_duracao(bruto.get("duracao_s"), id_),
            videos_compativeis=videos,
            batidas=_textos(bruto.get("batidas"), id_, "batidas"),
            variantes=variantes,
            metrica_extra=_metrica_extra(bruto.get("metrica_extra"), id_),
            variantes_obrigatorias=_variantes_obrigatorias(
                bruto.get("variantes_obrigatorias"), id_, variantes, videos),
        ))
    if not any(t.status == "ativo" for t in templates):
        raise _erro("ao menos um template precisa estar com status 'ativo'")
    return tuple(templates)


CATALOGO = carregar()


def obter(id: str) -> TemplateRoteiro:
    """Template de roteiro pelo id; ValueError com a lista do catalogo."""
    for template in CATALOGO:
        if template.id == id:
            return template
    conhecidos = ", ".join(template.id for template in CATALOGO)
    raise ValueError(f"roteiro desconhecido: {id!r}; use um de: {conhecidos}")


def ativos() -> list[str]:
    """Ids com status "ativo", na ordem do catalogo."""
    return [template.id for template in CATALOGO if template.status == "ativo"]


def compativeis(template_video: str) -> list[str]:
    """Ids do catalogo que aceitam o template de video informado."""
    return [template.id for template in CATALOGO
            if template_video in template.videos_compativeis]


def variantes_obrigatorias(
    template: TemplateRoteiro, template_video: str | None,
) -> dict[str, str]:
    """Variantes que o formato de video exige do roteiro (vazio se nao ha)."""
    if not template_video:
        return {}
    return dict(template.variantes_obrigatorias.get(template_video, {}))


def _exigir_compatibilidade(
    template: TemplateRoteiro, template_video: str,
    variantes: dict[str, str], contexto: str,
) -> None:
    """ValueError acionavel quando video ou variantes nao batem com o roteiro."""
    if template_video not in template.videos_compativeis:
        aceitos = ", ".join(template.videos_compativeis)
        raise ValueError(
            f"{contexto}: roteiro {template.id} nao e compativel com o template "
            f"de video {template_video!r}; aceita: {aceitos}")
    exigidas = template.variantes_obrigatorias.get(template_video, {})
    if not exigidas:
        return
    divergentes = {slot: valor for slot, valor in exigidas.items()
                   if variantes.get(slot) != valor}
    if not divergentes:
        return
    esperado = ", ".join(f"{slot}={valor}"
                         for slot, valor in exigidas.items())
    veio = ", ".join(f"{slot}={variantes.get(slot)!r}" for slot in exigidas)
    raise ValueError(
        f"{contexto}: roteiro {template.id} com o template de video "
        f"{template_video!r} exige {esperado}; veio {veio}")


def validar_escolha(
    dados, *, contexto: str = "roteiro_template",
    template_video: str | None = None,
) -> dict:
    """Valida `{template, versao, variantes}` contra o catalogo e canoniza.

    `template` e `versao` precisam existir no catalogo com a mesma versao; cada
    variante fornecida precisa ser um slot conhecido e uma opcao valida. Slots
    omitidos continuam omitidos: o registro guarda exatamente o que veio.
    Com `template_video`, o roteiro precisa ser compativel com o video e trazer
    as variantes obrigatorias daquele formato (ex.: R5 para T4 atlas).
    """
    if not isinstance(dados, dict):
        raise ValueError(
            f"{contexto} deve ser um objeto com template, versao e variantes")
    id_ = dados.get("template")
    if not isinstance(id_, str) or not id_.strip():
        raise ValueError(f"{contexto} sem template")
    template = obter(id_.strip())
    versao = dados.get("versao")
    if (isinstance(versao, bool) or not isinstance(versao, int)
            or versao != template.versao):
        raise ValueError(
            f"{contexto}: {template.id} exige versao {template.versao}, "
            f"veio {versao!r}")
    brutas = dados.get("variantes")
    if brutas is None:
        brutas = {}
    if not isinstance(brutas, dict):
        raise ValueError(f"{contexto}: variantes deve ser um objeto")
    variantes: dict[str, str] = {}
    for slot, opcao in brutas.items():
        if slot not in template.variantes:
            conhecidos = ", ".join(template.variantes) or "nenhum"
            raise ValueError(
                f"{contexto}: variante {slot!r} nao existe em {template.id}; "
                f"slots validos: {conhecidos}")
        if opcao not in template.variantes[slot]:
            opcoes = ", ".join(template.variantes[slot])
            raise ValueError(
                f"{contexto}: variante {slot}={opcao!r} invalida em "
                f"{template.id}; use {opcoes}")
        variantes[slot] = opcao
    if template_video:
        _exigir_compatibilidade(template, template_video, variantes, contexto)
    return {"template": template.id, "versao": versao, "variantes": variantes}



def formato_para_prompt(escolha, template_video: str | None = None) -> dict:
    """Dados editoriais do catalogo para o prompt do roteiro avulso/piloto."""
    canonica = validar_escolha(escolha, template_video=template_video)
    template = obter(canonica["template"])
    duracoes: dict[str | None, tuple[float, float] | None] = {
        "atlas": (61, 72), "ficha": (56, 67)}
    return {
        "template": template.id,
        "nome": template.nome,
        "versao": template.versao,
        "duracao_s": duracoes.get(template_video, template.duracao_s),
        "batidas": list(template.batidas),
        "variantes": dict(canonica["variantes"]),
    }


def palavras_por_minuto(variantes: dict) -> int:
    """Ritmo editorial para estimativas. A duração real depende da voz."""
    ritmos: dict[str | None, int] = {"atmosferico": 80, "rapido": 140}
    return ritmos.get(variantes.get("ritmo"), 155)


def alvo_palavras(formato: dict) -> tuple[int, int] | None:
    duracao = formato.get("duracao_s")
    if not duracao:
        return None
    palavras_por_s = palavras_por_minuto(formato["variantes"]) / 60
    minimo, maximo = duracao
    return (max(1, math.ceil(minimo * palavras_por_s)),
            max(1, math.floor(maximo * palavras_por_s)))


def _aceita_piloto() -> bool:
    """`DRAMAMUSE_ROTEIROS_PILOTO=1` libera template "piloto" no `fixo`."""
    return os.environ.get(ENV_PILOTO) == "1"


def _slug(pasta_episodio: str) -> str:
    nome = os.path.basename(os.path.normpath(pasta_episodio))
    return nome[1:].split(".staging-", 1)[0] if nome.startswith(".") else nome


def _ler_retomada(
    pasta_episodio: str, template_video: str | None = None,
) -> dict | None:
    """Escolha gravada em `roteiro_template.json` (se valida).

    Com `template_video`, a retomada tambem precisa ser compativel com o video e
    trazer as variantes obrigatorias daquele formato; senao ValueError.
    """
    try:
        with open(os.path.join(pasta_episodio, ARQUIVO), encoding="utf-8") as f:
            dados = json.load(f)
    except FileNotFoundError:
        return None
    escolha = validar_escolha(
        dados, contexto=ARQUIVO, template_video=template_video)
    return {**escolha, "origem": dados.get("origem")}


def _escolher_variantes(template: TemplateRoteiro, slug: str) -> dict[str, str]:
    """Sorteio deterministico por slot: mesmo slug, mesmas variantes.

    Usa hashlib (nao random) para a retomada e os testes nao dependerem de
    estado global do processo.
    """
    escolhidas: dict[str, str] = {}
    for slot, opcoes in template.variantes.items():
        if not opcoes:
            continue
        semente = hashlib.sha256(f"{slug}|{slot}".encode("utf-8")).hexdigest()
        escolhidas[slot] = opcoes[int(semente, 16) % len(opcoes)]
    return escolhidas


def _variantes_para(
    template: TemplateRoteiro, template_video: str | None, slug: str,
) -> dict[str, str]:
    """Sorteio do slug com as exigencias do formato de video por cima.

    Para T4 atlas isso fixa R5 (`gancho=atlas`, `fecho=ordem`); para T3 ficha e
    T5 roleta, `gancho=would_you` e `fecho=pergunta`.
    """
    variantes = _escolher_variantes(template, slug)
    variantes.update(variantes_obrigatorias(template, template_video))
    return variantes



def _compativel(template: TemplateRoteiro, template_video: str | None) -> bool:
    if not template_video:
        return True
    return template_video in template.videos_compativeis


def _primeiro_compativel(template_video: str) -> TemplateRoteiro | None:
    for id_ in compativeis(template_video):
        template = obter(id_)
        if template.status == "ativo":
            return template
    padrao = obter(PADRAO)
    if padrao.status == "ativo" and template_video in padrao.videos_compativeis:
        return padrao
    return None


def _erro_rotacao_sem_candidato(
    rotacao: str, template_video: str | None, motivos: list[str],
) -> ValueError:
    """Erro acionavel quando a rotacao explicita nao tem roteiro compativel."""
    alvo = (f" com o template de video {template_video!r}"
            if template_video else "")
    ativos = [template.id for template in CATALOGO
              if template.status == "ativo"
              and (not template_video
                   or template_video in template.videos_compativeis)]
    aceitos = ", ".join(ativos) or "nenhum"
    detalhes = "; ".join(motivos) if motivos else "nenhum roteiro elegivel"
    return ValueError(
        f"{ENV_ROTACAO}={rotacao!r} sem roteiro ativo compativel{alvo}: "
        f"{detalhes}. Roteiros ativos que aceitam esse video: {aceitos}. "
        "Para um formato novo, declare o video em videos_compativeis (e as "
        "variantes obrigatorias) do roteiro ou use DRAMAMUSE_ROTEIRO/roteiro "
        "avulso.")


def escolher(out_dir: str, pasta_episodio: str, template_video: str | None,
             *, persistir: bool = True, exigido: dict | None = None) -> dict:
    """Decide o template de roteiro, as variantes e registra em disco.

    `out_dir` e o diretorio dos episodios (pai de `pasta_episodio`); so serve
    para contar quantas vezes a rotacao recente escolheu cada template.
    `exigido` e a escolha declarada por um roteiro avulso: se o episodio ainda
    nao tem registro, ela substitui as variantes sorteadas e fixa a origem
    `avulso`; na retomada, precisa concordar exatamente com o arquivo em disco
    (nada e relabelado). Devolve `{"template", "versao", "variantes", "origem"}`.
    """
    alvo = (validar_escolha(exigido, contexto="roteiro avulso",
                            template_video=template_video)
            if exigido is not None else None)
    slug = _slug(pasta_episodio)

    def registrar(template: TemplateRoteiro, origem: str,
                  variantes: dict | None = None) -> dict:
        if alvo is not None:
            if template.id != alvo["template"]:
                raise ValueError(
                    f"roteiro avulso exige o roteiro {alvo['template']}, mas a "
                    f"escolha do episodio foi {template.id}; ajuste o modo "
                    "explicito (DRAMAMUSE_ROTEIRO) antes de gerar")
            variantes = alvo["variantes"]
            origem = "avulso"
        dados = {
            "template": template.id,
            "versao": template.versao,
            "variantes": (variantes if variantes is not None
                          else _variantes_para(template, template_video, slug)),
            "origem": origem,
        }
        if persistir:
            video_registro._gravar(pasta_episodio, dados, arquivo=ARQUIVO)
        return dados

    def resolver_compatibilidade(template: TemplateRoteiro, origem: str,
                                 variantes: dict | None = None) -> dict:
        if not template_video or _compativel(template, template_video):
            return registrar(template, origem, variantes)
        if alvo is not None:
            raise ValueError(
                f"roteiro avulso {template.id} nao e compativel com o template "
                f"de video {template_video!r}")
        substituto = _primeiro_compativel(template_video)
        if substituto is None:
            raise ValueError(
                f"nenhum template de roteiro ativo compativel com o template "
                f"de video {template_video!r}")
        return registrar(substituto, "compatibilidade")

    retomada = _ler_retomada(pasta_episodio, template_video)
    if retomada is not None:
        if alvo is not None:
            for campo in ("template", "versao", "variantes"):
                if alvo[campo] != retomada.get(campo):
                    raise ValueError(
                        f"roteiro_template em disco conflita com o roteiro "
                        f"avulso em {campo}: disco={retomada.get(campo)!r} "
                        f"avulso={alvo[campo]!r}; a retomada nao e relabelada")
        return retomada

    fixo = (os.environ.get(ENV_FIXO) or "").strip()
    if fixo:
        template = obter(fixo)
        if template.status != "ativo" and not (
                template.status == "piloto" and _aceita_piloto()):
            raise ValueError(f"roteiro {template.id} não está ativo "
                             f"(status {template.status}); "
                             f"{ENV_FIXO} exige um template ativo")
        return resolver_compatibilidade(template, "fixo")

    rotacao = (os.environ.get(ENV_ROTACAO) or "").strip()
    if rotacao:
        candidatos: list[str] = []
        motivos: list[str] = []
        for bruto in rotacao.split(","):
            nome = bruto.strip()
            if not nome:
                continue
            template = obter(nome)
            if template.status != "ativo":
                print(f"Aviso: roteiro {template.id} não está ativo "
                      f"(status {template.status}); ignorado na rotação")
                motivos.append(f"{template.id} (status {template.status})")
                continue
            if _compativel(template, template_video):
                if template.id not in candidatos:
                    candidatos.append(template.id)
            else:
                aceitos = ", ".join(template.videos_compativeis)
                motivos.append(
                    f"{template.id} (aceita apenas: {aceitos})")
        if not candidatos:
            raise _erro_rotacao_sem_candidato(rotacao, template_video, motivos)
        if len(candidatos) == 1:
            return registrar(obter(candidatos[0]), "rotacao_unica")
        por_turno, total = video_registro._contar_episodios(
            out_dir, slug, candidatos, arquivo=ARQUIVO, chave="template")
        # Em empate nas duas contagens, min preserva a ordem da variavel.
        escolhido = min(candidatos, key=lambda tid: (por_turno[tid], total[tid]))
        return registrar(obter(escolhido), "rotacao")

    if alvo is not None:
        solicitado = obter(alvo["template"])
        if solicitado.status == "ativo":
            return registrar(solicitado, "avulso")
    return resolver_compatibilidade(obter(PADRAO), "padrao")
