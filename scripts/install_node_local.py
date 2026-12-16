#!/usr/bin/env python3
"""Download and verify official Node.js v22 LTS macOS arm64 binary into .tools/node."""
import hashlib
import os
import shutil
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / ".tools"
NODE_DIR = TOOLS_DIR / "node"
BIN_DIR = TOOLS_DIR / "bin"
VENV_BIN = ROOT / ".venv" / "bin"
BASE_URL = "https://nodejs.org/dist/latest-v22.x/"


def main() -> None:
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    BIN_DIR.mkdir(parents=True, exist_ok=True)

    with urllib.request.urlopen(BASE_URL + "SHASUMS256.txt") as resp:
        sums_text = resp.read().decode("utf-8")

    target_name = None
    expected_sha = None
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].endswith("-darwin-arm64.tar.gz"):
            expected_sha, target_name = parts[0], parts[1]
            break

    if not target_name or not expected_sha:
        raise RuntimeError("Could not find darwin-arm64.tar.gz in SHASUMS256.txt")

    archive_path = TOOLS_DIR / target_name
    print(f"Downloading {BASE_URL + target_name}...")
    urllib.request.urlretrieve(BASE_URL + target_name, archive_path)

    actual_sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if actual_sha != expected_sha:
        archive_path.unlink(missing_ok=True)
        raise RuntimeError(f"SHA256 mismatch: expected {expected_sha}, got {actual_sha}")
    print(f"Verified SHA256: {actual_sha}")

    if NODE_DIR.exists():
        shutil.rmtree(NODE_DIR)

    extract_root = TOOLS_DIR / "_node_extract"
    if extract_root.exists():
        shutil.rmtree(extract_root)
    extract_root.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive_path, "r:gz") as tf:
        tf.extractall(extract_root, filter="data")

    extracted_dirs = [p for p in extract_root.iterdir() if p.is_dir()]
    if len(extracted_dirs) != 1:
        raise RuntimeError(f"Unexpected extracted contents: {extracted_dirs}")

    extracted_dirs[0].rename(NODE_DIR)
    shutil.rmtree(extract_root)
    archive_path.unlink(missing_ok=True)

    for exe in ("node", "npm", "npx"):
        src = NODE_DIR / "bin" / exe
        for dest_dir in (BIN_DIR, VENV_BIN):
            if dest_dir.exists():
                dest = dest_dir / exe
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                os.symlink(src, dest)

    print(f"Installed Node.js into {NODE_DIR}")


if __name__ == "__main__":
    main()
