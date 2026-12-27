import sys, time
sys.path.insert(0, sys.argv[1]); prefix = sys.argv[2]
from lab import *; from kbdrive import KB
cam = Cam(); kb = KB(); ev = []
def mark(s): ev.append((time.monotonic(), s))
wait_stream(prefix)
steps = [('LED on, exp=20 gain=255', lambda: (kb.set(1), cam.set(EXP, 20), cam.set(GAIN, 255))),
         ('LED off', lambda: kb.set(0)),
         ('LED on', lambda: kb.set(1)),
         ('exp=10', lambda: cam.set(EXP, 10)),
         ('exp=40', lambda: cam.set(EXP, 40)),
         ('re-send manual mode', lambda: cam.set(AE, 1)),
         ('exp=20 again', lambda: cam.set(EXP, 20)),
         ('gain=128', lambda: cam.set(GAIN, 128)),
         ('gain=255', lambda: cam.set(GAIN, 255)),
         ('LED off', lambda: kb.set(0)),
         ('LED on', lambda: kb.set(1))]
for name, fn in steps:
    mark(name); fn(); time.sleep(0.6)
kb.restore()
with open(prefix + '.ev', 'w') as f:
    for t, s in ev: f.write(f'{t:.6f} {s}\n')
print('exposure reads', cam.get(EXP), 'gain reads', cam.get(GAIN))
