# Satisfying Simulations — Agent Rules

Read `PIPELINE.md` before building. Reference-only source spec:
`../Pipelines Instructions/Video Creation Guide/Satisfying Simulation Engine 43c090fc241181ff9276fd08c4df451c.md`
(gitignored; read only for detailed rule changes). This folder is the single
project for the genre.

1. **Spec first.** Copy `concept-spec.template.json` into `concepts/`, fill it,
   and run `validate_concept.py` until it passes. Do not code or render an
   invalid spec. Never copy a source's exact combination, wording, count or
   timing; list at least 3 changed surface elements and your own rule numbers.
2. **One engine, one spec per video.** Use `render_video.py --spec ...` with
   `simengine/`. No AI video models, Blender, stock footage or downloaded
   assets. Everything is drawn in code with Pillow/numpy; audio is synthesized
   from the event log with numpy.
3. **Repo-local tooling only.** Use `../.venv/bin/python` and the repo-local
   FFmpeg binaries. Never install into global/system Python.
4. **Determinism.** Fixed timestep, seeded RNG, seed logged in spec/report.
   Rerendering the same spec must be byte-identical on the same machine.
5. **Required evidence before calling a video done:** validator pass, preview
   (720x1280) contact sheet inspected visually, final 1080x1920 export,
   `verify_export.py` pass (codec/resolution/fps/faststart/full decode/
   loudness), deliberate cover frame, contact sheet inspected for blank frames
   or overlap, complete entry in `concepts-log.md`.
6. **Human approval before posting.** Never post automatically. Caption is
   original, short, at most 5 hashtags total. Add 48-hour metrics to the log
   only after posting with approval.
7. **Keep source readable.** One element/declaration/statement per line; no
   minified files.
8. **Honest status.** Log real evidence and any failure; a passing codec check
   is not visual approval.
