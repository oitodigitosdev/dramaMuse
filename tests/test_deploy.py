import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'deploy.sh'


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], text=True).strip()


@pytest.fixture
def deployment(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    git(source, 'init', '-b', 'main')
    git(source, 'config', 'user.email', 'fixture@example.invalid')
    git(source, 'config', 'user.name', 'fixture')
    (source / 'src').mkdir()
    (source / 'src' / 'llm.py').write_text('original\n')
    (source / '.gitignore').write_text('.venv/\n.env\nchaves\n')
    (source / 'uv.lock').write_text('fixture lock\n')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'first')
    prod = tmp_path / 'active'
    subprocess.run(['git', 'clone', str(source), str(prod)], check=True, capture_output=True)
    old = git(prod, 'rev-parse', 'HEAD')
    (prod / '.env').write_text('fixture config, no secret\n')
    (prod / 'chaves').mkdir()
    (prod / 'chaves' / 'fixture').write_text('configuration\n')
    (source / 'version').write_text('new\n')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'second')
    target = git(source, 'rev-parse', 'HEAD')
    install = tmp_path / 'install'
    install.write_text('#!/bin/sh\nset -eu\n[ "${FAIL_INSTALL:-0}" = 0 ] || exit 37\nmkdir -p "$1/.venv/bin"\nprintf "#!/bin/sh\\nexit 0\\n" > "$1/.venv/bin/dramamuse"\nchmod +x "$1/.venv/bin/dramamuse"\n')
    install.chmod(0o755)
    health = tmp_path / 'health'
    health.write_text('#!/bin/sh\nset -eu\n[ -x "$1/.venv/bin/dramamuse" ]\n[ "${FAIL_HEALTH:-0}" = 0 ] || exit 43\n')
    health.chmod(0o755)
    env = dict(os.environ, DRAMAMUSE_PROD=str(prod), DRAMAMUSE_REPO=str(source),
               DRAMAMUSE_DEPLOY_LOCK=str(tmp_path / 'lock'), DRAMAMUSE_WRAPPERS='',
               DRAMAMUSE_INSTALLER=str(install), DRAMAMUSE_HEALTHCHECK=str(health))
    return prod, source, old, target, env


def run(env, *args):
    return subprocess.run(['sh', str(SCRIPT), *args], env=env, text=True, capture_output=True)


def test_clean_checkout_switch_preserves_configuration_and_previous_release(deployment):
    prod, source, old, target, env = deployment
    result = run(env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert (prod / '.env').read_text() == 'fixture config, no secret\n'
    assert (prod / 'chaves' / 'fixture').read_text() == 'configuration\n'
    previous = next((prod.parent / 'active.releases').glob('previous-*'))
    assert git(previous, 'rev-parse', 'HEAD') == old
    assert run(env).returncode == 0
    assert len(list((prod.parent / 'active.releases').glob('release-*'))) == 1


def test_config_symlink_aponta_para_o_arquivo_real_e_sobrevive_a_release_removida(deployment):
    prod, source, old, target, env = deployment
    assert run(env).returncode == 0
    first = prod.resolve()
    (source / 'version').write_text('third\n')
    git(source, 'commit', '-am', 'third')
    result = run(env)
    assert result.returncode == 0, result.stderr + result.stdout
    current = prod.resolve()
    assert current != first
    real_env = Path(os.path.realpath(first / '.env'))
    direct = os.readlink(current / '.env')
    assert Path(direct) == real_env
    assert not Path(direct).is_symlink(), 'o alvo direto do .env deve ser o arquivo real, nao outro symlink'
    assert os.readlink(current / 'chaves') == os.path.realpath(first / 'chaves')
    shutil.rmtree(first)
    assert (current / '.env').read_text() == 'fixture config, no secret\n'
    assert (current / 'chaves' / 'fixture').read_text() == 'configuration\n'


def test_config_com_alvo_inexistente_falha_e_mantem_a_release_ativa(deployment):
    prod, source, old, target, env = deployment
    assert run(env).returncode == 0
    active = prod.resolve()
    (source / 'version').write_text('third\n')
    git(source, 'commit', '-am', 'third')
    (active / '.env').unlink()
    (active / '.env').symlink_to(active.parent / 'missing-config')
    result = run(env)
    assert result.returncode != 0
    assert '.env' in result.stderr
    assert 'broken' in result.stderr.lower()
    assert prod.resolve() == active
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert list((prod.parent / 'active.releases').glob('release-*')) == [active]


@pytest.mark.parametrize('failure', ['FAIL_INSTALL', 'FAIL_HEALTH'])
def test_failed_candidate_leaves_checkout_and_environment_untouched(deployment, failure):
    prod, source, old, target, env = deployment
    (prod / '.venv').mkdir()
    (prod / '.venv' / 'original').write_text('old environment\n')
    result = run(dict(env, **{failure: '1'}))
    assert result.returncode != 0
    assert not prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert (prod / '.venv' / 'original').read_text() == 'old environment\n'
    assert (prod / '.env').read_text() == 'fixture config, no secret\n'


def test_dirty_llm_is_refused_without_losing_edit(deployment):
    prod, source, old, target, env = deployment
    (prod / 'src' / 'llm.py').write_text('operational edit\n')
    result = run(env)
    assert result.returncode != 0
    assert 'dirty' in result.stderr.lower()
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert (prod / 'src' / 'llm.py').read_text() == 'operational edit\n'


def test_failed_healthcheck_after_release_switch_keeps_active_release(deployment):
    prod, source, old, target, env = deployment
    assert run(env).returncode == 0
    active = prod.resolve()
    (source / 'version').write_text('third\n')
    git(source, 'commit', '-am', 'third')
    result = run(dict(env, FAIL_HEALTH='1'))
    assert result.returncode != 0
    assert prod.resolve() == active
    assert git(prod, 'rev-parse', 'HEAD') == target


def test_lock_contention_refuses_before_clone(deployment):
    prod, source, old, target, env = deployment
    with open(env['DRAMAMUSE_DEPLOY_LOCK'], 'w') as lock:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = run(env)
    assert result.returncode != 0
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert not (prod.parent / 'active.releases').exists()


def test_wrapper_como_copia_recusa_antes_de_criar_release(deployment, tmp_path):
    # 19-21/11: o wrapper vivo era copia velha e nao acompanhava a release nova.
    prod, source, old, target, env = deployment
    active = os.path.realpath(prod)
    wrappers = tmp_path / 'wrappers'
    wrappers.mkdir()
    wrapper = wrappers / 'dramamuse-job-en.sh'
    wrapper.write_text('#!/bin/sh\n# copia congelada do wrapper\n')
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode != 0
    assert 'nao e link' in result.stderr
    assert 'ln -sfn' in result.stderr
    assert os.path.realpath(prod) == active
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert not (prod.parent / 'active.releases').exists()
    assert wrapper.read_text() == '#!/bin/sh\n# copia congelada do wrapper\n'


def test_wrapper_como_link_para_a_release_implantada_conclui_o_deploy(deployment, tmp_path):
    prod, source, old, target, env = deployment
    wrappers = tmp_path / 'wrappers'
    wrappers.mkdir()
    wrapper = wrappers / 'dramamuse-job-en.sh'
    wrapper.symlink_to(str(prod / 'scripts' / 'dramamuse-job-en.sh'))
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode == 0, result.stderr + result.stdout
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert os.readlink(wrapper) == f'{prod}/scripts/dramamuse-job-en.sh'


def test_wrapper_inexistente_nao_impede_o_deploy(deployment, tmp_path):
    prod, source, old, target, env = deployment
    wrapper = tmp_path / 'sem-cron' / 'dramamuse-job-en.sh'
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode == 0, result.stderr + result.stdout
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target


def test_wrapper_ligado_a_outro_alvo_e_recusado(deployment, tmp_path):
    prod, source, old, target, env = deployment
    other = tmp_path / 'outro.sh'
    other.write_text('#!/bin/sh\nexit 0\n')
    wrapper = tmp_path / 'dramamuse-job-en.sh'
    wrapper.symlink_to(other)
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode != 0
    assert 'nao e link' in result.stderr
    assert 'ln -sfn' in result.stderr
    assert not prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert not (prod.parent / 'active.releases').exists()


def test_lista_wrappers_com_segundo_como_copia_recusa_antes_de_criar_release(deployment, tmp_path):
    prod, _source, old, _target, env = deployment
    wrappers = tmp_path / 'wrappers'
    wrappers.mkdir()
    primeiro = wrappers / 'dramamuse-job-en.sh'
    primeiro.symlink_to(str(prod / 'scripts' / 'dramamuse-job-en.sh'))
    segundo = wrappers / 'dramamuse-job-2030-en.sh'
    segundo.write_text('#!/bin/sh\n# copia congelada\n')
    result = run(dict(env, DRAMAMUSE_WRAPPERS=f'{primeiro}:{segundo}'))
    assert result.returncode != 0
    assert 'nao e link' in result.stderr
    assert f'ln -sfn "{prod}/scripts/dramamuse-job-2030-en.sh" "{segundo}"' in result.stderr
    assert not prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert not (prod.parent / 'active.releases').exists()
    assert segundo.read_text() == '#!/bin/sh\n# copia congelada\n'


def test_lista_wrappers_com_tres_links_certos_conclui_o_deploy(deployment, tmp_path):
    prod, _source, _old, target, env = deployment
    wrappers = tmp_path / 'wrappers'
    wrappers.mkdir()
    caminhos = []
    for nome in ('dramamuse-job-en.sh', 'dramamuse-job-2030-en.sh', 'dramamuse-coleta.sh'):
        wrapper = wrappers / nome
        wrapper.symlink_to(str(prod / 'scripts' / nome))
        caminhos.append(str(wrapper))
    result = run(dict(env, DRAMAMUSE_WRAPPERS=':'.join(caminhos)))
    assert result.returncode == 0, result.stderr + result.stdout
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert '/root/hermes-work/dramamuse-job-2030-en.sh' in SCRIPT.read_text(encoding='utf-8')


def test_wrapper_ligado_a_release_resolvida_e_recusado(deployment, tmp_path):
    prod, source, _old, _target, env = deployment
    (source / 'scripts').mkdir()
    (source / 'scripts' / 'dramamuse-job-en.sh').write_text('#!/bin/sh\nexit 0\n')
    git(source, 'add', 'scripts')
    git(source, 'commit', '-m', 'add script')
    target = git(source, 'rev-parse', 'HEAD')
    assert run(env).returncode == 0
    resolved_release = prod.resolve()
    assert resolved_release.parent.name == 'active.releases'
    assert resolved_release.name.startswith('release-')
    (source / 'version').write_text('third\n')
    git(source, 'commit', '-am', 'third')
    wrapper = tmp_path / 'dramamuse-job-en.sh'
    wrapper.symlink_to(resolved_release / 'scripts' / 'dramamuse-job-en.sh')
    assert os.path.realpath(wrapper) == os.path.realpath(prod / 'scripts' / 'dramamuse-job-en.sh')
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode != 0
    assert 'nao e link' in result.stderr
    assert f'ln -sfn "{prod}/scripts/dramamuse-job-en.sh" "{wrapper}"' in result.stderr
    assert prod.resolve() == resolved_release
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert list((prod.parent / 'active.releases').glob('release-*')) == [resolved_release]


def test_wrapper_symlink_quebrado_para_alvo_errado_e_recusado(deployment, tmp_path):
    prod, _source, old, _target, env = deployment
    wrapper = tmp_path / 'dramamuse-job-en.sh'
    wrapper.symlink_to(tmp_path / 'inexistente' / 'outro.sh')
    assert wrapper.is_symlink() and not wrapper.exists()
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode != 0
    assert 'nao e link' in result.stderr
    assert f'ln -sfn "{prod}/scripts/dramamuse-job-en.sh" "{wrapper}"' in result.stderr
    assert not prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert not (prod.parent / 'active.releases').exists()


def test_wrapper_com_espaco_como_copia_e_recusado(deployment, tmp_path):
    prod, _source, old, _target, env = deployment
    wrappers = tmp_path / 'wrappers com espaco'
    wrappers.mkdir()
    wrapper = wrappers / 'dramamuse job.sh'
    wrapper.write_text('#!/bin/sh\n# copia congelada\n')
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode != 0
    assert 'nao e link' in result.stderr
    assert f'ln -sfn "{prod}/scripts/dramamuse job.sh" "{wrapper}"' in result.stderr
    assert not prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == old
    assert not (prod.parent / 'active.releases').exists()


def test_wrapper_com_espaco_como_link_certo_conclui_o_deploy(deployment, tmp_path):
    prod, _source, _old, target, env = deployment
    wrappers = tmp_path / 'wrappers com espaco'
    wrappers.mkdir()
    wrapper = wrappers / 'dramamuse job.sh'
    wrapper.symlink_to(str(prod / 'scripts' / 'dramamuse job.sh'))
    result = run(dict(env, DRAMAMUSE_WRAPPERS=str(wrapper)))
    assert result.returncode == 0, result.stderr + result.stdout
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target
    assert os.readlink(wrapper) == f'{prod}/scripts/dramamuse job.sh'


@pytest.mark.parametrize("existing_release", [False, True])
@pytest.mark.parametrize("boundary", ["before", "after"])
def test_term_at_link_replacement_retains_usable_active_release(deployment, tmp_path, existing_release, boundary):
    prod, source, old, target, env = deployment
    if existing_release:
        assert run(env).returncode == 0
        old = target
        (source / "version").write_text("third\n")
        git(source, "commit", "-am", "third")
        target = git(source, "rev-parse", "HEAD")
    wrappers = tmp_path / "bin"
    wrappers.mkdir()
    wrapper = wrappers / "mv"
    action = '/usr/bin/mv "$@"; kill -TERM "$PPID"; exit 0' if boundary == "after" else 'kill -TERM "$PPID"; exit 47'
    wrapper.write_text('#!/bin/sh\ncase "$1" in -Tf) ' + action + ';; esac\nexec /usr/bin/mv "$@"\n')
    wrapper.chmod(0o755)
    result = run(dict(env, PATH=str(wrappers) + ":" + env["PATH"]))
    assert result.returncode == 130, result.stderr + result.stdout
    assert prod.exists(), "active link must not dangle after cleanup"
    assert git(prod, "rev-parse", "HEAD") == (target if boundary == "after" else old)
    assert (prod / ".env").read_text() == "fixture config, no secret\n"
    assert (prod / "chaves" / "fixture").read_text() == "configuration\n"
    if boundary == "after" or existing_release:
        assert subprocess.run([str(prod / ".venv/bin/dramamuse"), "--help"]).returncode == 0


def test_sem_uv_no_path_usa_o_de_home_local_bin(deployment, tmp_path):
    # 22/10: deploy do #98/#100 so passou com DRAMAMUSE_UV=/root/.local/bin/uv a mao.
    prod, source, old, target, env = deployment
    home = tmp_path / 'home'
    (home / '.local' / 'bin').mkdir(parents=True)
    fake = home / '.local' / 'bin' / 'uv'
    fake.write_text('#!/bin/sh\nset -eu\n[ "$1" = sync ] || exit 0\nmkdir -p .venv/bin\n'
                    'printf "#!/bin/sh\\nexit 0\\n" > .venv/bin/dramamuse\nchmod +x .venv/bin/dramamuse\n')
    fake.chmod(0o755)
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    for tool in ('git', 'ffmpeg', 'ffprobe', 'flock', 'mktemp', 'readlink', 'mv', 'rm', 'ln',
                 'mkdir', 'date', 'sh', 'printf', 'chmod', 'cat', 'env'):
        real = subprocess.run(['sh', '-c', f'command -v {tool}'], text=True,
                              capture_output=True).stdout.strip()
        if real.startswith('/'):
            (bindir / tool).symlink_to(real)
        elif tool in ('ffmpeg', 'ffprobe'):
            (bindir / tool).write_text('#!/bin/sh\nexit 0\n')
            (bindir / tool).chmod(0o755)
    run_env = {k: v for k, v in env.items() if k not in ('DRAMAMUSE_INSTALLER', 'DRAMAMUSE_UV')}
    run_env.update(PATH=str(bindir), HOME=str(home))
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert git(prod, 'rev-parse', 'HEAD') == target


@pytest.mark.parametrize('fail_validation', [False, True])
@pytest.mark.parametrize('inherited_environment', [False, True])
def test_healthcheck_valida_clone_temporario_sem_relaxar_guarda(deployment, tmp_path, fail_validation, inherited_environment):
    prod, _source, old, target, env = deployment
    log = tmp_path / 'validation.json'
    test_code = f"#!{sys.executable}\n" + """import json, os, pathlib, subprocess, sys
root = pathlib.Path.cwd()
assert root.parent == pathlib.Path('/tmp') and root.name.startswith('dramamuse-deploy-test-')
assert not any(k in os.environ for k in ('PYTHONPATH', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT'))
head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
pathlib.Path(os.environ['VALIDATION_LOG']).write_text(json.dumps({
    'root': str(root), 'head': head, 'argv': sys.argv[1:]}))
sys.exit(int(os.environ['FAIL_VALIDATION']))
"""
    fake_uv = tmp_path / 'uv'
    fake_uv.write_text(f'''#!{sys.executable}
import os, pathlib, sys
if sys.argv[1] == 'sync':
    assert not any(k in os.environ for k in ('PYTHONPATH', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT'))
    bin = pathlib.Path('.venv/bin')
    bin.mkdir(parents=True, exist_ok=True)
    test = bin / 'python'
    test.write_text({test_code!r})
    cli = bin / 'dramamuse'
    cli.write_text('#!/bin/sh\\nexit 0\\n')
    test.chmod(0o755)
    cli.chmod(0o755)
''')
    fake_uv.chmod(0o755)
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    unshare = bindir / 'unshare'
    unshare.write_text('#!/bin/sh\n[ "$1" = --net ] || exit 99\nshift\nexec "$@"\n')
    unshare.chmod(0o755)
    run_env = {k: v for k, v in env.items() if k not in ('DRAMAMUSE_INSTALLER', 'DRAMAMUSE_HEALTHCHECK')}
    run_env.update(DRAMAMUSE_UV=str(fake_uv), VALIDATION_LOG=str(log),
                   DRAMAMUSE_DEPLOY_GH='',
                   FAIL_VALIDATION='1' if fail_validation else '0',
                   PATH=str(bindir) + ':' + env['PATH'])
    for name in ('PYTHONPATH', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT'):
        run_env.pop(name, None)
    if inherited_environment:
        run_env.update(PYTHONPATH=str(prod), VIRTUAL_ENV=str(prod / '.venv'),
                       UV_PROJECT_ENVIRONMENT=str(prod / 'must-not-use'))
    result = run(run_env)
    assert (result.returncode != 0) == fail_validation, result.stdout + result.stderr
    proof = json.loads(log.read_text())
    assert proof['head'] == target
    assert proof['argv'] == ['-m', 'pytest', '-q']
    assert not Path(proof['root']).exists(), 'snapshot deve ser limpo inclusive em falha'
    assert git(prod, 'rev-parse', 'HEAD') == (old if fail_validation else target)
    assert not (prod / 'must-not-use').exists()


def test_horario_do_job_das_18h_nao_bloqueia_mais_o_deploy(deployment, tmp_path):
    # A janela em torno do job das 18h00 BRT saiu em 05/12/2026: quem decide e o lock do job.
    prod, source, old, target, env = deployment
    # Relogio falso das 18h00: o horario que antes recusava o deploy.
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    falso = bindir / 'date'
    falso.write_text('#!/bin/sh\ncase "$*" in\n  +%H%M) echo 1800 ;;\n  *) exec /bin/date "$@" ;;\nesac\n')
    falso.chmod(0o755)
    com_horario = dict(env, PATH=str(bindir) + ':' + env['PATH'])
    result = run(com_horario)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'janela' not in result.stderr
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target
    # O fluxo segue ate o proximo portao (caminho absoluto), sem parar no horario.
    relativo = run(dict(com_horario, DRAMAMUSE_PROD='relativo'))
    assert relativo.returncode == 1
    assert 'absolute path' in relativo.stderr
    assert 'janela' not in relativo.stderr


def ci_environment(tmp_path, env, modo='verde', sha=''):
    """Deploy com gh, uv e unshare falsos; a suíte deixa um marcador quando roda.

    O `gh` falso responde conforme `modo` (verde, falha, em_andamento, erro,
    json, json_nulo, json_item_invalido) para o commit `sha`; o `uv` falso cria
    uma CLI trivial e um pytest que grava `suite-ran` ao ser executado.
    Devolve (ambiente, marcador).
    """
    log = tmp_path / 'suite-ran'
    conf = tmp_path / 'ci.conf'
    conf.write_text(f'{modo}\n{sha}\n')
    gh = tmp_path / 'gh'
    gh.write_text(f'''#!{sys.executable}
import json, pathlib, sys
modo, sha = pathlib.Path({str(conf)!r}).read_text().split()
if modo == 'erro':
    print('gh: erro de rede', file=sys.stderr)
    sys.exit(1)
if modo == 'json':
    print('nao e json')
    sys.exit(0)
if modo == 'json_nulo':
    print(json.dumps({{'check_runs': None}}))
    sys.exit(0)
if modo == 'json_item_invalido':
    print(json.dumps({{'check_runs': ['nao-dict']}}))
    sys.exit(0)
runs = []
if sys.argv[-1].rstrip('/').split('/')[-2] == sha:
    if modo == 'em_andamento':
        runs = [{{'name': 'offline', 'status': 'in_progress', 'conclusion': 'success'}}]
    else:
        runs = [{{'name': 'offline', 'status': 'completed',
                  'conclusion': 'success' if modo == 'verde' else 'failure'}}]
print(json.dumps({{'total_count': len(runs), 'check_runs': runs}}))
''')
    gh.chmod(0o755)
    fake_uv = tmp_path / 'uv'
    fake_uv.write_text(f'''#!{sys.executable}
import pathlib, sys
if sys.argv[1] == 'sync':
    bin = pathlib.Path('.venv/bin')
    bin.mkdir(parents=True, exist_ok=True)
    test = bin / 'python'
    test.write_text('#!/bin/sh\\n: > ' + {str(log)!r} + '\\n')
    cli = bin / 'dramamuse'
    cli.write_text('#!/bin/sh\\nexit 0\\n')
    test.chmod(0o755)
    cli.chmod(0o755)
''')
    fake_uv.chmod(0o755)
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    unshare = bindir / 'unshare'
    unshare.write_text('#!/bin/sh\n[ "$1" = --net ] || exit 99\nshift\nexec "$@"\n')
    unshare.chmod(0o755)
    run_env = {k: v for k, v in env.items() if k != 'DRAMAMUSE_HEALTHCHECK'}
    run_env.update(DRAMAMUSE_UV=str(fake_uv), DRAMAMUSE_DEPLOY_GH=str(gh),
                   PATH=str(bindir) + ':' + env['PATH'])
    return run_env, log


def test_ci_verde_no_proprio_commit_pula_a_suite(deployment, tmp_path):
    prod, _source, _old, target, env = deployment
    run_env, log = ci_environment(tmp_path, env, 'verde', target)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert f'CI verde em {target[:7]} (mesma arvore); suite pulada' in result.stdout
    assert not log.exists(), 'a suite nao pode rodar com CI verde'
    assert prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') == target


def test_ci_verde_no_pai_com_a_mesma_arvore_pula_a_suite(deployment, tmp_path):
    # A CI do push na main pode estar rodando; o head do PR de promocao vale.
    prod, source, _old, anterior, env = deployment
    git(source, 'commit', '--allow-empty', '-m', 'promocao')
    target = git(source, 'rev-parse', 'HEAD')
    run_env, log = ci_environment(tmp_path, env, 'verde', anterior)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert f'CI verde em {anterior[:7]} (mesma arvore); suite pulada' in result.stdout
    assert not log.exists()
    assert git(prod, 'rev-parse', 'HEAD') == target


def test_ci_verde_no_segundo_pai_do_merge_com_mesma_arvore_pula_a_suite(deployment, tmp_path):
    # Merge de promocao (staging -> main): primeiro pai tem arvore antiga,
    # segundo pai (head do PR) tem a mesma arvore do merge e CI verde.
    prod, source, _old, _anterior, env = deployment
    git(source, 'checkout', '-b', 'staging')
    (source / 'feature.txt').write_text('promovido\n')
    git(source, 'add', 'feature.txt')
    git(source, 'commit', '-m', 'feat: pronto em staging')
    segundo_pai = git(source, 'rev-parse', 'HEAD')
    git(source, 'checkout', 'main')
    git(source, 'merge', '--no-ff', 'staging', '-m', 'Merge staging into main')
    merge_commit = git(source, 'rev-parse', 'HEAD')
    assert git(source, 'rev-parse', f'{merge_commit}^1^{{tree}}') != git(source, 'rev-parse', f'{merge_commit}^{{tree}}')
    assert git(source, 'rev-parse', f'{merge_commit}^2^{{tree}}') == git(source, 'rev-parse', f'{merge_commit}^{{tree}}')
    run_env, log = ci_environment(tmp_path, env, 'verde', segundo_pai)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert f'CI verde em {segundo_pai[:7]} (mesma arvore); suite pulada' in result.stdout
    assert not log.exists(), 'merge com segundo pai verde e mesma arvore deve pular a suite'
    assert git(prod, 'rev-parse', 'HEAD') == merge_commit


def test_ci_verde_no_segundo_pai_do_merge_com_arvore_diferente_roda_a_suite(deployment, tmp_path):
    # Se main e staging divergiram, a arvore do merge difere da arvore dos dois pais.
    prod, source, _old, _anterior, env = deployment
    git(source, 'checkout', '-b', 'staging')
    (source / 'staging.txt').write_text('em staging\n')
    git(source, 'add', 'staging.txt')
    git(source, 'commit', '-m', 'feat: staging')
    segundo_pai = git(source, 'rev-parse', 'HEAD')
    git(source, 'checkout', 'main')
    (source / 'main.txt').write_text('em main\n')
    git(source, 'add', 'main.txt')
    git(source, 'commit', '-m', 'fix: hotfix na main')
    git(source, 'merge', '--no-ff', 'staging', '-m', 'Merge divergente')
    merge_commit = git(source, 'rev-parse', 'HEAD')
    assert git(source, 'rev-parse', f'{merge_commit}^2^{{tree}}') != git(source, 'rev-parse', f'{merge_commit}^{{tree}}')
    run_env, log = ci_environment(tmp_path, env, 'verde', segundo_pai)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'suite pulada' not in result.stdout
    assert log.exists(), 'arvore combinada diferente exige a suite local'
    assert git(prod, 'rev-parse', 'HEAD') == merge_commit


def test_ci_verde_em_pai_com_outra_arvore_roda_a_suite(deployment, tmp_path):
    prod, source, _old, target, env = deployment
    pai = git(source, 'rev-parse', f'{target}^')
    run_env, log = ci_environment(tmp_path, env, 'verde', pai)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'suite pulada' not in result.stdout
    assert log.exists(), 'arvore diferente exige a suite local'
    assert git(prod, 'rev-parse', 'HEAD') == target


@pytest.mark.parametrize('modo', ['falha', 'em_andamento', 'erro', 'json', 'json_nulo', 'json_item_invalido'])
def test_ci_sem_sucesso_ou_com_erro_roda_a_suite(deployment, tmp_path, modo):
    _prod, _source, _old, target, env = deployment
    run_env, log = ci_environment(tmp_path, env, modo, target)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'suite pulada' not in result.stdout
    assert log.exists(), 'falha fechada: sem prova de CI, a suite roda'


@pytest.mark.parametrize('gh', ['', '/inexistente/gh'])
def test_sem_consulta_ao_github_roda_a_suite(deployment, tmp_path, gh):
    _prod, _source, _old, target, env = deployment
    run_env, log = ci_environment(tmp_path, env, 'verde', target)
    result = run(dict(run_env, DRAMAMUSE_DEPLOY_GH=gh))
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'suite pulada' not in result.stdout
    assert log.exists()


def test_suite_forcada_ignora_ci_verde(deployment, tmp_path):
    _prod, _source, _old, target, env = deployment
    run_env, log = ci_environment(tmp_path, env, 'verde', target)
    result = run(dict(run_env, DRAMAMUSE_DEPLOY_SUITE='1'))
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'suite pulada' not in result.stdout
    assert log.exists()


def test_suite_pulada_ainda_exige_o_healthcheck(deployment, tmp_path):
    prod, _source, _old, target, env = deployment
    run_env, log = ci_environment(tmp_path, env, 'verde', target)
    quebrado = tmp_path / 'installer-cli-quebrada'
    quebrado.write_text('#!/bin/sh\nset -eu\nmkdir -p "$1/.venv/bin"\n'
                        'printf "#!/bin/sh\\nexit 7\\n" > "$1/.venv/bin/dramamuse"\n'
                        'chmod +x "$1/.venv/bin/dramamuse"\n')
    quebrado.chmod(0o755)
    result = run(dict(run_env, DRAMAMUSE_INSTALLER=str(quebrado)))
    assert result.returncode != 0
    assert not log.exists()
    assert not prod.is_symlink()
    assert git(prod, 'rev-parse', 'HEAD') != target


def _uv_recorder(tmp_path, suite_log):
    uv_calls = tmp_path / 'uv-calls.jsonl'
    fake_uv = tmp_path / 'uv-recorder'
    fake_uv.write_text(f'''#!{sys.executable}
import json, os, pathlib, sys
with open({str(uv_calls)!r}, 'a', encoding='utf-8') as f:
    f.write(json.dumps({{'cwd': os.getcwd(), 'argv': sys.argv[1:]}}) + '\\n')
if sys.argv[1] == 'sync':
    bin = pathlib.Path('.venv/bin')
    bin.mkdir(parents=True, exist_ok=True)
    test = bin / 'python'
    test.write_text('#!/bin/sh\\n: > ' + {str(suite_log)!r} + '\\n')
    cli = bin / 'dramamuse'
    cli.write_text('#!/bin/sh\\nexit 0\\n')
    test.chmod(0o755)
    cli.chmod(0o755)
''')
    fake_uv.chmod(0o755)
    return fake_uv, uv_calls


def test_ci_verde_pula_validation_e_instala_release_sem_extra_test(deployment, tmp_path):
    _prod, _source, _old, target, env = deployment
    run_env, suite_log = ci_environment(tmp_path, env, 'verde', target)
    fake_uv, uv_calls = _uv_recorder(tmp_path, suite_log)
    run_env.pop('DRAMAMUSE_INSTALLER', None)
    run_env['DRAMAMUSE_UV'] = str(fake_uv)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert not suite_log.exists()
    calls = [json.loads(line) for line in uv_calls.read_text(encoding='utf-8').splitlines()]
    syncs = [c for c in calls if c['argv'][:1] == ['sync']]
    assert [c['argv'] for c in syncs] == [['sync', '--frozen']]
    assert not Path(syncs[0]['cwd']).name.startswith('dramamuse-deploy-test-')


def test_suite_local_usa_extra_test_so_no_validation(deployment, tmp_path):
    _prod, _source, _old, target, env = deployment
    run_env, suite_log = ci_environment(tmp_path, env, 'falha', target)
    fake_uv, uv_calls = _uv_recorder(tmp_path, suite_log)
    run_env.pop('DRAMAMUSE_INSTALLER', None)
    run_env['DRAMAMUSE_UV'] = str(fake_uv)
    result = run(run_env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert suite_log.exists()
    calls = [json.loads(line) for line in uv_calls.read_text(encoding='utf-8').splitlines()]
    syncs = [c for c in calls if c['argv'][:1] == ['sync']]
    assert [c['argv'] for c in syncs] == [['sync', '--frozen'], ['sync', '--frozen', '--extra', 'test']]
    assert Path(syncs[1]['cwd']).name.startswith('dramamuse-deploy-test-')


def test_poda_releases_mantem_tres_mais_recentes_e_remove_antigas(deployment):
    prod, source, _old, _target, env = deployment
    releases_dir = prod.parent / 'active.releases'
    implantadas = []
    for i in range(5):
        if i > 0:
            (source / 'version').write_text(f'v{i}\n')
            git(source, 'commit', '-am', f'v{i}')
        result = run(env)
        assert result.returncode == 0, result.stderr + result.stdout
        atual = prod.resolve()
        implantadas.append(atual)
        ts = 1_700_000_000 + i * 10
        os.utime(atual, (ts, ts))
    assert set(releases_dir.glob('release-*')) == set(implantadas[-3:])
    for removida in implantadas[:-3]:
        assert not removida.exists()
    assert prod.resolve() == implantadas[-1]
    assert (prod / '.env').read_text() == 'fixture config, no secret\n'


def test_poda_releases_protege_release_dona_de_env_ou_chaves(deployment):
    prod, source, _old, _target, env = deployment
    releases_dir = prod.parent / 'active.releases'
    assert run(env).returncode == 0
    dona = prod.resolve()
    os.utime(dona, (1_700_000_000, 1_700_000_000))
    # Simula .env real vivendo dentro da release antiga (sem previous-*).
    (dona / '.env').unlink()
    (dona / '.env').write_text('env dentro da primeira release\n')
    for i in range(1, 5):
        (source / 'version').write_text(f'cfg-v{i}\n')
        git(source, 'commit', '-am', f'cfg-v{i}')
        result = run(env)
        assert result.returncode == 0, result.stderr + result.stdout
        atual = prod.resolve()
        os.utime(atual, (1_700_000_000 + i * 10, 1_700_000_000 + i * 10))
    assert dona.exists()
    assert (prod / '.env').resolve() == (dona / '.env').resolve()
    assert (prod / '.env').read_text() == 'env dentro da primeira release\n'
