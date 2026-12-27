"""Offset between the camera's time base and the host clock: for isolated LED-on writes, when does the camera see the light?"""
import sys, bisect
S = sys.argv[1]; sys.path.insert(0, S)
from analyze import *
for name in sys.argv[2:]:
    c = Cap(S + '/' + name)
    if any(s.startswith('tone ') for t, s in c.ev): c.calibrate()
    else: quick_cal(c, S + '/tone.json')
    L = c.log
    ons = [L[i][2] for i in range(1, len(L) - 1) if L[i][3] == 1 and L[i - 1][3] == 0 and L[i][1] - L[i - 1][2] > 0.025 and L[i + 1][1] - L[i][2] > 0.011]
    edges = sorted(c.T(k) + r * RHO for k in range(1, len(c.fr)) for r, d in c.edges(k) if d == 1)
    x = sorted((e - w) * 1000 for w in ons for e in edges[bisect.bisect_left(edges, w - 0.02):bisect.bisect_left(edges, w + 0.03)])
    print(f'{name}: {len(ons)} isolated on-writes, {len(edges)} light-on edges, {len(x)} pairs; frame period {c.Tf*1000:.3f} ms')
    hist = {}
    for v in x: hist[int(v // 1)] = hist.get(int(v // 1), 0) + 1
    print('   1 ms bins (camera edge time minus write done):', ' '.join(f'{b}:{hist.get(b, 0)}' for b in range(-20, 30)))
    core = [v for v in x if hist.get(int(v // 1), 0) >= 0.3 * max(hist.values())]
    if core: print(f'   populated range {core[0]:.2f} .. {core[-1]:.2f} ms (width {core[-1] - core[0]:.2f})')
