#!/bin/bash
# Double-click this file (macOS) to start the viewer in its own window.
cd "$(dirname "$0")"
if ! command -v uv >/dev/null 2>&1; then
  echo "This viewer needs 'uv'. Install it with:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  read -n 1 -s -r -p "Press any key to close."
  exit 1
fi
uv run --quiet fmri-viewer
