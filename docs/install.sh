#!/usr/bin/env bash
set -euo pipefail

EXTRAS="${LIMON_EXTRAS:-all}"
LIMON_HOME="${LIMON_HOME:-$HOME/.limon}"
VENV_DIR="$LIMON_HOME/venv"
BIN_DIR="$HOME/.local/bin"
USE_VENV=1
while [ "$#" -gt 0 ]; do
  case "$1" in
    --extras) EXTRAS="${2?Missing extras}"; shift 2 ;;
    --extras=*) EXTRAS="${1#*=}"; shift ;;
    --venv-dir) VENV_DIR="${2?Missing directory}"; shift 2 ;;
    --venv-dir=*) VENV_DIR="${1#*=}"; shift ;;
    --bin-dir) BIN_DIR="${2?Missing directory}"; shift 2 ;;
    --bin-dir=*) BIN_DIR="${1#*=}"; shift ;;
    --no-venv) USE_VENV=0; shift ;;
    -h|--help) echo "install.sh [--extras all|claude|openai|gemini] [--venv-dir DIR] [--bin-dir DIR] [--no-venv]"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done
PYTHON=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    PYTHON="$candidate"; break
  fi
done
if [ -z "$PYTHON" ]; then echo "Python 3.9+ is required." >&2; exit 1; fi

SOURCE=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
  if [ -f "$SCRIPT_DIR/../pyproject.toml" ]; then
    SOURCE="$(cd -- "$SCRIPT_DIR/.." && pwd)"
  fi
fi
TMP=""
cleanup() { if [ -n "$TMP" ]; then rm -rf -- "$TMP"; fi; }
trap cleanup EXIT
if [ -z "$SOURCE" ] || [ ! -f "$SOURCE/pyproject.toml" ]; then
  command -v git >/dev/null 2>&1 || { echo "Git is required." >&2; exit 1; }
  TAG="$("$PYTHON" -c 'import json,re,urllib.request; r=urllib.request.Request("https://api.github.com/repos/horoslinux/limon/releases/latest", headers={"User-Agent":"limon-installer"}); t=json.load(urllib.request.urlopen(r, timeout=20))["tag_name"]; assert re.fullmatch(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", t), "Invalid release tag"; print(t)')"
  TMP="$(mktemp -d)"
  git clone --depth 1 --branch "$TAG" https://github.com/horoslinux/limon.git "$TMP/source"
  SOURCE="$TMP/source"
fi
if [ "$USE_VENV" -eq 1 ]; then
  "$PYTHON" -m venv "$VENV_DIR"
  PYTHON="$VENV_DIR/bin/python"
fi
SPEC="$SOURCE"
if [ -n "$EXTRAS" ]; then SPEC="$SOURCE[$EXTRAS]"; fi
"$PYTHON" -m pip install --upgrade "$SPEC"
if [ "$USE_VENV" -eq 1 ]; then
  VENV_ABS="$(cd -- "$VENV_DIR" && pwd)"
  printf '%s' "$EXTRAS" > "$VENV_ABS/.limon-extras"
  mkdir -p "$LIMON_HOME"
  cp "$SOURCE/docs/uninstall.sh" "$LIMON_HOME/uninstall.sh"
  mkdir -p "$BIN_DIR"
  LINK="$BIN_DIR/limon"
  if [ -e "$LINK" ] && [ ! -L "$LINK" ]; then
    echo "$LINK already exists and was left unchanged. Command: $VENV_ABS/bin/limon" >&2
  else
    ln -sfn "$VENV_ABS/bin/limon" "$LINK"
  fi
  if [ "$(uname -s)" = Linux ] && [ -f "$SOURCE/docs/assets/limon-256.png" ]; then
    DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
    mkdir -p "$DATA_DIR/applications" "$DATA_DIR/icons/hicolor/256x256/apps"
    cp "$SOURCE/docs/assets/limon-256.png" "$DATA_DIR/icons/hicolor/256x256/apps/limon.png"
    cat > "$DATA_DIR/applications/limon.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Limon
Exec="$VENV_ABS/bin/limon"
Icon=limon
Terminal=true
Categories=Utility;
DESKTOP
  fi
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Add to PATH to use the command: export PATH=\"$BIN_DIR:\$PATH\"" ;;
  esac
fi
echo "Installation complete. To update: limon update"
