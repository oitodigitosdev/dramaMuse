---
name: verify-dramamuse
description: "Drive dramaMuse, the local Python CLI that renders a 9:16 short and can verify or publish it. Use to install the checkout, inspect the historical season selector, render an independent placeholder offline, generate the daily modeled episode offline from a synthetic reference, write the season's script batch offline, sample the frame-0 cover, confirm a competitor mold has transcriptions, ffprobe/verificar an existing mp4, or show what publish would skip without calling Buffer."
---

# Verify dramaMuse

dramaMuse is a short-lived Python CLI (`dramamuse`, package `src/dramamuse`). There is no web UI and no server to keep up. An operator runs it from a checkout that is not production. Production code lives on the VPS at `/projetos/dramaMuse-prod` with data in `/projetos/dramaMuse-dados`. Never launch, edit, or point this harness at those directories.

The harness is `control-dramamuse` in this directory. It strips paid-API environment variables in-process, blocks TCP `connect` on doctor/season/publish-plan/verificar's in-process work, and has no `--publicar` path that reaches Buffer.

Two runs can proceed side by side only when each uses its own `--run-id` (scratch `/tmp/dramamuse-verify-<run-id>`) and its own episode folder. `dramamuse --verificar` snapshots the episode into a bundle and writes `verificacao.json`, `.verificacao-attempt.json`, and `prova.jpg` into the episode folder (plus `alertas/<UTC>-verificacao.json` when it rejects), so two verifies of the same folder race. The season selector only reads markdown; still run it on a scratch copy, not on the real segundo-cerebro season (`DRAMAMUSE_TEMPORADA`, default `/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01`).

## Launch

From the repo root (the directory that contains `pyproject.toml`):

```sh
.cursor/skills/verify-dramamuse/control-dramamuse launch
```

That runs `uv venv .venv` when `.venv` is missing, then `uv pip install --python .venv/bin/python -e ".[test]"`. It finds `uv` on `PATH` or, failing that, at `~/.local/bin/uv` (a non-interactive `ssh root@<vps> '<cmd>'` does not read `.profile`, so `uv` is not on `PATH` there). With neither, launch exits 2 with `"error"`. Ready means `.venv/bin/dramamuse --help` exits 0 and the help text contains `--verificar`. The command prints JSON with `"ready": true` and `"server": null`. No process is left behind. Later commands re-exec `.venv/bin/python` when that interpreter exists.

Teardown of a launch is not a process kill. Leave `.venv` in place across drives. `cleanup` does not remove `.venv`.

For an existing environment, check that `.venv` resolves inside this checkout before using it. The harness refuses a `.venv` whose resolved path is outside this checkout, before re-exec or install (exit 2). The forbidden prefix list also includes `/projetos/dramaMuse-prod.releases`. Never follow a production-linked venv. If it points elsewhere, leave it untouched and use a fresh clone and venv under `/tmp` for all drives.

Direct CLI recipes must run from an empty scratch cwd and a checkout without `.env` (check existence only, never read values). `env -i` does not prevent the CLI from loading dotenv. Pass `DRAMAMUSE_TEMPORADA=<synthetic-season>` inside `env -i` on every season-aware recipe; otherwise the default may read the real brain. Block networking with `unshare -n`.

## Doctor

Run this first whenever a drive looks wrong. It is read-only: it does not write evidence, does not create a scratch directory, and does not open the network.

```sh
.cursor/skills/verify-dramamuse/control-dramamuse doctor
```

Require `"ok": true`, `"importable": true`, `"prod_checkout_used": false`, `"network": false`, and absolute paths for `ffprobe` and `ffmpeg`. `modules` must include `dramamuse`, `dramamuse.cli`, `dramamuse.temporada`, `dramamuse.verificar`, `dramamuse.publicar`, and `dramamuse.contrato`. `sha` is `git rev-parse HEAD` of this checkout. A missing import or a missing `ffprobe`/`ffmpeg` exits 1 with `"error"` set; a failed import also sets `"importable": false`. Do not drive a checkout whose doctor failed.

## Drive

Run doctor before every fresh drive and again after failure. Direct CLI recipes require a clean snapshot and cwd without `.env`, an empty environment, `unshare -n`, and explicit scratch `DRAMAMUSE_TEMPORADA`/`RV_CEREBRO`; `env -i` alone does not prevent dotenv or default real-season lookup. Preserve reports and command/stdout/stderr/exit outside disposable media before cleanup.

Prefer the app's own commands, wrapped by the harness so the run stays offline. The real entry points are:

- Season selector, read-only: `python scripts/checar_s01.py --pasta <temporada>`. It uses `temporada.relatorio`: exactly one `proximo`, predecessor `feito`, `em_andamento`, `no_ar`, or `agendado`, and `pode_gerar` (explicit vetoes for `s01e11` and `s01e16`). Exit 1 on refusal, including ambiguity, negation, gap or two next episodes. JSON on stdout. This path does not call `preparar_geracao` or `rodar_lote`. `--diario <arquivo>` appends one line to that diary file; the 23:15 cron points it at the real segundo-cerebro diary, so the harness never passes it. `--verificacao` (refused together with `--gerar`) is the maintenance check: a season with no file saying `proximo` is legitimate, returning `ok` true, `pode_gerar` false, `estado` `sem_proximo`, `erro` null, the full `mapa`, `fonte` `cerebro`, and the selector's report on the committed synthetic fixture `tests/fixtures/s01-teste` under `fixture` (path overridable with `DRAMAMUSE_S01_FIXTURE`); a missing season or one with no `sNNeNN.md` falls back to that fixture with `fonte` `fixture`; every real refusal still exits 1. Without the flag the output is unchanged.
- Full offline generation: `dramamuse --dry-run --out <dir>` renders an independent daily avulso with placeholders; it does not select a season or write `temporada.json`. Supply a synthetic credited bed. The result must fail verification and is never publishable. `--temas` and `--limite` are inert in this EN flow. The CLI refuses `--abastecer-temas` and explicit `DRAMAMUSE_PERFIL=pt_40s` as removed legacy forms. `--modelar --referencia <id> --dry-run` is the modeled daily path; its recipe is `features/modelar-dry-run.md`. Historical `checar_s01.py --gerar` still compares output against a season id and is not proof of current generation; use it only for separate regression diagnosis.
- Season script batch, offline: `.venv/bin/dramamuse --escrever-temporada --dry-run --de <n> --ate <n> --saida <dir>` writes `roteiros/s01eNN.{json,md}`, `notas-gates.md`, and `arco.md`, and prints `episodios ok: N/M`; without `--dry-run` it exits with `FABRICA_SEM_REDE`. `--amostra-frame0 <dir>` renders a 1 s cover sample into `amostra.mp4`, `capa.jpg`, and `frame0.png`.
- Competitor mold, offline: `.venv/bin/dramamuse --conferir-molde <arquivo>` reads a markdown table and exits 1 with `REPROVADO molde` when a video row has no valid downloaded-video transcription. A pass prints `APROVADO molde: transcricoes dos videos baixados conferidas`. It does not download video and does not write the brain. `--raiz-transcricoes` redirects relative `.md` links. `--saida` writes a copy only after the check passes.
- Verify an episode folder: `.venv/bin/dramamuse --verificar <pasta>`. Exit 0 prints `APROVADO`; exit 1 prints `REPROVADO` and `FALHA` lines. It measures the folder through an artifact bundle and writes `.verificacao-attempt.json` and `verificacao.json` (schema 2, `policy`, `state`, `attempt`, `inventory`, `motivos`), plus `prova.jpg`; on rejection it also writes `alertas/<UTC>-verificacao.json`. A complete EN episode requires the current offline-bound Jev receipt, not the three-model panel. Title confinement is checked in the ASS source; text and legibility in MP4 pixels are NOT_MEASURED because OCR was removed. Duration is an editorial target, not a rejection window. Verification creates a sibling `.bundles/` snapshot as well: place copied episodes and bundles under a disposable root, preserve evidence externally, and remove that root after the final drive.
- Publish (do not run): `.venv/bin/dramamuse --publicar --episodio <pasta>` publishes an already verified folder and never generates — without `--episodio` it exits 1 with `recuso publicar sem --episodio`. `--dry-run --publicar` still publishes (measured 2026-11-01: it stopped only at the Buffer token gate). `--video-url` is refused (`external video URL cannot prove approved immutable media identity`). `--rascunho` is still a Buffer write. The harness never passes those flags.

Harness commands (repo root, JSON on stdout):

```sh
.cursor/skills/verify-dramamuse/control-dramamuse season \
  --dry-run --scaffold minimal --run-id <run-id>

.cursor/skills/verify-dramamuse/control-dramamuse verificar \
  --mp4 <episode>/short.mp4 \
  --evidence .cursor/skills/verify-dramamuse/evidence/verificar-mp4.json

.cursor/skills/verify-dramamuse/control-dramamuse publish-plan \
  --dry-run --pasta <episode> \
  --evidence .cursor/skills/verify-dramamuse/evidence/publicar-dry-run.json
```

`season` loads `scripts/checar_s01.py` and calls `main()` in-process without `--gerar`, with outbound TCP blocked. It compares the entire returned object (including complete ordered `mapa`, field presence and JSON types) with `temporada.relatorio` on the scratch. A selector success must also pass `preparar_geracao` read-only under the active `DRAMAMUSE_PERFIL`: this second gate checks the candidate's approved-script syntax/fit, not editorial quality or authorization. A preparation refusal exits 2 and preserves the original successful selector and its id, with a separate `preparation.error`. Legitimate negative selectors do not require preparation success.

`--scaffold minimal` creates explicitly synthetic verification inputs: `s01e11.md` status `em andamento. Na fila. Nao gerar de novo.` and `s01e12.md` status `proximo. Rascunho.`. These are not current states of real E11/E12. Pass `--pasta` only for an existing safe fixture with no secrets. The harness copies it under `/tmp/dramamuse-verify-<run-id>/`; it does not modify the source.

`verificar` always runs `ffprobe`, the faststart atom check (`moov` before `mdat`), and `ffmpeg silencedetect=n=-45dB:d=0.25`. It runs `python -m dramamuse.cli --verificar <pasta>` only when that folder already contains `roteiro.json` and the same `short.mp4`. It does not render a new episode. `dramamuse_verificar.motivos` is `motivos` from `verificacao.json` when the app wrote that key, else rebuilt from the failed `checagens` as `nome: valor (esperado ...)`; the rebuilt form drops the `nao medido; ` prefix the app adds to undriven checks. `dramamuse_verificar.files_added` names newly added paths in the folder; it does not report replacements of existing files.

`publish-plan` imports `dramamuse.publicar` to read `API_BUFFER` and the createPost mutation text and to build the `schedule` block offline: `proximo_horario_padrao()` plus `montar_input()` for youtube, tiktok, and instagram (placeholder metadata), so every service shows `mode` `customScheduled` at the same 18:00 BRT `dueAt`. `--agora <ISO 8601 with offset>` freezes the clock for a deterministic run. It does not call `publicar_episodio`, `subir_video`, `criar_post`, `organizacao`, or `listar_canais`.

Stable handles are CLI flags and JSON keys, not screen coordinates: `--verificar`, `--pasta`, `pode_gerar`, `id`, `publicou`, `audio_hz`, `faststart`, `trilha`.

## Evidence

Write proof JSON only under `.cursor/skills/verify-dramamuse/evidence/` (relative to the repo root). The proof for the season selector is `evidence/selecionar-episodio.json`. `cleanup` must leave that file in place.

The committed season proof is literal stdout captured from a synthetic minimal scaffold, not a hand-written historical status snapshot. `tests/test_evidence_selecao.py` reconstructs its complete `fixture_inputs` into a temporary directory and checks its hash, `fixture_status`, full selector and preparation with the current public APIs. It never reads the live clone. Historical copied E11/E12 status lines are not their present state.

Every new season result includes `fixture_status` copied from scratch, `fixture_inputs` (complete episode markdown plus README when present), the whole `selector`, `fixture_consistent`, and the separate `preparation` result. Inputs must be preserved outside the repo too: a Status-only replay cannot validate approved-script preparation. `fixture_sha256` covers the entire scratch tree, including any extra fixture files; embedded inputs cover the selector's markdown, not arbitrary binary files.

A passing season proof has all of:

- `command` `season`, `dry_run` true, `published` false, `generated` false, `network` false
- `fixture_unchanged` and `fixture_consistent` true
- app `exit_code` 0 and `harness_exit_code` 0
- `selector` exactly equal to `relatorio` of those inputs, with `pode_gerar` true
- `preparation.checked` and `preparation.ok` true, with the active profile recorded
- scaffold `selector.id` `s01e12` and `selector.anterior` `s01e11`
- `app_command` containing `scripts/checar_s01.py` and `--pasta`, not `--gerar`

Negative selector results exit 1 with their original report and complete map (or empty map on unreadable input). Do not infer that `escolher` has no candidate: `pode_gerar` can veto E11, and preparation can refuse a script after selection succeeds. Inconsistency, missing fields, partial maps or preparation divergence exit 2 with `ok` false and an explicit error.

Routine season recipes intentionally omit `--evidence` so they cannot overwrite the versioned proof. Capture stdout JSON, stderr, exit, command/cwd/SHA and source/scratch hashes to a new external audit directory. Use a fresh run id and preserve the inputs; do not call launch, generate, render or publish for this proof. The skill documents behavior and adds no authorization.

A passing mp4 proof has `probe.audio_codec` `aac`, `probe.audio_hz` 48000, `probe.faststart` true, and `dramamuse_verificar.checagens_foco` entries for `audio_hz`, `faststart`, `codecs`, and `trilha` when the full episode folder was verified. `trilha` is the silence gate: any silence start below -45 dB lasting more than 0.25 s in the middle of the file fails it. Capture both the ffprobe block and the `dramamuse --verificar` stdout, not only the final `ok` bit.

A passing publish-plan proof has `files_changed` false, `published` false, `network` false, and `would_skip` naming `buffer_graphql`, `cloudinary_upload`, and `publicacao_json`. `ok` also requires `schedule.all_1800_brt` and `schedule.same_instant`; each `schedule.servicos.<service>` carries `mode` `customScheduled`, `dueAt`, and `dueAt_brt` `18:00`. Trust the before/after tree hash, not the flag name. `dramamuse --dry-run` on the generator still avoids the network inside the pipeline; the same flag on the CLI does not suppress `--publicar`.

Do not treat pytest as a substitute for these artifacts. `.venv/bin/pytest -q` is the offline regression suite and does not write this evidence directory.

## PR evidence packet (`scripts/evidencia_pr.sh`)

`scripts/evidencia_pr.sh <PR> <saida_dir> [mp4]` (bash, idempotent) runs the doctor, season, and verificar recipes above and writes one packet per PR into `<saida_dir>/pr-<PR>/`: `frame.png` (ffmpeg frame ~1 s in), `control-doctor.json`, `control-season.json` (`season --dry-run --scaffold minimal --run-id pr<PR>`, then `cleanup --run-id`), `control-verificar.json` (the `verificar --mp4` stdout), and `resumo.txt` (mp4 sha256, paths, per-step exit codes, an explicit note that OCR was removed). It appends one line to `<saida_dir>/index.md`, replacing this PR's previous line on a re-run, and exits non-zero when any piece is missing.

With no `[mp4]` it picks the newest `short.mp4` under `$DRAMAMUSE_DADOS/out` (default `/projetos/dramaMuse-dados`, read-only) and copies it to a scratch dir before driving the harness: `verificar` refuses mp4 paths under `/projetos/*`, and `--evidence` only accepts the repo `evidence/` directory, so the captured stdout is the proof. It runs `launch` first when `.venv/bin/dramamuse` is missing and never publishes. Needs `ffmpeg` and `ffprobe`; no OCR engine is used.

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

Run the boundary regression offline: `python3 .cursor/skills/verify-dramamuse/test_control.py`. It proves production-linked venvs are refused before install or interpreter execution.

The helper is executable and lives at `.cursor/skills/verify-dramamuse/control-dramamuse`. Invoke it from the repo root with no extra wrapper. `--help` and `<subcommand> --help` document every flag. Every subcommand prints one JSON object on stdout. Failures also print a one-line reason on stderr and set `"ok": false` and `"error"`.

| Subcommand | What it does | Network / spend |
|---|---|---|
| `launch` | editable install into `.venv` | PyPI only, no paid media APIs |
| `doctor` | import tree, `ffprobe`, git sha | none, read-only |
| `season --dry-run` | `scripts/checar_s01.py --pasta` on a scratch fixture | refuses without `--dry-run`; refuses `--gerar` |
| `verificar --mp4` | ffprobe, faststart, silencedetect, optional `--verificar` | none |
| `publish-plan --dry-run` | hash the episode folder and list skipped calls | refuses without `--dry-run` |
| `cleanup --run-id` | `rm` the matching `/tmp/dramamuse-verify-*` directory | none |

Exit 2 is a harness misuse (missing `--dry-run`, prod path, bad run id, evidence path outside the evidence directory), inconsistent selector evidence, or a failed preparation gate. Exit 1 is a real selector refusal or a failed mp4 contract. The harness returns exit 2 instead of running if a path resolves under `/projetos/dramaMuse-prod`, `/projetos/dramaMuse-dados`, or `/projetos/dramaMuse`.

## Additional offline surfaces

[Avulso](features/avulso.md) covers independent Markdown and local refusal gates under the current Jev flow. [Modeled daily episode](features/modelar-dry-run.md) covers `--modelar` from a synthetic collected reference, including the empty-root fallback and the channel-owned post. [Coletar virais](features/coletar-virais.md) covers the offline refusal when `treg` is absent. [Local diagnostics](features/diagnosticos-offline.md) covers calibration with supplied metrics and a molde with synthetic local transcripts. Keep scratch season paths explicit; never download media or invoke paid providers in these recipes.

## Maintenance

When the CLI flags, the season rules, or the `--verificar` checks change, update this skill and `features/` with `/maintain-verification-skill`. Do not invent a cadence here.
