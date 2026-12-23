# Instagram Reels Publisher (local direct upload)

A small, manual CLI that publishes **one local video file + caption** to an
Instagram Professional account as a Reel using Meta's **Facebook Login for
Business** and **resumable upload** flow. The MP4 bytes are streamed directly
from this laptop to `rupload.facebook.com`; no public video URL or cloud hosting
is needed.

This component is deliberately narrow:

- **Input:** local MP4/MOV path + caption (+ optional cover/thumbnail options).
- **Output:** Instagram media ID and receipt (permalink/thumbnail URL when
  available) or a clear, redacted failure result.
- **Not included:** folder watching, caption/hashtag generation, scheduling,
  video generation/editing, analytics, notifications, or automatic posting.
  Publishing is always an explicit command, and only after human approval.

## Prerequisites

1. Instagram account is **Professional** (Business/Creator) and connected to the
   intended Facebook Page.
2. A Meta app configured for **Facebook Login for Business** with the
   `instagram_basic`, `instagram_content_publish`, `pages_show_list`, and
   `pages_read_engagement` permissions.
3. The OAuth redirect URI (for example `http://localhost:8765/callback`) is
   registered in the Meta app.
4. Repo-local Python environment has `requests` (and optionally `Pillow`):

```bash
.venv/bin/python -m pip install -r instagram-publisher/requirements.txt
```

All commands below are run from the repository root with `.venv/bin/python`.
The publisher uses the repo-local `.venv/bin/ffprobe` and repo-local FFmpeg
tooling; it does not depend on global tools.

## Profiles (multiple Instagram accounts)

Each Instagram account is a named profile. Satisfying-simulation videos use
`--profile twoballloop`; add later accounts the same way, for example
`--profile thewaitingbench`.

- Profile credentials: `instagram-publisher/profiles/<profile>.env`
  (gitignored, mode `600` when written by `auth-exchange`).
- Profile upload ledger: `instagram-publisher/state/<profile>.sqlite3`, so
  the same video can be published once per account without one account's
  ledger blocking another.
- Shared Meta app credentials (`META_APP_ID`, `META_APP_SECRET`,
  `META_OAUTH_CONFIG_ID`, redirect URI) can live once in the repo root `.env`
  or `instagram-publisher/.env`; the profile file overrides them and holds
  that account's Page ID, IG ID/username, and tokens.
- Every command accepts `--profile NAME`: `auth-url`, `auth-exchange`,
  `doctor`, `validate`, `publish`, `resume`, `status`, and `list`.
  `auth-exchange --profile twoballloop` writes
  `profiles/twoballloop.env` by default and reports whether the discovered
  IG username matches the profile name.

```bash
.venv/bin/python instagram-publisher/publish.py doctor --online --profile twoballloop
.venv/bin/python instagram-publisher/publish.py publish --profile twoballloop \
  --video satisfying-simulations/runs/<run>/exports/<video>.mp4 \
  --caption "..." --dry-run
```

Without `--profile`, the original single-account behaviour is unchanged
(`instagram-publisher/.env` + `state/uploads.sqlite3`).

## Configuration

Copy `instagram-publisher/.env.example` to `instagram-publisher/.env` (or add the
keys to the repo root `.env`) and fill in:

| Key | Purpose |
| --- | --- |
| `META_GRAPH_API_VERSION` | Graph API version, default `v27.0`. Recheck Meta's changelog before upgrading. |
| `META_APP_ID`, `META_APP_SECRET` | Meta app credentials (used by OAuth and `doctor --online` token expiry checks). |
| `META_PAGE_ID` | Facebook Page connected to the Instagram account. |
| `META_IG_USER_ID` | Instagram Professional account numeric ID. |
| `META_PAGE_ACCESS_TOKEN` | Page access token for container creation, status, publishing limit, and publish. |
| `META_UPLOAD_ACCESS_TOKEN` | Optional token for the `Authorization: OAuth` header on the binary upload; defaults to `META_PAGE_ACCESS_TOKEN`. |
| `META_OAUTH_REDIRECT_URI` | Redirect URI used by `auth-url` / `auth-exchange`. |
| `META_OAUTH_CONFIG_ID` | Optional Facebook Login for Business configuration ID. When set, `auth-url` sends `config_id` instead of scopes. |
| `INSTAGRAM_PUBLISHER_STATE` | Optional SQLite ledger path override. |
| `FFPROBE_PATH` | Optional ffprobe path override. |

Precedence: process environment > `instagram-publisher/.env` > repo root `.env`.
Legacy `INSTAGRAM_USER_ID` / `INSTAGRAM_ACCESS_TOKEN` are accepted as fallbacks
when `META_IG_USER_ID` / `META_PAGE_ACCESS_TOKEN` are absent.

Never commit real tokens. `.env` files are gitignored; `auth-exchange` writes the
local env file with mode `600` and never prints tokens.

### One-time OAuth setup

1. Build the Facebook Login for Business URL:

   ```bash
   .venv/bin/python instagram-publisher/publish.py auth-url
   ```

   Open the printed URL, approve the permissions, and copy the `code` query
   parameter from the redirected URL. (If the Meta app has multiple Pages, note
   the target Page ID.)

2. Exchange the code for a long-lived user token, discover the Page token and
   connected Instagram account, and write the `META_*` keys to
   `instagram-publisher/.env`. The long-lived user token is saved as
   `META_UPLOAD_ACCESS_TOKEN` for the resumable binary upload; the Page token
   is saved separately for container creation, status, and publishing:

   ```bash
   .venv/bin/python instagram-publisher/publish.py auth-exchange \
     --code "<CODE_FROM_REDIRECT>" \
     --page-id "<PAGE_ID_IF_MULTIPLE_PAGES>"
   ```

   Use `--env-out PATH` to write a different env file. Existing unrelated keys
   in that file are preserved.

3. Verify the local setup, token validity/expiry, IG account, and publishing
   quota:

   ```bash
   .venv/bin/python instagram-publisher/publish.py doctor --online
   ```

`doctor` (without `--online`) works offline and checks config presence, ffprobe,
and state path. `doctor --online` calls `debug_token` when app credentials are
present and reports expiry warnings; an invalid or expired token (or Graph error
`190` during publishing) means rerun `auth-url` / `auth-exchange`.

## Validate before publishing

```bash
.venv/bin/python instagram-publisher/publish.py validate \
  --video output/my-reel.mp4 \
  --caption "My caption #reels" \
  --cover work/my-reel/thumbnails/instagram_cover.jpg
```

`validate` checks the local file with ffprobe and MP4 box inspection:

- MP4/MOV container, H.264 or HEVC video, `yuv420p` (4:2:0), progressive scan,
  23–60 FPS, 3 s–15 min, ≤ 300 MB, width ≤ 1920, aspect ratio 0.01–10 (9:16
  recommended), video bitrate ≤ 25 Mbps.
- AAC mono/stereo audio, sample rate ≤ 48 kHz; warns if audio bitrate exceeds
  Meta's 128 kbps sample recommendation.
- `moov` before `mdat` (faststart) is required; an `elst` edit list or
  unverifiable closed-GOP is reported as a warning. Use `--strict` to treat
  warnings as errors when preparing a file for a strict upload.
- Caption limits: ≤ 2,200 characters, ≤ 30 hashtags, ≤ 20 `@mentions`.
- Optional JPEG cover: ≤ 8 MB, RGB/grayscale JPEG, warns on non-sRGB ICC
  profiles.

You can also pass `--caption-file PATH` or `--metadata work/<slug>/metadata.json`
(expects a `caption` string and, if present, `"platform": "instagram"`).

## Publish

Always preview first. `--dry-run` validates everything and prints the plan
without calling Meta or creating/writing the ledger:

```bash
.venv/bin/python instagram-publisher/publish.py publish \
  --video output/my-reel.mp4 \
  --metadata work/my-reel/metadata.json \
  --cover work/my-reel/thumbnails/instagram_cover.jpg \
  --dry-run
```

Then publish (explicit manual action):

```bash
.venv/bin/python instagram-publisher/publish.py publish \
  --video output/my-reel.mp4 \
  --metadata work/my-reel/metadata.json \
  --cover work/my-reel/thumbnails/instagram_cover.jpg
```

Useful options:

- `--caption TEXT` or `--caption-file PATH` instead of `--metadata`.
- `--cover URL` validates a local JPEG; the API receives a cover via
  `--cover-url https://...` (public JPEG) or `--thumb-offset MILLISECONDS`.
- `--share-to-feed` / `--no-share-to-feed` (API default if omitted).
- `--poll-interval 60` and `--max-poll-seconds 300` (defaults match Meta's
  once-per-minute, 5-minute guidance).
- `--upload-retries 3`, `--strict`, `--ledger PATH`, `--env-file PATH`,
  `--ffprobe PATH`.

`is_ai_generated=false` is always sent at container creation for these
code-made videos. It is not configurable and must not be set to `true` unless
the workspace rule is explicitly changed.

### Resume after interruption or timeout

Every stage is persisted in a SQLite ledger keyed by the video's SHA-256 hash
(`instagram-publisher/state/uploads.sqlite3` by default):

`NEW` → `CONTAINER_CREATED` → `FILE_UPLOADED` → `PROCESSING` →
`READY_TO_PUBLISH` → `PUBLISHED` (or `FAILED`).

Rerun `publish` with the same file, or use `resume` (which reuses the stored
caption):

```bash
.venv/bin/python instagram-publisher/publish.py resume \
  --video output/my-reel.mp4
```

Safety behaviour:

- The container ID and upload URI are saved immediately after creation. A
  restart queries the existing container instead of creating another one.
- Partial binary uploads resume from
  `video_status.uploading_phase.bytes_transfered` using the `offset` header.
- Container status is polled with a bounded wait. If still `IN_PROGRESS`, the
  command exits with code `2` and leaves state `PROCESSING` for `resume`.
- Before publishing, the container status is checked again and
  `content_publishing_limit` is queried. If quota is exhausted, publishing stops
  and state remains `READY_TO_PUBLISH`.
- `media_publish` is never blindly retried. If the request times out or is
  unconfirmed, the container status is checked; if already `PUBLISHED`, success
  is recorded without a second publish. Otherwise state stays
  `READY_TO_PUBLISH` and `resume` re-checks before retrying.
- Container `ERROR` or `EXPIRED` marks the attempt `FAILED`. Inspect the error,
  then rerun with `--retry-failed` to create a fresh container (attempt history
  is preserved).
- Error `190` reports re-authentication steps; Business Use Case rate-limit
  error `80002` stops rather than hammering the API. Transient Graph/network
  errors use bounded exponential backoff.
- Tokens and secrets are redacted from errors, ledger responses, and JSON
  output.

### Status and history

```bash
.venv/bin/python instagram-publisher/publish.py status \
  --video output/my-reel.mp4

.venv/bin/python instagram-publisher/publish.py status \
  --video output/my-reel.mp4 --check-api

.venv/bin/python instagram-publisher/publish.py list
```

`status` shows the local ledger record and attempt history. `--check-api` also
queries Meta for the container's current status. `list` shows all recorded
uploads.

## Exit codes

- `0` — success (published, already published, validation/dry-run OK, doctor OK).
- `1` — validation/config/API failure (JSON `{"ok": false, "error": ...}`).
- `2` — publish pending (container still processing after bounded wait; resume later).

## Tests

```bash
.venv/bin/python -m pytest instagram-publisher/tests -q
```

Tests use fake HTTP sessions/clients and do not call Meta. Real end-to-end
verification requires Meta app credentials and a connected Instagram
Professional account; run the checklist in the source guide (Section 9) once
credentials are available.

## Troubleshooting

- **Missing credentials:** run `doctor`; copy `.env.example` and fill keys, or
  run `auth-url` / `auth-exchange`.
- **Token invalid/expired (code 190):** rerun OAuth setup and update `.env`.
- **Rate limit (code 80002):** stop and retry later; do not loop requests.
- **Quota reached:** wait for the rolling publishing window to reset.
- **Container `ERROR` / `EXPIRED`:** inspect the stored error, fix the cause,
  then `publish --retry-failed` or `resume --retry-failed`.
- **Rejected media:** try `--strict` to see warnings as failures; ensure H.264
  `yuv420p`, AAC, `+faststart`, no edit lists, and closed GOP.
- **Different token needed for binary upload:** set `META_UPLOAD_ACCESS_TOKEN`
  (container/publish still use the Page token).
- **Legacy public-URL uploader:** `scripts/instagram_upload.py` remains for
  Instagram Login/public-URL flows only; it is not used by this direct local
  upload path.
