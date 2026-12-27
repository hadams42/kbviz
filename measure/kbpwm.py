import glob, os, statistics, sys, time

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

node, devpath = find()
base = led(devpath, 'numlock') | led(devpath, 'capslock') << 1
orig = base | led(devpath, 'scrolllock') << 2
ON, OFF = bytes([0, base | 4]), bytes([0, base])
fd = os.open(node, os.O_WRONLY)
put = lambda b: os.write(fd, b)

def wait_until(t):
    while True:
        d = t - time.perf_counter()
        if d <= 0: return
        if d > 0.0004: time.sleep(d - 0.0003)

mode = sys.argv[1]
if mode == 'bench':
    cur = bytes([0, orig]); ts = []
    for _ in range(300):
        a = time.perf_counter(); put(cur); ts.append((time.perf_counter() - a) * 1000)
    ts.sort()
    print(f'{node}: lock LEDs now = {orig:03b} (scroll,caps,num)')
    print(f'write latency ms: min={ts[0]:.2f} median={statistics.median(ts):.2f} p95={ts[284]:.2f} max={ts[-1]:.2f}')
else:
    hz, secs, sweep, lat = float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5]) / 1000
    try: os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(5))
    except Exception as e: print('no realtime priority:', e)
    P = 1 / hz; t0 = time.perf_counter(); n = 0; state = None; late = 0; edges = 0
    try:
        while True:
            tp = t0 + n * P; now = time.perf_counter()
            if now - t0 >= secs: break
            if now > tp + P: n = int((now - t0) / P) + 1; late += 1; continue
            x = ((tp - t0) / sweep) % 2.0
            x = x if x <= 1 else 2 - x          # triangle 0..1..0
            on = (x ** 2.2) * P                 # gamma so the fade looks even
            if on < lat:
                if state != 0: put(OFF); state = 0; edges += 1
            elif P - on < lat:
                if state != 1: put(ON); state = 1; edges += 1
            else:
                wait_until(tp); put(ON); wait_until(tp + on); put(OFF); state = 0; edges += 2
            wait_until(tp + P); n += 1
    finally:
        put(bytes([0, orig]))
    el = time.perf_counter() - t0
    print(f'{hz:.0f} Hz PWM for {el:.1f}s: {edges} LED writes ({edges/el:.0f}/s), {late} periods overran; LEDs restored to {orig:03b}')
