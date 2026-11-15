# dramaMuse verification map

This directory is the maintained source for verifying the operator-facing behavior of dramaMuse. Read the index before driving the CLI, then use the matching feature file as the recipe. There is no browser UI. The operator is the user.

## Baseline preconditions

- Work in a git checkout of `marcoscoelhov/dramaMuse` that is not `/projetos/dramaMuse-prod`, `/projetos/dramaMuse-dados`, or `/projetos/dramaMuse`.
- Use an isolated checkout and its own venv. The harness exits 2 when `.venv` resolves outside that checkout, including a symlink into `/projetos/dramaMuse-prod.releases`. Leave that link untouched. Run `control-dramamuse launch` once when the environment is missing.
- For direct CLI recipes, use an empty scratch cwd, a checkout without `.env`, a clean environment and `unshare -n`. Explicitly set `DRAMAMUSE_TEMPORADA=<synthetic-season>` inside `env -i` for every season-aware command; do not inherit or fall back to a real brain path.
- Run `control-dramamuse doctor` and require `ok`, `importable`, `ffprobe`, `ffmpeg`, and `network: false`.
- Put `control-dramamuse` on the command line as `.cursor/skills/verify-dramamuse/control-dramamuse` from the repo root.
- Give every season drive its own `--run-id`. Scratch lives only at `/tmp/dramamuse-verify-<run-id>`.
- Never drive the production cron, `scripts/job_diario.sh`, or a folder under `/projetos`.

## Driving conventions

- Start every recipe from the baseline unless its preconditions say otherwise.
- Treat every command as literal. Keep flags and JSON keys unchanged.
- Season selection goes through `control-dramamuse season --dry-run`, which runs `scripts/checar_s01.py` without `--gerar`.
- mp4 checks go through `control-dramamuse verificar --mp4`.
- Publish checks go through `control-dramamuse publish-plan --dry-run` only.
- Do not remove proof JSON during cleanup. Cleanup deletes the scratch directory and nothing in `../evidence/`.

## Proof and skip reporting

- Capture the command, the JSON stdout, and the exit code.
- Season proof includes `selector` (the app's JSON) and `fixture_unchanged`.
- mp4 proof includes the ffprobe block and, when the episode folder is complete, the `dramamuse --verificar` stdout plus the focused checks `audio_hz`, `faststart`, `codecs`, and `trilha`.
- Publish proof includes `files_changed: false`, the `would_skip` list, and `schedule.all_1800_brt`/`schedule.same_instant` true. A dry-run that writes `publicacao.json` is a failure.
- Record the feature id (`selecionar-episodio`, `verificar-mp4`, `publicar-dry-run`, `lote-dry-run`, `gerar-roteiros-dry-run`, `amostra-frame0`, `conferir-molde`) on the artifact.
- Report an unreachable path with the command you ran and the unmet precondition. Do not mark a skipped entry point verified via a different path.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the operator-visible behavior. It then uses exactly four H2 sections in this order.

1. `Sub-features` lists short IDs with one line for each behavior.
2. `How to get to it (user POV)` lists every operator entry point.
3. `Driving it with control-dramamuse` starts with `Preconditions:` and uses labeled bullets that pair each operator action with an exact command and observable result.
4. `Gotchas` lists traps that can waste or invalidate a verification run.

Keep implementation essays out of the map. Name only operator paths, flags, required state, commands, and observable proof.

## Features

- [Selecionar episódio da temporada](./selecionar-episodio.md) covers the read-only season selector, the minimal fixture, and the refusal to generate or publish.
- [Verificar o mp4](./verificar-mp4.md) covers 48 kHz AAC, faststart, the silence gate, and the rest of the complete-episode checks on an existing episode.
- [Publicar (dry-run)](./publicar-dry-run.md) covers the publish path as a dry-run that must skip Buffer, Cloudinary, and `publicacao.json`.
- [Gerar episódio em dry-run](./lote-dry-run.md) covers the offline placeholder episode of the season and why it is not a publishable episode.
- [Gerar o lote de roteiros da temporada](./gerar-roteiros-dry-run.md) covers `--escrever-temporada --dry-run`: scripts, gate columns, and the arc report, with no model call.
- [Amostrar o frame 0 com a capa](./amostra-frame0.md) covers `--amostra-frame0`: the one-second clip, the cover, and the extracted frame.
- [Conferir o molde](./conferir-molde.md) covers `--conferir-molde`: a competitor table is accepted only when each video row links a downloaded-video transcription.
