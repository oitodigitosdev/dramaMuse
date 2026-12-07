"""Regras do /correct: cada teste trava um erro que agentes repetiram."""
from __future__ import annotations

import ast
import glob
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from dramamuse.artifacts import DONOS, FIXED, validar_credito_texto

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("sidecar", sorted(glob.glob(os.path.join(RAIZ, "musica", "*.credito.txt"))))
def test_credito_da_biblioteca_no_formato_validado(sidecar):
    # 10/10 e 12/10: credito sem fonte / em PT so reprovou na hora de gerar o E14.
    texto = open(sidecar, encoding="utf-8").read().strip()
    try:
        validar_credito_texto(texto)
    except RuntimeError as exc:
        pytest.fail(f"{os.path.basename(sidecar)}: {exc}. Use o formato de tests/conftest.py::CRED_PADRAO: "
                    "'<Faixa> — Kevin MacLeod (incompetech.com)' (autoria só depois do "
                    "travessão) + 'Licensed under Creative Commons: By Attribution 4.0 License'.")


NOME_ANTIGO = re.compile(r"brazilian[\s_-]*night|night[\s_-]*road[\s_-]*tapes", re.I)


def test_regex_nome_antigo_cobre_separadores_sem_falso_positivo():
    for texto in (
        "The Night Road Tapes",
        "#TheNightRoadTapes",
        "night_road_tapes",
        "night-road-tapes",
        "The Brazilian Night",
        "@thebraziliannight",
        "brazilian_night",
        "brazilian-night",
    ):
        assert NOME_ANTIGO.search(texto), f"esperava casar {texto!r}"
    for texto in (
        "Legends in Ink",
        "night road",
        "old tapes",
        "tapes",
        "brazilian folklore",
    ):
        assert not NOME_ANTIGO.search(texto), f"falso positivo em {texto!r}"


def test_codigo_nao_usa_nome_antigo_do_canal():
    # S01 usou "The Brazilian Night" (E12) e "The Night Road Tapes" (S01); o codigo
    # vivo usa so capa.SERIE_PADRAO.
    achados = []
    for caminho in glob.glob(os.path.join(RAIZ, "src", "**", "*.py"), recursive=True):
        if not os.path.isfile(caminho):
            continue
        rel = os.path.relpath(caminho, RAIZ).replace(os.sep, "/")
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            if NOME_ANTIGO.search(f.read()):
                achados.append(rel)
    for caminho in glob.glob(os.path.join(RAIZ, "scripts", "*")):
        if not os.path.isfile(caminho):
            continue
        rel = os.path.relpath(caminho, RAIZ).replace(os.sep, "/")
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            if NOME_ANTIGO.search(f.read()):
                achados.append(rel)
    assert not achados, (f"nome antigo do canal em {achados}: use capa.SERIE_PADRAO "
                         "('Legends in Ink')")


def test_agentes_documentam_staging_e_main():
    agents = open(os.path.join(RAIZ, "AGENTS.md"), encoding="utf-8").read()
    assert "staging" in agents and "main" in agents


def test_cli_recusa_dry_run_com_publicar(tmp_path, monkeypatch):
    from dramamuse import cli
    ep = tmp_path / "ep"
    ep.mkdir()
    (ep / "short.mp4").write_bytes(b"fake")
    chamou = []
    monkeypatch.setattr("dramamuse.publicar.publicar_episodio", lambda *a, **kw: chamou.append(1))
    monkeypatch.setattr("sys.argv", ["dramamuse", "--dry-run", "--publicar", "--episodio", str(ep)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code != 0 and not chamou


def test_carregar_dotenv_respeita_no_dotenv(tmp_path, monkeypatch):
    from dramamuse.utils import carregar_dotenv
    env_file = tmp_path / ".env"
    env_file.write_text("DRAMAMUSE_TESTE_SEGREDO=vazou\n", encoding="utf-8")
    monkeypatch.delenv("DRAMAMUSE_TESTE_SEGREDO", raising=False)
    monkeypatch.setenv("DRAMAMUSE_NO_DOTENV", "1")
    assert carregar_dotenv(str(env_file)) is None
    assert "DRAMAMUSE_TESTE_SEGREDO" not in os.environ


def test_sem_segredos_ou_env_versionados():
    import subprocess
    arquivos = subprocess.check_output(["git", "-C", RAIZ, "ls-files"], text=True).splitlines()
    proibidos = [
        f for f in arquivos
        if (os.path.basename(f).startswith(".env") and os.path.basename(f) != ".env.example")
        or f.endswith(".key") or os.path.basename(f) == "chaves"
    ]
    assert not proibidos, f"arquivos sensiveis versionados: {proibidos}"


def test_docs_ativos_nao_contradizem_contrato():
    obsoletos = (re.compile(r"61\s*[-–]\s*95\s*s", re.I), re.compile(r"106\s*[-–]\s*230"),
                 re.compile(r"brazilian\s+night", re.I), re.compile(r"video-url.*pula\s+o\s+upload", re.I))
    for nome in ("AGENTS.md", "README.md"):
        texto = open(os.path.join(RAIZ, nome), encoding="utf-8").read()
        for pat in obsoletos:
            assert not pat.search(texto), f"{nome} contem trecho obsoleto ({pat.pattern})"


# --- Lint do turno diario: a decisao mora em dramamuse.turno ----------------
#
# Erros que este lint trava: `85685c4` (no_ar caia em FALHA), `4c897b1`
# (preparado caia em FALHA), `8e51c3a` (retirado caia em FALHA), `eab4f72`
# (short.mp4 com verificacao vencida regerava) e o fantasma `PUBLICACAO_PUBLICADO`.

def _case_do_turno(texto: str) -> set[str]:
    """Rotulos do unico `case` de nivel superior cujo padrao e uma acao do turno."""
    bloco = re.search(r'^case "\$ACAO" in\n(.*?)^esac$', texto, re.S | re.M)
    assert bloco, ('scripts/dramamuse-job-en.sh: case "$ACAO" não encontrado; '
                   'a decisão mora em dramamuse.turno.decidir')
    rotulos: set[str] = set()
    for linha in bloco.group(1).splitlines():
        achado = re.match(r"    ([A-Z_]+(?:\|[A-Z_]+)*)\)", linha)
        if achado:
            rotulos.update(achado.group(1).split("|"))
    return rotulos


def test_case_do_turno_cobre_exatamente_turno_acao():
    from dramamuse import turno

    texto = open(os.path.join(RAIZ, "scripts", "dramamuse-job-en.sh"),
                 encoding="utf-8").read()
    rotulos = _case_do_turno(texto)
    esperado = {acao.value for acao in turno.Acao}
    assert rotulos == esperado, (
        "scripts/dramamuse-job-en.sh: o case do turno deve ter um ramo por "
        f"turno.Acao (falta {sorted(esperado - rotulos)} / "
        f"sobra {sorted(rotulos - esperado)}); a decisão mora em "
        "dramamuse.turno.decidir")


def test_job_nao_decide_resumo_no_shell():
    texto = open(os.path.join(RAIZ, "scripts", "dramamuse-job-en.sh"),
                 encoding="utf-8").read()
    for proibido in ("PUBLICACAO_", "publicacao.json", "estado_publicacao"):
        assert proibido not in texto, (
            f"scripts/dramamuse-job-en.sh não decide resumo de publicação no shell "
            f"(achado {proibido!r}); a tabela mora em dramamuse.turno.por_resumo")


# --- Lint AST de dono unico dos artefatos (artifacts.DONOS) -------------------
#
# Erros que este lint trava: a8fd7e2 (`_registrar_jev` regravou `post.md` e
# perdeu os creditos CC-BY da trilha) e 3c2f2a5/OIT-37 (o pipeline regravou uma
# copia velha de `manifesto.json` e apagou `cartela_final_s`). A fonte unica de
# quem pode gravar cada arquivo e `artifacts.DONOS`; a prova usa as fixtures em
# tests/fixtures/dono-artefatos/ (trecho minimo de cada bug historico).
# Limites conhecidos da analise estatica de uma passada: alias de `open`,
# caminho recebido pronto por parametro e `shutil.copy2(src, "<pasta>")`
# passando apenas o diretorio de destino.

_DESCONHECIDO = "*"
_MODOS_ESCRITA = frozenset("wax+")
_FLAGS_ESCRITA = frozenset({"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"})
_FUNCOES_JSON_ATOMICO = frozenset({"atomic_json", "_gravar_json_atomico", "_gravar_json"})
_FUNCOES_COPIA = frozenset({"copy", "copy2", "copyfile", "move"})


def _nome_chamada(func: ast.AST) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _nome_chamada(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _nome_final(call: ast.Call) -> str:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return ""


def _combinar(esquerda: set[str], direita: set[str], sep: str = "") -> set[str]:
    return {f"{a.rstrip('/')}{sep}{b.lstrip('/')}" for a in esquerda for b in direita}


def _juntar_partes(partes: list[set[str]], sep: str = "/") -> set[str]:
    if not partes:
        return {_DESCONHECIDO}
    acc = {""}
    for parte in partes:
        acc = _combinar(acc, parte, sep=sep)
    return acc


def _resolver_expr(node: ast.AST | None, env: dict[str, set[str]]) -> set[str]:
    """Caminhos possiveis de uma expressao; `*` marca o trecho que nao da para resolver."""
    if node is None:
        return {_DESCONHECIDO}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.Name):
        return set(env.get(node.id, {_DESCONHECIDO}))
    if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == "self"):
        return set(env.get(f"self.{node.attr}", {_DESCONHECIDO}))
    if isinstance(node, ast.JoinedStr):
        partes = []
        for parte in node.values:
            if isinstance(parte, ast.Constant) and isinstance(parte.value, str):
                partes.append({parte.value})
            elif isinstance(parte, ast.FormattedValue):
                partes.append(_resolver_expr(parte.value, env))
            else:
                partes.append({_DESCONHECIDO})
        return _juntar_partes(partes, sep="")
    if isinstance(node, ast.BinOp):
        esquerda = _resolver_expr(node.left, env)
        direita = _resolver_expr(node.right, env)
        if isinstance(node.op, ast.Div):
            return _combinar(esquerda, direita, sep="/")
        if isinstance(node.op, ast.Add):
            return _combinar(esquerda, direita)
        if isinstance(node.op, ast.Mod):
            saida = set()
            for formato in esquerda:
                saida.add(_DESCONHECIDO if formato == _DESCONHECIDO
                          else re.sub(r"%[-+0 #]*[\d.*]*[sdfr]", _DESCONHECIDO, formato))
            return saida or {_DESCONHECIDO}
        return {_DESCONHECIDO}
    if isinstance(node, ast.BoolOp):
        uniao: set[str] = set()
        for valor in node.values:
            uniao |= _resolver_expr(valor, env)
        return uniao or {_DESCONHECIDO}
    if isinstance(node, ast.IfExp):
        return _resolver_expr(node.body, env) | _resolver_expr(node.orelse, env)
    if isinstance(node, ast.Call):
        nome = _nome_chamada(node.func)
        final = _nome_final(node)
        if nome in ("os.path.join", "posixpath.join", "ntpath.join"):
            return _juntar_partes([_resolver_expr(arg, env) for arg in node.args])
        if final == "joinpath" and isinstance(node.func, ast.Attribute):
            partes = [_resolver_expr(node.func.value, env)]
            partes += [_resolver_expr(arg, env) for arg in node.args]
            return _juntar_partes(partes)
        if nome in ("Path", "pathlib.Path", "PurePath", "pathlib.PurePath"):
            if not node.args:
                return {_DESCONHECIDO}
            return _juntar_partes([_resolver_expr(arg, env) for arg in node.args])
        if nome in ("str", "os.fspath", "os.path.abspath", "os.path.realpath",
                    "os.path.normpath", "os.path.expanduser") and node.args:
            return _resolver_expr(node.args[0], env)
        if final == "with_name":
            alvo_nome = _arg_ou_kw(node, 0, "name")
            if alvo_nome is not None:
                return _combinar({_DESCONHECIDO}, _resolver_expr(alvo_nome, env), sep="/")
        if final == "format" and isinstance(node.func, ast.Attribute):
            saida = set()
            for base in _resolver_expr(node.func.value, env):
                saida.add(_DESCONHECIDO if base == _DESCONHECIDO
                          else re.sub(r"\{[^{}]*\}", _DESCONHECIDO, base))
            return saida or {_DESCONHECIDO}
    return {_DESCONHECIDO}


def _arg_ou_kw(call: ast.Call, pos: int, *nomes_kw: str) -> ast.AST | None:
    if len(call.args) > pos:
        return call.args[pos]
    for kw in call.keywords:
        if kw.arg in nomes_kw:
            return kw.value
    return None


def _eh_modo_escrita(call: ast.Call, env: dict[str, set[str]], modo_pos: int) -> str:
    """'sim' para modo de escrita, 'incerto' para variavel desconhecida, 'nao' para leitura."""
    modo = _arg_ou_kw(call, modo_pos, "mode")
    if modo is None:
        return "nao"
    valores = _resolver_expr(modo, env)
    if any(_MODOS_ESCRITA & set(m) for m in valores if m != _DESCONHECIDO):
        return "sim"
    return "incerto" if _DESCONHECIDO in valores else "nao"


def _tem_flag_escrita(node: ast.AST | None) -> bool:
    for sub in ast.walk(node) if node is not None else ():
        if isinstance(sub, ast.Attribute) and sub.attr in _FLAGS_ESCRITA:
            return True
        if isinstance(sub, ast.Name) and sub.id in _FLAGS_ESCRITA:
            return True
    return False


def _caminho_casa(caminho: str, artefato: str) -> bool:
    caminho = caminho.replace("\\", "/")
    padrao = re.escape(artefato).replace(r"\*", "[^/]*")
    return re.search(rf"(?:^|[/*]){padrao}$", caminho) is not None


def _artefatos_casados(caminhos: set[str]) -> list[str]:
    return [
        artefato for artefato in DONOS
        if any(_caminho_casa(caminho, artefato) for caminho in caminhos)
    ]


def _alvos_de_abertura(call: ast.Call, env: dict[str, set[str]]) -> tuple[set[str], str]:
    """Para chamadas open/.open, devolve (caminhos, 'sim'|'incerto'|'nao')."""
    func = call.func
    if isinstance(func, ast.Name) and func.id == "open":
        estado = _eh_modo_escrita(call, env, 1)
        if estado != "nao":
            return _resolver_expr(_arg_ou_kw(call, 0, "file", "filename"), env), estado
        return set(), "nao"

    if isinstance(func, ast.Attribute) and func.attr == "open":
        base = _nome_chamada(func.value)
        if base in ("Image", "PIL.Image"):
            return set(), "nao"
        if base in ("builtins", "io", "codecs"):
            estado = _eh_modo_escrita(call, env, 1)
            if estado != "nao":
                return _resolver_expr(_arg_ou_kw(call, 0, "file", "filename"), env), estado
            return set(), "nao"
        estado = _eh_modo_escrita(call, env, 0)
        if estado != "nao":
            return _resolver_expr(func.value, env), estado
    return set(), "nao"


def _alvos_do_handle(
    fp: ast.AST | None,
    env: dict[str, set[str]],
    handles_incertos: dict[str, set[str]],
) -> set[str]:
    if isinstance(fp, ast.Name):
        return set(handles_incertos.get(fp.id, ()))
    if isinstance(fp, ast.Call):
        alvos, estado = _alvos_de_abertura(fp, env)
        if estado == "incerto":
            return alvos
    return set()


def _extrair_alvos_gravacao(
    call: ast.Call,
    env: dict[str, set[str]],
    handles_incertos: dict[str, set[str]],
) -> set[str]:
    """Caminhos gravados diretamente por esta chamada (nao inclui handles incertos)."""
    func = call.func
    final = _nome_final(call)
    nome = _nome_chamada(func)

    alvos_abertura, estado = _alvos_de_abertura(call, env)
    if estado == "sim":
        return alvos_abertura
    if alvos_abertura:
        return set()

    if nome == "os.open":
        if _tem_flag_escrita(_arg_ou_kw(call, 1, "flags")):
            return _resolver_expr(_arg_ou_kw(call, 0, "path"), env)
        return set()

    if final in ("write_text", "write_bytes") and isinstance(func, ast.Attribute):
        return _resolver_expr(func.value, env)

    if final in _FUNCOES_JSON_ATOMICO:
        return _resolver_expr(_arg_ou_kw(call, 0, "path", "caminho", "destino"), env)

    if nome == "json.dump" or (isinstance(func, ast.Name) and func.id == "dump"):
        return _alvos_do_handle(_arg_ou_kw(call, 1, "fp"), env, handles_incertos)

    if final in ("write", "writelines") and isinstance(func, ast.Attribute):
        return _alvos_do_handle(func.value, env, handles_incertos)

    if nome in ("os.replace", "os.rename") or (isinstance(func, ast.Name) and func.id in ("replace", "rename")):
        destino = _arg_ou_kw(call, 1, "dst")
        if destino is not None:
            return _resolver_expr(destino, env)
        return set()

    if (
        (isinstance(func, ast.Attribute) and nome in ("shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.move"))
        or (isinstance(func, ast.Name) and func.id in _FUNCOES_COPIA)
    ):
        destino = _arg_ou_kw(call, 1, "dst")
        if destino is not None:
            return _resolver_expr(destino, env)
        return set()

    if final in ("replace", "rename") and isinstance(func, ast.Attribute) and len(call.args) <= 1:
        destino = _arg_ou_kw(call, 0, "target")
        if destino is not None and all(kw.arg == "target" for kw in call.keywords):
            return _resolver_expr(destino, env)

    if final == "save" and isinstance(func, ast.Attribute):
        destino = _arg_ou_kw(call, 0, "fp", "filepath")
        if destino is not None:
            return _resolver_expr(destino, env)

    return set()


def _modulo_do_arquivo(caminho: Path, raiz: Path) -> str:
    rel = caminho.relative_to(raiz).as_posix()
    if rel.startswith("src/dramamuse/"):
        rel = rel[len("src/dramamuse/"):]
    elif rel.startswith("src/"):
        rel = rel[len("src/"):]
    modulo = Path(rel).with_suffix("").as_posix().replace("/", ".")
    return modulo.removesuffix(".__init__")


class _AnalisadorDonos:
    def __init__(self, rel: str, modulo: str) -> None:
        self.rel = rel
        self.modulo = modulo
        self.classes: list[str] = []
        self.funcoes: list[str] = []
        self.violacoes: list[str] = []
        # Caminhos fixados em `self.<attr>` na classe corrente (ex.: Journal.path).
        self.atributos: dict[str, set[str]] = {}

    def _funcao_atual(self) -> tuple[str, str]:
        nome = ".".join([*self.classes, *self.funcoes]) or "<module>"
        return nome, f"{self.modulo}.{nome}"

    def _registrar_chamada(
        self,
        call: ast.Call,
        env: dict[str, set[str]],
        handles_incertos: dict[str, set[str]],
    ) -> None:
        alvos = _extrair_alvos_gravacao(call, env, handles_incertos)
        if alvos:
            func_label, qual = self._funcao_atual()
            for artefato in _artefatos_casados(alvos):
                donos = DONOS[artefato]
                if qual in donos:
                    continue
                if donos:
                    dica = f"use {' ou '.join(donos)}"
                else:
                    dica = "artefato legado sem gravador autorizado"
                self.violacoes.append(
                    f"{artefato} gravado em {self.rel}:{call.lineno} "
                    f"(funcao {func_label}); {dica} (artifacts.DONOS)")

    def _visitar_expr(
        self,
        node: ast.AST | None,
        env: dict[str, set[str]],
        handles_incertos: dict[str, set[str]],
    ) -> None:
        for sub in ast.walk(node) if node is not None else ():
            if isinstance(sub, ast.Call):
                self._registrar_chamada(sub, env, handles_incertos)

    def _atribuir(
        self,
        target: ast.AST,
        value: ast.AST | None,
        env: dict[str, set[str]],
        handles_incertos: dict[str, set[str]],
    ) -> None:
        if value is None:
            return
        if isinstance(target, ast.Name):
            env[target.id] = _resolver_expr(value, env)
            if isinstance(value, ast.Call):
                alvos, estado = _alvos_de_abertura(value, env)
                if estado == "incerto" and alvos:
                    handles_incertos[target.id] = alvos
                    return
            handles_incertos.pop(target.id, None)
        elif (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
              and target.value.id == "self"):
            self.atributos[target.attr] = _resolver_expr(value, env)
        elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
            for alvo, origem in zip(target.elts, value.elts, strict=False):
                self._atribuir(alvo, origem, env, handles_incertos)

    def visitar_bloco(
        self,
        stmts: list[ast.stmt],
        env: dict[str, set[str]],
        handles_incertos: dict[str, set[str]],
    ) -> None:
        for stmt in stmts:
            self._visitar_stmt(stmt, env, handles_incertos)

    def _visitar_stmt(
        self,
        stmt: ast.stmt,
        env: dict[str, set[str]],
        handles_incertos: dict[str, set[str]],
    ) -> None:
        if isinstance(stmt, ast.Assign):
            self._visitar_expr(stmt.value, env, handles_incertos)
            for target in stmt.targets:
                self._atribuir(target, stmt.value, env, handles_incertos)
            return

        if isinstance(stmt, ast.AnnAssign):
            self._visitar_expr(stmt.value, env, handles_incertos)
            self._atribuir(stmt.target, stmt.value, env, handles_incertos)
            return

        if isinstance(stmt, ast.AugAssign):
            self._visitar_expr(stmt.value, env, handles_incertos)
            if isinstance(stmt.target, ast.Name) and isinstance(stmt.op, ast.Add):
                env[stmt.target.id] = _combinar(
                    env.get(stmt.target.id, {_DESCONHECIDO}),
                    _resolver_expr(stmt.value, env),
                )
            return

        if isinstance(stmt, ast.ClassDef):
            for decorador in stmt.decorator_list:
                self._visitar_expr(decorador, env, handles_incertos)
            atributos_externos = self.atributos
            self.atributos = dict(atributos_externos)
            self.classes.append(stmt.name)
            try:
                self.visitar_bloco(stmt.body, env, handles_incertos)
            finally:
                self.classes.pop()
                self.atributos = atributos_externos
            return

        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorador in stmt.decorator_list:
                self._visitar_expr(decorador, env, handles_incertos)
            for default in [*stmt.args.defaults, *stmt.args.kw_defaults]:
                self._visitar_expr(default, env, handles_incertos)
            local_env = dict(env)
            for arg in (
                *stmt.args.posonlyargs,
                *stmt.args.args,
                *stmt.args.kwonlyargs,
                *(a for a in (stmt.args.vararg, stmt.args.kwarg) if a is not None),
            ):
                local_env.pop(arg.arg, None)
            for nome, caminhos in self.atributos.items():
                local_env[f"self.{nome}"] = set(caminhos)
            self.funcoes.append(stmt.name)
            try:
                self.visitar_bloco(stmt.body, local_env, {})
            finally:
                self.funcoes.pop()
            return

        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                self._visitar_expr(item.context_expr, env, handles_incertos)
                if isinstance(item.optional_vars, ast.Name) and isinstance(item.context_expr, ast.Call):
                    alvos, estado = _alvos_de_abertura(item.context_expr, env)
                    if estado == "incerto" and alvos:
                        handles_incertos[item.optional_vars.id] = alvos
            self.visitar_bloco(stmt.body, env, handles_incertos)
            return

        if isinstance(stmt, ast.If):
            self._visitar_expr(stmt.test, env, handles_incertos)
            env_sim = {k: set(v) for k, v in env.items()}
            handles_sim = {k: set(v) for k, v in handles_incertos.items()}
            self.visitar_bloco(stmt.body, env_sim, handles_sim)
            env_nao = {k: set(v) for k, v in env.items()}
            handles_nao = {k: set(v) for k, v in handles_incertos.items()}
            self.visitar_bloco(stmt.orelse, env_nao, handles_nao)
            for chave in set(env_sim) | set(env_nao):
                env[chave] = env_sim.get(chave, {_DESCONHECIDO}) | env_nao.get(chave, {_DESCONHECIDO})
            for chave in set(handles_sim) | set(handles_nao):
                handles_incertos[chave] = handles_sim.get(chave, set()) | handles_nao.get(chave, set())
            return

        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            self._visitar_expr(stmt.iter, env, handles_incertos)
            if isinstance(stmt.target, ast.Name):
                env[stmt.target.id] = {_DESCONHECIDO}
            self.visitar_bloco(stmt.body, env, handles_incertos)
            self.visitar_bloco(stmt.orelse, env, handles_incertos)
            return

        if isinstance(stmt, ast.While):
            self._visitar_expr(stmt.test, env, handles_incertos)
            self.visitar_bloco(stmt.body, env, handles_incertos)
            self.visitar_bloco(stmt.orelse, env, handles_incertos)
            return

        if isinstance(stmt, ast.Try):
            self.visitar_bloco(stmt.body, env, handles_incertos)
            for handler in stmt.handlers:
                self.visitar_bloco(handler.body, env, handles_incertos)
            self.visitar_bloco(stmt.orelse, env, handles_incertos)
            self.visitar_bloco(stmt.finalbody, env, handles_incertos)
            return

        # Expr/Return/Raise/Assert/Match: visita as chamadas da expressao.
        for _, valor in ast.iter_fields(stmt):
            if isinstance(valor, list):
                for item in valor:
                    if isinstance(item, ast.AST):
                        self._visitar_expr(item, env, handles_incertos)
            elif isinstance(valor, ast.AST):
                self._visitar_expr(valor, env, handles_incertos)


def _arquivos_python(raiz: Path) -> list[Path]:
    arquivos: list[Path] = []
    for sub in ("src", "scripts"):
        base = raiz / sub
        if base.is_dir():
            arquivos.extend(
                caminho for caminho in sorted(base.rglob("*.py"))
                if "__pycache__" not in caminho.parts
            )
    return arquivos


def encontrar_gravacoes_fora_do_dono(raiz: str | os.PathLike[str] = RAIZ) -> list[str]:
    """Percorre `src/**/*.py` e `scripts/**/*.py` e devolve gravacoes fora de `artifacts.DONOS`."""
    raiz_path = Path(raiz).resolve()
    violacoes: list[str] = []
    for caminho in _arquivos_python(raiz_path):
        rel = caminho.relative_to(raiz_path).as_posix()
        modulo = _modulo_do_arquivo(caminho, raiz_path)
        arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
        analisador = _AnalisadorDonos(rel, modulo)
        analisador.visitar_bloco(arvore.body, {}, {})
        violacoes.extend(analisador.violacoes)
    return violacoes


class _Definicoes(ast.NodeVisitor):
    def __init__(self, modulo: str) -> None:
        self.modulo = modulo
        self.pilha: list[str] = []
        self.nomes: set[str] = set()

    def _entrar(self, node) -> None:
        self.nomes.add(f"{self.modulo}.{'.'.join([*self.pilha, node.name])}")
        self.pilha.append(node.name)
        self.generic_visit(node)
        self.pilha.pop()

    visit_FunctionDef = _entrar
    visit_AsyncFunctionDef = _entrar
    visit_ClassDef = _entrar


def _funcoes_definidas(raiz: Path) -> set[str]:
    nomes: set[str] = set()
    for caminho in _arquivos_python(raiz):
        visitante = _Definicoes(_modulo_do_arquivo(caminho, raiz))
        visitante.visit(ast.parse(caminho.read_text(encoding="utf-8")))
        nomes |= visitante.nomes
    return nomes


def test_cada_artefato_tem_um_dono():
    arquivos = _arquivos_python(Path(RAIZ))
    assert len(arquivos) > 30, f"o lint nao achou os fontes do repo: {arquivos}"
    achados = encontrar_gravacoes_fora_do_dono(RAIZ)
    assert not achados, "gravacao fora do dono autorizado:\n" + "\n".join(achados)


def test_lint_enxerga_as_gravacoes_que_hoje_tem_dono(monkeypatch):
    # Sem isto um resolver quebrado deixaria o lint passar sem ver as gravacoes
    # reais: limpa os donos e exige que cada artefato vigiado apareca. Ficam de
    # fora os donos que recebem o caminho pronto (capa.jpg, legendas.*): o
    # resolver estatico de uma passada nao ve caminho recebido por parametro
    # (nem alias de `open` ou `shutil.copy2(src, "<pasta>")`), mas bloqueia
    # gravacoes diretas com caminho resolvivel em outros pontos.
    monkeypatch.setattr(sys.modules[__name__], "DONOS", {nome: () for nome in DONOS})
    detectados = {msg.split(" ", 1)[0] for msg in encontrar_gravacoes_fora_do_dono(RAIZ)}
    esperados = {
        "post.md", "manifesto.json", "roteiro.json", "verificacao.json",
        ".verificacao-attempt.json", "alinhamento.json", "capa.json",
        "credito.txt", "prova.jpg", "direitos.json",
        "narracao.mp3", "trocas.json", "recusa.json",
        "short.mp4", "*.custo-runware.json",
        "publicacao.legacy-*.json", "publicacao.json", "recuperacao.json",
        "run.json",
    }
    assert esperados <= detectados, f"o lint nao ve as gravacoes de {sorted(esperados - detectados)}"


def test_donos_cobrem_os_artefatos_fixos():
    faltando = sorted(set(FIXED) - set(DONOS))
    assert not faltando, (f"{faltando} nao tem dono em artifacts.DONOS: um artefato "
                          "novo em artifacts.FIXED precisa da linha correspondente")


def test_donos_apontam_para_funcoes_que_existem():
    existentes = _funcoes_definidas(Path(RAIZ))
    faltando = sorted(
        f"{artefato}: {dono}" for artefato, donos in DONOS.items()
        for dono in donos if dono not in existentes
    )
    assert not faltando, f"artifacts.DONOS aponta funcao que nao existe: {faltando}"


@pytest.mark.parametrize(
    "fixture_nome,artefato,funcao_esperada,dono_esperado",
    [
        ("bug_a8fd7e2", "post.md", "_registrar_jev", "pipeline.escrever_post"),
        ("bug_3c2f2a5", "manifesto.json", "_gerar_episodio", "manifesto._gravar"),
    ],
)
def test_lint_pega_reproducao_dos_bugs_historicos(
    fixture_nome, artefato, funcao_esperada, dono_esperado,
):
    raiz_fixture = Path(RAIZ) / "tests" / "fixtures" / "dono-artefatos" / fixture_nome
    achados = encontrar_gravacoes_fora_do_dono(raiz_fixture)
    assert any(
        msg.startswith(f"{artefato} gravado em ")
        and f"(funcao {funcao_esperada})" in msg
        and dono_esperado in msg
        and "artifacts.DONOS" in msg
        for msg in achados
    ), f"esperava pegar {artefato} em {funcao_esperada} -> {dono_esperado}; achados={achados}"


@pytest.mark.parametrize(
    "commit,artefato,funcao_esperada,dono_esperado",
    [
        ("a8fd7e2", "post.md", "_registrar_jev", "pipeline.escrever_post"),
        ("3c2f2a5", "manifesto.json", "_gerar_episodio", "manifesto._gravar"),
    ],
)
def test_lint_pega_o_codigo_real_anterior_a_cada_bug(
    tmp_path, commit, artefato, funcao_esperada, dono_esperado,
):
    """A fixture e uma copia; este teste aponta o lint para o arquivo do commit."""
    revisao = f"{commit}^:src/dramamuse/pipeline.py"
    if subprocess.run(["git", "rev-parse", "--git-dir"], cwd=RAIZ,
                      capture_output=True, check=False).returncode != 0:
        pytest.skip("checkout sem historico git; a fixture cobre a prova")
    fonte = subprocess.run(["git", "show", revisao], cwd=RAIZ,
                           capture_output=True, text=True, check=False)
    if fonte.returncode != 0:
        pytest.skip(f"historico sem {revisao}")
    alvo = tmp_path / "src" / "dramamuse" / "pipeline.py"
    alvo.parent.mkdir(parents=True)
    alvo.write_text(fonte.stdout, encoding="utf-8")
    achados = encontrar_gravacoes_fora_do_dono(tmp_path)
    assert any(
        msg.startswith(f"{artefato} gravado em ")
        and f"(funcao {funcao_esperada})" in msg
        and dono_esperado in msg
        for msg in achados
    ), f"o lint nao pegou {artefato} em {revisao}; achados={achados}"


@pytest.mark.parametrize(
    "subpasta,codigo,esperado_substr",
    [
        (
            "src/dramamuse",
            'def bar(p):\n    open("roteiro.json", "w").write("x")\n',
            "roteiro.json gravado em src/dramamuse/invasor.py:2 (funcao bar); use pipeline.gravar_roteiro (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'def bar(pasta):\n    open(f"{pasta}/roteiro.json", "a", encoding="utf-8")\n',
            "roteiro.json gravado em src/dramamuse/invasor.py:2 (funcao bar); use pipeline.gravar_roteiro (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import os\ndef bar(pasta):\n    open(os.path.join(pasta, "roteiro.json"), "x")\n',
            "roteiro.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use pipeline.gravar_roteiro (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef bar(pasta):\n    open(Path(pasta) / "roteiro.json", mode="wb")\n',
            "roteiro.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use pipeline.gravar_roteiro (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef bar(pasta):\n    (Path(pasta) / "post.md").write_text("x", encoding="utf-8")\n',
            "post.md gravado em src/dramamuse/invasor.py:3 (funcao bar); use pipeline.escrever_post (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef bar(pasta):\n    (Path(pasta) / "capa.jpg").write_bytes(b"x")\n',
            "capa.jpg gravado em src/dramamuse/invasor.py:3 (funcao bar); use capa._salvar_capa (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef bar(pasta):\n    with (Path(pasta) / "recuperacao.json").open("w") as f:\n        f.write("{}")\n',
            "recuperacao.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use recuperacao.salvar (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from dramamuse import artifacts\ndef bar(pasta):\n    artifacts.atomic_json(f"{pasta}/verificacao.json", {})\n',
            "verificacao.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use artifacts.gravar_verificacao (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from dramamuse.artifacts import atomic_json\ndef bar(pasta):\n    atomic_json(f"{pasta}/publicacao-tentativa.json", {})\n',
            "publicacao-tentativa.json gravado em src/dramamuse/invasor.py:3 (funcao bar); artefato legado sem gravador autorizado (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import json, os\nALVO = "capa.json"\ndef bar(pasta):\n    dest = os.path.join(pasta, ALVO)\n'
            '    with open(dest, "r+", encoding="utf-8") as f:\n        json.dump({}, f)\n',
            "capa.json gravado em src/dramamuse/invasor.py:5 (funcao bar); use capa.gravar_capa_json (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\nclass Invasor:\n    def __init__(self, pasta):\n'
            '        self.alvo = Path(pasta) / "trocas.json"\n    def gravar(self, dados):\n'
            '        self.alvo.write_text("{}")\n',
            "trocas.json gravado em src/dramamuse/invasor.py:6 (funcao Invasor.gravar); "
            "use modelado.trocas_salvas (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import json, os\ndef bar(pasta, modo):\n    dest = os.path.join(pasta, "legendas.ass")\n'
            '    with open(dest, modo, encoding="utf-8") as f:\n        json.dump({}, f)\n',
            "legendas.ass gravado em src/dramamuse/invasor.py:5 (funcao bar); use subs.escrever_ass (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import shutil\nfrom pathlib import Path\ndef bar(src, pasta):\n    shutil.copy2(src, Path(pasta) / "publicacao.json")\n',
            "publicacao.json gravado em src/dramamuse/invasor.py:4 (funcao bar); use journal_publicacao.Journal.save (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from shutil import copy2\nfrom pathlib import Path\ndef bar(src, pasta):\n    copy2(src, Path(pasta) / "run.json")\n',
            "run.json gravado em src/dramamuse/invasor.py:4 (funcao bar); use custo.Orcamento.gravar (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from os import replace\nfrom pathlib import Path\ndef bar(tmp, pasta):\n    replace(tmp, Path(pasta) / "alinhamento.json")\n',
            "alinhamento.json gravado em src/dramamuse/invasor.py:4 (funcao bar); use alinhamento.gravar_alinhamento (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef _gravar_json_atomico(path, corpo): ...\ndef bar(pasta):\n'
            '    _gravar_json_atomico(Path(pasta) / "publicacao.legacy-abc.json", {})\n',
            "publicacao.legacy-*.json gravado em src/dramamuse/invasor.py:4 (funcao bar); "
            "use journal_publicacao.Journal.migrate (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import shutil\nfrom pathlib import Path\ndef bar(src, pasta):\n    shutil.copy(src, Path(pasta) / "trocas.json")\n',
            "trocas.json gravado em src/dramamuse/invasor.py:4 (funcao bar); use modelado.trocas_salvas (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import shutil, os\ndef bar(src, pasta):\n    shutil.copyfile(src, os.path.join(pasta, "recusa.json"))\n',
            "recusa.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use modelado.recusar_referencia (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import os\ndef bar(tmp, pasta):\n    dest = f"{pasta}/manifesto.json"\n    os.replace(tmp, dest)\n',
            "manifesto.json gravado em src/dramamuse/invasor.py:4 (funcao bar); use manifesto._gravar (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import os\ndef bar(tmp, pasta):\n    os.rename(tmp, os.path.join(pasta, "temporada.json"))\n',
            "temporada.json gravado em src/dramamuse/invasor.py:3 (funcao bar); "
            "artefato legado sem gravador autorizado (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef bar(tmp, pasta):\n    Path(tmp).replace(Path(pasta) / "direitos.json")\n',
            "direitos.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use artifacts.record_render_rights (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'from pathlib import Path\ndef bar(tmp, pasta):\n    Path(tmp).rename(Path(pasta) / "prova.jpg")\n',
            "prova.jpg gravado em src/dramamuse/invasor.py:3 (funcao bar); use verificar._gravar_prova (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'def bar(out, staging):\n    open(f"{out}/{staging}.custo-runware.json", "w")\n',
            "*.custo-runware.json gravado em src/dramamuse/invasor.py:2 (funcao bar); "
            "use pipeline.rodar_tema ou recuperacao.adotar_orfao (artifacts.DONOS)",
        ),
        (
            "src/dramamuse",
            'import builtins\ndef bar():\n    builtins.open("out/ep/manifesto.json", "w").write("{}")\n',
            "manifesto.json gravado em src/dramamuse/invasor.py:3 (funcao bar); use manifesto._gravar (artifacts.DONOS)",
        ),
        (
            "scripts",
            'from pathlib import Path\ndef bar(pasta):\n    (Path(pasta) / "credito.txt").write_text("x")\n',
            "credito.txt gravado em scripts/invasor.py:3 (funcao bar); use artifacts.gravar_credito (artifacts.DONOS)",
        ),
    ],
)
def test_lint_pega_todas_as_formas_de_gravacao_fora_do_dono(
    tmp_path, subpasta, codigo, esperado_substr,
):
    alvo = tmp_path / subpasta / "invasor.py"
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text(codigo, encoding="utf-8")
    achados = encontrar_gravacoes_fora_do_dono(tmp_path)
    assert any(esperado_substr in msg for msg in achados), (
        f"esperava {esperado_substr!r}; achados={achados}"
    )


def test_lint_ignora_leituras_e_origem_de_copia(tmp_path):
    codigo = "\n".join([
        "import json, os, shutil",
        "from pathlib import Path",
        "def leitor(pasta, outro, modo):",
        '    p = os.path.join(pasta, "roteiro.json")',
        "    with open(p) as f:",
        "        json.load(f)",
        "    with open(p, modo) as f:",
        "        json.load(f)",
        '    with open(Path(pasta) / "manifesto.json", "r", encoding="utf-8") as f:',
        "        f.read()",
        '    with open(Path(pasta) / "post.md", "rb") as f:',
        "        f.read()",
        '    (Path(pasta) / "verificacao.json").read_text(encoding="utf-8")',
        '    (Path(pasta) / "capa.jpg").read_bytes()',
        '    with (Path(pasta) / "recuperacao.json").open("r") as f:',
        "        f.read()",
        "    shutil.copy2(p, outro)",
        '    return "ok".replace("a", "roteiro.json")',
        "",
    ])
    alvo = tmp_path / "src" / "dramamuse" / "leitor.py"
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text(codigo, encoding="utf-8")
    assert encontrar_gravacoes_fora_do_dono(tmp_path) == []
