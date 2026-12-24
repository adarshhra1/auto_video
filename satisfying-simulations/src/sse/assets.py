"""Reusable visual asset library helpers.

Canonical visual assets (theme.py + design sheet + Gate 2 prototypes + asset
metadata) live under ``assets/themes/<asset_id>/`` and are indexed in
``assets/index.json``. Runs materialize copies of an asset so every run remains
self-contained evidence, while new builds reuse the canonical asset instead of
copying files from an old run or reading a large theme module.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sse.paths import ASSETS_DIR, SSE_ROOT, TEMPLATES_DIR, THEMES_DIR
from sse.mechanics import (
    ASSET_MECHANICS,
    MOVER_CONTRACTS,
    SOLID_CUTTER_ASSETS,
    SOLID_CUTTER_CONTACT_MODE,
    asset_mover_kind,
)

ASSET_JSON_NAME = "asset.json"
INDEX_PATH = ASSETS_DIR / "index.json"
PROTOTYPE_FILENAMES = (
    "opening_scene.png",
    "asset_sheet.png",
    "representative_composition.png",
)
RADIAL_SENSOR_BINDING = {
    "format": "A",
    "mechanic": "rotating_sensor_splitter",
    "sensor_id": "blade",
    "geometry_source": "simulation.sensors.blade",
    "split_event": "blade_contact_begin",
}
RADIAL_SOLID_BINDING = {
    **RADIAL_SENSOR_BINDING,
    "mechanic": "rotating_solid_splitter",
    "solid_cutter": True,
    "contact_mode": "solid_bounce_split",
}
SUPPORTED_MOVER_BINDINGS = ASSET_MECHANICS
ARCHIVED_STATUS = "archived"
ARCHIVED_REASON = (
    "removed 2026-12-23: no rotating/orbiting sweeper guaranteeing "
    "repeated contact across the chamber")


class AssetError(RuntimeError):
    """Raised when an asset library entry is missing or invalid."""


def is_archived(meta: dict[str, Any]) -> bool:
    """True for assets retired from new work (folder/specs kept)."""
    return meta.get("status") == ARCHIVED_STATUS


def assert_asset_usable(meta: dict[str, Any]) -> None:
    """Refuse draft/archived assets for new specs and runs.

    Existing specs referencing an archived asset still load and
    simulate; only creating new work from it is refused.
    """
    asset_id = meta.get("asset_id", "(unknown)")
    if is_archived(meta):
        reason = meta.get("archived_reason") or ARCHIVED_REASON
        raise AssetError(f"asset {asset_id!r} is archived ({reason})")
    if meta.get("status") == "draft":
        raise AssetError(
            f"asset {asset_id!r} is still a draft; complete Gate 1-2 "
            "and register it before using it")


def validate_asset_binding(meta: dict[str, Any], spec: dict[str, Any]) -> None:
    """Fail closed unless the selected visual asset matches the spec mechanic."""
    binding = meta.get("physics_binding")
    if not isinstance(binding, dict):
        raise AssetError(
            f"asset {meta.get('asset_id', '(unknown)')!r} has no physics_binding; "
            "declare how its visible mover maps to the simulation before use")
    if not isinstance(binding, dict) or binding.get("mechanic") not in SUPPORTED_MOVER_BINDINGS:
        raise AssetError(
            f"asset {meta.get('asset_id', '(unknown)')!r} has an unsupported "
            f"physics_binding: {binding!r}")
    expected_kind = asset_mover_kind(binding["mechanic"])
    contract = MOVER_CONTRACTS[expected_kind]
    if spec.get("sub_format") != binding.get("format"):
        raise AssetError(
            f"asset {meta.get('asset_id')!r} requires format "
            f"{binding.get('format')}; spec uses {spec.get('sub_format')!r}")
    simulation = spec.get("simulation") or {}
    mover = simulation.get("mover") or {"kind": "radial_sweep"}
    if mover.get("kind") != expected_kind:
        raise AssetError(
            f"asset {meta.get('asset_id')!r} requires mover {expected_kind!r}; "
            f"spec uses {mover.get('kind')!r}")
    if expected_kind == "formation_drop":
        # Formation asset: no splitter sensor; spec must carry a
        # formation block and the chamber disc collider.
        if not isinstance(simulation.get("formation"), dict):
            raise AssetError(
                f"asset {meta.get('asset_id')!r} requires "
                "simulation.formation (shape/drop/reform block)")
        colliders = simulation.get("colliders") or []
        chamber = next((i for i in colliders if isinstance(i, dict)
                        and i.get("id") == "chamber"), None)
        if not isinstance(chamber, dict) or chamber.get("shape") != "wall_segments":
            raise AssetError(
                f"asset {meta.get('asset_id')!r} requires the chamber disc collider")
        return
    sensors = simulation.get("sensors") or []
    sensor = next((item for item in sensors
                   if item.get("id") == binding["sensor_id"]), None)
    if not isinstance(sensor, dict) or sensor.get("shape") != "segment":
        raise AssetError(
            f"asset {meta.get('asset_id')!r} requires the radial segment sensor "
            f"{binding['sensor_id']!r}")
    asset_id = meta.get("asset_id")
    solid_cutter = binding.get("solid_cutter") is True
    if asset_id in SOLID_CUTTER_ASSETS and not solid_cutter:
        raise AssetError(
            f"asset {asset_id!r} requires a solid cutter binding "
            "(physics_binding.solid_cutter=true); balls must bounce "
            "back from the splitter surface and split on contact")
    if solid_cutter:
        if binding.get("contact_mode") != SOLID_CUTTER_CONTACT_MODE:
            raise AssetError(
                f"asset {asset_id!r} solid cutter requires contact_mode "
                f"{SOLID_CUTTER_CONTACT_MODE!r}")
        if sensor.get("sensor_only") is not False:
            raise AssetError(
                f"asset {asset_id!r} expects a solid cutter; "
                "simulation.sensors.blade.sensor_only must be false")
        if sensor.get("collision_response") != "bounce":
            raise AssetError(
                f"asset {asset_id!r} expects a solid cutter; "
                "simulation.sensors.blade.collision_response must be 'bounce'")
    elif sensor.get("sensor_only") is not True:
        raise AssetError(
            f"asset {asset_id!r} expects a sensor-only cutter; "
            "the visual cutter must not imply physical pushing")
    colliders = simulation.get("colliders") or []
    chamber = next((item for item in colliders
                    if isinstance(item, dict) and item.get("id") == "chamber"), None)
    if not isinstance(chamber, dict) or chamber.get("shape") != "wall_segments":
        raise AssetError(
            f"asset {meta.get('asset_id')!r} requires the chamber wall collider")
    if sensor.get("center") != chamber.get("center"):
        raise AssetError(
            f"asset {meta.get('asset_id')!r} requires the cutter and chamber "
            "to share the same centre")
    rules = simulation.get("rules") or []
    if isinstance(rules, dict):
        rule = rules.get("split_rule") or {}
    else:
        rule = next((item for item in rules
                     if isinstance(item, dict)
                     and item.get("id") == "split_rule"), {})
    if solid_cutter:
        if rule.get("blade_contact_mode") != SOLID_CUTTER_CONTACT_MODE:
            raise AssetError(
                f"asset {asset_id!r} expects split_rule.blade_contact_mode "
                f"{SOLID_CUTTER_CONTACT_MODE!r}")
        if rule.get("blade_collision_response") != "bounce":
            raise AssetError(
                f"asset {asset_id!r} expects "
                "split_rule.blade_collision_response 'bounce'")
        if rule.get("blade_passes_through") is not False:
            raise AssetError(
                f"asset {asset_id!r} solid cutter must not pass through balls")
    if binding["split_event"] != contract.split_event:
        raise AssetError(
            f"asset {meta.get('asset_id')!r} declares split event "
            f"{binding['split_event']!r}; mover contract requires "
            f"{contract.split_event!r}")
    if rule.get("event") != contract.split_event:
        raise AssetError(
            f"asset {meta.get('asset_id')!r} expects split event "
            f"{contract.split_event!r}")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rel(path: Path) -> str:
    path = Path(path).resolve()
    try:
        return str(path.relative_to(SSE_ROOT.resolve()))
    except ValueError:
        return str(path)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _asset_dirs() -> list[Path]:
    if not THEMES_DIR.is_dir():
        return []
    return sorted(
        path
        for path in THEMES_DIR.iterdir()
        if path.is_dir() and not path.name.startswith(("_", "."))
    )


def resolve_asset_dir(asset_id: str) -> Path:
    asset_id = str(asset_id).strip()
    if not asset_id or "/" in asset_id or "\\" in asset_id or asset_id.startswith("."):
        raise AssetError(f"invalid asset_id: {asset_id!r}")
    asset_dir = THEMES_DIR / asset_id
    if not asset_dir.is_dir():
        known = ", ".join(asset["asset_id"] for asset in list_assets()) or "(none)"
        raise AssetError(f"unknown asset_id {asset_id!r}; known assets: {known}")
    return asset_dir


def infer_asset_id(spec: dict[str, Any]) -> str | None:
    """Resolve an asset id from spec metadata or legacy design paths.

    Legacy approved specs reference a run's ``previews/design/`` paths instead
    of carrying ``visual_design.asset_id``. Matching those paths against the
    registered asset's id/source_run keeps them reusable without editing them.
    """
    vd = spec.get("visual_design") if isinstance(spec.get("visual_design"), dict) else {}
    explicit = vd.get("asset_id")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    candidates: list[str] = []
    for key in ("design_sheet_path",):
        value = vd.get(key)
        if isinstance(value, str):
            candidates.append(value)
    protos = vd.get("prototype_paths")
    if isinstance(protos, list):
        candidates.extend(str(item) for item in protos if isinstance(item, str))
    if not candidates:
        return None
    for asset in list_assets():
        asset_id = asset.get("asset_id")
        if not asset_id:
            continue
        source_run = asset.get("source_run") or ""
        if any(asset_id in candidate for candidate in candidates):
            return str(asset_id)
        if source_run and any(source_run in candidate for candidate in candidates):
            return str(asset_id)
    return None


def _asset_file_map(asset_dir: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    candidates = [
        asset_dir / "theme.py",
        asset_dir / "design_sheet.md",
        asset_dir / "make_design_prototypes.py",
    ]
    for name in PROTOTYPE_FILENAMES:
        candidates.append(asset_dir / "prototypes" / name)
    hero_paths = [asset_dir / "prototypes" / "hero_asset.png"]
    meta_path = asset_dir / ASSET_JSON_NAME
    if meta_path.is_file():
        try:
            declared = json.loads(meta_path.read_text(encoding="utf-8")).get(
                "main_asset_image"
            )
        except (OSError, json.JSONDecodeError):
            declared = None
        if isinstance(declared, str) and declared.strip():
            hero_paths.append(asset_dir / declared)
    for hero in hero_paths:
        if hero.is_file():
            files[_rel(hero)] = file_sha256(hero)
    for path in candidates:
        if path.is_file():
            files[_rel(path)] = file_sha256(path)
    return files


def load_asset(asset_id: str) -> dict[str, Any]:
    asset_dir = resolve_asset_dir(asset_id)
    meta_path = asset_dir / ASSET_JSON_NAME
    if not meta_path.is_file():
        raise AssetError(
            f"asset {asset_id!r} has no {ASSET_JSON_NAME}; run "
            f"`pipeline.py assets register {_rel(asset_dir)}`"
        )
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("asset_id") != asset_id:
        raise AssetError(
            f"asset {asset_id!r} metadata asset_id is {meta.get('asset_id')!r}"
        )
    meta["_dir"] = str(asset_dir)
    return meta


def _public_asset(meta: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in meta.items() if not key.startswith("_")}


def list_assets() -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    for asset_dir in _asset_dirs():
        meta_path = asset_dir / ASSET_JSON_NAME
        if not meta_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assets.append({
            "asset_id": meta.get("asset_id", asset_dir.name),
            "name": meta.get("name", asset_dir.name),
            "version": meta.get("version", "0.0.0"),
            "status": meta.get("status", "registered"),
            "description": meta.get("description", ""),
            "path": _rel(asset_dir),
            "theme_module": _rel(asset_dir / "theme.py"),
            "design_sheet": _rel(asset_dir / "design_sheet.md"),
            "prototypes": [
                _rel(asset_dir / "prototypes" / name) for name in PROTOTYPE_FILENAMES
            ],
            "main_asset": meta.get("main_asset", ""),
            "physics_binding": meta.get("physics_binding"),
            "main_asset_image": meta.get("main_asset_image"),
            "default_spec": meta.get("default_spec"),
            "source_run": meta.get("source_run"),
            "tags": meta.get("tags", []),
            "sha256": meta.get("files", {}),
        })
        if meta.get("archived_reason"):
            assets[-1]["archived_reason"] = meta["archived_reason"]
        if meta.get("archived_at"):
            assets[-1]["archived_at"] = meta["archived_at"]
    return assets


def refresh_index() -> dict[str, Any]:
    index = {
        "index_version": 1,
        "updated_at": _utc_now(),
        "assets_dir": _rel(THEMES_DIR),
        "assets": list_assets(),
    }
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return index


def _required_asset_files(asset_dir: Path) -> list[Path]:
    required = [
        asset_dir / "theme.py",
        asset_dir / "design_sheet.md",
        asset_dir / "make_design_prototypes.py",
    ]
    required.extend(asset_dir / "prototypes" / name for name in PROTOTYPE_FILENAMES)
    return required


def verify_asset(asset_id: str | None = None) -> dict[str, Any]:
    errors: list[str] = []
    checked: list[dict[str, Any]] = []
    ids = [asset_id] if asset_id else [path.name for path in _asset_dirs()]
    for current_id in ids:
        try:
            asset_dir = resolve_asset_dir(current_id)
            meta = load_asset(current_id)
        except AssetError as exc:
            errors.append(str(exc))
            continue
        if meta.get("status") in ("draft", ARCHIVED_STATUS):
            checked.append({"asset_id": current_id,
                            "status": meta["status"],
                            "ok": True, "skipped": True})
            continue
        local_errors: list[str] = []
        binding = meta.get("physics_binding") or {}
        if binding.get("mechanic") not in SUPPORTED_MOVER_BINDINGS:
            local_errors.append(
                f"{current_id}: physics_binding must declare a supported "
                "format-A mover contract")
        missing = [str(path.relative_to(asset_dir)) for path in _required_asset_files(asset_dir) if not path.is_file()]
        if missing:
            local_errors.append(f"{current_id}: missing required files: {', '.join(missing)}")
        hero_rel = meta.get("main_asset_image")
        if isinstance(hero_rel, str) and hero_rel.strip():
            hero_path = asset_dir / hero_rel
            if not hero_path.is_file():
                local_errors.append(
                    f"{current_id}: main_asset_image missing: {hero_rel}"
                )
        recorded = meta.get("files", {})
        actual = _asset_file_map(asset_dir)
        for rel_path, digest in actual.items():
            if rel_path in recorded and recorded[rel_path] != digest:
                local_errors.append(f"{current_id}: sha256 mismatch for {rel_path}")
        for rel_path in recorded:
            if rel_path not in actual:
                local_errors.append(f"{current_id}: recorded file missing: {rel_path}")
        if not recorded:
            local_errors.append(f"{current_id}: asset.json has no recorded file hashes; re-run register")
        errors.extend(local_errors)
        checked.append({
            "asset_id": current_id,
            "version": meta.get("version"),
            "files": actual,
            "ok": not local_errors,
        })
    if asset_id is None and INDEX_PATH.is_file():
        try:
            index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            index_ids = [entry.get("asset_id") for entry in index.get("assets", [])]
            disk_ids = [path.name for path in _asset_dirs() if (path / ASSET_JSON_NAME).is_file()]
            if sorted(filter(None, index_ids)) != sorted(disk_ids):
                errors.append(
                    f"assets/index.json is out of sync (index={index_ids}, disk={disk_ids}); "
                    "run `pipeline.py assets register` or refresh the index"
                )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cannot read assets/index.json: {exc}")
    return {"passed": not errors, "errors": errors, "assets": checked}


def _normalize_asset_meta(asset_dir: Path, meta: dict[str, Any]) -> dict[str, Any]:
    asset_id = meta["asset_id"]
    meta.setdefault("name", asset_id.replace("-", " ").title())
    meta.setdefault("version", "1.0.0")
    meta["status"] = "registered"
    meta.setdefault("description", "")
    meta.setdefault("theme_module", _rel(asset_dir / "theme.py"))
    meta.setdefault("design_sheet", _rel(asset_dir / "design_sheet.md"))
    meta.setdefault("prototype_generator", _rel(asset_dir / "make_design_prototypes.py"))
    meta["prototypes"] = [
        _rel(asset_dir / "prototypes" / name) for name in PROTOTYPE_FILENAMES
    ]
    meta.setdefault("main_asset", "")
    meta.setdefault("main_asset_image", None)
    meta.setdefault("default_spec", None)
    meta.setdefault("source_run", None)
    meta.setdefault("palette", [])
    meta.setdefault("background", None)
    meta.setdefault("generation_colors", [])
    meta.setdefault("tags", [])
    meta.setdefault("notes", "")
    meta.setdefault("created_at", _utc_now())
    meta["updated_at"] = _utc_now()
    meta["files"] = _asset_file_map(asset_dir)
    return meta


def register_asset_dir(
    asset_dir: Path,
    *,
    asset_id: str | None = None,
    name: str | None = None,
    description: str | None = None,
    default_spec: str | None = None,
    source_run: str | None = None,
    tags: list[str] | None = None,
    version: str | None = None,
    palette: list[str] | None = None,
    background: str | None = None,
    generation_colors: list[str] | None = None,
    notes: str | None = None,
    main_asset: str | None = None,
    main_asset_image: str | None = None,
) -> dict[str, Any]:
    asset_dir = Path(asset_dir).resolve()
    if not asset_dir.is_dir():
        raise AssetError(f"asset directory not found: {asset_dir}")
    missing = [path.name for path in _required_asset_files(asset_dir) if not path.is_file()]
    if missing:
        raise AssetError(
            "asset directory is missing required Gate 1-2 files: " + ", ".join(missing)
        )
    meta_path = asset_dir / ASSET_JSON_NAME
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    if is_archived(meta):
        raise AssetError(
            f"asset {meta.get('asset_id') or asset_dir.name!r} is "
            "archived; registering it again is refused "
            f"({meta.get('archived_reason') or ARCHIVED_REASON})")
    meta["asset_id"] = asset_id or meta.get("asset_id") or asset_dir.name
    if name is not None:
        meta["name"] = name
    if description is not None:
        meta["description"] = description
    if default_spec is not None:
        meta["default_spec"] = default_spec
    if source_run is not None:
        meta["source_run"] = source_run
    if tags is not None:
        meta["tags"] = tags
    if version is not None:
        meta["version"] = version
    if palette is not None:
        meta["palette"] = palette
    if background is not None:
        meta["background"] = background
    if generation_colors is not None:
        meta["generation_colors"] = generation_colors
    if notes is not None:
        meta["notes"] = notes
    if main_asset is not None:
        meta["main_asset"] = main_asset
    if main_asset_image is not None:
        meta["main_asset_image"] = main_asset_image
    meta = _normalize_asset_meta(asset_dir, meta)
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    refresh_index()
    return meta


def scaffold_asset(asset_id: str, *, name: str, description: str) -> Path:
    if not asset_id or "/" in asset_id or asset_id.startswith("."):
        raise AssetError(f"invalid asset_id: {asset_id!r}")
    asset_dir = THEMES_DIR / asset_id
    if asset_dir.exists():
        raise AssetError(f"asset directory already exists: {asset_dir}")
    (asset_dir / "prototypes").mkdir(parents=True, exist_ok=True)
    shutil.copy2(TEMPLATES_DIR / "theme_module.py", asset_dir / "theme.py")
    shutil.copy2(TEMPLATES_DIR / "visual_design_sheet.md", asset_dir / "design_sheet.md")
    (asset_dir / "prototypes" / ".gitkeep").write_text("", encoding="utf-8")
    meta = {
        "asset_id": asset_id,
        "name": name,
        "version": "0.1.0",
        "status": "draft",
        "description": description,
        "theme_module": _rel(asset_dir / "theme.py"),
        "design_sheet": _rel(asset_dir / "design_sheet.md"),
        "prototype_generator": _rel(asset_dir / "make_design_prototypes.py"),
        "prototypes": [
            _rel(asset_dir / "prototypes" / filename) for filename in PROTOTYPE_FILENAMES
        ],
        "main_asset": "",
        "physics_binding": dict(RADIAL_SENSOR_BINDING),
        "main_asset_image": None,
        "default_spec": None,
        "source_run": None,
        "palette": [],
        "background": None,
        "generation_colors": [],
        "tags": [],
        "notes": "Scaffold: complete Gate 1-2, generate the 3 prototypes, add make_design_prototypes.py, then run `pipeline.py assets register`.",
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "files": {},
    }
    (asset_dir / ASSET_JSON_NAME).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    refresh_index()
    return asset_dir


def _spec_path_value(path: Path) -> str:
    return _rel(path)


def materialize_asset(
    asset_id: str,
    run_dir: Path,
    spec: dict[str, Any],
) -> dict[str, Any]:
    """Copy canonical asset files into a run and rewrite the run spec paths."""
    run_dir = Path(run_dir)
    asset_dir = resolve_asset_dir(asset_id)
    meta = load_asset(asset_id)
    assert_asset_usable(meta)
    validate_asset_binding(meta, spec)
    theme_rel = str(spec["simulation"]["renderer"].get("theme_module") or "theme.py")
    theme_target = run_dir / theme_rel
    theme_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(asset_dir / "theme.py", theme_target)

    design_dir = run_dir / "previews" / "design"
    design_dir.mkdir(parents=True, exist_ok=True)
    design_sheet_target = design_dir / "visual_design_sheet.md"
    shutil.copy2(asset_dir / "design_sheet.md", design_sheet_target)

    prototype_targets: list[Path] = []
    for filename in PROTOTYPE_FILENAMES:
        target = design_dir / filename
        shutil.copy2(asset_dir / "prototypes" / filename, target)
        prototype_targets.append(target)

    generator_target = design_dir / "make_design_prototypes.py"
    shutil.copy2(asset_dir / "make_design_prototypes.py", generator_target)

    main_asset_image_target: Path | None = None
    main_asset_image_rel = meta.get("main_asset_image")
    if isinstance(main_asset_image_rel, str) and main_asset_image_rel.strip():
        source_hero = asset_dir / main_asset_image_rel
        if source_hero.is_file():
            main_asset_image_target = design_dir / source_hero.name
            shutil.copy2(source_hero, main_asset_image_target)

    visual_design = spec.setdefault("visual_design", {})
    visual_design["asset_id"] = asset_id
    visual_design["design_sheet_path"] = _spec_path_value(design_sheet_target)
    visual_design["prototype_paths"] = [_spec_path_value(path) for path in prototype_targets]
    (run_dir / "spec.json").write_text(
        json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    return {
        "asset_id": asset_id,
        "version": meta.get("version"),
        "source_run": meta.get("source_run"),
        "theme_module": theme_rel,
        "design_sheet": _rel(design_sheet_target),
        "design_prototypes": [_rel(path) for path in prototype_targets],
        "prototype_generator": _rel(generator_target),
        "main_asset": meta.get("main_asset", ""),
        "main_asset_image": _rel(main_asset_image_target) if main_asset_image_target else None,
        "hashes": {
            "theme_module_sha256": file_sha256(theme_target),
            "design_sheet_sha256": file_sha256(design_sheet_target),
            "prototype_sha256": {
                path.name: file_sha256(path) for path in prototype_targets
            },
            "main_asset_image_sha256": (
                file_sha256(main_asset_image_target)
                if main_asset_image_target
                else None
            ),
        },
    }
