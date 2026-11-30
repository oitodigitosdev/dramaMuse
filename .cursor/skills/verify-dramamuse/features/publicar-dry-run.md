# Publicar (dry-run)

Publicar posts one verified `short.mp4` per profile channel on Buffer after a Cloudinary upload. This map drives only the dry-run view of that path: what the operator would have to have, and which calls the harness refuses to make.

## Sub-features

- `publish-separate-command` publishes only an already verified folder: `--publicar` without `--episodio` refuses, and `--dry-run` does not gate it.
- `publish-skip-buffer` does not call `https://api.buffer.com` (`organizations`, `channels`, or `createPost`).
- `publish-skip-cloudinary` does not upload the mp4.
- `publish-skip-file` does not create or rewrite `publicacao.json`.
- `publish-observe` hashes the episode folder before and after so a write cannot hide behind the flag name.
- `publish-plan-schedule` builds the default schedule offline (`montar_input` for youtube, tiktok, instagram): `customScheduled` at the same 18:00 BRT `dueAt`, never `addToQueue`.

## How to get to it (user POV)

- **Separate commands.** `.venv/bin/dramamuse --publicar --episodio <pasta>` publishes an episode folder that already carries a passing `verificacao.json`; it never generates. Without `--episodio` it exits 1 with `recuso publicar sem --episodio`. Add `--agendar <ISO-8601>` to schedule, or `--rascunho` to save a Buffer draft (a draft is still a post, and later needs `--agendar` to become scheduled). Do not run either for verification.
- `--video-url <url>` is refused before any call: `external video URL cannot prove approved immutable media identity`. There is no public-URL shortcut.
- Add `--canais youtube,instagram,tiktok` only as a subset of the active profile. The real command still posts.
- Run `.cursor/skills/verify-dramamuse/control-dramamuse publish-plan --dry-run --pasta <episodio>` to see the skip list. This is the only entry point the harness may drive.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<episodio>` is a local copy, not a folder under `/projetos`. It may be empty of keys. The command must succeed even when `BUFFER_API_KEY` is unset, and it strips that variable if it is set.
- You have not passed `--publicar` on any `dramamuse` process in this run.

- **Show the skips.** Ask what a publish would have done. Run `.cursor/skills/verify-dramamuse/control-dramamuse publish-plan --dry-run --pasta <episodio> --evidence .cursor/skills/verify-dramamuse/evidence/publicar-dry-run.json`. Exit code `0`. `published` is false, `network` is false, `files_changed` is false. `would_skip` contains `buffer_graphql` (endpoint `https://api.buffer.com`), `cloudinary_upload`, `publicacao_json`, `openai`, `gemini`, and `typesafe`, each with `skipped` true.
- **Confirm the functions stayed uncalled.** `not_called` lists `publicar_episodio`, `subir_video`, `criar_post`, `organizacao`, and `listar_canais`. `endpoints_seen_in_source.buffer` is `https://api.buffer.com` because the module constant was read, not because a request was sent.
- **Check the schedule.** `schedule.servicos` has `youtube`, `tiktok`, and `instagram`, each `mode` `customScheduled`, the same `dueAt`, and `dueAt_brt` `18:00`. `schedule.all_1800_brt` and `schedule.same_instant` are true and `ok` requires both. `--agora <ISO 8601 with offset>` freezes the clock; without it the plan uses the current time.
- **Observe the folder.** When `<episodio>` already has `verificacao.json` or `publicacao.json`, `observed` reports those booleans and `files_changed` is still false. A new `publicacao.json` after the command is a failed proof (`ok` false, exit 1).
- **Refusal without the flag.** Run the same command without `--dry-run`. Exit code `2`, stderr explains that Buffer and Cloudinary were not called, and the episode folder's hash is unchanged because the command returns before reading it.
- **Proof.** `.cursor/skills/verify-dramamuse/evidence/publicar-dry-run.json` contains `would_skip`, `files_changed`, `schedule`, and `cli_gotcha`.

## Gotchas

- `dramamuse --dry-run --publicar --episodio <pasta>` still publishes: dry-run does not suppress the publish branch, and the only thing that stops it is a missing Buffer token (measured 2026-11-01). Publish is a separate command from generation. The harness never adds `--publicar`.
- `--rascunho` is a real Buffer write; converting it later needs an explicit `--agendar` and only edits the existing post IDs. `--video-url` is not a safe alias: it is refused.
- The app refuses to post without `verificacao.json` whose `ok` is true and whose `short_sha256` matches the current `short.mp4`, and without `DRAMAMUSE_PERFIL` matching that profile. It also requires schema 2, `state: approved`, the active attempt and current verifier policy, plus the immutable bundle with valid inventory and dependencies. `ok` and MP4 SHA alone do not authorize publication. Seeing those gates in `would_require_before_any_post` is not the same as having posted.
- A second post of the same sha is deduped from the `publicacao.json` journal by the real publisher; confirmed destinations are not resent, uncertain outcomes require reconciliation, and prepared destinations can resume, including after an explicit Buffer refusal. The offline planner does not exercise those networked transitions. The dry-run must not create that file, or the next real run would trust a harness artifact.
- Do not try to undo a scheduled post by re-running publish. Removal is the separate `--retirar --episodio <pasta> --motivo "<texto>"`, which needs a readable journal and refuses without it ([Retirar agendado](./retirar-agendado.md)).
- Do not point `--pasta` at a production `out/<slug>`. The hash walk reads every file in the folder.
