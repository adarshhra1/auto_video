#!/usr/bin/env python3
"""Meme image library for ball-formation videos.

Generic watched folder: every image under meme_images/ (cats/, dogs/,
other/, any subfolder, or the folder root) is discovered dynamically
on each list. index.json is optional metadata overlay only (name,
source, fame note); new images dropped into the folder appear with
auto metadata, no index edit needed. Dashboard can also add an image
(upload) and delete one (Adarsh button only, click-again confirm).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

_LOCK = threading.Lock()
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_CATEGORIES = {"cat": "cats", "dog": "dogs", "other": "other"}
_FOLDER_CATEGORY = {"cats": "cat", "cat": "cat", "dogs": "dog",
                    "dog": "dog", "other": "other"}
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
               ".tif", ".tiff", ".avif"}
_MAX_ADD_BYTES = 15 * 1024 * 1024


def library_dir(root: Path) -> Path:
    return Path(root) / "meme_images"


def _index_path(root: Path) -> Path:
    return library_dir(root) / "index.json"


def load_index(root: Path) -> dict:
    path = _index_path(root)
    if not path.is_file():
        return {"version": 1, "images": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {"version": 1, "images": []}
    if not isinstance(data, dict) or not isinstance(
            data.get("images"), list):
        return {"version": 1, "images": []}
    return data


def _save_index(root: Path, data: dict) -> None:
    path = _index_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return slug or "image"


def _titleize(stem: str) -> str:
    words = re.sub(r"[-_]+", " ", stem).strip()
    return words.title() if words else "Meme Image"


def _dimensions(path: Path):
    try:
        from PIL import Image
        with Image.open(path) as img:
            return img.width, img.height
    except Exception:
        return None, None


def _scan(root: Path) -> list[dict]:
    """Discover every image file in the watched folder."""
    base = library_dir(root)
    found = []
    if not base.is_dir():
        return found
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _IMAGE_EXTS:
            continue
        if path.name.startswith("."):
            continue
        rel = path.relative_to(base)
        folder = rel.parts[0].lower() if len(rel.parts) > 1 else "other"
        category = _FOLDER_CATEGORY.get(folder, folder)
        found.append({"path": path, "file": rel.as_posix(),
                      "category": category, "stem": path.stem})
    return found


def _entries(root: Path) -> list[dict]:
    """Scanned files merged with optional index metadata."""
    index = load_index(root).get("images", [])
    by_file = {str(e.get("file")): e for e in index
               if isinstance(e, dict) and e.get("file")}
    by_id = {str(e.get("id")): e for e in index
             if isinstance(e, dict) and e.get("id")}
    entries, used_ids = [], set()
    for item in _scan(root):
        meta = by_file.get(item["file"]) or {}
        image_id = str(meta.get("id") or _slug(item["stem"]))
        if image_id in used_ids:
            image_id = f"{_slug(item['category'])}-{image_id}"
        base_id, n = image_id, 2
        while image_id in used_ids:
            image_id = f"{base_id}-{n}"
            n += 1
        used_ids.add(image_id)
        width, height = meta.get("width"), meta.get("height")
        if not width or not height:
            width, height = _dimensions(item["path"])
        entries.append({
            "id": image_id,
            "name": meta.get("name") or _titleize(item["stem"]),
            "category": item["category"],
            "file": item["file"],
            "path": item["path"],
            "source_url": meta.get("source_url") or "",
            "fame_note": meta.get("fame_note") or "",
            "license_note": meta.get("license_note") or "",
            "width": width, "height": height,
            "sha256": meta.get("sha256"),
            "in_index": bool(meta),
        })
    # Index entries whose file vanished are ignored (folder is truth).
    entries.sort(key=lambda e: (e["category"], str(e["name"]).lower()))
    return entries


def list_images(root: Path) -> dict:
    images, counts = [], {"cat": 0, "dog": 0, "other": 0}
    for entry in _entries(root):
        category = entry["category"]
        counts[category] = counts.get(category, 0) + 1
        images.append({
            "id": entry["id"], "name": entry["name"],
            "category": category, "file": entry["file"],
            "source_url": entry["source_url"],
            "fame_note": entry["fame_note"],
            "license_note": entry["license_note"],
            "width": entry["width"], "height": entry["height"],
            "sha256": entry["sha256"], "exists": True,
            "thumbnail_url": f"/api/meme-images/thumb/{entry['id']}",
        })
    return {"images": images, "counts": counts,
            "total": len(images),
            "library_dir": str(library_dir(root))}


def resolve_image(root: Path, image_id: str) -> dict | None:
    if not image_id or not _ID_RE.match(str(image_id)):
        return None
    for entry in _entries(root):
        if entry["id"] == image_id:
            return entry
    return None


def resolve_thumbnail(root: Path, image_id: str) -> Path | None:
    entry = resolve_image(root, image_id)
    return entry["path"] if entry else None


def add_image(root: Path, filename: str, data: bytes,
              category: str = "other", name: str = "") -> dict:
    """Add one uploaded image to the watched folder + index metadata."""
    if not data:
        raise ValueError("empty image upload")
    if len(data) > _MAX_ADD_BYTES:
        raise ValueError("image too large (max 15 MB)")
    category = str(category or "other").lower()
    folder_name = _CATEGORIES.get(category, _slug(category))
    suffix = Path(str(filename or "image.png")).suffix.lower()
    if suffix not in _IMAGE_EXTS:
        raise ValueError(
            f"unsupported image type {suffix or '(none)'}; use "
            "jpg, png, webp, gif, bmp, tiff or avif")
    try:
        from PIL import Image
        import io
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.width, img.height
    except Exception as exc:
        raise ValueError(f"not a readable image: {exc}") from None
    stem = _slug(Path(str(filename)).stem)
    with _LOCK:
        folder = library_dir(root) / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        path, n = folder / f"{stem}{suffix}", 2
        while path.exists():
            path = folder / f"{stem}-{n}{suffix}"
            n += 1
        path.write_bytes(data)
        rel = path.relative_to(library_dir(root)).as_posix()
        index = load_index(root)
        index.setdefault("images", []).append({
            "id": _slug(path.stem),
            "name": name or _titleize(path.stem),
            "category": category, "file": rel, "source_url": "",
            "fame_note": "Added from dashboard",
            "license_note": "", "width": width, "height": height,
            "sha256": hashlib.sha256(data).hexdigest(),
        })
        _save_index(root, index)
    entry = resolve_image(root, _slug(path.stem))
    return {"added": entry["id"] if entry else _slug(path.stem),
            "file": rel, "category": category,
            **{k: list_images(root)[k] for k in ("counts", "total")}}


def delete_image(root: Path, image_id: str, confirm: bool = False) -> dict:
    """Delete one meme image file + index entry. Confirm mandatory."""
    if confirm is not True:
        raise ValueError("confirm=true required to delete a meme image")
    entry = resolve_image(root, image_id)
    if entry is None:
        raise ValueError(f"unknown meme image: {image_id}")
    with _LOCK:
        removed_file = False
        if entry["path"].is_file():
            entry["path"].unlink()
            removed_file = True
        data = load_index(root)
        data["images"] = [
            e for e in data.get("images", [])
            if not (isinstance(e, dict)
                    and (e.get("id") == image_id
                         or e.get("file") == entry["file"]))]
        _save_index(root, data)
    result = list_images(root)
    return {"deleted": image_id, "removed_file": removed_file,
            "counts": result["counts"], "total": result["total"]}
