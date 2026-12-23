"""Generic fallback profile using only deterministic audio/visual/chat signals."""
from __future__ import annotations

from typing import Any

from clipper.detection.game_profiles.base import GameProfile


class GenericProfile(GameProfile):
    def __init__(self) -> None:
        super().__init__(
            game="Generic",
            slug="generic",
            version="generic-signals-v1",
            status="generic_only",
            reason="No game-specific detector; generic audio/visual/chat features only.",
            ui_elements=(),
            failure_modes=(
                "Generic motion/loudness is not semantic proof of kills, wins or humor",
                "Missing chat or audio degrades evidence coverage and is reported, not zeroed",
            ),
        )

    def detect_events(self, features: dict[str, Any], source_meta: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "game": "Generic",
            "profile_version": self.version,
            "status": "generic_only",
            "events": [],
            "unsupported_signals": [],
            "reason": "Generic numeric signals only; no semantic game events claimed",
        }


def make_profile(name: str, slug: str, version: str, hypotheses: list[str], ui_elements: list[str]) -> GameProfile:
    return GameProfile(
        game=name,
        slug=slug,
        version=version,
        status="generic_only",
        reason="Profile scaffold only: no validated game-specific detector on labelled fixtures",
        ui_elements=tuple(ui_elements),
        hypotheses=tuple(hypotheses),
        failure_modes=(
            "HUD language, UI scale, resolution, skins and overlays vary",
            "Generic motion/audio peaks are not labeled as game events without validated HUD evidence",
            "No OCR/model fixture validation has been recorded",
        ),
    )
