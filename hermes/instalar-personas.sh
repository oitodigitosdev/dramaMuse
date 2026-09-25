#!/bin/sh
# Instala ou atualiza os bots do Jarvis (dr eggbot, Veredito, Product Idea Stress Test) no Hermes
# desta máquina, de forma aditiva: cria o profile se faltar (clone do default, sem tokens de
# mensageria), grava o SOUL.md versionado, instala as skills e liga o cwd ao clone do dramaMuse.
# Não apaga nada, não reinicia o gateway, não mexe no profile default.
# Uso (na VPS): sh /root/hermes-work/dramaMuse/hermes/instalar-personas.sh
set -eu
H=${HERMES:-$HOME/.local/bin/hermes}
BASE=$(cd "$(dirname "$0")" && pwd)
WORK=${HERMES_WORK_REPO:-/root/hermes-work/dramaMuse}
PROFILES=${HERMES_HOME_ROOT:-$HOME/.hermes}/profiles

descricao() {
    case "$1" in
        eggbot) echo "Desenha e cria bots (profiles) do Hermes: um trabalho, anti-trabalhos, voz, quando acorda." ;;
        veredito) echo "Assiste um vídeo de link e dá veredito ADOTAR/TESTAR/IGNORAR sobre a ferramenta mostrada." ;;
        stresstest) echo "Testa uma ideia de produto: premissas, evidência a favor/contra, suposição fatal, próximo teste." ;;
    esac
}

skills_de() {
    case "$1" in
        veredito) echo "continuidade-jarvis assistir-video" ;;
        *) echo "continuidade-jarvis" ;;
    esac
}

for p in eggbot veredito stresstest; do
    dir="$PROFILES/$p"
    if [ ! -f "$dir/config.yaml" ]; then
        "$H" profile create "$p" --clone --description "$(descricao "$p")"
    fi
    if [ -f "$dir/SOUL.md" ] && [ ! -f "$dir/SOUL.md.original" ]; then
        cp -p "$dir/SOUL.md" "$dir/SOUL.md.original"
    fi
    cp "$BASE/personas/$p/SOUL.md" "$dir/SOUL.md"
    mkdir -p "$dir/skills/jarvis"
    for s in $(skills_de "$p"); do
        rm -rf "$dir/skills/jarvis/$s"
        cp -r "$BASE/skills/$s" "$dir/skills/jarvis/$s"
    done
    "$H" -p "$p" config set terminal.cwd "$WORK" >/dev/null
    "$H" -p "$p" skills trust "$WORK" >/dev/null
    echo "ok $p: SOUL.md + skills ($(skills_de "$p")) + cwd $WORK"
done
