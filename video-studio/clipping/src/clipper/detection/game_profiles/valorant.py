"""VALORANT profile scaffold (generic-only, no unvalidated detector)."""
from __future__ import annotations

from clipper.detection.game_profiles.generic import make_profile

PROFILE = make_profile(
    "VALORANT", "valorant", "valorant-scaffold-v1",
    [
        "kill-feed bursts",
        "round-result banners",
        "spike plant/defuse indicators",
        "scoreboard/round-state changes",
        "validated multi-kill/ace UI signals",
    ],
    ["kill_feed", "round_result", "spike_indicator", "scoreboard", "multi_kill_banner"],
)
