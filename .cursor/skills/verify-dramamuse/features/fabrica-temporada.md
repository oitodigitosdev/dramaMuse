# Escrever a temporada (dry-run)

Escrever a temporada writes the script batch of the season — one file per episode, plus the gate table and the arc review — before any TTS, image or render, with no LLM, no image provider and no publication. The operator reads the gate table to decide whether the batch is worth producing.

## Sub-features

- `fabrica-local` writes each episode with the deterministic local writer and runs the gates (hook, twist, loop, linkage, originality, ending, skeleton).
- `fabrica-chain` links the batch in order: each episode opens from the previous episode's final hook, and the first episode opens from the E16 seed read from the season or from the plan's documented seed.
- `fabrica-range` writes `--de N --ate N` and defaults to the whole second half (`17..30`); `--de 16` is the only way to include E16.
- `fabrica-artefatos` writes `roteiros/<id>.json` and `.md`, `notas-gates.md`, `arco.md`, and one `alertas/slack-<id>.json` per episode whose gates failed.
- `fabrica-sem-rede` refuses to run without `--dry-run`: the networked writer is not released.
- `fabrica-sem-publicar` never renders, never calls a provider and never publishes.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --escrever-temporada --dry-run --de 17 --ate 19 --saida <dir>` from the repo root.
- Drop `--saida` to write under `--out` (`out/temporada` by default).
- Drop `--dry-run` and the CLI exits with `a fabrica de roteiro em rede nao esta liberada: use --escrever-temporada com --dry-run`.
- Point `DRAMAMUSE_TEMPORADA` at a fixture season when you do not want the checkout's season read for the E16 seed. The seed read is read-only; nothing is written to the season.
- Do not pass `--publicar`, `--rascunho` or `--agendar`; this step only writes scripts.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is a new directory outside `/projetos`.
- `DRAMAMUSE_TEMPORADA` points at a fixture season or at an empty directory; it is never the real segundo-cerebro season.

- **Write three episodes.** Run, from the repo root, `DRAMAMUSE_TEMPORADA=<fixture> .venv/bin/dramamuse --escrever-temporada --dry-run --de 17 --ate 19 --saida /tmp/fabrica-<run-id>`. Exit code `0` and stdout ends with `episodios ok: 3/3` after the `roteiros:`, `notas:` and `arco:` paths.
- **Read the gates.** `<dir>/notas-gates.md` holds one row per episode with `PASS`/`FALHA` per gate plus `Revisor: local (deterministico, sem LLM).` and `Publicacao: nao. Este passo so escreve roteiro.`. `<dir>/arco.md` opens with `# Arco S01 (revisor local)`.
- **Confirm the chain.** `<dir>/roteiros/s01e17.json` carries an `abre_do_anterior` that repeats at least two distinctive tokens of the seed, and `gancho_proximo` that the next episode's opening reuses. Start the batch at 17 (or at 16 with `--de 16`): a batch that starts mid-chain (`--de 21`, say) fails every episode with `coesao: abre_do_anterior sem 2 tokens do final do capitulo anterior`.
- **Prove it stays offline.** Run the same command under `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse ...` (root, Linux). `unshare -n` leaves only loopback, and the batch still writes all episodes: no provider is reachable by this path.
- **See the failure shape.** A mocked or edited batch whose gate fails prints `FALHA <id>: <problema>` and exits `1`; the episode still gets `roteiros/<id>.json` and an `alertas/slack-<id>.json`. Exit `1` is a written batch with a failed gate, not a crash.
- **Proof.** Capture command, cwd, `sha`, stdout JSON-free text, stderr and exit outside the repo. This feature writes no `evidence/` file.

## Gotchas

- The batch chain is the whole point: gates fail on linkage when the first episode of a run does not open from the previous episode's hook. Always start at 17, or at 16 with `--de 16`.
- `--de 11..15` is refused per episode (`congelado`): E11–E15 are frozen. E16 is written only with `--de 16`.
- The season read for the seed is `DRAMAMUSE_TEMPORADA`, defaulting to the checkout's season. Against a real season it is read-only, but a verification run must point it at a fixture.
- The E16 seed falls back to the plan's documented seed when the season has no usable final hook; `notas-gates.md` records which source was used (`Continuidade do E16: semente_do_plano|cerebro`).
- Exit `1` with `FALHA` lines is the documented gate result; do not rerun with the real writer to "fix" it.
- Nothing here approves an episode for production: passing the local gates is not editorial approval and not authorization to render or publish.
