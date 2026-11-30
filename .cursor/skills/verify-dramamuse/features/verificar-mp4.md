# Verificar o mp4

Verificar o mp4 tells the operator whether an existing episode is publishable. On a complete episode folder it runs the contract: scene and title bounds, image provenance, resolution, fps, codecs, 48 kHz, faststart, duration validity, loudness, burned captions and caption source, ASS syntax and frame-zero title scheduling, the `trilha` silence gate, credit, the last-subtitle gap, motion samples, and — on EN episodes — the Jev receipt, the creator-CTA gate, `abertura`, and the on-screen cover sentence (`capa_frase_inteira`, on standalone/modeled shots), plus for modeled episodes the channel-owned post, image descriptions, `imagens_do_roteiro`, and `abertura` with `gancho_tela`. It writes the measured report. With only the file it measures AAC, sample rate, faststart, and silence. It does not render a new file and it does not publish.

## Sub-features

- `probe-codecs` reads codec, sample rate, size, and duration with ffprobe.
- `probe-faststart` reports whether `moov` stands before `mdat`.
- `probe-silence` lists `silence_start` events at -45 dB for longer than 0.25 s.
- `verify-contract` runs `dramamuse --verificar` when the episode folder is complete, including the `trilha` check that fails on a silence whose start is in the inclusive interval from 0.5 s to duration minus 2 s of the file.
- `verify-side-files` on rejection writes `alertas/<UTC>-verificacao.json` into the episode folder and leaves `.verificacao-attempt.json` from either outcome; before measuring, either outcome can materialize a missing `credito.txt` when eligible credit is available. The snapshot also creates a sibling `.bundles/` directory. Put the episode and its sibling bundles under one disposable root, preserve proof externally, then remove that root after the last drive. Copy a fixture before verifying when the original bytes must survive.
- `verify-episode-checks` measures media, captions in source files, audio, frame-zero title scheduling in ASS, and artifact integrity. EN episodes (`en_folclore` and `en_modelado`) require `recibo_jev`, `modo_episodio`, `fala_sem_chamada`, `abertura`, and (for standalone/modeled shots) `capa_frase_inteira`. A modeled episode additionally runs `post_proprio`, `descricoes_de_imagem` (mandatory when `politica_imagens` is active; older scripts record a nonmandatory `NOT_MEASURED` warning), `imagens_do_roteiro`, and `abertura` with the `gancho_tela` policy (`exigir_gancho_tela=True`). Duration is recorded as an editorial target and does not reject a coherent approved story solely by time. `texto_no_mp4` and `legibilidade_amostrada` are `NOT_MEASURED`, nonmandatory, because OCR was removed. `movimento_no_mp4` remains a pixel measurement. `alinhamento_audio_legenda`, `relacao_imagem_fala`, and `revisao_audiovisual_integral` remain `NOT_MEASURED` unless a policy requires their evidence. A provider timing is not an independent measurement of synchronization. `fim_legenda` accepts up to `contrato.folga_fim_legenda_whisper_s` (1.0 s) before the end only when a valid `alinhamento.json` shows the last scene aligned by Whisper; otherwise it keeps the 0.5 s window.
- `verify-provenance` snapshots the folder into a bundle, refuses to finish if the tree changes mid-run, and records `short_sha256`, `inventory`, `policy` `artifact-binding-v2`, and `state` `approved`/`rejected` in `verificacao.json`.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --verificar <pasta-do-episodio>` on a folder that already contains `short.mp4`, `roteiro.json`, `legendas.srt`, `post.md`, `manifesto.json`, and the scene media. Exit 1 means rejected. The command writes `verificacao.json` and `prova.jpg`, or reuses a matching bound report without measuring unchanged media again.
- Run `ffprobe -v error -show_entries stream=codec_name,sample_rate -of json <short.mp4>` when you only have the file. That does not apply the contract.
- Do not verify by opening the file in a player. The contract is the measured JSON.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` reports `ffprobe` and `ffmpeg`.
- The mp4 already exists. This recipe does not generate one. A synthetic episode from `tests/test_verificar.py` (`_episodio`, 40 s, AAC 48 kHz, `+faststart`, with bed audio) is a valid fixture if you copy it out of pytest's tmp path first.
- The path is not under `/projetos/dramaMuse-prod` or `/projetos/dramaMuse-dados`. Copy the file out before probing.

- **Probe the file.** Measure codecs and silence without trusting the filename. Run `.cursor/skills/verify-dramamuse/control-dramamuse verificar --mp4 <pasta>/short.mp4 --evidence .cursor/skills/verify-dramamuse/evidence/verificar-mp4.json`. Stdout `probe.audio_codec` is `aac`, `probe.audio_hz` is `48000`, and `probe.faststart` is true with `probe.faststart_valor` `moov antes de mdat`. `probe.silence_starts` is the raw list from `silencedetect`.
- **Run the contract.** Use the same command when `<pasta>` contains `roteiro.json` and that same `short.mp4`. `dramamuse_verificar.exit_code` is `0` and stdout contains `APROVADO` on a good PT 40 s episode. `dramamuse_verificar.checagens_foco` includes `audio_hz` value `48000`, `faststart` value `moov antes de mdat`, `codecs` value `h264+aac`, and `trilha` ok. `files_written_by_app` lists `verificacao.json` and `prova.jpg` inside the episode folder; `dramamuse_verificar.files_added` lists only paths that did not exist before, including `.verificacao-attempt.json`, `credito.txt`, and `alertas/<UTC>-verificacao.json` on a rejection; it does not report files the app replaced. `dramamuse_verificar.motivos` is the app's own `motivos` list.
- **Reject 96 kHz or a late moov.** A remux at 96000 Hz or without `+faststart` makes `audio_aac_48k_faststart` false and, when the contract runs, `dramamuse_verificar.ok` false with an entry in `dramamuse_verificar.motivos` starting `audio_hz:` or `faststart:`. A copy of the PT folder `out/o-pescador-que-voltou-sozinho-da-praia-deserta-enc/` (rendered before `a92b6b8`) is 96000 Hz with `moov` after `mdat`, so it fails both. `ffmpeg -i <copia>/short.mp4 -c:v copy -c:a aac -ar 48000 -movflags +faststart <outra-copia>/short.mp4` in a copied folder gives a passing one.
- **Reject silence.** An episode whose pauses drop below -45 dB for more than 0.25 s fails `trilha` (`pausas mudas`). `probe.silence_starts` is non-empty in the middle of the file. Exit code of the harness is 1 when the contract ran and failed. Muting 2 s of a passing copy (`-af "volume=enable='between(t,10,12)':volume=0"`) is enough to see it.
- **File only.** If the directory has no `roteiro.json`, the harness still prints `probe` and sets `dramamuse_verificar.skipped` true. Do not call that a contract pass. `ok` then reflects only AAC + 48000 + faststart.
- **Proof.** `.cursor/skills/verify-dramamuse/evidence/verificar-mp4.json` holds `probe` and `dramamuse_verificar`, including the CLI stdout.

## Gotchas

- `--verificar` on a `--dry-run` placeholder episode is expected to fail (`imagens` are placeholders, `recibo_jev` is `origem dry-run`, and the first line is silent). That failure is not a harness bug. Use a fixture that already satisfies the contract, or report the motivos as the result.
- A modeled episode whose consecutive non-cartela images share the same description fails `descricoes_de_imagem` even when every file exists. That is a script/description gate; fix the descriptions, not the render.
- The silence gate is the check named `trilha`, not a separate CLI flag. No bed audio means `pausas mudas` and a failed verify. A `manifesto.json` whose `trilha` is null also fails `trilha` even with no silence.
- `probe.silence_starts` is every `silence_start`, including the first 0.5 s and the last 2 s. The app ignores those edges, so a non-empty list with `trilha` ok is not a contradiction.
- Sample rate 44100 or 96000 fails `audio_hz` even when the codec name is `aac`. Faststart is independent: AAC at 48 kHz with `moov` after `mdat` still fails.
- `dramamuse --verificar` writes into the episode folder you passed. Copy a fixture before verifying if you need the original bytes unchanged. The evidence JSON is a second copy of the report and is what cleanup must preserve.
- Two verifies of one folder both write `verificacao.json`. Do not run them in parallel.
- Passing `--publicar` to the harness is a misuse (exit 2). The app's own `--publicar` is out of this feature.
