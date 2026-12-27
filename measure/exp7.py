"""Camera side of the sync check: set exposure, take on/off references, then run kbviz in look-ahead mode."""
import subprocess, sys, time
sys.path.insert(0, sys.argv[1]); prefix = sys.argv[2]; secs = sys.argv[3]
from lab import *; from kbdrive import KB
cam = Cam(); kb = KB(); ev = []
def seg(name): ev.append((time.monotonic(), name))
wait_stream(prefix); cam.set(AE, 1); time.sleep(0.4); cam.set(GAIN, 255); cam.set(EXP, 20); time.sleep(0.4)
print('camera exposure reads', cam.get(EXP), '(expect 25)')
seg('ref on'); kb.set(1); time.sleep(0.4)
seg('ref off'); kb.set(0); time.sleep(0.4)
seg('demo')
with open(prefix + '.err', 'w') as err:
    subprocess.run([sys.executable, '-I', sys.argv[1] + '/../kbviz.py', 'live', '--lookahead-ms', '80', '--dark-when-silent',
                    '--seconds', secs, '-v', '--log', prefix + '.bits'], stderr=err)
seg('end'); kb.restore(); kb.save(prefix + '.log')
with open(prefix + '.ev', 'w') as f:
    for t, s in ev: f.write(f'{t:.6f} {s}\n')
