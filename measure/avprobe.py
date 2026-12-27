"""Capture the output monitor and the webcam microphone together, play a click track, and time each click in both."""
import array, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clicks
SR = 48000
def cap(extra):
    cmd = ['stdbuf', '-o0', 'pw-record', '--raw', '--rate', str(SR), '--channels', '1', '--format', 'f32', '--latency', '20ms'] + extra + ['-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0); os.set_blocking(p.stdout.fileno(), False); return p
def run(monitor_args, wav, mic='alsa_input.usb-046d_081b_00073850-02.mono-fallback', play_args=()):
    streams = {'mon': cap(['-P', '{ stream.capture.sink = true }'] + list(monitor_args)), 'mic': cap(['--target', mic])}
    data = {k: bytearray() for k in streams}; marks = {k: [] for k in streams}
    t0 = time.monotonic(); player = None; t_play = None; end = None
    while True:
        now = time.monotonic()
        for k, p in streams.items():
            try: c = os.read(p.stdout.fileno(), 1 << 20)
            except BlockingIOError: c = None
            if c: data[k].extend(c); marks[k].append((time.monotonic(), len(data[k]) // 4))
        if player is None and now - t0 > 1.2:
            t_play = time.monotonic(); player = subprocess.Popen(['pw-play'] + list(play_args) + [wav], stderr=subprocess.DEVNULL)
        if player is not None and end is None and player.poll() is not None: end = now + 0.6
        if end and now > end: break
        time.sleep(0.0005)
    for p in streams.values(): p.terminate()
    out = {}
    for k in streams:
        x = array.array('f'); x.frombytes(bytes(data[k][:len(data[k]) // 4 * 4]))
        m = [mk for mk in marks[k] if mk[0] - t0 > 0.5]            # arrival time of the END of each chunk vs samples so far
        n = len(m); mt = sum(a for a, b in m) / n; mi = sum(b for a, b in m) / n
        rate = sum((a - mt) * (b - mi) for a, b in m) / sum((a - mt) ** 2 for a, b in m)
        out[k] = (x, lambda i, mt=mt, mi=mi, rate=rate: mt + (i - mi) / rate, rate, m)
    return out, t_play
def onsets(x, tfun, thr_frac=0.35, hp=False):
    if hp: x = [0.0] + [x[i] - x[i - 1] for i in range(1, len(x))]
    env = [abs(v) for v in x]; peak = sorted(env)[-20]; thr = peak * thr_frac; res = []; i = 0; n = len(env)
    while i < n:
        if env[i] > thr: res.append(tfun(i)); i += int(0.2 * SR)
        else: i += 1
    return res, peak
if __name__ == '__main__':
    out, t_play = run([], sys.argv[1])
    mon, pk1 = onsets(out['mon'][0], out['mon'][1]); mic, pk2 = onsets(out['mic'][0], out['mic'][1], 0.4, True)
    print(f'monitor: {len(mon)} clicks (peak {pk1:.3f}, rate {out["mon"][2]:.0f}/s); mic: {len(mic)} clicks (peak {pk2:.5f}, rate {out["mic"][2]:.0f}/s)')
    d = [(b - a) * 1000 for a in mon for b in mic if -0.05 < b - a < 0.2]
    d.sort(); print('mic minus monitor arrival (ms):', ' '.join(f'{v:.1f}' for v in d))
    if d: print(f'median {d[len(d)//2]:.1f} ms, range {d[0]:.1f}..{d[-1]:.1f}')
    print(f'first click in monitor {1000*(mon[0]-t_play):.0f} ms after pw-play was launched (click is 500 ms into the file)')
