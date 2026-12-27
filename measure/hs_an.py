import array, bisect, json, math, pickle, sys
S = sys.argv[1]; prefix = sys.argv[2]; sys.path.insert(0, S); sys.path.insert(0, S + '/..')
from analyze import *
import kbviz
CAM = 0.0080; OUT_LAT = 0.020
d = pickle.load(open(prefix + '.pkl', 'rb')); t0 = d['t0']
sig = {}
for k, fmt, rate in (('pre', 'h', 16000), ('spk', 'h', 16000), ('mic', 'f', 48000)):
    x = array.array(fmt); b = d['data'][k]; x.frombytes(b[:len(b) // x.itemsize * x.itemsize])
    m = [mk for mk in d['marks'][k] if mk[0] - t0 > 0.5]; n = len(m); mt = sum(a for a, b in m) / n; mi = sum(b for a, b in m) / n
    r = sum((a - mt) * (b - mi) for a, b in m) / sum((a - mt) ** 2 for a, b in m)
    sig[k] = (x, mt, mi, r, rate)
def t_of(k, i): x, mt, mi, r, rate = sig[k]; return mt + (i - mi) / r
def i_of(k, t): x, mt, mi, r, rate = sig[k]; return mi + (t - mt) * r
def db(x, scale): return 10 * math.log10(sum(v * v for v in x) / len(x) / scale ** 2 + 1e-20)
print(f"levels: music before the delay {db(sig['pre'][0], 32768):.1f} dBFS, at the speaker output {db(sig['spk'][0], 32768):.1f} dBFS, microphone {db(sig['mic'][0], 1):.1f} dBFS")
# 1 ms envelopes on the host clock, transients emphasised
ta = t0 + 0.8; tb = d['t1'] - 0.3; N = int((tb - ta) * 1000)
def env(k, hp):
    x = sig[k][0]; per = sig[k][4] // 1000; out = []
    for j in range(N):
        i = int(i_of(k, ta + j / 1000)); seg = x[max(1, i):i + per]
        if hp: out.append(sum(abs(x[q] - x[q - 1]) for q in range(max(1, i), min(len(x), i + per))) / per)
        else: out.append(sum(abs(v) for v in seg) / max(1, len(seg)))
    pre = [0.0]
    for v in out: pre.append(pre[-1] + v)
    return [out[j] - (pre[j] - pre[max(0, j - 50)]) / max(1, j - max(0, j - 50)) for j in range(N)]
E = {'pre': env('pre', False), 'spk': env('spk', False), 'mic': env('mic', True)}
def xcorr(a, b, lo, hi):
    na = math.sqrt(sum(v * v for v in a)); nb = math.sqrt(sum(v * v for v in b)); res = {}
    for lag in range(lo, hi + 1):
        res[lag] = sum(a[j] * b[j + lag] for j in range(max(0, -lag), min(N, N - lag))) / (na * nb + 1e-30)
    best = max(res, key=res.get); y0, y1, y2 = res.get(best - 1, 0), res[best], res.get(best + 1, 0)
    den = y0 - 2 * y1 + y2; frac = 0.5 * (y0 - y2) / den if den else 0.0
    return best + frac, y1, sorted(res.values())[len(res) // 2]
lag, c1, bg = xcorr(E['pre'], E['spk'], -20, 140); print(f'delay added to the music (before the delay vs speaker output): {lag:.1f} ms (correlation {c1:.2f})')
lag, c1, bg = xcorr(E['spk'], E['mic'], -20, 140); print(f'microphone hears the speaker output {lag:.1f} ms after it reaches the output stage (correlation {c1:.2f}, typical off-peak {bg:+.2f})')
# beats, found the same way the visualizer finds them, in the audio as it goes to the speakers
fol = kbviz.AudioFollower(); x = sig['spk'][0]; ev = []
for p in range(0, len(x) - kbviz.BLOCK, kbviz.BLOCK):
    s, b, idx = fol.feed(x[p:p + kbviz.BLOCK])
    if s: ev.append((t_of('spk', p + idx) + OUT_LAT, s))
strong = [t for t, s in ev if s >= 0.3]; weak = [t for t, s in ev if s < 0.3]
print(f'beats detected in {tb - ta:.1f} s of audio: {len(strong)} strong, {len(weak)} weak')
# light from the camera
c = Cap(prefix)
# the camera ran at half rate for a while after start-up, so frame number is not time: place each frame on a regular grid by its timestamp
slot = [0] + [round((t - c.pts[1]) / 0.033570) for t in c.pts[1:]]; kk = range(1, len(c.fr)); n = len(kk)
ms = sum(slot[k] for k in kk) / n; mp = sum(c.pts[k] for k in kk) / n
c.Tf = sum((slot[k] - ms) * (c.pts[k] - mp) for k in kk) / sum((slot[k] - ms) ** 2 for k in kk); c.p0 = mp - c.Tf * ms
c.T = lambda k: c.p0 + c.Tf * slot[k]
tva, tvb = c.seg('demo'); ks = c.frames_in(tva, tvb, 0.0, 0.0)
print(f'camera: frame period {c.Tf * 1000:.3f} ms, {slot[-1] + 1 - n} frame slots empty (half-rate start-up)')
c.on = []; c.off = []
for r in range(H):
    v = sorted(c.fr[k][r] for k in ks); c.off.append(v[len(v) // 20]); c.on.append(max(v[-1 - len(v) // 20], v[len(v) // 20] + 1))
c.tone = [tuple(q) for q in json.load(open(S + '/tone.json'))]
good = [c.on[r] - c.off[r] >= 12 for r in range(H)]
print(f'camera: {len(ks)} frames, {sum(good)} of {H} rows show the backlight changing (lit {max(c.on):.0f}, dark {min(c.off):.0f})')
def rises(k, x):
    cand = []
    for r in range(56, H - 56):
        if not (good[r] and good[r - 1]) or not (x[r - 1] <= 0.5 < x[r]): continue
        lo = [x[i] for i in range(r - 55, r - 35) if good[i]]; hi = [x[i] for i in range(r + 35, r + 55) if good[i]]
        if len(lo) >= 10 and len(hi) >= 10 and sum(lo) / len(lo) < 0.25 and sum(hi) / len(hi) > 0.75:
            cand.append(r - 1 + (0.5 - x[r - 1]) / (x[r] - x[r - 1]))
    out = []
    for v in cand:
        if out and v - out[-1][-1] < 40: out[-1].append(v)
        else: out.append([v])
    return [g[len(g) // 2] for g in out]
samples = []; edges = []
for k in ks:
    x = c.row_lin(k, smooth=4)
    samples += [(c.T(k) + r * RHO + CAM, min(1.0, max(0.0, x[r]))) for r in range(0, H, 8) if good[r]]
    edges += [c.T(k) + r * RHO + CAM for r in rises(k, x)]
samples.sort(); edges.sort(); st = [s[0] for s in samples]
lit = sum(1 for s in samples if s[1] > 0.5) / max(1, len(samples))
print(f'camera: backlight lit {100 * lit:.0f}% of the time, {len(edges)} light-on edges seen ({len(edges) / (tvb - tva):.1f} per second in view)')
def peri(events, name):
    if not events: return
    W = 4; lo, hi = -120, 160; acc = [0.0] * ((hi - lo) // W); cnt = [0] * len(acc)
    for t in events:
        for j in range(bisect.bisect_left(st, t + lo / 1000), bisect.bisect_left(st, t + hi / 1000)):
            b = int(((samples[j][0] - t) * 1000 - lo) // W)
            if 0 <= b < len(acc): acc[b] += samples[j][1]; cnt[b] += 1
    avg = [acc[i] / cnt[i] if cnt[i] else 0.0 for i in range(len(acc))]
    print(f'{name}: average backlight around the moment of the sound (each character 4 ms, sound at |; 0-9 = dark to fully lit)')
    row = ''.join(str(min(9, int(v * 10))) for v in avg); z = -lo // W; print('   ' + row[:z] + '|' + row[z:])
    pre = min(avg[z - 10:z - 1]); post = max(avg[z:z + 12]); mid = (pre + post) / 2
    i = next((i for i in range(z - 12, z + 12) if avg[i] <= mid < avg[i + 1]), None)
    if i is not None and post - pre > 0.25:
        tau = lo + (i + 0.5 + (mid - avg[i]) / (avg[i + 1] - avg[i])) * W
        print(f'   light rises from {pre:.2f} to {post:.2f}; half-way point {tau:+.0f} ms from the sound')
    near = sorted(min((e - t for e in edges if abs(e - t) < 0.04), key=abs, default=None) for t in events if any(abs(e - t) < 0.04 for e in edges))
    if near: print(f'   light-on edge seen directly for {len(near)} of {len(events)}: median {near[len(near) // 2] * 1000:+.1f} ms, middle half {near[len(near) // 4] * 1000:+.1f}..{near[-1 - len(near) // 4] * 1000:+.1f}, full range {near[0] * 1000:+.1f}..{near[-1] * 1000:+.1f}')
peri(strong, 'strong beats'); peri(weak, 'weak beats')
# the other way round, with no beat detection involved: what is the sound doing around each moment the light comes on?
A = E['spk']; W = 4; lo, hi = -120, 120; acc = [0.0] * ((hi - lo) // W); cnt = [0] * len(acc)
for e in edges:
    j0 = (e - OUT_LAT - ta) * 1000                       # this light-on edge, as an index into the 1 ms speaker-output envelope
    for q in range(lo, hi):
        j = int(j0 + q)
        if 0 <= j < N: acc[(q - lo) // W] += max(0.0, A[j]); cnt[(q - lo) // W] += 1
avg = [acc[i] / max(1, cnt[i]) for i in range(len(acc))]; top = max(avg) or 1.0; z = -lo // W
row = ''.join(str(min(9, int(9.99 * v / top))) for v in avg)
print(f'sound transients around each of the {len(edges)} light-on edges (each character 4 ms, light comes on at |; 9 = strongest):')
print('   ' + row[:z] + '|' + row[z:])
i = max(range(len(avg)), key=lambda i: avg[i]); print(f'   strongest transient {lo + (i + 0.5) * W:+.0f} ms from the light coming on (negative = sound first)')
