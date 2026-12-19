#!/bin/bash
# Turn on the Corsair keyboard backlight with OpenRGB (no GUI, no window, no focus change).
# Usage: keyboard-light.sh [COLOR_HEX] [BRIGHTNESS_0-100]   e.g. keyboard-light.sh FFFFFF 100
#   KEEP=1 keyboard-light.sh ...   also leaves an OpenRGB SDK server running (port 6742) in case
#                                  the keyboard drops the color when OpenRGB exits.
# Needs the udev rule udev/60-corsair-openrgb.rules installed first. OpenRGB's own log: ~/.config/OpenRGB/logs/
# OPENRGB=/path/to/OpenRGB.AppImage if it isn't on PATH as "openrgb".
# Note: on a K57, Static mode leaves the keyboard showing its on-board lighting; use keyboard-keepalive.py instead.
set -u
APP=${OPENRGB:-openrgb}
COLOR=${1:-FFFFFF}
BRIGHT=${2:-100}
echo "=== $(date '+%F %T') color=$COLOR brightness=$BRIGHT"

# Find the Corsair device index (skips any other RGB devices).
IDX=""
for try in 1 2 3; do
  LIST=$("$APP" --noautoconnect --list-devices 2>/dev/null)
  IDX=$(printf '%s\n' "$LIST" | grep -m1 -E '^[0-9]+: .*Corsair' | cut -d: -f1)
  [ -n "$IDX" ] && break
  sleep 5   # receiver/keyboard may still be waking up after login
done
if [ -z "$IDX" ]; then
  echo "No Corsair device found. Device list was:"; printf '%s\n' "$LIST"
  exit 1
fi
echo "Using device $IDX: $(printf '%s\n' "$LIST" | grep -m1 "^$IDX: ")"

if [ "${KEEP:-0}" = 1 ]; then
  pgrep -f 'OpenRGB.*--server' >/dev/null || \
    setsid "$APP" --noautoconnect --server -d "$IDX" -m static -c "$COLOR" -b "$BRIGHT" </dev/null &
else
  "$APP" --noautoconnect -d "$IDX" -m static -c "$COLOR" -b "$BRIGHT"
fi
