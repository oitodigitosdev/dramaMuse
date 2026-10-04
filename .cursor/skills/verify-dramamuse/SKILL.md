---
name: verify-dramamuse
description: "Drive dramaMuse, the local Python CLI that renders a 9:16 short and can verify or publish it. Use to install the checkout, select the next season episode in dry-run, ffprobe/verificar an existing mp4, or show what publish would skip without calling Buffer."
---

# Verify dramaMuse

dramaMuse is a short-lived Python CLI (`dramamuse`, package `src/dramamuse`). There is no web UI and no server to keep up. An operator runs it from a checkout that is not production. Production code lives on the VPS at `/projetos/dramaMuse-prod` with data in `/projetos/dramaMuse-dados`. Never launch, edit, or point this harness at those directories.

The harness is `control-dramamuse` in this directory. It strips paid-API environment variables in-process, blocks TCP `connect` on doctor/season/publish-plan/verificar's in-process work, and has no `--publicar` path that reaches Buffer.

Two runs can proceed side by side only when each uses its own `--run-id` (scratch `/tmp/dramamuse-verify-<run-id>`) and its own episode folder. `dramamuse --verificar` writes `verificacao.json` and `prova.jpg` into the episode folder, so two verifies of the same folder race. The season selector only reads markdown; still run it on a scratch copy, not on the real segundo-cerebro season (`DRAMAMUSE_TEMPORADA`, default `/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01`).

## Launch

From the repo root (the directory that contains `pyproject.toml`):

```sh
.cursor/skills/verify-dramamuse/control-dramamuse launch
```

That runs `uv venv .venv` when `.venv` is missing, then `uv pip install --python .venv/bin/python -e ".[test]"`. Ready means `.venv/bin/dramamuse --help` exits 0 and the help text contains `--verificar`. The command prints JSON with `"ready": true` and `"server": null`. No process is left behind. Later commands re-exec `.venv/bin/python` when that interpreter exists.

Teardown of a launch is not a process kill. Leave `.venv` in place across drives. `cleanup` does not remove `.venv`.

## Doctor

Run this first whenever a drive looks wrong. It is read-only: it does not write evidence, does not create a scratch directory, and does not open the network.

```sh
.cursor/skills/verify-dramamuse/control-dramamuse doctor
```

Require `"ok": true`, `"importable": true`, `"prod_checkout_used": false`, `"network": false`, and absolute paths for `ffprobe` and `ffmpeg`. `modules` must include `dramamuse`, `dramamuse.cli`, `dramamuse.temporada`, `dramamuse.verificar`, and `dramamuse.publicar`. `sha` is `git rev-parse HEAD` of this checkout. A missing import or a missing `ffprobe`/`ffmpeg` exits 1 with `"error"` set. Do not drive a checkout whose doctor failed.

## Drive

Prefer the app's own commands, wrapped by the harness so the run stays offline. The real entry points are:

- Season selector, read-only: `python scripts/checar_s01.py --pasta <temporada>`. Exit 0 when exactly one episode is `proximo` and its predecessor is `feito` or `em_andamento`. Exit 1 when the folder refuses (gap, skip, missing folder). JSON on stdout. This path does not call `rodar_lote`.
- Full offline generation, not the default proof: `DRAMAMUSE_S01_GERAR=dry-run` makes `scripts/job_s01_cerebro.sh` add `--gerar --out <dir>`, which runs `rodar_lote(..., dry_run=True)`. That still renders a placeholder episode. Do not use it to prove the selector.
- Verify an episode folder: `.venv/bin/dramamuse --verificar <pasta>`. Exit 0 prints `APROVADO`; exit 1 prints `REPROVADO` and `FALHA` lines. It rewrites `<pasta>/verificacao.json` and `<pasta>/prova.jpg`.
- Publish (do not run): `.venv/bin/dramamuse --publicar` calls Buffer after `--verificar`. `--dry-run --publicar` still publishes. `--rascunho` is still a Buffer write. The harness never passes those flags.

Harness commands (repo root, JSON on stdout):

```sh
.cursor/skills/verify-dramamuse/control-dramamuse season \
  --dry-run --scaffold minimal --run-id <run-id> \
  --evidence .cursor/skills/verify-dramamuse/evidence/selecionar-episodio.json

.cursor/skills/verify-dramamuse/control-dramamuse verificar \
  --mp4 <episode>/short.mp4 \
  --evidence .cursor/skills/verify-dramamuse/evidence/verificar-mp4.json

.cursor/skills/verify-dramamuse/control-dramamuse publish-plan \
  --dry-run --pasta <episode> \
  --evidence .cursor/skills/verify-dramamuse/evidence/publicar-dry-run.json
```

`season` loads `scripts/checar_s01.py` and calls `main()` in-process without `--gerar`, with outbound TCP blocked. `--scaffold minimal` writes verification scaffolding under the scratch temporada: `s01e11.md` status `em andamento` and `s01e12.md` status `proximo`. Pass `--pasta` instead to copy an existing fixture. Both are copied or created only under `/tmp/dramamuse-verify-<run-id>/`.

`verificar` always runs `ffprobe`, the faststart atom check (`moov` before `mdat`), and `ffmpeg silencedetect=n=-45dB:d=0.25`. It runs `python -m dramamuse.cli --verificar <pasta>` only when that folder already contains `roteiro.json` and the same `short.mp4`. It does not render a new episode.

`publish-plan` imports `dramamuse.publicar` only to read `API_BUFFER` and the createPost mutation text. It does not call `publicar_episodio`, `subir_video`, `criar_post`, `organizacao`, or `listar_canais`.

Stable handles are CLI flags and JSON keys, not screen coordinates: `--verificar`, `--pasta`, `pode_gerar`, `id`, `publicou`, `audio_hz`, `faststart`, `trilha`.

## Evidence

Write proof JSON only under `.cursor/skills/verify-dramamuse/evidence/` (relative to the repo root). The proof for the season selector is `evidence/selecionar-episodio.json`. `cleanup` must leave that file in place.

A season proof is only as true as the Status lines it copied. The committed file `evidence/selecionar-episodio.json` must include `fixture_status` (those lines). `tests/test_evidence_selecao.py` writes them into a temp folder, not the real segundo-cerebro season, and requires `classificar_status` to match `selector.mapa`. If `selector.pode_gerar` is true, `escolher` must return `selector.id` and that line must classify as that `selector.classe`. A claim that an episode is `proximo` when the copied lines would not select it fails. Do not commit a scaffold stdout that names `s01e12` as `proximo` unless those copied lines really classify that way, and do not treat that scaffold as the production season.

The committed file records the copied lines for E10 (`avaliação, não publicado.`), E11 (`na fila`) and E12 (`na fila`). None of them is `proximo`, so `selector.id` is null and `selector.pode_gerar` is false.

A scaffold drive (not this committed file) still has:

- `command` `season`, `dry_run` true, `published` false, `generated` false, `network` false
- `fixture_unchanged` true
- `app_command` containing `scripts/checar_s01.py` and `--pasta`, and not containing `--gerar`
- `fixture_status` copied from the scratch temporada
- `selector.id` equal to what `escolher` returns on those lines, or null when the parser refuses

A passing mp4 proof has `probe.audio_codec` `aac`, `probe.audio_hz` 48000, `probe.faststart` true, and `dramamuse_verificar.checagens_foco` entries for `audio_hz`, `faststart`, `codecs`, and `trilha` when the full episode folder was verified. `trilha` is the silence gate: any silence start below -45 dB lasting more than 0.25 s in the middle of the file fails it. Capture both the ffprobe block and the `dramamuse --verificar` stdout, not only the final `ok` bit.

A passing publish-plan proof has `files_changed` false, `published` false, `network` false, and `would_skip` naming `buffer_graphql`, `cloudinary_upload`, and `publicacao_json`. Trust the before/after tree hash, not the flag name. `dramamuse --dry-run` on the generator still avoids the network inside the pipeline; the same flag on the CLI does not suppress `--publicar`.

Do not treat pytest as a substitute for these artifacts. `.venv/bin/pytest -q` is the offline regression suite and does not write this evidence directory.

## Cleanup

Kill nothing by process name. This harness does not daemonize. After a season drive, delete only the scratch directory for that run id:

```sh
.cursor/skills/verify-dramamuse/control-dramamuse cleanup \
  --run-id <run-id> \
  --evidence .cursor/skills/verify-dramamuse/evidence/selecionar-episodio.json
```

Require `"scratch_removed": true` when the scratch existed, and `"evidence_still_exists": true`. The scratch path must be `/tmp/dramamuse-verify-<run-id>` and nowhere else. Cleanup does not delete `.venv`, the evidence directory, episode folders the operator passed in, or anything under `/projetos`. Run cleanup after a failed season attempt too, so a second `--run-id` is not blocked by a leftover directory. If `season` itself raises before writing evidence, it already removes the scratch it created.

Confirm the evidence file is still on disk after cleanup (`test -f` on the path in `"evidence"`). A cleanup that deletes the proof is a failed run.

## Helpers

The helper is executable and lives at `.cursor/skills/verify-dramamuse/control-dramamuse`. Invoke it from the repo root with no extra wrapper. `--help` and `<subcommand> --help` document every flag. Every subcommand prints one JSON object on stdout. Failures also print a one-line reason on stderr and set `"ok": false` and `"error"`.

| Subcommand | What it does | Network / spend |
|---|---|---|
| `launch` | editable install into `.venv` | PyPI only, no paid media APIs |
| `doctor` | import tree, `ffprobe`, git sha | none, read-only |
| `season --dry-run` | `scripts/checar_s01.py --pasta` on a scratch fixture | refuses without `--dry-run`; refuses `--gerar` |
| `verificar --mp4` | ffprobe, faststart, silencedetect, optional `--verificar` | none |
| `publish-plan --dry-run` | hash the episode folder and list skipped calls | refuses without `--dry-run` |
| `cleanup --run-id` | `rm` the matching `/tmp/dramamuse-verify-*` directory | none |

Exit 2 is a harness misuse (missing `--dry-run`, prod path, bad run id, evidence path outside the evidence directory). Exit 1 is a real selector refusal or a failed mp4 contract. The harness returns exit 2 instead of running if a path resolves under `/projetos/dramaMuse-prod`, `/projetos/dramaMuse-dados`, or `/projetos/dramaMuse`.

## Maintenance

When the CLI flags, the season rules, or the `--verificar` checks change, update this skill and `features/` with `/maintain-verification-skill`. Do not invent a cadence here.
