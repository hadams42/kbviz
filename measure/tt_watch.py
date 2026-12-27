"""Wait for the test track to be played through the delayed output, record it (the audio before and after the delay, the
webcam microphone, the backlight through the camera), then analyse. Does not touch the keyboard or the audio set-up."""
import array, math, os, pickle, re, signal, subprocess, sys, time, wave
S = sys.argv[1]; prefix = sys.argv[2]; WAIT = float(sys.argv[3]); TRACK = sys.argv[4]; sys.path.insert(0, S)
from lab import *
MIC = 'alsa_input.usb-046d_081b_00073850-02.mono-fallback'
SPK = 'alsa_output.pci-0000_00_1f.3-platform-sof_sdw.HiFi__Speaker__sink'
MON = ['-P', '{ stream.capture.sink = true }']; W = 20; FR = W * H
def say(*a): print(*a, flush=True)
def cap(args, rate, fmt):
    cmd = ['stdbuf', '-o0', 'pw-record', '--raw', '--rate', str(rate), '--channels', '1', '--format', fmt, '--latency', '20ms'] + args + ['-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0); os.set_blocking(p.stdout.fileno(), False); return p
def env10(x, rate):                       # 10 ms loudness envelope
    n = rate // 100; return [math.sqrt(sum(v * v for v in x[i:i + n]) / n) for i in range(0, len(x) - n, n)]
w = wave.open(TRACK); raw = array.array('h'); raw.frombytes(w.readframes(w.getnframes())); left = raw[0::2]
ref = env10([sum(left[i:i + 3]) / 3 for i in range(2 * 48000, 16 * 48000, 3)], 16000)        # the track from its first kick, 14 s
ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'info', '-y', '-f', 'v4l2', '-input_format', 'mjpeg', '-video_size', '1280x720',
                       '-framerate', '30', '-i', '/dev/video4', '-fps_mode', 'passthrough', '-copyts', '-flush_packets', '1',
                       '-vf', f'showinfo,crop=400:720:880:0,format=gray,scale={W}:720:flags=area', '-f', 'rawvideo', '-pix_fmt', 'gray', prefix + '.wide'],
                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(prefix + '.fflog', 'w'))
cam = Cam(); tw = time.monotonic()
while not (os.path.exists(prefix + '.wide') and os.path.getsize(prefix + '.wide') >= 4 * FR):
    if time.monotonic() - tw > 10: ff.terminate(); sys.exit('camera stream did not start')
    time.sleep(0.01)
cam.set(AE, 1); time.sleep(0.4); cam.set(GAIN, 255); cam.set(EXP, 20); time.sleep(0.4)
say('camera exposure reads', cam.get(EXP), '(expect 25)')
streams = {'pre': (cap(MON + ['--target', 'kbviz_delayed'], 16000, 's16'), 2), 'spk': (cap(MON + ['--target', SPK], 16000, 's16'), 2),
           'mic': (cap(['--target', MIC], 48000, 'f32'), 4)}
data = {k: bytearray() for k in streams}; marks = {k: [] for k in streams}; off = {k: 0 for k in streams}; got = {k: 0 for k in streams}
stop = []; signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
t_start = time.monotonic(); quiet = 0.0; spk_loud = 0.0; trig = None; warned = False; pwtop = None; result = None
say(f'listening for the test track for up to {WAIT:.0f} s')
while True:
    now = time.monotonic()
    for k, (p, wd) in streams.items():
        try: c = p.stdout.read(1 << 20)
        except BlockingIOError: c = None
        if not c: continue
        data[k].extend(c); got[k] += len(c); marks[k].append((time.monotonic(), got[k] // wd))
        if k in ('pre', 'spk') and len(c) >= 2:
            x = array.array('h'); x.frombytes(c[:len(c) // 2 * 2]); pk = max(max(x), -min(x)); dur = len(x) / 16000
            if k == 'spk': spk_loud = spk_loud + dur if pk >= 300 else 0.0
            elif trig is None:
                if pk < 30: quiet += dur
                elif pk >= 300 and quiet >= 1.5: trig = (now, got[k] // 2 - len(x)); say(f'sound started after silence at +{now - t_start:.0f} s; recording')
                else: quiet = 0.0
    if trig is None:
        if spk_loud > 1.0 and quiet > 1.5 and not warned:
            warned = True; say('sound is reaching the speakers without passing through the delayed output')
        for k, (p, wd) in streams.items():                 # while waiting, keep only the last few seconds
            rate = 48000 if k == 'mic' else 16000
            if len(data[k]) > 12 * rate * wd:
                drop = len(data[k]) - 4 * rate * wd; drop -= drop % wd; del data[k][:drop]; off[k] += drop // wd; del marks[k][:-600]
        if now - t_start > WAIT: say('no test track heard before the time limit'); break
        if stop: say('stopped'); break
    else:
        if pwtop is None and now - trig[0] > 3: pwtop = subprocess.Popen(['pw-top', '-b', '-n', '3'], stdout=open(prefix + '.pwtop', 'w'), stderr=subprocess.DEVNULL)
        if now - trig[0] > 18.5:
            i0 = trig[1] - off['pre']; x = array.array('h'); x.frombytes(bytes(data['pre'][i0 * 2:(i0 + 14 * 16000) * 2])); e = env10(x, 16000); best = 0.0
            for lag in range(-6, 7):
                a = e[max(0, lag):]; b = ref[max(0, -lag):]; n = min(len(a), len(b))
                num = sum(a[i] * b[i] for i in range(n)); den = math.sqrt(sum(v * v for v in a[:n]) * sum(v * v for v in b[:n])) + 1e-9
                best = max(best, num / den)
            if best >= 0.7: result = best; say(f'that was the test track (match {best:.2f})'); break
            say(f'that was not the test track (match {best:.2f}); still listening'); trig = None; quiet = 0.0
    time.sleep(0.0005)
for p, wd in streams.values(): p.terminate()
ff.send_signal(signal.SIGINT)
try: ff.wait(timeout=8)
except subprocess.TimeoutExpired: ff.terminate()
for cid, v in ((GAIN, 1), (AE, 3), (DYN, 1), (AWB, 1)):
    try: cam.set(cid, v)
    except OSError as e: say('camera control', hex(cid), 'not set:', e)
say('camera back on auto: AE', cam.get(AE))
if result is None: os.remove(prefix + '.wide'); sys.exit(2)
# keep the camera frames around the track only
pts = [float(v) for v in re.findall(r'pts_time:([0-9.]+)', open(prefix + '.fflog').read())]
n = min(len(pts), os.path.getsize(prefix + '.wide') // FR); ta = trig[0] - 2.6; tb = trig[0] + 18.6
keep = [k for k in range(1, n) if ta < pts[k] < tb]
with open(prefix + '.wide', 'rb') as f, open(prefix + '.sel', 'wb') as g:
    for k in [keep[0] - 1] + keep: f.seek(k * FR); g.write(f.read(FR))
open(prefix + '.pts', 'w').write('\n'.join(f'{pts[k]:.6f}' for k in [keep[0] - 1] + keep) + '\n'); os.remove(prefix + '.wide')
open(prefix + '.ev', 'w').write(f'{trig[0] - 2.0:.6f} demo\n{trig[0] + 18.5:.6f} end\n'); open(prefix + '.log', 'w').close()
pickle.dump({'data': {k: bytes(v) for k, v in data.items()}, 'off': off, 'marks': marks, 'trig': trig, 'match': result}, open(prefix + '.pkl', 'wb'))
say(f'saved {len(keep)} camera frames and {len(data["pre"]) / 32000:.0f} s of audio')
