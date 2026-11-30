# Gerar episódio em dry-run

Gerar em dry-run builds one independent placeholder episode (`avulso-AAAA-MM-DD`, or the `--tema` slug) with no paid API calls. The operator can inspect `roteiro.json`, `short.mp4`, `manifesto.json`, and `capa.json` in `out/<slug>/`. The episode is not publishable and `--verificar` is expected to reject it. Generation no longer reads a season, a canon, or the `temas.txt` queue.

## Sub-features

- `lote-avulso` renders one standalone episode through `rodar_tema`; `--temas` and `--limite` are inert because the queue was removed.
- `lote-offline` runs that episode with placeholders (model script, dark PNG, estimated silence).
- `lote-not-verified` leaves an episode that fails `dramamuse --verificar` on purpose.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --out <dir> --dry-run` from a checkout that has no `.env`. Without `DRAMAMUSE_PERFIL` the CLI sets `en_folclore`; `DRAMAMUSE_PERFIL=pt_40s` is refused with `forma legada removida`.
- Add `--tema "<premissa>"` to choose the premise; without it the model invents one and the slug is `avulso-AAAA-MM-DD`.
- Do not add `--publicar`, `--rascunho`, or `--agendar`.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is an empty directory you created for this run, outside `/projetos` and outside the evidence folder.
- The working directory has a `musica/` directory with at least one credited track (`<faixa>.mp3` plus `<faixa>.credito.txt`). The pipeline looks for `musica/` relative to the cwd, and dry-run narration is silence: without a bed the final `loudnorm` pass receives `-inf` and the render fails with `Numerical result out of range` before writing `short.mp4`. Supply a synthetic credited bed when the checkout has no music library.
- You accept a full offline render (ffmpeg, no MiniMax, no Buffer). Skip this feature when the task forbids episode generation.
- Paid keys are out of the process and the network is off, so a dry-run cannot spend even if a code path reaches a provider: run from an empty scratch `cwd` with `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse ...` (root, Linux). `unshare -n` leaves only loopback.

- **Render the episode.** The harness has no subcommand that calls `rodar_tema`, because that is a generation. The operator command is `.venv/bin/dramamuse --out <dir> --dry-run`. Exit code `0` and stdout ends with `Concluido.` `<dir>/<slug>/` contains `roteiro.json`, `short.mp4`, `manifesto.json`, and `capa.json`. No `publicacao.json` and no `temporada.json`.
- **Show it is not approved.** Run `.cursor/skills/verify-dramamuse/control-dramamuse verificar --mp4 <dir>/<slug>/short.mp4`. The expected rejection has harness exit `1`, `dramamuse_verificar.exit_code` equal to `1`, and `dramamuse_verificar.ok` false. Motivos include placeholder images, the Jev origin `dry-run`, the silent first line, and any sampled motion failure. A harness error (such as exit `2`), skipped contract check, or unexpected exception is not proof of rejection and is not a PASS. Do not "fix" rejection by passing `--publicar`.
- **Proof.** Capture `<proof_prefix>.json`, `<proof_prefix>.stderr`, and `<proof_prefix>.exit`. Record the expected rejection, not an approved episode. If you did not render, report this feature as not driven.

## Gotchas

- `--dry-run` skips the roteiro LLM, Jev (TypeSafe), Gemini TTS, and Runware. `julgar_roteiro` returns `9.0` with motivo `dry-run: Jev skipped`, and the music mood falls back to `noturno_neutro`. A dry-run score of 9.0 is not a real judgment.
- `roteiro.json` stores the Jev receipt inline under `jev.vinculo` with schema `dramamuse.jev.v1`. Canonical SHA256 binds the entire script except its top-level `jev`, the submitted state, current questions/profile/rules, model, a provider-base hash, and origin. `origem=dry-run` means simulation; `aprovado=True` in dry-run only accepts that simulation, never a real judgment or human approval.
- Placeholder images are not provider art, so `imagens` fails and `recibo_jev` reports the `dry-run` origin; with the credited bed supplied in the preconditions `trilha` passes. Without a bed the render fails before writing `short.mp4`, so a missing bed is not a `trilha` rejection. A rejected dry-run episode is the expected contract result, not a broken install.
- The CLI no longer refuses `en_folclore` without `--dry-run`. Dropping `--dry-run` there is a real EN episode with the roteiro LLM (Hydrogen `medium` with Codex `gpt-6.2-sol` `medium` fallback), Jev, Gemini TTS, and Runware. Never drop it.
- `DRAMAMUSE_EN_DRY` does not simulate Jev. Without `--dry-run`, the value `1` exits 1 and prints `DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada`. Any other value exits 1 and prints `DRAMAMUSE_EN_DRY invalido; execucao recusada`, including when `--dry-run` is set. Neither call writes media.
- `carregar_dotenv()` reads `.env` from the current directory, then from the root of the checkout that `.venv` installed (`src/dramamuse/utils.py`). Neither may have a `.env`. Never `cd` into `/projetos/dramaMuse-dados`.
