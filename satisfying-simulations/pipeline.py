#!/usr/bin/env python3
"""Satisfying Simulation Engine pipeline CLI (setup-complete, build on demand).

Commands map to runbook phases. None of these commands creates a video unless a
build was explicitly requested and a Gate 1-2 theme module exists.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sse.assets import (  # noqa: E402
    AssetError,
    list_assets,
    load_asset,
    refresh_index,
    register_asset_dir,
    scaffold_asset,
    verify_asset,
)
from sse.audio.synth import synthesize_audio  # noqa: E402
from sse.bake.baker import bake_simulation  # noqa: E402
from sse.export.exporter import mux_master  # noqa: E402
from sse.export.verify import verify_export  # noqa: E402
from sse.finalize import finalize_run  # noqa: E402
from sse.music import (  # noqa: E402
    mix_music_under_clicks,
    music_config,
    require_music_file,
)
from sse.rendering.artifacts import extract_cover, make_contact_sheet  # noqa: E402
from sse.rendering.renderer import render_from_bake  # noqa: E402
from sse.run import create_run, file_sha256, load_and_validate_spec, update_manifest  # noqa: E402
from sse.simulation.engine import SwordSplitterEngine  # noqa: E402
from sse.simulation.payoff_tuning import tune_payoff_speed  # noqa: E402
from sse.simulation.seed_search import evaluate_seed, search_seeds  # noqa: E402
from sse.spec_builder import build_spec, refresh_spec_index  # noqa: E402
from sse.validation.doctor import run_doctor  # noqa: E402
from sse.validation.qa import evaluate_qa  # noqa: E402
from sse.validation.spec import validate_spec  # noqa: E402


def _print(payload: Any) -> None:
    print(json.dumps(payload, indent=2))


def _run_spec(run_dir: Path) -> tuple[dict[str, Any], Path]:
    run_dir = Path(run_dir)
    spec_path = run_dir / "spec.json"
    spec = load_and_validate_spec(spec_path)
    return spec, spec_path


def cmd_doctor(args: argparse.Namespace) -> int:
    report = run_doctor()
    _print(report if args.json else {
        "passed": report["passed"],
        "errors": report["errors"],
        "python": report["python"],
        "packages": report["packages"],
        "ffmpeg": report["ffmpeg"],
        "ffprobe": report["ffprobe"],
    })
    return 0 if report["passed"] else 1


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        errors = [f"cannot parse JSON: {exc}"]
    else:
        errors = validate_spec(spec)
    _print({"spec": str(args.spec), "valid": not errors, "errors": errors})
    return 0 if not errors else 1


def cmd_new_run(args: argparse.Namespace) -> int:
    run_dir = create_run(
        Path(args.spec),
        video_id=args.video_id,
        runs_dir=Path(args.runs_dir) if args.runs_dir else None,
        asset_id=args.asset,
        reuse_existing=getattr(args, 'reuse_existing', False),
    )
    _print({"run_dir": str(run_dir), "manifest": str(run_dir / "manifest.json")})
    return 0


def _parse_grid(raw: str | None) -> list[float] | None:
    if not raw:
        return None
    return [float(v) for v in raw.split(",") if v.strip()]


def cmd_new_spec(args: argparse.Namespace) -> int:
    try:
        spec, rel_path = build_spec(
            args.base,
            video_id=args.video_id,
            title=args.title,
            asset_id=args.asset,
            seed=args.seed,
            duration=args.duration,
            speed_multiplier=args.speed_multiplier,
            bounce_multiplier=args.bounce_multiplier,
            override_request=args.override_request,
            sets=args.set,
            output=args.out,
            overwrite=args.overwrite,
            tune_payoff=args.tune_payoff,
            payoff_grid=_parse_grid(args.payoff_grid),
        )
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        _print({"created": False, "error": str(exc)})
        return 1
    _print({
        "created": True,
        "video_id": spec["video_id"],
        "spec": str(rel_path),
        "asset_id": spec["visual_design"].get("asset_id"),
        "seed": spec["seed"],
        "duration_seconds": spec["duration_seconds"],
        "payoff_tuning": spec.get("payoff_tuning"),
    })
    return 0


def cmd_tune_payoff(args: argparse.Namespace) -> int:
    """Grid-tune mover speed for a 32-40s burst on the exact spec.

    Writes the tuned spec to --out (or back in place with
    --in-place). Grid multipliers are relative to the spec's current
    mover speed, so re-tuning an already tuned spec searches around
    its tuned speed. Music is evaluated exactly as final: enabled
    music couples to the mover, disabled music is clicks-only.
    """
    spec_path = Path(args.spec)
    spec = load_and_validate_spec(spec_path)
    require_music_file(spec)
    tuning = tune_payoff_speed(
        spec,
        seed=args.seed,
        grid_multipliers=_parse_grid(args.payoff_grid),
    )
    errors = validate_spec(spec)
    if errors:
        _print({"tuned": False, "errors": errors})
        return 1
    out_path = spec_path if args.in_place else Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _print({
        "tuned": True,
        "spec": str(out_path),
        "status": tuning["status"],
        "chosen_multiplier": tuning["chosen_multiplier"],
        "chosen_mover_speed": tuning["chosen_mover_speed"],
        "chosen_burst_seconds": tuning["chosen_burst_seconds"],
        "chosen_first_split_seconds": tuning["chosen_first_split_seconds"],
        "chosen_peak_entity_count": tuning["chosen_peak_entity_count"],
        "attempts": tuning["attempts"],
    })
    return 0 if tuning["status"] in (
        "burst_in_target_window", "burst_within_max") else 1


def _split_csv(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def cmd_assets(args: argparse.Namespace) -> int:
    action = args.action
    target = args.target
    asset_id = args.asset_id or target
    if action == "list":
        assets = list_assets()
        _print({
            "assets_dir": "assets/themes",
            "count": len(assets),
            "assets": assets,
        })
        return 0
    if action == "show":
        if not asset_id:
            _print({"error": "assets show requires an asset id"})
            return 1
        meta = load_asset(asset_id)
        meta.pop("_dir", None)
        _print(meta)
        return 0
    if action == "verify":
        report = verify_asset(asset_id)
        _print(report)
        return 0 if report["passed"] else 1
    if action == "refresh":
        _print(refresh_index())
        return 0
    if action == "register":
        dir_path = args.dir or (Path(target) if target else None)
        if dir_path is None:
            _print({"registered": False, "error": "assets register requires --dir <path>"})
            return 1
        try:
            meta = register_asset_dir(
                dir_path,
                asset_id=asset_id or dir_path.name,
                name=args.name,
                description=args.description,
                default_spec=args.default_spec,
                source_run=args.source_run,
                tags=_split_csv(args.tags),
                version=args.version,
                palette=_split_csv(args.palette),
                background=args.background,
                generation_colors=_split_csv(args.generation_colors),
                notes=args.notes,
                main_asset=args.main_asset,
                main_asset_image=args.main_asset_image,
            )
        except AssetError as exc:
            _print({"registered": False, "error": str(exc)})
            return 1
        meta.pop("_dir", None)
        _print({"registered": True, "asset": meta})
        return 0
    if action == "scaffold":
        if not asset_id:
            _print({"created": False, "error": "assets scaffold requires an asset id"})
            return 1
        try:
            asset_dir = scaffold_asset(
                asset_id,
                name=args.name or asset_id.replace("-", " ").title(),
                description=args.description or "",
            )
        except AssetError as exc:
            _print({"created": False, "error": str(exc)})
            return 1
        _print({
            "created": True,
            "asset_dir": str(asset_dir),
            "next": [
                "Complete design_sheet.md and theme.py",
                "Add make_design_prototypes.py and generate prototypes/*.png",
                f"Run: pipeline.py assets register --dir {asset_dir} --asset-id {asset_id}",
            ],
        })
        return 0
    raise ValueError(f"unknown assets action: {action}")


def cmd_specs_index(args: argparse.Namespace) -> int:
    _print(refresh_spec_index())
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    _print(finalize_run(Path(args.run_dir)))
    return 0


def cmd_simulate(args: argparse.Namespace) -> int:
    spec = load_and_validate_spec(Path(args.spec))
    engine = SwordSplitterEngine(spec, seed=args.seed)
    ok = engine.run(args.max_seconds)
    types: dict[str, int] = {}
    for event in engine.event_log.events:
        types[event["type"]] = types.get(event["type"], 0) + 1
    _print({
        "seed": engine.seed,
        "ok": ok,
        "state": engine.state,
        "time_s": round(engine.time_s, 4),
        "first_split_time_s": engine.first_split_time,
        "burst_time_s": engine.burst_time,
        "payoff_time_s": engine.burst_time,
        "entity_count": engine.entity_count,
        "fill_ratio": round(engine.fill_ratio, 6),
        "safety_violations": engine.safety_violations[:5],
        "event_types": types,
        "event_log_sha256": engine.event_log.sha256(),
    })
    return 0 if ok else 1


def cmd_seed_search(args: argparse.Namespace) -> int:
    if args.run_dir:
        spec, _ = _run_spec(Path(args.run_dir))
        out_dir = Path(args.run_dir)
    else:
        spec = load_and_validate_spec(Path(args.spec))
        out_dir = None
    require_music_file(spec)  # fail before long work if track missing
    if args.single_seed is not None:
        result = evaluate_seed(spec, args.single_seed)
        _print(result)
        return 0 if result["valid"] else 1
    summary = search_seeds(
        spec,
        seed_start=args.seed_start,
        seed_end=args.seed_end,
        out_dir=out_dir,
    )
    if out_dir is not None and summary.get("selected") is not None:
        update_manifest(out_dir, {
            "seed_search": {
                "path": "seed-search.jsonl",
                "candidates": summary["candidates"],
                "valid_candidates": summary["valid_candidates"],
            },
            "selected_seed": summary["selected"]["seed"],
            "hashes": {"event_log_sha256": summary["selected"]["event_log_sha256"]},
        })
    _print({
        "candidates": summary["candidates"],
        "valid_candidates": summary["valid_candidates"],
        "selected": summary["selected"],
        "seed_search_path": summary.get("seed_search_path"),
        "selected_seed_path": summary.get("selected_seed_path"),
    })
    return 0 if summary["selected"] is not None else 1


def cmd_bake(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    spec, spec_path = _run_spec(run_dir)
    require_music_file(spec)  # fail before long work if track missing
    seed = args.seed
    if seed is None:
        selected_path = run_dir / "selected-seed.json"
        if selected_path.exists():
            selected = json.loads(selected_path.read_text(encoding="utf-8"))
            seed = selected.get("selected_seed")
    result = bake_simulation(spec, seed=seed, run_dir=run_dir)
    meta = result["meta"]
    update_manifest(run_dir, {
        "status": "baked",
        "spec": {"sha256": file_sha256(spec_path)},
        "selected_seed": meta["seed"],
        "artifacts": {
            "events": "events.jsonl",
            "bake": "baked/bake.json",
            "frames": "baked/frames.jsonl.gz",
        },
        "hashes": {
            "event_log_sha256": meta["event_log_sha256"],
            "state_hash": meta["state_hash"],
        },
        "bake": meta,
    })
    _print(meta)
    return 0


def cmd_audio(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    spec, _ = _run_spec(run_dir)
    meta = json.loads((run_dir / "baked" / "bake.json").read_text(encoding="utf-8"))
    events = []
    with (run_dir / "events.jsonl").open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                events.append(json.loads(line))
    out_wav = run_dir / "audio" / "audio_master.wav"
    event_map = run_dir / "audio" / "audio_event_map.json"
    loop_seconds = float((meta.get("loop_transition") or {}).get("seconds", 0.0))
    audio_duration = float(meta["duration_seconds"]) + loop_seconds
    # spec.music: clear failure before synthesis if the track is missing.
    song_path = require_music_file(spec)
    music_cfg = music_config(spec)
    clicks_wav = run_dir / "audio" / "audio_clicks.wav" if song_path else out_wav
    stats = synthesize_audio(
        events,
        audio_duration,
        spec["simulation"]["audio"],
        seed=int(meta["seed"]),
        out_wav=clicks_wav,
        event_map_path=event_map,
    )
    stats["presentation_fade_seconds"] = loop_seconds
    artifacts = {
        "audio_master": "audio/audio_master.wav",
        "audio_event_map": "audio/audio_event_map.json",
    }
    if song_path is not None:
        # Song trimmed/faded/scaled under clicks -> audio_master.wav;
        # exporter loudnorms (-14 LUFS) and AAC-encodes from there.
        stats["music"] = mix_music_under_clicks(
            clicks_wav, song_path, out_wav, audio_duration, music_cfg
        )
        artifacts["audio_clicks"] = "audio/audio_clicks.wav"
    else:
        stats["music"] = {"enabled": False}
    update_manifest(run_dir, {
        "status": "audio_synthesized",
        "artifacts": artifacts,
        "audio": stats,
    })
    _print(stats)
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    spec, _ = _run_spec(run_dir)
    suffix = "-preview-video-only.mp4" if args.preview else "-video-only.mp4"
    out_path = run_dir / "exports" / f"{Path(spec['output_name']).stem}{suffix}"
    report = render_from_bake(run_dir, out_path, spec, preview=args.preview)
    update_manifest(run_dir, {
        "status": "rendered_video_only",
        "artifacts": {"video_only": str(out_path.relative_to(run_dir))},
        "render": report,
    })
    _print(report)
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    spec, _ = _run_spec(run_dir)
    video_only = run_dir / "exports" / f"{Path(spec['output_name']).stem}-video-only.mp4"
    if args.video_only:
        video_only = Path(args.video_only)
    audio_wav = run_dir / "audio" / "audio_master.wav"
    out_path = run_dir / "exports" / spec["output_name"]
    report = mux_master(video_only, audio_wav, out_path, spec, verify=True)
    if not report.get("written") or not report["verify"]["passed"]:
        # Preserve any prior valid export, manifest final_mp4/hash and status.
        fail_path = run_dir / "qa" / "export_failure_report.json"
        fail_path.parent.mkdir(parents=True, exist_ok=True)
        fail_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        update_manifest(run_dir, {
            "last_export_attempt": {
                "passed": False,
                "written": False,
                "errors": report["verify"]["errors"],
                "report_path": "qa/export_failure_report.json",
            },
        })
        _print(report)
        return 1
    verify_path = run_dir / "qa" / "verify_report.json"
    verify_path.write_text(json.dumps(report["verify"], indent=2) + "\n", encoding="utf-8")
    update_manifest(run_dir, {
        "status": "exported_verified",
        "artifacts": {
            "final_mp4": str(out_path.relative_to(run_dir)),
            "verify_report": "qa/verify_report.json",
        },
        "hashes": {"output_sha256": file_sha256(out_path)},
        "verify": report["verify"],
        "last_export_attempt": {"passed": True, "written": True, "errors": []},
    })
    _print(report)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8")) if args.spec else None
    report = verify_export(Path(args.video), spec)
    _print(report)
    return 0 if report["passed"] else 1


def _artifact_ref(run_dir: Path, path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(run_dir).resolve()))
    except ValueError:
        return str(path)


def cmd_contact_sheet(args: argparse.Namespace) -> int:
    percentages = [0, 5, 10, 25, 50, 75, 90, 95, 100]
    report = make_contact_sheet(
        Path(args.video),
        Path(args.out),
        duration_seconds=float(args.duration),
        percentages=percentages,
    )
    if args.run_dir:
        run_dir = Path(args.run_dir)
        update_manifest(run_dir, {
            "artifacts": {"contact_sheet": _artifact_ref(run_dir, Path(args.out))},
        })
    _print(report)
    return 0


def cmd_cover(args: argparse.Namespace) -> int:
    report = extract_cover(Path(args.video), Path(args.out), float(args.time))
    if args.run_dir:
        run_dir = Path(args.run_dir)
        update_manifest(run_dir, {
            "artifacts": {"cover": _artifact_ref(run_dir, Path(args.out))},
        })
    _print(report)
    return 0


def cmd_qa(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    spec, _ = _run_spec(run_dir)
    scores = json.loads(Path(args.scores).read_text(encoding="utf-8"))
    report = evaluate_qa(spec, scores)
    out_path = run_dir / "qa" / "qa_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    update_manifest(run_dir, {
        "status": "qa_recorded",
        "artifacts": {"qa_report": "qa/qa_report.json"},
        "qa": {"score": report["total_score"], "passed": report["passed"], "defects": report["errors"]},
    })
    _print(report)
    return 0 if report["passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Satisfying Simulation Engine pipeline CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="Check repo-local environment")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("validate", help="Validate a v2 concept spec")
    p.add_argument("spec", type=Path)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("new-run", help="Create timestamped run directory from a validated spec")
    p.add_argument("spec", type=Path)
    p.add_argument("--video-id", default=None)
    p.add_argument("--runs-dir", default=None)
    p.add_argument("--asset", default=None, help="Reusable asset id to materialize into the run")
    p.add_argument("--reuse-existing", action="store_true",
                   help="Retry: reuse existing run folder, refresh spec.json")
    p.set_defaults(func=cmd_new_run)

    p = sub.add_parser("new-spec", help="Create a new approved spec from an existing base spec")
    p.add_argument("--base", required=True, help="Base spec path or approved spec video_id")
    p.add_argument("--video-id", required=True)
    p.add_argument("--title", default=None)
    p.add_argument("--asset", default=None, help="Asset id to reference (defaults to base asset)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--duration", type=float, default=None)
    p.add_argument("--speed-multiplier", type=float, default=None)
    p.add_argument("--bounce-multiplier", type=float, default=None)
    p.add_argument("--override-request", default=None)
    p.add_argument("--set", action="append", default=[], help="Repeatable path=json_value override")
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--tune-payoff", action="store_true",
                   help="Grid-tune mover speed for a 32-40s burst (<=42.5s ok) on the exact built spec")
    p.add_argument("--payoff-grid", default=None,
                   help="Comma-separated mover speed multipliers for --tune-payoff")
    p.set_defaults(func=cmd_new_spec)

    p = sub.add_parser("tune-payoff", help="Grid-tune mover speed for a 32-40s burst on an existing spec")
    p.add_argument("spec", type=Path)
    dest = p.add_mutually_exclusive_group(required=True)
    dest.add_argument("--out", type=Path, default=None, help="Write tuned spec here")
    dest.add_argument("--in-place", action="store_true", help="Rewrite the spec file with the tuned speed")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--payoff-grid", default=None,
                   help="Comma-separated mover speed multipliers (relative to current speed)")
    p.set_defaults(func=cmd_tune_payoff)

    p = sub.add_parser("assets", help="Inspect and manage reusable visual assets")
    p.add_argument(
        "action",
        choices=["list", "show", "verify", "register", "scaffold", "refresh"],
    )
    p.add_argument("target", nargs="?", default=None, help="Asset id or directory")
    p.add_argument("--asset-id", default=None, help="Explicit asset id")
    p.add_argument("--dir", type=Path, default=None, help="Asset directory for register")
    p.add_argument("--name", default=None)
    p.add_argument("--description", default=None)
    p.add_argument("--default-spec", default=None)
    p.add_argument("--source-run", default=None)
    p.add_argument("--version", default=None)
    p.add_argument("--tags", default=None, help="Comma-separated tags")
    p.add_argument("--palette", default=None, help="Comma-separated hex colours")
    p.add_argument("--background", default=None)
    p.add_argument("--generation-colors", default=None, help="Comma-separated hex colours")
    p.add_argument("--notes", default=None)
    p.add_argument("--main-asset", default=None, help="Hero main asset name (e.g. ceremonial sword blade)")
    p.add_argument("--main-asset-image", default=None, help="Asset-relative hero image path")
    p.set_defaults(func=cmd_assets)

    p = sub.add_parser("specs-index", help="Refresh compact specs/index.json")
    p.set_defaults(func=cmd_specs_index)

    p = sub.add_parser("simulate", help="Physics-only test run (no video)")
    p.add_argument("spec", type=Path)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--max-seconds", type=float, default=None)
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("seed-search", help="Bounded deterministic seed search")
    p.add_argument("spec", type=Path, nargs="?")
    p.add_argument("--run-dir", type=Path, default=None)
    p.add_argument("--seed-start", type=int, default=None)
    p.add_argument("--seed-end", type=int, default=None)
    p.add_argument("--single-seed", type=int, default=None)
    p.set_defaults(func=cmd_seed_search)

    p = sub.add_parser("bake", help="Deterministic bake of selected seed")
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--seed", type=int, default=None)
    p.set_defaults(func=cmd_bake)

    p = sub.add_parser("audio", help="Synthesize event-driven audio WAV + event map")
    p.add_argument("--run-dir", type=Path, required=True)
    p.set_defaults(func=cmd_audio)

    p = sub.add_parser("render", help="Render bake through Gate 2 theme module to video-only")
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--preview", action="store_true")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("export", help="Loudnorm-mux video-only + audio and verify")
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--video-only", type=Path, default=None)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("verify", help="Verify a final MP4 export")
    p.add_argument("video", type=Path)
    p.add_argument("--spec", type=Path, default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("contact-sheet", help="Build 9-frame QA contact sheet")
    p.add_argument("--video", type=Path, required=True)
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--run-dir", type=Path, default=None)
    p.set_defaults(func=cmd_contact_sheet)

    p = sub.add_parser("cover", help="Extract a legacy real-frame fallback cover image")
    p.add_argument("--video", type=Path, required=True)
    p.add_argument("--time", type=float, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--run-dir", type=Path, default=None)
    p.set_defaults(func=cmd_cover)

    p = sub.add_parser("qa", help="Record weighted 100-point QA rubric score")
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--scores", type=Path, required=True)
    p.set_defaults(func=cmd_qa)

    p = sub.add_parser(
        "finalize",
        help="Generate standard QA inspection artifacts from the verified MP4",
    )
    p.add_argument("--run-dir", type=Path, required=True)
    p.set_defaults(func=cmd_finalize)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
