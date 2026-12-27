"""kbviz running in look-ahead mode on the synthetic drum track: where does each flash land relative to its sound?"""
import os, re, sys, time
S = sys.argv[1]; bitsfile = sys.argv[2]; errfile = sys.argv[3]; out_lat = 0.020
sys.path.insert(0, S); import avprobe
cwd = os.getcwd(); os.chdir(S); import synth; os.chdir(cwd)
vol = ['--volume', sys.argv[4]] if len(sys.argv) > 4 else []       # optional playback volume, 1.0 = full
out, t_play = avprobe.run(['--target', 'kbviz_delayed'], S + '/../test/kbviz-test-track.wav', play_args=vol)
x, tfun = out['mon'][0], out['mon'][1]
peak = max(abs(v) for v in x); i0 = next(i for i, v in enumerate(x) if abs(v) > 0.03 * peak)
ev = sorted(synth.expected); a0 = tfun(i0) - ev[0][0]            # arrival time of file time 0 at the visualizer's capture point
for _ in range(300):
    if os.path.exists(bitsfile): break
    time.sleep(0.1)
hdr, bits = open(bitsfile).read().split('\n')[:2]; t0, tick = map(float, hdr.split())
err = open(errfile).read(); delay = float(re.findall(r'music delay ([0-9.]+) ms', err)[-1]) / 1000
rushed = sum(int(v) for v in re.findall(r'rushed (\d+)', err))
strikes = [n for n in range(3, len(bits)) if bits[n] == '1' and bits[n - 3:n] == '000']      # light-on after at least 31 ms of dark
res = {}; gaps = 0; lit_before = 0
for t, kind in ev:
    sound = a0 + t + delay + out_lat
    c = [(t0 + n * tick + 0.0057 - sound, n) for n in strikes if abs(t0 + n * tick + 0.0057 - sound) < 0.06]
    d, n = min(c, key=lambda v: abs(v[0])) if c else (None, None)
    res.setdefault(kind, []).append(d)
    if n and '1' in bits[n - 12:n - 3]: lit_before += 1; gaps += 1                 # light was up shortly before: the dark gap came first
print(f'music delay measured by the engine {delay * 1000:.1f} ms; hits scheduled too late for a full dark gap: {rushed}')
for kind, v in res.items():
    ok = sorted(d * 1000 for d in v if d is not None)
    if ok: print(f'{kind:10s} {len(ok)} of {len(v)} have a fresh flash; light minus sound: median {ok[len(ok) // 2]:+.1f} ms, range {ok[0]:+.1f}..{ok[-1]:+.1f}')
    else: print(f'{kind:10s} 0 of {len(v)} have a fresh flash')
print(f'flashes that struck while the light was still up, with the 31 ms dark gap placed ahead of them: {gaps}')
