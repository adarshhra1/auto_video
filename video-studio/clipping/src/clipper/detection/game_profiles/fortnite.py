"""Fortnite profile scaffold (generic-only, no unvalidated detector)."""
from __future__ import annotations

from clipper.detection.game_profiles.generic import make_profile

PROFILE = make_profile(
    "Fortnite", "fortnite", "fortnite-scaffold-v1",
    [
        "elimination notifications",
        "Victory Royale/end-match UI",
        "storm/zone phase changes",
        "down/reboot/placement notifications when reliably visible",
    ],
    ["elimination_notification", "victory_royale", "storm_phase", "placement_notification"],
)
