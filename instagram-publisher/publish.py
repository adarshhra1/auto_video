#!/usr/bin/env python3
"""Entry point for the local Instagram Reels publisher.

Run from the repository root with the repo-local interpreter:

    .venv/bin/python instagram-publisher/publish.py doctor --online
"""

from __future__ import annotations

import sys
from pathlib import Path

PUBLISHER_ROOT = Path(__file__).resolve().parent
if str(PUBLISHER_ROOT) not in sys.path:
    sys.path.insert(0, str(PUBLISHER_ROOT))

from instagram_publisher.cli import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
