# Verifier golden frames

`golden.json` drives `tests/test_verificador_golden.py`. Add one record and its image to extend it. Each image must remain under 300,000 bytes. Tests replace only MP4 decoding. They run the production `_texto` OCR, crop, fallback mask, exact-token matching and geometric checks with real Tesseract.

The two positive frames come from local PR evidence at t=1s. Full 1080x1920 frames were encoded as JPEG quality 90 with no chroma subsampling. The source MP4 hashes are recorded from each `resumo.txt`, not recalculated from production. Publication is not confirmed by that evidence. These frames must not be described as already-published episode regressions.

Four exact-time frames from `golden-src/` extend the set. E14 has samples at 2.5095s (`cheese farm.`), 6.1965s (`the cheese wheels are rolling`) and 43.0315s (`it saci:`), associated with d61f08f (#83). E15 has 51.8675s (`The third grave already had my`), associated with 93269f4 (#88). The manifest records source hashes, episode, timestamp, expected text, fix and transformation. Publication remains unconfirmed.

The E14 inputs already have 540x960 geometry. E15's full 1080x1920 `e15f23.png` is resized to 540x960 with LANCZOS. Each PNG preserves the bottom 40% and black-pads the unused top 60%, so `_texto` sees the same subtitle region and glyph-to-frame ratio. Directly treating `e15crop.png` (1080x768) or `e15crop_s.png` (540x384) as full frames would crop the subtitle a second time. They are not used.

Compression and scaling can change OCR behavior. The supplied E14 43.0315s JPEG passes raw OCR even before #83; provenance alone is not a regression catch. Count a bug as caught only when the committed golden test fails behaviorally on its parent and passes on current code.

`no-subtitle.png` is a synthetic black negative control, not a published frame. No positive subtitle pixels or expected captions were fabricated.

`e21_26.0655.png` comes from the real E21 verification run on 2026-11-05 (114.801 s,
8 scenes, `short.mp4` sha256 `e0ff75db...`). At 26.0655 s the burned caption reads
`wolf wears his skin.`, but raw OCR and the four mask passes returned
`wolf wears 4 his skin.`. The `4` is the lantern glow at the right edge of the frame:
it is white, achromatic and sits on the same rows as the first line, so the mask keeps
it and Tesseract glues it to the caption. The episode was still unpublished, so the
frame is regression evidence, not a published-episode sample.

The E21 frame failed on `f59cb2b` (raw OCR and all four masks returned
`wolf wears 4 his skin.`) and passes with the central-block pass from #129
(`93925fd`). The cue fix that same PR brings is separate: this frame is inside a
0,9 s cue, so it does not exercise the 0,045 s one.
