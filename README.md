# dramaMuse

Gera um capítulo por dia de *The Night Road Tapes* (perfil padrão `en_folclore`, limites em `src/dramamuse/contrato.py`), verifica o MP4 final (`--verificar`) e publica em passo separado (`--publicar`).

## Setup e comandos

```sh
uv sync --frozen --extra test
.venv/bin/pytest -q
.venv/bin/dramamuse --help
.venv/bin/dramamuse --out out --dry-run
.venv/bin/dramamuse --verificar out/<slug>
```

## Notas operacionais

- `--dry-run` usa placeholders offline e reprova no `--verificar` por projeto.
- `--publicar` exige episódio já verificado (`verificacao.json` ok com `sha256` igual ao `short.mp4`), recusa `--video-url` externo e recusa `--dry-run` (use `.cursor/skills/verify-dramamuse/control-dramamuse publish-plan --dry-run`).
- OCR do verificador é amostral (não substitui inspeção visual de `prova.jpg`); requer `ffmpeg`, `ffprobe` e `tesseract-ocr` (`eng`).
- `DRAMAMUSE_MAX_REQUESTS` é teto operacional por execução (não orçamento em USD). Para limpar episódio esgotado em `recuperacao.json`, remova `recuperacao.json` e os artefatos da etapa no destino.
- Produção e rollback: `DEPLOY.md`. Sandbox local: `docs/LANE_LOCAL.md`.
