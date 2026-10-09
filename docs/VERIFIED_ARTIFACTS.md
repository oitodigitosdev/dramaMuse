# Verified episode artifacts

`dramamuse --verificar FOLDER` begins a new attempt by atomically revoking the previous approval before parsing inputs. It copies a whitelist of media, script, manifest, captions, rights and cover inputs into a private sibling bundle. Measurements and proof generation consume that copy. Successful completion writes one schema2 receipt binding the complete inventory, effective profile contract and policy revision. Missing optional files are part of the inventory. Reports and publication journals are excluded from input identity. Manifest shot images must be owned `imagem-NN.png` or `cena-NN.png` basenames; absolute paths, traversal, unlisted files and symlinks are refused. An independent active-attempt marker prevents restoring an older receipt after a new attempt begins.

`dramamuse --publicar --episodio FOLDER` consumes that receipt. It never silently verifies again. Changing an input or the effective contract requires an explicit new verification. Video-only legacy receipts require explicit verification too. All pipeline writes render privately. Promotion checks the prior canonical inventory under a stable sibling lease. Verification, publication, reuse capture and cover edits use that same lease, which survives directory renames. A publication attempt blocks replacement until reconciliation.

Music attribution belongs to `credito.txt` inside the episode. The supported parser requires a named author, a valid separate source URL and CC-BY4.0 license. The Creative Commons license URL cannot serve as the music source. It enriches the established Kevin MacLeod schema with source and license URLs. Explicit verification may capture a complete existing sidecar into the episode. A partial manifest or missing sidecar cannot prove rights. No-track exemption requires `direitos.json` from rendering, bound to the exact MP4 and the absence of a background input. Metadata null alone never waives attribution. A cover cartela carries a no-track exemption only after validating the prior exact-media render evidence.

Publication freezes the selected exact channel IDs, concrete organization, next18h default or explicit schedule, draft state, full caption, per-service metadata and thumbnail before upload. The asset substitution accepts only a typed `HostedMedia` capability binding the approved SHA, immutable resource version and URL. Arbitrary `--video-url` is refused. A durable attempt marker precedes createPost. Timeout or process interruption blocks another create; full reconciliation and recovery remain the separate R4 package.

## Hosting gate remains open

The current Cloudinary adapter cannot demonstrate immutable delivery identity. Buffer creation therefore stops with an explicit hosting error. Offline tests use a proven adapter fixture to exercise exact owned bytes and literal wire payloads. They do not prove a real upload or Buffer delivery.

Cloudinary documents raw uploads preserving files without transformations and `overwrite=false` refusing replacement by that request. Its versioned URLs are cache/version controls, not a documented immutable resource contract. Another authenticated overwrite can replace the public ID. A one-time download comparison does not prove the bytes Buffer will retrieve later. No production configuration, upload, deploy or credentials were changed.

A future hosting adapter must provide byte-preserving immutable resource/version semantics and parse its response at the adapter boundary. Until then #37 is not complete as an operational publishing workflow.

Primary references checked during implementation.

- https://cloudinary.com/documentation/upload_parameters
- https://cloudinary.com/documentation/image_upload_api_reference


The runtime requires ffmpeg, tesseract-ocr and tesseract-ocr-eng. Verification reads
only the copied bundle. Decoded MP4 samples must contain each expected caption and
hook token sequence, with observed glyph height and at most two caption lines.
Profiles declaring shots also require measured interior pixel changes. These are
sampled engineering observations, not calibrated readability or semantic review.

The optional manifesto.politica_av object can require alinhamento_obrigatorio,
semantica_obrigatoria or revisao_integral_obrigatoria. These currently remain
NOT_MEASURED and block when required; CLI always displays that state explicitly.
Default mandatory text and profile motion obligations cannot be disabled. Policy
parameters, algorithm source identity and timing provenance are bound to approval;
changing the manifest, alignment sidecar or verifier implementation requires a new
explicit verification. Missing OCR fails mandatory text measurement. No verification
report establishes actual spoken-word alignment or a complete audiovisual review.
