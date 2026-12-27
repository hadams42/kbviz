import subprocess, sys, time
sys.path.insert(0, sys.argv[1]); prefix = sys.argv[2]
from lab import *; from kbdrive import KB
cam = Cam(); kb = KB(); ev = []
def seg(name): ev.append((time.monotonic(), name))
wait_stream(prefix); cam.set(GAIN, 255); cam.set(EXP, 20); time.sleep(0.3)
seg('ref on'); kb.set(1); time.sleep(0.4)
seg('ref off'); kb.set(0); time.sleep(0.4)
seg('demo'); subprocess.run([sys.executable, '-I', sys.argv[1] + '/../kbviz.py', '--log', prefix + '.bits'], check=True)
seg('end'); kb.restore(); kb.save(prefix + '.log')
with open(prefix + '.ev', 'w') as f:
    for t, s in ev: f.write(f'{t:.6f} {s}\n')
