from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def fake_probe(width=1080, height=1920, duration=42.0):
    def runner(path, ffprobe_path):
        return {
            "streams": [
                {
                    "codec_type": "video", "codec_name": "h264",
                    "width": width, "height": height,
                    "avg_frame_rate": "30/1", "duration": str(duration),
                },
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"duration": str(duration), "format_name": "mov,mp4"},
        }
    return runner
