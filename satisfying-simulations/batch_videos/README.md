# Batch videos — N simulation videos per batch (setup 2026-12-23, NOT yet run)

Adarsh's spec: when he asks for a batch, agents make **N videos** and
upload them to **YouTube + Instagram (@twoballloop)**. **N is set by
Adarsh per request — never assume a number; if he did not give one,
ask.** Start from the JSON of the last video made, make N single
changes to it, each change = one new JSON = one video. The next batch
seeds from the last variant made. **Agents do not check/watch the
videos** — no visual QA, no contact sheets, no payoff judgement.
Create JSON + assets, run the pipeline, technical success checks only.
Adarsh checks the result himself.

**First-run gate: do not execute a batch until Adarsh explicitly says
go.** Setup was completed 2026-12-23 without running it.

## How a batch runs (agent with Mac shell, or Adarsh)

```bash
cd /Users/adarsh/Everything/auto_videos/satisfying-simulations

# 0. Top up batch_videos/caption_bank.md to >=N Ready stories
#    (search for engaging short random stories, unrelated to videos).
# 1. Plan: N variant JSONs + captions + manifest, all validated.
../.venv/bin/python batch_videos/runner.py plan --date YYYY-MM-DD --count N
# 2. Execute: render all N, upload ONLY approved ones (review gate
#    below). Resumable; re-run to continue.
../.venv/bin/python batch_videos/runner.py run --date YYYY-MM-DD --count N --execute
# 3. Report manifest summary only (counts, links, failures).
../.venv/bin/python batch_videos/runner.py status --date YYYY-MM-DD
# 4. Cleanup already-uploaded variants from an older batch. MANUAL
#    ONLY: only Adarsh deletes stuff (2026-12-23); agents run this
#    only on his explicit instruction. --dry-run deletes nothing.
../.venv/bin/python batch_videos/runner.py cleanup --date YYYY-MM-DD [--dry-run]
```

`--count` is required on `plan` and `run` (no default). `run
--execute` refuses if `--count` does not match the planned manifest.

Muse (this VM) has **no shell on the Mac**: it can plan/write JSONs
and captions via file access and verify uploads in Studio/Chrome, but
render+upload commands must run on the Mac (Adarsh or an agent with
Mac shell). Do not claim a batch ran without manifest receipts.

## Review gate — Adarsh decides what uploads (2026-12-23)

Adarsh might not want every video uploaded. Every rendered variant
starts `awaiting_review` (manifest + registry). `run --execute`
renders all N but uploads **only `approved`** variants;
`awaiting_review` / `rejected` / `revise_requested` are skipped and
reported (`upload_gate: skipped_<decision>` in the manifest).
`--upload-all` overrides the gate and is used **only** when Adarsh
explicitly says upload all.

How Adarsh decides — simplest first:
1. **Interactive review page (primary):** double-click
   `satisfying-simulations/start-review.command`, or run
   `../.venv/bin/python review_server.py` from
   `satisfying-simulations/`, then open http://127.0.0.1:8766.
   Watch each video in the page, click Approve / Reject, or type a
   comment and click Request revision; bulk approve/reject via
   checkboxes on awaiting videos; filter by decision. Decisions
   save immediately through the same code path as the CLI
   (registry.json + review.md/review.html regenerated + batch
   manifests mirrored). Stdlib-only server, binds 127.0.0.1 only,
   no auth (localhost only — never expose the port), never
   renders/uploads. Delete button per video (confirm dialog; deletes
   MP4 + run folder, spec JSON only if its checkbox is ticked;
   uploaded entries stay as tombstones with links) plus Delete all
   rejected. Muse cannot start it (no Mac shell);
   Adarsh or a Mac-shell agent runs the one command. If the
   .command file is not executable: `chmod +x start-review.command`.
2. Tell any agent in chat: `approve X, reject Y, revise Z: <comment>`.
   The agent records it verbatim via the CLI below.
3. Static fallback: `satisfying-simulations/review.md` /
   `review.html`, regenerated on every decision/sync.
4. CLI (from `satisfying-simulations/`):

```bash
../.venv/bin/python review.py list                 # awaiting review
../.venv/bin/python review.py approve NAME [NAME...]
../.venv/bin/python review.py reject NAME [NAME...] [--comment "..."]
../.venv/bin/python review.py revise NAME --comment "what to change"
../.venv/bin/python review.py show NAME
../.venv/bin/python review.py revisions            # next-run queue
```

State per video (registry + batch manifest): `decision`
(awaiting_review|approved|rejected|revise_requested), `comment`
(his words verbatim), `decided_at`, `revision_of` / `revised_by`,
`revision_count`, `superseded`, plus the agent's `interpretation`
and `fields_changed` on revisions. Decisions mirror into batch
manifests automatically.

### Revision loop (next agent run, before any new batch)

1. `review.py revisions` — every `revise_requested` video + comment.
2. For each: copy its spec JSON to a **new** spec (never edit the
   old), apply the comment as spec-field changes, validate, keep
   invariants (1 ball dead centre, sensor-only blade splits into
   two, no text). **Ambiguous or impossible comment: ask Adarsh,
   do not guess.**
3. Render the revised video, then record it:
   `review.py create-revision OLD --new-name NEW --spec-path ... --rendered-mp4 ... --interpretation "..." --fields-changed a,b`
   Revised entry starts `awaiting_review` linked `revision_of=OLD`;
   OLD is marked superseded, never uploaded.
4. Cleanup: MANUAL ONLY — only Adarsh deletes stuff (2026-12-23).
   Rejected/superseded and both-platforms-uploaded run folders are
   cleanup-eligible when he himself triggers it (spec JSON +
   comment/receipt kept); awaiting_review and
   approved-pending-upload are never cleaned. Nothing auto-deletes.

Seeded 2026-12-23: 31 awaiting_review, 2 approved (the two already
uploaded: wide-scatter-003-4x-v2 on YouTube, approved for Instagram;
unknown-spec Instagram reel). No other decisions invented. Later that
day Adarsh had all pre-2026-12-23 artifacts deleted (specs, runs,
outputs); registry now holds only the two uploaded tombstones
(files_deleted, links kept).


## Seed roll-forward

- Initial seed: `specs/seed.json` — copy of the
  astrolabe-wide-scatter-003-4x-v2 spec (last video made/uploaded
  before this pipeline, YouTube XwM9pkQGveI), preserved when all
  pre-2026-12-23 specs/runs/outputs were deleted at Adarsh's request
  on 2026-12-23. `specs/approved/` starts empty; new approved specs
  land there.
- After an execute run, `batch_videos/last_seed.json` points at the
  last variant's spec; the next `plan` uses it automatically.
- Variants branch from the seed (one change each), they do not stack.

## Mutation catalog (variants.py, deterministic per seed+date+count)

Sword speed slower/mid (multiplier in (1,4]), split bounce strong/soft
(ball launch speed; initial velocity stays zero), non-linear sword
motion (sine, multi-sine, pulse, chirp, ramp up, ramp down), gravity
rotor sword (mild/strong), ball gravity heavy/light, ball restitution,
slippery chamber, palette rotate, ember palette, asset detail dial,
asset detail shards. The catalog has 20 mutations; `--count` below
that takes the first N. Above that, the catalog cycles: cycle 2, 3,
... reuse mutations with the sword-speed multiplier scaled (x0.92 per
extra cycle, or x1.08 near the floor, clamped to validator bounds),
slugs get `-r2`, `-r3` suffixes, so variants stay unique and valid at
any N. Agent-invented ideas: append `Mutation(...)` to `EXTRA_IDEAS`
in `variants.py` (extras run first, then the catalog); idea must map
to a real spec field and keep invariants: exactly 1 tiny ball from
dead centre (540,960), blade sensor-only splits into two on touch and
passes through, no on-screen text, measured-fill burst. Every variant
is validated with `sse.validation.spec` at plan time; plan refuses
invalid specs and caption banks with fewer than N Ready stories.

## Captions and titles

Story directly, no "fun fact" label, hashtags after. YouTube
description = story + `#Shorts #satisfying #oddlysatisfying #physics
#simulation #loop #asmr #history`; Instagram caption = story +
`#satisfying #oddlysatisfying #physics #simulation #loop #reels #asmr
#history`. Title = mutation hook + `#Shorts`. Stories are consumed
from `caption_bank.md` Ready list, never reused, moved to Used after
successful YouTube upload. Bank held 40 Ready at setup (14 + 26
top-up on 2026-12-23): **top up to >=N before every batch**.

## Uploads

- YouTube automated approved batch (2026-12-24):
  `../.venv/bin/python auto_upload_youtube.py --dry-run` lists every
  approved, rendered, YouTube-pending video (current approved titles
  and caption files, PUBLIC by default); run without `--dry-run` to
  upload them all (`--limit N` / `--only NAME` optional). It marks a
  video uploaded ONLY after exit 0 plus a verified JSON receipt
  (`ok=true`, accepted state, non-empty `video_id`), writing the
  receipt to both the batch manifest and `registry.json` (+
  registry/review pages) so the website shows it Uploaded without a
  click. `uploadLimitExceeded`/quota, auth and network failures stop
  cleanly without marking the video uploaded and leave it pending;
  rerun next day to resume. Pending/ambiguous sessions use the
  uploader's `resume` (never blind duplicate publish). Rejected,
  awaiting-review, stale, already-uploaded and cleaned entries are
  skipped. Never deletes files. Exit 0 = all selected verified;
  1 = per-video failure; 2 = stopped early (quota/auth/network).
- YouTube: `youtube-uploader/publish.py publish --profile twoballloop`,
  public by default (never private unless Adarsh asks), ledger
  prevents duplicate bytes. Live and verified 2026-12-23; OAuth app
  In production, production token saved.
- Instagram: `instagram-publisher/publish.py publish --profile
  twoballloop --video ... --caption-file ...`, `is_ai_generated=false`
  hardcoded. **Blocked at setup:** Meta app/OAuth not finished
  (`instagram-publisher/profiles/twoballloop.env` missing; developer
  registration hit Meta device-trust check, retry scheduled
  2026-12-23 13:30 IST). Runner records `blocked_meta_oauth` per
  variant and continues; re-running execute after OAuth completes
  uploads only the missing Instagram posts.

## Post-upload cleanup (MANUAL ONLY — only Adarsh deletes stuff)

**Deletion rule (Adarsh, 2026-12-23): only Adarsh deletes stuff.**
Agents must never delete or trash files in `auto_videos` on their
own — no automatic post-upload cleanup, no tidying, no removing
old runs/specs/outputs. Deletion happens only by Adarsh himself
(control-panel Delete/Cleanup buttons) or on his explicit
instruction naming exactly what to delete. This supersedes the
earlier same-day automatic post-upload cleanup rule.

When Adarsh does trigger cleanup, it clears out everything
generated from running that video's JSON, standalone via
`cleanup --date YYYY-MM-DD` (`--dry-run` lists what would be
deleted and sizes, deletes nothing), via `run --cleanup`, or via
the control-panel Cleanup/Delete buttons. `run --execute` deletes
nothing by default.

Trigger: **only** when BOTH YouTube and Instagram are `done` in the
batch manifest **with receipt IDs/links recorded** (runner parses
uploader stdout into `youtube.video_id/url` and
`instagram.media_id/url`). If either upload is pending, failed, or
`blocked_meta_oauth`, or a receipt is missing, cleanup deletes
nothing — the final MP4 and everything needed to resume stay.

Delete (that variant only):
- Whole run folder `runs/<date>_<video_id>/`: baked frames/events
  (`baked/`, `events.jsonl`), audio maps, preview and video-only
  exports, **final MP4**, seed-search files, qa reports, run
  manifest/spec copies.
- Its caption files `batches/<date>/captions/<video_id>.*.txt`.

Keep:
- Spec JSON `batches/<date>/specs/<video_id>.json` (seed lineage /
  mutation history; `last_seed.json` keeps pointing at it).
- Batch manifest entry: mutation, caption story, YouTube/Instagram
  IDs and links, `cleanup.cleaned_at` + `cleanup.bytes_freed`.
- Caption-bank Used entry; YouTube/Instagram upload ledgers
  (SHA-256 duplicate prevention survives cleanup).

Safety: only the variant's own run folder (name-checked, resolved
inside `runs/`, refused if a symlink or if the recorded `run_dir` /
`video_path` points elsewhere) and its caption files are deletable;
symlinks inside are unlinked, never followed. Idempotent:
already-cleaned variants report `already_cleaned`. `status` shows
per-variant cleanup state and `cleaned X/N (bytes freed)`.

Pre-pipeline runs: all trashed 2026-12-23 at Adarsh's request
(pre-12-23 cleanup, including spec JSONs). One JSON is enough:
`specs/seed.json` plus the recovered wide-scatter spec are kept;
the other 21 spec JSONs remain in Trash, unrecovered by his
choice — do not recover them. The two uploaded posts remain
online as registry tombstones (files_deleted). Instagram upload
of wide-scatter-003-4x-v2 would now need a re-render from the seed.

## Failure / resume

Manifest `batch_videos/batches/<date>/manifest.json` is the source of
truth, updated after every step. Render failure (incl. seed-search
finding no valid seed) marks that variant failed and the batch
continues; fix by adjusting that variant's `seed`/mutation and
re-running execute. Never blindly re-publish: YouTube/Instagram
ledgers dedupe by SHA-256, runner skips `done` steps.

## Scheduling (enable later, not enabled at setup)

Suggested agent prompt (Adarsh sets N each time):

> First process revisions: run review.py revisions in
> satisfying-simulations/, apply each comment to a new spec JSON,
> render, record with review.py create-revision (ask Adarsh if a
> comment is ambiguous). Then run a batch of N simulation videos in
> /Users/adarsh/Everything/auto_videos: read
> satisfying-simulations/batch_videos/README.md, top caption_bank.md
> up to >=N Ready stories (search for engaging short random stories,
> never reuse), plan with --count N, execute it (only approved
> videos upload; never --upload-all unless Adarsh said upload all),
> do not watch or QC any video, report counts, review decisions
> awaiting, YouTube/Instagram links from the manifest, and failures
> with their manifest status.

Render time per video is minutes-scale (seed search + bake + render +
export); large batches are long — run as background work and report
when the manifest settles, do not block chat on it.

## Video registry (cross-batch source of truth)

`satisfying-simulations/registry.json` (+ generated `registry.md`,
script `satisfying-simulations/registry.py`) tracks every spec JSON,
rendered final MP4, YouTube/Instagram upload status and receipt,
caption story, and cleaned flag — including pre-pipeline history.
The batch manifest is per-batch detail; uploader ledgers prevent
duplicate bytes. Check the registry before uploading anything old.
It also carries each video's review decision/comment (see Review
gate above; `review.py` is the decision CLI, `review.md`/`review.html`
the generated review page). After every upload or cleanup, update it:

```bash
cd /Users/adarsh/Everything/auto_videos/satisfying-simulations
../.venv/bin/python registry.py sync
../.venv/bin/python registry.py status
../.venv/bin/python registry.py mark-uploaded --spec NAME --platform youtube|instagram --id ID [--url URL] [--caption STORY]
../.venv/bin/python registry.py mark-cleaned --spec NAME
```

`sync` scans specs/runs/outputs/batch manifests and merges without
ever downgrading a recorded upload receipt.

## Control panel workflow (2026-12-23)

Agent only creates the JSON: `runner.py plan --count N` + `registry.py
sync`. Adarsh does the rest in the page (`start-review.command` or
`review_server.py` -> http://127.0.0.1:8766): sections JSONs awaiting
render (Render / Render all), Awaiting review (play, approve/reject/
revise/delete), Approved awaiting upload (edit title/caption, Upload
YouTube/Instagram/both — upload click = approval), Uploaded (links,
Cleanup), Rejected/superseded (delete/cleanup, Delete all rejected).
Render/upload run as one-at-a-time background jobs with status/log
polling, invoking runner `--only/--render-only/--platform` or the
uploader CLIs; registry syncs after each job. Instagram buttons are
disabled with reason until Meta OAuth profile exists. CLI/chat still
work for every step.

### Panel redesign + render-failure fix (2026-12-23)

Pipeline header (JSON → Review → Upload → Done, click to filter),
search, sort, prominent primary action per card, secondary actions
under More actions, keyboard `a` approve / `r` reject on a focused
card. Full control from the JSON onwards, per card: edit parameters
(sword/bounce multipliers, gravity, motion profile, restitution/
friction, palette/background, asset detail, duration — validated),
view/edit raw JSON (validated, video_id fixed), duplicate JSON,
create next variant (mutation select), mark as seed, title/caption,
next story from bank, hashtags, render/re-render, cancel queued
job, per-card job log, approve/reject/revise, upload options
(privacy public default, made-for-kids, notify subscribers),
cleanup/delete (Adarsh only).

### Studio dashboard (2026-12-23)

`review_server.py` (logic/endpoints) + `review_ui.py` (inline CSS/JS,
system fonts, no external assets, 127.0.0.1 only). Start with
`../.venv/bin/python review_server.py --reload` (also enabled by
`start-review.command`). Python edits reload automatically when jobs are idle;
refresh http://127.0.0.1:8766 to see updates.

Sidebar views: Pipeline (stat cards JSONs/Rendering/Awaiting review/
Approved/Uploaded/Failed/Caption bank/Instagram, stage filter,
search `/`, sort, grid/list `g`, bulk actions per stage), Jobs Queue
(progress bars, logs, cancel queued, clear finished), Caption Bank
(ready/used, add story), Create JSONs (count is ALWAYS the total created; selected mutations
are a pool cycled in order, none selected = full catalog pool;
combine toggle applies all selected mutations to each JSON; live
preview e.g. "Will create 8 JSONs: ... x2 cycles"; JSONs only,
never renders/uploads), Activity
(decisions/uploads/batches/jobs), Settings (default privacy/
platform/layout/sort/made-for-kids/notify saved to
`dashboard_settings.json`, Instagram OAuth status + seed changer),
System & Seed (health, batch history). Card **Details** (or `d`)
opens a drawer with the full card: player, stage timeline, metrics
when recorded, parameter form, raw JSON, duplicate/next variant/
seed, title/caption/story/hashtags, render/cancel, approve/reject/
revise, upload YT/IG/both + options, links, delete/cleanup
(confirm, Adarsh only), job log, copyable paths/spec SHA/dates.
`?` opens keyboard shortcuts. Toasts replace alerts; confirm()
still guards upload/delete. New endpoints: `GET /api/stats`,
`GET /api/activity`, `GET|POST /api/settings`,
`POST /api/create-jsons` (validated; argv-only jobs).

Render failure root cause 2026-12-23: sword-slower variant payoff
landed 16.49s vs target window 17.5–22.5s, so seed search rejected
all 40 candidates and build stopped before bake; runner saved only
stderr (empty — pipeline prints to stdout), so the page showed no
reason. Fixes: seed search soft fallback (best safe candidate when
only payoff-timing/score miss; never escapes/safety/invalid),
runner records error + stdout/stderr tails + returncode, registry
carries render status/error, panel shows red render-failed badge +
reason + Retry render, Jobs header shows failure reason.

**No fixed payoff time (Adarsh, 2026-12-23):** payoff/burst happens
whenever the fill-ratio threshold is reached, early or late. Specs carry
no `payoff_seconds` window and no `payoff_timing_impact` scoring weight;
seed search never rejects or scores payoff timing (legacy fields are
ignored if present). Remaining scoring weights are renormalized to 1.0,
min quality score stays 75. Duration/export range remains only as a
video-length sanity bound.

## Music in batches (2026-12-23)

`plan` assigns one music-pool track per JSON by default (dashboard
setting `music_enabled_default`; `--no-music` skips), auto-fetching
first if the pool is short (cap 10 active; NCS signed-out allowance
3/day makes partial fetches normal). Manifest variants carry
`music_track_id`, `music{enabled,title,artist,source,bpm,
credit_text,reason}` and `music_reason`; caption files carry the
exact credit after story + hashtags. A variant with no track is
planned `music.enabled=false` with the pending reason — fetch in
the dashboard Music tab, then re-roll/toggle music on in its
drawer. `run --execute` marks the track used only after a YouTube
receipt (video_id/url) is recorded, and releases tracks of
rejected variants. Used songs are deleted only by Adarsh's
dashboard **Delete used songs** button, never by the runner.
