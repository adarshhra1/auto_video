# Satisfying Simulation Engine — Pipeline (v2)

**New agent creating a video? Read `AGENTS.md` first** — it has the exact
command recipe and tells you which few files to open. This file is the full
command/contract reference; read it only when you need Phase 0–8 details or
failure recovery. `assets/README.md` and `specs/README.md` cover asset/spec
workflows. Authoritative contract (reference only, gitignored):
`../Pipelines Instructions/Video Creation Guide/Satisfying Simulation Engine 43c090fc241181ff9276fd08c4df451c.md`.
Do not build a video unless the user explicitly asks.

**Current format:** V7 quality playbook in `AGENTS.md` and at the end of this file supersedes legacy format-A details in sections 2-5 where they conflict (gravity, sensor-only, no text/music, early fill burst, no payoff gate). Sections 2-5 remain engine/export/QA reference and historical contract.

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
  in `sensors` (`sensor_only: true`, kinematic, starts 45° for new specs (0° right, 90° down in y-down coords, so the blade reaches the centre-dropped ball promptly instead of a half turn later; existing specs keep their angle), ~1.45 rad/s),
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
  Sweeper rule (2026-12-23): usable assets need a rotating/orbiting
  sweeper guaranteeing repeated contact across the chamber (full-disc
  radial sweep or orbiting gear ball; default `spiked-ball-arena`).
  Archived (`status: "archived"`, kept on disk, excluded from picker,
  duplicate/register/materialize/new-spec, showcase entries rejected):
  `orbiting-cutter`, `escape-square-arena`, `escape-concentric-rings`,
  `bottom-hammer`, `bounce-tower-disc`, `domino-chain-reaction`,
  `spring-plunger`, `side-press`, `neon-race-tracks`,
  `break-glass-chamber`. Validate with
  `tests/test_asset_sweeper_coverage.py`.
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


## Final two assets (2026-12-23)

Dashboard picker/catalog keeps exactly two registered assets:
`astrolabe-reliquary`, `spiked-ball-arena` (default).
All other 21 assets are `status: "archived"`, excluded from picker,
duplicate/register/materialize/new-spec/run, with asset folders
preserved. Newly archived in final culls: `splitter-funnel-chamber`,
`sword-crowd-arena`, `molten-glass-kiln`,
`spiked-robot-arena`, `bounce-duplicate-circle`,
`rotating-barrier-powers`, `versus-split-arenas`,
`grow-on-collision-orbs`, `crash-counter-chamber`,
`last-ball-standing-arena`, `rainbow-spike-rim`, plus 10 earlier
non-sweeping assets. Removed-asset showcase entries are rejected and
must not upload. On 2026-12-23 all unuploaded video entries and their
local spec/caption/run artifacts were removed; only uploaded-receipt
entries remain in registry/manifest.

## Simple pitch-black format (2026-12-23, v1.2 assets)

- Picker assets are only `astrolabe-reliquary` (thin brass ring, plain ivory sword) and `spiked-ball-arena` (silver internal ring gear, orbiting silver spiked gear ball). All other assets stay archived; do not unarchive them in a sync.
- Pitch black `#000000` flat background, no nebula, stars, glow or trails; only on-screen text is v7 hook question + live count. Balls use deterministic spectrum generation colours (30-degree hue step per generation; same generation, same colour).
- Zero gravity (Adarsh, 2026-12-23, supersedes the gravity centre-drop): exactly one ball launches from the exact centre in a seeded random direction (`initial_velocity_random`), gravity `{x: 0, y: 0}`, elastic bounces (restitution 0.98, friction 0), balls distributed across the chamber with no pile or settling. Splitter artefacts: one by default, multiple sometimes (v7 two swords / two gear balls). Solid colliders: bounce back + split on contact, reflect off normal + random spread, colour change every split. Cooldown tuned (v7 0.25 s / 1.6 s). Burst only at 100% packed, never early fill threshold. Declaring `simulation.zero_gravity: true` makes the validator enforce this bundle; `spec_builder` applies it by default to new specs for these two assets.
- Slow start + payoff pass (Adarsh, 2026-12-24): centre ball is thrown in a random direction with splitter phase chosen by trajectory search so it laps the chamber a few times before first splitter contact (first split 3-6 s). Every video passes only if payoff (fill/burst) lands within 45 s; payoff tuning selects slow-start + burst 32-40 s (<=42.5 s acceptable) on the exact final spec with music as final, recording `payoff_pass`. Already-tuned specs are not re-tuned.
- Music restored (Adarsh, 2026-12-24): NCS beat-drop track required, least-used assignment, low volume/slow mover early, build-up, speed/volume jump at drop, split clicks underneath, exact credit in captions. Clicks-only was v2 only.
- Beat-drop speed/volume (Adarsh, 2026-12-24 08:46 IST): mover speed is linked to the beat drop. Before the drop the mover runs flat at whatever its current (pre-drop) speed is; after the drop it must run at at least 4x that actual pre-drop angular/orbit speed (`post_drop_speed_multiplier >= 4.0`, smoothstep ramp over `speed_ramp_s` starting at the drop, recorded `pre_drop_mover_speed_rad_per_s` / `post_drop_mover_speed_rad_per_s` / `post_drop_speed_ratio` in `spec.music`; validator fails <4x when music/drop is present). Defaults: calm 0.65x base -> chaos 2.6x base. No beat pulse/intensity scaling on mover speed in beat-drop mode, otherwise the instantaneous ratio could dip below 4x. Music volume is exactly 70% before the drop and 100% after it (fractions of `song_volume`); the build-up window may ramp 70% -> 100% approaching the drop, reaching 100% exactly at the drop, never below 70% pre-drop and never above 100% post-drop. Split clicks stay underneath. Retune base speed/cooldown/ball speed so first split stays 3-6 s and payoff burst targets 32-40 s (pass <45 s) at the faster post-drop speed; post-drop mover surface displacement per fixed substep must stay <= half a ball radius (tunnelling guard in validator + payoff tuning).
- Awaiting-review write-back: rendered MP4 spec hash must equal the final spec hash, no upload receipts, review decision `awaiting_review`. Caption is an unrelated story from the caption bank Ready list plus hashtags; do not move it to Used until an actual upload.
- Beat-drop visible-speed floor (Adarsh, 2026-12-24 v5): 4x ratio alone is not enough. V4 baked phase really was 4.0x, but post-drop speeds were only 0.572 rad/s (sword) / 0.468 rad/s (gear orbit) = 33/27 deg/s, 11-13 s per revolution, so on screen it read as not increasing. Angular movers must reach post-drop >= 1.2 rad/s (`MIN_POST_DROP_MOVER_SPEED_RAD_PER_S`, validator fails below, payoff tuning skips below-floor grid points); pre-drop is then >=0.30 rad/s at 4x. Tune payoff with cooldown/ball speed/phase, never by slowing mover below floor. Verify from baked/engine phase samples d(theta)/dt at drop-2..drop-1 vs drop+1..drop+2: ratio >=4 AND post >=1.2 rad/s, phase continuous through ramp.
- Solid splitter + 100% packed burst (Adarsh, 2026-12-24 v5): real collisions everywhere. Sword blade and gear teeth/core are solid colliders (not sensors): ball bounces back from splitter surface and splits into two on contact, children reflect incident velocity about contact normal with restitution + small random spread, no pass-through/tunnelling/overlap; cooldown contacts bounce without splitting. Ball-ball and chamber collisions remain physical; containment projection prevents gear-nip squeeze escapes. Burst only when 100% packed: capacity=floor(0.84*(R/r)^2) balls (2D random close packing fraction 0.84), packed_percent=100*count/capacity recorded in snapshot/bake/spec, trigger >=100, never earlier fill threshold. Retune cooldown/speed so first split 3-6s and packed burst <45s.

## Per-beat speed escalation (2026-12-24 v6)

After the beat drop reaches at least 4x pre-drop mover speed
(and at least 1.2 rad/s), speed does not stay there. Every beat
after the drop multiplies mover angular/orbit speed by 1.02
(smooth 0.18 s ramp per beat), monotonic increasing until the
100%-packed burst. Absolute safety cap 5.0 rad/s with engine
adaptive micro-substeps against tunnelling. Specs record
`beat_escalation_table` (beat times + speeds drop->burst),
`final_mover_speed_rad_per_s` and final ratios; validator
requires escalation enabled, factor >= 1.01, monotonic table
and final speed above drop speed. Sparse beat detection falls
back to a BPM grid anchored at the drop. Volume stays 70%
pre-drop / 100% post-drop; slow start first split 3-6 s;
payoff passes only with burst under 45 s.

## Hook ball-count overlay (2026-12-24 v7)

Final hook (Adarsh, 2026-12-24): small white text top centre,
"How many balls till the first beat drop?", with the live ball
count directly below it. Count starts at 1, is the exact baked
entity_count per frame (+1 per accepted split), keeps increasing
after the drop, question + count stay the whole video, and the
count freezes at the peak during burst/spill so it never
decreases (`spec.overlay.count_mode: live_peak_frozen`,
`src/sse/rendering/overlay.py`, drawn by renderer after theme,
above chamber, bottom above y=420 at 1080x1920). This is the
only on-screen text allowed: `on_screen_text: true` exactly when
`spec.overlay.enabled`, validator enforces exact hook text.
Dashboard Create JSONs and spec_builder stamp it by default.

## Dramatic bounce + ball-speed escalation (2026-12-24 v9)

Split contact must react dramatically, not merely reflect at
incident speed. Children reflect about the contact normal with
restitution 1.35, reflected energy boosted x1.45, mover surface
velocity transferred x1.15, opposite tangential separation pop
260 px/s, minimum normal speed 420 px/s, and 30-degree spread
that widens with escalation (cap x1.8). Cooldown contacts use
the same lively solid mover elasticity and bounce without
splitting. No pass-through/tunnelling/overlap; individual ball
speed remains capped by `max_speed_px_per_second`.

Balls themselves also get faster with time: exactly 1.0x before
the beat drop (calm slow start), then every beat after the drop
multiplies every ball velocity by 1.025 (0.18 s smooth ramp,
cumulative cap x3.25), on top of split boosts. Record
`ball_speed_factor` in the beat table/snapshot and
`final_ball_speed_factor` at burst. Verify measured mean/p90
ball speed early vs drop vs mid vs pre-burst increasing, child
speed / incident speed ratios, first split 3-6 s, burst 32-40 s
target and pass only <45 s at 100% packed. Retune cooldown for
payoff; never remove the drama/escalation to hit time.

## V7 quality playbook — canonical satisfying-simulation recipe (2026-12-24)

Adarsh approved the v7 Astrolabe and Spiked Ball videos. This section is the
current quality bar and supersedes conflicting older guidance below/above
(gravity centre-drop, sensor-only splitter, no text, clicks-only, flat
post-drop speed, early fill burst, and no-payoff-timing). Older sections are
historical context only where they conflict. Do not invent extra aesthetic
rules or numeric bounds Adarsh did not set; the numbers here are his rules or
measured v7 defaults, not a licence to block unrelated physics edits.

### Why v7 works

- **One readable idea:** one ball, one chamber, one splitter mechanic,
  exponential multiplication, packed burst. Nothing decorative competes.
- **Retention arc:** hook question + live count gives a number to watch;
  slow laps create anticipation; first split starts growth; beat drop changes
  sound and motion together; per-beat escalation keeps promising more;
  100%-packed burst pays it off.
- **Physical credibility:** zero-g random motion fills the whole chamber;
  solid splitter contact visibly bounces balls back; colour change makes
  every generation/split legible.
- **Measured, not vibes:** first split, drop, speed ratio/floor/escalation,
  packed percent, payoff time and count are recorded and verified.

### Asset acceptance checklist

- [ ] Active picker currently exactly two assets: `astrolabe-reliquary` and
  `spiked-ball-arena` (default). Other 21 stay archived, folders preserved;
  do not unarchive in a sync. New assets only one by one, on request.
- [ ] Pitch black `#000000`, simple flat shapes, one chamber, one obvious
  splitter artefact. No nebula/stars/glow/trails/robot/arm/decorative centre
  piece, no AI-looking loaded detail.
- [ ] Splitter is a rotating/orbiting sweeper that repeatedly reaches balls
  across the chamber/rest zones. Reject centre-only, bottom-only, press,
  hammer, escape, domino or other mechanics where balls can stall untouched.
- [ ] Visible splitter geometry equals collision geometry. It is solid:
  balls bounce back from its surface and split on contact. No sensor
  pass-through, carrying, pushing-through, tunnelling or overlap.
- [ ] Reuse before creating: multiple instances of an existing artefact
  (two opposing swords, two opposite-phase gear balls) are allowed
  sometimes when contact/payoff/variety improves. Not always two; one is
  default when it works better.
- [ ] Future asset research: start from a proven reference/template Adarsh
  points at or saved/winning examples, adapt one asset at a time, similar
  not copied, no watermark/text. Prove sweeper coverage headlessly before
  rendering a showcase or adding to picker.

### Video recipe / timing arc

1. **Hook (0 s):** small white top-centre text exactly
   `How many balls till the first beat drop?`; live count directly below,
   starting at 1, exact baked `entity_count`, +1 per accepted split, stays
   whole video, freezes at peak during burst/spill so never decreases.
   This is the only on-screen text. Keep it above chamber, mobile-readable.
2. **Slow start:** exactly one ball at exact centre, zero gravity, seeded
   random direction (v7 initial speed 480-560 px/s). Trajectory/splitter
   phase search makes it lap a few times without touching splitter;
   first split **3-6 s**. No invisible disabling to fake delay.
3. **Growth:** touch splitter -> exactly two children, visible generation
   colour change every split (30-degree spectrum step), children react
   dramatically off contact normal (v9: restitution 1.35, x1.45 boost,
   x1.15 mover-surface transfer, 260 px/s separation pop, widening
   spread), elastic chamber/ball collisions, no pile/settling.
   Cooldown only prevents retrigger; cooldown contacts still bounce.
4. **Beat drop (target 11-16 s):** NCS/licensed beat-drop music required,
   least-used pool track, exact credit in caption, split clicks underneath.
   Volume **70% pre-drop -> 100% at/after drop** (build-up may ramp
   70->100 approaching drop; never below 70 before, never above 100 after).
5. **Speed:** mover flat/slow pre-drop; at drop at least **4x actual
   pre-drop angular/orbit speed AND at least 1.2 rad/s** (v7:
   0.325 -> 1.300 rad/s). Ratio alone failed in v4 because absolute speed
   was invisible. Then **x1.02 on every beat after drop**, smooth ramp,
   monotonic until burst, safety cap 5.0 rad/s + adaptive micro-substeps.
   Record beat table and final speed (v7 Astrolabe 4.060, Spiked 2.928).
   Balls also escalate x1.025 on every beat after the drop (v9, cap x3.25;
   exactly 1.0x before drop), so motion gets more chaotic with time.
6. **Payoff:** burst only at **100% packed**
   (`capacity=floor(0.84*(R/r)^2)`, trigger `packed_percent>=100`, never
   earlier fill threshold). Target burst **32-40 s**; pass only **<45 s**
   (<=42.5 s acceptable in tuning). Tune phase/cooldown/ball speed; never
   slow mover below floor or burst early to hit time.
7. **Caption:** unrelated engaging short story written directly, hashtags
   after story, exact music credit appended. Do not mark story/music used
   until actual upload receipt.

### Tuning and QA gates

- Tune on exact final spec with music/drop/escalation as final; record
  `payoff_pass`, first split, burst, peak/capacity/packed percent, song/drop,
  pre/post/final mover speed, beat table, artefact count, cooldown.
- Verify measured phase speed `d(theta)/dt` pre-drop, post-drop, mid and
  pre-burst: ratio >=4, post >=1.2 rad/s, then monotonic increase.
  Spec fields alone are not proof (v4 lesson).
- Verify bounce: child normal velocity away from moving splitter surface,
  child/incident speed ratio >1 on average, separation pop visible;
  measured mean/p90 ball speed increases early -> drop -> mid -> pre-burst;
  no escapes, NaN, tunnelling, overlap, stall, count mismatch.
- Verify overlay count sequence against bake events; question/count do not
  cover chamber; pitch-black corners; 1080x1920/30 fps export checks.
- Agents write rules/JSON and render through TwoBallLoop website/dashboard
  when Adarsh authorises that iteration; no agent-side final rendering.
  Verify playable in Awaiting review, duration/status/failures. No approve,
  upload or delete without his explicit instruction. Only Adarsh deletes.
- Batch count N is set by Adarsh per request; never assume 20. Registry/
  manifest/captions/ledgers stay synced; rendered spec hash equals final
  spec; stale renders cannot upload.

### Failure modes / lessons v1-v7

- Gravity pile, centre drop, sensor pass-through: balls settle/stall or
  splitter looks fake. Use zero-g random motion + solid bounce.
- Too many/detailed assets, decorative centre/robot: mechanic unreadable,
  balls may never touch splitter. Simple sweeper assets only, one by one.
- Clicks-only/no hook: weaker retention. Music drop + question/count.
- First split instant or payoff too fast/late: no anticipation or no payoff.
  Slow laps 3-6 s, burst 32-40 s, hard pass <45 s.
- 4x but tiny absolute speed, or flat after drop: looks unchanged. Floor
  1.2 rad/s + x1.02 every beat.
- Early fill burst: chamber not truly full. Burst at 100% packed only.
- Claimed done without website/metric verification: render through website,
  check playable/status and measured metrics before reporting.

### V7 reference metrics

- Astrolabe v7: first split 5.49 s, drop 12 s, burst 37.56 s, peak 1051,
  packed 100%, speed 0.325 -> 1.300 -> 4.060 rad/s, duration 0:37.
- Spiked Ball v7: first split 3.93 s, drop 13 s, burst 33.26 s, peak 1437,
  packed 100%, speed 0.325 -> 1.300 -> 2.928 rad/s, duration 0:35.

## Formation drop pipeline (2026-12-24)

`simulation.formation` block sampled by `sse.formation.sample_formation`
into ball slots. Mover kind `formation_drop`, asset `formation-drop-disc`.
Shapes disc/circle/ring/heart/star/triangle/square/diamond/line/spiral/
polygon/mask/text. Reference-close `disc` mode: flat-top cylinder
platform (dark elliptical top, silver side wall), 1,600-ball flat
phyllotaxis sheet dropped onto the flat top, vertical column bounce,
centre launch 760px/s vs edge 580px/s (centre bounce higher, smooth
radial falloff), landing notes, spring reform payoff <45s. Validator
requires disc centre bounce > edge bounce. Other shapes: hold, gravity
drop, landing relaunch, spring reform.

Formation v3 (2026-12-24): no song for formation line-up videos.
`spec.music.enabled=false` (reason recorded, no credit in caption),
`simulation.audio.music=false`, `landing_notes=true`. Audio synth
aggregates `formation_landing` collisions per 100ms + radial band
(max 3 bands/bucket) into pentatonic landing notes: pitch by band
(centre higher, edge lower), gain by impact velocity and aggregated
landing count, pan by mean x, 0.24s soft decay, max 10 voices,
peak-limited then loudnormed on export. Overlay
`count_mode: lineup_percent`: percentage from baked ball positions vs
target slots (mean error, 1s smoothed, normalised worst-dropped ->
reform threshold, conservative monotonic envelope) combined with
cumulative landings/total landings capped at 92%; 100% only when
re-formed. Post-reform hold ~0.7s, then stop (loop fade after).
Validator enforces music-off + landing-notes for lineup_percent.

Formation v4 (2026-12-24): drop_height_px 500 (was 250),
first landing ~1.63s. Overlay `count_mode: question_only`:
only "Will they line up again?" at top, no percentage/count
below. Validator enforces formation + exact hook + music-off +
landing-notes for question_only (lineup_percent remains valid
for the v3 spec). Dashboard formation defaults stamp
question_only + 500px; no song assignment.


Image/meme formation (2026-12-24): `formation.shape: "image"` samples a
source image/meme into coloured balls. Spec fields: `source_image`,
optional `source_crop`, `grid_columns`, `quantize_colors`,
`background_saturation_min`/`background_dark_max`/`mask_threshold`
(light low-saturation checkerboard/white removed, enclosed light details
kept), `saturation_boost`/`contrast_boost`, `formation_center`,
`spacing_px`. Slots carry local quantized `color` through bake snapshot
to theme; radial generation still drives landing-note pitch. Same
flat-cylinder column physics: drop 500px, centre bounce higher than
edge, landing notes no song, question-only "Will they line up again?",
reform payoff <45s. Dashboard Create JSONs: formation shape image +
source path/grid columns/quantize colours/background threshold.
First test `formation-20261224-meme-nyan-cat-v1`: Nyan Cat (bold pixel
art, limited palette), 1,578 balls, first landing 1.60s, centre bounce
245px vs edge 154px, re-formed 37.38s. Source/provenance in
`assets/themes/formation-drop-disc/meme_sources/`.
