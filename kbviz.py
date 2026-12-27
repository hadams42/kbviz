#!/usr/bin/env python3
"""Flash and fade a one-bit keyboard backlight (Scroll Lock LED) in step with the keyboard's own LED tick.

The keyboard applies the LED state once per firmware tick (about 10.28 ms), so the only thing the host controls is
one on/off decision per tick. Brightness is rendered by flash length (short flashes look dimmer) and by error
diffusion on the fade-out, gated so a tail ends cleanly instead of strobing.

    sudo python3 kbviz.py live                       react to whatever is playing on the default audio output
    sudo python3 kbviz.py live --lookahead-ms 80     same, with the music delayed so light and sound coincide
    sudo python3 kbviz.py demo                       play the built-in 16 second pattern

Root is needed for the keyboard's raw HID node. In live mode the audio is captured by pw-record, run as the user
who called sudo.

Look-ahead: without it a flash can only start after the sound has been detected, so it trails the music by a
variable amount (more when a dark gap has to come first). With --lookahead-ms the default output is replaced, for
as long as this runs, by a virtual output that delays the sound. Every flash is then scheduled for the instant its
sound leaves the speakers, and the dark gap before a re-strike falls ahead of the beat instead of after it.
"""
import argparse, array, ctypes, glob, json, math, os, shutil, signal, subprocess, sys, time

TICK = 10.2835e-3            # keyboard LED tick, measured with a rolling-shutter camera
LATCH = 5.7e-3               # mean time from starting a write to the light changing (0.5 to 10.8 ms, phase unknown)
VIDPID = '0003:0000C0F4:000007F5'
RATE = 16000                 # audio analysis sample rate
BLOCK = 165                  # samples per analysis block, about one tick
LOOPBACK_BIAS = 0.022        # first guess: delayed audio reaches the real output this much sooner than the delay setting;
                             # the true figure depends on PipeWire's graph order, so it is measured while running
DELAY_SINK = 'kbviz_delayed'


class Keyboard:
    def __init__(self):
        for h in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
            if f'HID_ID={VIDPID}' in open(h + '/device/uevent').read() and \
               open(h + '/device/report_descriptor', 'rb').read(4) == bytes([5, 1, 9, 6]):
                dp = os.path.realpath(h + '/device'); break
        else: sys.exit('keyboard not found')
        def led(name):
            g = glob.glob(f'{dp}/input/input*/input*::{name}/brightness')
            return int(open(g[0]).read()) if g else 0
        base = led('numlock') | led('capslock') << 1
        self.orig = bytes([0, base | led('scrolllock') << 2])
        self.rep = (bytes([0, base]), bytes([0, base | 4]))
        try: self.fd = os.open('/dev/' + os.path.basename(h), os.O_WRONLY)
        except PermissionError: sys.exit('cannot open the keyboard HID node: run with sudo')
    def set(self, on): os.write(self.fd, self.rep[on])
    def restore(self): os.write(self.fd, self.orig)


class Modulator:
    """Error diffusion on linear light; below the gate the tail is cut so it never thins out into visible strobing."""
    def __init__(self, gate=0.33): self.gate = gate; self.err = 0.0
    def step(self, d):
        if d < self.gate: self.err = 0.0; return 0
        if d > 0.93: self.err = 0.0; return 1
        self.err += d
        if self.err >= 0.5: self.err -= 1.0; return 1
        return 0


class Envelope:
    """Hits become a full flash whose length carries the strength, then an exponential fade; glow is a steady half level.
    If the light is already up when a hit lands, a short dark gap goes first so the new flash reads as a fresh strike.
    While idle (no audio) the light is simply on, like a normal backlight.

    hit() strikes now (the gap, if needed, delays the flash). schedule() books a strike for a future tick, so the
    gap can be placed ahead of it and the flash lands exactly on that tick."""
    def __init__(self, tick=TICK):
        self.tick = tick; self.n = 0; self.gap = 0; self.hold = 0; self.level = 0.0; self.tau = 0.05
        self.glow = 0.0; self.idle = False; self.recent = 0.0; self.age = 99; self.strength = 0.0
        self.pending = []                                  # [tick to flash on, strength, accepted]
    def _strike(self, s):
        self.hold = max(1, round(6 * s))                   # 1..6 ticks: a lone tick reads about 60% bright, 5+ reads full
        self.level = 1.0 if s >= 0.3 else 0.0              # weak hits are a bare spark with no tail
        self.tau = 0.030 + 0.090 * s
        self.age = 0; self.strength = s
    def hit(self, s):
        s = max(0.0, min(1.0, s))
        if s < self.level * 0.8 or self.gap: return False
        self.gap = 3 if self.recent > 0.3 else 0           # 31 ms of dark dips full light to ~0.6 perceived, glow to ~0.4
        self._strike(s)
        return True
    def schedule(self, n_on, s):
        self.pending.append([n_on, max(0.0, min(1.0, s)), False])
    def boost(self, s):
        """The hit that just started turned out louder than it first looked: lengthen it without a new strike."""
        s = max(0.0, min(1.0, s))
        if self.age > 3 or s <= self.strength: return
        self.hold = max(self.hold, max(1, round(6 * s)) - self.age)
        if s >= 0.3: self.level = 1.0
        self.tau = 0.030 + 0.090 * s; self.strength = s
    def step(self):
        if self.pending:
            keep = []
            for h in self.pending:
                lead = h[0] - self.n
                if not h[2] and lead <= 3:                 # decide once, where the gap would have to begin
                    left = self.level * math.exp(-max(0, lead - self.hold) * self.tick / self.tau)   # level when the flash is due
                    if h[1] < left * 0.8 and not self.gap: continue              # drowned by a stronger flash still up
                    h[2] = True
                    if self.recent > 0.3 and lead > 0: self.gap = lead
                if lead <= 0: self.gap = 0; self._strike(h[1])
                else: keep.append(h)
            self.pending = keep
        if self.gap: self.gap -= 1; d = 0.0
        elif self.hold: self.hold -= 1; d = 1.0
        else:
            self.level *= math.exp(-self.tick / self.tau)
            d = 1.0 if self.idle else max(self.level, self.glow)
        self.recent = 0.6 * self.recent + 0.4 * d; self.age += 1; self.n += 1
        return d


class Band:
    """Onset detector for one frequency band: a hit is a jump in level above the band's own recent average.
    update() returns (hit, boost): boost is set when the block after a hit is louder than the hit first looked."""
    def __init__(self, thr_db, refractory, s_lo, s_hi, curve=1.0):
        self.thr = thr_db; self.refractory = refractory; self.s_lo = s_lo; self.s_hi = s_hi; self.curve = curve
        self.avg = -90.0; self.peak = -30.0; self.last = -1e9; self.hit_db = None
    def strength(self, db, rel=None):
        if rel is None: rel = max(0.0, min(1.0, (db - (self.peak - 20)) / 20))
        return self.s_lo + (self.s_hi - self.s_lo) * rel ** self.curve
    def update(self, e, t, dt, rel=None):
        db = 10 * math.log10(e + 1e-12)
        flux = db - max(self.avg, self.peak - 40)          # a sound out of silence counts only by how loud it is
        self.avg += (0.25 if db > self.avg else 0.06) * (db - self.avg)
        self.peak = max(db, self.peak - 1.0 * dt, -45.0)   # running peak, decays 1 dB/s: strengths are relative to the music
        hit = boost = 0.0
        if self.hit_db is not None:
            if db > self.hit_db + 2: boost = self.strength(db, rel)
            self.hit_db = None
        elif flux > self.thr and db > -55 and t - self.last > self.refractory:
            self.last = t; self.hit_db = db; hit = self.strength(db, rel)
        return hit, boost


class AudioFollower:
    """Mono 16 kHz samples in, one block at a time. feed() returns (hit strength, boost, sample index of the onset
    within the block); the glow and idle states are attributes."""
    def __init__(self):
        self.a_lo = 1 - math.exp(-2 * math.pi * 150 / RATE)      # bass: two cascaded one-pole low-passes at 150 Hz
        self.a_hi = 1 - math.exp(-2 * math.pi * 2500 / RATE)     # treble: what is left above a 2.5 kHz low-pass
        self.l1 = self.l2 = self.m1 = 0.0
        self.low = Band(4.0, 0.12, 0.3, 1.0)        # kicks and bass notes: long flashes with fades
        self.mid = Band(6.0, 0.12, 0.15, 0.8)       # snares, chords, vocals
        self.high = Band(7.0, 0.15, 0.1, 0.28)      # hats and cymbals: sparks
        self.t = 0.0; self.last_hit = -1e9; self.hits = []
        self.slow = -90.0; self.tpeak = -30.0; self.fpeak = -30.0; self.quiet = 1e9
        self.glow = False; self.idle = True; self.level_db = -120.0
    def feed(self, x):
        n = len(x); dt = n / RATE; self.t += dt
        a, b = self.a_lo, self.a_hi; l1, l2, m1 = self.l1, self.l2, self.m1
        el = em = eh = 0.0
        for v in x:
            v *= 3.0517578125e-05
            l1 += a * (v - l1); l2 += a * (l1 - l2); m1 += b * (v - m1)
            h = v - m1; m = m1 - l2
            el += l2 * l2; em += m * m; eh += h * h
        self.l1, self.l2, self.m1 = l1, l2, m1
        el /= n; em /= n; eh /= n
        tot = 10 * math.log10(el + em + eh + 1e-12); self.level_db = tot
        self.fpeak = max(tot, self.fpeak - 1.0 * dt, -45.0)
        loudness = max(0.0, min(1.0, (tot - (self.fpeak - 20)) / 20))      # mid-band hits are rated by overall loudness
        res = (self.low.update(el, self.t, dt), self.mid.update(em, self.t, dt, loudness), self.high.update(eh, self.t, dt))
        s = max(r[0] for r in res); boost = max(r[1] for r in res)
        if s and self.t - self.last_hit < 0.09: s = 0.0            # never more than about 11 flashes a second
        idx = 0
        if s:                                                       # where in the block the sound starts
            thr = 0.3 * max(max(x), -min(x))
            idx = next((i for i, v in enumerate(x) if v > thr or v < -thr), 0)
        # idle: three seconds of silence hands the light back as a plain backlight
        self.quiet = self.quiet + dt if tot < -60 else 0.0
        self.idle = self.quiet > 3.0
        # glow: loud but not percussive (pads, held notes) gets a steady half level instead of darkness
        self.slow += (dt / 0.4) * (tot - self.slow)
        self.tpeak = max(self.slow, self.tpeak - 1.0 * dt, -45.0)
        if s: self.last_hit = self.t; self.hits.append(self.t)
        self.hits = [h for h in self.hits if self.t - h < 1.5]
        if self.glow: self.glow = self.slow > self.tpeak - 16 and len(self.hits) < 3
        else: self.glow = self.slow > self.tpeak - 12 and self.t - self.last_hit > 0.8 and len(self.hits) < 3
        return s, boost, idx


def wait_until(t):
    while True:
        d = t - time.monotonic()
        if d <= 0: return
        if d > 0.0004: time.sleep(d - 0.0003)


def run(source, tick=TICK, log=None, report=False):
    """source(n, t, t_abs) is called shortly before each tick with the tick number, the time since start and the
    absolute (monotonic) time the tick will be written; it returns the Envelope to sample, or None to stop."""
    kb = Keyboard(); mod = Modulator(); bits = []; cur = None; late = 0; worst = 0.0; writes = 0
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try: os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(5))
    except OSError: pass
    t0 = time.monotonic() + 0.05
    try:
        n = 0
        while True:
            wait_until(t0 + n * tick - 0.0035)             # decide as late as possible so audio is fresh
            env = source(n, n * tick, t0 + n * tick)
            if env is None: break
            b = mod.step(env.step())
            if log: bits.append(b)
            wait_until(t0 + n * tick)
            if b != cur:
                lt = time.monotonic() - (t0 + n * tick); writes += 1
                if lt > 0.0004: late += 1
                if lt > worst: worst = lt
                kb.set(b); cur = b
            n += 1
    except KeyboardInterrupt:
        pass
    finally:
        kb.restore()
        if report: print(f'{writes} LED writes, {late} started more than 0.4 ms late (worst {worst * 1000:.2f} ms)', file=sys.stderr)
        if log:
            with open(log, 'w') as f: f.write(f'{t0:.6f} {tick:.9f}\n' + ''.join(map(str, bits)) + '\n')


def demo_source(tick):
    ev = [(0.3 + 0.5 * i, s) for i, s in enumerate((0.15, 0.3, 0.45, 0.6, 0.7, 0.8, 0.9, 1.0))]      # strength scale
    for bar in range(4):                                                                                # 120 BPM groove
        b0 = 4.8 + bar * 2.0
        ev += [(b0, 1.0), (b0 + 0.5, 0.7), (b0 + 1.0, 1.0), (b0 + 1.5, 0.7)]
        ev += [(b0 + 0.25 + 0.5 * i, 0.2) for i in range(4)]
        if bar == 3: ev += [(b0 + 1.625, 0.5), (b0 + 1.75, 0.6), (b0 + 1.875, 0.8)]
    glow = (13.2, 16.2)                                                                                 # sustained glow with accents
    ev += [(13.7 + 0.5 * i, 0.9) for i in range(5)]
    ev.sort(); env = Envelope(tick); i = 0
    def source(n, t, t_abs):
        nonlocal i
        if t > 16.6: return None
        while i < len(ev) and ev[i][0] <= t: env.hit(ev[i][1]); i += 1
        env.glow = 0.5 if glow[0] <= t < glow[1] else 0.0
        return env
    return source


def _die_with_parent():
    ctypes.CDLL(None).prctl(1, signal.SIGTERM)             # PR_SET_PDEATHSIG: helpers never outlive this process


def as_user():
    """Popen arguments that run a helper in the audio session of the user who called sudo."""
    kw = dict(preexec_fn=_die_with_parent)
    if os.geteuid() == 0:
        uid = int(os.environ.get('SUDO_UID', 0)); gid = int(os.environ.get('SUDO_GID', 0))
        if not uid: sys.exit('live mode needs the audio session of a normal user: run it with sudo, or pipe audio in with --stdin')
        env = {k: v for k, v in os.environ.items() if not k.startswith('SUDO_')}
        env['XDG_RUNTIME_DIR'] = f'/run/user/{uid}'; env['HOME'] = os.path.expanduser(f'~{os.environ.get("SUDO_USER", "")}')
        kw.update(user=uid, group=gid, extra_groups=[], env=env)
    return kw


def user_out(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, **as_user()).stdout


def open_capture(target, name='kbviz'):
    """Start pw-record on the monitor of the default (or named) output."""
    cmd = ['pw-record', '--raw', '--rate', str(RATE), '--channels', '1', '--format', 's16', '--latency', '20ms',
           '-P', '{ stream.capture.sink = true node.name = %s media.name = "keyboard visualizer" }' % name]
    if target: cmd += ['--target', target]
    cmd.append('-')
    # pw-record block-buffers stdout: at this data rate that is 128 ms bursts. Unbuffered, audio arrives every ~11 ms.
    if shutil.which('stdbuf'): cmd = ['stdbuf', '-o0'] + cmd
    else: print('stdbuf not found: audio will arrive in 128 ms bursts and the light will lag', file=sys.stderr)
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, **as_user())


def find_sinks():
    """(id, name, description) of every audio sink."""
    out = []
    for o in json.loads(user_out(['pw-dump']) or '[]'):
        p = o.get('info', {}).get('props', {})
        if o.get('type') == 'PipeWire:Interface:Node' and p.get('media.class') == 'Audio/Sink':
            out.append((o['id'], p.get('node.name', ''), p.get('node.description', '')))
    return out


def start_delay(delay_s):
    """Insert a virtual output that plays into the current default output after delay_s, and make it the default.
    Returns what stop_delay() needs to undo it."""
    info = user_out(['wpctl', 'inspect', '@DEFAULT_AUDIO_SINK@'])
    name = next((l.split('"')[1] for l in info.splitlines() if 'node.name' in l and '"' in l), None)
    sinks = find_sinks(); old = next((s for s in sinks if s[1] == name), None)
    if not old: sys.exit('could not identify the default audio output')
    if name == DELAY_SINK: sys.exit('the delayed output from another kbviz run is still the default; stop that run first')
    desc = old[2].replace('"', '') or 'output'
    proc = subprocess.Popen(
        ['pw-loopback', '-n', 'kbviz-delay', '--delay', f'{delay_s:.4f}', '-P', name,
         '--capture-props', '{ media.class = Audio/Sink node.name = %s node.description = "%s (delayed for keyboard lights)" }' % (DELAY_SINK, desc),
         '--playback-props', '{ node.name = %s.out }' % DELAY_SINK],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **as_user())
    for _ in range(40):
        time.sleep(0.1)
        new = next((s for s in find_sinks() if s[1] == DELAY_SINK), None)
        if new: break
    else:
        proc.terminate(); sys.exit('the delayed output did not appear')
    user_out(['wpctl', 'set-default', str(new[0])])
    return proc, old[0], name


def stop_delay(state):
    proc, old_id, _ = state
    if DELAY_SINK in user_out(['wpctl', 'inspect', '@DEFAULT_AUDIO_SINK@']):       # leave it alone if the user picked another output meanwhile
        user_out(['wpctl', 'set-default', str(old_id)])    # hand playback back first, then remove the virtual output
        time.sleep(0.2)
    proc.terminate()


class Stream:
    """One captured audio stream: blocks of samples plus a clock that says when each sample reached this program."""
    def __init__(self, proc_or_fd):
        self.proc = proc_or_fd if hasattr(proc_or_fd, 'stdout') else None
        self.fd = self.proc.stdout.fileno() if self.proc else proc_or_fd
        os.set_blocking(self.fd, False)
        self.buf = bytearray(); self.got = 0; self.pos = 0; self.clock = []; self.base = 0.0; self.eof = False
    def read(self):
        try: chunk = os.read(self.fd, 1 << 16)
        except BlockingIOError: chunk = None
        if chunk == b'': self.eof = True
        if chunk:
            self.buf.extend(chunk); self.got += len(chunk)
            # read time minus audio received so far: the smallest recent value is the true arrival clock
            self.clock.append(time.monotonic() - self.got / 2 / RATE)
            if len(self.clock) > 64: del self.clock[0]
        nb = BLOCK * 2
        if len(self.buf) > 8 * nb:                         # fell behind: keep only the newest audio
            drop = (len(self.buf) - 8 * nb) // 2 * 2; del self.buf[:drop]; self.pos += drop // 2
        self.base = min(self.clock) if self.clock else time.monotonic()
    def blocks(self, limit=3):
        """Yield (samples, arrival time of the block's first sample); at most `limit` per tick keeps the write on time."""
        nb = BLOCK * 2
        for _ in range(limit):
            if len(self.buf) < nb: return
            x = array.array('h'); x.frombytes(bytes(self.buf[:nb])); del self.buf[:nb]
            t = self.base + self.pos / RATE; self.pos += BLOCK
            yield x, t
    def close(self):
        if self.proc: self.proc.terminate()


def live_source(args, tick, target, look, ref_target=None, guess=0.0):
    """look: seconds from a sound reaching this program to its flash. With ref_target (the real output behind the
    delay), look is measured instead: the same onsets are timed in the delayed audio, and the speakers' own latency
    is added."""
    main = Stream(sys.stdin.fileno() if args.stdin else open_capture(target))
    ref = Stream(open_capture(ref_target, 'kbviz-ref')) if ref_target else None
    out_lat = args.output_latency_ms / 1000
    fol = AudioFollower(); reffol = AudioFollower() if ref else None; env = Envelope(tick)
    stat = {'hits': 0, 'next': 1.0, 'blocks': 0, 'peak': -120.0, 'rushed': 0}
    early = []          # onset times seen in the undelayed audio, waiting to be matched in the delayed audio
    delays = []         # recent measurements of the delay between the two
    cal = {'look': look, 'delay': guess}
    pend = None         # look-ahead: a hit held back one block so a louder second reading can be folded in
    def commit(p, n, t_abs):
        # light the keyboard when the sound of this onset leaves the speakers
        n_on = round((p[0] + cal['look'] - LATCH - (t_abs - n * tick)) / tick)
        if n_on < n + 3: stat['rushed'] += 1               # detected too late for a full gap ahead of the beat
        env.schedule(max(n_on, n), p[1]); stat['hits'] += 1
    def source(n, t, t_abs):
        nonlocal pend
        main.read()
        if main.eof:
            print('audio capture ended', file=sys.stderr); return None
        best = boost = 0.0
        for x, t_blk in main.blocks():
            h, b, idx = fol.feed(x); stat['blocks'] += 1
            if fol.level_db > stat['peak']: stat['peak'] = fol.level_db
            if look:
                if pend:
                    if b > pend[1]: pend[1] = b
                    commit(pend, n, t_abs); pend = None
                if h:
                    pend = [t_blk + idx / RATE, h, n]
                    if ref: early.append(pend[0]); del early[:-12]
            else:
                best = max(best, h); boost = max(boost, b)
        if look:
            if pend and n - pend[2] >= 2: commit(pend, n, t_abs); pend = None
        elif best:
            if env.hit(max(best, boost)): stat['hits'] += 1
        elif boost: env.boost(boost)
        if ref:
            ref.read()
            for x, t_blk in ref.blocks(2):
                h, b, idx = reffol.feed(x)
                if not h: continue
                t_late = t_blk + idx / RATE; tol = 0.008 if len(delays) >= 5 else 0.03
                m = [t_late - e for e in early if abs(t_late - e - cal['delay']) < tol]
                if m:
                    delays.append(min(m, key=lambda d: abs(d - cal['delay']))); del delays[:-25]
                    cal['delay'] = sorted(delays)[len(delays) // 2]
                    cal['look'] = cal['delay'] + out_lat
        env.glow = 0.5 if (fol.glow and not args.no_glow) else 0.0
        env.idle = fol.idle and not args.dark_when_silent
        if args.verbose and t >= stat['next']:
            state = 'idle' if fol.idle else 'glow' if fol.glow else 'active'
            extra = f'  rushed {stat["rushed"]}' if look else ''
            if ref: extra += f'  music delay {cal["delay"] * 1000:.1f} ms ({len(delays)} measurements)'
            print(f'{t:7.1f}s  peak level {stat["peak"]:6.1f} dB  hits/s {stat["hits"]:2d}  audio blocks/s {stat["blocks"]:3d}  {state}{extra}', file=sys.stderr, flush=True)
            stat['hits'] = stat['blocks'] = stat['rushed'] = 0; stat['peak'] = -120.0; stat['next'] += 1.0
        if args.seconds and t >= args.seconds: return None
        return env
    def close():
        main.close()
        if ref: ref.close()
    return source, close


def main():
    ap = argparse.ArgumentParser(description='Keyboard backlight visualizer for a one-bit Scroll Lock backlight.')
    ap.add_argument('mode', nargs='?', default='demo', choices=('demo', 'live'))
    ap.add_argument('--tick-ms', type=float, default=TICK * 1000, help='keyboard LED tick period (default %(default).4f)')
    ap.add_argument('--log', help='write the rendered on/off sequence to this file')
    ap.add_argument('--lookahead-ms', type=float, default=0, help='live: flash this long after a sound is detected, and delay the '
                    'music to match (80 gives room for the dark gap ahead of each beat; 0 = no delay, flashes trail the sound)')
    ap.add_argument('--output-latency-ms', type=float, default=20, help='live: time from a sound reaching this program to it '
                    'leaving the speakers, without added delay (default %(default)s, measured on the laptop speakers at the 512-sample '
                    'buffer this program asks PipeWire for; raise it if the light is early, lower it if the light is late)')
    ap.add_argument('--target', help='live: PipeWire sink to follow instead of the default output (not with --lookahead-ms)')
    ap.add_argument('--stdin', action='store_true', help='live: read raw mono s16 16 kHz audio from stdin instead of running pw-record')
    ap.add_argument('--no-glow', action='store_true', help='live: stay dark during loud passages without beats')
    ap.add_argument('--dark-when-silent', action='store_true', help='live: keep the backlight off during silence instead of steady on')
    ap.add_argument('--seconds', type=float, default=0, help='live: stop after this many seconds')
    ap.add_argument('-v', '--verbose', action='store_true', help='live: print level and hit counts once a second')
    args = ap.parse_args()
    tick = args.tick_ms / 1000
    if args.mode == 'demo':
        run(demo_source(tick), tick, args.log)
        return
    look = args.lookahead_ms / 1000; target = args.target; delay = None; ref = None; guess = 0.0
    if look:
        extra = look - args.output_latency_ms / 1000
        if extra > 0.001 and not args.stdin and not args.target:
            delay = start_delay(extra + LOOPBACK_BIAS); target = DELAY_SINK; ref = delay[2]; guess = extra
        else:
            look = max(look, args.output_latency_ms / 1000)        # the output is slow enough already: only the light waits
    try:
        source, close = live_source(args, tick, target, look, ref, guess)   # capture starts before realtime priority is taken
        try: run(source, tick, args.log, args.verbose)
        finally: close()
    finally:
        if delay: stop_delay(delay)


if __name__ == '__main__':
    main()
