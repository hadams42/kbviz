"""How does the mic-minus-monitor arrival gap move with the buffer size (quantum) on the speaker side and on the mic side?"""
import os, subprocess, sys
S = sys.argv[1]; sys.path.insert(0, S); import avprobe
def cap(extra, lat):
    cmd = ['stdbuf', '-o0', 'pw-record', '--raw', '--rate', '48000', '--channels', '1', '--format', 'f32', '--latency', lat] + extra + ['-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0); os.set_blocking(p.stdout.fileno(), False); return p
def chunk(marks):
    d = sorted(b[1] - a[1] for a, b in zip(marks, marks[1:])); return d[len(d) // 2]
for mon_lat, mic_lat in (('256', '512'), ('512', '512'), ('1024', '512'), ('512', '256'), ('512', '1024')):
    lats = iter([mon_lat, mic_lat]); avprobe.cap = lambda extra: cap(extra, next(lats))
    out, t_play = avprobe.run([], S + '/captures/clicks.wav')
    mon, _ = avprobe.onsets(out['mon'][0], out['mon'][1]); mic, _ = avprobe.onsets(out['mic'][0], out['mic'][1], 0.4, True)
    d = sorted((b - a) * 1000 for a in mon for b in mic if -0.05 < b - a < 0.2)
    print(f'speaker-side buffer {mon_lat:>4} (chunks of {chunk(out["mon"][3])}), mic-side buffer {mic_lat:>4} (chunks of {chunk(out["mic"][3])}): '
          f'mic minus monitor median {d[len(d)//2]:.1f} ms ({d[0]:.1f}..{d[-1]:.1f}, n={len(d)})', flush=True)
