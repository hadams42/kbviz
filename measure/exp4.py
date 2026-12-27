import sys, time
sys.path.insert(0, sys.argv[1]); prefix = sys.argv[2]
from lab import *; from kbdrive import KB, play_ticks
cam = Cam(); kb = KB(); ev = []
def seg(name): ev.append((time.monotonic(), name))
T = 10.2833e-3
try:
    wait_stream(prefix); cam.set(GAIN, 255); cam.set(EXP, 20); time.sleep(0.3)
    seg('ref on'); kb.set(1); time.sleep(0.4)
    seg('ref off'); kb.set(0); time.sleep(0.4)
    seg('alt locked'); play_ticks(kb, [n & 1 for n in range(500)], T)
    seg('alt +2000ppm'); play_ticks(kb, [n & 1 for n in range(1200)], T * 1.002)
    seg('alt 10.000ms'); play_ticks(kb, [n & 1 for n in range(400)], 0.010)
    seg('end')
finally:
    kb.restore(); kb.save(prefix + '.log')
    with open(prefix + '.ev', 'w') as f:
        for t, s in ev: f.write(f'{t:.6f} {s}\n')
