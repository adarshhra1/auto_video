"""Environment and baseline doctor checks (no secret values printed)."""
from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from clipper import __version__
from clipper.config import Config, load_secrets
from clipper.detection.game_profiles import ProfileRegistry
from clipper.media.tools import ffmpeg_bin, ffprobe_bin, run_cmd
from clipper.paths import PROJECT_ROOT, atomic_write_text, iso_utc, utcnow
from clipper.telemetry.resource_monitor import free_disk_gb, memory_total_bytes


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except Exception:
        return None


def run_doctor(config: Config, base_dir: Path | None = None, online: bool = False,
               secrets: dict[str, str] | None = None) -> dict[str, Any]:
    base_dir = base_dir or (PROJECT_ROOT / "data")
    secrets = secrets if secrets is not None else load_secrets()
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []

    def add(name: str, ok: bool, detail: Any = None, warning: bool = False) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            if warning:
                warnings.append(f"{name}: {detail}")
            else:
                warnings.append(f"FAIL {name}: {detail}")

    venv_ok = ".venv" in sys.executable
    add("venv_interpreter", venv_ok, {"executable": sys.executable, "prefix": sys.prefix,
                                       "python": platform.python_version()})
    packages = {name: _pkg_version(name) for name in (
        "httpx", "websockets", "pydantic", "PyYAML", "fastapi", "uvicorn", "jinja2", "numpy", "pillow", "pytest",
        "yt-dlp", "streamlink", "faster-whisper", "ctranslate2",
    )}
    missing = [k for k, v in packages.items() if not v]
    add("python_packages", not missing, {"versions": packages, "missing": missing})

    project_root = Path(__file__).resolve().parents[2]
    repo_root = project_root.parents[1]
    acquisition_bins = {
        name: next((str(c) for c in (project_root / ".venv" / "bin" / name,
                                     repo_root / ".venv" / "bin" / name) if c.exists()), None)
        for name in ("yt-dlp", "streamlink")
    }
    add("acquisition_tools", all(acquisition_bins.values()), acquisition_bins)

    tools = {}
    for name, resolver in (("ffmpeg", ffmpeg_bin), ("ffprobe", ffprobe_bin)):
        try:
            binary = resolver()
            res = run_cmd([binary, "-version"], timeout=10)
            tools[name] = {"path": binary, "version": (res.stdout or "").splitlines()[0] if res.returncode == 0 else None}
            add(f"{name}_available", res.returncode == 0, tools[name])
        except Exception as exc:
            tools[name] = {"error": str(exc)}
            add(f"{name}_available", False, str(exc))
    encoders = ""
    try:
        enc = run_cmd([ffmpeg_bin(), "-hide_banner", "-encoders"], timeout=15)
        encoders = (enc.stdout or "") + (enc.stderr or "")
    except Exception:
        pass
    enc_ok = all(token in encoders for token in (" libx264 ", " aac "))
    add("ffmpeg_encoders", enc_ok, {
        "libx264": " libx264 " in encoders, "aac": " aac " in encoders,
        "aac_at": " aac_at " in encoders, "h264_videotoolbox": " h264_videotoolbox " in encoders,
    })
    free_gb, total_gb = free_disk_gb(base_dir if base_dir.exists() else PROJECT_ROOT)
    add("disk_reserve", free_gb >= config.free_disk_reserve_gb,
        {"free_gb": round(free_gb, 2), "total_gb": round(total_gb, 2),
         "required_reserve_gb": config.free_disk_reserve_gb})
    registry = ProfileRegistry(PROJECT_ROOT / "games" / "registry.yaml")
    reg_errors = registry.validate_registry()
    add("game_profile_registry", not reg_errors, {"errors": reg_errors, "profiles": registry.status_report()})
    add("offline_ai_disabled", config.llm_enabled is False and config.hosted_ai_enabled is False
        and config.publishing_enabled is False,
        {"llm_enabled": config.llm_enabled, "hosted_ai_enabled": config.hosted_ai_enabled,
         "publishing_enabled": config.publishing_enabled})
    add("review_bind_loopback", config.review_bind_host == "127.0.0.1", config.review_bind_host)

    app_creds = bool(secrets.get("TWITCH_CLIENT_ID") and secrets.get("TWITCH_CLIENT_SECRET"))
    user_token = bool(secrets.get("TWITCH_USER_ACCESS_TOKEN"))
    auth_detail: dict[str, Any] = {
        "app_credentials_present": app_creds, "user_chat_token_present": user_token,
        "user_refresh_token_present": bool(secrets.get("TWITCH_USER_REFRESH_TOKEN")),
        "scopes_required_for_chat": ["user:read:chat"],
    }
    if online and app_creds:
        try:
            import httpx

            resp = httpx.post(
                "https://id.twitch.tv/oauth2/token",
                data={"client_id": secrets["TWITCH_CLIENT_ID"],
                      "client_secret": secrets["TWITCH_CLIENT_SECRET"],
                      "grant_type": "client_credentials"},
                timeout=15,
            )
            auth_detail["app_token_http_status"] = resp.status_code
            add("twitch_app_auth_online", resp.status_code == 200, auth_detail)
        except Exception as exc:
            auth_detail["error"] = type(exc).__name__
            add("twitch_app_auth_online", False, auth_detail)
    else:
        add("twitch_credentials_present", app_creds, auth_detail)
        if not app_creds:
            warnings.append("Twitch app credentials missing: discovery and live capture will report blocked_auth until configured in env/Keychain/ignored secrets file.")
    if not user_token:
        warnings.append("Twitch user token missing: live chat EventSub is unavailable; scoring degrades to audio/visual/generic signals.")

    models_dir = PROJECT_ROOT / "models"
    model_files = [str(p) for p in sorted(models_dir.glob("*")) if p.name != "README.md"]
    from clipper.media.asr import find_local_whisper_model

    whisper_model = find_local_whisper_model()
    add("local_asr_model", whisper_model is not None, {
        "config_asr_enabled_by_default": config.asr_enabled_by_default,
        "model_path": str(whisper_model) if whisper_model else None,
        "repo_model_files": model_files,
        "note": "Local faster-whisper model only; no hosted transcription endpoints.",
    }, warning=True)
    failed = [c for c in checks if not c["ok"] and not c["name"].startswith("twitch_")]
    report = {
        "checked_at": iso_utc(utcnow()),
        "app_version": __version__,
        "passed": len(failed) == 0,
        "checks": checks,
        "warnings": warnings,
        "requirements": {
            "twitch_helix_hosts": ["id.twitch.tv", "api.twitch.tv"],
            "twitch_eventsub_wss": "wss://eventsub.wss.twitch.tv/ws",
            "offline_after_acquisition": True,
        },
        "config_hash": config.config_hash(),
        "environment": {
            "system": platform.system(), "release": platform.release(),
            "machine": platform.machine(), "processor": platform.processor(),
            "python": sys.version.split()[0], "memory_total_gb": round(memory_total_bytes() / (1024**3), 2),
            "cwd": os.getcwd(),
        },
        "tools": tools,
    }
    return report


def render_environment_report(report: dict[str, Any]) -> str:
    env = report["environment"]
    lines = [
        "# Environment Report — Offline Clipping Pipeline",
        "",
        f"- Generated: {report['checked_at']}",
        f"- App version: {report['app_version']}",
        f"- System: {env['system']} {env['release']} ({env['machine']})",
        f"- Memory: {env['memory_total_gb']} GB",
        f"- Python: {env['python']} ({sys.executable})",
        f"- Config hash: `{report['config_hash']}`",
        f"- Doctor passed: **{report['passed']}**",
        "",
        "## Checks",
        "",
        "| Check | Result | Detail |",
        "| --- | --- | --- |",
    ]
    for check in report["checks"]:
        detail = json.dumps(check["detail"], ensure_ascii=False)
        if len(detail) > 260:
            detail = detail[:257] + "..."
        lines.append(f"| {check['name']} | {'PASS' if check['ok'] else 'WARN/FAIL'} | `{detail}` |")
    lines += ["", "## Warnings / action items", ""]
    lines += [f"- {w}" for w in report["warnings"]] or ["- None"]
    lines += [
        "",
        "## Network requirements",
        "",
        "- Twitch Helix/auth hosts: `id.twitch.tv`, `api.twitch.tv` (only for discovery/OAuth).",
        "- EventSub chat: `wss://eventsub.wss.twitch.tv/ws` (only when user chat token is configured).",
        "- No runtime LLM or hosted AI endpoints are called; ASR runs locally via faster-whisper.",
        "- VOD chat replay uses public Twitch GraphQL; live chat uses EventSub WebSocket with user OAuth.",
        "- Offline feature extraction/rendering/QC after media is local.",
        "",
        "## Tool paths",
        "",
        f"- FFmpeg: `{report['tools'].get('ffmpeg', {})}`",
        f"- FFprobe: `{report['tools'].get('ffprobe', {})}`",
        "",
    ]
    return "\n".join(lines)


def write_environment_report(report: dict[str, Any], path: Path | None = None) -> Path:
    target = path or (PROJECT_ROOT / "reports" / "environment-report.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, render_environment_report(report))
    return target
