# Content production structure

```text
content_profiles/       genre-specific voice, hooks, visual language, CTAs
style_references/       screenshots, videos, contact sheets, and style notes
platforms/              Instagram and YouTube technical rules
style/                  active house style and learned reference style
compositions/           code-authored video projects, one folder per video
work/<slug>/            scripts, transcripts, metadata, snapshots, reports
output/                 final rendered MP4 files
inputs/assets/          optional footage, images, logos, music, and SFX
reference_reels/        examples used to learn a genre or brand style
satisfying-simulations/ v2 Pymunk 7 simulation pipeline, specs/, src/sse/, tests/, runs/, legacy_v0/, batch_videos/ (N-variant batch, N set per request, setup not yet run)
video-studio/clipping/  offline Twitch clipping pipeline, config/, src/, tests/
instagram-publisher/    manual local-file Instagram Reels publisher (Facebook Login + resumable upload)
youtube-uploader/       local-file YouTube Shorts uploader (Data API v3 resumable upload, --profile twoballloop, public by default)
Pipelines Instructions/ instruction docs and PIPELINE_PROGRESS.md evidence log
```

Two additional pipelines share the repo-local `.venv/` (generated outputs/data/
reports and reference runbooks are gitignored):

- `satisfying-simulations/` — v2 deterministic Pymunk 7 1080×1920 simulation
  pipeline (default format A sword splitter). Read `README.md` first (agent
  quickstart + edit map), then `AGENTS.md` + `PIPELINE.md`; old non-compliant
  kit archived in `legacy_v0/`. Posting needs explicit human approval.
- `video-studio/clipping/` — offline Twitch clipping pipeline (manual bounded CLI
  runs, deterministic ranker, vertical renderer/QC, 127.0.0.1 checksum-bound
  review UI, no publishing). Read `README.md`; status is Partially complete.
- `instagram-publisher/` — manual local-file Instagram Reels publisher (Facebook
  Login for Business + resumable upload, SHA-256 SQLite ledger, duplicate
  prevention, validation). Read `README.md`; never auto-post and only publish
  after explicit human approval.
- `youtube-uploader/` — YouTube Shorts uploader for @twoballloop
  (youtube.com/@twoballloop, same satisfying-simulation videos/captions as
  Instagram). Data API v3 resumable upload, named profiles
  (`--profile twoballloop`), SHA-256 SQLite ledger, **public by default**
  (no private uploads unless Adarsh explicitly asks). Read `README.md`
  (Agent runbook) and the YouTube section in root `AGENTS.md`; never upload
  without explicit human approval for that video.
- Concise status/commands/blockers and agent read policy:
  `Pipelines Instructions/PIPELINE_PROGRESS.md`, root `AGENTS.md`.

Each new project should have:

- a `work/<slug>/script.txt` produced and scored by `scripts/script_forge.py`;
- script quality artifacts: `script_score.json`, `script_review.md`,
  `script_iterations.json`, and a user-confirmed `script_approval.json`
  (required by `scripts/build_reel.py` before any render);
- a `work/<slug>/project.json` manifest containing platform, genre, topic, hook, and visual beats;
- a `compositions/<slug>/` code project;
- a generated `work/<slug>/metadata.json` publishing bundle;
- a `work/<slug>/build_report.json` validation record.

Finance projects additionally follow `style_references/finance/style_bible.md`.
That bible is the locked house style: future finance videos may change topic,
story, evidence, and examples, but should not casually change the visual system.

Genre profiles are intentionally separate from platform specs. Finance can share a visual identity across platforms while Instagram and YouTube still receive different timing, framing, structure, and publishing metadata.
