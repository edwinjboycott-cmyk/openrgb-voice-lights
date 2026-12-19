#!/usr/bin/env python3
"""Keep the Corsair K57 RGB Wireless keyboard a solid color (default blue) through sleep/wake
and receiver replug, wireless or plugged in by USB cable. Talks to the keyboard directly (Corsair protocol V2 / "bragi") through the
Slipstream receiver's vendor hidraw interface. No OpenRGB needed.
Usage: keyboard-keepalive.py [COLOR_HEX] [LEVEL]   (default 0000FF 3; run with python3 -I)
       LEVEL = keyboard brightness 1-3 (property 0x44, the same levels as the brightness key)
Every 5 s it reads the keyboard's lighting mode and brightness level:
  - mode 1 (hardware, after sleep/wake)    -> set software mode (2) again
  - brightness level not LEVEL (0 = dark!) -> set it (only works in software mode)
  - then, or at least every 30 s, it sends a full color frame (137 LEDs x R,G,B planes).
Why the brightness: OpenRGB never sets property 0x44. With 0x44 = 0 the keyboard stays dark in
software mode no matter what colors are sent (ckb-next sets it to 3).
Logs changes only, to stdout (journalctl --user -u keyboard-blue). Stop: kill this process (SIGTERM); the keyboard is put
back in hardware mode (its own on-board lighting)."""
import os, sys, glob, time, select, signal

COLOR = (sys.argv[1] if len(sys.argv) > 1 else '0000FF').lstrip('#')
LEVEL = int(sys.argv[2]) if len(sys.argv) > 2 else 3
R, G, B = (int(COLOR[i:i + 2], 16) for i in (0, 2, 4))
NLEDS = 137                     # K57 lighting buffer size per color plane (ckb-next, OpenRGB agree)
FRAME = bytes([R] * NLEDS + [G] * NLEDS + [B] * NLEDS)
POLL, REFRESH = 5, 30           # seconds

SET, GET, CLOSE, WRITE, WRITE_MORE, OPEN = 0x01, 0x02, 0x05, 0x06, 0x07, 0x0D
P_MODE, P_LEVEL = 0x03, 0x44
# Target byte: 0x09 = the wireless keyboard behind the receiver, 0x08 = the keyboard itself
# when it is plugged in by USB cable (wired, it shows as 1b1c:1b6e).

def log(*a):
    print(time.strftime('%F %T'), *a, flush=True)

def receiver():
    """(hidraw path, target): the keyboard's own USB cable link first, else the receiver."""
    found = {}
    for h in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        try:
            ue = open(h + '/device/uevent').read()
        except OSError:
            continue
        if '/input1\n' in ue:
            for pid, tgt in (('00001B6E', 0x08), ('00001BA6', 0x09)):
                if '00001B1C:' + pid in ue:
                    found.setdefault(tgt, '/dev/' + os.path.basename(h))
    for tgt in (0x08, 0x09):
        if tgt in found:
            return found[tgt], tgt
    return None, None

class Kb:
    def __init__(self, path, target):
        self.path, self.target = path, target
        self.fd = os.open(path, os.O_RDWR)
        self.ino = os.fstat(self.fd).st_ino

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    def xfer(self, cmd, *args):
        """Send one 64-byte report; return (status byte, reply) or (None, None) on no answer."""
        while select.select([self.fd], [], [], 0)[0]:
            os.read(self.fd, 64)
        os.write(self.fd, bytes([0x00, self.target, cmd] + list(args)).ljust(65, b'\0'))
        end = time.time() + 1.0
        while time.time() < end:
            if not select.select([self.fd], [], [], end - time.time())[0]:
                break
            d = os.read(self.fd, 64)
            if len(d) > 4 and d[1] == cmd:
                return d[2], d
        return None, None

    def get(self, prop):
        st, d = self.xfer(GET, prop, 0x00)
        return d[3] | d[4] << 8 if st == 0 else None

    def set(self, prop, val):
        return self.xfer(SET, prop, 0x00, val & 0xFF, val >> 8)[0] == 0

    def frame(self):
        """Write the color frame to lighting handle 0 (resource 0x01). True if every packet acked."""
        ok = self.xfer(OPEN, 0x00, 0x01)[0] == 0
        if ok:
            n = len(FRAME)
            ok = self.xfer(WRITE, 0x00, n & 0xFF, n >> 8, 0, 0, *FRAME[:57])[0] == 0
            rest = FRAME[57:]
            while ok and rest:
                ok = self.xfer(WRITE_MORE, 0x00, *rest[:61])[0] == 0
                rest = rest[61:]
        self.xfer(CLOSE, 0x01, 0x00)
        return ok

kb = None

def on_term(*_):
    log('stopping; keyboard back to hardware mode')
    if kb:
        try:
            kb.set(P_MODE, 1)
        except OSError:
            pass
    sys.exit(0)

signal.signal(signal.SIGTERM, on_term)
signal.signal(signal.SIGINT, on_term)
log(f'keepalive start (direct V2), pid {os.getpid()}, color {COLOR}, level {LEVEL}')
state = None                    # last seen: 'ok', 'asleep', 'no receiver'
last_frame = 0
while True:
    try:
        path, target = receiver()
        if kb and (path != kb.path or not os.path.exists(path) or os.stat(path).st_ino != kb.ino):
            kb.close(); kb = None
        if path is None:
            if state != 'no receiver':
                log('keyboard and receiver not found (unplugged?)')
            state = 'no receiver'
        else:
            if kb is None:
                kb = Kb(path, target)
                log('using ' + ('USB cable' if target == 0x08 else 'wireless receiver') + ' (' + path + ')')
            mode = kb.get(P_MODE)
            if mode is None:
                if state != 'asleep':
                    log('keyboard not answering (asleep/off)')
                state = 'asleep'
            else:
                fixed = []
                if mode != 2:
                    fixed.append(f'mode {mode}->2 ' + ('ok' if kb.set(P_MODE, 2) else 'FAILED'))
                level = kb.get(P_LEVEL)
                if level != LEVEL:
                    fixed.append(f'brightness {level}->{LEVEL} ' + ('ok' if kb.set(P_LEVEL, LEVEL) else 'FAILED'))
                if fixed or state != 'ok' or time.time() - last_frame >= REFRESH:
                    good = kb.frame()
                    last_frame = time.time() if good else 0
                    if fixed or state != 'ok' or not good:
                        log(('keyboard awake; ' if state != 'ok' else '') + '; '.join(fixed)
                            + ('; ' if fixed else '') + 'color frame ' + ('ok' if good else 'FAILED'))
                state = 'ok'
    except OSError as e:
        log('hid error:', e)
        if kb:
            kb.close(); kb = None
        state = None
    time.sleep(POLL)
