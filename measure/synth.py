"""Synthetic 20 s test track: silence, a 120 BPM drum pattern, a pad with no drums, kicks over the pad, silence."""
import math, random, struct, sys, wave
SR = 48000; random.seed(7)
N = 20 * SR; y = [0.0] * N
def add(t0, sig):
    i0 = int(t0 * SR)
    for i, v in enumerate(sig):
        if i0 + i < N: y[i0 + i] += v
def kick(amp=0.8):
    out = []; ph = 0.0
    for i in range(int(0.22 * SR)):
        t = i / SR; f = 50 + 100 * math.exp(-t / 0.03); ph += 2 * math.pi * f / SR
        out.append(amp * math.sin(ph) * math.exp(-t / 0.08))
    return out
def snare(amp=0.5):
    return [amp * (random.uniform(-1, 1) * 0.8 + 0.3 * math.sin(2 * math.pi * 185 * i / SR)) * math.exp(-(i / SR) / 0.05) for i in range(int(0.16 * SR))]
def hat(amp=0.3):
    out = []; prev = 0.0
    for i in range(int(0.05 * SR)):
        w = random.uniform(-1, 1); out.append(amp * (w - prev) * 0.7 * math.exp(-(i / SR) / 0.012)); prev = w
    return out
def pad(dur, amp):
    out = []
    for i in range(int(dur * SR)):
        t = i / SR; env = min(1.0, t / 0.3, (dur - t) / 0.3)
        out.append(amp * env * (math.sin(2 * math.pi * 220 * t) + math.sin(2 * math.pi * 277.2 * t) + math.sin(2 * math.pi * 329.6 * t)) / 3)
    return out
expected = []
K, Sn, Ht = kick(), snare(), hat()
for beat in range(16):                      # 2.0 .. 10.0 s
    t = 2.0 + beat * 0.5
    if beat % 2 == 0: add(t, K); expected.append((t, 'kick'))
    else: add(t, Sn); expected.append((t, 'snare'))
    add(t + 0.25, Ht); expected.append((t + 0.25, 'hat'))
add(10.0, pad(6.0, 0.35)); expected.append((10.0, 'pad starts'))
for i in range(4):                          # 14.0 .. 15.5 s kicks over the pad
    add(14.0 + 0.5 * i, K); expected.append((14.0 + 0.5 * i, 'kick'))
if __name__ == '__main__':
    with wave.open(sys.argv[1], 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(b''.join(struct.pack('<hh', *(2 * [max(-32767, min(32767, int(v * 32767)))])) for v in y))
    print('wrote', sys.argv[1])
