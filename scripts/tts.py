#!/usr/bin/env python3
"""Generate voiceovers with Edge TTS and export audio + word boundaries."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import edge_tts

DEFAULT_VOICE = "en-US-AndrewNeural"


async def list_voices(locale: str | None) -> None:
    voices = await edge_tts.list_voices()
    for v in voices:
        if locale and not v["Locale"].lower().startswith(locale.lower()):
            continue
        print(f"{v['ShortName']}\t{v['Gender']}\t{v['Locale']}\t{','.join(v.get('VoiceTag', {}).get('VoicePersonalities', []))}")


async def _stream_audio(
    text: str,
    out_audio: Path,
    voice: str,
    rate: str,
    pitch: str,
    boundary: str,
) -> tuple[edge_tts.SubMaker, list[dict]]:
    communicate = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch, boundary=boundary)
    submaker = edge_tts.SubMaker()
    words: list[dict] = []

    with out_audio.open("wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                submaker.feed(chunk)
                if chunk["type"] == "WordBoundary":
                    start = chunk["offset"] / 10_000_000
                    dur = chunk["duration"] / 10_000_000
                    words.append(
                        {
                            "id": f"w{len(words)}",
                            "text": chunk["text"],
                            "start": round(start, 3),
                            "end": round(start + dur, 3),
                        }
                    )
    return submaker, words


async def synthesize(
    text: str,
    out_audio: Path,
    voice: str,
    rate: str,
    pitch: str,
    out_words: Path | None,
    out_srt: Path | None,
) -> None:
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    try:
        submaker, words = await _stream_audio(text, out_audio, voice, rate, pitch, "WordBoundary")
    except Exception:
        # Some MultilingualNeural voices reject WordBoundary; SentenceBoundary still delivers full audio.
        submaker, words = await _stream_audio(text, out_audio, voice, rate, pitch, "SentenceBoundary")

    if out_words and not words:
        out_audio.unlink(missing_ok=True)
        raise SystemExit(
            "Edge TTS returned no word boundaries. Use a WordBoundary-capable "
            "voice (for example en-US-AndrewNeural) before building captions."
        )

    if out_words:
        out_words.parent.mkdir(parents=True, exist_ok=True)
        out_words.write_text(json.dumps({"voice": voice, "words": words}, indent=2), encoding="utf-8")

    if out_srt:
        out_srt.parent.mkdir(parents=True, exist_ok=True)
        out_srt.write_text(submaker.get_srt(), encoding="utf-8")

    print(json.dumps({"audio": str(out_audio), "voice": voice, "word_count": len(words)}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Edge TTS voiceover generator for Reels")
    parser.add_argument("--list-voices", action="store_true", help="List available Edge TTS voices")
    parser.add_argument("--locale", default=None, help="Filter voices by locale prefix (e.g. en-US, en-IN)")
    parser.add_argument("--text", default=None, help="Spoken text")
    parser.add_argument("--file", type=Path, default=None, help="Path to text file to read")
    parser.add_argument("--voice", default=DEFAULT_VOICE, help=f"Edge TTS voice (default: {DEFAULT_VOICE})")
    parser.add_argument("--rate", default="+0%", help="Speech rate adjustment, e.g. +10%% or -5%%")
    parser.add_argument("--pitch", default="+0Hz", help="Pitch adjustment, e.g. +0Hz")
    parser.add_argument("--out", type=Path, default=Path("work/voiceover.mp3"), help="Output MP3 path")
    parser.add_argument("--words-json", type=Path, default=None, help="Optional path for Edge word-boundary JSON")
    parser.add_argument("--srt", type=Path, default=None, help="Optional path for SRT file")
    args = parser.parse_args()

    if args.list_voices:
        asyncio.run(list_voices(args.locale))
        return

    text = args.text
    if args.file:
        text = args.file.read_text(encoding="utf-8").strip()
    if not text:
        parser.error("Provide --text or --file (or --list-voices)")

    asyncio.run(synthesize(text, args.out, args.voice, args.rate, args.pitch, args.words_json, args.srt))


if __name__ == "__main__":
    main()
