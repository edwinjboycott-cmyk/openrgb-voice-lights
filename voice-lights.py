#!/usr/bin/env python3
"""Voice lights: a Corsair K57 RGB Wireless keyboard reacts to your voice and to your voice assistant's state.
Replaces keyboard-keepalive.py while it runs (both talk to the keyboard; never run the two at once).
Talks to the keyboard directly (Corsair protocol V2 over hidraw), no OpenRGB needed at runtime.

What you see (whole keyboard one color, ~25 updates a second):
  idle, quiet          solid IDLE color (default blue)
  idle, you talk       blue slides to purple and pink, brighter the louder you are
  recording            green, sliding to yellow/white as you talk louder
  sent                 white flash, then
  processing           orange breathing (speech-to-text / thinking)
  speaking             soft teal breathing (the assistant is talking)
  mic muted            dim red (a hardware mute button that sends pure digital silence)
  dark                 keys off while the dark file exists (night mode)

Inputs (all read-only):
  - loudness of the default mic (parec, 16 kHz mono; only the level is kept, no audio is saved)
  - a state file your assistant / push-to-talk script writes one word into:
        idle | recording | processing | speaking | sent
    e.g.  echo recording > "$XDG_RUNTIME_DIR/voice-lights.state"
    "sent" = white flash, then processing for 2.5 s. A state older than STATE_MAX_AGE seconds counts as idle,
    so a crashed writer can't leave the keyboard stuck.
Settings (env vars):
  VOICE_LIGHTS_STATE_FILE    default $XDG_RUNTIME_DIR/voice-lights.state
  VOICE_LIGHTS_DARK_FILE     default $XDG_RUNTIME_DIR/voice-lights.dark (exists = keys off)
  VOICE_LIGHTS_IDLE          idle color hex, default 0000FF
  VOICE_LIGHTS_LEVEL         keyboard brightness level 1-3, default 3
  VOICE_LIGHTS_STATE_MAX_AGE seconds, default 600
Run with python3 -I. Logs state changes to stdout (journalctl --user -u voice-lights).
Stop: SIGTERM -> keyboard back to hardware mode (its own on-board lighting)."""
import os, sys, glob, time, select, signal, subprocess, threading, math, struct

RUN = os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())
STATE_FILE = os.environ.get('VOICE_LIGHTS_STATE_FILE', RUN + '/voice-lights.state')
DARK_FILE = os.environ.get('VOICE_LIGHTS_DARK_FILE', RUN + '/voice-lights.dark')
STATE_MAX_AGE = float(os.environ.get('VOICE_LIGHTS_STATE_MAX_AGE', '600'))
_idle = os.environ.get('VOICE_LIGHTS_IDLE', '0000FF').lstrip('#')
IDLE = tuple(int(_idle[i:i + 2], 16) for i in (0, 2, 4))
LEVEL = int(os.environ.get('VOICE_LIGHTS_LEVEL', '3'))
NLEDS = 137
FPS = 25
SET, GET, CLOSE, WRITE, WRITE_MORE, OPEN = 0x01, 0x02, 0x05, 0x06, 0x07, 0x0D
P_MODE, P_LEVEL = 0x03, 0x44


def log(*a):
    print(time.strftime('%F %T'), *a, flush=True)


# ---------- keyboard (same protocol as keyboard-keepalive.py) ----------
def receiver():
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

    def xfer(self, cmd, *args, timeout=0.5):
        while select.select([self.fd], [], [], 0)[0]:
            os.read(self.fd, 64)
        os.write(self.fd, bytes([0x00, self.target, cmd] + list(args)).ljust(65, b'\0'))
        end = time.time() + timeout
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

    def color(self, r, g, b):
        frame = bytes([r] * NLEDS + [g] * NLEDS + [b] * NLEDS)
        ok = self.xfer(OPEN, 0x00, 0x01)[0] == 0
        if ok:
            n = len(frame)
            ok = self.xfer(WRITE, 0x00, n & 0xFF, n >> 8, 0, 0, *frame[:57])[0] == 0
            rest = frame[57:]
            while ok and rest:
                ok = self.xfer(WRITE_MORE, 0x00, *rest[:61])[0] == 0
                rest = rest[61:]
        self.xfer(CLOSE, 0x01, 0x00)
        return ok


# ---------- inputs ----------
class Mic(threading.Thread):
    """Loudness of the default mic, 0..1 (smoothed), and whether it's sending pure zeros (muted)."""
    daemon = True

    def __init__(self):
        super().__init__()
        self.level, self.zero_since, self.ok = 0.0, None, False

    def run(self):
        while True:
            p = subprocess.Popen(['parec', '--device=@DEFAULT_SOURCE@', '--format=s16le', '--rate=16000',
                                  '--channels=1', '--latency-msec=20', '--client-name=voice-lights'],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            log('mic reader started')
            n = 640  # 20 ms
            while True:
                buf = p.stdout.read(n * 2)
                if not buf or len(buf) < n * 2:
                    break
                s = struct.unpack('<%dh' % n, buf)
                peak = max(abs(x) for x in s)
                rms = math.sqrt(sum(x * x for x in s) / n) / 32768
                now = time.time()
                if peak == 0:
                    self.zero_since = self.zero_since or now
                else:
                    self.zero_since = None
                db = 20 * math.log10(rms) if rms > 0 else -100
                v = min(1.0, max(0.0, (db + 50) / 32))      # -50 dBFS -> 0, -18 dBFS -> 1
                # fast attack, slower release
                self.level = v if v > self.level else self.level * 0.85 + v * 0.15
                self.ok = True
            self.ok = False
            log('mic reader ended, restarting in 2 s')
            p.kill()
            time.sleep(2)

    def muted(self):
        return self.zero_since is not None and time.time() - self.zero_since > 1.0


class Voice(threading.Thread):
    """Polls the state file 5x a second."""
    daemon = True

    def __init__(self):
        super().__init__()
        self.recording = self.busy = self.speaking = False
        self.sent_at = 0

    def run(self):
        last_mtime = None
        while True:
            try:
                st = os.stat(STATE_FILE)
                word = open(STATE_FILE).read().strip().lower() if time.time() - st.st_mtime < STATE_MAX_AGE else 'idle'
                if word == 'sent' and st.st_mtime != last_mtime:
                    self.sent_at = st.st_mtime
                last_mtime = st.st_mtime
            except OSError:
                word = 'idle'
            self.recording = word == 'recording'
            self.busy = word in ('processing', 'sent')
            self.speaking = word == 'speaking'
            time.sleep(0.2)


def send_age(voice):
    return time.time() - voice.sent_at


# ---------- colors ----------
def mix(a, b, t):
    t = min(1.0, max(0.0, t))
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def scale(c, k):
    return tuple(int(min(255, max(0, x * k))) for x in c)


def pick(mic, voice, now):
    if os.path.exists(DARK_FILE):
        return (0, 0, 0), 'dark'
    L = mic.level
    sa = send_age(voice)
    if sa < 0.6:                                             # just sent: white flash
        return (255, 255, 255), 'sent'
    if voice.recording:                                     # push-to-talk / hands-free recording
        c = mix((0, 255, 40), (255, 230, 0), L * 1.6) if L < 0.6 else mix((255, 230, 0), (255, 255, 255), (L - 0.6) * 2.5)
        return scale(c, 0.35 + 0.65 * min(1, L * 2 + 0.2)), 'recording'
    if voice.busy or sa < 2.5:                               # turning your words into text / thinking
        return scale((255, 110, 0), 0.55 + 0.45 * math.sin(now * 8) ** 2), 'processing'
    if mic.ok and mic.muted():
        return (90, 0, 0), 'muted'
    if voice.speaking:                                      # the assistant is talking
        return scale((0, 200, 160), 0.45 + 0.55 * math.sin(now * 3) ** 2), 'speaking'
    pick.talk = L > (0.06 if getattr(pick, 'talk', False) else 0.12)   # hysteresis, no flicker
    if pick.talk:                                           # you're talking, not recording
        c = mix(IDLE, (170, 0, 255), L * 2) if L < 0.5 else mix((170, 0, 255), (255, 0, 140), (L - 0.5) * 2)
        return scale(c, 0.6 + 0.4 * L), 'voice'
    return IDLE, 'idle'


# ---------- main ----------
kb = None


def on_term(*_):
    log('stopping; keyboard back to hardware mode')
    if kb:
        try:
            kb.set(P_MODE, 1)
        except OSError:
            pass
    os._exit(0)


def main():
    global kb
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    log(f'voice-lights start, pid {os.getpid()}')
    mic, voice = Mic(), Voice()
    mic.start(); voice.start()
    last, last_sent, last_check, last_state, kb_state = None, 0, 0, None, None
    while True:
        t0 = time.time()
        try:
            path, target = receiver() if (kb is None or t0 - last_check > 5) else (kb.path, kb.target)
            if kb and (path != kb.path or not os.path.exists(path) or os.stat(path).st_ino != kb.ino):
                kb.close(); kb = None
            if path is None:
                if kb_state != 'none':
                    log('keyboard not found')
                kb_state = 'none'; time.sleep(2); continue
            if kb is None:
                kb = Kb(path, target); last = None; last_check = 0
                log('using ' + ('USB cable' if target == 0x08 else 'wireless receiver') + ' (' + path + ')')
            if t0 - last_check > 5:                           # same checks as the keepalive, every 5 s
                last_check = t0
                mode = kb.get(P_MODE)
                if mode is None:
                    if kb_state != 'asleep':
                        log('keyboard not answering (asleep/off)')
                    kb_state = 'asleep'; time.sleep(1); continue
                if mode != 2:
                    log('mode %s->2 %s' % (mode, 'ok' if kb.set(P_MODE, 2) else 'FAILED')); last = None
                if kb.get(P_LEVEL) != LEVEL:
                    log('brightness ->%d %s' % (LEVEL, 'ok' if kb.set(P_LEVEL, LEVEL) else 'FAILED')); last = None
                if kb_state != 'ok':
                    log('keyboard ok'); last = None
                kb_state = 'ok'
            c, state = pick(mic, voice, t0)
            if state != last_state:
                log('state', state); last_state = state
            c = tuple(int(x) for x in c)
            # only send when the color changed noticeably, or at least every 10 s
            if last is None or max(abs(c[i] - last[i]) for i in range(3)) > 6 or t0 - last_sent > 10:
                if kb.color(*c):
                    last, last_sent = c, t0
                else:
                    last = None
        except OSError as e:
            log('hid error:', e)
            if kb:
                kb.close(); kb = None
            time.sleep(1)
        time.sleep(max(0, 1 / FPS - (time.time() - t0)))


if __name__ == '__main__':
    main()
