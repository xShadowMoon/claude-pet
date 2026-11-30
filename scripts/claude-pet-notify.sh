#!/usr/bin/env bash
# Purpose: Forward lifecycle events to the local pet on macOS or Linux.
# Usage: claude-pet-notify.sh <event> [port] [wake]
EVT="$1"
PORT="${2:-47828}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$SCRIPT_DIR"
if [ "$(basename "$SCRIPT_DIR")" = "scripts" ] && [ -d "$SCRIPT_DIR/../src/petapp" ]; then
  ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
if ! curl -s -m 2 --noproxy 127.0.0.1 -X POST -H "Content-Type: application/json" --data-binary @- \
  -o /dev/null "http://127.0.0.1:${PORT}/e/${EVT}?src=claude-pet" >/dev/null 2>&1; then
  if [ "$3" = "wake" ] && [ ! -e "$ROOT_DIR/data/no-autowake" ]; then
    (cd "$ROOT_DIR" && PYTHONPATH="$ROOT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" nohup python3 -m petapp >/dev/null 2>&1 &)
  fi
fi
exit 0
