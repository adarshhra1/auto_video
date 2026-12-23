"""Command-line interface for the YouTube Shorts uploader."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .api import GoogleYouTubeClient
from .auth import load_credentials, run_auth_flow
from .config import SCOPES, load_config, validate_profile_name
from .errors import PublishError
from .ledger import Ledger
from .uploader import PublishOptions, get_status, plan_publish, publish_video, resume_upload
from .validate import (
    DEFAULT_PRIVACY, PRIVACY_CHOICES, validate_metadata, validate_video,
)


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _config(args: argparse.Namespace) -> Any:
    return load_config(
        validate_profile_name(getattr(args, "profile", None)) or None,
        ffprobe_path=getattr(args, "ffprobe", None),
    )


def _client(config: Any) -> GoogleYouTubeClient:
    return GoogleYouTubeClient(load_credentials(config))


def _read_text_file(path: str, label: str) -> str:
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise PublishError(f"{label} file not found: {file_path}")
    return file_path.read_text(encoding="utf-8").rstrip("\r\n")


def _resolve_description(args: argparse.Namespace) -> str:
    if getattr(args, "description", None) is not None and getattr(
        args, "description_file", None
    ) is not None:
        raise PublishError(
            "Use only one of --description or --description-file"
        )
    if getattr(args, "description_file", None) is not None:
        return _read_text_file(args.description_file, "Description")
    return args.description or ""


def _options(args: argparse.Namespace) -> PublishOptions:
    tags: list[str] = []
    for chunk in getattr(args, "tags", None) or []:
        tags.extend(t.strip() for t in chunk.split(",") if t.strip())
    return PublishOptions(
        title=args.title,
        description=_resolve_description(args),
        tags=tags,
        privacy=args.privacy,
        category_id=args.category_id,
        made_for_kids=bool(args.made_for_kids),
        contains_synthetic_media=bool(args.contains_synthetic_media),
        notify_subscribers=bool(args.notify_subscribers),
        strict=bool(args.strict),
        poll_attempts=args.poll_attempts,
        poll_delay_seconds=args.poll_delay,
    )


def cmd_validate(args: argparse.Namespace) -> int:
    config = _config(args)
    video = validate_video(
        args.video, ffprobe_path=config.ffprobe_path, strict=args.strict
    )
    report: dict[str, Any] = {
        "ok": bool(video["ok"]),
        "profile": config.profile or "default",
        "video": video,
    }
    if args.title is not None:
        meta = validate_metadata(
            title=args.title or "",
            description=_resolve_description(args),
            tags=[t for chunk in (args.tags or [])
                  for t in chunk.split(",") if t.strip()],
            privacy=args.privacy,
            category_id=args.category_id,
        )
        report["metadata"] = meta
        report["ok"] = report["ok"] and bool(meta["ok"])
    _print_json(report)
    return 0 if report["ok"] else 1


def cmd_publish(args: argparse.Namespace) -> int:
    config = _config(args)
    options = _options(args)
    if args.dry_run:
        plan = plan_publish(config, args.video, options)
        _print_json(plan)
        return 0 if plan["ok"] else 1
    result = publish_video(config, _client(config), args.video, options)
    result["profile"] = config.profile or "default"
    _print_json(result)
    return 0 if result["ok"] else 1


def cmd_resume(args: argparse.Namespace) -> int:
    config = _config(args)
    result = resume_upload(
        config, _client(config), args.video, sha256=args.sha256,
        poll_attempts=args.poll_attempts,
        poll_delay_seconds=args.poll_delay,
    )
    result["profile"] = config.profile or "default"
    _print_json(result)
    return 0 if result["ok"] else 1


def cmd_status(args: argparse.Namespace) -> int:
    config = _config(args)
    client = _client(config) if args.online else None
    result = get_status(
        config, video=args.video, sha256=args.sha256, client=client
    )
    _print_json(result)
    return 0 if result.get("found") else 1


def cmd_list(args: argparse.Namespace) -> int:
    config = _config(args)
    with Ledger(config.ledger_path) as ledger:
        records = ledger.list(limit=args.limit)
    _print_json({
        "ok": True,
        "profile": config.profile or "default",
        "ledger_path": str(config.ledger_path),
        "uploads": records,
    })
    return 0


def cmd_auth(args: argparse.Namespace) -> int:
    config = _config(args)
    _print_json(run_auth_flow(config, port=args.port))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    config = _config(args)
    warnings: list[str] = []
    checks: dict[str, Any] = {
        "profile": config.profile or "default",
        "profile_dir": str(config.profile_dir),
        "client_secrets_path": str(config.client_secrets_path),
        "client_secrets_present": config.client_secrets_present,
        "token_path": str(config.token_path),
        "token_present": config.token_present,
        "ledger_path": str(config.ledger_path),
        "ffprobe_path": str(config.ffprobe_path) if config.ffprobe_path else None,
        "scopes": SCOPES,
    }
    if not config.client_secrets_present:
        warnings.append(
            "client_secrets.json missing; download the OAuth Desktop-app "
            "client JSON from Google Cloud Console to that path"
        )
    if not config.token_present:
        warnings.append("token.json missing; run the auth command")
    if config.ffprobe_path is None:
        warnings.append("ffprobe not found; install ffmpeg")
    for label in ("googleapiclient", "google_auth_oauthlib"):
        try:
            __import__(label)
            checks[f"{label}_importable"] = True
        except ImportError:
            checks[f"{label}_importable"] = False
            warnings.append(
                f"{label} not installed; pip install -r "
                "youtube-uploader/requirements.txt"
            )
    if args.online:
        channel = _client(config).get_my_channel()
        checks["channel"] = channel
        handle = (channel.get("channel_handle") or "").lstrip("@").lower()
        if config.profile and handle and handle != config.profile:
            warnings.append(
                f"authenticated channel handle @{handle} does not match "
                f"profile {config.profile!r}; check you authorized the "
                "intended channel"
            )
    checks["warnings"] = warnings
    checks["ok"] = not warnings
    _print_json(checks)
    return 0 if checks["ok"] else 1


def _add_profile(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--profile",
        help="named channel profile, e.g. twoballloop "
             "(profiles/<name>/ + state/<name>.sqlite3)",
    )


def _add_metadata(parser: argparse.ArgumentParser, *, title_required: bool) -> None:
    parser.add_argument("--title", required=title_required)
    parser.add_argument("--description", default=None)
    parser.add_argument("--description-file", default=None)
    parser.add_argument(
        "--tags", action="append", default=None,
        help="comma-separated tags; repeatable",
    )
    parser.add_argument(
        "--privacy", choices=PRIVACY_CHOICES, default=DEFAULT_PRIVACY,
        help="visibility (default public: visible to everyone; "
             "pass private|unlisted to override)",
    )
    parser.add_argument(
        "--category-id", default="24",
        help="numeric YouTube category id (default 24 Entertainment)",
    )
    parser.add_argument(
        "--made-for-kids", action=argparse.BooleanOptionalAction,
        default=False,
        help="selfDeclaredMadeForKids (default false for these "
             "simulation videos; pass --made-for-kids if directed at kids)",
    )
    parser.add_argument(
        "--contains-synthetic-media",
        action=argparse.BooleanOptionalAction, default=False,
        help="disclose realistic synthetic/altered content "
             "(default false: code-made non-realistic animation)",
    )
    parser.add_argument(
        "--notify-subscribers", action=argparse.BooleanOptionalAction,
        default=False,
        help="notify subscribers (default false)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="publish.py",
        description="Upload a local video to YouTube (Shorts) via the "
                    "official Data API v3 resumable upload.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="ffprobe + metadata checks, no upload")
    _add_profile(p)
    p.add_argument("video")
    p.add_argument("--ffprobe", type=Path, default=None)
    p.add_argument("--strict", action="store_true",
                   help="treat warnings (e.g. not Shorts-shaped) as errors")
    _add_metadata(p, title_required=False)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("publish", help="upload one video (ledger-guarded)")
    _add_profile(p)
    p.add_argument("video")
    p.add_argument("--ffprobe", type=Path, default=None)
    p.add_argument("--strict", action="store_true")
    p.add_argument("--dry-run", action="store_true",
                   help="validate and print the plan; no API call")
    p.add_argument("--poll-attempts", type=int, default=10)
    p.add_argument("--poll-delay", type=float, default=5.0)
    _add_metadata(p, title_required=True)
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("resume", help="resume/reconcile an existing upload")
    _add_profile(p)
    p.add_argument("video", nargs="?", default=None)
    p.add_argument("--sha256", default=None)
    p.add_argument("--ffprobe", type=Path, default=None)
    p.add_argument("--poll-attempts", type=int, default=10)
    p.add_argument("--poll-delay", type=float, default=5.0)
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("status", help="ledger status for one video")
    _add_profile(p)
    p.add_argument("video", nargs="?", default=None)
    p.add_argument("--sha256", default=None)
    p.add_argument("--ffprobe", type=Path, default=None)
    p.add_argument("--online", action="store_true",
                   help="also refresh processing status from YouTube")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("list", help="recent uploads in the profile ledger")
    _add_profile(p)
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("doctor", help="local setup checks")
    _add_profile(p)
    p.add_argument("--ffprobe", type=Path, default=None)
    p.add_argument("--online", action="store_true",
                   help="verify token and show authenticated channel")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("auth", help="OAuth consent flow; writes token.json")
    _add_profile(p)
    p.add_argument("--port", type=int, default=0,
                   help="localhost redirect port (default: pick free)")
    p.set_defaults(func=cmd_auth)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PublishError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
