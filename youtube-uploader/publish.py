#!/usr/bin/env python3
"""Entry point for the local YouTube Shorts uploader.

Run from the repository root with the repo-local interpreter:

    .venv/bin/python youtube-uploader/publish.py doctor --online --profile twoballloop
"""

from __future__ import annotations

import sys
from pathlib import Path

UPLOADER_ROOT = Path(__file__).resolve().parent
if str(UPLOADER_ROOT) not in sys.path:
    sys.path.insert(0, str(UPLOADER_ROOT))

from youtube_uploader.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
