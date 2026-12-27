import sys, array
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + '/..')
import synth, kbviz
x = [int(max(-32767, min(32767, (synth.y[i] + synth.y[i+1] + synth.y[i+2]) / 3 * 32767))) for i in range(0, synth.N - 2, 3)]
fol = kbviz.AudioFollower(); hits = []; states = []
for b in range(len(x) // kbviz.BLOCK):
    blk = array.array('h', x[b * kbviz.BLOCK:(b + 1) * kbviz.BLOCK]); t = b * kbviz.BLOCK / kbviz.RATE
    s, boost, _ = fol.feed(blk)
    if s: hits.append([t, s])
    elif boost and hits and t - hits[-1][0] < 0.03: hits[-1][1] = max(hits[-1][1], boost)
    st = 'idle' if fol.idle else 'glow' if fol.glow else 'active'
    if not states or states[-1][1] != st: states.append((t, st))
exp = sorted(synth.expected); used = set(); miss = 0; by = {}
for te, name in exp:
    c = [(t, s) for t, s in hits if -0.02 <= t - te < 0.08 and t not in used]
    if c: t, s = c[0]; used.add(t); by.setdefault(name, []).append((s, (t - te) * 1000))
    else: miss += 1; by.setdefault(name, []).append(None)
for name, v in by.items():
    ok = [a for a in v if a]
    print(f'  {name:10s} {len(ok)}/{len(v)} detected; strength {min(a[0] for a in ok):.2f}..{max(a[0] for a in ok):.2f}; block start vs event {min(a[1] for a in ok):+.0f}..{max(a[1] for a in ok):+.0f} ms' if ok else f'  {name:10s} 0/{len(v)} detected')
extra = [(t, s) for t, s in hits if t not in used]
print(f'extra hits: {len(extra)}', ' '.join(f'{t:.2f}s({s:.2f})' for t, s in extra))
print('state changes:', ' '.join(f'{t:.2f}s:{st}' for t, st in states))
