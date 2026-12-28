#!/usr/bin/env bash
# Remove the Limon package and its desktop entries.
# Usage: bash uninstall.sh [--venv-dir DIR] [--bin-dir DIR]
set -euo pipefail
VENV_DIR="${LIMON_HOME:-$HOME/.limon}/venv"
BIN_DIR="$HOME/.local/bin"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --venv-dir) VENV_DIR="${2:?Directory required}"; shift 2 ;;
    --bin-dir) BIN_DIR="${2:?Directory required}"; shift 2 ;;
    -h|--help) echo "bash uninstall.sh [--venv-dir DIR] [--bin-dir DIR]"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done
if [ ! -x "$VENV_DIR/bin/python" ] || [ ! -f "$VENV_DIR/.limon-extras" ]; then
  echo "Virtual environment not found: $VENV_DIR. Use --venv-dir for a custom location." >&2
  exit 1
fi
VENV_ABS="$(cd -- "$VENV_DIR" && pwd)"
"$VENV_ABS/bin/python" -m pip uninstall -y limon
rm -- "$VENV_ABS/.limon-extras"
LINK="$BIN_DIR/limon"
if [ -L "$LINK" ] && [ "$(readlink "$LINK")" = "$VENV_ABS/bin/limon" ]; then
  rm -- "$LINK"
fi
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP="$DATA_DIR/applications/limon.desktop"
if [ -f "$DESKTOP" ] && grep -Fxq "Exec=\"$VENV_ABS/bin/limon\"" "$DESKTOP"; then
  rm -- "$DESKTOP"
  rm -f -- "$DATA_DIR/icons/hicolor/256x256/apps/limon.png"
fi
echo "Limon was removed. The virtual environment and user settings were preserved."
