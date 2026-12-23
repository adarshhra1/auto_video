# Satisfying Simulation Engine

Turns one approved JSON concept spec into a deterministic 1080×1920, 30 FPS
vertical satisfying-simulation MP4 using Pymunk 7 physics, a reusable
procedural visual asset (`theme.py`), event-driven audio, and repo-local FFmpeg.

## Agent quickstart

**If your task is to create a video, read `AGENTS.md` first — it has the exact
command recipe and tells you which few files to open.** Do not scan the whole
folder or read `theme.py`, old runs, `baked/`, `outputs/`, or `legacy_v0/`.

Minimal flow from `satisfying-simulations/`:

```bash
# spec JSON already at specs/approved/<new-video-id>.json
../.venv/bin/python pipeline.py validate specs/approved/<new-video-id>.json
../.venv/bin/python build_video.py specs/approved/<new-video-id>.json --asset astrolabe-reliquary
RUN=runs/YYYY-MM-DD_<new-video-id>
../.venv/bin/python pipeline.py finalize --run-dir "$RUN"
../.venv/bin/python pipeline.py qa --run-dir "$RUN" --scores "$RUN/qa/category_scores.json"
```

Create a variant spec without hand-editing JSON:

```bash
../.venv/bin/python pipeline.py new-spec \
  --base astrolabe-reliquary-001 \
  --video-id <new-video-id> \
  --asset astrolabe-reliquary \
  --title "The Astrolabe Reliquary — <Variant>" \
  --seed 25 --duration 44
```

## What to read

| File | Purpose |
| --- | --- |
| `AGENTS.md` | **Agent entry point:** exact build commands, guardrails, routing |
| `assets/index.json` + `assets/README.md` | Reusable visual assets (read index before any `theme.py`) |
| `specs/index.json` + `specs/README.md` | Compact approved-spec index and spec creation workflow |
| `PIPELINE.md` | Full contract, Phase 0–8 command reference, failure recovery |
| `specs/templates/` | Strict spec template, Gate 1–2 design template, theme protocol, QA checklist |
| `concepts-log.md` | Completed-build log |

## Folder structure

```text
satisfying-simulations/
  AGENTS.md  README.md  PIPELINE.md  concepts-log.md
  pipeline.py  build_video.py  check_env.py  validate_concept.py
  assets/
    index.json                  compact asset index (read first)
    themes/<asset-id>/          theme.py, design_sheet.md,
                                make_design_prototypes.py, prototypes/, asset.json
  specs/
    index.json                  compact approved-spec index
    approved/                   approved concept JSON specs
    templates/                  spec / design / theme / QA templates
  src/sse/                      engine, seed search, bake, render, audio, export,
                                validation, assets, spec builder, finalize
  tests/                        unit + integration tests
  runs/                         timestamped isolated evidence (gitignored)
  tools/archive/                old ad-hoc spec generators (reference only)
  legacy_v0/                    archived old kit (do not use)
```

## What the build does

1. `src/sse/simulation/engine.py` — Pymunk 7 physics (format A: one falling
   bead, sensor-only rotating sword, split on contact, measured-fill burst).
2. `src/sse/simulation/seed_search.py` — bounded seeds; highest-scoring valid
   seed wins.
3. `src/sse/bake/baker.py` — reruns chosen seed; writes per-frame transforms and
   counts to `baked/frames.jsonl.gz` + `baked/bake.json`.
4. `runs/<run>/theme.py` (materialized from `assets/themes/<id>/`) draws each
   baked frame with Pillow; `rendering/renderer.py` pipes frames to FFmpeg.
5. `src/sse/audio/synth.py` — event-driven audio from accepted events.
6. `src/sse/export/exporter.py` + `verify.py` — loudnorm, mux, verify MP4.
7. `src/sse/finalize.py` — standard QA inspection artifacts from the MP4.

## Where to change what

| Want to change | Edit |
| --- | --- |
| Reusable visuals/palette/materials/burst effects | `assets/themes/<id>/theme.py` + prototypes, then `pipeline.py assets register` |
| New concept/physics values/timing/seed/filename | `pipeline.py new-spec` → `specs/approved/<id>.json` |
| Physics/event rules (new mechanics) | `src/sse/simulation/engine.py` + tests |
| Seed scoring/rejection | `src/sse/simulation/seed_search.py` + tests |
| Strict spec validation/overrides | `src/sse/validation/spec.py` + tests |
| Spec scaffolding/override scaling | `src/sse/spec_builder.py` |
| Asset library/materialization/hashes | `src/sse/assets.py` |
| QA rubric helper | `src/sse/validation/qa.py` |
| Bake output | `src/sse/bake/baker.py` |
| Renderer/FFmpeg piping | `src/sse/rendering/renderer.py` |
| Contact sheet/storyboard/cover/audio visuals | `src/sse/rendering/artifacts.py` |
| Finalize/evidence summary | `src/sse/finalize.py` |
| Audio synthesis | `src/sse/audio/synth.py` |
| Loudnorm/mux/export/verify | `src/sse/export/exporter.py`, `verify.py` |
| CLI/manifest updates | `pipeline.py`, `src/sse/run.py` |

## Definition of done

Validator pass; Gate 1–3 artefacts (or registered reused asset); preview
inspected before final; seed search rationale; deterministic bake + hashes;
event audio + map; verified MP4 (H.264 High 1080×1920 30 FPS CFR yuv420p
BT.709 faststart, AAC-LC 48 kHz stereo 160–192 kbps, -16..-12 LUFS,
TP ≤ -1.5 dBTP, full decode); 9-frame contact sheet; asset-hero cover
(enlarged main asset, e.g. the ceremonial sword blade) or legacy real-frame
fallback when no `main_asset_image` exists; storyboard/key frames/audio visuals
inspected; QA ≥ 85/100, every
category ≥ 60%, no critical defect; review checklist + completion note;
complete manifest (`status: "completed"`,
`approval_before_posting: "pending"`); `concepts-log.md` entry; no posting.

## Known limitations

- Headless environment cannot literally play audio or do a real-time watch-
  through; QA relies on inspected frames/storyboards, waveform/spectrogram, cue
  maps, full decode and loudness/true-peak measurements. State this in the
  completion note; recommend human review.
- Dense late splitting hits the 8-voice audio cap; skipped split cues are logged
  with `skip_reason: "voice_cap"` in `audio_event_map.json` (001: 106, 002:
  227). Do not omit this from QA notes.
- Post-burst shards and coral shock ring are deterministic visual-only
  choreography derived from the baked burst event; bead motion is baked Pymunk
  physics only. `theme.py` must never alter physics.
