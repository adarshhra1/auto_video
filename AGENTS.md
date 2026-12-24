# Auto Videos — Instagram Reels Agent Instructions

This repository is a self-contained, repo-local Instagram Reels production workspace powered by four tools:

1. **Edge TTS** (`edge-tts` in `.venv`) — Voiceovers
2. **Whisper** (`faster-whisper` in `.venv`) — Word-level timestamps & captions
3. **HyperFrames** (`hyperframes` in `node_modules`) — HTML/CSS/GSAP motion graphics & live preview
4. **FFmpeg** (`static-ffmpeg` binary in `.venv/bin`) — Cuts, concatenation, audio ducking/loudnorm, and Reels MP4 verification

Everything is installed locally inside this repository (`.venv/`, `.tools/`, `node_modules/`). Do **not** rely on global `node`, `npm`, `ffmpeg`, or system `python3`.

## Agent read policy (start here)

This repo contains three separate pipelines. **Read only what your task needs** — do not load the whole repo.

- Reels/YouTube work: this file + `.agents/rules/` + `scripts/` relevant to the task + the target `compositions/<slug>/` only.
- Satisfying simulations: `satisfying-simulations/README.md` first (entry point / workflow), then `satisfying-simulations/AGENTS.md` + `PIPELINE.md`; code in `src/sse/` only as needed (`legacy_v0/` is archived reference only).
- Twitch clipping: `video-studio/clipping/README.md` + `src/clipper/` only as needed; `scripts/clipper doctor` verifies setup.
- YouTube uploads: the "YouTube uploads — @twoballloop (live)" section below + `youtube-uploader/README.md` only.
- Batch videos (N simulation videos per batch to YouTube+Instagram, N set by Adarsh per request): `satisfying-simulations/batch_videos/README.md` only. Setup 2026-12-23, NOT yet run; first execute needs Adarsh's explicit go. Agents never watch/QC these videos.
- Video registry (which simulation specs exist / are rendered / uploaded to YouTube+Instagram / pending / cleaned): `satisfying-simulations/registry.md` to read, `registry.json` + `registry.py` (`sync|status|mark-uploaded|mark-cleaned`) to update. Cross-batch source of truth; check before uploading anything old, update after every upload/cleanup.
- Video review gate: Adarsh decides which simulation videos upload (only `approved` upload; new renders `awaiting_review`). Primary interface: interactive page — he double-clicks `satisfying-simulations/start-review.command` (or runs `review_server.py` there) and decides at http://127.0.0.1:8766; Muse cannot start it (no Mac shell). If he says approve/reject/revise in chat, record verbatim via `satisfying-simulations/review.py`; static fallback `review.md`/`review.html`. Next run processes `revise_requested` comments into new spec JSONs first. See `batch_videos/README.md` Review gate.
- Ignored/generated (never read by default): `.venv/`, `.tools/`, `node_modules/`, `work/`, `output/`, `satisfying-simulations/outputs/`, `satisfying-simulations/runs/`, `video-studio/clipping/data|logs|reports/`, `Pipelines Instructions/Video Creation Guide/`, `Pipelines Instructions/.archive/`.
- Full source runbooks/reference docs are reference-only; read them only when implementing or changing pipeline contracts. Prefer targeted `grep`/`glob` and relevant snapshots over dumping large files.
- Start with `Pipelines Instructions/PIPELINE_PROGRESS.md` for current status/commands/blockers; check `.gitignore` before assuming a generated path is versioned.

## Exact Tooling Commands

## Readable source rule

All HTML, CSS, and JavaScript composition source must be written and kept in a
human-readable, properly indented structure. Never generate an entire
composition or scene as one minified line. Use one element, declaration, and
significant timeline statement per line; keep styles, markup, and scripts in
clearly separated blocks. Run the repository-local formatter after mechanical
HTML changes, then rerun HyperFrames checks and snapshots. Readability is part
of the production pipeline because these files are edited by humans and agents.

Always invoke tools using the repo-local paths/wrappers:

- **Python venv:** `.venv/bin/python`
- **HyperFrames CLI wrapper:** `scripts/hf <command>` (automatically exports `PATH`, `HYPERFRAMES_FFMPEG_PATH`, and `HYPERFRAMES_FFPROBE_PATH`)
- **Edge TTS:** `.venv/bin/python scripts/tts.py --text "..." --out work/<slug>/voiceover.mp3 --words-json work/<slug>/edge_words.json`
- **Script forge (mandatory first step):** `.venv/bin/python scripts/script_forge.py --slug <slug> --topic "..." --genre education --platform instagram --duration 25` (then `--approve` only after user confirmation)
- **Whisper transcription:** `.venv/bin/python scripts/transcribe.py --input work/<slug>/voiceover.mp3 --out-json work/<slug>/transcript.json --out-srt work/<slug>/captions.srt --out-ass work/<slug>/captions.ass`
- **Reference Reel analyzer:** `.venv/bin/python scripts/analyze_reel.py`
- **FFmpeg cuts / concat / mix / check:**
  - `.venv/bin/python scripts/ffmpeg_utils.py cut ...`
  - `.venv/bin/python scripts/ffmpeg_utils.py concat ...`
  - `.venv/bin/python scripts/ffmpeg_utils.py mix ...`
  - `.venv/bin/python scripts/ffmpeg_utils.py check-reel --input output/<slug>.mp4`
- **Instagram direct publisher:** `.venv/bin/python instagram-publisher/publish.py <validate|publish|resume|status|list|doctor|auth-url|auth-exchange> ...` — read `instagram-publisher/README.md`; always `validate` and `publish --dry-run` first. Publishing is explicit/manual and only after human approval; never auto-post. State is stored in `instagram-publisher/state/uploads.sqlite3`; `resume` continues the existing container/upload. Never print or commit tokens (`META_PAGE_ACCESS_TOKEN`, `META_APP_SECRET`, `META_UPLOAD_ACCESS_TOKEN`); `is_ai_generated=false` is fixed for Adarsh's code-made videos.
- **Pipeline animation audit:** `.venv/bin/python scripts/pipeline_audit.py compositions/<slug>`
- **Rendered frame gate:** `.venv/bin/python scripts/frame_gate.py work/<slug>/snapshots`

## Folder Layout

- `reference_reels/` — User drops ~3 reference Reels (`.mp4`/`.mov`) here for style extraction.
- `style/` — Extracted `style_sheet.md` (synced with `.agents/rules/reel_style.md`).
- `inputs/` — User drops voiceovers, topic briefs/scripts, or optional `inputs/assets/` (B-roll, logos, music).
- `compositions/` — HyperFrames `1080x1920` projects (`compositions/_template_reel/` is the starter).
- `work/` — Intermediate audio, transcripts, contact sheets, and raw renders (gitignored).
- `output/` — Final Instagram-ready `1080x1920` H.264/AAC MP4 files (gitignored).
- `instagram-publisher/` — Manual local-file Instagram Reels publisher (`META_*` env, SQLite upload ledger, resumable upload, tests). Read `instagram-publisher/README.md` before publishing; never auto-post.
- `scripts/` — CLI utilities for Edge TTS, Whisper, FFmpeg, and Reference Analysis.
- `.agents/` — Workspace rules and skills (`hyperframes`, `hyperframes-cli`, `media-use`, `analyze-reference-reels`, `create-instagram-reel`).

## Core Workflows

### Workflow 0 — Style-led finance production
When creating a finance video, use the installed local skills in this order:

1. `style-sampling` — inspect the finance reference images and write a beat-level style plan.
2. `media-use` / `video-illustrator` — prefer real or licensed photos, scans, screenshots, and source documents; use an original rough reconstruction only when no real asset exists.
3. `p5-paint-animation` — use for handwriting, paint-on annotations, rough arrows, and imperfect chart strokes.
4. `vox-explainer` — use its collage and seam principles for layered source material and continuous transitions, without copying Vox branding.
5. `video-polish-qa` — inspect timestamps, scene seams, centering, motion overlap, and the final decoded MP4.

The approved finance benchmark is the rough case-file treatment in the latest
`barings-case` render. Future finance compositions must inherit the locked
recipe in `style_references/finance/style_bible.md`: full-frame paper/monitor
plates, tangible borders and texture, one evidence object per beat, rough
hand-drawn marks, real/source-led imagery when available, populated frame 0,
and no dashboard/PPT/card-grid look.

Use `reverse-any-video` when the user supplies a reference video and asks to learn or remake its editing grammar. Do not use a named creator's face, voice, footage, logo, or show identity. The installed skills live in `.agents/skills/` and are project-local.

### Workflow A — Extract Style from Reference Reels (Step 3)
When the user adds videos to `reference_reels/` or asks to learn a style from reference reels:
- Load `.agents/skills/analyze-reference-reels/SKILL.md` and follow it step by step.
- Output `style/style_sheet.md` and update `.agents/rules/reel_style.md` so all future Reels follow it automatically.

### Workflow B — Create an Instagram Reel (Step 4)
When the user gives a topic, script, or voiceover file in `inputs/` and asks to create a Reel:
- **Script first, always.** Follow `.agents/rules/script_first.md`. Run `scripts/script_forge.py` (writer → critic → revision rounds → independent judge). If the script scores below threshold it is not ready; fix and rerun. Once it passes, show `work/<slug>/script.txt` and `work/<slug>/script_review.md` to the user and ask for explicit confirmation. Only after the user approves, run `scripts/script_forge.py --slug <slug> --approve`. `build_reel.py` refuses to build without a matching `work/<slug>/script_approval.json`.
- Never voice, compose, or render an unapproved script. If the user supplies a script/voiceover, run it through `--from-file` so it is still critiqued, scored, and approved first.
- Load `.agents/skills/create-instagram-reel/SKILL.md` AND `.agents/skills/hyperframes/SKILL.md`.
- Always follow the active rules in `.agents/rules/reel_style.md`.
- Always validate with `scripts/hf check compositions/<slug> --safe-zone reels --json` and inspect key frames with `scripts/hf snapshot` before previewing or rendering.
- The build must pass `scripts/pipeline_audit.py` before HyperFrames rendering. This catches repeated global animation selectors and scene-local timing errors that can make a later animation appear already completed or stack on a previous one.
- Before delivering any final video, the agent must inspect the generated contact sheet and representative key frames from the actual composition/export. A passing render or codec check is not visual approval. Reject and fix any blank frame, duplicated state, unreadable overlap, stale animation, or scene that looks materially worse than the approved reference treatment.
- The build must pass `scripts/frame_gate.py` after snapshots are generated. Then the agent must visually inspect the contact sheet and at least one full-resolution frame from every scene boundary before delivery.
- **Thumbnails/covers:** Build both from an enlarged, high-resolution hero image of the video's **main asset** (for the Astrolabe Reliquary / sword-splitter videos, the ceremonial sword blade), not a generic video frame grab. The main asset must dominate the frame, and any title overlay must stay short and clear of the subject. Record `main_asset` (name + source asset/image path) in `work/<slug>/project.json` or the run manifest.
- After every thumbnail/cover generation, run `.venv/bin/python scripts/thumbnail_qa.py` and visually inspect both generated images at full resolution. Check title wrapping, safe margins, contrast, crop, subject legibility, and whether the enlarged main asset reads as a useful hook rather than a random or cluttered moment.
- Thumbnail QA is a repair loop, not a one-shot gate: if either image fails automated or visual inspection, choose a better main-asset hero treatment/title, regenerate it, inspect it again, and rerun `thumbnail_qa.py`. Never copy a failed thumbnail or cover to iCloud. Do not deliver or mark the video ready until both variants pass.

### Workflow C — Publish an approved Instagram Reel
Only after the user explicitly approves a rendered Reel:
1. Read `instagram-publisher/README.md`.
2. Validate and dry-run:
   ```bash
   .venv/bin/python instagram-publisher/publish.py validate --profile twoballloop --video output/<slug>.mp4 --metadata work/<slug>/metadata.json --cover work/<slug>/thumbnails/instagram_cover.jpg
   .venv/bin/python instagram-publisher/publish.py publish --profile twoballloop --video output/<slug>.mp4 --metadata work/<slug>/metadata.json --cover work/<slug>/thumbnails/instagram_cover.jpg --dry-run
   ```
3. Publish only when explicitly requested, without `--dry-run`. If interrupted or pending, use `resume --profile twoballloop --video output/<slug>.mp4`. Use `status`/`list` with `--profile twoballloop` for receipts. Never auto-post, watch folders, schedule, or generate captions in the publisher.

## Non-Negotiable Reels Specs

- **Canvas:** `1080x1920` (9:16), `30` fps (`data-width="1080" data-height="1920" data-fps="30"`).
- **Safe Zone:** Keep all primary text, cards, and visual evidence inside `x: 120..888` and `y: 288..1248`. Captions belong in the dedicated lower lane `x: 120..888`, `y: 1460..1600`; never place captions below `y = 1600`.
- **Frame 0:** Never start on a black or blank frame; Frame 0 is the hook. Thumbnails and covers are built from an enlarged hero image of the video's main asset, not a generic frame grab.
- **Audio:** Normalize final mix to `-14 LUFS` (`TP -1.5 dBTP`). Duck background music under voiceover.
- **Encoding:** H.264 (`yuv420p`), AAC audio (`48 kHz`), `+faststart`. Verify with `scripts/ffmpeg_utils.py check-reel`.

## Additional pipelines (2026-12-20)

Two local pipelines share the repo-local `.venv/` (reference source runbooks are
gitignored under `Pipelines Instructions/Video Creation Guide/`):

- **Satisfying Simulation Engine — `satisfying-simulations/`** (v2 setup)
  Read `satisfying-simulations/README.md` first (quickstart, edit map, build
  flow), then `satisfying-simulations/AGENTS.md` and `PIPELINE.md`. Check env with
  `../.venv/bin/python check_env.py`, validate specs with
  `validate_concept.py`, and build only on explicit video request via
  `pipeline.py` (Pymunk 7 default format A: seed search → bake → theme render →
  event audio → verified export → QA/contact sheet → log in `concepts-log.md`).
  Never post without explicit human approval. `runs/` and `outputs/` are
  generated/ignored; `legacy_v0/` is archived and not for new builds.
- **Offline Clipping Pipeline — `video-studio/clipping/`**
  Read `video-studio/clipping/README.md`. Run via
  `video-studio/clipping/scripts/clipper <doctor|discover|run|status|retry|review|report>`
  (refuses non-`.venv` interpreters). Manual runs only, no LLM/hosted AI/
  publishing; review UI binds `127.0.0.1`; rights fail closed. `data/`, `logs/`,
  `reports/`, and `secrets.env` are generated/local and ignored.
- Status, commands, evidence pointers, and blockers: `Pipelines Instructions/PIPELINE_PROGRESS.md`.

## YouTube uploads — @twoballloop (live, verified 2026-12-23)

Satisfying-simulation videos go to YouTube as Shorts on the same files/captions
as Instagram @twoballloop. Full runbook: `youtube-uploader/README.md`;
Notion: **YouTube Programmatic Upload Guide** (Video Creation Guide).

- **Channel:** `twoballloop` — https://www.youtube.com/@twoballloop, channel ID
  `UCHgu_kGXsVCwt0e86RaXSeg` (renamed from `dummbrock`, 0 subs/no videos at
  rename). Profile picture, joke bio, Instagram link set; country India;
  audience **not made for kids**; YouTube Studio upload defaults visibility
  **Public**.
- **Uploader:** `youtube-uploader/` CLI (mirrors `instagram-publisher/`,
  YouTube Data API v3 resumable `videos.insert`, named profiles, SQLite
  ledger). From repo root:

  ```bash
  .venv/bin/python youtube-uploader/publish.py publish VIDEO.mp4 --profile twoballloop --title "..." --description-file caption.txt
  .venv/bin/python youtube-uploader/publish.py validate VIDEO.mp4 --profile twoballloop --title "..."
  .venv/bin/python youtube-uploader/publish.py doctor --online --profile twoballloop
  .venv/bin/python youtube-uploader/publish.py status VIDEO.mp4 --profile twoballloop --online
  .venv/bin/python youtube-uploader/publish.py list --profile twoballloop
  .venv/bin/python youtube-uploader/publish.py resume VIDEO.mp4 --profile twoballloop
  ```

- **Privacy rule (user, 2026-12-23):** uploads default **PUBLIC**; no videos
  uploaded as private. Only pass `--privacy private|unlisted` if Adarsh
  explicitly asks for that video.
- **Credentials:** `youtube-uploader/profiles/twoballloop/client_secrets.json`
  + `token.json` (gitignored). Never read, print, paste, or commit secrets.
  A duplicate `client_secret_*.json` in `~/Downloads` should be deleted.
  Google Cloud project `auto-videos-publisher`, YouTube Data API v3 enabled,
  OAuth consent External/**Testing**, test user `adrsrj@gmail.com`.
  Testing-mode refresh tokens expire after **7 days**; when auth fails re-run
  `.venv/bin/python youtube-uploader/publish.py auth --profile twoballloop`
  and choose the **twoballloop** channel in the consent screen.
- **Duplicate prevention:** ledger `youtube-uploader/state/twoballloop.sqlite3`
  keyed by video SHA-256; the same file bytes will not re-upload (returns the
  existing receipt). Interrupted/ambiguous uploads go through `resume`,
  never a blind fresh `publish`.
- **Caption rule:** engaging short random story unrelated to the video (search
  for one), story written directly with no "fun fact" label, hashtags after:
  `#Shorts #satisfying #oddlysatisfying #physics #simulation #loop #asmr #history`.
  Caption bank (Muse VM): `~/workspace/proactivity/twoballloop-caption-bank-2026-12-22.md`
  — Pig War and Great Emu War used; Strasbourg dancing plague is next. Mark
  stories used there; never reuse.
- **Verified live:** test Short `XwM9pkQGveI` uploaded via this script
  2026-12-23 (private first), then made public with the Great Emu War story
  caption: https://youtube.com/shorts/XwM9pkQGveI
- **Agent limits:** Muse has **no shell on the Mac**, so Adarsh runs the
  publish command himself unless a future agent has Mac shell access.
  Agents prepare the video path, title, caption file, and exact command,
  then verify the result in YouTube Studio via Mac Chrome. **Never upload
  without Adarsh's explicit go-ahead for that specific video.**

## Auto-upload approved videos to YouTube (2026-12-24)

Approved, rendered, YouTube-pending videos (no existing YouTube
receipt) can be uploaded without dashboard Upload clicks:

```bash
cd satisfying-simulations
../.venv/bin/python auto_upload_youtube.py --dry-run   # preview only
../.venv/bin/python auto_upload_youtube.py             # upload all selected
../.venv/bin/python auto_upload_youtube.py --limit N   # optional cap
../.venv/bin/python auto_upload_youtube.py --only NAME # optional one video
```

Uses the decided title + batch caption file, PUBLIC by default, and
marks a video uploaded ONLY after exit 0 plus a verified JSON receipt
(`ok=true`, accepted state, non-empty `video_id`). On success it
records the receipt in both the batch manifest and `registry.json`
(plus generated pages) so the website shows Uploaded next open.
`uploadLimitExceeded`/quota, auth and network failures stop the run
without marking the affected video uploaded (still pending for the
next run); ambiguous sessions use uploader `resume`, never blind
duplicate publish. Rejected/awaiting/stale/already-uploaded/cleaned
entries are skipped and nothing is deleted. Exit codes: 0 all selected
verified, 1 per-video failure, 2 stopped early (quota/auth/network).

## Batch simulation videos (active; count set by Adarsh)

N satisfying-simulation videos per batch to YouTube + Instagram
@twoballloop, where **N is set by Adarsh per request — never assume a
number; ask if he did not give one**. Variants branch as N
single-change JSONs from the last video's JSON (initial seed
`astrolabe-wide-scatter-003-4x-v2`, then the last variant rolls
forward via `batch_videos/last_seed.json`). Full runbook:
`satisfying-simulations/batch_videos/README.md`. Commands (from
`satisfying-simulations/`): `../.venv/bin/python batch_videos/runner.py
plan --date YYYY-MM-DD --count N` (dry-run, validates all N), then
`run --date YYYY-MM-DD --count N --execute` (render+upload, resumable
via batch manifest), then `status --date YYYY-MM-DD`. Agents verify technical metrics and website playable/status; Adarsh is final visual judge. Caption
bank `batch_videos/caption_bank.md` must hold >=N Ready stories
before planning. Instagram leg records `blocked_meta_oauth` until
Meta app/OAuth finishes (`instagram-publisher/profiles/
twoballloop.env` missing at setup). Execute runs on the Mac (Muse has
no Mac shell). **Do not execute the first batch until Adarsh
explicitly says go.** **Deletion rule (Adarsh, 2026-12-23): only Adarsh deletes stuff.**
Agents must never delete or trash files in `auto_videos` on their
own — no automatic post-upload cleanup, no tidying, no removing
old runs/specs/outputs. Deletion happens only by Adarsh himself
(control-panel Delete/Cleanup buttons) or on his explicit
instruction naming exactly what to delete. This supersedes the
earlier same-day automatic post-upload cleanup rule.
Cleanup is manual only:
`batch_videos/runner.py cleanup --date YYYY-MM-DD [--dry-run]` or
`run --cleanup`, only when Adarsh explicitly asks for deletion;
execute deletes nothing by default. When he does trigger it, it
only removes run folders of variants with BOTH uploads done with
receipts (or rejected/superseded), keeping spec JSON, manifest
receipt, caption-bank Used entry and ledgers.
Review gate (2026-12-23): execute uploads ONLY Adarsh-approved
variants. He decides on the interactive review page
(`satisfying-simulations/start-review.command` or
`review_server.py` → http://127.0.0.1:8766; Muse has no Mac shell
to start it), or via `review.py approve|reject|revise NAME
--comment "..."`, or tells an agent in chat and it records
verbatim; `review.md`/`review.html` are the static fallback. awaiting/rejected/
revise_requested are skipped and reported; `--upload-all` only on
his explicit "upload all". Next run first processes revisions:
new spec JSON applying his comment, render, `review.py
create-revision` (original superseded; rejected/superseded are
cleanup-eligible only when Adarsh himself triggers cleanup).

## Sandbox & Network Notes (Zero-Interruption Execution)

- `scripts/transcribe.py` (`base.en` model cached) and `scripts/ffmpeg_utils.py` run offline inside the sandbox.
- `scripts/tts.py` connects to Microsoft Edge TTS over WSS (`speech.platform.bing.com`), and `scripts/hf check` / `scripts/hf render` / `scripts/hf preview` launch local headless Chrome against `127.0.0.1` / `localhost` — run those with `BypassSandbox: true` if sandboxed networking/loopback is blocked.
- Avoid `MultilingualNeural` voices with `WordBoundary` in `edge-tts`; `en-US-AndrewNeural` (or `en-US-AriaNeural` / `en-US-ChristopherNeural` / `en-US-GuyNeural`) is the reliable default.


Pre-2026-12-23 simulation artifacts (specs/runs/outputs) were trashed 2026-12-23 at Adarsh's request. One JSON is enough: `specs/seed.json` plus the recovered wide-scatter spec are kept; the other 21 spec JSONs remain in Trash, unrecovered by his choice — do not recover them. Registry holds only uploaded tombstones. Review page has a Delete button for Adarsh (confirm; MP4 + run folder, optional spec; uploaded = tombstone with links).

Video control panel: agents write rules/JSON and render through the TwoBallLoop website/dashboard when Adarsh authorises that iteration; no agent-side final rendering. Adarsh reviews/approves/uploads; only he deletes.

**No fixed payoff time (2026-12-23, SUPERSEDED 2026-12-24):** historical only. Current rule: slow start first split 3-6 s, burst at 100% packed, target 32-40 s, pass only <45 s. See V7 quality playbook.

**Multiple artefact instances (Adarsh approved 2026-12-24):** agents may reuse an existing satisfying-simulation asset with multiple artefact instances instead of creating a new asset, e.g. two opposing swords or two opposite-phase gear balls. Use two or more only sometimes, when it improves splitter contact, payoff or visual variety while keeping the asset simple; not always. One artefact remains valid and is the default when it works better.

- Slow start + payoff pass + music (Adarsh, 2026-12-24): satisfying-simulation videos use NCS beat-drop music with credit, centre ball laps chamber before first splitter contact (first split 3-6 s), and pass only if payoff/burst lands within 45 s. Agents write rules/JSON; render through TwoBallLoop website.
- Beat-drop speed/volume (Adarsh, 2026-12-24 08:46 IST): mover speed is linked to the beat drop. Before the drop the mover runs flat at whatever its current (pre-drop) speed is; after the drop it must run at at least 4x that actual pre-drop angular/orbit speed (`post_drop_speed_multiplier >= 4.0`, smoothstep ramp over `speed_ramp_s` starting at the drop, recorded `pre_drop_mover_speed_rad_per_s` / `post_drop_mover_speed_rad_per_s` / `post_drop_speed_ratio` in `spec.music`; validator fails <4x when music/drop is present). Defaults: calm 0.65x base -> chaos 2.6x base. No beat pulse/intensity scaling on mover speed in beat-drop mode, otherwise the instantaneous ratio could dip below 4x. Music volume is exactly 70% before the drop and 100% after it (fractions of `song_volume`); the build-up window may ramp 70% -> 100% approaching the drop, reaching 100% exactly at the drop, never below 70% pre-drop and never above 100% post-drop. Split clicks stay underneath. Retune base speed/cooldown/ball speed so first split stays 3-6 s and payoff burst targets 32-40 s (pass <45 s) at the faster post-drop speed; post-drop mover surface displacement per fixed substep must stay <= half a ball radius (tunnelling guard in validator + payoff tuning).
- Beat-drop visible-speed floor (Adarsh, 2026-12-24 v5): 4x ratio alone is not enough. V4 baked phase really was 4.0x, but post-drop speeds were only 0.572 rad/s (sword) / 0.468 rad/s (gear orbit) = 33/27 deg/s, 11-13 s per revolution, so on screen it read as not increasing. Angular movers must reach post-drop >= 1.2 rad/s (`MIN_POST_DROP_MOVER_SPEED_RAD_PER_S`, validator fails below, payoff tuning skips below-floor grid points); pre-drop is then >=0.30 rad/s at 4x. Tune payoff with cooldown/ball speed/phase, never by slowing mover below floor. Verify from baked/engine phase samples d(theta)/dt at drop-2..drop-1 vs drop+1..drop+2: ratio >=4 AND post >=1.2 rad/s, phase continuous through ramp.
- Solid splitter + 100% packed burst (Adarsh, 2026-12-24 v5): real collisions everywhere. Sword blade and gear teeth/core are solid colliders (not sensors): ball bounces back from splitter surface and splits into two on contact, children reflect incident velocity about contact normal with restitution + small random spread, no pass-through/tunnelling/overlap; cooldown contacts bounce without splitting. Ball-ball and chamber collisions remain physical; containment projection prevents gear-nip squeeze escapes. Burst only when 100% packed: capacity=floor(0.84*(R/r)^2) balls (2D random close packing fraction 0.84), packed_percent=100*count/capacity recorded in snapshot/bake/spec, trigger >=100, never earlier fill threshold. Retune cooldown/speed so first split 3-6s and packed burst <45s.

## Per-beat speed escalation (2026-12-24 v6)

After the beat drop reaches at least 4x pre-drop mover speed
(and at least 1.2 rad/s), speed does not stay there. Every beat
after the drop multiplies mover angular/orbit speed by 1.02
(smooth 0.18 s ramp per beat), monotonic increasing until the
100%-packed burst. Absolute safety cap 5.0 rad/s with engine
adaptive micro-substeps against tunnelling. Specs record the
per-beat speed table drop->burst and final speed; validator
requires escalation enabled, factor >= 1.01, monotonic table,
final above drop speed. Volume 70% pre-drop / 100% post-drop;
slow start first split 3-6 s; payoff passes only under 45 s.
Agents write rules/JSON; render through the website dashboard.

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

Formation line-up v3 (2026-12-24): no song for formation videos;
landing collisions aggregated into pentatonic notes are the rhythm.
Overlay shows line-up percentage (not ball count), monotonic from
baked formation error + landing completion, 100% only when re-formed.
Stop shortly after line-up. `formation-20261224-cylinder-drop-v3`.

Formation v4 (2026-12-24): drop sheet from 500px (was 250px),
remove percentage/count, only text "Will they line up again?"
(`question_only`). No song, landing notes, stop after line-up.
`formation-20261224-cylinder-drop-v4`.


Image/meme formation (2026-12-24): `formation.shape: "image"` samples a
source image/meme into ~1,600 coloured balls (source path/crop, grid
columns, colour quantization, background threshold), drops them 500px
onto the flat cylinder, centre bounce higher than edge, landing notes
only/no song, question-only "Will they line up again?", reform payoff
<45s. First test Nyan Cat `formation-20261224-meme-nyan-cat-v1`
(1,578 balls, re-formed 37.38s); source/provenance in
`satisfying-simulations/assets/themes/formation-drop-disc/meme_sources/`.
Dashboard Create JSONs has image shape + source/grid/quantize/threshold
controls. Agents write JSON, render through website when authorised.
