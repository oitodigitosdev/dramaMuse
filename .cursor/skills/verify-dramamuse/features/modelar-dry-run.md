# Gerar o episódio modelado em dry-run

`--modelar` turns one collected viral reference into the daily episode. The speech stays the reference transcript, the storyboard picks the shots, and the post is the channel's own. This recipe drives that path offline from a synthetic reference. Dry-run does not swap names. It proves the dry-run receipt that the verifier rejects.

## Sub-features

- `modelar-reference` needs a complete reference folder (`meta.json`, `transcricao.vtt`, `frases.json`, `storyboard.json`); an incomplete folder is ignored without an error.
- `modelar-literal` keeps the transcript's sentences as the speech and drops the creator's call to action.
- `modelar-storyboard` builds scenes from phrase groups, each scene carrying one or more images taken from the reference shots.
- `modelar-post` writes a channel-owned title, description, and hashtags; the creator's description and hashtags never reach the post.
- `modelar-dry-run` simulates the LLM name swap and Jev, so no name changes and no real receipt: the bound receipt has `origem` `dry-run`.

## How to get to it (user POV)

- `<checkout>/.venv/bin/dramamuse --modelar --referencia <id> --dry-run --musica <mp3> --out <dir>`.
- Omit `--referencia` to let the CLI pick the best unused reference; a reference already recorded in any `out/*/roteiro.json` is never used twice.
- `DRAMAMUSE_DADOS` points at the root that contains `referencias/<id>/`.
- Without `--dry-run` the command calls the LLM chain, Jev, Gemini TTS, and Runware; that is outside this pass.

## Driving it with control-dramamuse

Preconditions:

- Doctor passes in a checkout whose `.venv` resolves inside it; the SKILL.md isolation rules apply (empty environment, scratch cwd, no `.env`, `unshare -n`).
- Build `<scratch>/dados/referencias/synthetic-ref-001/` with the four files. `meta.json` carries `id`, `url`, `autor`, `views`, `publicado_em`, `duracao_s`, `descricao`; `frases.json` is a list of `{inicio_s, fim_s, texto}`; `transcricao.vtt` is the same text as WebVTT; `storyboard.json` is `{"estilo", "narrador_em_camera": false, "tomadas": [{inicio_s, fim_s, tipo: "illustration", assunto, enquadramento: "wide"|"medium"|"close"}]}` with at least three ordered shots inside `duracao_s`.
- Set `DRAMAMUSE_DADOS=<scratch>/dados` and `DRAMAMUSE_TEMPORADA`/`RV_CEREBRO` to an empty scratch directory; supply a credited synthetic bed as in `lote-dry-run`.

- **Render.** From a scratch cwd run `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 DRAMAMUSE_DADOS=<scratch>/dados DRAMAMUSE_TEMPORADA=<empty> RV_CEREBRO=<empty> unshare -n <checkout>/.venv/bin/dramamuse --modelar --referencia synthetic-ref-001 --dry-run --musica <scratch>/synthetic.mp3 --out <dir>`. Exit `0` and stdout ends with `Concluido.`; stdout first names the reference. `<dir>/<id>/roteiro.json` has `modo` `modelado`, `avulso` true, `referencia.id` `synthetic-ref-001`, and every scene's `fala` is transcript text. No `temporada.json` and no `publicacao.json`.
- **The post is ours.** `<dir>/<id>/post.md` carries the channel suffix (`| The Night Road Tapes`), an app-written description and hashtags, and none of the creator's `descricao` text.
- **Prove rejection.** After doctor, run `control-dramamuse verificar --mp4 <dir>/<id>/short.mp4` capturing stdout/stderr/exit externally. Require harness exit `1` and a `recibo_jev` motivo starting `origem dry-run`. The motivos also name placeholder images. `primeira_fala` is recorded as not measured because the dry-run audio is silent. A pass here would mean a dry-run receipt was accepted, which is a product bug.
- **Empty root.** Point `DRAMAMUSE_DADOS` at a scratch directory with no `referencias/` and pass a bed whose sidecar is only `incomplete credit`. Exit `1`. Stdout contains `SEM_REFERENCIA: gerando avulso inventado` and `dry-run: Jev skipped`. Stderr contains `credito incompleto`. No `short.mp4` is written.
- **Proof.** Preserve the reference inputs, command/stdout/stderr/exit, `roteiro.json`, `post.md`, `manifesto.json`, verifier JSON, and media hashes outside the disposable root.

## Gotchas

- A folder missing any of the four files is skipped silently; `--referencia` for a skipped id falls back to the next candidate and then to `SEM_REFERENCIA: gerando avulso inventado`. Check the `referencia:` line, not only the exit code.
- Dry-run never writes `trocas.json`: names are not swapped, the title falls back to the first spoken sentence, and `cultura` stays null. A real run spends the LLM call and records `trocas.json` in the reference folder.
- The creator's call to action is removed from the speech, and the post uses only our description and hashtags. Do not "fix" a missing CTA.
- A reference with `narrador_em_camera` true is skipped; one longer than the duration ceiling is skipped unless it is the preferred `--referencia`.
- Never point `DRAMAMUSE_DADOS` at `/projetos/dramaMuse-dados`: a real run writes `trocas.json` beside the production reference.
- The verifier's rejection here proves the local gate, not provider behavior, costs, or publication readiness.
