#!/usr/bin/env python3
"""Create a fresh run from an approved spec and build its verified MP4.

Preferred flow (reusable asset library):

    ../.venv/bin/python build_video.py specs/approved/<id>.json --asset astrolabe-reliquary

Legacy flow (copy theme + design files from an existing run):

    ../.venv/bin/python build_video.py specs/approved/<id>.json \
        --design-run runs/2026-12-22_astrolabe-reliquary-001
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sse.assets import file_sha256, infer_asset_id  # noqa: E402
from sse.music import require_music_file  # noqa: E402
from sse.run import update_manifest  # noqa: E402

PYTHON = ROOT.parent / ".venv" / "bin" / "python"
DESIGN_FILES = (
    "opening_scene.png",
    "asset_sheet.png",
    "representative_composition.png",
    "visual_design_sheet.md",
)


def run_step(label: str, args: list[str]) -> None:
    print(f"\n== {label} ==", flush=True)
    subprocess.run([str(PYTHON), str(ROOT / "pipeline.py"), *args], cwd=ROOT, check=True)


def _materialize_design_run(run_dir: Path, design_run: Path) -> None:
    """Legacy compatibility: copy design files from an existing run and record provenance."""
    shutil.copy2(design_run / "theme.py", run_dir / "theme.py")
    design_target = run_dir / "previews" / "design"
    design_target.mkdir(parents=True, exist_ok=True)
    design_source = design_run / "previews" / "design"
    missing = [name for name in DESIGN_FILES if not (design_source / name).is_file()]
    if missing:
        raise FileNotFoundError(f"design run is missing required files: {', '.join(missing)}")
    for name in DESIGN_FILES:
        shutil.copy2(design_source / name, design_target / name)

    spec_path = run_dir / "spec.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))

    def rel(path: Path) -> str:
        return str(path.relative_to(ROOT))

    spec["visual_design"]["design_sheet_path"] = rel(design_target / "visual_design_sheet.md")
    spec["visual_design"]["prototype_paths"] = [
        rel(design_target / "opening_scene.png"),
        rel(design_target / "asset_sheet.png"),
        rel(design_target / "representative_composition.png"),
    ]
    spec_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    try:
        source_run = rel(design_run.resolve())
    except ValueError:
        source_run = str(design_run)
    asset_info = {
        "asset_id": None,
        "source_run": source_run,
        "theme_module": "theme.py",
        "design_sheet": rel(design_target / "visual_design_sheet.md"),
        "design_prototypes": [
            rel(design_target / "opening_scene.png"),
            rel(design_target / "asset_sheet.png"),
            rel(design_target / "representative_composition.png"),
        ],
        "hashes": {
            "theme_module_sha256": file_sha256(run_dir / "theme.py"),
            "design_sheet_sha256": file_sha256(design_target / "visual_design_sheet.md"),
            "prototype_sha256": {
                name: file_sha256(design_target / name)
                for name in (
                    "opening_scene.png",
                    "asset_sheet.png",
                    "representative_composition.png",
                )
            },
        },
    }
    update_manifest(run_dir, {
        "asset": asset_info,
        "spec": {"sha256": file_sha256(spec_path)},
    })


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build one new satisfying simulation video from an approved JSON spec."
    )
    parser.add_argument("spec", type=Path, help="New approved JSON spec to build")
    source = parser.add_mutually_exclusive_group(required=False)
    source.add_argument(
        "--asset",
        help="Reusable asset id from assets/themes/ (preferred)",
    )
    source.add_argument(
        "--design-run",
        type=Path,
        help="Legacy: existing run whose theme.py and design prototypes should be reused",
    )
    parser.add_argument(
        "--skip-payoff-tuning",
        action="store_true",
        help="Do not auto-tune mover speed even if the spec requests payoff tuning",
    )
    args = parser.parse_args()

    spec_path = args.spec.resolve()
    design_run = args.design_run.resolve() if args.design_run else None
    if not PYTHON.is_file():
        parser.error(f"repository Python environment is missing: {PYTHON}")
    if not spec_path.is_file():
        parser.error(f"spec does not exist: {spec_path}")
    if design_run is not None and not (design_run / "theme.py").is_file():
        parser.error(f"design run has no theme.py: {design_run}")
    if args.asset is None and design_run is None:
        try:
            spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            parser.error(f"could not read spec to infer visual asset: {exc}")
        args.asset = infer_asset_id(spec_data)
        if args.asset is None:
            parser.error(
                "no --asset or --design-run supplied, and the spec does not "
                "identify a registered visual asset")

    # spec.music: fail clearly before seed search/bake/render if the
    # assigned track file is missing (no silent clicks-only fallback).
    try:
        require_music_file(json.loads(spec_path.read_text(encoding="utf-8")))
    except FileNotFoundError as exc:
        parser.error(str(exc))

    # Automatic payoff tuning: a spec with payoff_tuning.enabled and
    # no chosen multiplier yet gets its mover speed grid-tuned on the
    # exact final spec (seed/music as built) before validation, and
    # the tuned spec is written back so the run spec, seed search
    # tiers and provenance all describe the same speed. Already-tuned
    # specs are never re-tuned here.
    spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
    tuning = spec_data.get("payoff_tuning")
    if (not args.skip_payoff_tuning and isinstance(tuning, dict)
            and tuning.get("enabled") is True
            and tuning.get("chosen_multiplier") is None):
        from sse.simulation.payoff_tuning import tune_payoff_speed

        print("\n== Auto-tune payoff mover speed ==", flush=True)
        result = tune_payoff_speed(
            spec_data,
            grid_multipliers=tuning.get("grid_multipliers") or None,
            target_window_seconds=tuple(
                tuning.get("target_window_seconds") or (32.0, 40.0)),
            max_burst_seconds=float(tuning.get("max_burst_seconds") or 42.5),
        )
        spec_path.write_text(
            json.dumps(spec_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(json.dumps({
            "status": result["status"],
            "chosen_multiplier": result["chosen_multiplier"],
            "chosen_mover_speed": result["chosen_mover_speed"],
            "chosen_burst_seconds": result["chosen_burst_seconds"],
            "chosen_peak_entity_count": result["chosen_peak_entity_count"],
        }, indent=2), flush=True)

    run_step("Validate spec", ["validate", str(spec_path)])
    new_run_args = ["new-run", str(spec_path), "--reuse-existing"]
    if args.asset:
        new_run_args.extend(["--asset", args.asset])
    result = subprocess.run(
        [str(PYTHON), str(ROOT / "pipeline.py"), *new_run_args],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        # Surface the real error; captured output was previously lost,
        # leaving only the validate step in the failure record.
        print(result.stdout, end="", flush=True)
        print(result.stderr, end="", flush=True)
        raise SystemExit(result.returncode)
    print("\n== Create fresh run ==", flush=True)
    print(result.stdout, end="", flush=True)
    created = json.loads(result.stdout)
    run_dir = Path(created["run_dir"])
    if not run_dir.is_absolute():
        run_dir = ROOT / run_dir

    if design_run is not None:
        _materialize_design_run(run_dir, design_run)

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    final_video = run_dir / "exports" / spec["output_name"]
    run_step("Search valid seeds", ["seed-search", "--run-dir", str(run_dir)])
    run_step("Bake selected simulation", ["bake", "--run-dir", str(run_dir)])
    run_step("Render preview", ["render", "--run-dir", str(run_dir), "--preview"])
    run_step("Synthesize event audio", ["audio", "--run-dir", str(run_dir)])
    run_step("Render final video", ["render", "--run-dir", str(run_dir)])
    run_step("Export and verify MP4", ["export", "--run-dir", str(run_dir)])

    print("\nBuild complete.")
    print(f"Run folder: {run_dir}")
    print(f"Final video: {final_video}")
    print(f"Preview video: {run_dir / 'exports' / (final_video.stem + '-preview-video-only.mp4')}")
    print(f"Next: pipeline.py finalize --run-dir {run_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode)
