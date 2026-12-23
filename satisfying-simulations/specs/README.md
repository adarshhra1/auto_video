# Specs — Approved Concepts and Templates

> 2026-12-23: pre-12-23 approved specs were trashed at Adarsh's request, then recovery requested same day. `astrolabe-wide-scatter-003-4x-v2.json` restored from `specs/seed.json`; remaining 21 are in macOS Trash (`~/.Trash/approved`), which agents cannot access — Adarsh to Put Back via Finder, then run `registry.py sync`. Videos/runs remain deleted. Current seed: `specs/seed.json`.

**Agent shortcut:** read `specs/index.json` to find an approved spec and its
asset/overrides. Do not read all files in `specs/approved/` and do not copy a
large JSON by hand unless creating a brand-new concept.

## Layout

```text
specs/
  index.json            compact index: video_id, title, path, asset_id,
                        base_video_id, multipliers, seed, duration, output_name
  approved/<id>.json    validated approved concept specs
  templates/
    default_sword_splitter.json    strict v2 spec template (placeholders)
    visual_design_sheet.md         Gate 1–2 design record template
    theme_module.py                theme / draw_frame protocol example
    qa_review_checklist.md         QA review checklist template
```

## Create a variant of an existing spec (preferred)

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

- `--base` accepts an approved `video_id` or a JSON path.
- `--asset` references a registered asset in `assets/index.json`; omit it to
  inherit the base spec's asset reference (legacy specs infer
  `astrolabe-reliquary` from their design paths).
- `--set path=json_value` changes any field (list indices supported, e.g.
  `simulation.rules.1.conditions.fill_threshold=0.8`).
- `--speed-multiplier` / `--bounce-multiplier` are only for explicitly
  requested authorised remakes; they scale speed, impulse, timing windows,
  duration range and write `user_overrides` automatically.
- The result is validated; existing approved specs are not overwritten unless
  `--overwrite` is passed. `specs/index.json` is refreshed automatically.

Then build:

```bash
../.venv/bin/python build_video.py \
  specs/approved/<new-video-id>.json \
  --asset <asset-id>
```

## Brand-new concept

Copy `specs/templates/default_sword_splitter.json` to
`specs/approved/<new-video-id>.json`, complete all Gate 1–3 fields (theme,
visual design, designed assets, physics mapping), replace every placeholder,
and validate:

```bash
../.venv/bin/python pipeline.py validate specs/approved/<new-video-id>.json
```

`pipeline.py new-run` / `build_video.py` reject any remaining template
placeholders. Never edit a spec inside an existing `runs/` directory; that is
evidence for a prior attempt.
