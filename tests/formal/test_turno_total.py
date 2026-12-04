"""Prova de que `turno.decidir` é total: journal corrompido vira uma linha `FALHA`.

O job roda `SEL=$("$PY" -m dramamuse.turno "$EP")`; uma exceção crua do
`publicar.estado_publicacao` vira traceback no cron sem dizer qual arquivo nem o
que fazer. Aqui materializamos um journal válido por `Resumo` (a mesma forma do
`test_modelo_turno`) e corrompemos de todas as maneiras conhecidas: `decidir`
devolve uma decisão, nunca levanta.
"""
from __future__ import annotations

import inspect
import json
import os
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from dramamuse import journal_publicacao, publicar, turno
from dramamuse.journal_publicacao import RESUMOS
from formal.test_modelo_turno import _journal_dados

IDENT = "avulso-2026-12-02-noite"
MIN_CORRUPCOES = 200
DIRETIVA_MANUAL = "confira o arquivo à mão"


@dataclass(frozen=True)
class Corrupcao:
    nome: str
    esperado: str  # "journal" (FALHA com o arquivo), "falha" (FALHA) ou "livre"
    aplicar: Callable[[Path, str], None]
    arquivo: str = "publicacao.json"
    nomeia_na_causa: bool = False


def _escrever(pasta: Path, conteudo: str | bytes) -> None:
    destino = pasta / "publicacao.json"
    if destino.is_symlink() or destino.exists():
        destino.unlink()
    if isinstance(conteudo, bytes):
        destino.write_bytes(conteudo)
    else:
        destino.write_text(conteudo, encoding="utf-8")


def _journal_valido(pasta: Path, resumo: str) -> str:
    pasta.mkdir(parents=True, exist_ok=True)
    journal = journal_publicacao.Journal(pasta)
    journal.data = _journal_dados(resumo)
    journal.save()
    return (pasta / "publicacao.json").read_text(encoding="utf-8")


def _aplicar(pasta: Path, texto: str, corrupcao: Corrupcao) -> None:
    for nome in ("publicacao.json", "publicacao-tentativa.json", "publicacao-valida.json"):
        alvo = pasta / nome
        if alvo.is_symlink() or alvo.exists():
            alvo.unlink()
    (pasta / "publicacao.json").write_text(texto, encoding="utf-8")
    corrupcao.aplicar(pasta, texto)


def _symlink(pasta: Path, texto: str) -> None:
    alvo = pasta / "publicacao-valida.json"
    alvo.write_text(texto, encoding="utf-8")
    _escrever(pasta, "")
    (pasta / "publicacao.json").unlink()
    os.symlink(alvo, pasta / "publicacao.json")


def _marker(pasta: Path, texto: str) -> None:
    _escrever(pasta, texto)
    (pasta / "publicacao-tentativa.json").write_text('{"destinations": {}}', encoding="utf-8")


def _escrever_marker(pasta: Path, conteudo: str, *, com_journal: bool) -> None:
    if not com_journal:
        (pasta / "publicacao.json").unlink()
    (pasta / "publicacao-tentativa.json").write_text(conteudo, encoding="utf-8")


def _marker_symlink_quebrado(pasta: Path, *, com_journal: bool) -> None:
    if not com_journal:
        (pasta / "publicacao.json").unlink()
    os.symlink(pasta / "alvo-inexistente.json", pasta / "publicacao-tentativa.json")


def corrupcoes(texto: str, dados: dict) -> list[Corrupcao]:
    """Corrupções determinísticas do `publicacao.json` válido de um `Resumo`."""
    casos: list[Corrupcao] = []

    def caso(nome: str, conteudo: str | bytes, esperado: str = "journal") -> None:
        casos.append(Corrupcao(nome, esperado,
                               lambda pasta, _texto, c=conteudo: _escrever(pasta, c)))

    caso("vazio", "")
    for posicao in sorted({len(texto) // 5, len(texto) // 3, len(texto) // 2,
                           2 * len(texto) // 3, len(texto) - 2, len(texto) - 1}):
        caso(f"truncado_{posicao}", texto[:posicao])
    caso("bytes_invalidos", b'\xff\xfe\x00{"schema_version": 2}\n')
    caso("lista", "[]")
    casos.append(Corrupcao("nulo", "journal",
                           lambda pasta, _texto: _escrever(pasta, "null"),
                           nomeia_na_causa=True))
    # `{}` é lido como journal legado: `estado_publicacao` devolve "incerto".
    caso("objeto_vazio", "{}", "falha")
    casos.append(Corrupcao("symlink", "journal", _symlink))
    for valor in ("publicado", "", None, 1, "NO_AR", ["preparado"], {"x": 1}):
        caso(f"resumo_{valor!r}", json.dumps({**dados, "resumo": valor}))
    casos.append(Corrupcao("marker_junto", "journal", _marker))
    for sufixo, com_journal in (("com_journal", True), ("sem_journal", False)):
        for nome_m, conteudo_m in (("nulo", "null"), ("lista", "[]")):
            casos.append(Corrupcao(
                f"marker_{nome_m}_{sufixo}", "journal",
                lambda pasta, _texto, c=conteudo_m, cj=com_journal: _escrever_marker(
                    pasta, c, com_journal=cj),
                arquivo="publicacao-tentativa.json",
                nomeia_na_causa=True,
            ))
        casos.append(Corrupcao(
            f"marker_symlink_quebrado_{sufixo}", "journal",
            lambda pasta, _texto, cj=com_journal: _marker_symlink_quebrado(
                pasta, com_journal=cj),
            arquivo="publicacao-tentativa.json",
            nomeia_na_causa=True,
        ))
    for chave in dados:
        restante = dict(dados)
        del restante[chave]
        esperado = "falha" if chave == "schema_version" else (
            "journal" if chave in {"revisao", "operacoes", "resumo"} else "livre")
        caso(f"sem_{chave}", json.dumps(restante), esperado)
    tipos_errados = {"schema_version": "2", "revisao": "0", "operacoes": [],
                     "short_sha256": 1, "posts": [], "estado": "x"}
    for chave, valor in tipos_errados.items():
        esperado = "journal" if chave in {"schema_version", "revisao", "operacoes"} else "livre"
        caso(f"tipo_{chave}", json.dumps({**dados, chave: valor}), esperado)
    return casos


def _justificativa(pasta: Path) -> str | None:
    """`resumo` válido que sobrou no disco, se o arquivo ainda é um objeto JSON."""
    try:
        valor = json.loads((pasta / "publicacao.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(valor, dict):
        return None
    resumo = valor.get("resumo")
    return resumo if isinstance(resumo, str) and resumo in RESUMOS else None


def test_decidir_nunca_levanta_com_journal_corrompido(tmp_path):
    total = 0
    por_journal = 0
    for resumo in sorted(RESUMOS):
        pasta = tmp_path / resumo / "out" / IDENT
        texto = _journal_valido(pasta, resumo)
        for corrupcao in corrupcoes(texto, json.loads(texto)):
            _aplicar(pasta, texto, corrupcao)
            decisao = turno.decidir(pasta)  # a propriedade: nunca levanta
            total += 1
            if decisao.acao is turno.Acao.FALHA:
                assert decisao.motivo.startswith("FALHA: "), decisao.motivo
                assert "\n" not in decisao.motivo, (resumo, corrupcao.nome, decisao.motivo)
            if corrupcao.esperado in {"journal", "falha"}:
                assert decisao.acao is turno.Acao.FALHA, (
                    f"{resumo}/{corrupcao.nome}: devia ser FALHA, veio "
                    f"{decisao.acao.value} ({decisao.motivo})")
            if corrupcao.esperado == "journal":
                por_journal += 1
                assert corrupcao.arquivo in decisao.motivo, (resumo, corrupcao.nome,
                                                             corrupcao.arquivo, decisao.motivo)
                assert DIRETIVA_MANUAL in decisao.motivo, (resumo, corrupcao.nome,
                                                           decisao.motivo)
                with pytest.raises(RuntimeError) as erro:
                    publicar.estado_publicacao(str(pasta))
                causa = " ".join(str(erro.value).split())
                if corrupcao.nomeia_na_causa:
                    assert corrupcao.arquivo in causa, (resumo, corrupcao.nome,
                                                        corrupcao.arquivo, causa)
                assert causa in decisao.motivo, (resumo, corrupcao.nome, causa,
                                                 decisao.motivo)
            elif corrupcao.esperado == "livre":
                esperado = _justificativa(pasta)
                assert esperado is not None, (
                    f"{resumo}/{corrupcao.nome}: caso 'livre' sem resumo válido no disco")
                assert decisao == turno.por_resumo(esperado), (
                    f"{resumo}/{corrupcao.nome}: o journal ainda justifica "
                    f"{esperado!r}; veio {decisao.acao.value} ({decisao.motivo})")
    assert total >= MIN_CORRUPCOES, f"só {total} corrupções; gere mais"
    print(f"\n{total} corrupções do journal, {por_journal} viram FALHA com o arquivo no motivo")


def _mutante(modulo, nome: str, trocas: list[tuple[str, str]]):
    """Reexecuta a função REAL com um trecho trocado (a forma anterior do fix)."""
    fonte = textwrap.dedent(inspect.getsource(getattr(modulo, nome)))
    for antigo, novo in trocas:
        assert fonte.count(antigo) == 1, (
            f"forma de {modulo.__name__}.{nome} mudou; sincronize a mutação: {antigo!r}")
        fonte = fonte.replace(antigo, novo)
    namespace = dict(modulo.__dict__)
    exec(compile(fonte, f"<{nome}-mutante>", "exec"), namespace)
    return namespace[nome]


def test_mutacao_decidir_parcial(tmp_path):
    """Sem o `except` do journal, `decidir` volta a levantar e o teste acima pega."""
    parcial = _mutante(turno, "decidir", [(
        "    except (RuntimeError, ValueError, OSError) as erro:",
        "    except (KeyboardInterrupt, SystemExit) as erro:")])
    pasta = tmp_path / "out" / IDENT
    texto = _journal_valido(pasta, "preparado")
    journal = [caso for caso in corrupcoes(texto, json.loads(texto))
               if caso.esperado == "journal"]
    assert journal, "nenhuma corrupção de journal para a mutação"
    for corrupcao in journal:
        _aplicar(pasta, texto, corrupcao)
        assert turno.decidir(pasta).acao is turno.Acao.FALHA
        with pytest.raises(RuntimeError):
            parcial(pasta)
