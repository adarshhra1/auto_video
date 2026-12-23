# Satisfying Simulations — Agent Entry Point

**If your task is to create a video, read only this file, the spec JSON you were
given (or `specs/index.json`), and `assets/index.json`.** Do not scan or read
the whole folder. Do not read `theme.py`, old runs, `baked/`, `outputs/`, or
`legacy_v0/` unless you are explicitly changing visuals or debugging.

All commands run from `satisfying-simulations/` with repo-local tooling only:
`../.venv/bin/python`.

## Create a video from an existing JSON — exact commands

Replace `<new-video-id>` and `<asset-id>` (`astrolabe-reliquary` for the
existing asset). The spec must be at `specs/approved/<new-video-id>.json` and
have no template placeholders.

```bash
cd satisfying-simulations

# 1. Validate the spec
../.venv/bin/python pipeline.py validate specs/approved/<new-video-id>.json

# 2. Build: fresh run + asset materialization + seed search + bake +
#    preview render + audio + final render + export + verification
../.venv/bin/python build_video.py \
  specs/approved/<new-video-id>.json \
  --asset <asset-id>

# 3. Generate QA inspection artifacts from the verified MP4
RUN=runs/YYYY-MM-DD_<new-video-id>
../.venv/bin/python pipeline.py finalize --run-dir "$RUN"

# 4. Inspect the evidence, write honest scores to "$RUN/qa/category_scores.json"
../.venv/bin/python pipeline.py qa \
  --run-dir "$RUN" \
  --scores "$RUN/qa/category_scores.json"
```

`build_video.py` stops after the verified MP4. `finalize` writes the contact
sheet, cover, storyboard, key frames, waveform/spectrogram, and
`qa/evidence_summary.json`. You must still inspect the evidence, score QA
(≥ 85/100, every category ≥ 60%), write `qa/review_checklist.md` and
`qa/completion_note.md`, mark the manifest complete, and append one entry to
`concepts-log.md`.

## If you only have a topic, or want a variant of an existing spec

Do not copy a 400-line spec by hand and do not read all approved specs. Check
`specs/index.json`, then generate a validated spec:

```bash
../.venv/bin/python pipeline.py new-spec \
  --base astrolabe-reliquary-001 \
  --video-id <new-video-id> \
  --asset astrolabe-reliquary \
  --title "The Astrolabe Reliquary — <Variant>" \
  --seed 25 --duration 44 \
  --set "concept_one_line=..." \
  --set "single_variable=..."
```

Use `--speed-multiplier` / `--bounce-multiplier` only for an explicitly
requested authorised remake; `new-spec` scales speed, impulse, timing windows
and duration range automatically. For a brand-new concept, copy
`specs/templates/default_sword_splitter.json`, complete every Gate 1–3 field,
and validate with `pipeline.py validate <spec>`.

## If you need new visuals

Only then read `assets/README.md` and the relevant asset files. New themes must
be scaffolded and registered before building:

```bash
../.venv/bin/python pipeline.py assets scaffold <new-asset-id> --name "<Name>"
# complete assets/themes/<new-asset-id>/{theme.py,design_sheet.md},
# add make_design_prototypes.py, generate prototypes/*.png, inspect them
../.venv/bin/python pipeline.py assets register \
  --dir assets/themes/<new-asset-id> --asset-id <new-asset-id> ...
```

For reuse, you do not need to open `theme.py`: just pass `--asset <asset-id>`
(or omit it for legacy specs, which infer `astrolabe-reliquary` from their
design paths). Asset metadata, palette, prototypes and hashes are in
`assets/index.json` and `assets/themes/<asset-id>/asset.json`.

## Non-negotiable guardrails

- Build **only when the user explicitly asks for a video**.
- Never overwrite or edit a prior run. Every new video gets a new `video_id`
  and a new `runs/YYYY-MM-DD_<video-id>/` directory.
- Repo-local tools only: `../.venv/bin/python` and repo-local FFmpeg/FFprobe.
- `theme.py` consumes the bake only; never advance or fake physics.
- No on-screen text, music, voiceover, stock/AI video, or external assets by
  default.
- Audio is event-driven only; 48 kHz stereo; ≈ -14 LUFS, TP ≤ -1.5 dBTP.
- Thumbnails/covers use an enlarged hero render of the asset's **main asset**
  (for `astrolabe-reliquary`, the ceremonial sword blade), not a generic video
  frame. Record `main_asset` in `asset.json` and supply a `main_asset_image`
  hero render; `finalize` uses it for `exports/cover.jpg`.
- Honest QA: green tests/codec checks are not visual approval. Inspect the
  contact sheet, storyboard and full-res key frames.
- Never post/upload; human approval before posting is always pending.
- Keep source readable/indented; update tests for any bug fix.

## Deeper reference (only when needed)

| Need | Read |
| --- | --- |
| Asset reuse, scaffold/register/materialize details | `assets/README.md` |
| Spec index / new-spec / template rules | `specs/README.md` |
| Full contract, Phase 0–8 details, failure recovery | `PIPELINE.md` |
| Project overview and edit map | `README.md` |
| Authoritative source page (reference only, gitignored) | `../Pipelines Instructions/Video Creation Guide/Satisfying Simulation Engine 43c090fc241181ff9276fd08c4df451c.md` |
