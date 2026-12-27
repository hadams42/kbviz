"""Analyse a recording made by tt_watch.py: where does the backlight come on relative to each sound of the test track?"""
import array, bisect, json, math, pickle, re, sys
S = sys.argv[1]; prefix = sys.argv[2]; sys.path.insert(0, S)
from analyze import *
import synth
CAM = 0.0080; OUT_LAT = 0.020
REF = {'kick': '+2.8 (-2.8..+5.8)', 'snare': '+1.9 (-3.3..+6.7)', 'hat': '+2.4 (-2.6..+6.5)'}
d = pickle.load(open(prefix + '.pkl', 'rb')); T0, i_trig = d['trig']; sig = {}
for k, fmt, rate in (('pre', 'h', 16000), ('spk', 'h', 16000), ('mic', 'f', 48000)):
    x = array.array(fmt); b = d['data'][k]; x.frombytes(b[:len(b) // x.itemsize * x.itemsize])
    m = [mk for mk in d['marks'][k] if T0 - 3 < mk[0] < T0 + 19]; n = len(m); mt = sum(a for a, b in m) / n; mi = sum(b for a, b in m) / n
    r = sum((a - mt) * (b - mi) for a, b in m) / sum((a - mt) ** 2 for a, b in m)
    sig[k] = (x, d['off'][k], mt, mi, r, rate)
def t_of(k, i): x, off, mt, mi, r, rate = sig[k]; return mt + (i - mi) / r            # i: sample number since the recording began
def j_of(k, t): x, off, mt, mi, r, rate = sig[k]; return int(mi + (t - mt) * r) - off   # index into x
# where the file's time zero falls: the first kick is 2.000 s into the file
x, off = sig['pre'][0], sig['pre'][1]; j0 = i_trig - off; peak = max(max(x[j0:j0 + 14 * 16000]), -min(x[j0:j0 + 14 * 16000]))
jk = next(j for j in range(max(0, j0 - 1600), len(x)) if abs(x[j]) > 0.03 * peak); a0 = t_of('pre', jk + off) - 2.0
ta = T0 - 0.5; tb = T0 + 15.0; N = int((tb - ta) * 1000)
def env(k, hp):
    x = sig[k][0]; per = sig[k][5] // 1000; out = []
    for q in range(N):
        j = j_of(k, ta + q / 1000)
        if hp: out.append(sum(abs(x[i] - x[i - 1]) for i in range(max(1, j), min(len(x), j + per))) / per)
        else: out.append(sum(abs(v) for v in x[max(0, j):j + per]) / per)
    pre = [0.0]
    for v in out: pre.append(pre[-1] + v)
    return [out[q] - (pre[q] - pre[max(0, q - 50)]) / max(1, q - max(0, q - 50)) for q in range(N)]
def xcorr(a, b, lo, hi):
    na = math.sqrt(sum(v * v for v in a)); nb = math.sqrt(sum(v * v for v in b)); res = {}
    for lag in range(lo, hi + 1): res[lag] = sum(a[q] * b[q + lag] for q in range(max(0, -lag), min(N, N - lag))) / (na * nb + 1e-30)
    best = max(res, key=res.get); y0, y1, y2 = res.get(best - 1, 0), res[best], res.get(best + 1, 0); den = y0 - 2 * y1 + y2
    return best + (0.5 * (y0 - y2) / den if den else 0.0), y1
E = {'pre': env('pre', False), 'spk': env('spk', False), 'mic': env('mic', True)}
delay, c1 = xcorr(E['pre'], E['spk'], -20, 140); miclag, c2 = xcorr(E['spk'], E['mic'], -20, 140)
q = [l.split() for l in open(prefix + '.pwtop') if 'Speaker__sink' in l] if __import__('os').path.exists(prefix + '.pwtop') else []
quant = next((f[2] for f in reversed(q) if len(f) > 3 and f[2].isdigit() and int(f[2]) > 0), '?')
print(f'track recognised (match {d["match"]:.2f}); music delayed by {delay:.1f} ms; PipeWire buffer {quant} samples (calibrated at 512)')
print(f'microphone hears the speaker output after {miclag:.1f} ms (correlation {c2:.2f}; 27-29 ms expected)')
# light from the camera
c = Cap(prefix); slot = [0] + [round((t - c.pts[1]) / 0.033570) for t in c.pts[1:]]; kk = range(1, len(c.fr)); n = len(kk)
ms = sum(slot[k] for k in kk) / n; mp = sum(c.pts[k] for k in kk) / n
c.Tf = sum((slot[k] - ms) * (c.pts[k] - mp) for k in kk) / sum((slot[k] - ms) ** 2 for k in kk); c.p0 = mp - c.Tf * ms
c.T = lambda k: c.p0 + c.Tf * slot[k]
tva, tvb = c.seg('demo'); ks = c.frames_in(tva, tvb, 0.0, 0.0); c.on = []; c.off = []
for r in range(H):                                   # dark and lit level of each row: the middle of the two clusters of values
    v = sorted(c.fr[k][r] for k in ks); lo = v[len(v) // 20]; hi = v[-1 - len(v) // 20]; thr = (lo + hi) / 2
    low = [q for q in v if q < thr]; up = [q for q in v if q >= thr]
    c.off.append(low[len(low) // 2] if low else lo); c.on.append(max(up[len(up) // 2] if len(up) > len(v) // 30 else hi, c.off[-1] + 1))
c.tone = [tuple(v) for v in json.load(open(S + '/tone.json'))]
clip = sorted(c.off)[H // 2] <= 3                     # dark rows sit at the sensor's black level: the calibrated tone curve applies
def row_lin(k, smooth=4):
    f = c.fr[k]
    if clip: raw = [c.lin((f[r] - c.off[r]) / (c.on[r] - c.off[r])) for r in range(H)]
    else: raw = [(f[r] ** 2.2 - c.off[r] ** 2.2) / (c.on[r] ** 2.2 - c.off[r] ** 2.2) for r in range(H)]      # ambient light lifts the rows off black: plain gamma
    pre = [0.0]
    for q in raw: pre.append(pre[-1] + q)
    return [(pre[min(H, r + smooth + 1)] - pre[max(0, r - smooth)]) / (min(H, r + smooth + 1) - max(0, r - smooth)) for r in range(H)]
good = [c.on[r] - c.off[r] >= 12 for r in range(H)]
def rises(x):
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
    x = row_lin(k)
    samples += [(c.T(k) + r * RHO + CAM, min(1.0, max(0.0, x[r]))) for r in range(0, H, 8) if good[r]]
    edges += [c.T(k) + r * RHO + CAM for r in rises(x)]
samples.sort(); edges.sort(); st = [s[0] for s in samples]
print(f'camera: {len(ks)} frames ({slot[-1] + 1 - n} slots empty), backlight visible on {sum(good)} of {H} rows, {len(edges)} light-on edges seen')
def halfway(events):
    W = 4; lo, hi = -80, 80; acc = [0.0] * ((hi - lo) // W); cnt = [0] * len(acc)
    for t in events:
        for j in range(bisect.bisect_left(st, t + lo / 1000), bisect.bisect_left(st, t + hi / 1000)):
            b = int(((samples[j][0] - t) * 1000 - lo) // W)
            if 0 <= b < len(acc): acc[b] += samples[j][1]; cnt[b] += 1
    avg = [acc[i] / cnt[i] if cnt[i] else 0.0 for i in range(len(acc))]; z = -lo // W
    row = ''.join(str(min(9, int(v * 10))) for v in avg); pre = min(avg[z - 10:z - 1]); post = max(avg[z:z + 10]); mid = (pre + post) / 2
    i = next((i for i in range(z - 10, z + 10) if avg[i] <= mid < avg[i + 1]), None)
    tau = lo + (i + 0.5 + (mid - avg[i]) / (avg[i + 1] - avg[i])) * W if i is not None and post - pre > 0.25 else None
    return row[:z] + '|' + row[z:], tau
def onset(k, t_pred, sm):
    """When does the sound of one event start in stream k? High-passed level, 35% of the way from the noise before it to its peak."""
    x, off, rate = sig[k][0], sig[k][1], sig[k][5]; ja = j_of(k, t_pred - 0.015); jb = j_of(k, t_pred + 0.025)
    if ja < sm + 1 or jb >= len(x): return None
    e = [abs(x[j] - x[j - 1]) for j in range(ja - sm, jb)]; pre = [0.0]
    for v in e: pre.append(pre[-1] + v)
    en = [(pre[i + sm] - pre[i]) / sm for i in range(len(e) - sm)]; nq = int(0.007 * rate); noise = sum(en[:nq]) / nq; peak = max(en)
    if peak < 4 * noise + 1e-12: return None
    thr = noise + 0.35 * (peak - noise); return t_of(k, ja + next(i for i, v in enumerate(en) if v > thr) + off)
MIC_PATH = 0.0093
print(f'microphone level {10 * math.log10(sum(v * v for v in sig["mic"][0]) / len(sig["mic"][0]) + 1e-20):.0f} dBFS')
print('light relative to sound, ms (positive = light late); reference = the same track played by me, from the engine log')
for kind in ('kick', 'snare', 'hat'):
    times = [t for t, kd in synth.expected if kd == kind]
    evs = [a0 + t + delay / 1000 + OUT_LAT for t in times]
    near = sorted(min((e - t for e in edges if abs(e - t) < 0.03), key=abs) * 1000 for t in evs if any(abs(e - t) < 0.03 for e in edges))
    row, tau = halfway(evs)
    line = f'  {kind:5s} {len(evs):2d} in the track; light-on caught by the camera for {len(near):2d}: '
    line += f'median {near[len(near) // 2]:+.1f}, range {near[0]:+.1f}..{near[-1]:+.1f}' if near else 'none'
    print(line + (f'; average light half-way {tau:+.0f}' if tau is not None else '') + f'; reference {REF[kind]}')
    print(f'        average backlight, 4 ms per character, sound at |: {row}')
    lags = []; heard = []
    for t in times:
        ts = a0 + t + delay / 1000; os_ = onset('spk', ts, 8); om = onset('mic', ts + OUT_LAT + MIC_PATH, 24)
        if os_ is None or om is None: continue
        lags.append((om - os_) * 1000); snd = om - MIC_PATH
        m = [e - snd for e in edges if abs(e - snd) < 0.03]
        if m: heard.append(min(m, key=abs) * 1000)
    lags.sort(); heard.sort()
    if lags:
        line = f'        microphone heard {len(lags)} of {len(times)}: sound arrives {lags[len(lags) // 2]:.1f} ms after the output stage ({lags[0]:.1f}..{lags[-1]:.1f}; 29.3 at calibration)'
        if heard: line += f'; light minus heard sound: median {heard[len(heard) // 2]:+.1f}, range {heard[0]:+.1f}..{heard[-1]:+.1f} ({len(heard)} events)'
        print(line)
    else: print(f'        microphone could not pick out the {kind}s')
