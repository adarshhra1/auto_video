# Auto Videos — Instagram Reels & YouTube Shorts Studio

Self-contained video creation workspace built with **HyperFrames**, **FFmpeg**, **Whisper (`faster-whisper`)**, and **Edge TTS**, plus manual local-file uploaders for Instagram Reels and YouTube Shorts — all isolated inside this repository (`.venv/`, `.tools/`, `node_modules/`).

## Folder Structure

| Folder | Purpose |
| :--- | :--- |
| `reference_reels/` | Drop ~3 Reels you like here so the agent extracts their style. |
| `style/` | Generated `style_sheet.md` describing colors, typography, motion, captions, and sound. |
| `inputs/` | Drop voiceovers (`.mp3`/`.wav`), topics/scripts (`.txt`/`.md`), or assets in `inputs/assets/`. |
| `compositions/` | HyperFrames `1080x1920` HTML/GSAP Reel projects (starter in `compositions/_template_reel/`). |
| `work/` | Intermediate TTS audio, Whisper transcripts, contact sheets, and raw renders. |
| `output/` | Final Instagram-ready `1080x1920` H.264/AAC `.mp4` Reels. |
| `scripts/` | Repo-local CLI helpers (`hf`, `tts.py`, `transcribe.py`, `analyze_reel.py`, `ffmpeg_utils.py`) and legacy upload/review scripts. |
| `.agents/` | Antigravity workspace rules (`.agents/rules/reel_style.md`) and skills. |
| `satisfying-simulations/` | v2 Pymunk 7 satisfying simulation pipeline (default format A sword splitter), specs, `src/sse/`, tests, timestamped `runs/`; old kit archived in `legacy_v0/`. |
| `video-studio/clipping/` | Offline Twitch clipping pipeline (local CLI, SQLite state, ranker, renderer/QC, 127.0.0.1 review UI, tests). |
| `instagram-publisher/` | Manual local-file Instagram Reels publisher (Facebook Login for Business + resumable upload; setup in progress). |
| `youtube-uploader/` | Live local-file YouTube Shorts uploader for @twoballloop (`--profile twoballloop`, public by default, SHA-256 SQLite ledger). |
| `Pipelines Instructions/` | Concise `PIPELINE_PROGRESS.md` status/commands/blockers; detailed source docs are gitignored reference material. |

## Additional pipelines & uploaders

These share the repo-local `.venv/`; generated outputs/data/reports and credentials are gitignored.

- **`satisfying-simulations/`** — v2 Pymunk 7 satisfying simulation pipeline
  (default format A: sword splitter). **Start with
  `satisfying-simulations/README.md`** (agent quickstart + edit map), then
  `AGENTS.md` and `PIPELINE.md`; check env with `check_env.py`, validate specs
  with `validate_concept.py`, build only when explicitly requested via
  `pipeline.py` (seed search → bake → theme render → event audio → verified
  export → QA), log in `concepts-log.md`. `legacy_v0/` is archived. Posting
  needs explicit human approval.
- **`video-studio/clipping/`** — offline manual Twitch clipping pipeline.
  Read `video-studio/clipping/README.md`; run via
  `video-studio/clipping/scripts/clipper`. Status **Partially complete**
  (real discovery + OAuth work; permitted acquisition/live soak pending).
- **`youtube-uploader/`** — live local-file YouTube Shorts uploader for
  @twoballloop (same satisfying-simulation videos/captions as Instagram).
  Read `youtube-uploader/README.md` and the "YouTube uploads — @twoballloop"
  section in root `AGENTS.md`. Public by default; never upload without
  Adarsh's explicit go-ahead for that specific video.
- **`instagram-publisher/`** — manual local-file Instagram Reels publisher
  (Facebook Login for Business + resumable upload). Read
  `instagram-publisher/README.md`; setup is still in progress, so validate and
  dry-run before any real publish.
- Status, commands, evidence pointers, blockers, and agent read policy:
  `Pipelines Instructions/PIPELINE_PROGRESS.md` and root `AGENTS.md`.

## Script-first workflow (mandatory)

Every video starts with a script, never a render. `scripts/script_forge.py`
runs a multi-agent loop: **Agent A** drafts the narration, **Agent B** critiques
why viewers would swipe away and gives exact rewrites, **Agent A** revises for a
few rounds, and **Agent C** independently scores the final script (hook,
clarity, retention, credibility, pacing, payoff/CTA) plus deterministic checks
(word budget, hook length, unsupported statistical claims). A passing script
(weighted ≥ 8/10, every criterion ≥ 6) is shown to the user; nothing is voiced
or rendered until the user confirms and `--approve` is recorded.

```bash
# Write, critique, revise, score — then print the script for user confirmation
.venv/bin/python scripts/script_forge.py \
  --slug <slug> --topic "..." --genre education --platform instagram --duration 25

# Only after the user approves that exact script
.venv/bin/python scripts/script_forge.py --slug <slug> --approve
```

Outputs live in `work/<slug>/`: `script.txt`, `script_review.md`,
`script_score.json`, `script_iterations.json`, and `script_approval.json`.
See `.agents/rules/script_first.md` and `.agents/skills/script-forge/SKILL.md`.

## How to Use (4-Step Workflow)

1. **Tools installed locally**
   - `.venv/` → Python `3.14.6`, `edge-tts`, `faster-whisper`, `static-ffmpeg` (`ffmpeg` / `ffprobe` 7.0)
   - `.tools/node/` → Portable Node.js `v22.24.0` (`arm64`)
   - `node_modules/` → `hyperframes` `0.10.46` + cached `chrome-headless-shell`
2. **Learn your style (Step 3)**
   - Drop 3 reference `.mp4`/`.mov` Reels into `reference_reels/`.
   - Prompt the agent: *"Analyze the 3 reels in `reference_reels/` and save the unified style sheet and rule."*
   - The agent runs `scripts/analyze_reel.py`, inspects contact sheets + motion/cut/audio metrics, and updates `style/style_sheet.md` + `.agents/rules/reel_style.md`.
3. **Create a Reel (Step 4)**
   - Drop a voiceover or script in `inputs/`, or just type a topic prompt:
     *"Make a 25-second Instagram Reel about [topic] in `inputs/` — show live preview, then render to `output/`."*
   - The agent runs **Edge TTS → Whisper → HyperFrames (`1080x1920`) → Live Preview → FFmpeg master (`-14 LUFS`, H.264/AAC)** without manual timeline editing.

## Quick Verification Commands

```bash
# Activate local environment (puts python, node, npm, npx, ffmpeg, ffprobe on PATH)
source scripts/env.sh

# Check HyperFrames health
scripts/hf doctor

# List Edge TTS English voices
.venv/bin/python scripts/tts.py --list-voices --locale en-US

# Lint the 1080x1920 starter Reel template
scripts/hf check compositions/_template_reel --safe-zone reels --json
```

## One-command build

For an existing project with `work/<slug>/voiceover.mp3` and
`work/<slug>/transcript.json`, run:

```bash
.venv/bin/python scripts/build_reel.py \
  --slug momentum-rule \
  --platform instagram \
  --render \
  --deliver
```

This synchronizes the project duration to the transcript, regenerates the
caption scene from word-level timings, copies the voiceover into the project,
runs the safe-zone check, captures review snapshots, renders and masters the
MP4, validates the final file, writes `work/<slug>/build_report.json`, and
copies the verified result to the iCloud `check_video` folder.

Use `--no` options by simply omitting `--render` or `--deliver` when you only
want to sync and inspect a project. Use `--icloud-dir PATH` to override the
default delivery folder.

## Production modes

The agent now chooses between two explicit modes:

```bash
# Vertical Instagram Reel: normally 15–45 seconds
.venv/bin/python scripts/build_reel.py \
  --slug topic-reel \
  --platform instagram \
  --genre education \
  --topic "The topic in one sentence" \
  --hook "The surprising opening claim" \
  --render --deliver

# YouTube long-form: target is 7 minutes / 420 seconds
.venv/bin/python scripts/build_reel.py --slug topic-youtube --platform youtube --render
```

Platform specifications live in `platforms/instagram.json` and
`platforms/youtube.json`. The storytelling requirements are in
`.agents/rules/visual_storytelling.md` and `.agents/rules/youtube_longform.md`.
The visual-quality gate is run automatically before rendering and rejects
projects with weak beat density, blank hooks, too little visual variety, or
text-heavy compositions.

Genre-specific profiles live in `content_profiles/` for finance, comedy,
education, and general videos. Every build also writes `work/<slug>/project.json`
and `work/<slug>/metadata.json`. Instagram metadata includes a caption, cover
text, CTA, and hashtags. YouTube metadata includes a title, description,
chapters, and tags. See `PROJECT_STRUCTURE.md` for the full content framework.

Visual references live in `style_references/<genre>/`. You can place screenshots,
short videos, contact sheets, and `notes.md` files there. Pass a different
folder with `--style-reference-dir PATH` when a project needs a campaign- or
brand-specific look. The selected reference directory and its files are saved
in the project manifest.

Finance videos additionally route through the project-local skills in
`.agents/skills/`: style sampling, real-media selection, hand-drawn paint-on
animation, collage seam planning, and final MP4 polish/QA. See `AGENTS.md` and
`.agents/rules/skill_routing.md` for the required order.

All composition source is intentionally kept human-readable. Do not create
single-line HTML scenes; run the repository-local Prettier formatter after
mechanical changes and then rerun HyperFrames validation.

## Uploading finished videos

Publishing is manual and explicit: never auto-post, and never upload a video
without Adarsh's explicit go-ahead for that specific video.

### YouTube Shorts — @twoballloop (live, verified 2026-12-23)

Satisfying-simulation videos go to YouTube as Shorts on the same files/captions
as Instagram @twoballloop. Full runbook: `youtube-uploader/README.md`; agent
instructions: root `AGENTS.md` ("YouTube uploads — @twoballloop").

- **Channel:** https://www.youtube.com/@twoballloop
  (`UCHgu_kGXsVCwt0e86RaXSeg`).
- **Privacy:** uploads default **PUBLIC**. Never upload private/unlisted unless
  Adarsh explicitly asks for that video.
- **Credentials:** `youtube-uploader/profiles/twoballloop/client_secrets.json`
  + `token.json` (gitignored; never read, print, paste, or commit). Testing-mode
  refresh tokens expire after 7 days; if auth fails, rerun
  `publish.py auth --profile twoballloop` and choose the twoballloop channel.
- **Caption:** short engaging random story unrelated to the video (search for
  one), written directly with no "fun fact" label, then hashtags:
  `#Shorts #satisfying #oddlysatisfying #physics #simulation #loop #asmr #history`.
  Use the caption bank on the Muse VM and never reuse a story.
- **Duplicate prevention:** `youtube-uploader/state/twoballloop.sqlite3` keyed
  by video SHA-256; the same file bytes return the existing receipt. Interrupted
  or ambiguous uploads go through `resume`, never a blind fresh `publish`.

```bash
.venv/bin/python youtube-uploader/publish.py doctor --online --profile twoballloop
.venv/bin/python youtube-uploader/publish.py validate VIDEO.mp4 --profile twoballloop --title "..."
.venv/bin/python youtube-uploader/publish.py publish VIDEO.mp4 --profile twoballloop --title "..." --description-file caption.txt --dry-run
.venv/bin/python youtube-uploader/publish.py publish VIDEO.mp4 --profile twoballloop --title "..." --description-file caption.txt
.venv/bin/python youtube-uploader/publish.py status VIDEO.mp4 --profile twoballloop --online
.venv/bin/python youtube-uploader/publish.py resume VIDEO.mp4 --profile twoballloop
```

Muse has no shell on the Mac: prepare the exact command, video path, title, and
caption file for Adarsh to run, then verify the result in YouTube Studio.

### Instagram Reels — local publisher (setup in progress)

Build with `--platform instagram`; the rendered Reel is added to the shared
`YOUTUBE_REVIEW.md` approval queue with its caption/hook and feedback section.
After changing that Reel's status to `APPROVED`, validate and publish the local
MP4 directly to Instagram Reels (no public video URL needed):

```bash
.venv/bin/python instagram-publisher/publish.py doctor --online --profile twoballloop
.venv/bin/python instagram-publisher/publish.py validate --profile twoballloop \
  --video output/<slug>.mp4 \
  --metadata work/<slug>/metadata.json \
  --cover work/<slug>/thumbnails/instagram_cover.jpg
.venv/bin/python instagram-publisher/publish.py publish --profile twoballloop \
  --video output/<slug>.mp4 \
  --metadata work/<slug>/metadata.json \
  --cover work/<slug>/thumbnails/instagram_cover.jpg \
  --dry-run
```

Remove `--dry-run` only when credentials are configured and the video is
approved. It uses Facebook Login for Business + resumable upload, stores state
in `instagram-publisher/state/twoballloop.sqlite3`, and resumes safely with
`resume --profile twoballloop` if interrupted. Configure shared Meta app keys in
the root `.env` and profile credentials in
`instagram-publisher/profiles/twoballloop.env` (see
`instagram-publisher/README.md`); `auth-url` and
`auth-exchange --profile twoballloop` help obtain a Page token. The legacy
`scripts/instagram_upload.py` public-URL flow remains only for Instagram Login
apps; the iCloud copy is for review and approval, not a URL Meta can fetch.

### Legacy long-form YouTube workflow (`scripts/youtube_upload.py`)

The older channel-config uploader remains for long-form YouTube projects and
uses a private-by-default plan with `work/<slug>/youtube_upload.json` duplicate
protection. Do **not** use it for @twoballloop satisfying-simulation Shorts;
use `youtube-uploader/` above.

After a verified build, copy `config/youtube_channels.example.json` to
`config/youtube_channels.json`, replace each `channel_id`, and set one OAuth
refresh-token environment variable per channel in `.env`:

```bash
.venv/bin/python scripts/youtube_upload.py \
  --video output/topic-youtube.mp4 \
  --metadata work/topic-youtube/metadata.json \
  --channel finance \
  --config config/youtube_channels.json \
  --dry-run
```

Remove `--dry-run` only after checking the plan. Use `--privacy public|unlisted`
when appropriate, `--publish-at 2026-12-20T10:00:00Z` for scheduled private
uploads, and `--thumbnail PATH.jpg` for a custom thumbnail.

### Legacy human review gate (`youtube_review.py`)

A long-form YouTube build creates `work/<slug>/youtube_review.json` with status
`pending`. Start the local review queue:

```bash
.venv/bin/python scripts/youtube_review.py serve
```

Open `http://127.0.0.1:8765`, watch the video in the browser, inspect the
generated title and description, approve it, or leave a change request. The
command-line alternatives are:

```bash
.venv/bin/python scripts/youtube_review.py list
.venv/bin/python scripts/youtube_review.py approve topic-youtube
.venv/bin/python scripts/youtube_review.py comment topic-youtube "Tighten the hook"
```

The legacy `youtube_upload.py` refuses to upload unless the review status is
explicitly `approved`. Comments remain in the review JSON for the agent to use
on the next revision. Supply the finished thumbnail during upload with
`--thumbnail PATH.jpg`; the generated YouTube metadata already provides the
title, description, chapters, and tags.

### Review from iCloud (legacy review queue)

If you are away from the laptop, use the single `YOUTUBE_REVIEW.md` file in the
`check_video` iCloud folder. Each video has its own `## Video: <slug>` section.
Watch the matching MP4, edit that section's `Status: PENDING` to
`Status: APPROVED`, and add feedback under `## Feedback`. On the next upload
run, the agent imports that synced Markdown file automatically. `CHANGES_REQUESTED`
or any missing/unknown status blocks upload. You can also export a packet
manually with:

```bash
.venv/bin/python scripts/youtube_review.py export topic-youtube
```

The same approval queue also covers Instagram Reels; see "Instagram Reels — local publisher" above for validate/publish commands.

Every rendered YouTube or Instagram video also gets `work/<slug>/thumbnails/`
with `youtube_thumbnail.jpg` (1280×720) and `instagram_cover.jpg` (1080×1920).
These must be built from an **enlarged, high-resolution hero image of the
video's main asset** — the single hero object that carries the hook (for the
Astrolabe Reliquary / sword videos, the ceremonial sword blade) — not a generic
frame grab. Pass the asset hero image with `--asset-image PATH` to
`build_reel.py` (recorded as `main_asset_image` in `work/<slug>/project.json`);
`generate_thumbnails.py --asset-image PATH` also accepts it directly. The main
asset must dominate the frame; any title/hook overlay stays short and clear of
the subject. The legacy long-form `scripts/youtube_upload.py` refuses to
proceed without its thumbnail; `--thumbnail PATH.jpg` can override it after a
manual revision. The new `youtube-uploader/` Shorts flow does not require a
thumbnail file.
Before delivery, `scripts/thumbnail_qa.py` checks both dimensions, file
integrity/size, and title wrapping; a title that would require more than three
lines fails the build instead of reaching the cloud review folder.
The agent must also open and inspect both JPEGs after generation. If the crop,
contrast, title placement, or hook is poor, it must regenerate and inspect
again before copying anything to iCloud.
