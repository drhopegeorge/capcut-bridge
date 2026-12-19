#!/usr/bin/env bash
# Installs CapCut Bridge on a Mac and connects it to Claude Code.
# Run from inside the capcut-bridge folder:  ./install.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${CAPCUT_BRIDGE_HOME:-$HOME/.capcut-bridge}"
VENV="$HOME_DIR/venv"

echo "==> Checking for Python 3.10 or newer"
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10+ not found. Install it with:  brew install python"; exit 1
fi
echo "    using $PY"

echo "==> Checking for ffmpeg (used to read clip lengths)"
if ! command -v ffprobe >/dev/null 2>&1 && [ ! -x /opt/homebrew/bin/ffprobe ] && [ ! -x /usr/local/bin/ffprobe ]; then
  if command -v brew >/dev/null 2>&1; then
    brew install ffmpeg
  else
    echo "ffmpeg not found. Install Homebrew (https://brew.sh), then run:  brew install ffmpeg"; exit 1
  fi
fi

echo "==> Installing the bridge into $VENV"
mkdir -p "$HOME_DIR"
"$PY" -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
# Editable install: the bridge runs from this folder, so keep it where it is.
"$VENV/bin/pip" install --quiet -e "$HERE"

echo "==> Connecting it to Claude Code"
if command -v claude >/dev/null 2>&1; then
  claude mcp remove capcut --scope user >/dev/null 2>&1 || true
  claude mcp add capcut --scope user -- "$VENV/bin/capcut-bridge"
  echo "    Added. Start Claude Code and type /mcp to see 'capcut' connected."
else
  echo "    The 'claude' command wasn't found. Add this server to Claude Code yourself:"
  echo "    claude mcp add capcut --scope user -- \"$VENV/bin/capcut-bridge\""
fi

echo "==> Done."
