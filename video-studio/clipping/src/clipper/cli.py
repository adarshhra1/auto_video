"""Single CLI command layer (argparse): doctor, discover, run, status, retry, review, report."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from clipper import __version__
from clipper.config import Config, load_config, load_secrets, redact
from clipper.doctor import run_doctor, write_environment_report
from clipper.media.render import render_candidate
from clipper.paths import PROJECT_ROOT, atomic_write_json, atomic_write_text, iso_utc, utcnow
from clipper.review.app import create_app
from clipper.review.approvals import review_statistics
from clipper.run_controller import (
    RunController,
    load_rights_policy,
    new_run_id,
    retry_failed,
)
from clipper.storage import db as dbmod
from clipper.storage.repositories import Repository
from clipper.telemetry.resource_monitor import sample_resources
from clipper.telemetry.structured_log import StructuredLog
from clipper.twitch.auth import AuthForbidden, AuthRequired, TwitchAuth
from clipper.twitch.discovery import DiscoveryService
from clipper.twitch.helix import HelixClient
from clipper.twitch.oauth import DEFAULT_REDIRECT_URI, run_user_oauth_login


def _assert_project_venv() -> None:
    if ".venv" not in sys.executable:
        raise SystemExit(
            f"refusing to run with non-project interpreter {sys.executable!r}; "
            "use scripts/clipper (repo .venv) or the repo .venv/bin/python explicitly"
        )


def _open_repo(config: Config, base_dir: Path) -> tuple[Repository, Any]:
    conn = dbmod.connect(base_dir / "state.sqlite")
    return Repository(conn), conn


def _twitch_stack(config: Config, base_dir: Path, secrets: dict[str, str], log: StructuredLog,
                  secrets_file: Path | None = None):
    auth = TwitchAuth(
        client_id=secrets.get("TWITCH_CLIENT_ID"),
        client_secret=secrets.get("TWITCH_CLIENT_SECRET"),
        user_access_token=secrets.get("TWITCH_USER_ACCESS_TOKEN"),
        user_login=secrets.get("TWITCH_USER_LOGIN"),
        user_refresh_token=secrets.get("TWITCH_USER_REFRESH_TOKEN"),
        secrets_file=secrets_file,
    )
    helix = HelixClient(auth)
    discovery = DiscoveryService(helix, config, base_dir)
    return auth, helix, discovery


def cmd_oauth_login(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    secrets_path = (
        Path(args.secrets_file).expanduser()
        if args.secrets_file
        else Path(os.environ.get("CLIPPER_SECRETS_FILE", str(PROJECT_ROOT / "secrets.env"))).expanduser()
    )
    environ = dict(os.environ)
    if secrets_path.exists():
        environ["CLIPPER_SECRETS_FILE"] = str(secrets_path)
    secrets = load_secrets(environ)
    try:
        result = run_user_oauth_login(
            client_id=secrets.get("TWITCH_CLIENT_ID", ""),
            client_secret=secrets.get("TWITCH_CLIENT_SECRET", ""),
            redirect_uri=args.redirect_uri,
            secrets_file=secrets_path,
            open_browser=not args.no_browser,
            timeout_seconds=args.timeout,
        )
        payload = {
            "login": result.login,
            "user_id": result.user_id,
            "scopes": list(result.scopes),
            "expires_in": result.expires_in,
            "secrets_file": result.secrets_file,
            "token_saved": True,
            "refresh_token_saved": result.refresh_token_saved,
        }
        print(json.dumps(redact(payload, secrets), indent=2))
        return 0
    except AuthRequired as exc:
        print(json.dumps({"error": "auth_required", "message": str(exc)}, indent=2))
        return 2
    except AuthForbidden as exc:
        print(json.dumps({"error": "auth_forbidden", "message": str(exc)}, indent=2))
        return 3


def cmd_doctor(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    secrets = load_secrets()
    report = run_doctor(config, base_dir, online=args.online, secrets=secrets)
    if args.write_report:
        path = write_environment_report(report)
        report["environment_report_path"] = str(path)
    print(json.dumps(report, indent=2, default=str))
    return 0 if report["passed"] else 1


def cmd_discover(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    secrets = load_secrets()
    log = StructuredLog(PROJECT_ROOT / "logs" / "clipper.jsonl", secrets=secrets)
    try:
        auth, helix, discovery = _twitch_stack(config, base_dir, secrets, log)
        discover_id = f"discover-{utcnow().strftime('%Y%m%d-%H%M%S')}"
        live = discovery.discover_live(discover_id)
        vods = discovery.discover_vods(discover_id, live_creators=[s for s in live.streams if s.get("selected")])
        result = {
            "discover_id": discover_id,
            "live_count": len(live.streams),
            "selected_live": [s for s in live.streams if s.get("selected")],
            "live_coverage": live.coverage,
            "vod_count": len(vods["vods"]),
            "vod_coverage": vods["coverage"],
            "vods_top": vods["vods"][:20],
            "snapshots": str(base_dir / "discovery" / discover_id),
        }
        print(json.dumps(redact(result, secrets), indent=2, default=str))
        return 0
    except AuthRequired as exc:
        print(json.dumps({"error": "auth_required", "message": str(exc)}, indent=2))
        return 2
    except AuthForbidden as exc:
        print(json.dumps({"error": "auth_forbidden", "message": str(exc)}, indent=2))
        return 3


def cmd_run(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    secrets = load_secrets()
    log = StructuredLog(PROJECT_ROOT / "logs" / "clipper.jsonl", secrets=secrets)
    rights_policy = load_rights_policy(Path(args.rights_policy)) if args.rights_policy else None
    fixture_dir = Path(args.fixture_dir) if args.fixture_dir else None
    helix = discovery = None
    auth = None
    secrets_path = Path(
        os.environ.get("CLIPPER_SECRETS_FILE", str(PROJECT_ROOT / "secrets.env"))
    ).expanduser()
    if fixture_dir is None:
        try:
            auth, helix, discovery = _twitch_stack(config, base_dir, secrets, log, secrets_file=secrets_path)
        except Exception as exc:
            print(json.dumps({"error": "setup_failed", "message": str(exc)}))
            return 2
    run_id = args.run_id or new_run_id()
    controller = RunController(
        config, base_dir=base_dir, helix=helix, discovery=discovery, log=log, secrets=secrets,
        fixture_dir=fixture_dir, rights_policy=rights_policy, source_ids=args.source_id,
        auth=auth, secrets_file=secrets_path,
    )
    summary = controller.run(run_id=run_id)
    print(json.dumps(redact(summary, secrets), indent=2, default=str))
    if summary.get("status") == "blocked_auth":
        return 2
    if summary.get("status") == "failed":
        return 1
    if not args.no_review and summary.get("counts", {}).get("selected", 0) > 0:
        return _serve_review(config, base_dir, run_id, args.port)
    return 0


def _serve_review(config: Config, base_dir: Path, run_id: str | None, port: int) -> int:
    if config.review_bind_host != "127.0.0.1":
        raise SystemExit("review UI may only bind to 127.0.0.1")
    import uvicorn

    repo, _ = _open_repo(config, base_dir)
    app = create_app(repo, config, run_id=run_id)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def cmd_status(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    repo, _ = _open_repo(config, base_dir)
    run = repo.get_run(args.run_id) if args.run_id else repo.latest_run()
    if not run:
        print(json.dumps({"status": "no_runs"}))
        return 0
    sources = repo.list_sources(run["run_id"])
    candidates = repo.list_candidates(run["run_id"])
    renders = repo.list_renders(run["run_id"])
    resource = sample_resources(base_dir, config)
    payload = {
        "run_id": run["run_id"], "status": run["status"], "started_at": run["started_at"],
        "ended_at": run["ended_at"],
        "sources": {
            "total": len(sources),
            "active": [s["source_id"] for s in sources if s["acquisition_status"] in {"queued", "selected", "capturing"}],
            "by_status": _count(sources, "acquisition_status"),
            "by_disposition": _count(sources, "disposition"),
        },
        "candidates": {
            "total": len(candidates),
            "by_status": _count(candidates, "status"),
            "selected": sum(1 for c in candidates if c.get("final_rank")),
        },
        "renders": {"total": len(renders), "by_status": _count(renders, "status"),
                    "qc_status": _count(renders, "qc_status")},
        "review": review_statistics(repo, run["run_id"])["counts"],
        "resources": resource.as_dict(),
        "resource_samples": [
            dict(r) for r in repo.conn.execute(
                "SELECT * FROM resource_samples WHERE run_id = ? ORDER BY sampled_at DESC LIMIT 5",
                (run["run_id"],),
            ).fetchall()
        ],
        "failures_unresolved": len(repo.list_failures(run["run_id"])),
        "summary": json.loads(run["summary_json"]) if run.get("summary_json") else None,
    }
    print(json.dumps(payload, indent=2, default=str))
    return 0


def _count(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key))
        out[value] = out.get(value, 0) + 1
    return out


def cmd_retry(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    if not args.failed:
        print(json.dumps({"error": "only --failed is supported in v1"}))
        return 2
    repo, _ = _open_repo(config, base_dir)
    rights_policy = load_rights_policy(Path(args.rights_policy)) if args.rights_policy else None
    result = retry_failed(repo, config, base_dir, run_id=args.run_id, rights_policy=rights_policy)
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_review(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    run_id = args.run_id
    if not run_id:
        repo, _ = _open_repo(config, base_dir)
        latest = repo.latest_run()
        run_id = latest["run_id"] if latest else None
    return _serve_review(config, base_dir, run_id, args.port)


def cmd_compare_templates(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    repo, _ = _open_repo(config, base_dir)
    run_id = args.run_id
    candidate_uid = args.candidate_uid
    if not candidate_uid:
        renders = [r for r in repo.list_renders(run_id) if r.get("status") == "complete"]
        if not renders:
            print(json.dumps({"error": "no_completed_render_to_compare", "run_id": run_id}))
            return 2
        candidate_uid = renders[0]["candidate_uid"]
    candidate = repo.get_candidate(candidate_uid)
    if not candidate:
        print(json.dumps({"error": "candidate_not_found", "candidate_uid": candidate_uid}))
        return 2
    rights_policy = load_rights_policy(Path(args.rights_policy)) if args.rights_policy else None
    results = []
    for template_id in [t.strip() for t in args.templates.split(",") if t.strip()]:
        result = render_candidate(
            repo, config, run_id, candidate, template_id=template_id,
            base_dir=base_dir, rights_policy=rights_policy,
        )
        results.append({
            "template_id": template_id, "status": result.get("status"),
            "output_path": result.get("output_path"), "poster_path": result.get("poster_path"),
            "sidecar_path": result.get("sidecar_path"), "output_checksum": result.get("output_checksum"),
            "error": result.get("error"), "reused": result.get("reused", False),
        })
    print(json.dumps({
        "run_id": run_id, "candidate_uid": candidate_uid, "results": results,
        "note": "Local visual comparison only; no template is auto-published or approved.",
    }, indent=2, default=str))
    return 0


def cmd_report(args: argparse.Namespace, config: Config, base_dir: Path) -> int:
    repo, _ = _open_repo(config, base_dir)
    run = repo.get_run(args.run_id)
    if not run:
        print(json.dumps({"error": "run_not_found", "run_id": args.run_id}))
        return 2
    summary = json.loads(run["summary_json"]) if run.get("summary_json") else {}
    candidates = repo.list_candidates(args.run_id)
    renders = repo.list_renders(args.run_id)
    stats = review_statistics(repo, args.run_id)
    resources = [dict(r) for r in repo.conn.execute(
        "SELECT * FROM resource_samples WHERE run_id = ? ORDER BY sampled_at", (args.run_id,)
    ).fetchall()]
    report = {
        "run_id": args.run_id, "status": run["status"], "started_at": run["started_at"],
        "ended_at": run["ended_at"], "config_hash": run["config_hash"],
        "score_version": run["score_version"], "summary": summary,
        "score_breakdown": [
            {"candidate_uid": c["candidate_uid"], "rank": c["final_rank"], "score": c["total_score"],
             "coverage": c["coverage"], "lane": c["lane"],
             "components": (c.get("score") or {}).get("components")}
            for c in candidates if c.get("final_rank")
        ],
        "review": stats,
        "resources": resources,
        "failures": repo.list_failures(args.run_id),
    }
    out_dir = base_dir / "reports" / args.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    atomic_write_json(json_path, report)
    lines = [
        f"# Clipping Run Report — {args.run_id}", "",
        f"- Status: **{run['status']}**",
        f"- Started: {run['started_at']}",
        f"- Ended: {run['ended_at']}",
        f"- Config hash: `{run['config_hash']}`",
        f"- Score version: `{run['score_version']}`",
        f"- Counts: `{json.dumps(summary.get('counts', {}))}`", "",
        "## Selected candidates and score breakdown", "",
        "| Rank | Candidate | Score | Coverage | Lane | Components |", "| ---: | --- | ---: | ---: | --- | --- |",
    ]
    for row in report["score_breakdown"]:
        comps = ", ".join(
            f"{k}={v.get('normalized')} (w {v.get('weight')})"
            for k, v in (row["components"] or {}).items() if isinstance(v, dict) and k != "coverage"
        )
        lines.append(f"| {row['rank']} | `{row['candidate_uid']}` | {row['score']} | {row['coverage']} | {row['lane']} | {comps} |")
    lines += ["", "## Review statistics", "", "```json", json.dumps(stats["counts"], indent=2), "```", "",
              "## Resource metrics", "", "```json", json.dumps(resources, indent=2, default=str), "```", "",
              "Publishing disabled. Approvals are checksum-bound and do not grant rights."]
    atomic_write_text(md_path, "\n".join(lines) + "\n")
    print(json.dumps({"report_json": str(json_path), "report_md": str(md_path)}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clipper", description="Local offline Twitch clipping pipeline (manual runs)")
    parser.add_argument("--version", action="version", version=f"clipper {__version__}")
    parser.add_argument("--config-dir", default=str(PROJECT_ROOT / "config"))
    parser.add_argument("--local-config", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="check venv, packages, FFmpeg, auth presence, disk, config")
    p.add_argument("--online", action="store_true")
    p.add_argument("--write-report", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("discover", help="list eligible live streams and recent VODs without acquiring media")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("oauth-login", help="complete user OAuth consent (scope user:read:chat) and store token locally")
    p.add_argument("--redirect-uri", default=DEFAULT_REDIRECT_URI,
                   help="local loopback redirect URI registered in the Twitch developer app")
    p.add_argument("--secrets-file", default=None, help="ignored chmod-600 secrets file to update")
    p.add_argument("--no-browser", action="store_true", help="print the authorize URL instead of opening a browser")
    p.add_argument("--timeout", type=float, default=300.0, help="seconds to wait for the browser callback")
    p.set_defaults(func=cmd_oauth_login)

    p = sub.add_parser("run", help="manually trigger one complete bounded run")
    p.add_argument("--run-id", default=None)
    p.add_argument("--fixture-dir", "--offline-fixture", dest="fixture_dir", default=None,
                   help="local fixture source manifest for offline/pilot runs")
    p.add_argument("--rights-policy", default=None, help="JSON rights ledger policy (fail-closed if absent)")
    p.add_argument("--source-id", action="append", default=None,
                   help="restrict this manual run to a discovered live/VOD source id (repeatable)")
    p.add_argument("--no-review", action="store_true", help="do not launch local review UI after run")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("status", help="active sources, queue, progress, resources, failures")
    p.add_argument("--run-id", default=None)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("retry", help="retry eligible transient failures without duplicating work")
    p.add_argument("--failed", action="store_true")
    p.add_argument("--run-id", default=None)
    p.add_argument("--rights-policy", default=None)
    p.set_defaults(func=cmd_retry)

    p = sub.add_parser("review", help="open local 127.0.0.1 review gallery")
    p.add_argument("--run-id", default=None)
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("compare-templates", help="render one real candidate with alternative templates for visual comparison")
    p.add_argument("--run-id", required=True)
    p.add_argument("--candidate-uid", default=None)
    p.add_argument("--templates", default="blur_fit,dual_view")
    p.add_argument("--rights-policy", default=None)
    p.set_defaults(func=cmd_compare_templates)

    p = sub.add_parser("report", help="export run summary, score breakdown, resource metrics, review stats")
    p.add_argument("run_id")
    p.set_defaults(func=cmd_report)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _assert_project_venv()
    try:
        config = load_config(Path(args.config_dir), Path(args.local_config) if args.local_config else None)
    except Exception as exc:
        print(json.dumps({"error": "invalid_config", "message": str(exc)}))
        return 2
    base_dir = PROJECT_ROOT / "data"
    return int(args.func(args, config, base_dir))


if __name__ == "__main__":
    raise SystemExit(main())
