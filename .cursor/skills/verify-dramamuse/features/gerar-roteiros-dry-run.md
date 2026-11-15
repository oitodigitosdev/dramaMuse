# Gerar o lote de roteiros da temporada

Gerar o lote de roteiros writes the season's scripts ahead of the render: one `roteiros/s01eNN.json` and `.md` per episode, a `notas-gates.md` table with the deterministic gate columns, and an `arco.md` report from the local reviewer. It never calls a model unless the LLM judges are explicitly enabled, and it never renders, publishes, or touches the season's markdown.

## Sub-features

- `roteiros-batch` writes `de`..`ate` episodes (defaults 17..30; E11–E16 are refused) as `roteiros/s01eNN.json` plus a readable `roteiros/s01eNN.md` with the gates section.
- `roteiros-gates` runs the deterministic revisor per episode — gancho, reviravolta, loop, ligação, originalidade, desfecho, esqueleto — up to 3 attempts, and prints `episodios ok: N/M`.
- `roteiros-arco` writes `arco.md` from the batch-level reviewer: creature/structure/place repetition, no season resolution inside the batch, and the E30 closing rule.
- `roteiros-continuity` reads the previous episode's closing hook (`s01e16.md`, `canon.md`) from `DRAMAMUSE_TEMPORADA` as a read-only seed and records where it came from in `notas-gates.md`.
- `roteiros-frozen` refuses the frozen episodes (E11–E16) and the `congelado_decidir` ones with an explicit reason instead of writing over them.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --escrever-temporada --dry-run --de <n> --ate <n> --saida <dir>` from a checkout. `--saida` defaults to `<out>/temporada`; `--out` only supplies that default.
- Without `--dry-run` the command exits 1: `a fabrica de roteiro em rede nao esta liberada: use --escrever-temporada com --dry-run (escritor local + gates, sem LLM e sem imagem)`.
- Enable the LLM judges only on purpose: `DRAMAMUSE_JUIZES_LLM=1` (or `com_juizes_llm=True`) sends the accepted scripts to `juizes_llm`; that path spends model calls.
- Do not add `--publicar`, `--rascunho`, `--agendar`, or `--gerar`.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is an empty directory for this run, outside `/projetos` and outside the evidence folder.
- `DRAMAMUSE_TEMPORADA` points at a season readable without secrets. A missing `s01e16.md`/`canon.md` is not fatal: the report says `semente_do_plano (... FileNotFoundError)` instead of inventing a hook.
- Run it isolated, because the command is offline by contract: `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 DRAMAMUSE_TEMPORADA=<synthetic-season> unshare -n <checkout>/.venv/bin/dramamuse --escrever-temporada --dry-run --de <n> --ate <n> --saida <dir>`.

- **Write one episode.** Ask for a single episode to keep the run short: `--de 17 --ate 17 --saida <dir>`. Exit code `0`; stdout is four lines (`roteiros: ...`, `notas: ...`, `arco: ... (revisor local)`, `episodios ok: 1/1`); `<dir>/roteiros/s01e17.json`, `<dir>/roteiros/s01e17.md`, `<dir>/notas-gates.md`, and `<dir>/arco.md` exist. No `short.mp4` and no `publicacao.json` anywhere.
- **Read the gates table.** `notas-gates.md` starts with the header `| episodio | gancho | reviravolta | loop | ligacao | originalidade | desfecho | esqueleto | ok |`, one row per episode with `PASS`/`FALHA`, then `Revisor: local (deterministico, sem LLM).`, the E16 continuity line, `Publicacao: nao. Este passo so escreve roteiro.`, and the alert count.
- **Negative: no dry-run.** Drop `--dry-run`. Exit code `1` with the `fabrica de roteiro em rede nao esta liberada` message and no files written.
- **Negative: frozen episode.** Run `--de 16 --ate 16`. Exit code `1`, `episodios ok: 0/1`, and the line `FALHA s01e16: s01e16 esta congelado (E11-E16 no ar): a fabrica nao escreve, nao regera e nao republica`. `notas-gates.md` still documents the attempt.
- **Proof.** Capture stdout, stderr, exit code, the `notas-gates.md` table, and the sha256 of `roteiros/s01e17.json` in an external audit directory. This feature proves the script batch, not editorial quality and not permission to render or publish.

## Gotchas

- The command writes only under `--saida`. It does not edit the season markdown. Explicit `--de 16` still refuses E16; E11–E16 are frozen.
- A failing episode after 3 attempts makes the whole command exit 1 and prints `FALHA <id>: ...`; the accepted episodes are still on disk. Do not delete them to "fix" the exit code.
- `arco.md` always carries the local reviewer's report (`revisor local`). With `DRAMAMUSE_JUIZES_LLM=1` the batch also runs a separate LLM arc judgment (`juizes_llm.julgar_arco`); a failure there makes the batch exit 1 and write an alert even though `arco.md` still shows the local text. Enabling the judges spends model calls.
- The seed hook comes from `DRAMAMUSE_TEMPORADA`; pointing it at the production season is a read of production data. Use the fixture or a copy.
- `--escrever-temporada` does not run the render, the Jev receipt, or `--verificar`. An `episodios ok` count is not an approved episode.
