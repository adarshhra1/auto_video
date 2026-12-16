#!/usr/bin/env bash
# Source this file to put the repo-local Python, Node, FFmpeg, and HyperFrames tools on PATH.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$REPO_ROOT/.venv/bin:$REPO_ROOT/.tools/bin:$REPO_ROOT/node_modules/.bin:$PATH"
export HYPERFRAMES_FFMPEG_PATH="$REPO_ROOT/.venv/bin/ffmpeg"
export HYPERFRAMES_FFPROBE_PATH="$REPO_ROOT/.venv/bin/ffprobe"
