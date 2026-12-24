# Reusable Visual Asset Library

**Agent shortcut:** to reuse an existing visual, read only `assets/index.json`
(pick `asset_id`) and pass `--asset <asset-id>` to `build_video.py` /
`new-run`. You do **not** need to open `theme.py` or `design_sheet.md` unless
you are changing the visuals.

Canonical, versioned visual assets shared across satisfying-simulation videos.
A run never reads from this folder at render time: `pipeline.py new-run` or
`build_video.py --asset <id>` copies the asset files into the new run, rewrites
the run `spec.json` paths, and records asset id + SHA-256 hashes in the run
`manifest.json`. Prior runs remain untouched and self-contained.

## Contents

```text
assets/
  index.json                       compact discovery index (read this first)
  themes/<asset-id>/
    asset.json                     metadata, status, palette, file hashes
    theme.py                       procedural Pillow renderer (bake-only input)
    design_sheet.md                Gate 1-2 design record
    make_design_prototypes.py      regenerates the 3 Gate 2 prototype PNGs
    prototypes/
      opening_scene.png            frame-0 / hook still (1080x1920)
      asset_sheet.png              isolated designed assets + palette
      representative_composition.png  dense pre-payoff composition
      hero_asset.png               enlarged main-asset hero for covers/thumbnails
```

Registered assets are `status: "registered"` and verified by hash. Scaffolded
assets are `status: "draft"` until completed and registered; drafts cannot be
materialized into runs.

Every asset declares its `main_asset` (the single hero object that carries the
hook — for `astrolabe-reliquary`, the ceremonial sword blade) and ships an
enlarged `main_asset_image` hero render (e.g.
`prototypes/hero_asset.png`). Thumbnails and reel covers are built from that
enlarged hero image, never from a generic video frame.

Every registered asset must declare `physics_binding` in `asset.json`. Current
usable format-A mechanics are `rotating_sensor_splitter` and
`gear_ball_splitter` (see sweeper rule below; `bottom_hammer`, `side_press`,
`spring_plunger`, and `orbit_cutter` assets are archived). Their sensor contact queues the same split
rule; the mover config controls geometry, travel and cycle frequency. Bakes
record mover transforms and themes draw those transforms without inventing
motion. Registration verification, JSON creation and run materialization reject
missing or incompatible bindings. The dashboard exposes the selected mover's
cycle frequency and stroke/travel controls, and seed selection works across
registered specs.

### Adding a new physics element safely

Register a new mover kind in `src/sse/mechanics.py` first. Its contract owns
the split event, motion model, speed field, and which mutation controls apply.
Asset bindings resolve through the same registry, so the validator, Create
JSONs page, and variant generator share one compatibility source. Implement
new geometry or motion in `src/sse/simulation/engine.py` under the new kind or
motion model; do not change another kind's behavior to accommodate it. Add
that asset's theme and prototypes separately, then add cross-seed/asset tests
that validate every offered mutation. Run `pipeline.py assets verify` before
using the new asset. Unsupported mechanics fail closed with a clear error.

## Commands (from `satisfying-simulations/`)

```bash
# discover without reading theme.py or large specs
../.venv/bin/python pipeline.py assets list
../.venv/bin/python pipeline.py assets show astrolabe-reliquary
../.venv/bin/python pipeline.py assets verify

# create a new asset scaffold, complete Gate 1-2, then register
../.venv/bin/python pipeline.py assets scaffold my-theme --name "My Theme"
# edit assets/themes/my-theme/{theme.py,design_sheet.md}, add
# make_design_prototypes.py and prototypes/*.png
../.venv/bin/python pipeline.py assets register \
  --dir assets/themes/my-theme --asset-id my-theme --name "My Theme" \
  --description "..." --default-spec specs/approved/<video-id>.json \
  --source-run runs/<date>_<video-id> --palette "#...,#..." \
  --background "#07090D" --generation-colors "#..." \
  --tags "tag1,tag2" --version 1.0.0
```

Re-registering is required after intentionally changing any asset file; the
verifier fails on hash drift or an out-of-sync `assets/index.json`.

## Using an asset in a new video

```bash
../.venv/bin/python pipeline.py new-spec \
  --base astrolabe-reliquary-001 \
  --video-id astrolabe-reliquary-007 \
  --asset astrolabe-reliquary \
  --title "The Astrolabe Reliquary — Variant 007" \
  --seed 25 --duration 44 \
  --set "concept_one_line=New single-sentence concept."
../.venv/bin/python build_video.py specs/approved/astrolabe-reliquary-007.json \
  --asset astrolabe-reliquary
```

For a new visual theme, build the asset first, then reference it with
`new-spec --asset <new-asset-id>`. Do not copy a 693-line `theme.py` or a
400-line spec into your context to make a variant; use the indexes and CLI.

## Sweeper rule + archived assets (2026-12-23)

Every usable asset must have a rotating or orbiting sweeper that
guarantees repeated contact across the chamber: either a radial
sweep covering the full disc (sensor roughly r40-460), or an
orbiting gear ball whose annulus the settled balls keep crossing
(`spiked-ball-arena`, the dashboard default, and
`rainbow-spike-rim`). A mover that only reaches one side, the
bottom, a centre column, or a small central disc stalls once balls
settle away from it, so it does not qualify. Validate new assets
with `tests/test_asset_sweeper_coverage.py` (headless engine,
music disabled, 3 seeds, 24 s: first split <= 3 s, growth, no
no-split stall > 6 s before burst/fill).

Archived 2026-12-23 for failing that rule (`status: "archived"` in
`asset.json` + `index.json`, with `archived_reason`): `orbiting-cutter`,
`escape-square-arena`, `escape-concentric-rings`, `bottom-hammer`,
`bounce-tower-disc`, `domino-chain-reaction`, `spring-plunger`,
`side-press`, `neon-race-tracks`, `break-glass-chamber`. Their
folders, prototypes, specs and videos are kept; existing specs
still load and simulate. Archived assets are excluded from the
dashboard picker and unregistered list, cannot be duplicated,
re-registered, materialized, or used for new specs/runs, and
their showcase entries are rejected so they cannot upload.
`assets verify` skips archived assets like drafts.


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
- Pitch black `#000000` flat background, no nebula, stars, glow, trails or on-screen text. Balls use deterministic spectrum generation colours (30-degree hue step per generation; same generation, same colour).
- Exactly one ball drops from the exact centre under gravity 1400 px/s^2. The mover is sensor-only (passes through balls, never carries or pushes them); each contact splits one ball into two inheriting tangential velocity with a small nudge, cooldown 0.35 s, fill threshold 0.85, then complete fill and burst/spill.
- Payoff tuning (`payoff_tuning`) grid-searches mover speed on the exact final spec to land burst in 32-40 s; already-tuned specs are not re-tuned.
- Audio is clicks only: event-driven split clicks and burst sound, no music, no music assignment and no music credit in captions for these videos.
- Awaiting-review write-back: rendered MP4 spec hash must equal the final spec hash, no upload receipts, review decision `awaiting_review`. Caption is an unrelated story from the caption bank Ready list plus hashtags; do not move it to Used until an actual upload.
