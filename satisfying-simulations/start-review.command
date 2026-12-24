#!/bin/zsh
# Double-click to start the interactive video review page with source reload.
# If macOS says it is not executable, run once in Terminal:
#   chmod +x start-review.command
cd "$(dirname "$0")" || exit 1
(sleep 1; open "http://127.0.0.1:8766") &
exec ../.venv/bin/python review_server.py --reload
