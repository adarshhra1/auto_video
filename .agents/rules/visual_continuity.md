# Visual continuity rules

- A visual element may leave only after its replacement is already visible or animating in.
- Every audio beat must have an active visual layer; never allow a blank canvas while narration continues.
- Use one continuous background/texture layer and overlap scene transitions by at least 0.25 seconds.
- Keep the primary subject centered by default. Use empty space only when it is intentionally reserved for a second subject, chart, caption, or motion path.
- Before rendering, sample the full timeline and fail the build if any sample has no visible visual element besides the background.
- Prefer layered motion: a subject, supporting evidence, a directional cue, and a small ambient movement should not all enter and leave at the same instant.
