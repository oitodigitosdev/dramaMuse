# Gerar lote em dry-run

Gerar lote em dry-run builds one placeholder episode from `temas.txt` with no paid API calls. The operator can inspect `roteiro.json` and `short.mp4` in `out/<slug>/`. The file is not publishable and `--verificar` is expected to reject it.

## Sub-features

- `lote-offline` runs one theme with placeholders (model script, dark PNG, estimated silence).
- `lote-limit` stops at `--limite 1` so a multi-line `temas.txt` does not render the whole queue.
- `lote-en-gate` on `DRAMAMUSE_PERFIL=en_folclore` renders at most the single next season episode and ignores the theme queue.
- `lote-not-verified` leaves an episode that fails `dramamuse --verificar` on purpose.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --temas temas.txt --out <dir> --dry-run --limite 1` from a checkout that has no `.env`, or from any checkout when you can accept the offline script.
- Run `python scripts/checar_s01.py --pasta <temporada> --gerar --out <dir>` after exporting `DRAMAMUSE_PERFIL=en_folclore` is not required on the CLI: the script sets that profile itself before `rodar_lote(..., dry_run=True)`.
- Run `scripts/job_s01_cerebro.sh` with `DRAMAMUSE_S01_GERAR=dry-run` to do that generation into `DRAMAMUSE_S01_OUT` (default `<repo>/out-s01-check`).
- Do not add `--publicar`, `--rascunho`, or `--agendar`.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is an empty directory you created for this run, outside `/projetos` and outside the evidence folder.
- You accept a full offline render (ffmpeg, no MiniMax, no Buffer). Skip this feature when the task forbids episode generation. Prove `selecionar-episodio` instead.
- Paid keys are out of the process and the network is off, so a dry-run cannot spend even if a code path reaches a provider: run from an empty scratch `cwd` with `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse ...` (root, Linux). `unshare -n` leaves only loopback.

- **Render one placeholder.** The harness has no subcommand that calls `rodar_lote`, because that is a generation. The operator command is `.venv/bin/dramamuse --temas temas.txt --out <dir> --dry-run --limite 1`. Exit code `0` and stdout ends with `Concluido.` `<dir>/<slug>/` contains `roteiro.json`, `short.mp4`, and `manifesto.json`. No `publicacao.json`.
- **Show it is not approved.** Capture the harness stdout JSON externally, without `--evidence`. Choose a new prefix in an existing delegation or managed-artifacts directory so previous evidence is not overwritten. Preserve stderr and the exit code separately:

  ```sh
  proof_prefix=<delegation-or-managed-artifacts>/<unique-run-id>-lote-dry-run
  if .cursor/skills/verify-dramamuse/control-dramamuse verificar \
      --mp4 <dir>/<slug>/short.mp4 >"$proof_prefix.json" 2>"$proof_prefix.stderr"; then
      status=0
  else
      status=$?
  fi
  printf '%s\n' "$status" >"$proof_prefix.exit"
  ```

  The expected rejection has harness exit `1`, `dramamuse_verificar.exit_code` equal to `1`, and `dramamuse_verificar.ok` false. Motivos include placeholder images or the silence/loudness gate. Inspect the JSON and stderr; a harness error (such as exit `2`), skipped contract check, or unexpected exception is not proof of rejection and is not a PASS. `--evidence` is restricted to the harness evidence root, so do not pass an external path to it. Do not "fix" rejection by passing `--publicar`.
- **Season generation stays opt-in.** Do not pass `--gerar` to `control-dramamuse season`. Exit 2 if you do. To generate from a fixture season, the operator command is `python scripts/checar_s01.py --pasta <fixture> --gerar --out <dir>`, and the resulting JSON has `gerou` true, `publicou` false, and `terminou` true only when `temporada.json` names the same id the selector chose.
- **Proof.** If you ran the contract on the placeholder, the evidence is the captured `<proof_prefix>.json`, `<proof_prefix>.stderr`, and `<proof_prefix>.exit`. The JSON has `published` false and `evidence` null because the harness did not write an evidence file. Record the expected rejection, not an approved episode. If you did not render, report this feature as not driven. Do not copy the season-selector evidence over it.

## Gotchas

- `--dry-run` avoids the roteiro LLM (Command Code/DeepSeek), MiniMax, Gemini, and the incompetech download. It does not avoid `--publicar`. The CLI runs publish after the batch whenever that flag is present.
- `--dry-run` also skips Jev (TypeSafe) since PR 30: `julgar_roteiro` returns `9.0` with motivo `dry-run: Jev skipped`, theme scoring returns `0.75`, and the music mood falls back to `noturno_neutro`. A dry-run score of 9.0 is not a real judgment. Only explicit `dry_run=True` activates that simulation. `DRAMAMUSE_EN_DRY` is normalized with strip/lower. Accepted truthy values are `1`, `true`, `yes`, `on`; accepted falsy values are empty, `0`, `false`, `no`, `off` (absence is empty). Truthy without explicit dry-run raises `DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada`. Any other value raises `DRAMAMUSE_EN_DRY invalido; execucao recusada`, even with dry-run. `rodar_tema` and `rodar_lote` refuse before preparation, cache, files or upstreams. `abastecer` (including CLI `--abastecer-temas`) refuses before history, candidates, dedup or queue I/O. The flag never enables TTS/image/publication dry-run or approves an episode. Read-only season selection remains read-only regardless of the flag.
- `roteiro.json` stores the Jev receipt inline under `jev.vinculo` with schema `dramamuse.jev.v1`. Canonical SHA256 binds the entire script except its top-level `jev`, the submitted state, current questions/profile/rules, model, a provider-base hash, and origin. No URL or credential is stored. `origem=jev` means a fresh judge result in real mode; `origem=dry-run` means simulation. `aprovado=True` in dry-run only accepts that simulation, never a real judgment or human approval. Local hashes detect stale metadata, not its authenticity or a signature.
- PT `--reaproveitar` validates approved receipts against the RAW JSON before normalization and again against the effective normalized script. Missing/legacy, malformed, changed, or simulated-as-real receipts fail closed without rejudging or spending media calls. The literal refusal is `recibo Jev ausente, invalido ou obsoleto: --reaproveitar nao narra nem publica`. Existing below-cut/false-approval refusals keep priority. No judgment or a null score without binding still gets a fresh judge before TTS.
- Noncanonical caches are deliberately not migrated. Normalization can discard scene fields, trim speech, fill metadata, or replace `narracao`. If that changes bound content, even a RAW-valid receipt is obsolete for media and is refused. Do not recompute binding for a loaded score to make it pass. A fresh successful judgment captures its binding immediately before the judge and persists it with the score. Evidence belongs in delegation or managed artifacts; no real episode migration is authorized by this contract.
- Placeholder audio is estimated silence. `trilha` then fails `--verificar`. A rejected dry-run episode is the expected contract result, not a broken install.
- The CLI no longer refuses `en_folclore` without `--dry-run` (the guard left `cli.py` with PR 12). Dropping `--dry-run` there is a real EN episode with Command Code (DeepSeek) roteiro, Jev, Gemini TTS, and MiniMax. Never drop it.
- `carregar_dotenv()` reads `.env` from the current directory, then from the root of the checkout that `.venv` installed (`src/dramamuse/utils.py`). Neither may have a `.env`. Never `cd` into `/projetos/dramaMuse-dados`.
- The daily job `scripts/job_diario.sh` is the production publisher. Do not start it to learn what dry-run does.
