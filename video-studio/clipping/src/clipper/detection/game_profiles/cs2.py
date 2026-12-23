"""Counter-Strike 2 profile scaffold (generic-only, no unvalidated detector)."""
from __future__ import annotations

from clipper.detection.game_profiles.generic import make_profile

PROFILE = make_profile(
    "Counter-Strike 2", "cs2", "cs2-scaffold-v1",
    [
        "kill-feed bursts",
        "round-end/result and MVP panels",
        "bomb plant/defuse indicators",
        "scoreboard/round-state changes",
        "clutch-context evidence when player-count/HUD state is visible",
    ],
    ["kill_feed", "round_end", "mvp_panel", "bomb_indicator", "scoreboard", "player_count"],
)
