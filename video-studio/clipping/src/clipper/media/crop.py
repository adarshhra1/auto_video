"""Template registry and vertical 1080x1920 layout planning (no stretch, no blind crop)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from clipper.paths import PROJECT_ROOT, atomic_write_json

CANVAS_W = 1080
CANVAS_H = 1920


class TemplateError(ValueError):
    pass


def load_template_registry(path: Path | None = None) -> dict[str, Any]:
    path = path or (PROJECT_ROOT / "templates" / "registry.yaml")
    data = yaml.safe_load(path.read_text()) or {}
    return data.get("templates", {})


def get_template(template_id: str, path: Path | None = None) -> dict[str, Any]:
    templates = load_template_registry(path)
    if template_id not in templates:
        raise TemplateError(f"unknown template: {template_id}")
    return {**templates[template_id], "id": template_id}


def _valid_facecam_region(region: dict[str, Any] | None, src_w: int, src_h: int) -> dict[str, float] | None:
    if not isinstance(region, dict):
        return None
    try:
        x = float(region["x"])
        y = float(region["y"])
        w = float(region["w"])
        h = float(region["h"])
    except (KeyError, TypeError, ValueError):
        return None
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        return None
    if x + w > src_w * 1.01 or y + h > src_h * 1.01:
        return None
    if max(w, h) < 32:
        return None
    return {"x": round(x, 2), "y": round(y, 2), "w": round(w, 2), "h": round(h, 2)}


def plan_layout(template_id: str, src_w: int, src_h: int,
                facecam_region: dict[str, Any] | None = None,
                allow_diagnostic: bool = False) -> dict[str, Any]:
    """Validate and describe a template layout for the exact source frame size."""
    if src_w <= 0 or src_h <= 0:
        raise TemplateError("source video dimensions unavailable")
    template = get_template(template_id)
    status = template.get("status")
    if template_id == "center_crop":
        if not allow_diagnostic:
            raise TemplateError(
                "center_crop is diagnostic-only: a 16:9-to-9:16 center crop loses HUD/field; "
                "requires a validated game profile crop before production use"
            )
    if template_id == "smart_crop":
        raise TemplateError("smart_crop is unsupported: no validated per-game tracked crop region exists")
    region = None
    if template_id in {"stacked_facecam", "gameplay_facecam"}:
        region = _valid_facecam_region(facecam_region, src_w, src_h)
        if region is None:
            raise TemplateError(
                f"{template_id} requires an explicitly verified facecam region within source bounds"
            )
    source_aspect = src_w / src_h
    plan: dict[str, Any] = {
        "template_id": template_id,
        "template_version": template["version"],
        "status": status,
        "source_width": src_w,
        "source_height": src_h,
        "source_aspect": round(source_aspect, 6),
        "canvas_width": CANVAS_W,
        "canvas_height": CANVAS_H,
        "stretch": False,
        "allow_diagnostic": allow_diagnostic,
        "facecam_region": region,
        "required_facecam": template.get("requires_facecam", False),
    }
    if template_id == "blur_fit":
        fg_h = int(round(CANVAS_W / source_aspect / 2.0)) * 2
        fg_h = min(CANVAS_H, max(2, fg_h))
        plan["regions"] = {
            "background": {"x": 0, "y": 0, "w": CANVAS_W, "h": CANVAS_H, "mode": "blurred_cover_fill"},
            "foreground": {"x": 0, "y": (CANVAS_H - fg_h) // 2, "w": CANVAS_W, "h": fg_h, "mode": "contain_full_frame"},
        }
        plan["reason"] = "Full gameplay visible over blurred fill; no HUD/field loss and no stretch."
    elif template_id == "dual_view":
        plan["regions"] = {
            "background": {"x": 0, "y": 0, "w": CANVAS_W, "h": CANVAS_H, "mode": "blurred_cover_fill"},
            "action_crop": {"x": 0, "y": 0, "w": CANVAS_W, "h": 1216, "source_crop": "center 62% width"},
            "context_panel": {"x": 0, "y": 1300, "w": CANVAS_W, "h": 608, "mode": "contain_full_frame"},
        }
        plan["reason"] = "Enlarged center action view plus full-width gameplay context panel."
    elif template_id == "center_crop":
        plan["regions"] = {
            "crop": {"x": "center", "w": int(round(src_h * 9 / 16)), "h": src_h, "mode": "horizontal_center_crop"},
        }
        plan["reason"] = "Diagnostic center crop only; production QC must validate HUD visibility."
    elif template_id == "stacked_facecam":
        plan["regions"] = {
            "background": {"x": 0, "y": 0, "w": CANVAS_W, "h": CANVAS_H, "mode": "blurred_cover_fill"},
            "gameplay": {"x": 0, "y": 116, "w": CANVAS_W, "h": 608, "mode": "contain_full_frame"},
            "facecam": {"x": 0, "y": 900, "w": CANVAS_W, "h": 900, "mode": "contain_verified_region"},
        }
        plan["reason"] = "Gameplay panel stacked over larger explicitly verified facecam region."
    elif template_id == "gameplay_facecam":
        plan["regions"] = {
            "background": {"x": 0, "y": 0, "w": CANVAS_W, "h": CANVAS_H, "mode": "blurred_cover_fill"},
            "gameplay": {"x": 0, "y": 200, "w": CANVAS_W, "h": 1216, "mode": "contain_full_frame"},
            "facecam": {"x": 660, "y": 1460, "w": 360, "h": 360, "mode": "contain_verified_region_overlay"},
        }
        plan["reason"] = "Full gameplay plus explicit verified facecam overlay."
    else:
        raise TemplateError(f"template implementation missing for {template_id}")
    return plan


def build_video_filter(plan: dict[str, Any]) -> str:
    """Return an FFmpeg filter_complex body ending in [vout] at 1080x1920 yuv420p."""
    template_id = plan["template_id"]
    if template_id == "blur_fit":
        return (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[bgblur];"
            "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fgscaled];"
            "[bgblur][fgscaled]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1,format=yuv420p[vout]"
        )
    if template_id == "dual_view":
        return (
            "[0:v]split=3[bg][act][ctx];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[bgblur];"
            "[act]crop=iw*0.62:ih:(iw-iw*0.62)/2:0,scale=1080:1216:force_original_aspect_ratio=increase,"
            "crop=1080:1216[act2];"
            "[ctx]scale=1080:608:force_original_aspect_ratio=decrease[ctx2];"
            "[bgblur][act2]overlay=0:0[t1];[t1][ctx2]overlay=(W-w)/2:1300,setsar=1,format=yuv420p[vout]"
        )
    if template_id == "center_crop":
        return (
            "[0:v]crop=ih*9/16:ih:(iw-ih*9/16)/2:0,scale=1080:1920,setsar=1,format=yuv420p[vout]"
        )
    if template_id == "stacked_facecam":
        region = plan.get("facecam_region") or {}
        rx, ry, rw, rh = int(region.get("x", 0)), int(region.get("y", 0)), int(region.get("w", 1)), int(region.get("h", 1))
        return (
            "[0:v]split=3[bg][gp][fc];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[bgblur];"
            "[gp]scale=1080:608:force_original_aspect_ratio=decrease[gp2];"
            f"[fc]crop={rw}:{rh}:{rx}:{ry},scale=1080:900:force_original_aspect_ratio=increase,crop=1080:900[fc2];"
            "[bgblur][gp2]overlay=(W-w)/2:116[t1];[t1][fc2]overlay=0:900,setsar=1,format=yuv420p[vout]"
        )
    if template_id == "gameplay_facecam":
        region = plan.get("facecam_region") or {}
        rx, ry, rw, rh = int(region.get("x", 0)), int(region.get("y", 0)), int(region.get("w", 1)), int(region.get("h", 1))
        return (
            "[0:v]split=3[bg][gp][fc];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[bgblur];"
            "[gp]scale=1080:1216:force_original_aspect_ratio=decrease[gp2];"
            f"[fc]crop={rw}:{rh}:{rx}:{ry},scale=360:360:force_original_aspect_ratio=increase,crop=360:360[fc2];"
            "[bgblur][gp2]overlay=(W-w)/2:200[t1];[t1][fc2]overlay=660:1460,setsar=1,format=yuv420p[vout]"
        )
    raise TemplateError(f"no filter graph for template {template_id}")
