"""Regressao offline da consulta a refs/heads/main antes do clone do deploy.

Nunca toca em producao: o "remoto" e um repositorio local e o lock e temporario.
"""
import fcntl
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'deploy.sh'
REAL_GIT = shutil.which('git')


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], text=True).strip()


@pytest.fixture
def cenario(tmp_path):
    source = tmp_path / 'remoto'
    source.mkdir()
    git(source, 'init', '-b', 'main')
    git(source, 'config', 'user.email', 'fixture@example.invalid')
    git(source, 'config', 'user.name', 'fixture')
    (source / '.gitignore').write_text('.venv/\n.env\nchaves\n')
    (source / 'version').write_text('v1\n')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'first')

    prod = tmp_path / 'active'
    subprocess.run(['git', 'clone', str(source), str(prod)], check=True, capture_output=True)
    (prod / '.venv' / 'bin').mkdir(parents=True)
    cli = prod / '.venv' / 'bin' / 'dramamuse'
    cli.write_text('#!/bin/sh\nexit 0\n')
    cli.chmod(0o755)
    (prod / '.env').write_text('fixture config, no secret\n')
    (prod / 'chaves').mkdir()
    (prod / 'chaves' / 'fixture').write_text('configuration\n')

    install = tmp_path / 'install'
    install.write_text('#!/bin/sh\nset -eu\nmkdir -p "$1/.venv/bin"\n'
                       'printf "#!/bin/sh\\nexit 0\\n" > "$1/.venv/bin/dramamuse"\n'
                       'chmod +x "$1/.venv/bin/dramamuse"\n')
    install.chmod(0o755)
    health = tmp_path / 'health'
    health.write_text('#!/bin/sh\nset -eu\n[ -x "$1/.venv/bin/dramamuse" ]\n')
    health.chmod(0o755)

    env = dict(os.environ, DRAMAMUSE_PROD=str(prod), DRAMAMUSE_REPO=str(source),
               DRAMAMUSE_DEPLOY_LOCK=str(tmp_path / 'lock'), DRAMAMUSE_WRAPPERS='',
               DRAMAMUSE_INSTALLER=str(install), DRAMAMUSE_HEALTHCHECK=str(health))

    def novo_commit(texto='v2\n'):
        (source / 'version').write_text(texto)
        git(source, 'commit', '-am', texto.strip())
        return git(source, 'rev-parse', 'HEAD')

    return {'tmp': tmp_path, 'source': source, 'prod': prod, 'env': env,
            'novo_commit': novo_commit}


def run(env, *args):
    return subprocess.run(['sh', str(SCRIPT), *args], env=env, text=True, capture_output=True)


def git_instrumentado(tmp_path, fail_ls_remote=False, fake_ls_remote=None):
    """git real logando chamadas; pode negar ou forjar a resposta de ls-remote."""
    log = tmp_path / 'git.log'
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    wrapper = bindir / 'git'
    wrapper.write_text(
        '#!/bin/sh\n'
        f'printf "%s\\n" "$*" >> "{log}"\n'
        'case "$*" in\n'
        '  *ls-remote*)\n'
        f'    if [ "{1 if fail_ls_remote else 0}" = 1 ]; then exit 9; fi\n'
        + (f'    printf "%s\\trefs/heads/main\\n" "{fake_ls_remote}"; exit 0\n'
           if fake_ls_remote else '')
        + '  ;;\n'
        'esac\n'
        f'exec "{REAL_GIT}" "$@"\n')
    wrapper.chmod(0o755)
    return bindir, log


def chamadas(log):
    return log.read_text().splitlines() if log.exists() else []


def test_main_ja_ativo_consulta_ls_remote_e_nao_clona(cenario):
    prod, env = cenario['prod'], cenario['env']
    bindir, log = git_instrumentado(cenario['tmp'])
    result = run(dict(env, PATH=str(bindir) + ':' + env['PATH']))
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'already active' in result.stdout
    linhas = chamadas(log)
    assert any('ls-remote' in linha and 'refs/heads/main' in linha for linha in linhas)
    assert not any('clone' in linha for linha in linhas), 'main identico nao deve clonar'
    assert not (prod.parent / 'active.releases').exists()
    assert not prod.is_symlink()
    assert (prod / '.env').read_text() == 'fixture config, no secret\n'


def test_main_nova_ainda_implanta_apos_consultar_o_remoto(cenario):
    prod, env = cenario['prod'], cenario['env']
    target = cenario['novo_commit']()
    bindir, log = git_instrumentado(cenario['tmp'])
    result = run(dict(env, PATH=str(bindir) + ':' + env['PATH']))
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'already active' not in result.stdout
    linhas = chamadas(log)
    assert any('ls-remote' in linha for linha in linhas)
    assert any('clone' in linha for linha in linhas)
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert (prod / '.env').read_text() == 'fixture config, no secret\n'


@pytest.mark.parametrize('modo', ['falha', 'forjado_invalido'])
def test_remoto_incerto_cai_no_clone_normal(cenario, modo):
    env = cenario['env']
    target = cenario['novo_commit']()
    kwargs = {'fail_ls_remote': True} if modo == 'falha' else {'fake_ls_remote': 'nao-e-sha'}
    bindir, log = git_instrumentado(cenario['tmp'], **kwargs)
    result = run(dict(env, PATH=str(bindir) + ':' + env['PATH']))
    assert result.returncode == 0, result.stderr + result.stdout
    assert any('clone' in linha for linha in chamadas(log))
    assert git(cenario['prod'], 'rev-parse', 'HEAD') == target


def test_corrida_consulta_diferente_mas_clone_igual_recheca_apos_clone(cenario):
    # ls-remote forja um main novo; o clone real resolve o mesmo commit ativo.
    env = cenario['env']
    forjado = 'ab' * 20
    bindir, log = git_instrumentado(cenario['tmp'], fake_ls_remote=forjado)
    result = run(dict(env, PATH=str(bindir) + ':' + env['PATH']))
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'already active' in result.stdout
    linhas = chamadas(log)
    assert any('ls-remote' in linha for linha in linhas)
    assert any('clone' in linha for linha in linhas), 'a rechecagem pos-clone precisa rodar'
    assert not list((cenario['prod'].parent / 'active.releases').glob('release-*'))
    assert not cenario['prod'].is_symlink()


def test_checkout_sujo_recusa_antes_de_consultar_o_remoto(cenario):
    prod, env = cenario['prod'], cenario['env']
    (prod / 'version').write_text('edicao operacional\n')
    bindir, log = git_instrumentado(cenario['tmp'])
    result = run(dict(env, PATH=str(bindir) + ':' + env['PATH']))
    assert result.returncode != 0
    assert 'dirty' in result.stderr.lower()
    assert not any('ls-remote' in linha for linha in chamadas(log))
    assert (prod / 'version').read_text() == 'edicao operacional\n'
    assert not (prod.parent / 'active.releases').exists()


def test_lock_ocupado_recusa_antes_de_consultar_o_remoto(cenario):
    env = cenario['env']
    bindir, log = git_instrumentado(cenario['tmp'])
    with open(env['DRAMAMUSE_DEPLOY_LOCK'], 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = run(dict(env, PATH=str(bindir) + ':' + env['PATH']))
    assert result.returncode != 0
    assert 'lock' in result.stderr.lower()
    assert chamadas(log) == []
    assert not (cenario['prod'].parent / 'active.releases').exists()


def test_cli_ausente_nao_pula_o_deploy_mesmo_com_main_identico(cenario):
    prod, env = cenario['prod'], cenario['env']
    shutil.rmtree(prod / '.venv')
    result = run(env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'already active' not in result.stdout
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == git(cenario['source'], 'rev-parse', 'HEAD')
    assert (prod / '.venv/bin/dramamuse').exists()
