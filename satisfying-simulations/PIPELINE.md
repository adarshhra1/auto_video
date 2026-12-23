# Satisfying Simulation Engine — Pipeline (v2)

**New agent creating a video? Read `AGENTS.md` first** — it has the exact
command recipe and tells you which few files to open. This file is the full
command/contract reference; read it only when you need Phase 0–8 details or
failure recovery. `assets/README.md` and `specs/README.md` cover asset/spec
workflows. Authoritative contract (reference only, gitignored):
`../Pipelines Instructions/Video Creation Guide/Satisfying Simulation Engine 43c090fc241181ff9276fd08c4df451c.md`.
Do not build a video unless the user explicitly asks.

## 0. Environment

From `satisfying-simulations/` use only repo-local tools:

```bash
../.venv/bin/python check_env.py            # or: pipeline.py doctor
../.venv/bin/python -m pytest -q -o addopts="" tests
```

Pinned deps (`requirements.txt`): Pymunk 7.4.0, NumPy 2.5.5, Pillow 13.0.0,
pytest 9.2.0 (+cffi/pycparser). FFmpeg/FFprobe 7.0 are repo-local in
`../.venv/bin`. `check_env.py` fails if `sys.prefix` is not the repo `.venv`,
a pin differs, or Pymunk is not 7.x.

## 1. Layout

```text
satisfying-simulations/
  AGENTS.md  PIPELINE.md  README.md  requirements.txt  concepts-log.md
  check_env.py  validate_concept.py  pipeline.py  build_video.py
  assets/index.json + themes/<id>/{theme.py,design_sheet.md,
    make_design_prototypes.py,prototypes/*.png,asset.json}
  specs/index.json + templates/ + approved/
  src/sse/{assets,spec_builder,finalize,run,paths}.py
  src/sse/{simulation,events,bake,rendering,audio,export,validation}/
  tests/unit/ tests/integration/ tests/fixtures/
  tools/archive/                  old ad-hoc spec generators (reference only)
  runs/                           timestamped isolated runs (gitignored)
  legacy_v0/                      archived old kit (do not use)
```

## 2. Spec and validator

`pipeline.py validate` / `validate_concept.py` enforce strict v2 rules
(unknown/missing fields, types, invariants, unsafe values rejected):

- `spec_version` 2, 1080×1920, 30 FPS, format A duration 33–55 s, seed inside
  `simulation.seed_search` range, `on_screen_text: false`.
- Gate 1–3 fields: theme/viewer experience/hook/progression/payoff/originality;
  `visual_design` with palette roles, draw order, ≥ 3 prototype paths, optional
  `visual_design.asset_id`; ≥ 3 surface changes and ≥ 3 numeric rule changes;
  palette 5–6 hex.
- Pymunk 7 engine, timestep ≤ 1/240 s (default 1/480 s = 8 substeps/frame),
  gravity down, zero initial velocity, one ball at (540, 960) r=15; 160-segment
  wall chamber (20–40 px thick, centre (540,960), inner radius 460); blade only
  in `sensors` (`sensor_only: true`, kinematic, starts -90°, ~1.45 rad/s),
  never in `colliders`.
- Split rule: `blade_contact_begin`, no response/sustained force, passes
  through, 1.2 s cooldown, exactly two children, up 600–850 px/s, side
  150–350 px/s, queued `apply_after_space_step`.
- Burst rule: measured fill threshold 0.5–0.9 (0.75 ≈ 706 balls; geometry/
  population caps recalculated), hold 1.5–2.5 s, seeded burst impulse (500–1700
  px/s, sideways ±350, upward 0–900) from offset below centre; payoff trigger
  state-threshold only, never fixed time.
- No sleeping while splitting, speed cap ≤ 1700 px/s (scaled under authorised
  override), min wall ≥ 20 px, explicit collision filters, queued mutations.
- Renderer consumes bake only, no text overlays, effects must not hide physics;
  event-driven audio only, no music/voiceover, 48 kHz stereo, 6–10 voices,
  -14 LUFS, TP ≤ -1.5 dBTP, AAC 160–192 kbps; MP4/H.264 High/yuv420p/BT.709/
  30 FPS/faststart/CRF 18–20; QA pass 85, 60% category floor, no critical
  defects, 9-frame contact sheet percentages, exact rubric weights.

### 2.1 Authorised remake overrides (`user_overrides`)

Optional top-level block for a narrowly scoped user-requested speed/bounce
remake (blade speed `(1.0, 4.0]`, split bounce `(1.0, 2.0]`); all five keys
required:

```json
"user_overrides": {
  "authorized": true,
  "request": "remake with same assets, 2x sword speed and 2x split bounce",
  "base_video_id": "astrolabe-reliquary-001",
  "blade_angular_speed_multiplier": 2.0,
  "split_bounce_multiplier": 2.0
}
```

Validator scales ranges: blade speed `1.2×m..1.7×m` rad/s; up impulse
`550×m..700×m` and `750×m..950×m`; side `100×m..220×m` and `300×m..420×m`;
`max_speed_px_per_second` cap `1700×max(m_speed,m_bounce)`;
`first_split_seconds=[1.5/m_speed, 3.5/m_speed]`;
`payoff_seconds=[35/t, 45/t]` with `t=min(m_speed,2.0)`;
`min_quality_score ≥ 75`; `export.duration_seconds_range` inside base format
window divided by `t`. `new-spec --speed-multiplier --bounce-multiplier` computes
these fields.

### 2.2 Reusable assets and specs

- **Assets:** `assets/themes/<id>/` holds `theme.py`, `design_sheet.md`,
  `make_design_prototypes.py`, `prototypes/*.png`, `asset.json`;
  `assets/index.json` records id/version/status/default spec/palette/file
  SHA-256. `pipeline.py assets list|show <id>|verify [<id>]|register --dir
  <path> --asset-id <id> ...|scaffold <id>|refresh` manages the library.
  Draft assets cannot be materialized; registered assets are hash-verified.
- **Materialization:** `new-run --asset <id>` (or spec `visual_design.asset_id`)
  copies asset files into the new run, rewrites the run spec design paths to
  the run's copies, and records asset id/version/source_run + theme/design/
  prototype SHA-256 in `manifest.json`. Existing run dirs are never overwritten.
- **Spec builder:** `pipeline.py new-spec --base <path-or-id> --video-id <new>
  [--asset <id>] [--title] [--seed] [--duration] [--speed-multiplier]
  [--bounce-multiplier] [--override-request] [--set path=json_value]...
  [--out] [--overwrite]` clones/validates an approved spec, scales overrides,
  and refreshes `specs/index.json`.
- **Spec index:** `specs/index.json` lists approved specs (asset, base id,
  multipliers, seed, duration, output) for cheap discovery.

## 3. Build workflow (explicit video request only)

Run from `satisfying-simulations/` with `../.venv/bin/python`.

### Phase 0 — environment and baseline

```bash
../.venv/bin/python check_env.py
../.venv/bin/python -m pytest -q -o addopts="" tests
```

### Phase 1 — Gates 1–3 and spec

1. Draft ≥ 3 themes internally; pick strongest. Complete
   `specs/templates/visual_design_sheet.md`: art direction, materials, lighting,
   palette roles with contrast checks, shape language, edge/surface, layering/
   draw order, generation visual system, framing/safe margins, climax/final
   frame, per-asset definitions.
2. Produce real 1080×1920 prototypes: opening still, isolated asset sheet,
   representative composition. New theme: `pipeline.py assets scaffold <id>`,
   complete `theme.py` + `design_sheet.md` + `make_design_prototypes.py`,
   generate `prototypes/*.png`, inspect, then `pipeline.py assets register
   --dir assets/themes/<id> --asset-id <id>`. Existing registered assets can be
   reused directly.
3. Map designed elements to physics (dynamic/static/kinematic/sensor/
   visual-only/particle), create spec (`new-spec` for variants or template for
   new concepts), replace placeholders, validate:

```bash
../.venv/bin/python pipeline.py validate specs/approved/<video-id>.json
../.venv/bin/python pipeline.py new-run specs/approved/<video-id>.json --asset <asset-id>
```

Creates `runs/YYYY-MM-DD_<video-id>/` with `spec.json`, `manifest.json`
(provenance, spec/asset hashes, artifact slots), isolated subfolders, and
materialized asset. Never overwrite a run.

### Phase 2 — physics tests and short run

```bash
../.venv/bin/python pipeline.py simulate specs/approved/<video-id>.json --max-seconds 5
```

Engine: Pymunk `Space` iter=20, zero damping, sleeping disabled,
`Space.on_collision` begin callback only marks pending splits (no mutation in
callback/`Space.step`); after step each split replaces source with two
next-generation balls offset ±min(34 px, 2r+4) perpendicular to blade, clamped
inside chamber, seeded velocity `(±side, -up)` in `(150–350, 600–850)` px/s,
1.2 s per-ball cooldown; every contact logs accepted/rejected. Measured fill
`entity_count×r²/R²`; threshold with no safety violations triggers queued burst
outside `Space.step` (remove walls/blade, seeded outward impulses from 150 px
below centre, 2.0 s hold). Caps `population_cap`, `max_total_spawned`,
`spawn_rate_cap_per_second`, speed cap, pre-payoff escape/finite checks log
structured JSONL events.

### Phase 3 — seed search

```bash
../.venv/bin/python pipeline.py seed-search --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py seed-search specs/approved/<video-id>.json --single-seed 1
```

Bounded search (`seed_start..seed_end`) varies seeded RNG only. Rejections:
first split outside 1.5–3.5 s (scaled under override), payoff not natural or
outside window, pre-payoff escape/invalid/NaN, safety cap before payoff, score
below `min_quality_score`. Valid candidates use versioned component weights
(opening clarity, split distribution, progression density, spatial balance,
payoff timing/impact, trajectory variety). Best valid seed wins. Outputs
`seed-search.jsonl`, `selected-seed.json`; manifest gets `selected_seed`,
`seed_search`, event-log hash.

### Phase 4 — bake

```bash
../.venv/bin/python pipeline.py bake --run-dir runs/YYYY-MM-DD_<video-id>
```

Reruns selected seed from saved `spec.json` only. Writes `events.jsonl`,
`baked/frames.jsonl.gz` (per frame transforms, angle, ids, generations, radius,
entity_count, fill_ratio, blade_angle, event_range), `baked/bake.json`
(spec/state/event hashes, frame count, duration, split/payoff times, peak count,
validation flags, 0.4 s presentation-only loop fade). Verifies entity counts
against accepted split events/final state; refuses if payoff/hold not reached or
safety limits intervened.

### Phase 5 — render (theme + baked frames only)

Run's `theme.py` implements `specs/templates/theme_module.py`:
`Theme(spec, meta, events)` + `draw_frame(image, frame)` painting Gate 2 assets
in logical 1080×1920. Renderer draws only from baked frame data, applies 0.4 s
presentation fade to frame 0 after hold, rejects blank/undesigned output, pipes
raw frames to FFmpeg H.264 High/yuv420p/BT.709 30 FPS CFR. Draw order:
background/chamber, blade behind balls, balls, burst shards only after `burst`.
No on-screen text unless explicitly requested.

```bash
../.venv/bin/python pipeline.py render --run-dir runs/YYYY-MM-DD_<video-id> --preview
../.venv/bin/python pipeline.py render --run-dir runs/YYYY-MM-DD_<video-id>
```

Render never touches bake/selected simulation; fix theme/renderer and rerun
without re-baking if it fails.

### Phase 6 — event-driven audio

```bash
../.venv/bin/python pipeline.py audio --run-dir runs/YYYY-MM-DD_<video-id>
```

Reads `events.jsonl` + `baked/bake.json`; maps only `accepted: true` events: one
short click/pop per split (bounded pentatonic pitch from contact position +
generation, panned by x), one stronger burst + 8 restrained deterministic
particle pops. Rejected contacts silent. Voice cap from spec (6–10), click-free
envelopes, 48 kHz stereo 16-bit WAV master `audio/audio_master.wav` + auditable
`audio/audio_event_map.json`.

### Phase 7 — assemble and export

```bash
../.venv/bin/python pipeline.py export --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py verify <final.mp4> --spec runs/YYYY-MM-DD_<video-id>/spec.json
```

Exporter measures loudness on clean WAV, two-pass `loudnorm` to ≈ -14 LUFS with
true-peak headroom, encodes AAC-LC stereo 48 kHz at spec bitrate (160–192
kbps), copies H.264 stream, sets `+faststart`, verifies temp encode, atomically
replaces `exports/<output_name>` only on pass. Prefers AudioToolbox `aac_at` CBR
(recorded as `audio_encoder`), falls back to native `aac` (with -80 dBFS dither
if AudioToolbox fails to initialize). `verify.py` checks container, H.264 High,
1080×1920, 30 FPS CFR, yuv420p, square pixels, progressive, BT.709 tags, AAC-LC
48 kHz stereo bitrate, `moov` before `mdat`, full decode, duration window,
loudness -16..-12 LUFS, TP ≤ -1.5 dBTP (+0.05 tolerance). Report saved to
`qa/verify_report.json`; hash recorded. Never deliver on fail.

### Phase 8 — finalize, QA, cover, contact sheet, log

```bash
../.venv/bin/python pipeline.py finalize --run-dir runs/YYYY-MM-DD_<video-id>
```

`finalize` verifies/reuses `qa/verify_report.json` for the matching MP4 hash,
writes 9-frame contact sheet (spec percentages), asset-hero cover (enlarged
render of the asset's main asset, e.g. the ceremonial sword blade; legacy
fallback to a real pre-burst frame only when the asset has no
`main_asset_image`), 20-frame storyboard, full-res key frames,
waveform/spectrogram, updates manifest artifacts/hashes, and writes
`qa/evidence_summary.json` for review. It does not score QA or mark the run
completed.

Inspect evidence, write honest scores to `$RUN/qa/category_scores.json`:

```bash
../.venv/bin/python pipeline.py qa --run-dir "$RUN" --scores "$RUN/qa/category_scores.json"
```

QA rubric (100 points, pass ≥ 85, no category < 60%, no critical defect):
theme 10; visual asset design/material/composition/polish 25; opening/first
event 10; physical correctness/stability 15; escalation/progression 10; payoff
clarity/impact 10; sound design/sync 10; ending/loop 5; technical export/
reproducibility 5.

Automatic rejections: faked/timed event; wrong starting state/rule; pre-payoff
escape/broken collision; unexplained entity-count discrepancy; NaN/Inf/unstable
simulation; payoff not natural; unreadable/broken final pile; audio clipping/
missing/mistimed; corrupt export/wrong media properties; copied reference design
or unlicensed asset.

Visual QA: inspect contact sheet (0/5/10/25/50/75/90/95/100%), full-res first
frame, first split, densest pile, exact payoff, burst, final frame; audit full
video with sound and muted; check phone-size readability, contrast, generation
colour separation, motion smoothness, event clarity, loop seam, overlap/leaks/
ambiguity/clipping/flicker/jitter/audio abruptness/dead sections. Record
timestamp/frame, defect, cause, correction, retest, rerender. Cover must be an
enlarged hero render of the asset's main asset (for `astrolabe-reliquary`, the
ceremonial sword blade) — high-quality JPEG/PNG, asset dominating the frame,
never a generic frame grab or misleading scene.

After passing, append one concise `concepts-log.md` entry (date, video ID,
concept/format, surface/rule changes, versions, timestep, seed, first event,
payoff, peak population, safety interventions, hashes, output paths/checksum,
QA score/pass/defects/corrections, status) and finalize `manifest.json`
(artifacts, hashes, QA, `status: "completed"`,
`approval_before_posting: "pending"`, source). Deliverables: final MP4, cover,
complete spec, manifest, seed search + rationale, event log + baked-state hash,
source, audio master + event map, contact sheet, automated QA report + human
review checklist, completion note with paths/score/limits.

## 4. Failure and recovery

- Physics/spec failures: fix engine/spec, add regression test; never disable a
  failing test or patch with visual effects.
- Invalid seed: reject with reason in `seed-search.jsonl`; choose best valid
  seed; if none pass, improve design/parameters and rerun (never silently lower
  criteria).
- Failed bake: no partial bake written until validation passes; rerun from
  saved spec/seed.
- Failed render: errors leave `baked/`, `events.jsonl`, `selected-seed.json`
  untouched and clean temp video; fix and rerun `render` without re-baking.
- Failed export never replaces an existing valid MP4 or marks the run verified
  (temp file + verification before atomic rename; failure report in
  `qa/export_failure_report.json`).
- Asset hash drift / unknown or draft asset fails closed; re-register only after
  intentional asset edits. Prior runs are never overwritten; create a new
  timestamped run and link the prior attempt in manifest/completion note.

## 5. Non-default formats (only on explicit user selection)

`sub_format` B–H accepted by validator with their duration windows/rules (B
25–45 s; C–H 12–45 s; D 4–50 entrants; E 3–4 tracks; H one entrant per side;
E/H require `single_variable`; G requires `flat_2d: true` unless 3D separately
approved). The engine implements format **A** only; other formats need their own
physics implementation while retaining logging, seed-search, bake, audio,
export and QA contracts.

## 6. Legacy archive

`legacy_v0/` is the old non-Pymunk kit (modes/text overlays, old validator/
tests). `tools/archive/` keeps old ad-hoc spec generators. Both are historical
reference only; do not run or extend them for new builds.
