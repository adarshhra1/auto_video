"""QA visual artefacts: contact sheet, storyboard, cover and audio visuals."""
from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from sse.paths import ffmpeg_bin


def extract_frame(video: Path, time_s: float, out_png: Path) -> Path:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, float(time_s)):.3f}", "-i", str(video),
            "-frames:v", "1", str(out_png),
        ],
        check=True,
    )
    return out_png


def make_contact_sheet(
    video: Path,
    out_jpg: Path,
    *,
    duration_seconds: float,
    percentages: list[int],
) -> dict[str, Any]:
    """Render a 3x3 contact sheet at the spec's required percentages."""
    percentages = [int(p) for p in percentages]
    if len(percentages) != 9:
        raise ValueError("contact sheet expects exactly 9 percentages (0,5,10,25,50,75,90,95,100)")
    tile_w, tile_h = 360, 640
    sheet = Image.new("RGB", (tile_w * 3, tile_h * 3), (10, 10, 14))
    draw = ImageDraw.Draw(sheet)
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_jpg.parent / "_sheet_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tiles: list[str] = []
    for i, pct in enumerate(percentages):
        t = duration_seconds * (pct / 100.0)
        if pct == 100:
            t = max(0.0, duration_seconds - 0.05)
        frame_path = tmp_dir / f"{i:02d}_{pct}.png"
        extract_frame(video, t, frame_path)
        with Image.open(frame_path) as img:
            tile = img.convert("RGB").resize((tile_w, tile_h), Image.LANCZOS)
        x = (i % 3) * tile_w
        y = (i // 3) * tile_h
        sheet.paste(tile, (x, y))
        draw.rectangle([x, y, x + 72, y + 26], fill=(8, 8, 12))
        draw.text((x + 8, y + 6), f"{pct}%  {t:.1f}s", fill=(245, 245, 240))
        tiles.append(str(frame_path))
    sheet.save(out_jpg, quality=92)
    return {"contact_sheet": str(out_jpg), "percentages": percentages, "tiles": tiles}


def extract_cover(video: Path, out_jpg: Path, time_s: float) -> dict[str, Any]:
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    tmp_png = out_jpg.with_suffix(".cover_tmp.png")
    extract_frame(video, time_s, tmp_png)
    try:
        with Image.open(tmp_png) as img:
            img.convert("RGB").save(out_jpg, quality=95)
    finally:
        tmp_png.unlink(missing_ok=True)
    return {"cover": str(out_jpg), "time_s": round(float(time_s), 3)}


def cover_from_asset_image(
    source: Path,
    out_jpg: Path,
    *,
    width: int = 1080,
    height: int = 1920,
) -> dict[str, Any]:
    """Save an enlarged main-asset hero render as the 1080x1920 cover."""
    source = Path(source)
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as img:
        rgba = img.convert("RGBA")
        scale = max(width / rgba.width, height / rgba.height)
        new_size = (
            max(1, round(rgba.width * scale)),
            max(1, round(rgba.height * scale)),
        )
        resized = rgba.resize(new_size, Image.Resampling.LANCZOS)
        left = (new_size[0] - width) // 2
        top = (new_size[1] - height) // 2
        cropped = resized.crop((left, top, left + width, top + height))
        canvas = Image.new("RGBA", (width, height), (7, 9, 13, 255))
        canvas.alpha_composite(cropped)
        canvas.convert("RGB").save(out_jpg, quality=95)
    return {
        "cover": str(out_jpg),
        "source": str(source),
        "source_kind": "main_asset",
        "time_s": None,
    }


def extract_jpg_frame(video: Path, time_s: float, out_jpg: Path) -> dict[str, Any]:
    """Extract one real frame from the final video as a high-quality JPEG."""
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    tmp_png = out_jpg.with_suffix(".frame_tmp.png")
    extract_frame(video, time_s, tmp_png)
    try:
        with Image.open(tmp_png) as img:
            img.convert("RGB").save(out_jpg, quality=95)
    finally:
        tmp_png.unlink(missing_ok=True)
    return {"path": str(out_jpg), "time_s": round(float(time_s), 3)}


def make_storyboard(
    video: Path,
    out_jpg: Path,
    *,
    duration_seconds: float,
    frame_count: int = 20,
    columns: int = 5,
    tile_w: int = 180,
    tile_h: int = 320,
) -> dict[str, Any]:
    """Render a dense timeline storyboard (default 20 frames, 5x4 grid)."""
    if frame_count < 2:
        raise ValueError("storyboard needs at least 2 frames")
    rows = int(math.ceil(frame_count / float(columns)))
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_jpg.parent / "_storyboard_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGB", (tile_w * columns, tile_h * rows), (10, 10, 14))
    draw = ImageDraw.Draw(sheet)
    frames: list[dict[str, Any]] = []
    for index in range(frame_count):
        if index == frame_count - 1:
            t = max(0.0, duration_seconds - 0.05)
        else:
            t = duration_seconds * index / float(frame_count - 1)
        frame_path = tmp_dir / f"{index:02d}_{t:.2f}s.png"
        extract_frame(video, t, frame_path)
        with Image.open(frame_path) as img:
            tile = img.convert("RGB").resize((tile_w, tile_h), Image.LANCZOS)
        x = (index % columns) * tile_w
        y = (index // columns) * tile_h
        sheet.paste(tile, (x, y))
        draw.rectangle([x, y, x + 62, y + 20], fill=(8, 8, 12))
        draw.text((x + 6, y + 4), f"{t:.1f}s", fill=(245, 245, 240))
        frames.append({"path": str(frame_path), "time_s": round(t, 3)})
    sheet.save(out_jpg, quality=92)
    return {
        "storyboard": str(out_jpg),
        "frame_count": frame_count,
        "columns": columns,
        "frames": frames,
    }


def make_audio_visuals(
    wav_path: Path,
    waveform_png: Path,
    spectrogram_png: Path,
) -> dict[str, Any]:
    """Generate waveform and spectrogram PNGs with repo-local FFmpeg."""
    wav_path = Path(wav_path)
    waveform_png = Path(waveform_png)
    spectrogram_png = Path(spectrogram_png)
    waveform_png.parent.mkdir(parents=True, exist_ok=True)
    spectrogram_png.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(wav_path),
            "-filter_complex", "showwavespic=s=1200x300:colors=0x62D8CF",
            "-frames:v", "1", str(waveform_png),
        ],
        check=True,
    )
    subprocess.run(
        [
            ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(wav_path),
            "-lavfi", "showspectrumpic=s=1200x400:legend=1",
            "-frames:v", "1", str(spectrogram_png),
        ],
        check=True,
    )
    return {
        "audio_waveform": str(waveform_png),
        "audio_spectrogram": str(spectrogram_png),
    }
