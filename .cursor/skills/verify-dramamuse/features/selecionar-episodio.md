# Selecionar episódio da temporada

Selecionar episódio shows the operator which single season file may be generated next, or refuses with a reason, without rendering a short and without posting it.

## Sub-features

- `season-read` reads `sNNeNN.md` files and prints one JSON report.
- `season-pick` returns the only `proximo` whose previous episode is affirmative `feito`, `em_andamento`, or `no_ar`. More than one `proximo` refuses before checking predecessors.
- `season-no-ar` classes a Status line that says the episode is already on air (`no ar. ...`, `está no ar`) as `no_ar`. It is terminal: never generated, never republished, never `proximo`.
- `season-refuse` exits 1 when the folder is missing, has no `sNNeNN.md`, repeats an episode number, has a file without exactly one `Status:` line or with a Status outside the restricted grammar (`status ilegivel`), has no `proximo`, has a gap, or would skip a `nao-produzido` episode.
- `season-no-publish` keeps `publicou` and `gerou` false on the read-only path.

## How to get to it (user POV)

- Run `python scripts/checar_s01.py --pasta <temporada>` in a checkout. This is the read-only selector.
- Run `python scripts/checar_s01.py --pasta <temporada> --gerar --out <dir>` only when you intentionally want an offline placeholder episode. That is a different entry point (`lote-dry-run`), not this proof.
- Run `DRAMAMUSE_TEMPORADA=<temporada> python scripts/checar_s01.py` when you want the default folder instead of `--pasta`. The default folder on the VPS is the real season. Do not use it from this harness.
- Run `python scripts/checar_s01.py --pasta <temporada> --diario <arquivo>` to also append one `check S01` line to that file. The 23:15 cron passes the real segundo-cerebro diary through `DRAMAMUSE_DIARIO`. The harness never passes `--diario`.
- Run `scripts/job_s01_cerebro.sh` with `DRAMAMUSE_S01_GERAR` unset to do the same read-only check the cron does. Leave it unset. Do not edit or reinstall that cron.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` reports `ok: true` for this checkout.
- `--run-id` is not already used (`/tmp/dramamuse-verify-<run-id>` is absent).
- You are not pointing at `/projetos/dramaMuse-prod` or the real segundo-cerebro season.

- **Read the minimal fixture.** Ask which episode is next without a production season on disk. Run `.cursor/skills/verify-dramamuse/control-dramamuse season --dry-run --scaffold minimal --run-id <run-id>`. Exit code `0`. Stdout JSON has `selector.id` `s01e12`, `selector.pode_gerar` true, `selector.anterior` `s01e11`, `selector.publicou` false, `selector.gerou` false, `generated` false, `network` false, and `fixture_unchanged` true.
- **Confirm the app command.** Read `app_command` in that JSON. It includes `scripts/checar_s01.py` and `--pasta`, and it does not include `--gerar` or `--publicar`.
- **Copy an existing fixture.** Point at a temporada directory you already built. Run `.cursor/skills/verify-dramamuse/control-dramamuse season --dry-run --pasta <fixture> --run-id <run-id>`. The scratch copy is what gets read. `origem` is the absolute source path. `fixture_unchanged` stays true.
- **Refusal is a result.** A fixture whose only `proximo` would skip a gap exits 1 from `checar_s01.py`. The harness JSON has `ok` false and `selector.pode_gerar` false, and `selector.erro` names the blocked id. Do not rerun with `--gerar` to "fix" it.
- **On air is terminal.** A fixture with `s01e12.md` `Status: no ar. ...` and `s01e13.md` `Status: proximo. ...` exits 0 with `selector.id` `s01e13`, `selector.anterior` `s01e12`, and `s01e12` as `no_ar` in `selector.mapa`. A copy of a season where every non-gap file is `no_ar` or `em_andamento` exits 1 with `erro` `... nenhum arquivo com status proximo`.
- **Proof.** Capture command, stdout, stderr and exit outside the repo. Copy the literal fixture files and record their hashes before and after. Do not overwrite historical `evidence/selecionar-episodio.json` with scaffold output. Negative cases must have exit 1, `ok` false, `pode_gerar` false, `id` null, and `gerou`, `publicou`, `terminou` false. The positive scaffold has exit 0, `id` `s01e12`, and `anterior` `s01e11`.

## Gotchas

- Status uses complete declarations separated by `.`, `,` or `;`, not arbitrary mentions. `proximo.` and `Próximo. Rascunho.` authorize; `não é próximo`, `próximo não autorizado` and unknown annotations refuse.
- Affirmative `avaliação`, `em avaliação`, `na fila`, `em andamento`, `aguardando aprovação` or `publicado` mean `em_andamento`, including alongside `proximo`. `nao-produzido`/`não produzido` without affirmative wait mean `nao_produzido`, including `proximo. Rascunho, não produzido.`. Neither class generates again.
- `feito`/`concluído` must be affirmative declarations. `não feito` refuses. The first token must declare a state. Subsequent tokens may declare states or use known annotations (`rascunho`, `sem roteiro`, `sem artefato`, `RevN`, `não publicado`, `não está no ar`, `não gerar de novo`, `Roteiro EN+espelho PT **aprovado**`). That last annotation preserves existing syntax, not approval by hash.
- An affirmative terminal declaration starts with `no ar`, `está no ar`, `já está no ar`, `já no ar`, `continua no ar` or `segue no ar`, followed by a delimiter, end of line or `desde`. Publication details may follow. `no ar. ... proximo ...` stays terminal. Negated or unconfirmed phrases such as `não está no ar` or `no ar não confirmado` do not prove a terminal state.
- One unreadable Status line refuses the whole folder: `selector.mapa` is empty and `erro` starts with `status ilegivel`. A checkout older than PR 28 (`8518641`) reads `no ar` that way. Check `doctor.sha` before blaming the season.
- `s01e11` is never generated again even if a file marks it `proximo`. `pode_gerar` rejects that id.
- Two `proximo` files refuse, even if only one has a permitted predecessor. A missing, unreadable, negated, `nao_produzido` or `proximo` predecessor never permits skipping.
- `--gerar` on `scripts/checar_s01.py` runs the offline pipeline (`rodar_lote` dry-run) and writes an episode under `--out`. The harness rejects `--gerar` with exit 2. That is not a successful season proof.
- The harness copies the fixture into `/tmp` before reading. A proof that hashed the production season instead of the scratch copy is the wrong tree.
- Cleanup removes the scratch temporada. It does not remove the evidence JSON.

- `agendado` (post ja criado no Buffer, ex.: S01E13 em 2026-10-08) e estado valido de nao gerar: terminal como `no ar`, nunca escolhido, conta como anterior feito. Temporada sem `proximo` (no ar + agendado + nao-produzido) e recusa limpa "nenhum arquivo com status proximo".
