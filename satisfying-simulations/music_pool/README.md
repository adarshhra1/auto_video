# Music pool

No-copyright songs for satisfying videos. Max **100 stored** tracks.
**Reuse is allowed**: the same song can be assigned to many videos, and
assignment/rendering never consumes it. Usage is accounted **only on an
upload receipt** (YouTube, Instagram later): `upload_count` increments
once per uploaded video, with `last_uploaded_at` and
`uploaded_video_ids` in the ledger.

Downloading beyond 100 replaces an already-uploaded track (least
recently uploaded first, then most used; never a never-uploaded track,
never one assigned to a pending video). If all 100 are never-uploaded,
fetching stops and surfaces why. Adarsh's dashboard **Delete used**
button (`music_pool.delete_used()`) still exists; there is no CLI for
it on purpose.

## Calm -> chaos segments

Each track carries a per-second `intensity_curve` (RMS + spectral flux
+ bass, normalised 0..1) and `onset_density_curve`. At assignment the
best segment is chosen: low intensity/onset density for the first
~11-16 s, then a sharp drop into high intensity (scorer in
`src/sse/music.py: score_segments`). The spec records
`start_offset_s`, `drop_time_s`, `calm_score`, `chaos_score`,
`intensity_ratio`, `segment_score`; the sword runs at
`calm_multiplier` (0.65x) before the drop and `chaos_multiplier`
(1.4x) after it, composed with the beat pulse. Dashboard drawer shows
the mini intensity curve + drop marker and offers **Re-roll song** /
**Re-roll segment**; Music tab shows per-track upload count and best
segment, and can apply segments to awaiting-review/stale videos
(uploaded/rejected untouched, decisions kept). Tracks downloaded
before profiles existed are re-analysed lazily on assignment/dashboard
actions (`ensure_profile`).

## Files

- `../music_pool.py` -- the module (import from review_server / runner)
- `ledger.json` -- pool state: `tracks`, `deleted_history` (tombstones so a
  deleted/replaced song is never re-downloaded), `fetch_log` (seed per fetch)
- `*.mp3` -- downloaded audio; `file_path` in the ledger is relative to the
  satisfying-simulations root, e.g. `music_pool/ncs_skyhigh.mp3`

Track fields: `track_id, title, artist, source, source_url, credit_text,
licence, file_path, sha256, bpm, beat_times, duration_s, status
(available|assigned|used, derived), assigned_video, assigned_videos,
upload_count, last_uploaded_at, uploaded_video_ids, downloaded_at,
used_at, genre, intensity_curve, onset_density_curve, profile_version,
analysis_method`.

## Use

```python
import music_pool
music_pool.fetch_tracks(n=10)                 # one batch toward 100, partial ok
track = music_pool.assign_random(video_id)    # reuse ok; None if pool empty
track = music_pool.reroll(video_id)           # swap for a different song
music_pool.mark_used(video_id)                # upload receipt only; idempotent
music_pool.release(video_id)                  # drop pending assignment
music_pool.ensure_profile(track_id)           # lazy intensity analysis
music_pool.pool_status()                      # counts + tracks for dashboard
music_pool.import_manual_pack("~/Downloads/streambeats-pack")
music_pool.delete_used()                      # DASHBOARD BUTTON ONLY
```

CLI: `python music_pool.py status|fetch [--count 10] [--seed N]|assign VIDEO|release VIDEO|used VIDEO [--track-id ID]|reroll VIDEO|profile TRACK_ID [--force]|import-pack FOLDER`
(all output JSON; `--pool-dir` / `$MUSIC_POOL_DIR` overrides the pool dir).

## Sources and credit

- **NCS (primary)** -- genre listings `ncs.io/free-music/<genre>/youtube`
  (house, phonk, dubstep, trap, garage, trance) + `ncs.io/free-music` for
  Drum & Bass etc. Track metadata/credit parsed from the track page JSON-LD
  and credit block. Downloads use the site's own
  `ncs.io/api/download/<slug>` endpoint with a cookie session (guest-check
  redirect) -- not the raw `audio.ncs.io` stream URL.
  **Daily allowance: 3 tracks/day signed out, 20/day signed in**
  (ncs.io/help). Fetch tops up toward 100 in batches of 10 respecting
  that allowance; partial batches are normal, fetch again tomorrow.
  Credit is the condition of free use: put `credit_text` in the video
  description; on Shorts/Reels also tag @nocopyrightsounds + #ncs.
- **Pixabay (fallback, best-effort)** -- track-page JSON-LD `contentUrl`, no
  API key. Pixabay often bot-walls scripts, so this may return errors and
  fetch stays partial. Licence: Pixabay Content License.
- **StreamBeats (manual)** -- download a pack yourself, then
  `import-pack <folder>`. Copies files, never deletes the source. Verify
  current terms at streambeats.com.

No YouTube ripping, ever. Rate limit ~1 request/second, dedupe by track_id
and sha256 against all history including deleted tombstones.

## Beat + intensity analysis

`analyse_beats(path) -> {bpm, beat_times, duration_s, method,
intensity_curve, onset_density_curve, profile_version}` uses librosa
if installed, else ffmpeg decode + onset-envelope autocorrelation
in-module (numpy if present). `bpm`/`beat_times`/curves are stored per
track at fetch time so segment selection and sword sync need no
re-analysis.

Install (in the repo .venv): `pip install -r requirements.txt`
(librosa is listed there; the fallback works without it if install fails.)
