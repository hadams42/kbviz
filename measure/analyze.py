"""Turn a capture into a light-versus-time record: regularized frame times, per-row references, tone curve, edges."""
import bisect, sys
from lab import load, H

class Cap:
    def __init__(self, prefix):
        self.fr, self.pts = load(prefix)
        self.ev = [(float(l.split()[0]), l.split(None, 1)[1].strip()) for l in open(prefix + '.ev')]
        self.log = [tuple(float(x) for x in l.split()) for l in open(prefix + '.log')]   # sched, start, done, state
        # regularize frame times: frame 0 is stale; fit a line through the rest
        ks = list(range(1, len(self.fr))); n = len(ks)
        mk = sum(ks) / n; mp = sum(self.pts[k] for k in ks) / n
        self.Tf = sum((k - mk) * (self.pts[k] - mp) for k in ks) / sum((k - mk) ** 2 for k in ks)
        self.p0 = mp - self.Tf * mk
        res = [self.pts[k] - (self.p0 + self.Tf * k) for k in ks]
        self.pts_res = (min(res), max(res))
    def T(self, k): return self.p0 + self.Tf * k
    def seg(self, name):
        for i, (t, s) in enumerate(self.ev):
            if s == name: return t, self.ev[i + 1][0] if i + 1 < len(self.ev) else t + 1
        raise KeyError(name)
    def frames_in(self, t0, t1, pad0=0.08, pad1=0.04):
        return [k for k in range(1, len(self.fr)) if t0 + pad0 < self.T(k) < t1 - pad1]
    def rowmean(self, ks):
        return [sum(self.fr[k][r] for k in ks) / len(ks) for r in range(H)]
    def calibrate(self):
        self.on = self.rowmean(self.frames_in(*self.seg('ref on')))
        self.off = self.rowmean(self.frames_in(*self.seg('ref off')))
        pts = [(0.0, 0.0)]
        for t, s in self.ev:
            if s.startswith('tone '):
                e = int(s.split()[1]); ks = self.frames_in(*self.seg(s), pad0=0.1, pad1=0.02)
                m = self.rowmean(ks)
                v = sum((m[r] - self.off[r]) / (self.on[r] - self.off[r]) for r in range(H)) / H
                pts.append(((e + 5) / 25.0, v))
        self.tone = sorted(pts)            # (fraction of exposure window lit, normalized camera value)
    def lin(self, v):
        """normalized camera value -> fraction of the exposure window the LED was on"""
        t = self.tone
        if v <= 0: return 0.0
        if v >= t[-1][1]: return 1.0
        for (f0, v0), (f1, v1) in zip(t, t[1:]):
            if v <= v1: return f0 + (f1 - f0) * (v - v0) / (v1 - v0) if v1 > v0 else f1
        return 1.0
    def row_lin(self, k, smooth=4):
        f = self.fr[k]
        raw = [self.lin((f[r] - self.off[r]) / (self.on[r] - self.off[r])) for r in range(H)]
        if not smooth: return raw
        out = []; s = 0.0; q = []
        pre = [0.0]
        for x in raw: pre.append(pre[-1] + x)
        for r in range(H):
            a = max(0, r - smooth); b = min(H, r + smooth + 1)
            out.append((pre[b] - pre[a]) / (b - a))
        return out
    def edges(self, k):
        """(row position, direction) where the lit fraction crosses 0.5, with hysteresis"""
        x = self.row_lin(k); out = []; state = x[0] > 0.5
        for r in range(1, H):
            if not state and x[r] > 0.5 and x[r - 1] <= 0.5:
                out.append((r - 1 + (0.5 - x[r - 1]) / (x[r] - x[r - 1]), 1)); state = True
            elif state and x[r] < 0.5 and x[r - 1] >= 0.5:
                out.append((r - 1 + (x[r - 1] - 0.5) / (x[r - 1] - x[r]), 0)); state = False
        return out

import math, cmath, json
RHO = 31.77e-6          # camera row time (s), fitted
def save_tone(c, path): json.dump(c.tone, open(path, 'w'))
def quick_cal(c, tone_path):
    c.on = c.rowmean(c.frames_in(*c.seg('ref on'))); c.off = c.rowmean(c.frames_in(*c.seg('ref off')))
    c.tone = [tuple(x) for x in json.load(open(tone_path))]
def fit_tick(c, ks, T0=10.2833e-3, span=4e-5, step=2e-8):
    """refine the keyboard tick period and phase from rising edges in frames ks (camera time base t = k*Tf + r*RHO)"""
    E = [k * c.Tf + r * RHO for k in ks for r, d in c.edges(k) if d == 1]
    best = (0, T0, 0)
    n = int(span / step)
    for i in range(-n, n + 1):
        T = T0 + i * step
        z = sum(cmath.exp(2j * math.pi * (u / T)) for u in E)
        if abs(z) / len(E) > best[0]: best = (abs(z) / len(E), T, (cmath.phase(z) % (2 * math.pi)) / (2 * math.pi) * T)
    return best + (len(E),)        # concentration, T, phase of rising edges, edges used
def tick_states(c, ks, T, phi, lead=3.6e-3, tail=0.6e-3):
    """decode the LED state for every tick that falls wholly inside a frame: list of (tick index, lit fraction)"""
    out = []
    for k in ks:
        x = c.row_lin(k, smooth=0); t0 = k * c.Tf; t1 = t0 + (H - 1) * RHO
        m = math.ceil((t0 - phi - lead) / T)
        while True:
            a = phi + m * T + lead; b = phi + (m + 1) * T - tail
            if b > t1: break
            if a >= t0:
                r0 = int((a - t0) / RHO); r1 = int((b - t0) / RHO)
                out.append((m, sum(x[r0:r1]) / (r1 - r0)))
            m += 1
    return out
