"""Game profile registry loader. Verifies honest status for the five initial games."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from clipper.detection.game_profiles import (
    cs2,
    fortnite,
    generic,
    league_of_legends,
    minecraft,
    valorant,
)
from clipper.detection.game_profiles.base import GameProfile

PROFILE_MODULES: dict[str, GameProfile] = {
    "cs2": cs2.PROFILE,
    "valorant": valorant.PROFILE,
    "fortnite": fortnite.PROFILE,
    "league_of_legends": league_of_legends.PROFILE,
    "minecraft": minecraft.PROFILE,
}
GENERIC = generic.GenericProfile()
INITIAL_GAMES = ["Counter-Strike 2", "VALORANT", "Fortnite", "League of Legends", "Minecraft"]


class ProfileRegistry:
    def __init__(self, registry_path: Path | None = None):
        self.registry_path = registry_path
        self.registry: list[dict[str, Any]] = []
        if registry_path and registry_path.exists():
            data = yaml.safe_load(registry_path.read_text()) or {}
            self.registry = data.get("games", [])
        self.by_slug = dict(PROFILE_MODULES)

    def get(self, game_name: str | None) -> GameProfile:
        if not game_name:
            return GENERIC
        lowered = game_name.strip().lower()
        for slug, profile in self.by_slug.items():
            if profile.game.lower() == lowered or slug == lowered:
                return profile
        return GENERIC

    def get_by_slug(self, slug: str) -> GameProfile:
        return self.by_slug.get(slug, GENERIC)

    def status_report(self) -> list[dict[str, Any]]:
        rows = []
        for slug, profile in self.by_slug.items():
            reg = next((r for r in self.registry if r.get("slug") == slug), None)
            rows.append({
                "slug": slug,
                "game": profile.game,
                "profile_status": profile.status,
                "registry_status": reg.get("status") if reg else "missing",
                "reason": profile.reason,
                "validated_detectors": 0,
                "generic_fallback": "generic",
            })
        return rows

    def validate_registry(self) -> list[str]:
        errors = []
        names = {r.get("name") for r in self.registry}
        for name in INITIAL_GAMES:
            if name not in names:
                errors.append(f"missing game registry entry: {name}")
        for row in self.registry:
            slug = row.get("slug")
            if slug not in self.by_slug:
                errors.append(f"registry slug has no profile module: {slug}")
            elif row.get("status") == "validated" and self.by_slug[slug].status != "validated":
                errors.append(f"{slug}: registry claims validated but profile has no validated detector")
        return errors
