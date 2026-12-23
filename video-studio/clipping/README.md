# Offline Clipping Pipeline (Twitch gameplay highlights)

Local manual-run clipping pipeline for Twitch gameplay VODs/live streams. Native
implementation in `src/clipper/`: deterministic `balanced-v0.2` ranker, offline
feature extraction/render/QC, SQLite state/manifests, and a 127.0.0.1-only review
gallery. No runtime LLM, hosted AI, scheduler, or publishing endpoint.

**Status: Partially complete** — real Twitch discovery/OAuth (with refresh-token
auto-renew), real `yt-dlp` VOD acquisition → chat replay → index → local ASR →
rank → render/QC (local ASR captions when confident) E2E, and bounded `streamlink`
live capture with EventSub chat wiring work (pinned in repo `.venv`). Manual review
clickthrough, real-footage template comparison, and 2 h/24 h soaks are still
pending. See `Pipelines Instructions/PIPELINE_PROGRESS.md`.

Reference source runbook (gitignored, read only for detailed contract changes):
`Pipelines Instructions/Video Creation Guide/Offline Clipping Pipeline 43c090fc241181c4b604f5c864cee4e7.md`.

## Setup / verification

Shares the repo-local `.venv/` (no global Python). From the repo root:

```bash
# Verify environment (interpreter, pinned packages, FFmpeg, disk, auth, profiles)
video-studio/clipping/scripts/clipper doctor

# Install/verify pinned dependencies in repo .venv only
video-studio/clipping/scripts/bootstrap.sh
```

`scripts/clipper` refuses non-`.venv` interpreters and sets `PYTHONPATH=src/`.
Local secrets live in gitignored chmod-600 `secrets.env` (never commit `.env*`
or secrets). Generated `data/`, `logs/`, `tmp/`, `reports/` are gitignored.

## Twitch OAuth / credentials

Set `TWITCH_CLIENT_ID` / `TWITCH_CLIENT_SECRET` in `secrets.env` (or env/Keychain),
and add this exact OAuth redirect URL in the Twitch developer console:

```
http://localhost:3030/auth/twitch/callback
```

Get/refresh the chat user token (minimum scope `user:read:chat`, no write scope):

```bash
cd video-studio/clipping
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper oauth-login \
  --redirect-uri http://localhost:3030/auth/twitch/callback
```

The helper runs the browser Authorization Code flow, validates the scope, derives
`TWITCH_USER_LOGIN`, and updates the chmod-600 secrets file without printing token
values. User tokens expire after a few hours; the pipeline automatically renews
them with the stored refresh token (persisting rotated tokens back to the
chmod-600 secrets file), and falls back to rerunning `oauth-login` if refresh is
rejected.

## Config

Canonical strict schema: `config/default.yaml`. Override locally by copying
`config/local.yaml.example` to ignored `config/local.yaml` and passing
`--local-config config/local.yaml` before the subcommand. Unknown/retired keys
fail closed. Key defaults: manual trigger only, Twitch only, live capture ≤2 h
and ≤2 concurrent, VOD budget 4 source-hours/run, 24 h lookback, `type=archive`,
export 1080×1920 H.264 High/yuv420p BT.709 + AAC-LC 48 kHz, loudness −14 LUFS /
−1 dBTP, `publishing_enabled: false`, `review_bind_host: 127.0.0.1`.

Rights are fail closed: sources need `rights_status: allowed` plus an explicit
`rights_permission` basis (`self_owned`, `explicit_creator_permission`, or
`platform_permitted_public`) or a rights policy `allow_public_discovery`.
Discovery metadata never grants download/derivative rights.

## Commands

```bash
cd video-studio/clipping
scripts/clipper doctor [--online] [--write-report]
scripts/clipper oauth-login [--redirect-uri URI] [--secrets-file FILE] [--no-browser]
scripts/clipper discover
scripts/clipper run [--run-id ID] [--fixture-dir DIR] [--rights-policy FILE] [--source-id ID ...] [--no-review] [--port 8765]
scripts/clipper status [--run-id ID]
scripts/clipper retry --failed [--run-id ID] [--rights-policy FILE]
scripts/clipper review [--run-id ID] [--port 8765]
scripts/clipper report RUN_ID
```

- `discover`: bounded Twitch live + 24 h archive VOD discovery, writes timestamped
  snapshots under ignored `data/discovery/<id>/`.
- `run`: one manual bounded run: discovery or fixture → intake → features →
  candidates → rank/diversify → render/QC → manifest (optionally local review UI).
  `--source-id` (repeatable) restricts a manual run to specific discovered live/VOD
  IDs; VODs need `acquisition_method: yt_dlp|streamlink` (default `yt_dlp`), live
  sources use repo-local `streamlink`. `--rights-policy` accepts a local ignored
  JSON policy (e.g. `data/policies/public-demo.json` with
  `default_source_rights: allowed`, `permission: platform_permitted_public`,
  `allow_public_discovery: true`); this permits acquisition/rendering only and
  never clears publication (`publishing_enabled` stays `false`). Optional local
  config keys: `vod_download_max_seconds` (bounded yt-dlp section download for
  long-VOD manual runs, null = full VOD), `chat_replay_enabled` (public Twitch
  GraphQL VOD chat replay → aligned bucket metrics), `eventsub_enabled` (live
  EventSub chat recording during authorized capture), `asr_enabled_by_default`
  (local faster-whisper features + confident captions; no hosted endpoints).
- `review`: FastAPI gallery at `http://127.0.0.1:8765` only; checksum-bound
  approve/reject; no upload/publish/schedule route.

### Offline fixture demo (no network)

`data/fixtures/` is gitignored/generated. A fixture has `sources.json` with
`rights_status: allowed`, `rights_permission: self_owned`, `acquisition_method:
local_file`, a local media path, and optional UTC-aligned chat JSONL.

```bash
cd video-studio/clipping
scripts/clipper run --fixture-dir data/fixtures/pilot --run-id pilot-20261220 --no-review
scripts/clipper report pilot-20261220
scripts/clipper review --run-id pilot-20261220
```

## Tests

```bash
cd video-studio/clipping
../../.venv/bin/python -m pytest -q -o addopts="" tests   # currently 42 passed
```

## Real-media example

```bash
cd video-studio/clipping
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper discover
CLIPPER_SECRETS_FILE="$PWD/secrets.env" scripts/clipper run \
  --run-id real-20261221-vod --rights-policy data/policies/public-demo.json \
  --source-id 2964720622 --no-review
scripts/clipper report real-20261221-vod
```

A bounded live capture uses `--local-config` with e.g. `max_live_run_hours: 0.01`
and `--source-id <live id>`; Streamlink captures repo-local 5 s segments until the
deadline (`captured_partial_timeout`). Short captures can yield no candidates.

## Known blockers / limitations

- **Rights fail closed:** no public URL is assumed permitted without an explicit
  basis/policy; `publishing_enabled` is always `false`. `yt-dlp`/`streamlink` are
  installed/audited in repo `.venv` but only run for explicitly permitted sources.
- **Live EventSub scope:** live chat recording subscribes with the authorized
  user token (`channel.chat.message` v1) and was verified on a real live channel
  (15 messages in 30 s), but Twitch may reject subscriptions for channels where
  that user lacks chat-read permission; failures are recorded honestly without
  blocking media capture. Live chat timestamps are anchored to capture
  invocation, so startup latency can shift offsets by a few seconds.
- **No long soak:** bounded real VOD/live runs passed; 2 h two-capture live soak
  and repeated 24 h discovery soak not yet run.
- **Generic game profiles only:** all five games are honest `generic_only`; no
  validated game-event detector/OCR yet. Local ASR adds speech-reaction evidence
  and confident captions, but semantic quality is still heuristic.
- **Templates:** `blur_fit` (default) and `dual_view` implemented; real-footage
  layout comparison not performed.
- **Review UI:** covered by FastAPI TestClient tests, not manually browser-tested.

## Ignored local directories

`data/`, `logs/`, `tmp/`, `reports/`, `secrets.env`, `models/*` (except
`models/README.md`), `__pycache__/`, `.pytest_cache/` — recreate evidence with
the commands above. A longer historical handover is archived locally in
`Pipelines Instructions/.archive/clipping-README-detailed.md`.
