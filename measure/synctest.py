"""With kbviz running in look-ahead mode: play a test file, time the sound at the microphone and the flashes from kbviz's log."""
import sys, time, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import avprobe
wav, bitsfile, sink = sys.argv[1], sys.argv[2], sys.argv[3]
out, t_play = avprobe.run(['--target', sink] if sink != '-' else [], wav)
mic, pk = avprobe.onsets(out['mic'][0], out['mic'][1], 0.4, True)
mon, _ = avprobe.onsets(out['mon'][0], out['mon'][1])
for _ in range(200):
    if os.path.exists(bitsfile): break
    time.sleep(0.1)
hdr, bits = open(bitsfile).read().split('\n')[:2]; t0, tick = map(float, hdr.split())
rises = [t0 + n * tick + 0.0057 for n in range(1, len(bits)) if bits[n] == '1' and bits[n - 1] == '0']
sound = [m - 0.0093 for m in mic]            # microphone path: about 9.3 ms from air to arrival (29.3 total minus 20 for the speakers)
SOUND_OUT = sys.argv[4] if len(sys.argv) > 4 else None
if SOUND_OUT: open(SOUND_OUT, 'w').write('\n'.join(f'{x:.6f}' for x in sound) + '\n')
d = []
for s in sound:
    c = [r - s for r in rises if -0.12 < r - s < 0.12]
    if c: d.append(min(c, key=abs) * 1000)
d2 = sorted((b - a) * 1000 for a in mon for b in mic if -0.05 < b - a < 0.3)
print(f'clicks: {len(mon)} in the stream, {len(mic)} heard by the mic, {len(d)} matched to a flash')
if d2: print(f'sound leaves the speakers {d2[len(d2)//2] - 9.3:.1f} ms after the visualizer sees it (median)')
ds = sorted(d)
print('flash minus sound, per click (ms; positive = light late):', ' '.join(f'{v:+.0f}' for v in d))
if ds: print(f'median {ds[len(ds)//2]:+.1f} ms, range {ds[0]:+.1f}..{ds[-1]:+.1f}')
