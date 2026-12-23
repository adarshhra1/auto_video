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
