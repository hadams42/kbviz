"""Sound times from the microphone against light-on times seen by the camera, both on the host clock."""
import sys
sys.path.insert(0, sys.argv[1]); S = sys.argv[1]; prefix = sys.argv[2]
from analyze import *
CAM = 0.0080          # camera row time + this = host time of a light edge (from isolated writes in capture e3)
c = Cap(prefix); quick_cal(c, S + '/tone.json')
good = [c.on[r] - c.off[r] >= 12 for r in range(H)]
print(f'rows with usable contrast: {sum(good)} of {H}; in those, lit {min(c.on[r] for r in range(H) if good[r]):.0f}..{max(c.on[r] for r in range(H) if good[r]):.0f}, '
      f'dark {min(c.off[r] for r in range(H) if good[r]):.0f}..{max(c.off[r] for r in range(H) if good[r]):.0f}')
runs = []; r0 = None
for r in range(H + 1):
    if r < H and good[r]:
        if r0 is None: r0 = r
    elif r0 is not None: runs.append((r0, r - 1)); r0 = None
print('   usable row ranges:', ' '.join(f'{a}-{b}' for a, b in runs if b - a >= 20))
def rises(k):
    """light-on edges. The 2.5 ms exposure spreads an edge over about 79 rows, so look 35-55 rows either side of the crossing."""
    x = c.row_lin(k, smooth=4); cand = []
    for r in range(56, H - 56):
        if not (good[r] and good[r - 1]) or not (x[r - 1] <= 0.5 < x[r]): continue
        lo = [x[i] for i in range(r - 55, r - 35) if good[i]]; hi = [x[i] for i in range(r + 35, r + 55) if good[i]]
        if len(lo) >= 10 and len(hi) >= 10 and sum(lo) / len(lo) < 0.25 and sum(hi) / len(hi) > 0.75:
            cand.append(r - 1 + (0.5 - x[r - 1]) / (x[r] - x[r - 1]))
    out = []
    for v in cand:                                   # noise can cross 0.5 more than once on one edge
        if out and v - out[-1][-1] < 40: out[-1].append(v)
        else: out.append([v])
    return [g[len(g) // 2] for g in out]
ta, tb = c.seg('demo')
light = sorted(c.T(k) + r * RHO + CAM for k in c.frames_in(ta, tb, 0.0, 0.0) for r in rises(k))
sound = [float(x) for x in open(prefix + '.sound')]
hdr, bits = open(prefix + '.bits').read().split('\n')[:2]; t0, tick = map(float, hdr.split())
writes = [t0 + n * tick for n in range(1, len(bits)) if bits[n] == '1' and bits[n - 1] == '0']
lat = sorted((l - w) * 1000 for w in writes for l in light if -0.001 < l - w < 0.012)
print(f'{len(writes)} light-on writes, {len(light)} light-on edges seen by the camera, {len(lat)} matched to a write')
if not lat: sys.exit('no camera edges matched')
med = lat[len(lat) // 2]
print(f'write-to-light delay this run: median {med:.1f} ms, middle 80% {lat[len(lat) // 10]:.1f}..{lat[-1 - len(lat) // 10]:.1f} (possible range 0.5..10.8, the engine assumes 5.7)')
seen = []; allc = []
for s in sound:
    m = [l - s for l in light if abs(l - s) < 0.04]
    if m: seen.append(min(m, key=abs) * 1000)
    m = [w + med / 1000 - s for w in writes if abs(w + med / 1000 - s) < 0.06]
    if m: allc.append(min(m, key=abs) * 1000)
seen.sort(); a = sorted(allc)
print(f'light seen directly by the camera for {len(seen)} of {len(sound)} clicks; light minus sound (ms, positive = light late): ' + ' '.join(f'{v:+.0f}' for v in seen))
if seen: print(f'   median {seen[len(seen) // 2]:+.1f} ms, range {seen[0]:+.1f}..{seen[-1]:+.1f}')
print(f'all {len(a)} clicks, light time = logged write + this run\'s measured delay: median {a[len(a) // 2]:+.1f} ms, range {a[0]:+.1f}..{a[-1]:+.1f}')
