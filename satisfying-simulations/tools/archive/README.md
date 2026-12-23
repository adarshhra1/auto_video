# Archived one-off spec generators

These scripts were ad-hoc generators for the first astrolabe variation,
double-speed, and 4x-speed batches. They hard-coded output paths and design
paths pointing at a single run.

Use the reusable CLI instead (from `satisfying-simulations/`):

```bash
../.venv/bin/python pipeline.py new-spec \
  --base <approved-video-id> \
  --video-id <new-video-id> \
  --asset astrolabe-reliquary \
  --speed-multiplier 2 --bounce-multiplier 2 \
  --seed 25 --duration 24 \
  --override-request "User requested 2x sword speed and 2x bounce" \
  --set "concept_one_line=..."
```

The scripts are kept only as historical reference; do not run them.
