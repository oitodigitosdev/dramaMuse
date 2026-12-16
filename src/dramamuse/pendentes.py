"""Agenda um avulso aprovado que ficou pendente em turnos anteriores.

O job de cada turno trata o episodio do dia; um avulso de dias anteriores que
reprovou na epoca e depois passa (porque o verificador ou o gerador foi
corrigido) ficaria parado para sempre. Depois do episodio do turno, o job chama
este modulo: ele tenta no maximo UM pendente por turno, do mais recente para o
mais antigo.

Candidato (`out/avulso-AAAA-MM-DD-(manha|noite)`):

- data nos ultimos `DRAMAMUSE_PENDENTES_DIAS` dias (padrao 7), hoje incluso;
- `short.mp4` no disco;
- sem `publicacao.json`/`publicacao-tentativa.json`: qualquer destino em
  qualquer estado (preparado, tentando, agendado, no ar, retirado, incerto) ja
  tem historico e o Buffer nao pode ser tocado de novo; journal ilegivel tambem
  pula (na duvida, pula);
- fora de `--exceto` (o episodio do proprio turno), de pasta iniciada por `.` e
  dos congelados (E11-E16); episodio com `espera_marcos.json` (segurado para o
  Marcos liberar) ou `recusado_marcos.json` tambem nao e candidato e nao reavisa.

Se o `verificacao.json` vigente ja esta aprovado para o `short.mp4` atual
(`artifacts.verified`, o mesmo vinculo que `auto_agendar` exige), agenda direto.
Senao roda a mesma verificacao local da CLI `--verificar` (sem TTS, imagem, LLM
ou Jev, sem tocar em `roteiro.json`), ate `DRAMAMUSE_PENDENTES_MAX_VERIFICAR`
reverificacoes por turno (padrao 3, so contando verificacoes que rodaram sem
cache), e, se aprovar, agenda pelo mesmo caminho do job (`auto_agendar.agendar`).
A primeira agenda para o turno ou para no primeiro `dia_ocupado`.

So age com `DRAMAMUSE_AUTO_AGENDAR=1`; com `DRAMAMUSE_EN_DRY=1` nao verifica nem
agenda. Falha de um pendente nunca muda o codigo de saida do turno: este modulo
imprime uma linha `PENDENTE: ...` e devolve 0.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from . import artifacts, auto_agendar, congelados, publicar, utils

VARIAVEL_DIAS = "DRAMAMUSE_PENDENTES_DIAS"
VARIAVEL_MAX_VERIFICAR = "DRAMAMUSE_PENDENTES_MAX_VERIFICAR"
VARIAVEL_DRY = "DRAMAMUSE_EN_DRY"
DIAS_PADRAO = 7
MAX_VERIFICAR_PADRAO = 3
_NOME = re.compile(r"^avulso-(\d{4}-\d{2}-\d{2})-(manha|noite)$")


@dataclass(frozen=True)
class Resultado:
    """O que o pendentes fez com um candidato (vira uma linha `PENDENTE:`)."""

    id: str
    estado: str  # agendado | reprovado | pulado | falha
    detalhe: str = ""


def dias() -> int:
    """Janela em dias (`DRAMAMUSE_PENDENTES_DIAS`); valor invalido usa o padrao."""
    bruto = (os.environ.get(VARIAVEL_DIAS) or "").strip()
    if not bruto:
        return DIAS_PADRAO
    try:
        valor = int(bruto)
    except ValueError:
        return DIAS_PADRAO
    return valor if valor >= 0 else DIAS_PADRAO


def max_verificar() -> int:
    """Teto de reverificacoes por turno (`DRAMAMUSE_PENDENTES_MAX_VERIFICAR`, padrao 3)."""
    bruto = (os.environ.get(VARIAVEL_MAX_VERIFICAR) or "").strip()
    if not bruto:
        return MAX_VERIFICAR_PADRAO
    try:
        valor = int(bruto)
    except ValueError:
        return MAX_VERIFICAR_PADRAO
    return valor if valor >= 0 else MAX_VERIFICAR_PADRAO


def _agora() -> datetime:
    return datetime.now(publicar.FUSO_PADRAO)


def _hoje() -> date:
    return _agora().date()


def _sem_publicacao(pasta: Path) -> bool:
    """True so quando nao ha nenhum journal de publicacao legivel na pasta.

    O `estado_publicacao` cobre o journal v2 e o legado (`incerto`); journal
    ilegivel levanta e a pasta e pulada, porque na duvida nao se mexe no Buffer.
    """
    if (pasta / "publicacao-tentativa.json").exists():
        return False
    try:
        return publicar.estado_publicacao(str(pasta)) is None
    except (RuntimeError, ValueError, OSError):
        return False


def candidatos(out: str | os.PathLike[str], *, exceto: str | None = None,
               hoje: date | None = None, janela: int | None = None) -> list[Path]:
    """Pastas avulsas pendentes, da mais recente para a mais antiga."""
    raiz = Path(out)
    hoje = hoje or _hoje()
    janela = dias() if janela is None else janela
    excluido = Path(exceto).name if exceto else None
    try:
        entradas = sorted(raiz.iterdir())
    except OSError:
        return []
    achados: list[tuple[date, int, Path]] = []
    for pasta in entradas:
        nome = pasta.name
        achado = _NOME.fullmatch(nome)
        if achado is None or nome.startswith(".") or not pasta.is_dir():
            continue
        if excluido is not None and nome == excluido:
            continue
        try:
            dia = date.fromisoformat(achado.group(1))
        except ValueError:
            continue
        idade = (hoje - dia).days
        if idade < 0 or idade > janela:
            continue
        if congelados.eh_congelado(nome):
            continue
        if not (pasta / "short.mp4").is_file():
            continue
        # Esperando o Marcos ou recusado por ele: nao e candidato de novo.
        if ((pasta / auto_agendar.ARQUIVO_ESPERA).exists()
                or (pasta / auto_agendar.ARQUIVO_RECUSA).exists()):
            continue
        if not _sem_publicacao(pasta):
            continue
        # No mesmo dia, a noite (21:00) e mais recente que a manha (08:30).
        achados.append((dia, 1 if achado.group(2) == "noite" else 0, pasta))
    achados.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [pasta for _, _, pasta in achados]


def _aprovado(pasta: Path) -> bool:
    """Recibo aprovado e vigente para o `short.mp4` atual (mesmo vinculo do job)."""
    try:
        artifacts.verified(pasta)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        # Qualquer recibo invalido exige o --verificar antes de agendar.
        return False
    return True


def _verificar_episodio(pasta: str) -> dict:
    """A mesma verificacao local e gratuita da CLI `--verificar`."""
    from . import verificar
    return verificar.verificar(pasta)


def _motivos(rel: dict) -> str:
    motivos = [str(m) for m in rel.get("motivos") or [] if str(m).strip()]
    return "; ".join(motivos[:2])


def processar(out: str | None = None, *, exceto: str | None = None,
              hoje: date | None = None, agora: datetime | None = None,
              agendar_fn: Callable[..., dict] | None = None,
              verificar_fn: Callable[[str], dict] | None = None) -> list[Resultado]:
    """Tenta agendar no maximo um pendente; nunca levanta pelo candidato.

    `agendar_fn` e `verificar_fn` existem para os testes; em producao sao
    `auto_agendar.agendar` e `verificar.verificar`, os mesmos do job.
    """
    if (os.environ.get(VARIAVEL_DRY) or "").strip() == "1":
        return []
    if not auto_agendar.ligado():
        return []
    out = out or auto_agendar.pasta_out()
    agora = _agora() if agora is None else agora
    agendar_fn = agendar_fn or auto_agendar.agendar
    verificar_fn = verificar_fn or _verificar_episodio
    limite_verificar = max_verificar()
    verificacoes = 0
    resultados: list[Resultado] = []
    for pasta in candidatos(out, exceto=exceto, hoje=hoje):
        ident = pasta.name
        if not _aprovado(pasta):
            if verificacoes >= limite_verificar:
                break
            verificacoes += 1
            try:
                rel = verificar_fn(str(pasta))
            except Exception as exc:
                # Episodio corrompido/incompleto nao bloqueia pendentes mais antigos.
                resultados.append(Resultado(
                    ident, "falha",
                    utils.redigir(f"{type(exc).__name__}: {exc}")))
                continue
            if not rel.get("ok"):
                resultados.append(Resultado(ident, "reprovado", _motivos(rel)))
                continue
        try:
            agenda = agendar_fn(str(pasta), agora=agora, out=out)
            if agenda.get("ok"):
                resultados.append(Resultado(ident, "agendado",
                                            str(agenda.get("agendar") or "")))
                break
            resultados.append(Resultado(ident, "pulado",
                                        str(agenda.get("motivo") or "desligado")))
            if (agenda.get("esperando")
                    or agenda.get("motivo") == auto_agendar.MOTIVO_DIA_OCUPADO):
                break
        except auto_agendar.RecusaAgenda as exc:
            # Congelado/historico/sem id: este candidato nao serve, tenta o proximo.
            resultados.append(Resultado(ident, "pulado", utils.redigir(str(exc))))
        except Exception as exc:  # falha do Buffer/host: para e espera o proximo turno
            resultados.append(Resultado(
                ident, "falha",
                utils.redigir(f"{type(exc).__name__}: {exc}")))
            break
    return resultados


def _linha(resultado: Resultado) -> str:
    if resultado.estado == "agendado":
        return f"PENDENTE: {resultado.id} agendado {resultado.detalhe}".rstrip()
    if resultado.estado == "reprovado":
        motivo = f": {resultado.detalhe}" if resultado.detalhe else ""
        return f"PENDENTE: {resultado.id} reprovado no --verificar{motivo}; nada agendado"
    if resultado.estado == "pulado":
        motivo = f": {resultado.detalhe}" if resultado.detalhe else ""
        return f"PENDENTE: {resultado.id} pulado{motivo}"
    return f"PENDENTE: {resultado.id} falha: {resultado.detalhe}; nada agendado"


def main(argv: list[str] | None = None) -> int:
    utils.carregar_dotenv()  # mesma origem de chaves da CLI (job roda com cwd em DRAMAMUSE_DADOS)
    ap = argparse.ArgumentParser(
        description="agenda no maximo um avulso aprovado que ficou pendente em turnos "
                    "anteriores (sem gerar, sem TTS/imagem/LLM)")
    ap.add_argument("out", nargs="?", default=None,
                    help="pasta de saida com os episodios (padrao DRAMAMUSE_DADOS/out)")
    ap.add_argument("--exceto", default=None,
                    help="id ou pasta do episodio do turno; ele nao entra nos pendentes")
    args = ap.parse_args(argv)
    try:
        resultados = processar(args.out, exceto=args.exceto)
    except Exception as exc:  # o job nunca muda o rc por causa do pendentes
        detalhe = utils.redigir(f"{type(exc).__name__}: {exc}")
        print(f"PENDENTE: falha ao procurar pendentes: {detalhe}", flush=True)
        return 0
    for resultado in resultados:
        print(_linha(resultado), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
