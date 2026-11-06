"""Auto proximo: a fila do canal EN nunca fica vazia esperando um humano.

Hoje, quando nenhum arquivo da temporada diz `Status: proximo`, o job das 18:00
sai `PULADO NADA_A_GERAR` e o dia passa sem episodio. Este modulo escolhe o
proximo episodio, julga o roteiro que ja existe e — so se ele passar — marca o
arquivo como `proximo`; a partir dai o caminho normal de geracao roda.

Escolha (nenhuma etapa inventa roteiro):

1. candidatos: arquivos `Status: nao-produzido` com numero MAIOR que o ultimo
   episodio ja produzido/no ar (`Status` terminal em algum arquivo ou geracao
   entregue em `out/`: recibo + `short.mp4`), e com roteiro na secao `## Roteiro dos gates` do
   proprio arquivo ou em `DRAMAMUSE_ROTEIROS` (`s01eNN.json` /
   `roteiros/s01eNN.json`);
2. o menor numero vence: nunca pula um buraco, nunca volta para tras;
3. E11-E16 ficam congelados: estao no ar, nao sao escolhidos nem reescritos;
4. id com historico de publicacao (`publicacao.json` / `publicacao-tentativa.json`
   na pasta de saida) nunca e escolhido.

Julgamento: `juizes.julgar_episodio` + `juizes.julgar_ligacao` +
`juizes_llm.julgar_episodio` (o mesmo trio, e o mesmo codigo, de
`dramamuse.juizo_roteiro`). Reprovou, `juizes_llm.reescrever_guiado` ate
`max_reescritas` (padrao 3) e rejulga. Passou: o roteiro aprovado entra na secao
`## Roteiro dos gates`, a linha `Status:` vira `proximo` e o arquivo (mais a
entrada do `scripts/log.py` do cerebro, quando existir) vao num commit so.
Falhou: nada e escrito e `FalhaAuto.linha()` sai com os scores.

Roteiro ja aprovado no segundo cerebro (linha `Status:` com `roteiro ...
**aprovado**` ou ja `proximo`, media dos juizes cegos >= 8,5, 0 contradicao de
canone quando o registro trouxer, secao `## Roteiro dos gates` completa e hash
da secao conferindo, se gravado) nao e rejulgado nem reescrito: as falas do
arquivo vao como estao para as cenas, sem gate de texto e sem Jev como trava,
e so a linha `Status:` vira `proximo`. Sem hash gravado, o texto atual da secao
e a versao julgada (avo: E21-E30). Hash antigo com texto diferente nao
qualifica: segue o julgamento atual.

Nunca publica: sem Buffer, sem Cloudinary, sem MiniMax, sem `publicacao.json`.
O modelo e sempre a cadeia do `llm.py` (`juizes_llm` chama `llm.completar`);
`completar=` existe para teste offline. Em `dry_run` nenhuma chamada de modelo
acontece: so diz qual episodio seria escolhido.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

from . import congelados, fabrica, juizes, juizo_roteiro as jr, temporada

VARIAVEL = "DRAMAMUSE_AUTO_PROXIMO"
VARIAVEL_ROTEIROS = "DRAMAMUSE_ROTEIROS"
MAX_REESCRITAS_PADRAO = 3
PASTAS_ROTEIROS_PADRAO = ("/root/work/prova-temporada/roteiros",)
DESLIGADOS = ("0", "false", "nao", "no", "off")
MARCA_PUBLICACAO = ("publicacao.json", "publicacao-tentativa.json")
FONTE_APROVADO = "aprovado no segundo-cerebro"
_NUMERO = re.compile(r"e(\d+)\s*$", re.IGNORECASE)
_STATUS = re.compile(r"^Status:[ \t]*(.*)$", re.MULTILINE)
_MEDIA_JUIZES = re.compile(r"\bm[eé]dia\s+([0-9]+(?:[.,][0-9]+)?)", re.IGNORECASE)
# Marcas de proposta no status: so `roteiro ... **aprovado**` sem elas conta.
_NAO_APROVADO = ("proposta", "rascunho", "aguardando")


_HASH_GATES = re.compile(
    r"(?im)^Hash do roteiro dos gates:\s*([0-9a-f]{64})\s*$")
_CONTRADICOES = re.compile(r"([0-9]+)\s+contradi[cç][aã]o", re.IGNORECASE)


def hash_secao_gates(texto: str) -> str | None:
    """SHA-256 do corpo da secao `## Roteiro dos gates` (versao exata do texto)."""
    corpo = fabrica._secao(texto, fabrica.TITULO_SECAO)
    if corpo is None:
        return None
    return hashlib.sha256(corpo.encode("utf-8")).hexdigest()


def hash_gravado(texto: str) -> str | None:
    """Hash registrado no arquivo, ou None (avo: E21-E30 nao tem hash antigo)."""
    achado = _HASH_GATES.search(texto)
    return achado.group(1).lower() if achado else None


def _status_qualifica(linha: str) -> bool:
    linha = linha.lower()
    if any(marca in linha for marca in _NAO_APROVADO):
        return False
    if re.search(r"\broteiro\b.*?\*\*aprovado\*\*", linha):
        return True
    # Depois do auto_proximo a linha vira so `proximo`; media, secao e hash
    # (quando houver) continuam no arquivo e sustentam a qualificacao.
    return bool(re.match(r"proximo\b", linha.strip()))


def _contradicoes_ok(texto: str) -> bool:
    achado = _CONTRADICOES.search(texto)
    return achado is None or int(achado.group(1)) == 0


def _hash_confere(texto: str) -> bool:
    gravado = hash_gravado(texto)
    if gravado is None:
        return True
    atual = hash_secao_gates(texto)
    return atual is not None and gravado == atual


def aprovado_no_segundo_cerebro(texto: str) -> bool:
    """Qualificado: status aprovado (ou ja `proximo`), media >= 8,5,
    0 contradicao se o registro trouxer, secao dos gates, hash conferindo."""
    status = _STATUS.findall(texto)
    if len(status) != 1:
        return False
    if not _status_qualifica(status[0]):
        return False
    media = _MEDIA_JUIZES.search(texto)
    return (media is not None
            and float(media.group(1).replace(",", ".")) >= 8.5
            and _contradicoes_ok(texto)
            and fabrica.roteiro_dos_gates(texto) is not None
            and _hash_confere(texto))


class RecusaAuto(RuntimeError):
    """Nao da para seguir: sem ficha no plano, temporada/roteiro ilegivel.

    Quem levanta isto nao gera nada; o job sai com `FALHA_AUTO_PROXIMO recusa: ...`.
    No caminho normal (escolha, juizes, reescrita) nenhum arquivo foi escrito.
    """


class FalhaAuto(RuntimeError):
    """O candidato nao passou nos juizes nem depois das reescritas. Nada foi escrito."""

    def __init__(self, candidato_id: str, juizo: dict, max_reescritas: int):
        self.id = candidato_id
        self.juizo = juizo
        self.max_reescritas = max_reescritas
        super().__init__(self.linha())

    def linha(self) -> str:
        """Uma linha para o log do job: id, veredito dos tres juizes e notas."""
        juizo = self.juizo
        partes = [f"FALHA_AUTO_PROXIMO {self.id}"]
        for chave in ("det", "ligacao", "llm"):
            partes.append(f"{chave}={'PASS' if juizo[chave].get('ok') else 'FAIL'}")
        notas = {str(n.get("nome")): n.get("nota") for n in juizo["llm"].get("notas") or []}
        for criterio in ("gancho_3s", "reviravolta", "loop_aberto",
                         "autenticidade_youtube"):
            if criterio in notas:
                valor = notas[criterio]
                partes.append(f"{criterio}={valor:g}" if isinstance(valor, (int, float))
                              else f"{criterio}=—")
        partes.append(f"regens={juizo.get('regens', 0)}/{self.max_reescritas}")
        if juizo.get("erro"):
            partes.append(f"erro={juizo['erro']}")
        problemas = jr.problemas_para_prompt(juizo["det"], juizo["ligacao"],
                                             juizo["llm"])
        if problemas:
            partes.append("problemas: " + "; ".join(str(p)[:200] for p in problemas))
        partes.append("nada foi alterado")
        return " · ".join(partes)


@dataclass(frozen=True)
class Candidato:
    numero: int
    id: str
    fonte: str
    caminho_roteiro: str | None
    episodio: temporada.Episodio
    roteiro: dict


# --- configuracao -------------------------------------------------------------

def ligado() -> bool:
    """`DRAMAMUSE_AUTO_PROXIMO=1` (padrao) liga; 0/false/nao/off desliga."""
    return os.environ.get(VARIAVEL, "1").strip().lower() not in DESLIGADOS


def pastas_roteiros() -> list[str]:
    """Pastas de JSON de roteiro alem do arquivo do episodio (env manda)."""
    bruto = os.environ.get(VARIAVEL_ROTEIROS, "").strip()
    if bruto:
        return [p for p in bruto.split(os.pathsep) if p.strip()]
    return list(PASTAS_ROTEIROS_PADRAO)


def pasta_out(explicito: str | None = None) -> str:
    if explicito:
        return explicito
    dados = os.environ.get("DRAMAMUSE_DADOS", "").strip()
    return os.path.join(dados, "out") if dados else "out"


def _numero_de(episodio_id: str) -> int | None:
    m = _NUMERO.search(str(episodio_id or ""))
    return int(m.group(1)) if m else None


# --- o que ja foi produzido (so leitura) --------------------------------------

def _recibos(out: str) -> list[dict]:
    """`temporada.json` de cada pasta de saida, do mais antigo para o mais novo."""
    achados: list[dict] = []
    try:
        nomes = sorted(os.listdir(out))
    except OSError:
        return achados
    for nome in nomes:
        pasta = os.path.join(out, nome)
        caminho = os.path.join(pasta, "temporada.json")
        if not os.path.isfile(caminho):
            continue
        texto = jr.ler_texto(caminho)
        if not texto:
            continue
        try:
            dado = json.loads(texto)
        except ValueError:
            continue
        if isinstance(dado, dict) and dado.get("id"):
            try:
                quando = os.path.getmtime(caminho)
            except OSError:
                quando = 0.0
            achados.append({"id": str(dado["id"]), "pasta": pasta,
                            "quando": quando})
    return sorted(achados, key=lambda item: item["quando"])


def produzidos(out: str) -> dict[int, str]:
    """{numero: id} das geracoes entregues em `out/` (recibo + `short.mp4`).

    E o mesmo criterio de sucesso do job depois de gerar. Nao uso
    `temporada.avaliar_saida`, que responde outra pergunta ("ainda e um JA_GERADO
    valido hoje?", e fica desatualizada quando a politica do verificador muda).
    """
    feitos: dict[int, str] = {}
    for recibo in _recibos(out):
        numero = _numero_de(recibo["id"])
        if numero is None:
            continue
        if not os.path.isfile(os.path.join(recibo["pasta"], "short.mp4")):
            continue
        feitos[numero] = recibo["id"]
    return feitos


def _tem_publicacao(pasta: str) -> bool:
    """Historico de publicacao na pasta de saida (nunca escolho esse episodio)."""
    return any(os.path.exists(os.path.join(pasta, nome)) for nome in MARCA_PUBLICACAO)


def _roteiro_gerado(episodio_id: str, out: str) -> dict | None:
    """`roteiro.json` da geracao terminada mais recente desse id (o texto que saiu)."""
    for recibo in reversed(_recibos(out)):
        if recibo["id"] != episodio_id:
            continue
        roteiro = jr.json_do_arquivo(os.path.join(recibo["pasta"], "roteiro.json"))
        if roteiro is not None:
            return roteiro
    return None


# --- escolha ------------------------------------------------------------------

def _conferir_dono(roteiro: dict, episodio: temporada.Episodio) -> None:
    """Roteiro de outro episodio no arquivo errado e erro do cerebro: recuso."""
    numero = roteiro.get("episodio")
    if numero is not None and int(numero) != episodio.numero:
        raise RecusaAuto(f"{episodio.id}: o roteiro e do E{numero}; nao misturo "
                         "episodio")
    ident = roteiro.get("id")
    if ident and str(ident).strip().lower() != episodio.id:
        raise RecusaAuto(f"{episodio.id}: o roteiro tem id {ident!r}; nao misturo "
                         "episodio")


def _roteiro_do_candidato(episodio: temporada.Episodio,
                          pastas: list[str]) -> tuple[dict | None, str | None, str | None]:
    """(roteiro, caminho, fonte) do arquivo do episodio primeiro, depois dos JSON."""
    roteiro = fabrica.roteiro_dos_gates(episodio.texto)
    if roteiro is not None:
        _conferir_dono(roteiro, episodio)
        return roteiro, episodio.caminho, f"secao `## {fabrica.TITULO_SECAO}`"
    dado, caminho, tipo = jr.arquivo_do_episodio(episodio.numero, pastas)
    if dado is None:
        return None, None, None
    _conferir_dono(dado, episodio)
    return dado, caminho, str(tipo)


def escolher(pasta: str | None = None, *, pastas: list[str] | None = None,
             out: str | None = None) -> Candidato | None:
    """O menor nao-produzido depois do ultimo produzido, com roteiro; ou None."""
    pasta = pasta or temporada.pasta_temporada()
    out = pasta_out(out)
    episodios = temporada.ler_temporada(pasta)
    feitos = produzidos(out)
    produzidos_por_status = [
        e.numero for e in episodios
        if e.classe in (temporada.NO_AR, temporada.AGENDADO, temporada.FEITO,
                        temporada.EM_ANDAMENTO)
    ]
    piso = max([0, *produzidos_por_status, *feitos])
    pastas_json = list(pastas if pastas is not None else pastas_roteiros())
    pastas_out = {recibo["id"]: recibo["pasta"] for recibo in _recibos(out)}
    for episodio in sorted(episodios, key=lambda e: e.numero):
        if episodio.numero <= piso or congelados.eh_congelado(episodio):
            continue
        if episodio.classe != temporada.NAO_PRODUZIDO:
            continue
        pasta_gerada = pastas_out.get(episodio.id)
        if pasta_gerada and _tem_publicacao(pasta_gerada):
            continue
        roteiro, caminho, fonte = _roteiro_do_candidato(episodio, pastas_json)
        if roteiro is None or not fonte:
            continue
        return Candidato(numero=episodio.numero, id=episodio.id, fonte=fonte,
                         caminho_roteiro=caminho, episodio=episodio, roteiro=roteiro)
    return None


# --- contexto do capitulo anterior --------------------------------------------

def anterior(episodios: list[temporada.Episodio], numero: int,
             out: str | None = None) -> dict:
    """{"texto", "roteiro", "fonte"} do capitulo anterior; so leitura.

    Ordem da fonte: roteiro gerado (o texto que foi ao ar), roteiro aprovado no
    arquivo, secao dos gates e, por ultimo, o gancho final do canon.
    """
    out = pasta_out(out)
    prev = next((e for e in episodios if e.numero == numero - 1), None)
    if prev is None:
        return {"texto": "", "roteiro": None, "fonte": None}
    gerado = _roteiro_gerado(prev.id, out)
    if gerado is not None:
        texto = str(gerado.get("narracao") or juizes._narracao(gerado))
        if texto.strip():
            roteiro = dict(gerado)
            roteiro.setdefault("gancho_proximo", jr.ultimas_frases(texto, 1))
            return {"texto": texto, "roteiro": roteiro,
                    "fonte": "roteiro gerado (out/)"}
    try:
        aprovado = temporada.roteiro_aprovado(prev.texto, prev.id)
    except temporada.Recusa:
        aprovado = None
    if aprovado is not None:
        texto = aprovado.narracao
        return {"texto": texto,
                "roteiro": {"id": prev.id, "episodio": prev.numero,
                            "cenas": [{"fala": f} for f in aprovado.falas],
                            "gancho_proximo": jr.ultimas_frases(texto, 1)},
                "fonte": "roteiro aprovado no arquivo"}
    gates = fabrica.roteiro_dos_gates(prev.texto)
    if gates is not None:
        texto = juizes._narracao(gates)
        if texto.strip():
            roteiro = dict(gates)
            roteiro.setdefault("gancho_proximo", jr.ultimas_frases(texto, 1))
            return {"texto": texto, "roteiro": roteiro,
                    "fonte": f"secao `## {fabrica.TITULO_SECAO}`"}
    canon = jr.ler_texto(os.path.join(os.path.dirname(prev.caminho), "canon.md")) or ""
    gancho = temporada.gancho_final(canon, prev.numero) or ""
    return {"texto": gancho, "roteiro": {"gancho_proximo": gancho} if gancho else None,
            "fonte": "canon.md" if gancho else None}


def _ficha(numero: int) -> dict:
    """Entrada do episodio no plano da temporada (sem ela nao julgo)."""
    try:
        plano = juizes.carregar_plano()
    except (OSError, ValueError) as exc:
        raise RecusaAuto(f"plano da temporada ilegivel: {type(exc).__name__}") from exc
    ficha = juizes._indice_plano(plano).get(int(numero))
    if not isinstance(ficha, dict) or not ficha:
        raise RecusaAuto(f"sem ficha do E{numero} no plano da temporada")
    return ficha


# --- escrita e commit ---------------------------------------------------------

def _gravar(caminho: str, texto: str) -> None:
    """Grava o arquivo do episodio de uma vez (tmp + replace), sem meio-termo."""
    temporario = caminho + ".auto-proximo.tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        f.write(texto)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporario, caminho)


def _git(raiz: str, *args: str, antes: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    comando = ["git", "-C", raiz, *antes, *args]
    return subprocess.run(comando, capture_output=True, text=True, check=False)


def raiz_git(caminho: str) -> str | None:
    resultado = _git(os.path.dirname(os.path.realpath(caminho)) or ".", "rev-parse",
                     "--show-toplevel")
    if resultado.returncode != 0:
        return None
    topo = resultado.stdout.strip()
    return os.path.realpath(topo) if topo else None


def _identidade(raiz: str) -> tuple[str, ...]:
    """Identity para o commit quando o repo nao tem uma (CI e clonagem fresca)."""
    extras: list[str] = []
    for chave, valor in (("user.name", "dramamuse auto proximo"),
                         ("user.email", "dramamuse@localhost")):
        if _git(raiz, "config", "--get", chave).returncode != 0:
            extras += ["-c", f"{chave}={valor}"]
    return tuple(extras)


def _registrar_log(raiz: str, candidato_id: str, resumo: str) -> str | None:
    """Entrada no `log.md` do cerebro via `scripts/log.py`, quando existir."""
    script = os.path.join(raiz, "scripts", "log.py")
    if not os.path.isfile(script):
        return None
    resultado = subprocess.run(
        [sys.executable, script, "trabalho", f"auto proximo {candidato_id}",
         "--ferramenta", "dramamuse", "--corpo", resumo],
        cwd=raiz, capture_output=True, text=True, check=False)
    if resultado.returncode != 0:
        return None
    log = os.path.join(raiz, "log.md")
    return log if os.path.isfile(log) else None


def commitar(caminho: str, mensagem: str, *, candidato_id: str = "",
             resumo_log: str = "") -> dict:
    """Commit so do arquivo do episodio (e do log.md que eu mesmo acrescentei).

    `git commit -- <paths>` nao leva junto o que outro agente deixou sujo no
    clone. O log.md so entra quando ja estava limpo antes da minha entrada.
    """
    raiz = raiz_git(caminho)
    if raiz is None:
        return {"commitado": False, "sha": None,
                "motivo": "sem repositorio git (arquivo gravado, sem commit)"}
    raiz = os.path.realpath(raiz)
    alvos = [os.path.relpath(os.path.realpath(caminho), raiz)]
    log_limpo = _git(raiz, "diff", "--quiet", "--", "log.md").returncode == 0
    log = (_registrar_log(raiz, candidato_id or os.path.basename(alvos[0]), resumo_log)
           if resumo_log else None)
    if log is not None and log_limpo:
        alvos.append(os.path.relpath(os.path.realpath(log), raiz))
    add = _git(raiz, "add", "--", *alvos)
    if add.returncode != 0:
        raise RuntimeError(f"git add falhou: {add.stderr.strip()[:300]}")
    commit = _git(raiz, "commit", "-m", mensagem, "--", *alvos,
                  antes=_identidade(raiz))
    if commit.returncode != 0:
        raise RuntimeError(f"git commit falhou: {commit.stderr.strip()[:300]}")
    sha = _git(raiz, "rev-parse", "HEAD").stdout.strip()
    return {"commitado": True, "sha": sha or None, "motivo": None,
            "arquivos": alvos}


# --- fluxo --------------------------------------------------------------------

def _mensagem(candidato: Candidato, juizo: dict) -> str:
    return (f"[hermes] status proximo: {candidato.id.upper()} (auto proximo, "
            f"{juizo.get('regens', 0)} reescrita(s))")


def _resumo_log(candidato: Candidato, juizo: dict, anterior_info: dict) -> str:
    return (f"{candidato.id} marcado proximo pelo auto proximo depois de "
            f"{juizo.get('regens', 0)} reescrita(s); roteiro aprovado nos tres "
            f"juizes e gravado na secao dos gates; anterior: "
            f"{anterior_info.get('fonte') or 'sem arquivo'}; nada publicado")


def rodar(pasta: str | None = None, *, dry_run: bool = False,
          max_reescritas: int = MAX_REESCRITAS_PADRAO,
          completar: Callable[[list[dict]], str] | None = None,
          pastas: list[str] | None = None, out: str | None = None,
          commit: bool = True,
          aviso: Callable[[str], None] | None = None) -> dict:
    """Escolhe, julga, aprova e marca `proximo` — sem publicar nada.

    Devolve o relatorio. Sem candidato (ou com `DRAMAMUSE_AUTO_PROXIMO=0`)
    devolve `ok=False` e o motivo (`sem candidato` / `desligado`): o job segue o
    caminho de hoje (PULADO). Em `dry_run` devolve `dry_run=True` e nao chama
    modelo nenhum. Candidato reprovado levanta `FalhaAuto` sem ter escrito nada.
    """
    dizer = aviso or (lambda msg: print(msg, file=sys.stderr, flush=True))
    if not ligado():
        return {"ok": False, "motivo": "desligado", "id": None, "numero": None,
                "fonte": None, "dry_run": dry_run, "regens": 0, "commit": None,
                "det": None, "ligacao": None, "llm": None,
                "anterior": None, "caminho": None}
    pasta = pasta or temporada.pasta_temporada()
    out = pasta_out(out)
    try:
        candidato = escolher(pasta, pastas=pastas, out=out)
    except temporada.Recusa as exc:
        raise RecusaAuto(f"temporada ilegivel: {exc}") from exc
    if candidato is None:
        return {"ok": False, "motivo": "sem candidato", "id": None, "numero": None,
                "fonte": None, "dry_run": dry_run, "regens": 0, "commit": None,
                "det": None, "ligacao": None, "llm": None,
                "anterior": None, "caminho": None}
    if dry_run:
        dizer(f"auto proximo: escolheria {candidato.id} "
              f"(roteiro: {candidato.fonte}); dry-run, sem LLM, sem escrita")
        return {"ok": True, "motivo": None, "id": candidato.id,
                "numero": candidato.numero, "fonte": candidato.fonte,
                "dry_run": True, "regens": 0, "commit": None, "det": None,
                "ligacao": None, "llm": None, "anterior": None,
                "caminho": candidato.episodio.caminho}

    anterior_info = anterior(temporada.ler_temporada(pasta), candidato.numero, out)
    aprovado = aprovado_no_segundo_cerebro(candidato.episodio.texto)
    if aprovado:
        dizer(f"auto proximo: {candidato.id} aprovado no segundo-cerebro: "
              "pulando reescrita e gates de texto")
        juizo = {"pass": True, "roteiro": candidato.roteiro, "regens": 0,
                 "fonte": FONTE_APROVADO}
    else:
        ficha = _ficha(candidato.numero)
        if jr.completar_escolhas(candidato.roteiro, candidato.numero, ficha):
            dizer("auto proximo: escolhas_criativas completadas da fabrica "
                  "(texto identico, nenhuma fala mudou)")
        dizer(f"auto proximo: {candidato.id} ({candidato.fonte}); anterior: "
              f"{anterior_info.get('fonte') or 'sem arquivo'}")
        juizo = jr.aprovar(
            candidato.roteiro, anterior_texto=str(anterior_info.get("texto") or ""),
            anterior_roteiro=anterior_info.get("roteiro"),
            seguinte=None, aceitos=[], ficha=ficha, numero=candidato.numero,
            max_reescritas=max_reescritas, completar=completar,
            aviso=lambda i, total: dizer(
                f"auto proximo: reescrevendo {candidato.id} ({i}/{total})"))
    if not juizo["pass"]:
        raise FalhaAuto(candidato.id, juizo, max_reescritas)

    roteiro = juizo["roteiro"]
    if not isinstance(roteiro, dict):
        raise RecusaAuto(f"{candidato.id}: juizo sem roteiro")
    try:
        novo_texto = candidato.episodio.texto
        if not aprovado:
            roteiro["aprovado_pelos_gates"] = True
            novo_texto = fabrica.substituir_secao_gates(novo_texto, roteiro)
        novo_texto = temporada.marcar_proximo(novo_texto, candidato.id)
    except (temporada.Recusa, fabrica.RecusaFabrica) as exc:
        raise RecusaAuto(f"{candidato.id}: nao consegui escrever o arquivo: {exc}") from exc
    _gravar(candidato.episodio.caminho, novo_texto)
    info_commit: dict = {"commitado": False, "sha": None, "motivo": "commit desligado"}
    if commit:
        try:
            info_commit = commitar(
                candidato.episodio.caminho, _mensagem(candidato, juizo),
                candidato_id=candidato.id,
                resumo_log=_resumo_log(candidato, juizo, anterior_info))
        except RuntimeError as exc:
            raise RecusaAuto(
                f"{candidato.id}: arquivo ja marcado proximo, mas o commit no "
                f"cerebro falhou ({exc}); confira o repo antes de gerar") from exc
    dizer(f"auto proximo: {candidato.id} aprovado e marcado proximo"
          + (f" (commit {info_commit['sha'][:8]})" if info_commit.get("sha") else
             f" ({info_commit.get('motivo')})"))
    return {"ok": True, "motivo": None, "id": candidato.id,
            "numero": candidato.numero, "fonte": candidato.fonte,
            "dry_run": False, "regens": juizo["regens"], "commit": info_commit,
            "det": juizo.get("det"), "ligacao": juizo.get("ligacao"), "llm": juizo.get("llm"),
            "anterior": anterior_info.get("fonte"),
            "caminho": candidato.episodio.caminho}
