# Satisfying Simulation Engine — Local Kit

Reference-only source spec (gitignored):
`../Pipelines Instructions/Video Creation Guide/Satisfying Simulation Engine 43c090fc241181ff9276fd08c4df451c.md`.
This file + `AGENTS.md` are the maintained quick contract.

## What this pipeline makes

Code-drawn, silent-watchable satisfying simulation reels: one visible rule, one
progress signal, one payoff, loopable last frame. Sub-formats A–H share one
deterministic engine (`simengine/`) and one concept spec per video.

## Layout

```
satisfying-simulations/
  AGENTS.md                    agent rules for this folder
  PIPELINE.md                  this file
  concept-spec.template.json   copy per video; validated before coding
  concepts/                    one validated JSON spec per planned video
  concepts-log.md              source of truth for what was built
  validate_concept.py          rejects bad specs (A–H rules)
  render_video.py              one-command render (preview or final)
  verify_export.py             ffprobe + full decode + faststart + loudness
  make_contact_sheet.py        0/25/50/75/90/100% contact sheet
  extract_cover.py             deliberate cover frame extraction
  simengine/
    canvas.py                  logical 1080x1920 Pillow canvas
    physics.py                 circle arena physics (spatial grid)
    audio.py                   event-log numpy synth, 48 kHz stereo WAV
    modes.py                   sub-format A–H simulations and drawing
    render.py                  frame pipe to FFmpeg, loudnorm mux, reports
  outputs/                     dated MP4, contact sheet, cover, render JSON
  tests/                       pytest checks
```

Dependencies: `pillow==13.0.0`, `numpy==2.5.5` in the shared repo `.venv`.


## Workflow (one video)

1. Copy `concept-spec.template.json` into `concepts/<name>.json` and fill every
   field, including 3+ changed surface elements and exact own `rule_numbers`.
2. Validate before coding:
   `.venv/bin/python satisfying-simulations/validate_concept.py concepts/<name>.json`
3. Preview 720x1280 at 30 fps:
   `cd satisfying-simulations && ../.venv/bin/python render_video.py --spec concepts/<name>.json --preview`
4. Inspect the 6-frame contact sheet and cover. Fix timing/overlap/legibility.
5. Final 1080x1920 render (verifies export before atomic rename):
   `../.venv/bin/python render_video.py --spec concepts/<name>.json --cover-percent 75`
6. Check with `verify_export.py outputs/<file>.mp4 --spec concepts/<name>.json`
   and log the result in `concepts-log.md`. Stop at human approval before posting.

## Contract enforced by tools

- Canvas 1080x1920, 30 fps; preview is the same logical scene scaled 2/3.
- Safe content area x 65..1015, y 285..1250; hook text y ~292..374; counter/pick
  pill y 1190..1246.
- Fixed timestep (`dt = 1/30`), seeded RNG logged in the spec and report.
- H.264 High, yuv420p, CRF 19, 30 fps, square pixels, BT.709; AAC-LC stereo
  48 kHz at 192k target (AudioToolbox `aac_at` when available, native `aac`
  fallback); faststart; loudnorm about -14 LUFS (verify accepts -16..-12 LUFS
  and true peak <= -0.9 dBTP).
- Last 0.40 s blends back to frame 0 for a seamless loop.
- `outputs/<stem>.render.json` records spec SHA-256, output SHA-256, seed,
  mode summary, event log, audio stats, verify report, Python/packages/FFmpeg
  provenance.

## Sub-format status

All eight modes A–H are implemented and have a validated proof concept with a
final 1080x1920 export and contact sheet (see `concepts-log.md`). Nothing has
been posted; human approval is pending.
