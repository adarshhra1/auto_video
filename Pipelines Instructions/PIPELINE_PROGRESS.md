# Pipelines Progress & Status

**Updated:** 2026-12-23
**Repo root:** `/Users/adarsh/Everything/auto_videos`

Single concise status file for the two additional pipelines. Full historical build
log is archived locally at `Pipelines Instructions/.archive/PIPELINE_PROGRESS_FULL_2026-12-21.md`
(gitignored). Source runbooks remain reference-only in
`Pipelines Instructions/Video Creation Guide/` (gitignored).

> Update this file only when status, commands, blockers, or evidence paths change.
> Never claim a gate passed without a command/path/test result; generated output,
> data, logs, reports, and local secrets are gitignored and not maintained in git.

## Current status

| Pipeline | Path | Status | Verification |
| --- | --- | --- | --- |
| Satisfying Simulation Engine | `satisfying-simulations/` | **v2 active** — 2 format A videos built and locally verified (`astrolabe-reliquary-001`, `002` double-tempo remake); old kit archived. **Start with `satisfying-simulations/README.md`**, then `AGENTS.md` + `PIPELINE.md` | `check_env.py` pass; validator + **103 tests pass**; both final MP4s verified; human approval before posting pending |
| Offline Clipping Pipeline | `video-studio/clipping/` | **Partially complete** — real VOD E2E with chat replay + local ASR captions, OAuth refresh, and bounded live capture with EventSub chat work; manual review, 2 h/24 h soaks and real-footage template comparison pending | **42 tests pass**; `doctor` passed=true, warnings=[] |
| Instagram Publisher | `instagram-publisher/` | **Code complete, external setup pending** — Facebook Login for Business resumable upload CLI with named profiles; satisfying-simulation videos publish with `--profile twoballloop`, later accounts get their own profile. Remaining: Facebook Page link for @twoballloop, Meta app + redirect URI, OAuth, `doctor --online --profile twoballloop`, one real test publish | **42 tests pass** on copied tree; `is_ai_generated=false` hardcoded |
| YouTube Shorts Uploader | `youtube-uploader/` | **Live** — channel @twoballloop (youtube.com/@twoballloop), Google Cloud project auto-videos-publisher + YouTube Data API v3 + Desktop OAuth client done, `auth` + `doctor --online --profile twoballloop` run; private test upload verified in YouTube Studio (video XwM9pkQGveI) then made public. Satisfying-simulation videos (same files as Instagram) upload with `--profile twoballloop`, description reuses Instagram caption story + hashtags + `#Shorts`. **Default privacy public** (visible to everyone; `--privacy private\|unlisted` only as explicit override). Channel ID `UCHgu_kGXsVCwt0e86RaXSeg` (renamed from dummbrock); Studio upload defaults Public, audience not made for kids; credentials in `youtube-uploader/profiles/twoballloop/` (gitignored, never read/print); ledger `state/twoballloop.sqlite3` SHA-256 duplicate prevention. Caption: unrelated short story directly + hashtags (bank on Muse VM `~/workspace/proactivity/twoballloop-caption-bank-2026-12-22.md`, Emu War used, Strasbourg next). Muse has no Mac shell: Adarsh runs publish himself, agents prepare command/caption and verify in Studio; never upload without his explicit go-ahead. Caveat: Testing-mode refresh token expires in 7 days, re-run `auth --profile twoballloop` choosing twoballloop channel | **14 tests pass** on copied tree (fake Google client); default `--privacy public`, `notifySubscribers=false` default |
| Batch Simulation Videos | `satisfying-simulations/batch_videos/` | **Setup complete, NOT yet run** (2026-12-23) — N single-change JSON variants per batch branched from last video JSON (N set by Adarsh per request via required `--count N`, no default; initial seed `astrolabe-wide-scatter-003-4x-v2`, last variant rolls forward), render via `build_video.py`, upload YouTube public + Instagram @twoballloop, agents never watch/QC videos. Catalog cycles with sword-speed scaling above 20. Instagram leg blocked until Meta app/OAuth (`profiles/twoballloop.env` missing, retry 2026-12-23 13:30 IST); caption bank 40 Ready stories, top up to >=N per batch. First execute needs Adarsh's explicit go; execute runs on Mac. Post-upload cleanup (2026-12-23): both-uploads-done with receipts in manifest auto-deletes variant run folder + caption files (spec/manifest/ledgers kept), pending/blocked keeps all; `runner.py cleanup --date YYYY-MM-DD [--dry-run]`. Runbook: `satisfying-simulations/batch_videos/README.md` | Tests pass on copied tree (counts 1/5/20/25 unique validator-passing variants, catalog cycling, determinism, seed roll-forward, dry-run plan, short-bank refusal, --count required, cleanup both-uploaded/blocked/pending/dry-run/path-escape/idempotent); no batch rendered/uploaded, no existing run folders deleted. Review gate (2026-12-23): only Adarsh-approved videos upload (new renders awaiting_review; approve/reject/revise+comment via interactive review page (satisfying-simulations/start-review.command or review_server.py -> http://127.0.0.1:8766, primary; Muse cannot start it, no Mac shell), review.py CLI or chat, review.md/html static fallback; next run applies revision comments to new spec JSONs, original superseded; rejected/superseded cleanup-eligible; --upload-all only on explicit say-so); seeded 31 awaiting / 2 approved (already-uploaded). Pre-12-23 cleanup 2026-12-23: all pre-2026-12-23 specs/runs/outputs trashed at Adarsh's request, seed preserved as specs/seed.json, registry = 2 uploaded tombstones; review page Delete button + delete-all-rejected added |

## Working commands

```bash
# Satisfying simulations (from satisfying-simulations/)
# Entry point: README.md (workflow + edit map); full reference: PIPELINE.md
../.venv/bin/python check_env.py
../.venv/bin/python validate_concept.py specs/templates/default_sword_splitter.json
../.venv/bin/python pipeline.py doctor
../.venv/bin/python pipeline.py validate specs/templates/default_sword_splitter.json
../.venv/bin/python pipeline.py new-run specs/approved/<video-id>.json
../.venv/bin/python pipeline.py seed-search --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py bake --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py render --run-dir runs/YYYY-MM-DD_<video-id> --preview
../.venv/bin/python pipeline.py audio --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py render --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py export --run-dir runs/YYYY-MM-DD_<video-id>
../.venv/bin/python pipeline.py verify runs/YYYY-MM-DD_<video-id>/exports/<output_name> --spec runs/YYYY-MM-DD_<video-id>/spec.json
../.venv/bin/python pipeline.py contact-sheet --run-dir runs/YYYY-MM-DD_<video-id> --video runs/YYYY-MM-DD_<video-id>/exports/<output_name> --duration <seconds> --out runs/YYYY-MM-DD_<video-id>/contact-sheets/contact-sheet.jpg
../.venv/bin/python pipeline.py cover --run-dir runs/YYYY-MM-DD_<video-id> --video runs/YYYY-MM-DD_<video-id>/exports/<output_name> --time <preburst_seconds> --out runs/YYYY-MM-DD_<video-id>/exports/cover.jpg  # legacy real-frame fallback; normal covers use the asset main_asset_image hero render
../.venv/bin/python pipeline.py qa --run-dir runs/YYYY-MM-DD_<video-id> --scores runs/YYYY-MM-DD_<video-id>/qa/category_scores.json
../.venv/bin/python -m pytest -q -o addopts="" tests

# Clipping pipeline (from video-studio/clipping/)
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper doctor --write-report
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper oauth-login \
  --redirect-uri http://localhost:3030/auth/twitch/callback
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper discover
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper --local-config tmp/interesting-run.yaml run \
  --run-id real-20261221-chat-asr --rights-policy data/policies/public-demo.json \
  --source-id 2964126946 --no-review
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper --local-config tmp/live-es.yaml run \
  --run-id real-20261221-live-es2 --rights-policy data/policies/public-demo.json \
  --source-id 318910396632 --no-review
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper report real-20261221-chat-asr
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper status --run-id real-20261221-chat-asr
../../.venv/bin/python -m pytest -q -o addopts="" tests

# YouTube Shorts uploader (from repo root; public by default, explicit approval only)
.venv/bin/python youtube-uploader/publish.py doctor --online --profile twoballloop
.venv/bin/python youtube-uploader/publish.py validate VIDEO.mp4 --profile twoballloop --title "..."
.venv/bin/python youtube-uploader/publish.py publish VIDEO.mp4 --profile twoballloop --title "..." --description-file caption.txt
.venv/bin/python youtube-uploader/publish.py status VIDEO.mp4 --profile twoballloop --online
.venv/bin/python youtube-uploader/publish.py list --profile twoballloop
.venv/bin/python youtube-uploader/publish.py resume VIDEO.mp4 --profile twoballloop
.venv/bin/python youtube-uploader/publish.py auth --profile twoballloop  # re-run when 7-day Testing token expires
```

## Satisfying simulations evidence (as of 2026-12-22)

- **Start here:** `satisfying-simulations/README.md` (agent quickstart, edit
  map, build flow, traps, definition of done), then `AGENTS.md` (rules) and
  `PIPELINE.md` (full command/contract reference incl. `user_overrides`).
- **Completed v2 videos (local, unposted, human approval pending):**
  - `astrolabe-reliquary-001` — *The Astrolabe Reliquary — Ember Splitter*,
    43.167 s, seed 25, 706 beads at burst, QA **94.5/100 PASS**, final MP4
    SHA-256 `29b672903a9d920ef2a885282da5304af23d76ebecd303fa0c4c809cc479c15c`.
  - `astrolabe-reliquary-002` — *Double Tempo Ember Splitter* (same assets,
    explicitly authorised 2x sword speed + 2x split bounce via
    `user_overrides`), 22.833 s, seed 14, 707 beads at burst, QA **94.0/100
    PASS**, final MP4 SHA-256
    `6dd69cc26292001fa08f6d2c540741cd8d3d1a580afd1e26e379aaffaab0e487`.
- Both exports verified: H.264 High 1080×1920 30 FPS CFR yuv420p progressive
  BT.709 faststart; AAC-LC stereo 48 kHz; -13.41/-14.35 LUFS; -1.96/-1.99 dBTP;
  contact sheet, asset-hero cover (or legacy real-frame fallback), 20-frame
  storyboard, full-res key frames,
  waveform/spectrogram, review checklist, completion note, manifest and
  `concepts-log.md` entry present under ignored `runs/`.
- Limitations recorded in run completion notes: no literal real-time audio
  audition in headless session; 106 (001) / 227 (002) late split cues skipped
  at the 8-voice cap and logged in `audio_event_map.json`.
- Old `legacy_v0/` kit and `outputs/` remain archived/untouched.

## Clipping evidence (as of 2026-12-21)

- **Dependencies/audit:** repo `.venv` has pinned `yt-dlp==2026.12.12` and
  `streamlink==8.6.3`; `pyproject.toml` updated. `scripts/clipper doctor
  --write-report` returns `passed=true`, `warnings=[]`, checks
  `acquisition_tools` + `python_packages` + `local_asr_model`; report at ignored
  `video-studio/clipping/reports/environment-report.md` (SHA-256
  `92d60782b1e39dd4aadf0a71bf5942fa536456cc0f43ab91844eaf6e5c1da126`).
- **Twitch app auth + real discovery:** `discover-20261221-063736` found 288
  unique live streams (selected `mooda`/LoL, `tfue`/Fortnite) and 1,987 eligible
  24 h archive VODs. Snapshots live under ignored
  `video-studio/clipping/data/discovery/`.
- **User OAuth chat token:** validated `user:read:chat` scope for login
  `adarsh_ra7` (saved in ignored chmod-600 `secrets.env`). Auto-refresh now
  renews expired access tokens via the stored refresh token and persists the
  rotated tokens back to the chmod-600 file; verified live on 2026-12-21.
- **Real VOD E2E:** run `real-20261221-vod` acquired Twitch archive VOD
  `2964720622` (`bkthebestsab`, Fortnite, 671 s) via repo-local `yt-dlp` using
  local ignored rights policy `data/policies/public-demo.json`
  (`platform_permitted_public` + `allow_public_discovery`; publishing remains
  `false`). It produced 24 candidates (19 selected, 17 rendered, 2 quarantined
  by QC), manifest/report under ignored `data/reports/real-20261221-vod/` and
  rendered clips under `data/exports/real-20261221-vod/review/`. Top clip
  `rank001-fortnite-bkthebestsab-20261221-061901.mp4` is 20.0 s, 1080×1920
  H.264 High/yuv420p/AAC-LC 48 kHz, QC passed; deliverable copied to ignored
  `output/clipping/real-20261221-vod/` (top-ranked mp4/jpg/json + report +
  manifest; MP4 SHA-256
  `44270a7b4f6dea4832d9f96b918552c9b9d53fc66a9ceab9cbacc8f09802a1f4`).
- **Real live capture:** bounded run `real-20261221-live2` captured 30.06 s
  (6 × 5 s segments, 720p60) from live `mooda` via repo-local Streamlink until
  the configured `max_live_run_hours` timeout, yielding
  `captured_partial_timeout` and no candidates because the 30 s window is below
  detector minimums. Manifest under ignored `data/reports/real-20261221-live2/`.
- **Real chat replay + ASR captions + bounded VOD:** run
  `real-20261221-chat-asr` acquired the first 480 s of Twitch VOD `2964126946`
  (`tfue`, Fortnite) at 720p via repo-local `yt-dlp --download-sections`,
  fetched 371 public GraphQL VOD chat comments (244 aligned buckets), indexed
  audio/visual/scene features plus offline `faster-whisper` segments, generated
  21 candidates, selected/rendered 10 and passed QC on all 10 (local ASR
  captions burned on 2 clips: 1 and 6 confident cues; remaining clips honestly
  warned `captions_omitted`). Top clip scored 73.97 (streamer_reaction); 20.0 s,
  1080×1920 H.264/AAC 48 kHz faststart, 60 fps preserved from the source.
  Deliverables in ignored `output/clipping/real-20261221-chat-asr/`:
  `top-ranked.mp4` (SHA-256
  `cadf9eb331d49f718a407f7f9f123cc0d69e6b45d6a69861e149ceba9c68d741`) and
  `captioned-rank009.mp4` (SHA-256
  `9b4832721c0d737dd26bf91934a66281a9e3d362854e575a6f63f47500f97b67`),
  plus report/manifest/posters/sidecars. `ffmpeg_utils.py check-reel` confirms
  1080×1920 H.264/yuv420p/AAC faststart and flags only 60 fps vs the root
  Reels-check's assumed 30 fps (clipping `fps_mode` preserves source 30–60 fps).
- **Real live EventSub chat:** bounded run `real-20261221-live-es2` captured
  30.06 s (6 × 5 s segments, 720p60) from live `mooda`; EventSub WebSocket
  (`channel.chat.message` v1) subscribed and recorded 15 chat messages / 12
  buckets into aligned aggregates before stopping. No candidates (30 s window
  is below detector minimums). Manifest/chat under ignored
  `data/reports/real-20261221-live-es2/` and `data/chat/318910396632.jsonl`,
  copied to `output/clipping/real-20261221-live-es2/`.
- **Offline fixture E2E pilot:** `pilot-20261220` rendered a 20 s clip, QC
  passed (synthetic media, not real fetch).

## Clipping phase gates (honest)

| Phase | Status | Blocker / note |
| --- | --- | --- |
| 0–1 Audit/security + Mac baseline | Passed | No upstream code vendored; env/doctor/tests verified |
| 2 Twitch discovery | Passed | Real live + VOD discovery; mocked pagination/cap tests |
| 3 Chat + acquisition | Passed (bounded) | Real VOD (`yt-dlp` incl. capped sections), public VOD chat replay, and live (`streamlink` + EventSub chat v1) verified; 2 h live capture still unsoaked |
| 4 Features + 5 game profiles | Partial | Native audio/visual/scene features + local faster-whisper ASR speech/reaction evidence; all 5 games are honest `generic_only` |
| 5 Candidates + ranker | Passed locally | Deterministic `balanced-v0.2`, reweighting, dedup/diversity tests |
| 6 Templates + renderer/QC | Partial | `blur_fit` + `dual_view` implemented; local ASR ASS captions burn-in verified; real-footage layout comparison not run |
| 7 Review UI | Passed (automated) | 127.0.0.1 only, checksum-bound approvals, no publish routes; not manually browser-tested |
| 8 E2E pilot + soak | Partial | Real VOD E2E with chat/ASR and bounded live capture+EventSub passed; 2 h two-capture soak, 24 h discovery soak, real-footage template comparison not run |

## Pending from user vs engineering

**User decisions still needed:**
1. Rights basis for any source intended for publication (own channel /
   explicit creator permission / platform-permitted public content). The local
   demo policy permits acquisition/rendering only; approval never clears
   publication and publishing remains disabled.

**Engineering pending:**
1. Run 2 h two-capture soak, 24 h discovery soak, and real-footage template
   comparison; manually browser-test review UI.
2. Validate/implement game-specific detectors (all five profiles remain
   `generic_only`) and tune local ASR reaction heuristics on more real VODs.
3. Live chat timestamps are anchored to capture invocation, so startup latency
   (seconds) can shift offsets slightly relative to assembled media; improve
   alignment from first segment wall time if live chat ranking becomes central.
4. Pre-render silent/frozen scene filtering is still QC-only (quarantine after
   render), not skipped earlier.

## Ignored (not maintained in git)

- `satisfying-simulations/outputs/`, `satisfying-simulations/tmp/`, `satisfying-simulations/runs/`
- `video-studio/clipping/data/`, `logs/`, `tmp/`, `reports/`, `secrets.env`
- `output/`, `work/`
- Reference docs under `Pipelines Instructions/Video Creation Guide/` and local
  archive under `Pipelines Instructions/.archive/`
- Toolchain/caches: `.venv/`, `node_modules/`, `.tools/`, `__pycache__/`,
  `.pytest_cache/`, OS files
