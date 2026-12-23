"""Reference theme-module protocol for a Satisfying Simulation run.

Copy this into a run directory as ``theme.py`` (or name it in
``spec.simulation.renderer.theme_module``) AFTER completing Gate 1-2: the
module must paint deliberate, designed assets, never debug circles/primitives
alone. The renderer loads this module and calls ``Theme(spec, meta, events)``
then ``draw_frame(image, frame)`` for every baked frame.

Contract:
* ``image`` is an RGB ``PIL.Image.Image`` in logical 1080x1920 coordinates
  (or 720x1280 when preview=True; scale drawing by image.width / 1080).
* ``frame`` is one baked frame dict from ``baked/frames.jsonl.gz``:
  ``frame_index``, ``step_index``, ``time_s``, ``state``, ``entity_count``,
  ``fill_ratio``, ``blade_angle``, ``event_range``, and ``entities`` (each with
  ``id``, ``generation``, ``radius``, ``x``, ``y``, ``vx``, ``vy``, ``angle``).
* Do not advance physics, invent events, or move entities. Draw only what the
  bake/event log says. Blade is drawn behind balls; walls disappear only after
  the burst event in ``events``; no text overlays by default.
* Use ``events`` only to read event metadata (e.g. burst time, shard seeds
  derived deterministically from event data) -- never to fake motion.
"""
from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw


class Theme:
    def __init__(self, spec: dict[str, Any], meta: dict[str, Any], events: list[dict[str, Any]]) -> None:
        self.spec = spec
        self.meta = meta
        self.events = events
        self.burst_event = next((e for e in events if e.get("type") == "burst"), None)
        self.palette = spec["palette"]

    def draw_frame(self, image: Image.Image, frame: dict[str, Any]) -> None:
        scale = image.width / 1080.0
        draw = ImageDraw.Draw(image)
        # 1) background + designed chamber artwork
        draw.rectangle([0, 0, image.width, image.height], fill=self.spec["background"])
        # 2) blade behind balls (designed hilt/bevel/highlight layers)
        # 3) balls with generation-specific designed treatments
        # 4) burst shards only if the burst event has occurred
        # Replace this placeholder body with the run's Gate 2 asset system.
        raise NotImplementedError("Implement the run's designed Gate 2 visual assets here")
