"""Typed, fail-fast configuration and secret redaction."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RETIRED_KEYS = {"max_run_hours", "live_capture_max_hours", "vod_source_hours_per_run"}
DEFAULT_SECRET_ENV = (
    "TWITCH_CLIENT_ID",
    "TWITCH_CLIENT_SECRET",
    "TWITCH_USER_ACCESS_TOKEN",
    "TWITCH_USER_REFRESH_TOKEN",
    "TWITCH_USER_LOGIN",
)
SENSITIVE_PATTERNS = (
    "client_secret",
    "access_token",
    "refresh_token",
    "authorization",
    "cookie",
    "secret",
)


class ExportConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aspect_ratio: Literal["9:16"] = "9:16"
    width: Literal[1080] = 1080
    height: Literal[1920] = 1920
    pixel_aspect_ratio: Literal["1:1"] = "1:1"
    scan: Literal["progressive"] = "progressive"
    fps_mode: Literal["preserve_source_30_to_60_else_30"] = "preserve_source_30_to_60_else_30"
    max_fps: int = Field(default=60, ge=30, le=60)
    video_codec: Literal["h264"] = "h264"
    video_profile: Literal["high"] = "high"
    pixel_format: Literal["yuv420p"] = "yuv420p"
    color_space: Literal["bt709"] = "bt709"
    rate_control: Literal["vbr"] = "vbr"
    video_bitrate_30fps: str = "8M"
    video_bitrate_50_60fps: str = "12M"
    audio_codec: Literal["aac_lc"] = "aac_lc"
    audio_sample_rate: Literal[48000] = 48000
    audio_bitrate_stereo: str = "256k"
    audio_bitrate_mono: str = "128k"
    audio_loudness_target_lufs: float = Field(default=-14.0, ge=-24.0, le=-8.0)
    audio_true_peak_db: float = Field(default=-1.0, ge=-3.0, le=-0.5)
    container: Literal["mp4"] = "mp4"
    faststart: Literal[True] = True
    preferred_duration_seconds: tuple[int, int] = (20, 90)
    hard_max_duration_seconds: Literal[180] = 180
    captions: Literal["local_asr_only_if_confident"] = "local_asr_only_if_confident"
    add_background_music: Literal[False] = False
    watermark: Literal[False] = False
    review_safe_zone_overlay: bool = True

    @field_validator("preferred_duration_seconds")
    @classmethod
    def _preferred(cls, value: tuple[int, int]) -> tuple[int, int]:
        low, high = value
        if not (1 <= low <= high <= 180):
            raise ValueError("preferred_duration_seconds must be ascending within 1..180")
        return value


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str = "Asia/Kolkata"
    trigger_mode: Literal["manual"] = "manual"
    platforms: list[Literal["twitch"]] = Field(default_factory=lambda: ["twitch"])
    max_live_run_hours: float = Field(default=2.0, gt=0.0, le=2.0)
    max_candidates_total: int = Field(default=100, ge=1, le=100)
    vod_lookback_hours: int = Field(default=24, ge=1, le=168)
    vod_type: Literal["archive"] = "archive"
    initial_games: list[str] = Field(
        default_factory=lambda: [
            "Counter-Strike 2",
            "Fortnite",
            "League of Legends",
            "VALORANT",
            "Minecraft",
        ]
    )
    dynamic_category_refresh: bool = True
    discover_top_games: bool = True
    max_concurrent_live_captures: int = Field(default=2, ge=1, le=2)
    capture_quality: str = "720p"
    capture_fps: int = Field(default=60, ge=30, le=60)
    vod_max_quality: str = "1080p"
    segment_seconds: int = Field(default=5, ge=1, le=30)
    rolling_buffer_minutes: int = Field(default=5, ge=1, le=30)
    analysis_sample_fps: float = Field(default=3.0, gt=0.0, le=30.0)
    analysis_audio_sample_rate: int = Field(default=16000, ge=8000, le=48000)
    vod_concurrency: Literal[1] = 1
    vod_download_max_seconds: float | None = Field(default=None, ge=30.0)
    chat_replay_enabled: bool = True
    eventsub_enabled: bool = True
    max_vod_source_hours_per_run: float = Field(default=4.0, gt=0.0)
    render_concurrency: Literal[1] = 1
    max_loaded_models: Literal[1] = 1
    model_batch_size: Literal[1] = 1
    offline_ml_enabled: bool = True
    llm_enabled: Literal[False] = False
    hosted_ai_enabled: Literal[False] = False
    ranking_mode: Literal["deterministic"] = "deterministic"
    asr_mode: Literal["candidate_only"] = "candidate_only"
    asr_enabled_by_default: bool = True
    candidate_min_seconds: int = Field(default=20, ge=5, le=60)
    candidate_target_max_seconds: int = Field(default=90, ge=20, le=180)
    candidate_hard_max_seconds: Literal[180] = 180
    score_version: Literal["balanced-v0.2"] = "balanced-v0.2"
    minimum_candidate_score: float = Field(default=45.0, ge=0.0, le=100.0)
    max_candidates_per_source: int = Field(default=10, ge=1, le=100)
    free_disk_reserve_gb: float = Field(default=30.0, ge=0.0)
    max_app_memory_target_gb: float = Field(default=8.0, gt=0.0)
    app_memory_warning_gb: float = Field(default=10.0, gt=0.0)
    pause_new_work_memory_gb: float = Field(default=12.0, gt=0.0)
    review_bind_host: Literal["127.0.0.1"] = "127.0.0.1"
    publishing_enabled: Literal[False] = False
    export: ExportConfig = Field(default_factory=ExportConfig)

    @model_validator(mode="after")
    def _invariants(self) -> "Config":
        if self.platforms != ["twitch"]:
            raise ValueError("v1 supports only platforms: [twitch]")
        if self.trigger_mode != "manual":
            raise ValueError("monitoring/scheduling is not supported; trigger_mode must be manual")
        if self.capture_fps > self.export.max_fps:
            raise ValueError("capture_fps cannot exceed export.max_fps")
        if self.candidate_target_max_seconds > self.candidate_hard_max_seconds:
            raise ValueError("candidate_target_max_seconds exceeds hard maximum")
        if self.candidate_min_seconds > self.candidate_target_max_seconds:
            raise ValueError("candidate_min_seconds exceeds target maximum")
        if not self.initial_games:
            raise ValueError("initial_games cannot be empty")
        if not (self.max_app_memory_target_gb <= self.app_memory_warning_gb <= self.pause_new_work_memory_gb):
            raise ValueError("memory thresholds must ascend: target <= warning <= pause")
        return self

    def canonical_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def config_hash(self) -> str:
        payload = json.dumps(self.canonical_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_config(config_dir: Path | None = None, local_file: Path | None = None) -> Config:
    root = Path(__file__).resolve().parents[2]
    config_dir = config_dir or (root / "config")
    default_path = config_dir / "default.yaml"
    raw = yaml.safe_load(default_path.read_text()) or {}
    if not isinstance(raw, dict):
        raise ValueError("config/default.yaml must be a mapping")
    retired = sorted(RETIRED_KEYS.intersection(raw))
    if retired:
        raise ValueError(
            "retired config keys are not accepted: "
            f"{', '.join(retired)}; use max_live_run_hours / max_vod_source_hours_per_run"
        )
    merged = dict(raw)
    local_path = local_file or config_dir / "local.yaml"
    if local_path.exists():
        local = yaml.safe_load(local_path.read_text()) or {}
        if not isinstance(local, dict):
            raise ValueError("local config must be a mapping")
        retired_local = sorted(RETIRED_KEYS.intersection(local))
        if retired_local:
            raise ValueError(f"retired config keys are not accepted: {', '.join(retired_local)}")
        for key, value in local.items():
            if key == "export" and isinstance(value, dict) and isinstance(merged.get("export"), dict):
                merged["export"] = {**merged["export"], **value}
            else:
                merged[key] = value
    return Config.model_validate(merged)


def load_secrets(environ: dict[str, str] | None = None) -> dict[str, str]:
    env = environ if environ is not None else dict(os.environ)
    secrets: dict[str, str] = {}
    secrets_file = env.get("CLIPPER_SECRETS_FILE")
    if secrets_file:
        path = Path(secrets_file).expanduser()
        if path.exists():
            mode = stat.S_IMODE(path.stat().st_mode)
            if mode & 0o077:
                raise ValueError(f"secrets file must not be group/world readable: {path}")
            for line in path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                secrets[key.strip()] = value.strip().strip("\"'")
    for name in DEFAULT_SECRET_ENV:
        value = env.get(name)
        if value and name not in secrets:
            secrets[name] = value
    try:
        import keyring  # type: ignore

        for name in DEFAULT_SECRET_ENV:
            if name not in secrets:
                stored = keyring.get_password("clipper-twitch", name)
                if stored:
                    secrets[name] = stored
    except Exception:
        pass
    return secrets


def redact(value: Any, secrets: dict[str, str] | None = None) -> Any:
    """Recursively redact sensitive keys and any literal secret values."""
    literal_values = [v for v in (secrets or {}).values() if v and len(v) > 3]

    def _clean(obj: Any, key: str = "") -> Any:
        lowered = key.lower()
        if any(pat in lowered for pat in SENSITIVE_PATTERNS):
            return "[REDACTED]"
        if isinstance(obj, str):
            out = obj
            for secret in literal_values:
                out = out.replace(secret, "[REDACTED]")
            for prefix in ("Bearer ", "OAuth "):
                if prefix in out:
                    head, _, _ = out.partition(prefix)
                    out = head + prefix + "[REDACTED]"
            return out
        if isinstance(obj, dict):
            return {k: _clean(v, str(k)) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [_clean(v) for v in obj]
        return obj

    return _clean(value)
