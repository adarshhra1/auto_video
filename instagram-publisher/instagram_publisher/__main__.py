"""Allow `python -m instagram_publisher` when this folder is on PYTHONPATH."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
