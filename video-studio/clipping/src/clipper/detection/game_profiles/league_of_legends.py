"""League of Legends profile scaffold (generic-only, no unvalidated detector)."""
from __future__ import annotations

from clipper.detection.game_profiles.generic import make_profile

PROFILE = make_profile(
    "League of Legends", "league_of_legends", "lol-scaffold-v1",
    [
        "kill announcements/multi-kill banners",
        "objective notifications (dragon/baron/turret)",
        "scoreboard deltas",
        "nexus/end-game state",
        "team-fight activity with visible HUD evidence",
    ],
    ["kill_banner", "multi_kill_banner", "objective_notification", "scoreboard", "end_game_state"],
)
