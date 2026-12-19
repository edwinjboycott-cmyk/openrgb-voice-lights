#!/bin/bash
# Set the motherboard and case RGB lights to one solid colour (default blue) with OpenRGB.
# Uses OpenRGB "Direct" mode: many board/case controllers have no "static" mode; Direct with one colour = static.
# Devices are matched by NAME, not index, so a reorder can never hit the keyboard (voice-lights owns that one).
# Usage: case-blue.sh [HEX]
#   CASE_LIGHT_DEVICES  extended regex of OpenRGB device names to set (default 'MSI|NZXT');
#                       see the names with:  openrgb --noautoconnect -l
#   OPENRGB             path to OpenRGB (default: "openrgb" on PATH, e.g. a symlink to the AppImage)
COLOR="${1:-0000FF}"
APP="${OPENRGB:-openrgb}"
MATCH="${CASE_LIGHT_DEVICES:-MSI|NZXT}"
LIST=$(timeout 90 "$APP" --noautoconnect -l 2>/dev/null | grep -E '^[0-9]+: ')
args=()
while IFS= read -r line; do
  idx=${line%%:*}
  args+=(--device "$idx" --mode direct --color "$COLOR")
done < <(echo "$LIST" | grep -E "^[0-9]+: .*($MATCH)" | grep -viE 'corsair|keyboard')
if [ ${#args[@]} -eq 0 ]; then echo "$(date -Is) no devices matching '$MATCH' found"; exit 1; fi
timeout 90 "$APP" --noautoconnect "${args[@]}" >/dev/null 2>&1
echo "$(date -Is) set $COLOR: ${args[*]}"
