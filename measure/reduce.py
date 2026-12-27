"""<prefix>.wide (64 column bands x 720 rows per frame) -> <prefix>.raw (one value per row), using for each row the bands
where the backlight shows best."""
import sys
prefix = sys.argv[1]; W = int(sys.argv[2]) if len(sys.argv) > 2 else 64; H = 720; FR = W * H
d = open(prefix + (sys.argv[3] if len(sys.argv) > 3 else '.wide'), 'rb').read(); n = len(d) // FR; sub = range(1, n, 4 if W == 64 else 2); pick = []; used = {}
for r in range(H):
    con = []
    for b in range(W):
        v = sorted(d[k * FR + r * W + b] for k in sub); con.append((v[-1 - len(v) // 20] - v[len(v) // 20], b))
    con.sort(reverse=True); top = [b for cst, b in con[:8] if cst >= max(10, 0.6 * con[0][0])] or [con[0][1]]
    pick.append([r * W + b for b in top])
    for b in top: used[b] = used.get(b, 0) + 1
out = bytearray()
for k in range(n):
    f = d[k * FR:(k + 1) * FR]; out.extend(min(255, round(sum(f[i] for i in p) / len(p))) for p in pick)
open(prefix + '.raw', 'wb').write(out)
bands = sorted(used, key=used.get, reverse=True)[:6]
if W == 64: print(f'{n} frames; backlight is clearest around x = ' + ', '.join(str(b * 20 + 10) for b in sorted(bands)) + ' px of 1280')
