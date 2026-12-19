#!/bin/bash
# Visual test: keyboard goes red, green, blue, white (3 s each), then back to its own
# on-board lighting. No window, no focus change. Watch the keyboard while it runs.
# Stop keyboard-keepalive / voice-lights first. OPENRGB=/path/to/OpenRGB.AppImage if it isn't on PATH as "openrgb".
APP=${OPENRGB:-openrgb}
DIR=$(cd "$(dirname "$0")" && pwd)
for c in FF0000 00FF00 0000FF FFFFFF; do
  echo "color $c"
  "$APP" --noautoconnect --server --server-port 6799 -d 0 -m direct -c "$c" </dev/null >/dev/null 2>&1 &
  pid=$!
  sleep 3.5          # ~0.3 s for OpenRGB to find the keyboard, then 3 s of color
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
done
python3 -I "$DIR/corsair-mode.py" hw    # back to the keyboard's own lighting + brightness key
