"""Common game-profile interface. Unvalidated detectors are never claimed."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GameProfile:
    game: str
    slug: str
    version: str = "1.0.0"
    status: str = "generic_only"  # validated | generic_only | unsupported
    reason: str = "Generic audio/visual/chat signals only; no validated game-specific detector."
    supported_resolutions: tuple[str, ...] = ("1280x720", "1920x1080", "2560x1440")
    supported_layouts: tuple[str, ...] = ("blur_fit", "dual_view")
    hud_regions: dict[str, list[float]] = field(default_factory=dict)
    ui_elements: tuple[str, ...] = ()
    detection_rules: dict[str, Any] = field(default_factory=dict)
    model_identifiers: tuple[str, ...] = ()
    model_checksums: dict[str, str] = field(default_factory=dict)
    model_licences: dict[str, str] = field(default_factory=dict)
    class_labels: tuple[str, ...] = ()
    thresholds: dict[str, float] = field(default_factory=dict)
    calibration_dataset: str = "none"
    failure_modes: tuple[str, ...] = (
        "HUD scale/language/mod/overlay variations can invalidate template detectors",
    )
    validation_fixtures: tuple[str, ...] = ()
    validation_metrics: dict[str, float] = field(default_factory=dict)
    hypotheses: tuple[str, ...] = ()

    def describe(self) -> dict[str, Any]:
        return {
            "game": self.game,
            "slug": self.slug,
            "version": self.version,
            "status": self.status,
            "generic_fallback": "generic",
            "reason": self.reason,
            "supported_resolutions": list(self.supported_resolutions),
            "supported_layouts": list(self.supported_layouts),
            "hud_regions": self.hud_regions,
            "ui_elements": list(self.ui_elements),
            "detection_rules": self.detection_rules,
            "model_identifiers": list(self.model_identifiers),
            "model_checksums": self.model_checksums,
            "model_licences": self.model_licences,
            "class_labels": list(self.class_labels),
            "thresholds": self.thresholds,
            "calibration_dataset": self.calibration_dataset,
            "failure_modes": list(self.failure_modes),
            "validation_fixtures": list(self.validation_fixtures),
            "validation_metrics": self.validation_metrics,
            "hypotheses": list(self.hypotheses),
        }

    def detect_events(self, features: dict[str, Any], source_meta: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return structured event detections.

        No game-specific detector has been validated yet, so every specific
        profile returns zero claimed events with an explicit unsupported reason.
        Generic signals are handled by the generic pipeline instead.
        """
        return {
            "game": self.game,
            "profile_version": self.version,
            "status": self.status,
            "events": [],
            "unsupported_signals": list(self.ui_elements),
            "reason": self.reason if self.status != "validated" else "No fixture validated for this input",
        }
