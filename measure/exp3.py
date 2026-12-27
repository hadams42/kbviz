import random, sys, time
sys.path.insert(0, sys.argv[1]); prefix = sys.argv[2]
from lab import *; from kbdrive import KB, play, square
cam = Cam(); kb = KB(); ev = []; random.seed(1)
def seg(name): ev.append((time.monotonic(), name))
try:
    wait_stream(prefix); cam.set(GAIN, 255); kb.set(1)
    for e in (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20):
        cam.set(EXP, e); seg(f'tone {e}'); time.sleep(0.25)
    cam.set(EXP, 20); time.sleep(0.2)
    seg('ref on'); kb.set(1); time.sleep(0.4)
    seg('ref off'); kb.set(0); time.sleep(0.4)
    seg('random'); t = 0; edges = []; st = 1
    for i in range(100):
        edges.append((t, st)); st ^= 1; t += random.uniform(0.025, 0.060)
    play(kb, edges); kb.set(0); time.sleep(0.1)
    widths = (1, 2, 3, 4, 5, 6, 8, 10, 12, 16)
    for w in widths:
        seg(f'pulse {w}'); t = 0; edges = []
        for i in range(16):
            edges += [(t, 1), (t + w / 1000, 0)]; t += random.uniform(0.06, 0.09)
        play(kb, edges); time.sleep(0.08)
    kb.set(1); time.sleep(0.1)
    for w in widths:
        seg(f'gap {w}'); t = 0; edges = []
        for i in range(16):
            edges += [(t, 0), (t + w / 1000, 1)]; t += random.uniform(0.06, 0.09)
        play(kb, edges); time.sleep(0.08)
    for hz in (40, 50, 60, 70, 80, 90, 100, 125):
        seg(f'square {hz}'); play(kb, square(hz, .5, 0.7)); time.sleep(0.05)
    seg('end')
finally:
    kb.restore(); kb.save(prefix + '.log')
    with open(prefix + '.ev', 'w') as f:
        for t, s in ev: f.write(f'{t:.6f} {s}\n')
print(f'session {ev[-1][0]-ev[0][0]:.1f}s, {len(kb.log)} LED writes')
