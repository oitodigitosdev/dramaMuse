#!/bin/sh
# Job das 18:00 BRT — PROPOSTA NO REPO, NAO INSTALADO.
#
# NAO e cron: nenhum agendador e tocado por este arquivo, e ele nao deve ser
# instalado sem autorizacao separada do Jarvis. Nao publica (sem Cloudinary,
# sem Buffer), nao chama MiniMax, Gemini nem LLM de roteiro, e nao escreve em
# /projetos nem em /root/dramaMuse.
#
# O que ele faz: BUSCA o roteiro que a fabrica ja aprovou pelos gates na pasta
# da temporada (secao `## Roteiro dos gates`), copia para o destino com
# `aprovado_jarvis: false` e `aprovado_pelos_gates: true`, grava
# `plano-imagens.json` (2 prompts por cena, sem gerar imagem) e a capa local
# (`capa.jpg`, Pillow). Nenhum render, nenhuma publicacao: o video continua
# sendo trabalho do job das 20:30, e publicar e passo manual.
#
# Destino padrao: DRAMAMUSE_PLANO_DIR, senao $APP/out/plano-18h.
set -eu

APP="${DRAMAMUSE_APP:-$(cd "$(dirname "$0")/.." && pwd)}"
TEMPORADA="${DRAMAMUSE_TEMPORADA:-/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01}"
DESTINO="${DRAMAMUSE_PLANO_DIR:-$APP/out/plano-18h}"
PY="$APP/.venv/bin/python"

if [ ! -x "$PY" ]; then
    echo "$(date -Is) FALHA: sem venv em $APP/.venv (uv venv + uv pip install -e '.[test]')"
    exit 1
fi

mkdir -p "$DESTINO"

set +e
SAIDA=$("$PY" - "$TEMPORADA" "$DESTINO" << 'PY'
import json
import os
import sys

from dramamuse import fabrica

pasta, destino = sys.argv[1], sys.argv[2]
try:
    rel = fabrica.buscar_e_planejar(pasta, destino, episodio_id=None)
except fabrica.RecusaFabrica as exc:
    sys.stderr.write(f"recusa: {exc}\n")
    sys.exit(1)
except (OSError, ValueError) as exc:
    sys.stderr.write(f"falha ao ler/gravar: {type(exc).__name__}: {exc}\n")
    sys.exit(1)
if os.path.exists(os.path.join(destino, "publicacao.json")):
    sys.stderr.write("FALHA: este passo nao publica e nao cria publicacao.json\n")
    sys.exit(1)
print(f"PLANEJADO {rel['id']} roteiro={rel['roteiro']} plano={rel['plano_imagens']} capa={rel['capa']}")
print(json.dumps({"id": rel["id"], "publicou": rel["publicou"],
                  "chamou_imagem": rel["chamou_imagem"],
                  "chamou_llm": rel["chamou_llm"]}, ensure_ascii=False))
PY
)
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "$(date -Is) FALHA: buscar_e_planejar saiu com codigo $rc (nada publicado, nada gerado)"
    exit "$rc"
fi

echo "$(date -Is) $SAIDA"
echo "$(date -Is) fim: roteiro dos gates buscado e plano local gravado; sem render, sem publicacao"
