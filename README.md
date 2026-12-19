# 🎙️⌨️ openrgb-voice-lights

**Your keyboard glows with your voice: blue at rest, purple-to-pink as you talk, green while your voice assistant records, teal while it answers.**

A small Linux toolkit for RGB lighting without vendor software:

- **`voice-lights.py`**: the whole keyboard reacts to your mic level and to your voice assistant's state, ~25 updates a second.
- **`keyboard-keepalive.py`**: keeps the keyboard one solid colour through sleep/wake, receiver replug and cable/wireless switches.
- **`case-blue.sh`**: sets the motherboard and case lights to one solid colour with [OpenRGB](https://openrgb.org).
- **`corsair-mode.py`**: reads battery, lighting mode and brightness level; puts the keyboard back on its own lighting.
- udev rules and systemd user units so it all runs at login without root.

The keyboard scripts talk to a **Corsair K57 RGB Wireless** directly (Corsair protocol V2 over hidraw, through the
Slipstream receiver or the USB cable). No iCUE, no OpenRGB process needed for them. Other Corsair V2 keyboards will
likely work with small changes (product id and LED count).

## What the colours mean (voice-lights)
| You see | When |
|---|---|
| solid blue (or your colour) | idle, quiet |
| blue → purple → pink, brighter when louder | you're talking (not recording) |
| green → yellow → white with loudness | your assistant is recording |
| white flash | you just sent |
| orange breathing | processing (speech-to-text, thinking) |
| teal breathing | the assistant is speaking |
| dim red | mic muted (a hardware mute button that sends pure silence) |
| off | the "dark" file exists (night mode) |

## Quick start
```bash
git clone https://github.com/edwinjboycott-cmyk/openrgb-voice-lights ~/openrgb-voice-lights
cd ~/openrgb-voice-lights

# 1. let your user talk to the keyboard (and case lights) without root
sudo cp udev/*.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger
#    (unplug/replug the receiver once)

# 2. check the keyboard answers
python3 -I corsair-mode.py status

# 3. pick ONE of these (they conflict on purpose)
mkdir -p ~/.config/systemd/user && cp systemd/*.service ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user enable --now voice-lights      # reacts to voice
# systemctl --user enable --now keyboard-blue   # plain solid colour

# 4. optional: motherboard + case lights (needs OpenRGB from https://openrgb.org)
OPENRGB=~/Applications/OpenRGB.AppImage ./case-blue.sh 0000FF
systemctl --user enable case-blue               # at login (set OPENRGB in the unit if it isn't on PATH)
```
Needs Python 3 (standard library only) and `parec` (`pulseaudio-utils`, works with PipeWire too) for the mic level.

## Hooking up your voice assistant
voice-lights reads **one word** from a state file. Have your push-to-talk script, assistant or TTS wrapper write it:
```bash
S="$XDG_RUNTIME_DIR/voice-lights.state"
echo recording  > "$S"   # mic is being recorded
echo sent       > "$S"   # white flash, then processing
echo processing > "$S"   # speech-to-text / thinking
echo speaking   > "$S"   # the assistant is talking
echo idle       > "$S"
touch "$XDG_RUNTIME_DIR/voice-lights.dark"   # keys off; rm it to turn them back on
```
A state older than 10 minutes counts as idle, so a crashed writer can't leave the keyboard stuck on a colour.
Without any writer, voice-lights still reacts to your mic level.

| Env var | Default |
|---|---|
| `VOICE_LIGHTS_STATE_FILE` | `$XDG_RUNTIME_DIR/voice-lights.state` |
| `VOICE_LIGHTS_DARK_FILE` | `$XDG_RUNTIME_DIR/voice-lights.dark` |
| `VOICE_LIGHTS_IDLE` | `0000FF` |
| `VOICE_LIGHTS_LEVEL` | `3` (keyboard brightness level 1-3) |
| `VOICE_LIGHTS_STATE_MAX_AGE` | `600` seconds |

## How it works (and the gotchas it fixes)
- **Software vs hardware mode.** Corsair V2 keyboards show their on-board lighting in hardware mode (property `0x03 = 1`)
  and only take host colours in software mode (`0x03 = 2`). After sleep/wake the keyboard silently drops back to
  hardware mode, so both scripts check every 5 s and switch it back.
- **The "dark keyboard" trap.** In software mode the brightness level (property `0x44`, the brightness key's 0-3 setting)
  must be above 0 or every colour you send is acknowledged and nothing lights up. OpenRGB 1.1 never sets it; these scripts do.
- **Static mode doesn't stick on a K57.** OpenRGB's "Static" leaves the keyboard in hardware mode, so it keeps its own
  colours. A tiny background program sending colour frames is the only way to a custom solid colour.
- **Colour frame** = lighting resource `0x01`, three planes (R, G, B) of 137 LEDs, sent in 64-byte HID reports.
- **Cable or wireless.** Plugged in by cable the keyboard is its own USB device (target byte `0x08`); wireless it sits
  behind the receiver (target `0x09`). The scripts prefer the cable and switch over within 5 s.
- **Mic level** comes from `parec` at 16 kHz, 20 ms blocks; only the RMS level is kept (−50 dBFS → 0, −18 dBFS → 1),
  fast attack and slow release so it doesn't flicker. Nothing is recorded.
- On `SIGTERM` the keyboard is put back in hardware mode, so stopping the service never leaves it dark.
- `case-blue.sh` matches OpenRGB devices **by name** (`CASE_LIGHT_DEVICES`, default `MSI|NZXT`) and always skips anything
  named Corsair/keyboard, so a device reorder can never fight with voice-lights.

Other helpers: `keyboard-light.sh` (OpenRGB static colour, for keyboards where that works) and `keyboard-test.sh`
(red, green, blue, white for 3 s each through OpenRGB, then back to on-board lighting).

## Ideas welcome - open an issue
Per-key effects (a VU meter across the F-row), other Corsair V2 models, Razer/Logitech backends, a tiny state-writer
for popular voice assistants... Open an issue with your keyboard model and `corsair-mode.py status` output.

## License
MIT. Not affiliated with Corsair or OpenRGB. OpenRGB is a separate GPL-2.0 project: get it from https://openrgb.org.
