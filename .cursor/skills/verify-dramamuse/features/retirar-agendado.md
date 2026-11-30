# Retirar agendado

`--retirar` removes one already scheduled episode from Buffer and records in the publication journal why it left. It is the only supported way to undo a scheduled post; publishing again does not remove it. This recipe proves the refusal gates that run before any Buffer call. The real delete needs a scheduled post, a journal and a Buffer token, so it is out of this pass.

## Sub-features

- `retirar-args` requires both `--episodio` and `--motivo`; either missing exits 1 before reading the folder.
- `retirar-journal` requires a readable `publicacao.json` journal; a missing or legacy journal exits 1 with `journal de publicacao ausente ou legado; reconciliacao necessaria` before any network call.
- `retirar-buffer` deletes the scheduled Buffer posts recorded for the channels and marks the journal `retirado`, freeing the slot.
- `retirar-terminal` refuses an episode that is already on air or whose scheduled time passed; a retired episode is never republished.

## How to get to it (user POV)

- Run `<checkout>/.venv/bin/dramamuse --retirar --episodio <pasta> --motivo "<texto>"`.
- Use it only on an episode whose publication journal says a post is scheduled. Do not point it at a production `out/<slug>`.
- The real delete needs a scheduled post, a readable journal and a Buffer token. This pass stops before the token and never calls Buffer.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<scratch>/ep` is a local copy of an episode folder, not a folder under `/projetos`. It does not need a valid video for the refusal gates.
- The isolated environment has no `BUFFER_API_KEY`; `env -i` plus `unshare -n` is enough. Never run a command that could reach Buffer.

- **Refuse without an episode.** Run `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse --retirar --motivo "<texto>"`. Exit code `1`, stderr `recuso retirar sem --episodio. O comando age num episodio ja agendado.`
- **Refuse without a motive.** Run the same command with `--episodio <scratch>/ep` and no `--motivo`. Exit code `1`, stderr `recuso retirar sem --motivo: o journal guarda por que o episodio saiu.`
- **Refuse without a journal.** Run it with both flags on a folder that has no `publicacao.json`. Exit code `1`, stdout `FALHA retirar: journal de publicacao ausente ou legado; reconciliacao necessaria`. The folder is unchanged.
- **Proof.** Capture command, stdout, stderr and exit in an external audit directory. Record the Buffer delete as `verified-unreachable` with the missing precondition (scheduled post plus token), not as a pass.

## Gotchas

- `--retirar` is not a publish rollback and not a delete of the local episode. It acts on the Buffer posts recorded in the journal.
- A destination still `preparado` or `tentando` needs reconciliation before withdrawal; the command refuses rather than guessing.
- An episode already on air, or whose scheduled time has passed, is terminal: the command refuses before deleting.
- After `retirado`, the episode cannot be published again by the same command; a new publication needs a new journal/intention.
- Do not pass a production folder under `/projetos` and do not run it while a real job holds the agenda lock.
