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

## Music (beat-synced, spec.music)

Optional top-level `spec.music` block; absent/disabled = legacy
clicks-only audio, unchanged physics. Build it from a `music_pool.py`
track with `from sse.music import make_music_block, append_credit`
(`src` is on `sys.path` in pipeline/build_video/batch runner).
`append_credit(caption, spec_or_music_or_track)` appends the exact
`credit_text` after story + hashtags, idempotently.

```json
"music": {
  "enabled": true, "track_id": "...", "title": "...", "artist": "...",
  "credit_text": "Music: ...", "source": "ncs",
  "file_path": "music_pool/<file>.mp3",
  "bpm": 129.2, "beat_times": [0.42, 0.89],
  "sync_mode": "calm-chaos", "pulse_strength": 0.8,
  "rotations_per_beat": 0.1, "song_volume": 0.4, "click_volume": 1.0,
  "volume_envelope": true, "calm_volume_factor": 0.70,
  "chaos_volume_factor": 1.0, "pre_drop_volume_factor": 0.70,
  "post_drop_volume_factor": 1.0,
  "calm_multiplier": 0.65, "chaos_multiplier": 2.6,
  "post_drop_speed_multiplier": 4.0,
  "pre_drop_mover_speed_rad_per_s": 0.156,
  "post_drop_mover_speed_rad_per_s": 0.624,
  "post_drop_speed_ratio": 4.0, "start_offset_s": 0.0
}
```

`file_path` is relative to `satisfying-simulations/` (pool tracks store
`music_pool/<file>`) or absolute. `beat_times` are song-time seconds;
video `t=0` maps to `start_offset_s` in the song. Validator sanity only
(finite, volumes >= 0, beat_times sorted, known sync_mode; enabled
needs file_path, bpm mode needs bpm > 0, pulse/splits need beat_times).
A missing music file fails clearly in `build_video.py` before seed
search/bake/render (also seed-search/bake/audio commands) — never a
silent clicks-only fallback.

Mover sync (deterministic, composed multiplicatively with whatever
moving part the theme defines — radial sword/blade profile
constant/sine/multi_sine/pulse/chirp/ramp/gravity_rotor, or a
frequency mover: bottom hammer, side press, spring plunger,
orbiting cutter/rotor; registry in `src/sse/mechanics.py`, all six
registered themes audited 2026-12-23: astrolabe-reliquary +
molten-glass-kiln are radial, the other four are frequency movers).
Radial movers scale angular velocity; frequency movers integrate
phase at `frequency_hz * multiplier`, so hammer/press/plunger/rotor
speed rises with the music instead of running at a fixed rate.
Gravity-rotor state integrates unscaled, applied omega is scaled.
Beat envelope `env(t) = exp(-(t + start_offset_s - b)/0.25)` for the
latest beat `b <= t + start_offset_s` (0 before the first beat,
peak 1.0 on the beat):

- `calm-chaos` (default, beat-drop): calm->chaos segment chosen
  from the per-second intensity curve (drop at 11-16 s); mover
  flat at pre-drop speed (`base * calm_multiplier`, default
  0.65x) until the drop, smoothstep ramp over `speed_ramp_s`
  (default 0.5 s) at the drop, flat post-drop speed
  (`base * chaos_multiplier`, default 2.6x) at least 4x the
  actual pre-drop speed (2026-12-24; recorded pre/post speeds +
  ratio, validator fails <4x when music/drop is present). No
  beat pulse/intensity scaling on mover speed in beat-drop mode.
- `pulse`: `speed = speed_profile * max(0.2, 1 + pulse_strength *
  (1.5*env(t) - 0.5))` — 1.8x on the beat, 0.6x between beats at
  the default strength 0.8.
- `bpm`: base speed replaced by `2*pi*rotations_per_beat*bpm/60`
  rad/s (radial, sign preserved) or `rotations_per_beat*bpm/60` Hz
  (frequency movers), still shaped by the section envelope.
- `splits`: pulse speed, plus split-cooldown release quantised up to
  the next beat (never earlier; unchanged past the last beat).

Volume envelope (`volume_envelope`, default on): song gain is
`song_volume * factor(t)` with factor exactly 0.70 before the
drop and exactly 1.0 after it; the build-up window ramps
0.70 -> 1.00 approaching the drop, reaching 1.00 exactly at the
drop (never below 0.70 pre-drop, never above 1.00 post-drop).
Clicks are unaffected, fade-in stays 0.3 s, limiter/loudnorm
unchanged (two-pass loudnorm is linear, so the calm/chaos ratio
survives). No segment or envelope off = flat `song_volume`. The
drawer music card overlays intensity (solid) + volume factor
(dashed) with the drop marker.

Audio chain (`pipeline.py audio`): clicks synth -> `audio/audio_clicks.wav`;
song `atrim[start_offset, +duration]` -> silence-pad to duration ->
48 kHz stereo -> `volume` (flat `song_volume`, or the volume-
envelope expression `song_volume*factor(t)`, `eval=frame`) -> fade
in 0.3 s / out 0.8 s;
clicks `volume=click_volume`; `amix(normalize=0)` -> `alimiter(0.89)`
-> `audio/audio_master.wav` (manifest `audio.music` records the track).
Exporter then two-pass loudnorms (-14 LUFS, TP <= -1.5) and AAC-encodes
as before. Track should cover `start_offset_s + video duration`;
shorter tracks pad with silence (no looping, beats would drift).

## Music pipeline end-to-end (dashboard + runner, 2026-12-23)

First use, exact clicks:

1. Mac setup once: `cd satisfying-simulations && ../.venv/bin/pip install -r requirements.txt`
   (librosa is optional: without it beat analysis falls back to
   ffmpeg + onset autocorrelation in `music_pool.py`; a fetch still
   works, BPM/beat_times may just be less precise).
2. Restart the dashboard: Ctrl+C in its terminal, then
   `../.venv/bin/python review_server.py --reload`, open http://127.0.0.1:8766
   and hard-refresh. If the active pool is empty, page load queues
   one auto-fetch job by itself (see cooldown below).
3. **Music** tab → **Fetch songs (10 slots free)**. Watch the fetch
   job log in the Music tab / Jobs. Signed out, NCS allows
   3 downloads/day (20/day signed in), so the first fetch usually
   lands about 3 tracks, not 10; Pixabay may fill some gap. That is
   partial success, not failure: the log ends with
   `music fetch done: N new track(s), X/10 active, Y available`.
   Preview each song with its audio player; credit text is shown
   under it. Fetch again tomorrow to top up toward 10, or sign in
   to NCS later for the 20/day allowance (cookie sign-in is not
   wired up yet).
4. **Create JSONs** → leave **Assign music to each JSON** checked
   (music is ON by default; Settings → Music defaults changes the
   global default, sync mode, pulse strength, volumes, genre
   filter) → **Create JSONs**. Each JSON gets one random available
   track (`spec.music`, pulse sync by default); if the pool is
   short, one synchronous fetch tops it up first. A JSON that still
   gets no song is created with `music.enabled=false` and a clear
   `music pending: ...` reason on its card/drawer/manifest — fetch
   songs, then use the drawer's **Turn music on** / **Re-roll song**.
   Duplicate and next-variant JSONs also get their own track.
   Runner equivalent: `batch_videos/runner.py plan --date ... --count N`
   (add `--no-music` to skip).
5. Open the video drawer → **Music** card: check title/artist/BPM,
   preview, sync mode (`pulse` default, `bpm`, `splits`), volumes,
   start offset, caption credit preview. Re-roll/toggle/settings
   changes mark the render stale.
6. **Render**. The mover runs flat pre-drop, speeds up at least
   4x at the drop with music volume 70% -> 100%, and the song is mixed
   under the clicks. A missing music file fails before seed
   search/bake/render with a clear error — re-roll or toggle music
   off, never a silent clicks-only render.
7. Approve → **Upload YouTube**. Caption files and the dashboard
   caption already carry the exact credit text after story +
   hashtags. When the YouTube receipt is recorded the track becomes
   **used** and frees an active slot.

Lifecycle rules: at most 10 active (available + assigned) tracks,
never more. Assigned on JSON creation; used only after a YouTube
upload receipt (runner and dashboard upload job both); released
back to available on reject, delete, toggle-off, or re-roll (old
track). When active hits 0, the next dashboard load or JSON
creation auto-fetches 10 again; a zero-yield fetch starts a 6h
auto-fetch cooldown (state in `music_pool/fetch_state.json`) so an
exhausted NCS allowance cannot loop — the manual **Fetch songs**
button is always allowed. Used songs stay on disk forever until
Adarsh clicks **Delete used songs** in the Music tab and confirms;
nothing else deletes them (no CLI for it, agents never call it).

Endpoints (localhost only): `GET /api/music/status`,
`POST /api/music/fetch` (job), `POST /api/music/reroll`,
`POST /api/music/toggle` (also saves per-video settings),
`GET|POST /api/music/settings`,
`POST /api/music/delete-used` (`{"confirm": true}` required),
`GET /api/music/audio/<track_id>` (ledger-only, traversal-guarded).
Shared logic: `music_integration.py`; pool: `music_pool.py`;
engine/mix/credit: `src/sse/music.py`.
