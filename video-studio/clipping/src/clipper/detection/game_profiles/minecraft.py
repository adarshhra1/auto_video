"""Minecraft profile scaffold (generic-only, no unvalidated detector)."""
from __future__ import annotations

from clipper.detection.game_profiles.generic import make_profile

PROFILE = make_profile(
    "Minecraft", "minecraft", "minecraft-scaffold-v1",
    [
        "advancement toasts",
        "death screen",
        "boss bars/health transitions",
        "validated boss defeat/end-state indicators",
        "raid/major encounter cues",
    ],
    ["advancement_toast", "death_screen", "boss_bar", "boss_defeat", "raid_encounter"],
)
