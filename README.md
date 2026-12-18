# Auto Videos — Instagram Reels Studio

Self-contained Instagram Reels creation workspace built with **HyperFrames**, **FFmpeg**, **Whisper (`faster-whisper`)**, and **Edge TTS** — all isolated inside this repository (`.venv/`, `.tools/`, `node_modules/`).

## Folder Structure

| Folder | Purpose |
| :--- | :--- |
| `reference_reels/` | Drop ~3 Reels you like here so the agent extracts their style. |
| `style/` | Generated `style_sheet.md` describing colors, typography, motion, captions, and sound. |
| `inputs/` | Drop voiceovers (`.mp3`/`.wav`), topics/scripts (`.txt`/`.md`), or assets in `inputs/assets/`. |
| `compositions/` | HyperFrames `1080x1920` HTML/GSAP Reel projects (starter in `compositions/_template_reel/`). |
| `work/` | Intermediate TTS audio, Whisper transcripts, contact sheets, and raw renders. |
| `output/` | Final Instagram-ready `1080x1920` H.264/AAC `.mp4` Reels. |
| `scripts/` | Repo-local CLI helpers (`hf`, `tts.py`, `transcribe.py`, `analyze_reel.py`, `ffmpeg_utils.py`). |
| `.agents/` | Antigravity workspace rules (`.agents/rules/reel_style.md`) and skills. |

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

## YouTube publishing

Publishing is channel-aware. Copy `config/youtube_channels.example.json` to
`config/youtube_channels.json`, replace each `channel_id`, and set one OAuth
refresh-token environment variable per channel in `.env`. The OAuth client must
be a Google project with the YouTube Data API v3 enabled and the
`https://www.googleapis.com/auth/youtube.upload` scope. Refresh tokens stay only
in `.env` and are never written to the repository.

After a verified build, upload with a safe private default:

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
uploads, and `--thumbnail PATH.jpg` for a custom thumbnail. The script verifies
the OAuth token belongs to the configured channel, uses resumable upload, and
writes `work/<slug>/youtube_upload.json` to prevent accidental duplicates. Use
`--force` only when a second upload is intentional. Each format can route to a
different channel by selecting its `--channel` key.

### Human review gate

Rendered YouTube videos are never uploadable immediately. A YouTube build
creates `work/<slug>/youtube_review.json` with status `pending`. Start the local
review queue:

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

`youtube_upload.py` refuses to upload unless the review status is explicitly
`approved`. Comments remain in the review JSON for the agent to use on the next
revision. Supply the finished thumbnail during upload with `--thumbnail
PATH.jpg`; the generated YouTube metadata already provides the title,
description, chapters, and tags.

### Review from iCloud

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

The same approval queue covers Instagram Reels. Build with
`--platform instagram`; the rendered Reel is added to the same
`YOUTUBE_REVIEW.md` file with its caption/hook and feedback section. After
changing that Reel's status to `APPROVED`, publish it with:

```bash
.venv/bin/python scripts/instagram_upload.py \
  --video-url https://your-public-host.example/reel.mp4 \
  --metadata work/topic-reel/metadata.json \
  --dry-run
```

Remove `--dry-run` after setting `INSTAGRAM_USER_ID` and
`INSTAGRAM_ACCESS_TOKEN`. Meta's Reel API requires a public HTTPS video URL;
the iCloud copy is for review and approval, not a URL Meta can fetch. The
publisher creates a Reel container, waits for processing, then publishes only
after the shared approval file says `APPROVED`.

Every rendered YouTube or Instagram video also gets `work/<slug>/thumbnails/`
with `youtube_thumbnail.jpg` (1280×720) and `instagram_cover.jpg` (1080×1920).
These are extracted from the finished MP4 and receive the generated title/hook
as an overlay. YouTube upload refuses to proceed without its thumbnail;
`--thumbnail PATH.jpg` can override it after a manual revision.
Before delivery, `scripts/thumbnail_qa.py` checks both dimensions, file
integrity/size, and title wrapping; a title that would require more than three
lines fails the build instead of reaching the cloud review folder.
The agent must also open and inspect both JPEGs after generation. If the crop,
contrast, title placement, or hook is poor, it must regenerate and inspect
again before copying anything to iCloud.
