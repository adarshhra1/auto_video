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

Sweeper rule (2026-12-23): a usable asset needs a rotating/orbiting
sweeper guaranteeing repeated contact across the chamber (full-disc
radial sweep, or orbiting gear ball like default `spiked-ball-arena`).
Archived for failing it, folders/specs kept, never reuse for new
work: `orbiting-cutter`, `escape-square-arena`,
`escape-concentric-rings`, `bottom-hammer`, `bounce-tower-disc`,
`domino-chain-reaction`, `spring-plunger`, `side-press`,
`neon-race-tracks`, `break-glass-chamber`. See `assets/README.md`
and `tests/test_asset_sweeper_coverage.py`.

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
- No on-screen text except the hook ball-count overlay (2026-12-24,
  see below), no voiceover, stock/AI video, or external assets by
  default. Current format requires enabled beat-drop `spec.music`; absent/disabled music is legacy only and fails v7 quality gate.
- Audio is event-driven clicks, plus the spec.music song mixed under
  them when enabled; 48 kHz stereo; ≈ -14 LUFS, TP ≤ -1.5 dBTP.
- Music sync (`src/sse/music.py`, see README "Music"): pulse default
  `omega_profile*(1+pulse_strength*exp(-(t+start_offset-beat)/0.18))`;
  bpm mode base `2*pi*rotations_per_beat*bpm/60`; splits = pulse +
  cooldown release quantised up to next beat. Missing music file fails
  before seed search/bake/render. Caption credit:
  `from sse.music import append_credit` (exact credit_text after
  story+hashtags, idempotent).
- Thumbnails/covers use an enlarged hero render of the asset's **main asset**
  (for `astrolabe-reliquary`, the ceremonial sword blade), not a generic video
  frame. Record `main_asset` in `asset.json` and supply a `main_asset_image`
  hero render; `finalize` uses it for `exports/cover.jpg`.
- Honest QA: green tests/codec checks are not visual approval. Inspect the
  contact sheet, storyboard and full-res key frames.
- Never post/upload without Adarsh explicit approval for that video/batch.
- Never delete/trash files on your own (Adarsh, 2026-12-23: only he
  deletes stuff). Deletion only via his control-panel buttons or
  his explicit instruction naming exactly what to delete.
- Keep source readable/indented; update tests for any bug fix.

## Batch videos (N per batch, setup 2026-12-23, not yet run)

For a batch of N variants (N set by Adarsh per request; never assume
a number, ask if not given), read `batch_videos/README.md` only. It
branches N single-change JSONs from the last video's JSON, renders
and uploads to YouTube+Instagram @twoballloop, and agents must NOT
watch/QC the videos (technical checks only; Adarsh checks the result).
This overrides the single-video QA/finalize flow above for batch
videos only. First execute needs Adarsh's explicit go.

**Deletion rule (Adarsh, 2026-12-23): only Adarsh deletes stuff.**
Agents must never delete or trash files in `auto_videos` on their
own — no automatic post-upload cleanup, no tidying, no removing
old runs/specs/outputs. Deletion happens only by Adarsh himself
(control-panel Delete/Cleanup buttons) or on his explicit
instruction naming exactly what to delete. This supersedes the
earlier same-day automatic post-upload cleanup rule.
Cleanup is manual only (standalone `cleanup`
command, `run --cleanup`, or control-panel buttons), only when
Adarsh explicitly asks. See `batch_videos/README.md`.

Review gate (2026-12-23): Adarsh decides which videos upload. Only
`approved` variants upload; new renders default `awaiting_review`.
Primary interface is the interactive review page: he double-clicks
`start-review.command` (or `../.venv/bin/python review_server.py`
from `satisfying-simulations/`) and decides at
http://127.0.0.1:8766 — watch, approve/reject, comment + request
revision; saves go through the same registry code path. Muse
cannot start the server (no Mac shell). He can also tell any agent
in chat `approve X, reject Y, revise Z: <comment>` — record it
verbatim with `../.venv/bin/python review.py approve|reject|revise
...` (`list`, `show`, `revisions` too). `review.md`/`review.html`
are the static generated fallback. Next run processes `revise_requested` first: new spec
JSON applying his comment, render, `review.py create-revision`
(original superseded, never uploaded; ask him if comment ambiguous).
Rejected/superseded run folders are cleanup-eligible only when
Adarsh himself triggers cleanup; awaiting and
approved-pending-upload never are. `--upload-all` only if he
explicitly says upload all.

## Deeper reference (only when needed)

| Need | Read |
| --- | --- |
| Asset reuse, scaffold/register/materialize details | `assets/README.md` |
| Spec index / new-spec / template rules | `specs/README.md` |
| Full contract, Phase 0–8 details, failure recovery | `PIPELINE.md` |
| Project overview and edit map | `README.md` |
| Authoritative source page (reference only, gitignored) | `../Pipelines Instructions/Video Creation Guide/Satisfying Simulation Engine 43c090fc241181ff9276fd08c4df451c.md` |


Pre-2026-12-23 simulation artifacts (specs/runs/outputs) were trashed 2026-12-23 at Adarsh's request. One JSON is enough: `specs/seed.json` plus the recovered wide-scatter spec are kept; the other 21 spec JSONs remain in Trash, unrecovered by his choice — do not recover them. Registry holds only uploaded tombstones. Review page has a Delete button for Adarsh (confirm; MP4 + run folder, optional spec; uploaded = tombstone with links).

Control panel: agent creates JSON only (plan + registry sync); Adarsh
renders/reviews/uploads/cleans from review_server.py page
(127.0.0.1:8766). Upload click = approval. Jobs parallel
(2026-12-23): renders max 5 at a time (Settings
render_concurrency 1-8, default 5), uploads strictly one by
one, fetch/other max 2. Same video never two jobs at once
(dedupe + render->upload dependency); cancel works queued and
running (process group terminated). Shared state (manifest,
registry, music ledger, caption bank, settings) writes are
file-locked + atomic via file_locking.py; runner manifest save
merges sibling variants from disk. Parallel renders cap
ffmpeg threads (SSE_FFMPEG_THREADS=2). Bulk Render all queues
all selected; pool starts them as slots free.
Studio dashboard (`review_server.py` + `review_ui.py`, stdlib, no
external assets): Pipeline/Jobs/Caption Bank/Create JSONs/Activity/
Settings/System views, detail drawer per card, stat cards, toasts,
shortcuts (`?`). Create JSONs: count is ALWAYS the total created;
selected mutations are a pool cycled in order (none = full catalog),
optional combine toggle applies all selected to each JSON, live
preview shows the sequence (4 mutations + count 1 = 1 JSON);
settings persist to
`dashboard_settings.json`. Start with `../.venv/bin/python review_server.py
--reload` (also enabled by `start-review.command`). Python edits reload
automatically when jobs are idle; refresh the page to see updates. Guide:
`batch_videos/README.md` Studio dashboard section.

**No payoff rules (2026-12-23, SUPERSEDED 2026-12-24):** historical only. Current: first split 3-6 s, 100%-packed burst target 32-40 s, pass only <45 s.
- No arbitrary numeric bounds (Adarsh, 2026-12-23): he controls the physics. Validator/dashboard check only genuine sanity (finite, positive where required, restitution/friction 0-1.5, fill threshold (0,1]). Never reintroduce aesthetic ranges like restitution 0.55-0.92, friction 0.03-0.4, duration windows, or multiplier caps.

## Music pipeline (dashboard + runner integration, 2026-12-23)

- Music is ON by default for every new JSON (dashboard setting
  `music_enabled_default`, default true; sync `pulse`, pulse
  strength 0.35, song volume 0.4, click volume 1.0, genre filter
  in Settings → Music defaults / `dashboard_settings.json`).
  Dashboard Create JSONs, duplicate, next-variant and
  `batch_videos/runner.py plan` (`--no-music` to skip) all assign
  one random available pool track per video via
  `music_integration.assign_for_videos`, auto-fetching first if the
  pool is short (cap 100 stored, reuse allowed, least-used first; partial fetch normal: NCS
  3/day signed out, 20/day signed in). No track = JSON created with
  `spec.music.enabled=false` + `music_reason` on entry/manifest;
  never above cap, never silent.
- Spec gets `make_music_block(track, settings defaults)`; manifest
  records `music_track_id` + `music{...}`; caption files, registry
  caption and dashboard caption carry `append_credit` exact
  credit after story + hashtags. Re-roll/toggle/next-story/
  hashtags/caption edits keep the credit following the current
  track; re-roll/toggle/settings mark the render stale.
- Lifecycle: assigned at JSON creation → used only when a YouTube
  upload receipt is recorded (runner execute + dashboard upload
  job) → released on reject/delete/toggle-off/re-roll-old. Pool below cap: fetch in batches respecting source limits;
  zero-yield fetch = 6h auto cooldown
  (`music_pool/fetch_state.json`), manual Fetch always allowed.
  Used tracks are deleted ONLY by Adarsh's confirm-gated
  **Delete used songs** dashboard button
  (`POST /api/music/delete-used {"confirm": true}`); agents must
  never call it. No delete-used CLI exists on purpose.
- Dashboard: Music tab (stored/100, available/assigned/used-archive
  counts, Fetch button disabled at cap with slots in the label,
  fetch job log, track list with BPM/source/status/assigned video,
  audio preview, credit, NCS allowance note), Music pool stat
  card, per-video drawer Music card (mode/volumes/offset/re-roll/
  toggle/credit preview). Endpoints under `/api/music/*` (see
  README). Audio route serves ledger files only, traversal-guarded.
- Mac first use: `../.venv/bin/pip install -r requirements.txt`
  (librosa optional, ffmpeg fallback), restart
  `../.venv/bin/python review_server.py --reload`, refresh, Music →
  Fetch songs → Create JSONs (music checked) → Render → Upload
  YouTube. Missing music file fails render early and clearly.
- Volume envelope + mover coupling (2026-12-24): `spec.music`
  `volume_envelope` (default on), `pre_drop_volume_factor` exactly
  0.70, `post_drop_volume_factor` exactly 1.0
  (`calm_volume_factor`/`chaos_volume_factor` kept in sync as
  aliases; fractions of `song_volume`; dashboard Settings/drawer
  show %). Beat-drop gain: flat 70% until the build-up window,
  smoothstep ramp 70% -> 100% over `buildup_s` approaching the
  drop (100% exactly at the drop), flat 100% after; never below
  70% pre-drop, never above 100% post-drop. Clicks unaffected,
  fade-in 0.3 s, limiter/loudnorm preserved. No segment /
  envelope off = flat gain. Mover speed: flat pre-drop
  (`base * calm_multiplier`, default 0.65x), smoothstep ramp over
  `speed_ramp_s` at the drop, post-drop
  (`base * chaos_multiplier`, default 2.6x) at least 4x the
  actual pre-drop speed, recorded pre/post speeds + ratio in the
  spec, validator fails <4x when music/drop is present; no beat pulse on speed in beat-drop mode; after drop x1.02 every beat until burst (v6). The same section multiplier
  drives every mover kind (`sse.mechanics` registry: radial
  sword/blade and gear ball scale angular/orbit speed;
  hammer/side-press/spring-plunger/orbit-cutter integrate phase
  at `frequency_hz * multiplier`); UI/docs say "mover", spec
  `blade_*` names stay for compatibility. Legacy specs (chaos
  1.4, volume 35%) fail direct validation but render/dashboard
  save stamps the compliant effective values in memory/on save.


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
- Pitch black `#000000` flat background, no nebula, stars, glow or trails; only on-screen text is the hook ball-count overlay (v7). Balls use deterministic spectrum generation colours (30-degree hue step per generation; same generation, same colour).
- Zero gravity (Adarsh, 2026-12-23, supersedes the gravity centre-drop): exactly one ball launches from the exact centre in a seeded random direction (`initial_velocity_random`), gravity `{x: 0, y: 0}`, elastic bounces (restitution 0.98, friction 0), balls distributed across the chamber with no pile or settling. Splitter artefacts: one by default, multiple instances sometimes (v7 astrolabe two opposing ivory swords; spiked ball two opposite-phase gear balls). Solid colliders: balls bounce back and split on contact, children reflect off contact normal + small random spread, visible colour change every split. Cooldown anti-retrigger only, tuned for payoff (v7 astrolabe 0.25 s, spiked ball 1.6 s). Burst only at 100% packed capacity, never 0.65/0.85 fill threshold. Declaring `simulation.zero_gravity: true` makes the validator enforce this bundle; `spec_builder` applies it by default to new specs for these two assets.
- Slow start + payoff pass (Adarsh, 2026-12-24): centre ball is thrown in a random direction with splitter phase chosen by trajectory search so it laps the chamber a few times before first splitter contact (first split 3-6 s). Every video passes only if payoff (fill/burst) lands within 45 s; payoff tuning selects slow-start + burst 32-40 s (<=42.5 s acceptable) on the exact final spec with music as final, recording `payoff_pass`. Already-tuned specs are not re-tuned.
- Music restored (Adarsh, 2026-12-24): NCS beat-drop track required, least-used assignment, low volume/slow mover early, build-up, speed/volume jump at drop, split clicks underneath, exact credit in captions. Clicks-only was v2 only.
- Beat-drop speed/volume (Adarsh, 2026-12-24 08:46 IST): mover speed is linked to the beat drop. Before the drop the mover runs flat at whatever its current (pre-drop) speed is; after the drop it must run at at least 4x that actual pre-drop angular/orbit speed (`post_drop_speed_multiplier >= 4.0`, smoothstep ramp over `speed_ramp_s` starting at the drop, recorded `pre_drop_mover_speed_rad_per_s` / `post_drop_mover_speed_rad_per_s` / `post_drop_speed_ratio` in `spec.music`; validator fails <4x when music/drop is present). Defaults: calm 0.65x base -> chaos 2.6x base. No beat pulse/intensity scaling on mover speed in beat-drop mode, otherwise the instantaneous ratio could dip below 4x. Music volume is exactly 70% before the drop and 100% after it (fractions of `song_volume`); the build-up window may ramp 70% -> 100% approaching the drop, reaching 100% exactly at the drop, never below 70% pre-drop and never above 100% post-drop. Split clicks stay underneath. Retune base speed/cooldown/ball speed so first split stays 3-6 s and payoff burst targets 32-40 s (pass <45 s) at the faster post-drop speed; post-drop mover surface displacement per fixed substep must stay <= half a ball radius (tunnelling guard in validator + payoff tuning).
- Awaiting-review write-back: rendered MP4 spec hash must equal the final spec hash, no upload receipts, review decision `awaiting_review`. Caption is an unrelated story from the caption bank Ready list plus hashtags; do not move it to Used until an actual upload.
- Multiple artefact instances (Adarsh approved 2026-12-24): agents may reuse an existing asset with multiple artefact instances instead of creating a new asset, e.g. two opposing swords or two opposite-phase gear balls. Use two or more only sometimes, when it improves splitter contact, payoff or visual variety while keeping the asset simple; not always. One artefact remains valid and is the default when it works better.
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

## Formation Drop Disc asset + ball-formation pipeline (2026-12-24)

Third active asset `formation-drop-disc` (Adarsh reference: ball.overflow
line-up loop, similar not copied). "Ball shape" means many balls arranged
as a shape and dropped, not individual ball geometry. General system
`src/sse/formation.py`: shapes disc/circle/ring/heart/star/triangle/
square/diamond/line/spiral/polygon/mask/text, fill or outline,
spacing/size/rotation, radial colours. Hook: "Wait for them to line up
again" + ball count. Dashboard Create JSONs has formation
shape/text/reform-time controls.

Reference-close default is `shape: "disc"` flat-cylinder wave (v2,
Adarsh correction 2026-12-24: v1 ring/bowl was not close): flat-top
cylinder platform in slight perspective (dark elliptical top face
rx485/ry233, thin silver side wall 26px, NOT a bowl/dome/chamber),
~1,600 small balls (radius 7) in a flat phyllotaxis spiral sheet
hovering 250px over the top, radial gradient yellow centre -> violet
edge. Sheet drops; each ball bounces vertically in its column on the
flat top, centre bounce higher than edge (continuous radial launch
760 -> 580 px/s, measured centre ~234px vs edge ~144px), dome/wave
patterns, sampled landing notes, springs reform the sheet = payoff/
loop <45s. Analytic column motion on float arrays (1600 pymunk bodies
too slow); no ball-ball pile. JSON
`formation-20261224-cylinder-drop-v2`: hold 0.7s, first landing
~1.35s, reform 36.35s, re-formed 37.35s.

Formation v3 audio/overlay (Adarsh, 2026-12-24): visuals approved, but
formation line-up videos use NO song (`spec.music.enabled=false`, no
track/credit, `simulation.audio.music=false`). Every floor collision
makes the rhythm: `formation_landing` events aggregated per 100ms +
radial band (max 3 bands/bucket) into soft pentatonic landing notes,
pitch by band (centre higher), gain by impact velocity + landing count,
pan by x, soft decay, voice cap 10, limiter/loudnorm. Overlay value is
NOT ball count: "Wait for them to line up again" + line-up percentage
(`overlay.count_mode: lineup_percent`), monotonic 0% -> 100% from baked
formation error to target slots (smoothed, normalised worst-dropped to
lined threshold) combined with cumulative landing completion capped at
92% until error closes; 100% only when re-formed. Video stops shortly
after line-up (brief ~0.7s hold + loop fade). JSON
`formation-20261224-cylinder-drop-v3`. Dashboard Create/duplicate/
next-variant for this asset must not assign a song.

Formation v4 (Adarsh, 2026-12-24, supersedes v3 overlay/drop):
drop the 1,600-ball sheet from more height (500px, was 250px;
sheet top y~320, clear below question), first landing ~1.63s,
harder impact, centre bounce still higher than edge. Remove
percentage/count entirely: only on-screen text is the question
"Will they line up again?" (`overlay.count_mode: question_only`,
validator requires formation + exact hook + music off +
landing notes). No song; landing-note rhythm; stop shortly
after line-up. Dashboard Create/duplicate/next-variant stamps
question_only + 500px and must not assign a song. JSON
`formation-20261224-cylinder-drop-v4`: re-formed 37.35s.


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

Generic meme-image pipeline (2026-12-24): Meme Images tab is a watched
folder, not a fixed list. Any image dropped into `meme_images/cats`,
`dogs`, `other` or any subfolder (jpg/png/webp/gif/bmp/tiff/avif) is
discovered dynamically on reload with auto name/metadata; `index.json`
is optional metadata overlay only. Dashboard Add image uploads into the
folder. Every card has **Create video** (plus Select + Create selected
videos for bulk): clones the best formation-drop-disc spec, auto
background removal (alpha / near-solid border removed, scene memes keep
full rectangle), auto grid/spacing for ~1,600 balls, 500px drop, landing
notes no song, question-only overlay, story caption + hashtags,
registry/manifest entry, render queued through website jobs. Endpoint
`POST /api/meme-images/create-video {id|ids, render}`. Never hardcode
the current 100 images; later additions must work the same way. Bulk
create needs one unassigned Ready caption story per video.
