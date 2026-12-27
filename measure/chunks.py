import os, subprocess, sys, time
def probe(name, cmd, bytes_per_s):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    fd = p.stdout.fileno(); os.set_blocking(fd, False); t0 = time.monotonic(); ev = []
    while time.monotonic() - t0 < 4.0:
        try: c = os.read(fd, 1 << 20)
        except BlockingIOError: c = None
        if c: ev.append((time.monotonic() - t0, len(c)))
        time.sleep(0.001)
    p.terminate(); p.wait()
    ev = [e for e in ev if e[0] > 1.0]
    if len(ev) < 3: print(f'{name}: only {len(ev)} chunks'); return
    gaps = sorted((b[0] - a[0]) * 1000 for a, b in zip(ev, ev[1:])); sizes = sorted(e[1] for e in ev)
    tot = sum(e[1] for e in ev[1:]) / (ev[-1][0] - ev[0][0])
    print(f'{name}: {len(ev)} chunks in 3 s; gap median {gaps[len(gaps)//2]:.1f} ms (max {gaps[-1]:.1f}); chunk median {sizes[len(sizes)//2]} bytes = {sizes[len(sizes)//2]/bytes_per_s*1000:.1f} ms of audio; rate {tot/bytes_per_s*100:.0f}% of real time')
P = ['-P', '{ stream.capture.sink = true }']
base16 = ['pw-record', '--raw', '--rate', '16000', '--channels', '1', '--format', 's16', '--latency', '20ms'] + P + ['-']
base48 = ['pw-record', '--raw', '--rate', '48000', '--channels', '2', '--format', 's16', '--latency', '20ms'] + P + ['-']
probe('16 kHz mono          ', base16, 32000)
probe('16 kHz mono, stdbuf  ', ['stdbuf', '-o0'] + base16, 32000)
probe('48 kHz stereo        ', base48, 192000)
probe('48 kHz stereo, 10ms  ', [a if a != '20ms' else '10ms' for a in base48], 192000)
