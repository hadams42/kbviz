"""Which hit wins: a 26 s stream of onset pairs for the selection rules, with the truth list.

    python3 trials.py <measure folder> <prefix>     writes <prefix>.s16 (16 kHz mono) and <prefix>.trials.json

Sections: hat then snare in silence at several gaps; hat then kick; snare then hat (the weaker one second);
the same after a kick whose light is still up; and over a held chord, where the backlight glows.
"""
import array, json, sys
S = sys.argv[1]; prefix = sys.argv[2]; sys.path.insert(0, S)
import synth
SR = synth.SR; N = 26 * SR; y = [0.0] * N; truth = []
def add(t, sig, name=None, trial=None):
    i0 = int(t * SR)
    for i, v in enumerate(sig):
        if i0 + i < N: y[i0 + i] += v
    if name: truth.append({'t': round(t, 4), 'name': name, 'trial': trial})
K, Sn, Ht, SnL = synth.kick(), synth.snare(), synth.hat(), synth.snare(0.8)
for b in range(4):                                         # warm-up so the detector has its levels
    t = 0.5 + b * 0.5
    add(t, K if b % 2 == 0 else Sn, 'kick' if b % 2 == 0 else 'snare', 'warm-up'); add(t + 0.25, Ht, 'hat', 'warm-up')
T = 3.0
def pair(a, an, b, bn, gap, label, before=None):
    global T
    if before: add(T - 0.18, before, 'kick', label)
    add(T, a, an, label); add(T + gap / 1000, b, bn, label); T += 1.0
for gap in (0, 10, 20, 40, 60, 80, 100): pair(Ht, 'hat', Sn, 'snare', gap, f'hat, snare +{gap} ms')
for gap in (0, 10, 20): pair(Ht, 'hat', K, 'kick', gap, f'hat, kick +{gap} ms')
for gap in (20, 40, 60, 80): pair(Sn, 'snare', Ht, 'hat', gap, f'snare, hat +{gap} ms')
for gap in (40, 80): pair(Ht, 'hat', Sn, 'snare', gap, f'kick 180 ms before; hat, snare +{gap} ms', K)
add(19.0, synth.pad(6.5, 0.35), 'chord starts', 'chord')
T = 21.0
for gap in (40, 60, 80, 80): pair(Ht, 'hat', SnL, 'snare', gap, f'over the chord at {T:.0f} s: hat, snare +{gap} ms')
x = array.array('h', (int(max(-32767, min(32767, (y[i] + y[i + 1] + y[i + 2]) / 3 * 32767))) for i in range(0, N - 2, 3)))
open(prefix + '.s16', 'wb').write(x.tobytes())
json.dump(sorted(truth, key=lambda e: e['t']), open(prefix + '.trials.json', 'w'), indent=0)
print(f'wrote {prefix}.s16 ({len(x) / 16000:.1f} s) and {prefix}.trials.json ({len(truth)} sounds)')
