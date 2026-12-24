"""Command-line interface for the Instagram publisher."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import (
    ConfigError,
    PUBLISHER_ROOT,
    load_config,
    load_environment,
    profile_env_path,
    resolve_ffprobe_path,
    validate_profile_name,
)
from .errors import GraphAPIError, PublishError
from .graph_api import GraphClient
from .ledger import Ledger
from .oauth import (
    build_auth_url,
    complete_oauth,
    env_values_for_credentials,
    write_env_file,
)
from .publisher import (
    PublishOptions,
    get_status,
    load_caption_from_metadata,
    publish_video,
)
from .validate import validate_caption, validate_cover, validate_video


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _profile(args: argparse.Namespace) -> str:
    return validate_profile_name(getattr(args, "profile", None))


def _load(args: argparse.Namespace, *, require_credentials: bool) -> Any:
    return load_config(
        getattr(args, "env_file", None),
        profile=_profile(args) or None,
        require_credentials=require_credentials,
    )


def _read_caption_file(path: Path) -> str:
    if not path.is_file():
        raise PublishError(f"Caption file not found: {path}")
    return path.read_text(encoding="utf-8").rstrip("\r\n")


def _resolve_caption(args: argparse.Namespace, *, required: bool) -> str | None:
    caption = getattr(args, "caption", None)
    caption_file = getattr(args, "caption_file", None)
    metadata = getattr(args, "metadata", None)
    selected = sum(
        value is not None for value in (caption, caption_file, metadata)
    )
    if selected > 1:
        raise PublishError(
            "Use only one caption source: --caption, --caption-file, or --metadata"
        )
    if caption is not None:
        return str(caption)
    if caption_file is not None:
        return _read_caption_file(Path(caption_file))
    if metadata is not None:
        return load_caption_from_metadata(metadata)
    if required:
        raise PublishError(
            "Caption is required: pass --caption, --caption-file, or --metadata"
        )
    return None


def _apply_ffprobe_override(config: Any, ffprobe: Path | None) -> Any:
    if ffprobe is None:
        return config
    candidate = Path(ffprobe).expanduser()
    if candidate.is_file():
        return replace(config, ffprobe_path=candidate)
    # Stale/missing override (e.g. repo .venv moved): fall back to a
    # working ffprobe instead of failing doctor/validate outright.
    fallback = resolve_ffprobe_path()
    if fallback.is_file():
        return replace(config, ffprobe_path=fallback)
    return replace(config, ffprobe_path=candidate)


def cmd_validate(args: argparse.Namespace) -> int:
    config = _apply_ffprobe_override(
        _load(args, require_credentials=False),
        args.ffprobe,
    )
    caption = _resolve_caption(args, required=False)
    video_result = validate_video(
        args.video,
        ffprobe_path=config.ffprobe_path,
        strict=args.strict,
    )
    report: dict[str, Any] = {
        "ok": bool(video_result.get("ok")),
        "video": video_result,
    }
    if caption is not None:
        caption_result = validate_caption(caption, strict=args.strict)
        report["caption"] = caption_result
        report["ok"] = report["ok"] and bool(caption_result.get("ok"))
    if args.cover is not None:
        cover_result = validate_cover(args.cover, strict=args.strict)
        report["cover"] = cover_result
        report["ok"] = report["ok"] and bool(cover_result.get("ok"))
    _print_json(report)
    return 0 if report["ok"] else 1


def _run_publish(args: argparse.Namespace, *, resume: bool) -> int:
    dry_run = bool(getattr(args, "dry_run", False))
    config = _apply_ffprobe_override(
        _load(args, require_credentials=not dry_run),
        getattr(args, "ffprobe", None),
    )
    ledger_path = getattr(args, "ledger", None) or config.ledger_path
    ledger = Ledger(ledger_path, read_only=dry_run)
    caption = None if resume else _resolve_caption(args, required=False)
    options = PublishOptions(
        video=Path(args.video).expanduser(),
        caption=caption,
        cover=Path(args.cover).expanduser() if getattr(args, "cover", None) else None,
        cover_url=getattr(args, "cover_url", None),
        thumb_offset_ms=getattr(args, "thumb_offset", None),
        share_to_feed=getattr(args, "share_to_feed", None),
        dry_run=dry_run,
        retry_failed=bool(getattr(args, "retry_failed", False)),
        poll_interval=float(getattr(args, "poll_interval", 60.0)),
        max_poll_seconds=float(getattr(args, "max_poll_seconds", 300.0)),
        upload_retries=int(getattr(args, "upload_retries", 3)),
        strict=bool(getattr(args, "strict", False)),
    )
    result = publish_video(config, ledger, options)
    _print_json(result)
    return 2 if result.get("pending") else 0


def cmd_publish(args: argparse.Namespace) -> int:
    return _run_publish(args, resume=False)


def cmd_resume(args: argparse.Namespace) -> int:
    return _run_publish(args, resume=True)


def cmd_status(args: argparse.Namespace) -> int:
    config = _apply_ffprobe_override(
        _load(args, require_credentials=bool(args.check_api)),
        getattr(args, "ffprobe", None),
    )
    ledger_path = args.ledger or config.ledger_path
    ledger = Ledger(ledger_path, read_only=True)
    result = get_status(
        config,
        ledger,
        video=args.video,
        video_sha256=args.sha256,
        check_api=bool(args.check_api),
    )
    _print_json(result)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    config = _load(args, require_credentials=False)
    ledger_path = args.ledger or config.ledger_path
    ledger = Ledger(ledger_path, read_only=True)
    uploads = ledger.list_uploads()
    _print_json({"ok": True, "count": len(uploads), "uploads": uploads})
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    values = load_environment(args.env_file, profile=_profile(args) or None)
    config = _load(args, require_credentials=False)
    if args.ffprobe:
        config = _apply_ffprobe_override(config, args.ffprobe)
    ffprobe = config.ffprobe_path
    report: dict[str, Any] = {
        "ok": True,
        "errors": [],
        "warnings": [],
        "config": {
            "profile": config.profile or None,
            "ig_username": config.ig_username or None,
            "profile_env_file": str(profile_env_path(config.profile))
            if config.profile
            else None,
            "env_file": str(args.env_file) if args.env_file else None,
            "api_version": config.api_version,
            "present": {
                key: bool(values.get(key))
                for key in (
                    "META_APP_ID",
                    "META_APP_SECRET",
                    "META_PAGE_ID",
                    "META_IG_USER_ID",
                    "META_IG_USERNAME",
                    "META_PAGE_ACCESS_TOKEN",
                    "META_UPLOAD_ACCESS_TOKEN",
                    "META_OAUTH_REDIRECT_URI",
                    "META_OAUTH_CONFIG_ID",
                    "INSTAGRAM_USER_ID",
                    "INSTAGRAM_ACCESS_TOKEN",
                )
            },
            "ledger_path": str(config.ledger_path),
            "ffprobe_path": str(ffprobe),
        },
    }
    if not ffprobe.is_file():
        report["errors"].append(
            f"Repo-local ffprobe not found at {ffprobe}; set FFPROBE_PATH or .venv/bin/ffprobe"
        )
    else:
        try:
            completed = subprocess.run(
                [str(ffprobe), "-version"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            first_line = (completed.stdout or completed.stderr or "").splitlines()
            report["ffprobe_version"] = first_line[0] if first_line else "unknown"
            if completed.returncode != 0:
                report["errors"].append("ffprobe -version returned non-zero")
        except Exception as exc:
            report["errors"].append(f"Could not run ffprobe: {exc}")

    ig_id = config.ig_user_id or values.get("META_IG_USER_ID", "") or values.get("INSTAGRAM_USER_ID", "")
    token = config.page_access_token or values.get("META_PAGE_ACCESS_TOKEN", "") or values.get("INSTAGRAM_ACCESS_TOKEN", "")
    if not ig_id:
        report["errors"].append("Missing META_IG_USER_ID")
    if not token:
        report["errors"].append("Missing META_PAGE_ACCESS_TOKEN")
    if config.profile and not args.env_file:
        named_env = profile_env_path(config.profile)
        if not named_env.is_file():
            report["warnings"].append(
                f"Profile env file not created yet: {named_env}; run auth-exchange --profile {config.profile}"
            )
    if not config.app_id or not config.app_secret:
        report["warnings"].append(
            "META_APP_ID/META_APP_SECRET not set; token expiry check and OAuth setup unavailable"
        )

    if args.online:
        if not ig_id or not token:
            report["errors"].append("Cannot run --online checks without credentials")
        else:
            try:
                online_config = replace(
                    config,
                    ig_user_id=ig_id,
                    page_access_token=token,
                    upload_access_token=config.upload_access_token or token,
                )
                client = GraphClient(online_config)
                account = client.get_ig_account()
                report["instagram_account"] = {
                    "id": account.get("id"),
                    "username": account.get("username"),
                }
                if online_config.app_id and online_config.app_secret:
                    token_info = client.debug_token(token)
                    expires_at = token_info.get("expires_at")
                    now_ts = datetime.now(timezone.utc).timestamp()
                    token_report: dict[str, Any] = {
                        "is_valid": token_info.get("is_valid"),
                        "expires_at": expires_at,
                        "data_access_expires_at": token_info.get("data_access_expires_at"),
                        "scopes": token_info.get("scopes"),
                    }
                    if token_info.get("is_valid") is False:
                        report["errors"].append(
                            "Page access token is invalid; re-run auth-url / auth-exchange"
                        )
                    try:
                        expires_number = int(expires_at) if expires_at is not None else 0
                    except (TypeError, ValueError):
                        expires_number = 0
                    if expires_number > 0:
                        if expires_number < now_ts:
                            report["errors"].append(
                                "Page access token is expired; re-run auth-url / auth-exchange"
                            )
                        elif expires_number < now_ts + 7 * 86400:
                            report["warnings"].append(
                                "Page access token expires within 7 days; refresh it soon"
                            )
                    else:
                        token_report["expiry_note"] = "No expiry timestamp reported (0/none)"
                    report["token"] = token_report
                else:
                    report["warnings"].append(
                        "Token expiry not checked because META_APP_ID/META_APP_SECRET are absent"
                    )
                limit_response = client.get_publishing_limit()
                report["publishing_limit"] = limit_response
            except GraphAPIError as exc:
                report["errors"].append(str(exc))
    report["ok"] = not report["errors"]
    _print_json(report)
    return 0 if report["ok"] else 1


def cmd_auth_url(args: argparse.Namespace) -> int:
    config = _load(args, require_credentials=False)
    app_id = args.app_id or config.app_id
    redirect_uri = args.redirect_uri or config.oauth_redirect_uri
    scopes = (
        [item.strip() for item in args.scopes.split(",") if item.strip()]
        if args.scopes
        else None
    )
    config_id = args.config_id or config.oauth_config_id or None
    url, state = build_auth_url(
        api_version=config.api_version,
        app_id=app_id,
        redirect_uri=redirect_uri,
        state=args.state,
        scopes=scopes,
        config_id=config_id,
    )
    _print_json(
        {
            "ok": True,
            "url": url,
            "state": state,
            "redirect_uri": redirect_uri,
            "config_id": config_id,
            "scopes": None
            if config_id
            else scopes
            or [
                "instagram_basic",
                "instagram_content_publish",
                "pages_show_list",
                "pages_read_engagement",
            ],
        }
    )
    return 0


def cmd_auth_exchange(args: argparse.Namespace) -> int:
    config = _load(args, require_credentials=False)
    app_id = args.app_id or config.app_id
    app_secret = args.app_secret or config.app_secret
    if not app_id or not app_secret:
        raise ConfigError(
            "META_APP_ID and META_APP_SECRET are required (in .env or via --app-id/--app-secret)"
        )
    redirect_uri = args.redirect_uri or config.oauth_redirect_uri
    if not redirect_uri:
        raise ConfigError("--redirect-uri is required")
    config = replace(
        config,
        app_id=app_id,
        app_secret=app_secret,
        oauth_config_id=args.config_id or config.oauth_config_id,
    )
    credentials = complete_oauth(
        config,
        code=args.code,
        redirect_uri=redirect_uri,
        page_id=args.page_id,
    )
    values = env_values_for_credentials(
        config,
        credentials,
        redirect_uri=redirect_uri,
    )
    profile_name = _profile(args)
    env_out = (
        Path(args.env_out).expanduser()
        if args.env_out
        else profile_env_path(profile_name)
        if profile_name
        else PUBLISHER_ROOT / ".env"
    )
    write_env_file(env_out, values)
    _print_json(
        {
            "ok": True,
            "env_file": str(env_out),
            "page_id": credentials.get("page_id"),
            "page_name": credentials.get("page_name"),
            "ig_user_id": credentials.get("ig_user_id"),
            "ig_username": credentials.get("ig_username"),
            "token_expires_in": credentials.get("user_token_expires_in"),
            "profile": profile_name or None,
            "profile_username_match": (
                None
                if not profile_name or not credentials.get("ig_username")
                else str(credentials["ig_username"]).lower() == profile_name
            ),
            "next": "Run: .venv/bin/python instagram-publisher/publish.py doctor --online"
            + (f" --profile {profile_name}" if profile_name else ""),
        }
    )
    return 0


def _add_profile_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--profile",
        help="Named Instagram profile, e.g. twoballloop; uses profiles/<name>.env and state/<name>.sqlite3",
    )


def _add_common_publish_args(parser: argparse.ArgumentParser) -> None:
    _add_profile_arg(parser)
    parser.add_argument("--video", required=True, help="Local MP4/MOV video path")
    parser.add_argument("--cover", type=Path, help="Optional local JPEG cover to validate")
    parser.add_argument(
        "--cover-url",
        help="Optional public JPEG URL used as Reel cover (overrides thumb-offset)",
    )
    parser.add_argument(
        "--thumb-offset",
        type=int,
        help="Optional cover thumbnail offset in milliseconds",
    )
    parser.add_argument(
        "--share-to-feed",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Whether the Reel is also shared to feed (API default if omitted)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate and show plan without API calls")
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="After a FAILED attempt, create a fresh container (keeps attempt history)",
    )
    parser.add_argument("--poll-interval", type=float, default=60.0)
    parser.add_argument("--max-poll-seconds", type=float, default=300.0)
    parser.add_argument("--upload-retries", type=int, default=3)
    parser.add_argument("--strict", action="store_true", help="Treat validation warnings as errors")
    parser.add_argument("--ledger", type=Path, help="SQLite ledger path override")
    parser.add_argument("--env-file", type=Path, help="Environment file override")
    parser.add_argument("--ffprobe", type=Path, help="ffprobe path override")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Publish local video files to Instagram Reels using Meta's "
            "Facebook Login for Business resumable upload flow."
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)

    validate_parser = sub.add_parser("validate", help="Validate local video/cover/caption")
    validate_parser.add_argument("--video", required=True)
    validate_parser.add_argument("--cover", type=Path)
    validate_parser.add_argument("--caption")
    validate_parser.add_argument("--caption-file", type=Path)
    validate_parser.add_argument("--metadata", type=Path)
    validate_parser.add_argument("--strict", action="store_true")
    validate_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(validate_parser)
    validate_parser.add_argument("--ffprobe", type=Path)
    validate_parser.set_defaults(handler=cmd_validate)

    publish_parser = sub.add_parser(
        "publish", help="Create container, upload local bytes, poll, publish"
    )
    _add_common_publish_args(publish_parser)
    caption_group = publish_parser.add_mutually_exclusive_group()
    caption_group.add_argument("--caption", help="Reel caption text")
    caption_group.add_argument("--caption-file", type=Path, help="File containing caption")
    caption_group.add_argument(
        "--metadata",
        type=Path,
        help="Existing metadata.json containing a caption field",
    )
    publish_parser.set_defaults(handler=cmd_publish)

    resume_parser = sub.add_parser(
        "resume", help="Resume a saved upload by video SHA-256 (uses stored caption)"
    )
    resume_parser.add_argument("--video", required=True)
    resume_parser.add_argument("--ledger", type=Path)
    resume_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(resume_parser)
    resume_parser.add_argument("--ffprobe", type=Path)
    resume_parser.add_argument("--retry-failed", action="store_true")
    resume_parser.add_argument("--poll-interval", type=float, default=60.0)
    resume_parser.add_argument("--max-poll-seconds", type=float, default=300.0)
    resume_parser.add_argument("--upload-retries", type=int, default=3)
    resume_parser.add_argument("--strict", action="store_true")
    resume_parser.set_defaults(handler=cmd_resume)

    status_parser = sub.add_parser("status", help="Show local ledger status for a video")
    identity = status_parser.add_mutually_exclusive_group(required=True)
    identity.add_argument("--video", type=Path)
    identity.add_argument("--sha256")
    status_parser.add_argument("--check-api", action="store_true")
    status_parser.add_argument("--ledger", type=Path)
    status_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(status_parser)
    status_parser.add_argument("--ffprobe", type=Path)
    status_parser.set_defaults(handler=cmd_status)

    list_parser = sub.add_parser("list", help="List local upload ledger records")
    list_parser.add_argument("--ledger", type=Path)
    list_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(list_parser)
    list_parser.set_defaults(handler=cmd_list)

    doctor_parser = sub.add_parser("doctor", help="Check config, ffprobe, and optionally API credentials")
    doctor_parser.add_argument("--online", action="store_true")
    doctor_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(doctor_parser)
    doctor_parser.add_argument("--ffprobe", type=Path)
    doctor_parser.set_defaults(handler=cmd_doctor)

    auth_url_parser = sub.add_parser("auth-url", help="Build Facebook Login for Business OAuth URL")
    auth_url_parser.add_argument("--redirect-uri")
    auth_url_parser.add_argument("--state")
    auth_url_parser.add_argument("--scopes", help="Comma-separated permission list")
    auth_url_parser.add_argument("--app-id")
    auth_url_parser.add_argument(
        "--config-id",
        help="Facebook Login for Business configuration ID (replaces scopes)",
    )
    auth_url_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(auth_url_parser)
    auth_url_parser.set_defaults(handler=cmd_auth_url)

    auth_exchange_parser = sub.add_parser(
        "auth-exchange", help="Exchange OAuth code and write Page/IG credentials to env"
    )
    auth_exchange_parser.add_argument("--code", required=True)
    auth_exchange_parser.add_argument("--redirect-uri")
    auth_exchange_parser.add_argument("--page-id")
    auth_exchange_parser.add_argument("--app-id")
    auth_exchange_parser.add_argument("--app-secret")
    auth_exchange_parser.add_argument("--config-id")
    auth_exchange_parser.add_argument("--env-file", type=Path)
    _add_profile_arg(auth_exchange_parser)
    auth_exchange_parser.add_argument("--env-out", type=Path)
    auth_exchange_parser.set_defaults(handler=cmd_auth_exchange)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except PublishError as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    except ConfigError as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    except KeyboardInterrupt:
        _print_json({"ok": False, "error": "Interrupted"})
        return 130


if __name__ == "__main__":
    sys.exit(main())
