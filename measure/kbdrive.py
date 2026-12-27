"""Drive the keyboard backlight (Scroll Lock LED bit) through hidraw with timed edges, logging every write."""
import glob, os, sys, time

def find():
    for h in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        if 'HID_ID=0003:0000C0F4:000007F5' not in open(h + '/device/uevent').read():
            continue
        if open(h + '/device/report_descriptor', 'rb').read(4) == bytes([5, 1, 9, 6]):
            return '/dev/' + os.path.basename(h), os.path.realpath(h + '/device')
    sys.exit('keyboard not found')

def led(devpath, name):
    g = glob.glob(f'{devpath}/input/input*/input*::{name}/brightness')
    return int(open(g[0]).read()) if g else 0

class KB:
    def __init__(self):
        node, dp = find()
        base = led(dp, 'numlock') | led(dp, 'capslock') << 1
        self.orig = bytes([0, base | led(dp, 'scrolllock') << 2])
        self.rep = (bytes([0, base]), bytes([0, base | 4]))
        self.fd = os.open(node, os.O_WRONLY)
        self.log = []
        try: os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(5))
        except Exception as e: print('no realtime priority:', e, file=sys.stderr)
    def set(self, state, sched=0.0):
        a = time.monotonic(); os.write(self.fd, self.rep[state]); b = time.monotonic()
        self.log.append((sched, a, b, state))
    def restore(self):
        os.write(self.fd, self.orig)
    def save(self, path):
        with open(path, 'w') as f:
            for s, a, b, st in self.log: f.write(f'{s:.6f} {a:.6f} {b:.6f} {st}\n')

def wait_until(t):
    while True:
        d = t - time.monotonic()
        if d <= 0: return
        if d > 0.0004: time.sleep(d - 0.0003)

def play(kb, edges, t0=None):
    """edges: iterable of (seconds_from_start, state). Skips redundant states."""
    t0 = t0 or time.monotonic() + 0.01
    cur = None
    for t, st in edges:
        if st == cur: continue
        wait_until(t0 + t); kb.set(st, t0 + t); cur = st
    return t0

def square(freq, duty, secs, start=0.0):
    p = 1.0 / freq; n = int(secs * freq)
    for i in range(n):
        yield start + i * p, 1
        yield start + i * p + duty * p, 0

if __name__ == '__main__':
    kb = KB()
    try:
        mode = sys.argv[1]
        if mode == 'square':            # square <hz> <duty> <secs> <logfile>
            hz, duty, secs = map(float, sys.argv[2:5])
            kb.set(0); time.sleep(0.3)
            play(kb, square(hz, duty, secs))
            time.sleep(0.05)
    finally:
        kb.restore()
        kb.save(sys.argv[-1])

def play_ticks(kb, bits, T, t0=None):
    """one state per keyboard tick: bits[n] is written at t0 + n*T (only when it changes)"""
    t0 = t0 or time.monotonic() + 0.01
    cur = None
    for n, b in enumerate(bits):
        if b != cur:
            wait_until(t0 + n * T); kb.set(b, t0 + n * T); cur = b
    wait_until(t0 + len(bits) * T)
    return t0
