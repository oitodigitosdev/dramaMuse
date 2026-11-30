# Gerar o episódio modelado em dry-run

`--modelar` turns one collected viral reference into the daily episode: the speech is the reference's transcript (minus the creator's call to action), the storyboard picks the shots, and the post is the channel's own. This recipe drives it offline from a synthetic reference and proves the dry-run receipt that the verifier rejects.

## Sub-features

- `modelar-reference` needs a complete reference folder (`meta.json`, `transcricao.vtt`, `frases.json`, `storyboard.json`) under `DRAMAMUSE_DADOS/referencias/<id>/`; incomplete folders are ignored without an error only during automatic selection (an explicit `--referencia` to an incomplete, missing, used, or refused id exits 1 without fallback).
- `modelar-literal` keeps the transcript sentences as the speech and drops the creator's call to action.
- `modelar-storyboard` groups phrases into scenes, each scene carrying one or more images taken from the reference shots.
- `modelar-post` writes a channel-owned title, description and hashtags; the creator's description and hashtags never reach the post.
- `modelar-dry-run` simulates the LLM name swap and Jev, so no names change and the bound receipt has `origem` `dry-run`.
- `modelar-pick` without `--referencia` chooses the best unused complete reference and never reuses one already recorded in any `out/*/roteiro.json`.
- `modelar-fallback` prints `SEM_REFERENCIA: gerando avulso inventado` and renders the independent episode when no complete reference is available.

## How to get to it (user POV)

- `<checkout>/.venv/bin/dramamuse --modelar --referencia <id> --dry-run --musica <mp3> --out <dir>`.
- Omit `--referencia` to let the CLI pick the best unused reference. An explicit `--referencia` that is missing, already used, refused or invalid exits 1 with `FALHA modelado: referencia ... indisponivel`. With no complete reference at all, the command prints `SEM_REFERENCIA: gerando avulso inventado` and generates the independent episode.
- `DRAMAMUSE_DADOS` points at the root that contains `referencias/<id>/`; the default is production data. Never point it at `/projetos/dramaMuse-dados` for this pass.
- Without `--dry-run` the command calls the roteiro LLM, Jev, Gemini TTS and Runware. That is outside this pass.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` reports `ok` for a checkout whose `.venv` resolves inside it. The SKILL.md isolation rules apply: empty environment, scratch cwd, no `.env`, `unshare -n`.
- Build `<scratch>/dados/referencias/synthetic-ref-001/` with the four files. `meta.json` carries `id`, `url`, `autor`, `views`, `publicado_em`, `duracao_s`, `descricao`. `frases.json` is a list of `{inicio_s, fim_s, texto}` and is the speech source. `transcricao.vtt` is the same text as WebVTT. `storyboard.json` is `{"estilo", "narrador_em_camera": false, "tomadas": [{inicio_s, fim_s, tipo: "ilustracao", assunto, enquadramento: "wide"|"medium"|"close"}]}` with at least three ordered shots inside `duracao_s`.
- Supply a credited bed (for example the checkout's `musica/bump-in-the-night.mp3`) through `--musica`; without audio the render fails before `short.mp4`.

- **Render.** From a scratch cwd run `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 DRAMAMUSE_DADOS=<scratch>/dados unshare -n <checkout>/.venv/bin/dramamuse --modelar --referencia synthetic-ref-001 --dry-run --musica <checkout>/musica/bump-in-the-night.mp3 --out <dir>`. Exit `0`, stdout first names the reference, then `Jev roteiro: 9.0/10 ... dry-run: Jev skipped`, `Tomadas: N em M imagens`, and `Concluido.`.
- **Read the script.** `<dir>/synthetic-ref-001/roteiro.json` has `modo` `modelado`, `avulso` true, `referencia.id` `synthetic-ref-001`, and every scene's `fala` is transcript text. No `temporada.json` and no `publicacao.json`.
- **The post is ours.** `<dir>/synthetic-ref-001/post.md` starts with `# <title> | Legends in Ink`, carries an app-written description and hashtags, and contains none of the creator's `descricao` text.
- **Prove rejection.** After doctor, run `.cursor/skills/verify-dramamuse/control-dramamuse verificar --mp4 <dir>/synthetic-ref-001/short.mp4`, capturing stdout/stderr/exit externally. Require harness exit `1`, `dramamuse_verificar.exit_code` `1`, and motivos including `recibo_jev: origem dry-run` and placeholder images. If two consecutive non-cartela images share a description, `descricoes_de_imagem` also fails; that is the script gate, not a render bug. A pass here would mean a dry-run receipt was accepted, which is a product bug.
- **Proof.** Preserve the reference inputs, command/stdout/stderr/exit, `roteiro.json`, `post.md`, `manifesto.json`, verifier JSON and media hashes outside the disposable root.

## Gotchas

- `--dry-run` skips the name swap entirely and never writes `trocas.json`: `trocas_de_nome` is empty, `cultura` is null, and the Jev receipt is `origem=dry-run`. A real run spends the LLM call and writes `trocas.json` inside the reference folder. Do not read the 9.0 score as a real judgment.
- `conferir_literal` compares the speech with the transcript's story sentences; editing the reference text or inventing scenes fails before TTS.
- A reference with `narrador_em_camera` true, fewer than three shots, non-increasing shot times, or a shot past `duracao_s` is invalid and is skipped by the picker.
- A reference with `recusa.json` (Jev below the cut) never returns, even as an explicit `--referencia`.
- The `post.md` suffix is `| Legends in Ink` from `capa.SERIE_PADRAO`; do not expect the old channel name.
- With no complete reference, the fallback is an invented avulso, not an error: the output folder is `out/avulso-AAAA-MM-DD/`, not `out/<referencia>/`. Record which path ran.
- Never point `DRAMAMUSE_DADOS` at the production data root, and never remove `--dry-run` in this pass.
