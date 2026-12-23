"""Deterministic frame renderer + FFmpeg pipe + audio mux + export verification."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from .audio import synthesize
from .canvas import Canvas, mix, parse_color
from .modes import FPS, create_mode

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import extract_cover as extract_cover_mod  # noqa: E402
import make_contact_sheet as contact_sheet_mod  # noqa: E402
import verify_export as verify_export_mod  # noqa: E402
from validate_concept import validate_spec  # noqa: E402

LOOP_FADE_SECONDS = 0.40


def _ffmpeg() -> str:
    env = os.environ.get("SATISFYING_FFMPEG")
    if env and Path(env).exists():
        return env
    return verify_export_mod.ffmpeg_bin()


def _ffprobe() -> str:
    return verify_export_mod.ffprobe_bin()


def _ffmpeg_version() -> str:
    out = subprocess.run([_ffmpeg(), "-version"], capture_output=True, text=True)
    return (out.stdout or out.stderr).splitlines()[0] if (out.stdout or out.stderr) else "unknown"


def _text_width(c: Canvas, text: str, size: int) -> float:
    return float(c.draw.textlength(text, font=c.font(size))) / c.scale


def draw_overlays(c: Canvas, mode: Any, spec: dict[str, Any]) -> None:
    palette = mode.palette
    ov = mode.overlay()
    hook = (ov.get("hook") or "").strip()
    accent = palette[0]
    if hook:
        text_col = (248, 246, 240)
        pill = (10, 10, 14, 165)
        c.rounded_rect(140, 292, 940, 374, 26, fill=pill, outline=(*accent, 190), width=3)
        c.text(540, 334, hook, 50, text_col, anchor="mm", max_width=760, stroke_width=1, stroke_fill=(0, 0, 0))
    parts = [p for p in (ov.get("counter"), ov.get("pick")) if p]
    if parts:
        counter = str(ov.get("counter", "")).strip()
        pick = str(ov.get("pick", "")).strip()
        text = counter
        if counter and pick:
            text = f"{counter}   |   {pick}"
        elif pick:
            text = pick
        size = 36
        while size > 22 and _text_width(c, text, size) > 760:
            size -= 2
        tw = _text_width(c, text, size)
        pick_col = ov.get("pick_color")
        dot_extra = 42 if (pick and pick_col) else 0
        pill_w = min(900.0, max(260.0, tw + 72 + dot_extra))
        x0, x1 = 540 - pill_w / 2, 540 + pill_w / 2
        y0, y1 = 1190, 1246
        c.rounded_rect(x0, y0, x1, y1, 24, fill=(10, 10, 14, 160), outline=(*accent, 130), width=2)
        text_cx = 540
        if pick and pick_col:
            dot_x = x0 + 34
            c.circle(dot_x, (y0 + y1) / 2, 11, fill=pick_col, outline=(255, 255, 255), width=2)
            text_cx = 540 + dot_extra / 2
        c.text(text_cx, (y0 + y1) / 2 + 1, text, size, (245, 245, 240), anchor="mm", max_width=820)
    banner = (ov.get("banner") or "").strip()
    if banner:
        size = 66
        while size > 36 and _text_width(c, banner, size) > 780:
            size -= 4
        tw = _text_width(c, banner, size)
        pill_w = min(900.0, max(340.0, tw + 110))
        cx, cy = 540.0, 760.0
        c.rounded_rect(cx - pill_w / 2, cy - 66, cx + pill_w / 2, cy + 66, 34, fill=(8, 8, 12, 200),
                       outline=(*mix(accent, (255, 255, 255), 0.35), 230), width=4)
        c.text(cx, cy + 1, banner, size, mix(accent, (255, 255, 255), 0.72), anchor="mm", max_width=800,
               stroke_width=2, stroke_fill=(0, 0, 0))


def _render_frames(mode: Any, spec: dict[str, Any], scale: float, video_noaudio: Path) -> Any:
    width = int(round(1080 * scale))
    height = int(round(1920 * scale))
    nframes = mode.nframes
    fade_frames = max(1, int(round(LOOP_FADE_SECONDS * FPS)))
    cmd = [
        _ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(video_noaudio),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    frame0 = None
    try:
        for i in range(nframes):
            t = i / FPS
            mode.current_t = t
            if i > 0:
                mode.step(t, 1.0 / FPS)
            canvas = Canvas(spec["background"], scale=scale)
            mode.draw_background(canvas, t)
            mode.draw(canvas, t)
            draw_overlays(canvas, mode, spec)
            if i == 0:
                frame0 = canvas.snapshot()
            elif frame0 is not None and i >= nframes - fade_frames:
                alpha = (i - (nframes - fade_frames - 1)) / fade_frames
                canvas.blend_to(frame0, min(1.0, alpha))
            proc.stdin.write(canvas.rgb_bytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode() if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"FFmpeg video encode failed ({rc}): {stderr[-600:]}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    return frame0


def _aac_encoder() -> str:
    """Prefer AudioToolbox AAC on macOS so the stream holds the 160-192 kbps target."""
    global _AAC_ENCODER
    if _AAC_ENCODER is None:
        out = subprocess.run([_ffmpeg(), "-hide_banner", "-encoders"], capture_output=True, text=True)
        text = (out.stdout or "") + (out.stderr or "")
        _AAC_ENCODER = "aac_at" if " aac_at " in text else "aac"
    return _AAC_ENCODER


_AAC_ENCODER: str | None = None


def _mux_audio(video_noaudio: Path, wav: Path, out_tmp: Path, duration: float) -> None:
    global _AAC_ENCODER
    preferred = _aac_encoder()
    encoders = [preferred] if preferred == "aac" else [preferred, "aac"]
    failures: list[str] = []
    for encoder in encoders:
        try:
            out_tmp.unlink(missing_ok=True)
            cmd = [
                _ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(video_noaudio), "-i", str(wav),
                "-map", "0:v", "-map", "1:a",
                "-c:v", "copy",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:a", encoder, "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart", str(out_tmp),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode == 0:
                _AAC_ENCODER = encoder
                return
            failures.append(f"{encoder}: {proc.stderr[-600:]}")
        except OSError as exc:
            failures.append(f"{encoder}: {exc}")
    raise RuntimeError("FFmpeg audio mux failed with available AAC encoders:\n" + "\n".join(failures))


def render_video(
    spec_path: Path,
    *,
    preview: bool = False,
    out_dir: Path | None = None,
    cover_percent: float = 80.0,
    skip_verify: bool = False,
) -> dict[str, Any]:
    spec_path = spec_path.resolve()
    spec = json.loads(spec_path.read_text())
    errors = validate_spec(spec)
    if errors:
        raise ValueError("Concept spec failed validation:\n  - " + "\n  - ".join(errors))
    out_dir = (out_dir or (PROJECT_ROOT / "outputs")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(spec["output_name"]).stem
    suffix = "-preview" if preview else ""
    final_path = out_dir / f"{stem}{suffix}.mp4"
    scale = 2.0 / 3.0 if preview else 1.0
    tmp_video = out_dir / f".tmp-{stem}{suffix}-video.mp4"
    tmp_wav = out_dir / f".tmp-{stem}{suffix}-audio.wav"
    tmp_mux = out_dir / f".tmp-{stem}{suffix}-mux.mp4"
    for p in (tmp_video, tmp_wav, tmp_mux):
        if p.exists():
            p.unlink()

    mode = create_mode(spec)
    _render_frames(mode, spec, scale, tmp_video)
    audio_stats = synthesize(mode.events, mode.duration, tmp_wav, mode.seed)
    _mux_audio(tmp_video, tmp_wav, tmp_mux, mode.duration)

    verify_report: dict[str, Any] = {}
    if not skip_verify:
        if preview:
            probe = verify_export_mod.probe(tmp_mux)
            verify_report = {
                "preview": True,
                "duration": float(probe.get("format", {}).get("duration", 0.0)),
                "video": next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None),
                "audio": next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None),
            }
        else:
            verify_report = verify_export_mod.verify_export(tmp_mux, spec)
            if not verify_report.get("passed"):
                rejected = out_dir / f".rejected-{stem}.mp4"
                os.replace(tmp_mux, rejected)
                raise RuntimeError(
                    f"Export verification failed; quarantined at {rejected}:\n  - "
                    + "\n  - ".join(verify_report.get("errors", []))
                )
    else:
        verify_report = {"skipped": True}
    # Need exact duration check / spec check is against original path name; verify_export used tmp path fine.
    os.replace(tmp_mux, final_path)
    if isinstance(verify_report, dict) and "path" in verify_report:
        verify_report["path"] = str(final_path)
    for junk in (tmp_video, tmp_wav):
        try:
            junk.unlink()
        except FileNotFoundError:
            pass

    sheet_path = out_dir / f"{stem}{suffix}-contact-sheet.jpg"
    cover_path = out_dir / f"{stem}{suffix}-cover.jpg"
    contact_sheet_mod.make_sheet(final_path, sheet_path)
    extract_cover_mod.extract_cover(final_path, cover_path, cover_percent)

    try:
        import importlib.metadata as md
        packages = {
            name: md.version(name) for name in ("pillow", "numpy")
        }
    except Exception:  # noqa: BLE001
        packages = {}
    report = {
        "generated_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "spec_path": str(spec_path),
        "spec_sha256": hashlib.sha256(spec_path.read_bytes()).hexdigest(),
        "preview": preview,
        "seed": spec["seed"],
        "sub_format": spec["sub_format"],
        "title": spec["title"],
        "output": str(final_path),
        "output_sha256": hashlib.sha256(final_path.read_bytes()).hexdigest(),
        "contact_sheet": str(sheet_path),
        "cover": str(cover_path),
        "cover_percent": cover_percent,
        "mode_summary": mode.summary(),
        "audio": audio_stats,
        "verify": verify_report,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "ffmpeg": _ffmpeg_version(),
            "packages": packages,
        },
        "events_log": [e.to_dict() for e in mode.events][:2000],
    }
    report_path = out_dir / f"{stem}{suffix}.render.json"
    report_path.write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":  # pragma: no cover
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("spec", type=Path)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--cover-percent", type=float, default=80.0)
    args = parser.parse_args()
    r = render_video(args.spec, preview=args.preview, out_dir=args.out_dir, cover_percent=args.cover_percent)
    print(json.dumps({k: r[k] for k in ("output", "contact_sheet", "cover", "verify")}, indent=2))
