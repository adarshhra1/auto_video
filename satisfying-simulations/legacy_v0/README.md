# legacy_v0 (archived)

This folder archives the previous non-compliant prototype kit that used a
custom NumPy physics implementation, sub-formats A–H with title/text overlays,
and `concepts/` + `outputs/`. It was superseded by the v2 setup in the parent
directory, which follows the authoritative Satisfying Simulation Engine
contract (Pymunk 7 sword-splitter default format A, sensor-only blade, queued
splits, measured fill burst, deterministic bake, event-driven audio, strict
validator, verified export, QA rubric).

Do not run or extend these files for new builds. They are preserved only so the
previous implementation and its decisions remain inspectable. Historical proof
outputs stay in `../outputs/`; old log entries stay in `../concepts-log.md`.

New pipeline entry points live one level up:

- `../check_env.py`
- `../validate_concept.py`
- `../pipeline.py`
- `../src/sse/`
- `../tests/`
- `../specs/templates/`
