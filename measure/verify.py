import sys
sys.path.insert(0, sys.argv[1]); S = sys.argv[1]; prefix = sys.argv[2]
from analyze import *; from eye import perceive, light, spark, DT
c = Cap(prefix); quick_cal(c, S + '/tone.json')
hdr, bitstr = open(prefix + '.bits').read().split('\n')[:2]
t0, Th = map(float, hdr.split()); want = [int(x) for x in bitstr]
ta, tb = c.seg('demo'); ks = c.frames_in(ta, tb, 0.0, 0.0)
conc, T, phi, ne = fit_tick(c, ks)
st = tick_states(c, ks, T, phi)
obs = {m: int(v > 0.5) for m, v in st}; amb = sum(1 for m, v in st if 0.25 < v < 0.75)
# host time of observed tick m is roughly p0 + phi + m*T; intended tick index n = (that - t0)/Th, up to a constant shift
def idx(m, s): return round((c.p0 + phi + m * T - t0) / Th) + s
score = {}
for s in range(-8, 9):
    pairs = [(obs[m], want[idx(m, s)]) for m in obs if 0 <= idx(m, s) < len(want)]
    score[s] = sum(a == b for a, b in pairs) / len(pairs)
s = max(score, key=score.get)
pairs = [(m, obs[m], want[idx(m, s)]) for m in sorted(obs) if 0 <= idx(m, s) < len(want)]
bad = [(m, o, w) for m, o, w in pairs if o != w]
lit = sum(1 for m, o, w in pairs if w)
print(f'tick {T*1000:.4f} ms (sharpness {conc:.3f}); {len(pairs)} of {len(want)} ticks observed ({amb} ambiguous), {lit} of them lit')
print(f'agreement with intended bits: {100*score[s]:.2f}% at shift {s} (next best {100*sorted(score.values())[-2]:.1f}%); mismatches: {len(bad)}')
if bad: print('   mismatches at intended tick:', ' '.join(f'{idx(m, s)}({"lit" if o else "dark"} seen)' for m, o, w in bad[:30]))
# rebuild the full sequence as displayed (observed where seen, intended in the camera's blind gaps) and show perceived brightness
shown = list(want)
for m, o, w in pairs: shown[idx(m, s)] = o
P = perceive(light(shown, 0.1))
for a, b, name in ((0.2, 4.3, 'strength scale 0.15 -> 1.0'), (4.7, 8.8, 'groove, bars 1-2'), (10.7, 13.1, 'bar 4 with fill'), (13.1, 16.6, 'glow with accents')):
    print(f'{name}:'); seg = P[int(a / DT):int(b / DT)]
    print('   ' + spark(seg, 0.02))
    print('   ' + ''.join('#' if any(shown[int((a + i * 0.02) / Th):int((a + (i + 1) * 0.02) / Th) + 1]) else '.' for i in range(int((b - a) / 0.02))))
