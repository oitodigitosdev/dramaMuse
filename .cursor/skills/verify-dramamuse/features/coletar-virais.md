# Coletar virais

`--coletar-virais` downloads niche reference videos and asks Gemini for a storyboard. Without `treg` the command exits 1 before any download or spend, and writes no reference files. The success path is paid and outside this map.

## Sub-features

- `coleta-refuse-treg` exits 1 when `DRAMAMUSE_TREG`, `PATH` and `~/.local/bin/treg` do not provide the helper, before any download or Gemini call.
- `coleta-options` accepts `--termos`, `--limite`, `--min-views` and `--teto-usd` only after configuration succeeds; they do not bypass the missing binary.
- `coleta-spend` is the configured download and storyboard path. Do not drive it in this pass.

## How to get to it (user POV)

- Run `<checkout>/.venv/bin/dramamuse --coletar-virais`.
- Add `--termos <arquivo>` for search terms, `--limite <n>` for candidates, `--min-views <n>` for the floor, and `--teto-usd <valor>` for the treg cost cap.
- `DRAMAMUSE_DADOS` points at the data root that holds `referencias/`. Do not point it at `/projetos/dramaMuse-dados`.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- The isolated environment has no `treg` on `PATH`, no `DRAMAMUSE_TREG`, and no paid key. This is the default with `env -i` and `unshare -n`; do not install `treg` to make the refusal pass.
- `<scratch>/dados` is an empty data root you created for this run, outside `/projetos`.

- **Refuse without treg.** From a scratch cwd run `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 DRAMAMUSE_DADOS=<scratch>/dados unshare -n <checkout>/.venv/bin/dramamuse --coletar-virais`. Exit code `1` and stdout starts `FALHA coleta de virais: treg nao encontrado: defina DRAMAMUSE_TREG, ponha o treg no PATH ou em ~/.local/bin/treg`.
- **No files.** `<scratch>/dados/referencias/` stays absent or empty; no `meta.json`, `transcricao.vtt`, `frases.json` or `storyboard.json` is written.
- **Proof.** Capture command, stdout, stderr and exit in an external audit directory. This proves the configuration refusal, not the download path.

## Gotchas

- The success path needs `treg` plus a Gemini key and spends money. It is `verified-unreachable` in this pass; say so with the missing prerequisite, do not fake a download.
- `--teto-usd` is a treg cost cap here, not the avulso image budget. A value does not make the command work without `treg`.
- Re-running the same collection does not create a second folder for the same `aweme_id`; that is not a substitute for the configured path.
- Never point the data root at production and never publish a collected reference.
