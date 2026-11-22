# Coletar virais

`--coletar-virais` downloads niche videos and asks Gemini for a storyboard. Without `treg` on `PATH` it exits 1 before any download or spend. The success path is outside this pass.

## Sub-features

- `coleta-refuse-treg` exits 1 when the isolated `PATH` has no `treg`, and writes no reference files.
- `coleta-spend` is the configured download and storyboard path. Do not drive it.

## How to get to it (user POV)

- Run `<checkout>/.venv/bin/dramamuse --coletar-virais`.
- Optional `--termos`, `--limite`, `--min-views`, and `--teto-usd` only apply after configuration succeeds. Do not use them to "try a small spend".
- Do not point the data root at `/projetos/dramaMuse-dados`.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok` before the drive.
- Use the isolation in SKILL.md. `PATH` is `/usr/bin:/bin`, so `~/.local/bin/treg` is not visible. Set `DRAMAMUSE_DADOS` to an empty scratch directory. Run under `unshare -n`.

- **Refuse before spend.** Run `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 DRAMAMUSE_TEMPORADA=<scratch-season> RV_CEREBRO=<scratch-season> DRAMAMUSE_DADOS=<scratch-dados> unshare -n <checkout>/.venv/bin/dramamuse --coletar-virais --out <scratch>/out`. Exit code `1`. Stdout is `FALHA coleta de virais: treg nao encontrado: defina DRAMAMUSE_TREG, ponha o treg no PATH ou em ~/.local/bin/treg`. The scratch data root stays empty.
- **Configured path.** Do not mark this verified. The prerequisite is a real `treg` binary and `GEMINI_API_KEY`, and that route spends. It was not driven.
- **Proof.** Capture stdout, stderr, the exit code, and an empty file list for the scratch data root. This proves the closed refusal, not a collected reference.

## Gotchas

- A shell that inherits `PATH` may find `treg` in `~/.local/bin`. The isolated recipe hides it on purpose. Do not drop `env -i` to "make coleta work".
- The next source gate, after `treg` is found, is a missing `GEMINI_API_KEY`. This isolated drive does not reach that message.
- Success writes under `DRAMAMUSE_DADOS/referencias`. An unset data root uses the current directory. Never run this against production data.
