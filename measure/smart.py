"""Score smart mode offline: run the detector over raw 16 kHz mono s16 audio with smart mode off and on, and count
the hits that would flash, per labelled span of the file.

    python3 smart.py AUDIO.s16 [LABELS.json] [--timeline]

LABELS.json: {"spans": {"talking": [[10, 60], [80, 100]], "music": [[190, 200]]}}, times in seconds. Without it
the whole file is one span. --timeline adds a line per 10 s.
"""
import array, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')); import kbviz
args = [a for a in sys.argv[1:] if not a.startswith('--')]; timeline = '--timeline' in sys.argv
x = array.array('h'); x.frombytes(open(args[0], 'rb').read()); B = kbviz.BLOCK; DT = B / kbviz.RATE; dur = len(x) / kbviz.RATE
spans = json.load(open(args[1]))['spans'] if len(args) > 1 else {'whole file': [[0, dur]]}
def scan(smart):
    fol = kbviz.AudioFollower(smart); hits = []; kinds = []; ignored = []; idle = []; glow = []
    for b in range(len(x) // B):
        s, boost, idx = fol.feed(x[b * B:(b + 1) * B]); t = b * DT
        if s: hits.append((t + idx / kbviz.RATE, s, fol.band))
        kinds.append(fol.kind); idle.append(fol.idle); glow.append(fol.glow)
        ignored += [(t, band, why) for band, _, why in fol.ignored]
    return hits, kinds, ignored, idle, glow
off, on = scan(False), scan(True)
def inside(t, sp): return any(a <= t < z for a, z in sp)
def share(v, sp, test):
    w = [u for a, z in sp for u in v[int(a / DT):int(z / DT)]]; return sum(map(test, w)) / max(1, len(w))
print(f'{os.path.basename(args[0])}: {dur:.0f} s')
print(f'  {"span":<16} {"seconds":>7}  {"flashes/s off":>13} {"on":>6}   kept   on: low mid high   taken for: music speech unknown   resting  glow   turned down (voice/speech/soft)')
for name, sp in spans.items():
    secs = sum(z - a for a, z in sp); a = [h for h in off[0] if inside(h[0], sp)]; b = [h for h in on[0] if inside(h[0], sp)]
    ig = [i for i in on[2] if inside(i[0], sp)]
    print(f'  {name:<16} {secs:7.0f}  {len(a) / secs:13.2f} {len(b) / secs:6.2f}  {len(b) / max(1, len(a)):5.0%}      {sum(h[2] == "low" for h in b):3d} {sum(h[2] == "mid" for h in b):3d} {sum(h[2] == "high" for h in b):4d}'
          f'              {share(on[1], sp, lambda k: k == "music"):5.0%} {share(on[1], sp, lambda k: k == "speech"):6.0%} {share(on[1], sp, lambda k: k == "unknown"):7.0%}'
          f'   {share(on[3], sp, bool):6.0%} {share(on[4], sp, bool):5.0%}   {sum(i[2] == "voice" for i in ig)}/{sum(i[2] == "speech" for i in ig)}/{sum(i[2] == "soft" for i in ig)}')
if timeline:
    print('  per 10 s: flashes off -> on, and what the sound was taken for (M music, S speech, U unknown)')
    for a in range(0, int(dur), 10):
        k = on[1][int(a / DT):int((a + 10) / DT)]
        print(f'  {a:4d}s {sum(a <= h[0] < a + 10 for h in off[0]):3d} -> {sum(a <= h[0] < a + 10 for h in on[0]):3d}   M{k.count("music") / len(k):4.0%} S{k.count("speech") / len(k):4.0%} U{k.count("unknown") / len(k):4.0%}',
              end='      ' if (a // 10) % 2 == 0 else '\n')
    print()
