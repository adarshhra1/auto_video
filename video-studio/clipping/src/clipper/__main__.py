"""Allow `python -m clipper` to invoke the CLI."""
from clipper.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
