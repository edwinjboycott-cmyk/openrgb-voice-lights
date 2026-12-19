#!/usr/bin/env python3
"""Read/set the Corsair K57 Wireless lighting mode through the Slipstream receiver (1b1c:1ba6).
Usage: corsair-mode.py status   -> keyboard id, battery, mode (1=hardware/on-board, 2=software)
       corsair-mode.py hw       -> switch keyboard back to hardware (on-board) lighting
Corsair protocol V2: 65-byte reports on the receiver's vendor interface (usage page 0xFF42).
Target byte 0x08 = receiver, 0x09 = wireless keyboard. Cmd 0x01 = set property, 0x02 = get.
Property 0x03 = mode, 0x0F = battery (x10 %), 0x10 = battery status, 0x12 = product id,
0x44 = brightness level 0-3 (0 = dark; only settable in software mode)."""
import os, sys, select, glob

def find_dev():
    """Keyboard on USB cable (1b6e, target 0x08) first, else the receiver (1ba6, target 0x09)."""
    for pid, tgt in (('00001B6E', 0x08), ('00001BA6', 0x09)):
        for h in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
            try:
                ue = open(h + '/device/uevent').read()
            except OSError:
                continue
            if '00001B1C:' + pid in ue and '/input1\n' in ue:
                return '/dev/' + os.path.basename(h), tgt
    sys.exit('keyboard (cable) or Slipstream receiver vendor interface not found')

path, KB = find_dev()
print('link:', 'USB cable' if KB == 0x08 else 'wireless receiver', path)
dev = os.open(path, os.O_RDWR)

def xfer(target, cmd, *args):
    while select.select([dev], [], [], 0)[0]:
        os.read(dev, 64)
    os.write(dev, bytes([0x00, target, cmd] + list(args)).ljust(65, b'\0'))
    for _ in range(5):
        if not select.select([dev], [], [], 1.0)[0]:
            return None
        d = os.read(dev, 64)
        if len(d) > 4 and d[1] == cmd:
            return d
    return None

def get(prop, target=None):
    target = KB if target is None else target
    d = xfer(target, 0x02, prop, 0x00)
    if d is None or d[2] != 0:
        return None
    return d[3] | d[4] << 8

if len(sys.argv) > 1 and sys.argv[1] == 'hw':
    d = xfer(KB, 0x01, 0x03, 0x00, 0x01)
    print('set hardware mode:', 'ok' if d and d[2] == 0 else 'FAILED')

pid, mode, batt, bst, lvl = get(0x12), get(0x03), get(0x0F), get(0x10), get(0x44)
if pid is None:
    print('keyboard not answering (asleep or off?)'); sys.exit(1)
print(f'keyboard pid {pid:04X} (1B6E = K57 RGB Wireless)  battery {batt/10 if batt is not None else "?"}%  '
      f'battery status {bst}  mode {mode} ({ {1:"hardware/on-board", 2:"software - dark unless an app drives it"}.get(mode, "?") })  brightness level {lvl} (0-3)')
