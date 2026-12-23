# Visual continuity rules

- A visual element may leave only after its replacement is already visible or animating in.
- Every audio beat must have an active visual layer; never allow a blank canvas while narration continues.
- Use one continuous background/texture layer and overlap scene transitions by at least 0.25 seconds.
- Keep the primary subject centered by default. Use empty space only when it is intentionally reserved for a second subject, chart, caption, or motion path.
- Before rendering, sample the full timeline and fail the build if any sample has no visible visual element besides the background.
- Prefer layered motion: a subject, supporting evidence, a directional cue, and a small ambient movement should not all enter and leave at the same instant.
- Every animation selector must be scoped to its scene when the same class or
  visual role appears in more than one scene. Never animate `.card`, `.note`,
  `.arrow`, `.stamp`, or another repeated class globally across a multi-scene
  composition.
- Scene-relative timing is mandatory: an element in a scene beginning at `t=18`
  must not have its entrance animation scheduled at `t=0` or another scene's
  start. The pipeline audit rejects this class of stale animation.
- A handoff must have a defined order: incoming visual appears, attention lands,
  outgoing visual resolves or exits, then the next action begins. Do not stack a
  new animation on top of an unresolved prior action unless the overlap is the
  explicit visual idea.
- Screenshot review is mandatory before delivery. Inspect frame 0, every scene
  boundary, the midpoint, and the closing hold from the generated contact sheet
  or exported video. Do not deliver based only on HyperFrames, FFmpeg, or codec
  success; visual quality is a separate approval gate.
- Instagram captions use a dedicated lower caption lane `x=120..888`,
  `y=1460..1600`. Scene notes, arrows, evidence cards, characters, and charts
  must not occupy that lane. Captions are white text with a dark shadow and a
  translucent dark scrim behind the lane so they stay readable over paper and
  monitor plates; the active word is highlighted. Captions must never sit on top
  of the primary visual subject.
- Caption groups are exclusive: when a new spoken group starts, all previous
  groups must be hidden before the new group is shown. A previous caption may
  not remain faintly visible under the current words.
- The final frame gate must reject top/bottom black bands, near-blank frames,
  and any snapshot that does not visibly contain the intended composition.
- Thumbnail/cover review is a separate mandatory gate after video rendering.
  Generate the platform-specific assets from the final decoded MP4, then inspect
  the actual JPEGs—not only the source frame or command output. Reject clipped
  titles, literal escape sequences, more than three title lines, weak contrast,
  awkward crops, duplicated captions, faces/subjects hidden by overlays, and
  frames that do not communicate the video's hook at phone size.
- When a thumbnail fails, fix the generator inputs or treatment and regenerate
  until it passes both `.venv/bin/python scripts/thumbnail_qa.py` and visual
  inspection. The iCloud review folder is a delivery surface, so failed assets
  must never be copied there.
- HyperFrames overlap and occlusion findings are fatal by default. The only
  permitted exception is an explicitly marked full-frame scene handoff with
  `data-layout-allow-occlusion` on the scene plate itself. Never silence an
  overlap globally at the composition root.
