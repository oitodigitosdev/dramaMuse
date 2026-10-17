# Verifier golden frames

`golden.json` drives `tests/test_verificador_golden.py`. Add one record and its image to extend it. Each image must remain under 300,000 bytes. Tests replace only MP4 decoding. They run the production `_texto` OCR, crop, fallback mask, exact-token matching and geometric checks with real Tesseract.

The two positive frames come from local PR evidence at t=1s. Full 1080x1920 frames were encoded as JPEG quality 90 with no chroma subsampling. The source MP4 hashes are recorded from each `resumo.txt`, not recalculated from production. Publication is not confirmed by that evidence. These frames must not be described as already-published episode regressions.

The exact historical failing frames are unavailable at the supplied paths in this environment. E14 failed at 43.0315s on `it saci:` before d61f08f (#83). E15 failed at 51.8675s on `The third grave already had my` before 93269f4 (#88). The available t=1s frames both pass raw OCR even on those older implementations. This set establishes a data-driven integration check but does not yet close either historical false-negative gap. Supply the original failing frames and publication evidence to complete that acceptance criterion.

`no-subtitle.png` is a synthetic black negative control, not a published frame. No positive subtitle pixels or expected captions were fabricated.
