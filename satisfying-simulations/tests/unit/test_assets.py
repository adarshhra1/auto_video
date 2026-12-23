"""Reusable asset library tests."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import sse.assets as assets
from sse.assets import (
    AssetError,
    file_sha256,
    list_assets,
    load_asset,
    materialize_asset,
    register_asset_dir,
    scaffold_asset,
    verify_asset,
)
from sse.paths import APPROVED_SPECS_DIR, SSE_ROOT
from sse.run import create_run


def test_canonical_library_verifies() -> None:
    report = verify_asset()
    assert report["passed"] is True, report["errors"]
    entries = list_assets()
    by_id = {entry["asset_id"]: entry for entry in entries}
    assert "astrolabe-reliquary" in by_id
    meta = load_asset("astrolabe-reliquary")
    assert meta["status"] == "registered"
    assert Path(meta["_dir"], "theme.py").is_file()
    assert len(meta["prototypes"]) == 3


def test_materialize_asset_copies_canonical_files(tmp_path, template_spec) -> None:
    spec = copy.deepcopy(template_spec)
    run_dir = tmp_path / "run"
    (run_dir / "previews" / "design").mkdir(parents=True)
    info = materialize_asset("astrolabe-reliquary", run_dir, spec)

    theme = run_dir / "theme.py"
    assert theme.is_file()
    assert file_sha256(theme) == file_sha256(
        SSE_ROOT / "assets/themes/astrolabe-reliquary/theme.py"
    )
    assert (run_dir / "previews/design/visual_design_sheet.md").is_file()
    for name in (
        "opening_scene.png",
        "asset_sheet.png",
        "representative_composition.png",
        "make_design_prototypes.py",
    ):
        assert (run_dir / "previews/design" / name).is_file()

    run_spec = json.loads((run_dir / "spec.json").read_text(encoding="utf-8"))
    vd = run_spec["visual_design"]
    assert vd["asset_id"] == "astrolabe-reliquary"
    assert vd["design_sheet_path"] == info["design_sheet"]
    assert Path(info["design_sheet"]).is_file()
    assert len(vd["prototype_paths"]) == 3
    assert info["asset_id"] == "astrolabe-reliquary"
    assert info["hashes"]["theme_module_sha256"] == file_sha256(theme)


def test_create_run_materializes_asset_and_records_manifest(tmp_path) -> None:
    source = APPROVED_SPECS_DIR / "astrolabe-reliquary-001.json"
    spec = json.loads(source.read_text(encoding="utf-8"))
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    # Legacy spec has no visual_design.asset_id; it is inferred from design paths.
    run_dir = create_run(spec_path, runs_dir=tmp_path / "runs")
    assert (run_dir / "theme.py").is_file()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["asset"]["asset_id"] == "astrolabe-reliquary"
    assert manifest["asset"]["hashes"]["theme_module_sha256"] == file_sha256(
        run_dir / "theme.py"
    )
    run_spec = json.loads((run_dir / "spec.json").read_text(encoding="utf-8"))
    assert run_spec["visual_design"]["asset_id"] == "astrolabe-reliquary"
    assert manifest["spec"]["sha256"] == file_sha256(run_dir / "spec.json")

    explicit_dir = create_run(
        spec_path,
        runs_dir=tmp_path / "runs-explicit",
        asset_id="astrolabe-reliquary",
    )
    assert (explicit_dir / "theme.py").is_file()


def test_unknown_and_draft_assets_fail_closed(tmp_path, monkeypatch, template_spec) -> None:
    with pytest.raises(AssetError, match="unknown asset_id"):
        load_asset("no-such-asset")

    themes_dir = tmp_path / "themes"
    monkeypatch.setattr(assets, "THEMES_DIR", themes_dir)
    monkeypatch.setattr(assets, "ASSETS_DIR", tmp_path)
    monkeypatch.setattr(assets, "INDEX_PATH", tmp_path / "index.json")

    asset_dir = scaffold_asset("draft-demo", name="Draft Demo", description="WIP")
    assert (asset_dir / "theme.py").is_file()
    assert (asset_dir / "asset.json").is_file()
    draft_report = verify_asset("draft-demo")
    assert draft_report["passed"] is True
    assert draft_report["assets"][0]["skipped"] is True

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    with pytest.raises(AssetError, match="draft"):
        materialize_asset("draft-demo", run_dir, copy.deepcopy(template_spec))

    # Registering without the required Gate 2 prototypes fails closed.
    with pytest.raises(AssetError, match="missing required Gate 1-2 files"):
        register_asset_dir(asset_dir, asset_id="draft-demo")
