#!/bin/sh
set -eu
PROD=${DRAMAMUSE_PROD:-/projetos/dramaMuse-prod}
REPO=${DRAMAMUSE_REPO:-https://github.com/marcoscoelhov/dramaMuse.git}
LOCK=${DRAMAMUSE_DEPLOY_LOCK:-/tmp/dramamuse.lock}

fail() { printf '%s\n' "$*" >&2; exit 1; }
[ "$#" -eq 0 ] || fail 'usage: deploy.sh (configuration via DRAMAMUSE_* environment)'
case "$PROD" in /*) ;; *) fail 'DRAMAMUSE_PROD must be an absolute path' ;; esac
PROD=${PROD%/}
[ -n "$PROD" ] || fail 'root cannot be a deployment directory'
exec 9>"$LOCK"
flock -n 9 || fail 'job/deploy lock busy; retry after it finishes'
# O wrapper vivo do cron nunca pode ficar atras do codigo implantado: uma copia
# congela e perde os ramos novos quando o deploy troca o symlink de $PROD.
# Lista separada por ':'; caminho inexistente e ignorado (CI e maquinas sem cron);
# valor vazio desliga.
WRAPPERS=${DRAMAMUSE_WRAPPERS-/root/hermes-work/dramamuse-job-en.sh:/root/hermes-work/dramamuse-job-2030-en.sh:/root/hermes-work/dramamuse-coleta.sh}
rest=$WRAPPERS
while [ -n "$rest" ]; do
    case "$rest" in
        *:*)
            wrapper=${rest%%:*}
            rest=${rest#*:}
            ;;
        *)
            wrapper=$rest
            rest=''
            ;;
    esac
    [ -n "$wrapper" ] || continue
    if [ ! -e "$wrapper" ] && [ ! -L "$wrapper" ]; then
        continue
    fi
    name=${wrapper##*/}
    if [ -L "$wrapper" ] && [ "$(readlink -- "$wrapper")" = "$PROD/scripts/$name" ]; then
        continue
    fi
    fail "wrapper vivo $wrapper nao e link para $PROD/scripts/$name; troque por: ln -sfn \"$PROD/scripts/$name\" \"$wrapper\""
done
if [ -e "$PROD" ] || [ -L "$PROD" ]; then
    git -C "$PROD" rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail 'active path is not a git checkout'
    [ -z "$(git -C "$PROD" status --porcelain)" ] || fail 'dirty active checkout; preserve and reconcile operational edits before deploy'
    OLD=$(readlink -f "$PROD")
    CURRENT=$(git -C "$PROD" rev-parse HEAD)
else
    OLD=
    CURRENT=
fi
# Antes de clonar, pergunte ao remoto qual e o main: se for o mesmo commit do
# checkout ativo, limpo e com a CLI instalada, nao ha o que preparar. Qualquer
# duvida (sem rede, timeout, saida estranha) cai no clone normal, que recheca.
if [ -n "$CURRENT" ] && [ -x "$PROD/.venv/bin/dramamuse" ]; then
    REMOTE_SHA=
    if REMOTE_MAIN=$(timeout 30 git ls-remote "$REPO" refs/heads/main 2>/dev/null); then
        while read -r sha ref rest; do
            [ "$ref" = refs/heads/main ] || continue
            REMOTE_SHA=$sha
            break
        done <<EOF
$REMOTE_MAIN
EOF
    fi
    case "$REMOTE_SHA" in
        ''|*[!0-9a-f]*) REMOTE_SHA= ;;
    esac
    if [ "${#REMOTE_SHA}" -ne 40 ] && [ "${#REMOTE_SHA}" -ne 64 ]; then
        REMOTE_SHA=
    fi
    if [ -n "$REMOTE_SHA" ] && [ "$REMOTE_SHA" = "$CURRENT" ]; then
        printf 'already active %s\n' "$CURRENT"
        exit 0
    fi
fi
RELEASES="$PROD.releases"
mkdir -p "$RELEASES"
CANDIDATE=$(mktemp -d "$RELEASES/release-XXXXXXXX")
LINK="$PROD.next.$$"
BACKUP=
VALIDATION=
cleanup() {
    code=$?
    trap - EXIT HUP INT TERM
    rm -f "$LINK"
    [ -z "$VALIDATION" ] || rm -rf "$VALIDATION"
    ACTIVE=0
    if [ -L "$PROD" ] && [ "$(readlink "$PROD")" = "$CANDIDATE" ]; then
        ACTIVE=1
    fi
    if [ "$ACTIVE" -eq 0 ] && [ -n "$BACKUP" ] && [ ! -e "$PROD" ] && [ ! -L "$PROD" ]; then
        mv "$BACKUP" "$PROD"
    fi
    if [ "$ACTIVE" -eq 0 ]; then
        rm -rf "$CANDIDATE"
    fi
    exit "$code"
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM

git clone -q --no-hardlinks --no-checkout "$REPO" "$CANDIDATE"
TARGET=$(git -C "$CANDIDATE" rev-parse refs/remotes/origin/main)
# Rechecagem: o main pode ter voltado ou a consulta acima pode ter sido incerta.
if [ "$CURRENT" = "$TARGET" ] && [ -x "$PROD/.venv/bin/dramamuse" ]; then
    printf 'already active %s\n' "$TARGET"
    exit 0
fi
git -C "$CANDIDATE" checkout -q --detach "$TARGET"
if [ -n "${DRAMAMUSE_INSTALLER:-}" ]; then
    "$DRAMAMUSE_INSTALLER" "$CANDIDATE"
else
    command -v ffmpeg >/dev/null || fail 'ffmpeg system dependency missing'
    command -v ffprobe >/dev/null || fail 'ffprobe system dependency missing'
    # O deploy roda sem o PATH interativo (uv mora em ~/.local/bin): ache o uv aqui.
    UV=${DRAMAMUSE_UV:-$(command -v uv || echo "${HOME:-/root}/.local/bin/uv")}
    [ -x "$UV" ] || fail "uv not found at $UV; set DRAMAMUSE_UV=/path/to/uv"
    (unset PYTHONPATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT
     cd "$CANDIDATE" && "$UV" lock --check && "$UV" sync --frozen)
fi
# A CI do GitHub (check run 'offline') ja validou o mesmo conteudo: um ancestral
# com a mesma arvore tambem vale (incluindo o segundo pai de um merge de promocao,
# enquanto a CI do push na main pode ainda estar rodando). Qualquer duvida (sem gh,
# sem auth, erro de rede, JSON inesperado) mantem a suite local, e
# DRAMAMUSE_DEPLOY_SUITE=1 a forca sempre.
CI_VERDE=
ci_verde() {
    [ "${DRAMAMUSE_DEPLOY_SUITE:-0}" = 0 ] || return 1
    GH=${DRAMAMUSE_DEPLOY_GH-gh}
    [ -n "$GH" ] || return 1
    command -v "$GH" >/dev/null 2>&1 || return 1
    ARVORE=$(git -C "$CANDIDATE" rev-parse "$TARGET^{tree}") || return 1
    for commit in $(git -C "$CANDIDATE" rev-list --max-count=50 "$TARGET"); do
        [ "$(git -C "$CANDIDATE" rev-parse "$commit^{tree}" 2>/dev/null)" = "$ARVORE" ] || continue
        saida=$(timeout 30 "$GH" api "repos/marcoscoelhov/dramaMuse/commits/$commit/check-runs" 2>/dev/null) || continue
        printf '%s\n' "$saida" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    runs = data["check_runs"] if isinstance(data, dict) else None
    ok = isinstance(runs, list) and any(
        isinstance(r, dict)
        and r.get("name") == "offline"
        and r.get("status") == "completed"
        and r.get("conclusion") == "success"
        for r in runs
    )
except Exception:
    ok = False
sys.exit(0 if ok else 1)
' 2>/dev/null || continue
        CI_VERDE=$commit
        return 0
    done
    return 1
}
if [ -n "${DRAMAMUSE_HEALTHCHECK:-}" ]; then
    "$DRAMAMUSE_HEALTHCHECK" "$CANDIDATE"
else
    # O harness recusa caminhos de producao, inclusive releases candidatas.
    # Teste o mesmo commit em /tmp; a venv da release fica no endereco final.
    if ci_verde; then
        printf 'CI verde em %s (mesma arvore); suite pulada\n' "$(printf '%s' "$CI_VERDE" | cut -c1-7)"
    else
        VALIDATION=$(mktemp -d /tmp/dramamuse-deploy-test-XXXXXXXX)
        git clone -q --no-hardlinks "$CANDIDATE" "$VALIDATION"
        [ "$(git -C "$VALIDATION" rev-parse HEAD)" = "$TARGET" ] || fail 'validation HEAD differs from candidate'
        UV=${DRAMAMUSE_UV:-$(command -v uv || echo "${HOME:-/root}/.local/bin/uv")}
        [ -x "$UV" ] || fail "uv not found at $UV; set DRAMAMUSE_UV=/path/to/uv"
        (unset PYTHONPATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT
         cd "$VALIDATION" && "$UV" lock --check && "$UV" sync --frozen --extra test)
        (unset PYTHONPATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT
         cd "$VALIDATION" && unshare --net .venv/bin/python -m pytest -q)
        [ -z "$(git -C "$VALIDATION" status --porcelain)" ] || fail 'validation modified tracked files or added untracked files'
    fi
    (unset PYTHONPATH VIRTUAL_ENV
     cd "$CANDIDATE" && .venv/bin/dramamuse --help >/dev/null)
fi
[ -x "$CANDIDATE/.venv/bin/dramamuse" ] || fail 'installer did not produce the CLI'
[ -z "$(git -C "$CANDIDATE" status --porcelain)" ] || fail 'candidate modified tracked files or added untracked files'
if [ -n "$OLD" ]; then
    [ -z "$(git -C "$PROD" status --porcelain)" ] || fail 'active checkout became dirty during preparation'
    [ "$(git -C "$PROD" rev-parse HEAD)" = "$CURRENT" ] || fail 'active HEAD changed during preparation'
    if [ ! -L "$PROD" ]; then
        BACKUP="$RELEASES/previous-$(date +%s)-$$"
        mv "$PROD" "$BACKUP"
        OLD="$BACKUP"
    fi
    for config in .env chaves; do
        if [ -e "$OLD/$config" ] || [ -L "$OLD/$config" ]; then
            [ ! -e "$CANDIDATE/$config" ] && [ ! -L "$CANDIDATE/$config" ] || fail 'candidate contains an operational configuration path'
            # Resolve o alvo real: um symlink para dentro da release antiga vira
            # uma corrente que quebra quando essa release e apagada.
            CONFIG_TARGET=$(readlink -f "$OLD/$config") || fail "cannot resolve $config at $OLD/$config"
            if [ -z "$CONFIG_TARGET" ] || [ ! -e "$CONFIG_TARGET" ]; then
                fail "operational configuration $config is a broken link: $OLD/$config -> $CONFIG_TARGET"
            fi
            ln -s "$CONFIG_TARGET" "$CANDIDATE/$config"
        fi
    done
fi
ln -s "$CANDIDATE" "$LINK"
mv -Tf "$LINK" "$PROD"
podar_releases() {
    keep=3
    count=0
    for d in "$RELEASES"/release-*; do
        [ -d "$d" ] && [ ! -L "$d" ] || continue
        count=$((count + 1))
    done
    [ "$count" -gt "$keep" ] || return 0
    if command -v python3 >/dev/null 2>&1; then
        python3 - "$RELEASES" "$CANDIDATE" "$OLD" "$keep" <<'PY' || printf 'warning: failed to prune old releases\n' >&2
import os
import shutil
import sys

releases_dir, candidate, old, keep = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
releases_real = os.path.realpath(releases_dir)
protected = {os.path.realpath(p) for p in (candidate, old) if p}
for base in (candidate, old):
    if not base:
        continue
    for cfg in (".env", "chaves"):
        alvo = os.path.join(base, cfg)
        if os.path.lexists(alvo):
            real = os.path.realpath(alvo)
            if real.startswith(releases_real + os.sep):
                rel = os.path.relpath(real, releases_real).split(os.sep, 1)[0]
                if rel.startswith("release-"):
                    protected.add(os.path.join(releases_real, rel))
entries = []
for name in os.listdir(releases_dir):
    if not name.startswith("release-"):
        continue
    path = os.path.join(releases_dir, name)
    if os.path.islink(path) or not os.path.isdir(path):
        continue
    entries.append((os.stat(path).st_mtime_ns, path))
entries.sort(key=lambda item: item[0], reverse=True)
keep_set = {path for _mtime, path in entries if os.path.realpath(path) in protected}
for _mtime, path in entries:
    if len(keep_set) >= keep:
        break
    keep_set.add(path)
for _mtime, path in entries:
    if path not in keep_set:
        shutil.rmtree(path)
PY
    fi
}
podar_releases
printf 'active %s at %s\n' "$TARGET" "$CANDIDATE"
[ -z "$OLD" ] || printf 'previous release retained at %s\n' "$OLD"
