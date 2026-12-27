import sys, time
sys.path.insert(0, sys.argv[1]); prefix = sys.argv[2]
from lab import *; from kbdrive import KB, play, square
cam = Cam(); kb = KB(); ev = []
wait_stream(prefix)
cam.set(GAIN, 255)
grid = []
for e in (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40):
    cam.set(EXP, e); time.sleep(0.12); grid.append((e, cam.get(EXP)))
print('exposure set->readback:', ' '.join(f'{a}->{b}' for a, b in grid))
cam.set(EXP, 20); time.sleep(0.3)
segs = [('on', None), ('off', None), ('50Hz 50%', (50, .5)), ('100Hz 50%', (100, .5)), ('100Hz 20%', (100, .2)), ('200Hz 50%', (200, .5)), ('400Hz 50%', (400, .5)), ('on', None)]
for name, sq in segs:
    ev.append((time.monotonic(), name))
    if sq: play(kb, square(sq[0], sq[1], 0.8)); 
    else: kb.set(1 if name == 'on' else 0); time.sleep(0.5)
kb.restore(); kb.save(prefix + '.log')
with open(prefix + '.ev', 'w') as f:
    for t, s in ev: f.write(f'{t:.6f} {s}\n')
