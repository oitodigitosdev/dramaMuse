---
name: verify-dramamuse
description: "Drive dramaMuse, the local Python CLI that renders a 9:16 short and can verify or publish it. Use to install the checkout, render an independent or modeled placeholder offline, sample the frame-0 cover, confirm a competitor mold has transcriptions, ffprobe/verificar an existing mp4, refuse collection without treg, or show what publish would skip without calling Buffer."
---

# Verify dramaMuse

dramaMuse is a short-lived Python CLI (`dramamuse`, package `src/dramamuse`). There is no web UI and no server to keep up. An operator runs it from a checkout that is not production. Production code lives on the VPS at `/projetos/dramaMuse-prod` with data in `/projetos/dramaMuse-dados`. Never launch, edit, or point this harness at those directories.

The harness is `control-dramamuse` in this directory. It strips paid-API environment variables in-process, blocks TCP `connect` on doctor/publish-plan/verificar's in-process work, and has no `--publicar` path that reaches Buffer.

No current subcommand creates a scratch directory: drives are short-lived processes. `dramamuse --verificar` snapshots the episode into a bundle and writes `verificacao.json`, `.verificacao-attempt.json`, and `prova.jpg` into the episode folder (plus `alertas/<UTC>-verificacao.json` when it rejects), so two verifies of the same folder race and need separate copies. `cleanup --run-id` only removes a legacy `/tmp/dramamuse-verify-<run-id>` directory left by older skills.

## Launch

From the repo root (the directory that contains `pyproject.toml`):

```sh
.cursor/skills/verify-dramamuse/control-dramamuse launch
```

That runs `uv venv .venv` when `.venv` is missing, then `uv pip install --python .venv/bin/python -e ".[test]"`. It finds `uv` on `PATH` or, failing that, at `~/.local/bin/uv` (a non-interactive `ssh root@<vps> '<cmd>'` does not read `.profile`, so `uv` is not on `PATH` there). With neither, launch exits 2 with `"error"`. Ready means `.venv/bin/dramamuse --help` exits 0 and the help text contains `--verificar`. The command prints JSON with `"ready": true` and `"server": null`. No process is left behind. Later commands re-exec `.venv/bin/python` when that interpreter exists. The harness removes an inherited `PYTHONPATH` before doing any of this, so a site-packages from another interpreter cannot shadow the checkout's packages; `verificar` sets `PYTHONPATH=<repo>/src` only for the app subprocess.

Teardown of a launch is not a process kill. Leave `.venv` in place across drives. `cleanup` does not remove `.venv`.

For an existing environment, check that `.venv` resolves inside this checkout before using it. The harness refuses a `.venv` whose resolved path is outside this checkout, before re-exec or install (exit 2). The forbidden prefix list includes `/projetos/dramaMuse-prod.releases`; never follow a production-linked venv. If it points elsewhere, leave it untouched and use a fresh clone and venv under `/tmp` for all drives.

Direct CLI recipes must run from an empty scratch cwd and a checkout without `.env` (check existence only, never read values). `env -i` does not prevent the CLI from loading dotenv. The generator creates an independent or modeled episode, so no season path is needed. Block networking with `unshare -n`.

## Doctor

Run this first whenever a drive looks wrong. It is read-only: it does not write evidence, does not create a scratch directory, and does not open the network.

```sh
.cursor/skills/verify-dramamuse/control-dramamuse doctor
```

Require `"ok": true`, `"importable": true`, `"prod_checkout_used": false`, `"network": false`, and absolute paths for `ffprobe` and `ffmpeg`. `modules` must include `dramamuse`, `dramamuse.cli`, `dramamuse.verificar`, `dramamuse.publicar`, and `dramamuse.contrato`. `sha` is `git rev-parse HEAD` of this checkout. A missing import or a missing `ffprobe`/`ffmpeg` exits 1 with `"error"` set; a failed import also sets `"importable": false`. Do not drive a checkout whose doctor failed.

## Drive

Run doctor before every fresh drive and again after failure. Direct CLI recipes require a clean snapshot and cwd without `.env`, an empty environment, and `unshare -n`; `env -i` alone does not prevent dotenv loading. Preserve reports and command/stdout/stderr/exit outside disposable media before cleanup.

Prefer the app's own commands, wrapped by the harness so the run stays offline. The real entry points are:

- Independent episode, offline: `.venv/bin/dramamuse --out <dir> --dry-run` writes a placeholder episode (`avulso-AAAA-MM-DD`), prints `OK  avulso-...`, and never calls the model, TTS or image providers; `.venv/bin/dramamuse --tema "<premissa>" --dry-run` does the same with a given premise. `DRAMAMUSE_PERFIL=pt_40s` and `--abastecer-temas` answer `forma legada removida`.
- Modeled episode, offline: `.venv/bin/dramamuse --modelar --referencia <id> --dry-run --musica <mp3> --out <dir>` turns one collected reference into the daily episode. It reads `DRAMAMUSE_DADOS/referencias/<id>/` (`meta.json`, `transcricao.vtt`, `frases.json`, `storyboard.json`), keeps the transcript as the speech, and writes the channel's own post. Without `--referencia` it picks the best unused reference; a reference already recorded in any `out/*/roteiro.json` is never used twice. With no complete reference it prints `SEM_REFERENCIA: gerando avulso inventado` and renders the independent episode instead.
- Frame-0 cover sample: `.venv/bin/dramamuse --amostra-frame0 <dir>` renders a 1 s clip into `amostra.mp4`, `capa.jpg`, and `frame0.png`.
- Competitor mold, offline: `.venv/bin/dramamuse --conferir-molde <arquivo>` reads a markdown table and exits 1 with `REPROVADO molde` when a video row has no valid downloaded-video transcription. A pass prints `APROVADO molde: transcricoes dos videos baixados conferidas`. It does not download video and does not write the brain. `--raiz-transcricoes` redirects relative `.md` links. `--saida` writes a copy only after the check passes.
- Verify an episode folder: `.venv/bin/dramamuse --verificar <pasta>`. Exit 0 prints `APROVADO`; exit 1 prints `REPROVADO` and `FALHA` lines. It measures the folder through an artifact bundle and writes `.verificacao-attempt.json` and `verificacao.json` (schema 2, `policy`, `state`, `attempt`, `inventory`, `motivos`), plus `prova.jpg`; on rejection it also writes `alertas/<UTC>-verificacao.json`. A complete EN episode requires the current offline-bound Jev receipt, not the three-model panel. Title confinement is checked in the ASS source; text and legibility in MP4 pixels are NOT_MEASURED because OCR was removed. Duration is an editorial target, not a rejection window. Verification creates a sibling `.bundles/` snapshot as well: place copied episodes and bundles under a disposable root, preserve evidence externally, and remove that root after the final drive.
- Publish (do not run): `.venv/bin/dramamuse --publicar --episodio <pasta>` publishes an already verified folder and never generates — without `--episodio` it exits 1 with `recuso publicar sem --episodio`. `--dry-run --publicar` still publishes (measured 2026-11-01: it stopped only at the Buffer token gate). `--video-url` is refused (`external video URL cannot prove approved immutable media identity`). `--rascunho` is still a Buffer write. The harness never passes those flags.
- Remove a scheduled post (do not run against a live schedule): `.venv/bin/dramamuse --retirar --episodio <pasta> --motivo "<texto>"` deletes the Buffer posts recorded in the journal and marks it `retirado`; it requires both flags and a readable journal. The offline refusal path is in [Retirar agendado](features/retirar-agendado.md).
- Collect viral references (do not run the paid path): `.venv/bin/dramamuse --coletar-virais` needs `treg` and a Gemini key; without `treg` it exits 1 before any download or spend. The offline refusal is in [Coletar virais](features/coletar-virais.md).

Harness commands (repo root, JSON on stdout):

```sh
.cursor/skills/verify-dramamuse/control-dramamuse verificar \
  --mp4 <episode>/short.mp4 \
  --evidence .cursor/skills/verify-dramamuse/evidence/verificar-mp4.json

.cursor/skills/verify-dramamuse/control-dramamuse publish-plan \
  --dry-run --pasta <episode> \
  --evidence .cursor/skills/verify-dramamuse/evidence/publicar-dry-run.json
```

`verificar` always runs `ffprobe`, the faststart atom check (`moov` before `mdat`), and `ffmpeg silencedetect=n=-45dB:d=0.25`. It runs `python -m dramamuse.cli --verificar <pasta>` only when that folder already contains `roteiro.json` and the same `short.mp4`. It does not render a new episode. `dramamuse_verificar.motivos` is `motivos` from `verificacao.json` when the app wrote that key, else rebuilt from the failed `checagens` as `nome: valor (esperado ...)`; the rebuilt form drops the `nao medido; ` prefix the app adds to undriven checks. `dramamuse_verificar.files_added` lists only paths that did not exist before; it does not report files the app replaced.

`publish-plan` imports `dramamuse.publicar` to read `API_BUFFER` and the createPost mutation text and to build the `schedule` block offline: `proximo_horario_padrao()` plus `montar_input()` for youtube, tiktok, and instagram (placeholder metadata), so every service shows `mode` `customScheduled` at the same 18:00 BRT `dueAt`. `--agora <ISO 8601 with offset>` freezes the clock for a deterministic run. It does not call `publicar_episodio`, `subir_video`, `criar_post`, `organizacao`, or `listar_canais`.

Stable handles are CLI flags and JSON keys, not screen coordinates: `--verificar`, `--pasta`, `--referencia`, `id`, `modo`, `audio_hz`, `faststart`, `trilha`, `recibo_jev`.

## Evidence

Write proof JSON only under `.cursor/skills/verify-dramamuse/evidence/` (relative to the repo root).

A passing mp4 proof has `probe.audio_codec` `aac`, `probe.audio_hz` 48000, `probe.faststart` true, and `dramamuse_verificar.checagens_foco` entries for `audio_hz`, `faststart`, `codecs`, and `trilha` when the full episode folder was verified. `trilha` is the silence gate: any silence start below -45 dB lasting more than 0.25 s in the middle of the file fails it. Capture both the ffprobe block and the `dramamuse --verificar` stdout, not only the final `ok` bit.

A passing publish-plan proof has `files_changed` false, `published` false, `network` false, and `would_skip` naming `buffer_graphql`, `cloudinary_upload`, and `publicacao_json`. `ok` also requires `schedule.all_1800_brt` and `schedule.same_instant`; each `schedule.servicos.<service>` carries `mode` `customScheduled`, `dueAt`, and `dueAt_brt` `18:00`. Trust the before/after tree hash, not the flag name. `dramamuse --dry-run` on the generator still avoids the network inside the pipeline; the same flag on the CLI does not suppress `--publicar`.

Do not treat pytest as a substitute for these artifacts. `.venv/bin/pytest -q` is the offline regression suite and does not write this evidence directory.

## PR evidence packet (`scripts/evidencia_pr.sh`)

`scripts/evidencia_pr.sh <PR> <saida_dir> [mp4]` (bash, idempotent) runs the doctor and verificar recipes above and writes one packet per PR into `<saida_dir>/pr-<PR>/`: `frame.png` (ffmpeg frame ~1 s in), `control-doctor.json`, `control-verificar.json` (the `verificar --mp4` stdout), and `resumo.txt` (mp4 sha256, paths, per-step exit codes, an explicit note that OCR was removed). It appends one line to `<saida_dir>/index.md`, replacing this PR's previous line on a re-run, and exits non-zero when any piece is missing.

With no `[mp4]` it picks the newest `short.mp4` under `$DRAMAMUSE_DADOS/out` (default `/projetos/dramaMuse-dados`, read-only) and copies it to a scratch dir before driving the harness: `verificar` refuses mp4 paths under `/projetos/*`, and `--evidence` only accepts the repo `evidence/` directory, so the captured stdout is the proof. It runs `launch` first when `.venv/bin/dramamuse` is missing and never publishes. Needs `ffmpeg` and `ffprobe`; no OCR engine is used.

## Cleanup

Kill nothing by process name. This harness does not daemonize. Delete only a legacy scratch directory for that run id:

```sh
.cursor/skills/verify-dramamuse/control-dramamuse cleanup --run-id <run-id>
```

Require `"scratch_removed": true` when the scratch existed, and `"evidence_still_exists": true`. The scratch path must be `/tmp/dramamuse-verify-<run-id>` and nowhere else. Cleanup does not delete `.venv`, the evidence directory, episode folders the operator passed in, or anything under `/projetos`. No current subcommand creates this scratch, so a missing directory is a legitimate result; run cleanup only for a leftover from an older skill. Confirm the evidence file is still on disk after cleanup (`test -f` on the path in `"evidence"`). A cleanup that deletes the proof is a failed run.

## Helpers

Run the boundary regression offline: `python3 .cursor/skills/verify-dramamuse/test_control.py`. It proves production-linked venvs are refused before install or interpreter execution and that an inherited `PYTHONPATH` cannot shadow the checkout's imports.

The helper is executable and lives at `.cursor/skills/verify-dramamuse/control-dramamuse`. Invoke it from the repo root with no extra wrapper. `--help` and `<subcommand> --help` document every flag. Every subcommand prints one JSON object on stdout. Failures also print a one-line reason on stderr and set `"ok": false` and `"error"`.

| Subcommand | What it does | Network / spend |
|---|---|---|
| `launch` | editable install into `.venv` | PyPI only, no paid media APIs |
| `doctor` | import tree, `ffprobe`, git sha | none, read-only |
| `verificar --mp4` | ffprobe, faststart, silencedetect, optional `--verificar` | none |
| `publish-plan --dry-run` | hash the episode folder and list skipped calls | refuses without `--dry-run` |
| `cleanup --run-id` | `rm` a legacy matching `/tmp/dramamuse-verify-*` directory | none |

Exit 2 is a harness misuse (missing `--dry-run`, prod path, bad run id, evidence path outside the evidence directory). Exit 1 is a failed mp4 contract. The harness returns exit 2 instead of running if a path resolves under `/projetos/dramaMuse-prod`, `/projetos/dramaMuse-dados`, or `/projetos/dramaMuse`.

## Additional offline surfaces

[Avulso](features/avulso.md) covers independent Markdown and local refusal gates under the current Jev flow. [Modeled daily episode](features/modelar-dry-run.md) covers `--modelar` from a synthetic collected reference: literal speech, channel-owned post, and the dry-run receipt the verifier rejects. [Coletar virais](features/coletar-virais.md) covers the offline refusal when `treg` is absent. [Retirar agendado](features/retirar-agendado.md) covers the refusal gates of `--retirar` before any Buffer call. [Conferir o molde](features/conferir-molde.md) covers a molde with synthetic local transcripts. Never download media or invoke paid providers in these recipes.

## Maintenance

When the CLI flags or the `--verificar` checks change, update this skill and `features/` with `/maintain-verification-skill`. Do not invent a cadence here.
