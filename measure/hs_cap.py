"""Record, for a few seconds and without touching the keyboard: the music before and after the delay, the webcam
microphone, and (through the already running camera capture) the backlight."""
import os, pickle, subprocess, sys, time
S = sys.argv[1]; prefix = sys.argv[2]; secs = float(sys.argv[3]); sys.path.insert(0, S)
from lab import *
MIC = 'alsa_input.usb-046d_081b_00073850-02.mono-fallback'
SPK = 'alsa_output.pci-0000_00_1f.3-platform-sof_sdw.HiFi__Speaker__sink'
MON = ['-P', '{ stream.capture.sink = true }']
def cap(args, rate, fmt):
    cmd = ['stdbuf', '-o0', 'pw-record', '--raw', '--rate', str(rate), '--channels', '1', '--format', fmt, '--latency', '20ms'] + args + ['-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0); os.set_blocking(p.stdout.fileno(), False); return p
cam = Cam(); tw = time.monotonic()
while not (os.path.exists(prefix + '.wide') and os.path.getsize(prefix + '.wide') >= 4 * 64 * 720):
    if time.monotonic() - tw > 8: sys.exit('camera stream did not start')
    time.sleep(0.01)
cam.set(AE, 1); time.sleep(0.4); cam.set(GAIN, 255); cam.set(EXP, 20); time.sleep(0.4)
print('camera exposure reads', cam.get(EXP), '(expect 25)')
streams = {'pre': (cap(MON + ['--target', 'kbviz_delayed'], 16000, 's16'), 2), 'spk': (cap(MON + ['--target', SPK], 16000, 's16'), 2),
           'mic': (cap(['--target', MIC], 48000, 'f32'), 4)}
data = {k: bytearray() for k in streams}; marks = {k: [] for k in streams}
t0 = time.monotonic()
while time.monotonic() - t0 < secs:
    for k, (p, w) in streams.items():
        try: c = p.stdout.read(1 << 20)
        except BlockingIOError: c = None
        if c: data[k].extend(c); marks[k].append((time.monotonic(), len(data[k]) // w))
    time.sleep(0.0005)
t1 = time.monotonic()
for p, w in streams.values(): p.terminate()
for cid, v in ((GAIN, 1), (AE, 3), (DYN, 1), (AWB, 1)):
    try: cam.set(cid, v)
    except OSError as e: print('camera control', hex(cid), 'not set:', e)
pickle.dump({'data': {k: bytes(v) for k, v in data.items()}, 'marks': marks, 't0': t0, 't1': t1}, open(prefix + '.pkl', 'wb'))
open(prefix + '.ev', 'w').write(f'{t0 + 0.6:.6f} demo\n{t1:.6f} end\n'); open(prefix + '.log', 'w').close()
print('recorded', round(t1 - t0, 1), 's; camera back on auto: AE', cam.get(AE))
