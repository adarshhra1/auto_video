#!/usr/bin/env python3
"""Transcribe audio/video with faster-whisper into word-level JSON, SRT, and Reels ASS."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
import numpy as np
from faster_whisper import WhisperModel

REPO_ROOT = Path(__file__).resolve().parent.parent
FFMPEG = str(REPO_ROOT / ".venv" / "bin" / "ffmpeg")


def _format_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def _format_ass_time(seconds: float) -> str:
    cs = max(0, int(round(seconds * 100)))
    hrs, rem = divmod(cs, 360_000)
    mins, rem = divmod(rem, 6000)
    secs, centis = divmod(rem, 100)
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{centis:02d}"


def group_words(words: list[dict], max_words: int = 3, pause_gap: float = 0.18) -> list[dict]:
    groups: list[dict] = []
    buf: list[dict] = []

    def flush() -> None:
        if not buf:
            return
        groups.append(
            {
                "id": f"c{len(groups)}",
                "text": " ".join(w["text"] for w in buf),
                "start": buf[0]["start"],
                "end": buf[-1]["end"],
                "words": list(buf),
            }
        )
        buf.clear()

    for w in words:
        if buf:
            gap = w["start"] - buf[-1]["end"]
            prev_ends_sentence = buf[-1]["text"][-1:] in ".!?"
            if len(buf) >= max_words or gap >= pause_gap or prev_ends_sentence:
                flush()
        buf.append(w)

    flush()
    return groups


def write_srt(groups: list[dict], path: Path) -> None:
    lines: list[str] = []
    for idx, g in enumerate(groups, start=1):
        lines.append(str(idx))
        lines.append(f"{_format_srt_time(g['start'])} --> {_format_srt_time(g['end'])}")
        lines.append(g["text"])
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def write_ass(groups: list[dict], path: Path, font_name: str = "Arial", font_size: int = 64) -> None:
    # Positioned inside the dedicated 1080x1920 Reels caption lane
    # (MarginV=400 with bottom alignment puts the text around y=1460..1600).
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "PlayResX: 1080",
            "PlayResY: 1920",
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Reels,{font_name},{font_size},&H00FFFFFF,&H0000D7FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,120,192,400,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
    events: list[str] = []
    for g in groups:
        # Word-by-word karaoke highlight using \k tags
        parts: list[str] = []
        for w in g["words"]:
            dur_cs = max(1, int(round((w["end"] - w["start"]) * 100)))
            parts.append(f"{{\\k{dur_cs}}}{w['text']}")
        events.append(
            f"Dialogue: 0,{_format_ass_time(g['start'])},{_format_ass_time(g['end'])},Reels,,0,0,0,,{' '.join(parts)}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")


def decode_audio_ffmpeg(input_path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Decode any audio/video file to mono float32 PCM via repo-local FFmpeg."""
    proc = subprocess.run(
        [
            FFMPEG,
            "-nostdin",
            "-threads",
            "0",
            "-i",
            str(input_path),
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32)


def transcribe_file(
    input_path: Path,
    model_size: str,
    language: str | None,
    max_words: int,
) -> dict:
    # Ensure static_ffmpeg is available on PATH
    os.environ["PATH"] = f"{REPO_ROOT / '.venv' / 'bin'}:{os.environ.get('PATH', '')}"

    audio_pcm = decode_audio_ffmpeg(input_path)
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments_iter, info = model.transcribe(
        audio_pcm,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300},
    )

    words: list[dict] = []
    segments: list[dict] = []
    for seg in segments_iter:
        seg_text = seg.text.strip()
        if not seg_text:
            continue
        segments.append(
            {
                "id": len(segments),
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": seg_text,
            }
        )
        for w in seg.words or []:
            tok = w.word.strip()
            if not tok or tok in {"♪", ""}:
                continue
            words.append(
                {
                    "id": f"w{len(words)}",
                    "text": tok,
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                }
            )

    groups = group_words(words, max_words=max_words)
    return {
        "source": str(input_path),
        "model": model_size,
        "language": info.language,
        "duration": round(float(info.duration), 3),
        "word_count": len(words),
        "words": words,
        "groups": groups,
        "segments": segments,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Faster-Whisper word-level caption generator")
    parser.add_argument("--input", "-i", type=Path, required=True, help="Audio or video file")
    parser.add_argument("--model", "-m", default="base.en", help="Whisper model (base.en, small.en, small, medium.en)")
    parser.add_argument("--language", "-l", default=None, help="Optional language code (e.g. en, hi)")
    parser.add_argument("--max-words", type=int, default=3, help="Max words per Reels caption group (default: 3)")
    parser.add_argument("--out-json", type=Path, default=Path("work/transcript.json"), help="Output transcript JSON")
    parser.add_argument("--out-srt", type=Path, default=None, help="Optional output SRT path")
    parser.add_argument("--out-ass", type=Path, default=None, help="Optional output Reels ASS path")
    args = parser.parse_args()

    result = transcribe_file(args.input, args.model, args.language, args.max_words)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(result, indent=2), encoding="utf-8")

    if args.out_srt:
        write_srt(result["groups"], args.out_srt)
    if args.out_ass:
        write_ass(result["groups"], args.out_ass)

    print(
        json.dumps(
            {
                "transcript_json": str(args.out_json),
                "srt": str(args.out_srt) if args.out_srt else None,
                "ass": str(args.out_ass) if args.out_ass else None,
                "duration": result["duration"],
                "word_count": result["word_count"],
                "group_count": len(result["groups"]),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
