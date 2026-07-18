#!/bin/bash
# 
# AI Documentary Studio — Bootstrap Script
# Creates local venv and installs all dependencies.
# No system-wide changes are made.
# 

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/venv"

echo ""
echo "  AI Documentary Studio — Setup"
echo ""

# 1. Create venv if it doesn't exist
if [ ! -d "$VENV_DIR" ]; then
  echo "→ Creating Python virtual environment at $VENV_DIR"
  python3 -m venv "$VENV_DIR"
else
  echo "→ Virtual environment already exists at $VENV_DIR"
fi

# 2. Activate venv
source "$VENV_DIR/bin/activate"
echo "→ Activated venv: $(which python)"

# 3. Upgrade pip inside venv only
pip install --upgrade pip --quiet

# 4. Install dependencies
echo "→ Installing Python dependencies..."
pip install -r "$SCRIPT_DIR/requirements.txt" --quiet

# 5. Copy .env if it doesn't exist
if [ ! -f "$SCRIPT_DIR/.env" ]; then
  cp "$SCRIPT_DIR/.env.example" "$SCRIPT_DIR/.env"
  echo ""
  echo "️  Created .env from .env.example"
  echo "   Please fill in your API keys in: $SCRIPT_DIR/.env"
else
  echo "→ .env already exists"
fi

echo ""
echo ""
echo "    Setup complete!"
echo ""
echo "  Activate the environment:"
echo "    source venv/bin/activate"
echo ""
echo "  Run the pipeline:"
echo "    python main.py --topic \"Mahabharata\""
echo ""
echo "  Start the API server:"
echo "    uvicorn api.server:app --reload"
echo ""
