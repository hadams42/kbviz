"""Perceived brightness of a tick sequence: light waveform -> temporal low-pass of the eye -> compressive brightness."""
import math
TICK = 10.2835e-3; LAG_OFF = 1.29e-3; DT = 0.5e-3
N_ST, TAU = 9, 4.94e-3            # Watson (1986) sustained temporal filter: 9 cascaded stages, 4.94 ms each
_h = [((i * DT / TAU) ** (N_ST - 1)) * math.exp(-i * DT / TAU) for i in range(int(0.16 / DT))]
_s = sum(_h); _h = [x / _s for x in _h]

def light(bits, pad=0.25):
    n = int((len(bits) * TICK + pad) / DT); L = [0.0] * n
    for i, b in enumerate(bits):
        if b:
            a = int(i * TICK / DT); e = min(n, int(((i + 1) * TICK + LAG_OFF) / DT))
            for j in range(a, e): L[j] = 1.0
    return L
def perceive(L, gamma=2.2):
    out = []
    for i in range(len(L)):
        acc = 0.0
        for j in range(min(i + 1, len(_h))):
            if L[i - j]: acc += _h[j]
        out.append(acc ** (1 / gamma))
    return out
def spark(P, step=0.01):
    ramp = ' ▁▂▃▄▅▆▇█'; k = int(step / DT)
    return ''.join(ramp[min(8, int(P[i] * 8.999))] for i in range(0, len(P), k))
def ripple(P, t0, t1):
    """total upward movement of perceived brightness in [t0,t1): 0 for a clean monotonic fade"""
    a, b = int(t0 / DT), min(len(P), int(t1 / DT))
    return sum(max(0.0, P[i + 1] - P[i]) for i in range(a, b - 1))
