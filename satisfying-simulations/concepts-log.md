# Concepts Log — Satisfying Simulation Engine

Source of truth for every concept built in this folder. All entries are
unposted proof builds awaiting human approval (2026-12-20). Posting metrics are
added only after approved posting, judged 48 hours later by average watch time
vs duration, shares, rewatches and follows per 1,000 views.

All exports verified with `verify_export.py`: 1080x1920, 30 fps, H.264 High
yuv420p square pixels BT.709, AAC-LC stereo 48 kHz ~192 kbps, faststart, full
decode, loudness inside -16..-12 LUFS, true peak <= -0.9 dBTP. Render reports
with SHA-256, seed, event log and environment provenance are in
`outputs/<stem>.render.json`.

| Date | Sub | Concept | 3+ surface changes & own rules | Script | Seed | Duration | Cover choice | Output | Status |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-20 | A | Gyro Gem Tank — cyan pearls multiply inside a brass sweeper hoop until 68% coverage bursts it. | Brass gear-ticked hoop on deep teal; twin-arm gyro lap 6.5s; pearl palette; exponential spawn r0=3 k=0.13 from 6 orbs; 68% payoff, r=16, cap 900. | `render_video.py` (`modes.py` ModeA) | 731 | 30 s | 74% (burst + `FULL!`) | `outputs/2026-12-20-a-gyro-gem-tank.mp4` | Built, verified (-14.74 LUFS, TP -1.30); not posted |
| 2026-12-20 | B | Third Bounce Ring Tower — one ember ball bounces twice, third impact becomes a 24-ring breathing tower. | Floating chamfered plinth; ember ball + 24 dotted rings; hold 1.0s, h=560, g=1900, e=0.70 (third impact 3.6s); 0.9 Hz breathing, pentatonic notes; top capped below counter dots. | `render_video.py` (ModeB) | 193 | 22 s | 50% (breathing tower) | `outputs/2026-12-20-b-third-bounce-tower.mp4` | Built, verified (-14.89 LUFS, TP -1.48); not posted |
| 2026-12-20 | C | Copper Hopper Escape — zero-g billiard orbs escape a 36° bottom gate and +3 spawn per escape until 18 escape. | Copper-rimmed zero-g billiard arena on navy; glass orbs with highlights; 36° bottom gate with gold posts; x3 spawn per escape; target 18; speed 420–620, start 10. | `render_video.py` (ModeC) | 2041 | 14 s | 75% (burst + `18 ESCAPED`) | `outputs/2026-12-20-c-hopper-escape.mp4` | Built, verified (-14.18 LUFS, TP -1.45); not posted |
| 2026-12-20 | D | Eight Orbs One Survivor — 8 numbered neon orbs with HP bars duel in a shrinking ring until one survives. | Numbered neon orbs with health bars; shrinking wall with late edge damage; six-colour warm palette on plum; speed-scaled collision damage; winner badge reveal; shrink floor 0.42, 8 entrants. | `render_video.py` (ModeD) | 88 | 15 s | 76% (winner + particles) | `outputs/2026-12-20-d-orbs-elimination.mp4` | Built, verified (-15.71 LUFS, TP -1.42); not posted |
| 2026-12-20 | E | Lane Launch Race — four hopping lane orbs with different launch powers produce a photo finish (pick #3). | Four rounded vertical glass lanes; numbered hopping orbs; launch power 0.96/1.00/1.04/0.98 with recovery-cost rule; striped finish line + place badges; single variable launch power. | `render_video.py` (ModeE) | 404 | 15 s | 85% (finish + confetti) | `outputs/2026-12-20-e-lane-launch-race.mp4` | Built, verified (-14.32 LUFS, TP -2.46); not posted |
| 2026-12-20 | F | Evolve Or Spikes — one bouncing orb grows halo layers and size on safe bounces while spike strips guard the floor (evolve to 8). | Halo-ring evolution layers; red spike strips placed with clearance from deterministic landings; numbered stage badge; pentatonic bounce melody; g=1400, e=0.88, h=520, 8 stages. | `render_video.py` (ModeF) | 512 | 12 s | 76% (stage 8 + halo) | `outputs/2026-12-20-f-evolve-or-spikes.mp4` | Built, verified (-15.76 LUFS, TP -1.46); not posted |
| 2026-12-20 | G | Domino Relay — one push topples 8 dominoes, rolls a ball into a bell, and pops 8 blocks across 3 flat stages. | Flat side-view relay: 8 dominoes (0.38s stagger, 0.45s fall), 2.55s ramp roll, bell, 8-block shelf cascade; earthy green/red palette; rising clicks; stage dots from 0.7s. | `render_video.py` (ModeG) | 77 | 12 s | 62% (bell hit + block cascade) | `outputs/2026-12-20-g-domino-relay.mp4` | Built, verified (-15.17 LUFS, TP -1.47); not posted |
| 2026-12-21 | G | Citrus Bell Cascade — ten dominoes tip a ball into a bell and launch nine blocks across a three-stage relay. | Lime/coral palette on midnight blue; 10 dominoes + 9 blocks; brass bell and short ramp; 0.31s stagger. | `render_video.py` (ModeG) | 912 | 14 s | 25% (active domino relay) | `outputs/2026-12-21-citrus-bell-cascade.mp4` | Built, verified (-14.50 LUFS, TP -1.49); not posted |
| 2026-12-21 | B | Fourth Bounce Halo Stack — a mint ball rebounds four times, then becomes 28 breathing halo rings. | Mint ball + slate plinth; four impact markers; 28 amber-cyan halos; g=1650, e=0.62, 470px drop. | `render_video.py` (ModeB) | 642 | 20 s | 25% (halo payoff) | `outputs/2026-12-21-fourth-bounce-halo-stack.mp4` | Built, verified (-15.11 LUFS, TP -1.49); not posted |
| 2026-12-20 | H | Narrow vs Wide Gap — split-screen arenas run the same escape ×3 rule with only gate width different; Wide wins. | Split-screen narrow (14°) vs wide (18°) bottom-gate arenas; pink/cyan dual palettes with cream rim; 8 start orbs per side; target 14 escapes with x3 spawn; labels + VS badge. | `render_video.py` (ModeH) | 303 | 12 s | 63% (winner burst + `WIDE WINS`) | `outputs/2026-12-20-h-narrow-vs-wide.mp4` | Built, verified (-13.92 LUFS, TP -1.49); not posted |

## Notes

- Preview builds (720x1280) for every entry were also rendered and inspected
  before finals; files are `outputs/<stem>-preview.mp4` with matching contact
  sheets and covers.
- Proofs were rendered from the specs under `concepts/` on 2026-12-20 with
  Pillow 13.0.0, numpy 2.5.5, Python 3.14.6 and repo-local FFmpeg 7.0.
- Human approval is required before posting any entry. 48-hour metrics columns
  (average watch time vs duration, shares, follows per 1,000 views, rewatches)
  will be appended here after approved posting.

## v2 Pymunk builds (Satisfying Simulation Engine)

### 2026-12-22 — astrolabe-reliquary-001 — Completed (unposted, approval pending)

- **Concept / format:** *The Astrolabe Reliquary — Ember Splitter*, format A
  (Sword Splitter), spec_version 2. Nocturnal brass-and-glass astronomical
  shrine: a riveted 160-segment bronze armillary chamber with a beveled
  ivory-and-brass ceremonial sword splitting one ivory ember-glass bead into
  two next-generation beads per accepted contact, cycling five alchemical glass
  tints (ivory → gold → teal → coral → amethyst). At measured 0.75 fill the
  chamber walls/blade vanish by queued transition and 706 beads burst outward
  with 160 deterministic bronze shards and a coral shock ring; 2.0 s hold then
  0.4 s presentation-only fade to frame 0.
- **Changed surface elements:** custom near-black `#07090D` astrolabe backdrop
  with engraved dial rings and teal halo; 160-segment bronze chamber with
  8 bracket plates, 32 rivets and teal enamel lip; ivory/brass fuller sword with
  jeweled guard and hub; five 4×-supersampled lit glass bead generations;
  burst-only bronze/enamel shards and shock ring; no text, no external assets.
- **Rule parameters:** blade 40→460 px, sensor-only, starts upward (-90°),
  1.45 rad/s; split on contact begin with 1.2 s per-ball cooldown, children
  up 600–850 px/s, side 150–350 px/s; fill threshold 0.75; burst source 150 px
  below centre, post-burst hold 2.0 s; gravity `(0, 1750)` px/s², timestep
  1/240 s (8 substeps/frame), seed range 1–40.
- **Engine / dependencies / seed:** Python 3.14.6, Pymunk 7.4.0, NumPy 2.5.5,
  Pillow 13.0.0, FFmpeg/FFprobe 7.0; selected seed **25** (40/40 valid; best
  weighted score 81.55; first split 2.225 s, payoff 40.704 s, peak 706 beads,
  0 safety interventions).
- **Durations / hashes:** 1,283 baked frames + 12 fade = 1,295 frames,
  43.167 s final MP4; event-log SHA-256
  `5986bcff6b8d6a8964148ea48d4d3dd3fce4792d65ba2bb273b974e283193903`;
  baked-state hash
  `8371de1f6741fa52b7c481ee7366dc60728df6d4bf9eabe5ee925a3e4e97f629`;
  final media SHA-256
  `29b672903a9d920ef2a885282da5304af23d76ebecd303fa0c4c809cc479c15c`.
- **Output paths:** `satisfying-simulations/runs/2026-12-22_astrolabe-reliquary-001/exports/astrolabe-reliquary-001.mp4`;
  cover `runs/2026-12-22_astrolabe-reliquary-001/exports/cover.jpg` (real frame
  at 40.667 s, 74.43% fill pre-burst); spec `specs/approved/astrolabe-reliquary-001.json`;
  run `spec.json`, `manifest.json`, `seed-search.jsonl`, `selected-seed.json`,
  `events.jsonl`, `baked/`, `audio/`, `contact-sheets/contact-sheet.jpg`,
  `qa/qa_report.json`, `qa/verify_report.json`, `qa/review_checklist.md`,
  `qa/completion_note.md`.
- **QA / verification:** **94.5/100 PASS**; no critical defect, no automatic
  rejection, no category below 60%. H.264 High 1080×1920 30 FPS CFR yuv420p
  progressive BT.709 faststart, full decode; AAC-LC stereo 48 kHz 191,832 bps,
  -13.41 LUFS, -1.96 dBTP. Preview inspected before final; 9-frame contact
  sheet, 20-frame timeline storyboard, 8 full-resolution key frames, waveform
  and spectrogram checked. **Limitations:** no literal real-time audio
  audition in headless session; 106 late split cues skipped at the 8-voice cap
  (all mapped in `audio_event_map.json`); shards/shock ring are deterministic
  burst-event visual-only choreography. **Delivered locally, unposted; human
  approval before posting pending.**

### 2026-12-22 — astrolabe-reliquary-002 — Completed double-tempo remake (unposted, approval pending)

- **Title / format:** *The Astrolabe Reliquary — Double Tempo Ember Splitter*;
  format A (Sword Splitter), spec_version 2, 1080×1920, 30 FPS CFR, 22.833 s.
- **Remake request:** same assets as `astrolabe-reliquary-001`; sword speed 2x
  and split-child bounce reaction 2x. Authorised via strict `user_overrides`:
  blade 1.45→2.9 rad/s; child up impulse 600–850→1200–1700 px/s, side
  150–350→300–700 px/s; pre-burst speed cap 1700→2400 px/s; timing windows
  scaled (first split 0.75–1.75 s, payoff 17.5–22.5 s, duration 16.5–27.5 s).
  `theme.py` is byte-identical to 001; no new visual assets.
- **Theme / assets:** five-tint ember-glass beads (ivory→gold→teal→coral→
  amethyst), 160-segment riveted bronze armillary chamber, beveled ivory/brass
  sword sensor-only at 2.9 rad/s, burst-only 160 bronze shards + coral shock
  ring, near-black astrolabe backdrop; no text, no external assets.
- **Rule parameters:** blade 40→460 px, sensor-only, -90° start, 2.9 rad/s;
  split on contact begin with 1.2 s per-ball cooldown, children up
  1200–1700 px/s, side 300–700 px/s; fill threshold 0.75; post-burst hold
  2.0 s; gravity `(0, 1750)` px/s², timestep 1/240 s; seed range 1–40.
- **Engine / dependencies / seed:** Python 3.14.6, Pymunk 7.4.0, NumPy 2.5.5,
  Pillow 13.0.0, FFmpeg/FFprobe 7.0; selected seed **14** (40/40 valid; best
  weighted score 83.574 vs runner-up seed 4 at 83.237; first split 1.079 s,
  payoff 20.392 s, peak 707 beads, 0 safety interventions).
- **Durations / hashes:** 673 baked frames + 12 fade = 685 frames, 22.833 s
  final MP4; event-log SHA-256
  `98e7dac5e378fdbc2ec068b2b766b07ac4e0b5542d72faf79b84e6526537397`;
  baked-state hash
  `d215ddaa4874b728971020dc8a86f59d32bfcf5e8997d505b98e052cdc76b16d`;
  final media SHA-256
  `6dd69cc26292001fa08f6d2c540741cd8d3d1a580afd1e26e379aaffaab0e487`.
- **Output paths:** `satisfying-simulations/runs/2026-12-22_astrolabe-reliquary-002/exports/astrolabe-reliquary-002.mp4`;
  cover `runs/2026-12-22_astrolabe-reliquary-002/exports/cover.jpg` (real frame
  at 20.367 s, 697 beads / 74.11% fill pre-burst); spec
  `specs/approved/astrolabe-reliquary-002.json`; run `spec.json`,
  `manifest.json`, `seed-search.jsonl`, `selected-seed.json`, `events.jsonl`,
  `baked/`, `audio/`, `contact-sheets/contact-sheet.jpg`,
  `qa/qa_report.json`, `qa/verify_report.json`, `qa/review_checklist.md`,
  `qa/completion_note.md`.
- **QA / verification:** **94.0/100 PASS**; no critical defect, no automatic
  rejection, no category below 60%. H.264 High 1080×1920 30 FPS CFR yuv420p
  progressive BT.709 faststart, full decode; AAC-LC stereo 48 kHz 191,404 bps,
  -14.35 LUFS, -1.99 dBTP. Preview inspected before final; 9-frame contact
  sheet, 20-frame timeline storyboard, 11 full-resolution key frames, waveform
  and spectrogram checked. **Limitations:** no literal real-time audio
  audition in headless session; 227 of 706 split cues skipped at the 8-voice
  cap (all mapped in `audio_event_map.json`); shards/shock ring are
  deterministic burst-event visual-only choreography. **Delivered locally,
  unposted; human approval before posting pending.**
