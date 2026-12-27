#!/usr/bin/env python3
"""Flash and fade a one-bit keyboard backlight (Scroll Lock LED) in step with the keyboard's own LED tick.

The keyboard applies the LED state once per firmware tick (about 10.28 ms), so the only thing the host controls is
one on/off decision per tick. Brightness is rendered by flash length (short flashes look dimmer) and by error
diffusion on the fade-out, gated so a tail ends cleanly instead of strobing.

    sudo python3 kbviz.py live                       react to whatever is playing on the default audio output
    sudo python3 kbviz.py live --lookahead-ms 140    same, with the music delayed so light and sound coincide
    sudo python3 kbviz.py demo                       play the built-in 16 second pattern

Root is needed for the keyboard's raw HID node. In live mode the audio is captured by pw-record, run as the user
who called sudo.

--backlight on turns the display over: the backlight rests on, in silence too, and each beat blinks it off for as
long as it would otherwise have been lit (two ticks at least). The timing is the same.
--backlight-after-sunset=LAT,LON does that from sunset to sunrise at a place, with the times worked out here.

Look-ahead: without it a flash can only start after the sound has been detected, so it trails the music by a
variable amount (more when a dark gap has to come first). With --lookahead-ms the default output is replaced, for
as long as this runs, by a virtual output that delays the sound. Every flash is then scheduled for the instant its
sound leaves the speakers, and the dark gap before a re-strike falls ahead of the beat instead of after it.

Which sound gets the flash: flashes are kept at least 90 ms apart. Onsets within 30 ms of each other count as one
event, lit at the first one's time with the larger strength. A later onset inside the 90 ms takes the flash from
the earlier one only if it is clearly stronger and the earlier flash has not fired yet. That needs look-ahead:
140 ms covers the whole 90 ms, 80 ms only about the first 40.

--events FILE writes one JSON line for every detected onset (and what was done with it), every flash, every hit
dropped later, and the audio settings.

Smart mode (--smart, on by default) keeps the response for music. Talking and other sound that is not music leave
the backlight in its resting state. It goes by three things: whether a bass onset is a voice (the mid band is then
much louder than the bass), whether the onsets keep a beat or the sound is continuous, and how sharp an attack is.

kbviz-tray.py puts an on/off switch for live mode in the desktop panel.
"""
import argparse, array, ctypes, glob, json, math, os, shutil, signal, subprocess, sys, time
from operator import mul

TICK = 10.2835e-3            # keyboard LED tick, measured with a rolling-shutter camera
LATCH = 5.7e-3               # mean time from starting a write to the light changing (0.5 to 10.8 ms, phase unknown)
VIDPID = '0003:0000C0F4:000007F5'
RATE = 16000                 # audio analysis sample rate
BLOCK = 165                  # samples per analysis block, about one tick
GATE = 0.33                  # a fade is shown down to this level, then cut
DELAY_SINK = 'kbviz_delayed'
SPACING = 0.09               # flashes are kept this far apart: never more than about 11 a second
MERGE = 0.03                 # onsets closer than this are one event: first one's time, larger strength
STRONGER = 1.3               # a later hit inside the spacing takes the flash only if it is this many times stronger
CAL_QUANTUM = 512            # PipeWire buffer size at which the default speaker latency was measured
# Smart mode: which onsets count as music (AudioFollower._judge). Values from measure/smart.py on speech and music.
VOICE_BAL = -7.0             # a bass onset with the bass band this many dB under the mid band is a voice, not an instrument
VOICE_RISE = -4.0            # ...unless the bass rose this much more than the mid band did (a kick under a held chord)
VOICE_HIGH = -12.0           # ...or the high band is within this many dB of the mid band (a snare; a voiced sound is dull)
VOICE_TAU = 2.0              # s, decay of the count of voice-like bass onsets
SPEECH = 1.5                 # that count taken as speech: about one voiced syllable a second
SPEECH_BAL = -3.0            # during speech a bass onset has to be this bass-heavy to count
BEAT = 0.25                  # regularity of the onsets (0..1) taken as music with a beat
STEADY = 0.12                # share of quiet blocks in 3 s under which the sound is continuous, and so music
SHARP = 10.0                 # outside music a mid or high onset has to rise this many dB within two blocks


def give_to_caller(path):
    """A file written under sudo goes to the user who called it."""
    if os.geteuid() == 0 and os.environ.get('SUDO_UID'):
        os.chown(path, int(os.environ['SUDO_UID']), int(os.environ.get('SUDO_GID', -1)))


class EventLog:
    """--events: one JSON object per line. Records queue in memory and are written about once a second, right after
    an LED write, so the file never sits between a decision and its write. Without a path it does nothing."""
    def __init__(self, path=None):
        self.f = open(path, 'w') if path else None; self.q = []
        if self.f: give_to_caller(path)
    def add(self, ev, **kw):
        if self.f: self.q.append({'ev': ev, **kw})
    def flush(self):
        if self.f and self.q:
            self.f.write(''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in self.q)); self.f.flush(); self.q.clear()
    def close(self):
        if self.f: self.flush(); self.f.close(); self.f = None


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
    def __init__(self, gate=GATE): self.gate = gate; self.err = 0.0
    def step(self, d):
        if d < self.gate: self.err = 0.0; return 0
        if d > 0.93: self.err = 0.0; return 1
        self.err += d
        if self.err >= 0.5: self.err -= 1.0; return 1
        return 0


def sun_day(n, lat, lon):
    """Solar noon on day n at this longitude, as a Unix time, and the seconds from sunrise to that noon: 0 if the
    sun stays down that day, 43200 if it stays up. n counts days from 2000-01-01 12:00 UTC; degrees, north and
    east positive. This is the sunrise equation, good to about a minute: sunrise and sunset are the sun's upper
    edge on a level horizon with standard refraction."""
    j = n - lon / 360                                                  # mean solar noon, in days since that epoch
    m = math.radians((357.5291 + 0.98560028 * j) % 360)                # mean anomaly
    c = 1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    lam = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)   # ecliptic longitude
    noon = 2451545.0 + j + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)
    sd = math.sin(lam) * math.sin(math.radians(23.4397)); cd = math.sqrt(1 - sd * sd)
    phi = math.radians(max(-89.9, min(89.9, lat)))
    x = (math.sin(math.radians(-0.833)) - math.sin(phi) * sd) / (math.cos(phi) * cd)
    half = 0.0 if x >= 1 else 43200.0 if x <= -1 else math.acos(x) / (2 * math.pi) * 86400
    return (noon - 2440587.5) * 86400, half


def sun_state(now, lat, lon):
    """(the sun is down, Unix time of the next sunrise or sunset) at Unix time now. The time is None when there is
    neither within about a day (polar day or night)."""
    n = round(now / 86400 + 2440587.5 - 2451545.0 + lon / 360)        # the solar day whose noon is nearest
    up = []
    for noon, half in (sun_day(k, lat, lon) for k in (n - 1, n, n + 1)):
        if not half: continue
        if up and noon - half - up[-1][1] < 120: up[-1][1] = noon + half     # days without a sunset run into each other
        else: up.append([noon - half, noon + half])
    edges = [t for span in up for t in span if t > now]
    return not any(a <= now < b for a, b in up), min(edges) if edges and min(edges) < now + 100000 else None


class Resting:
    """Whether the backlight rests on: lit between sounds and in silence, with each beat blinking it off. Either
    fixed, or with place = (latitude, longitude) by the sun there: on from sunset to sunrise. check() is called
    before every tick; it is one comparison until the next sunrise or sunset, or ten minutes at most, so a
    changed system clock is picked up."""
    def __init__(self, on=False, place=None, ev=None, say=False):
        self.lit = bool(on); self.place = None if on else place; self.due = 0.0 if self.place else math.inf
        self.ev = ev; self.say = say; self.next = None
    def check(self, n=0, now=None):
        now = time.time() if now is None else now
        if now < self.due: return
        night, nxt = sun_state(now, *self.place)
        first = self.due == 0.0; self.due = min(nxt or math.inf, now + 600)
        if night == self.lit and nxt == self.next and not first: return
        self.lit = night; self.next = nxt
        if self.ev: self.ev.add('rest', n=n, backlight='on' if night else 'off', until=None if nxt is None else round(nxt))
        if self.say:
            till = '' if nxt is None else time.strftime(' until %H:%M', time.localtime(nxt + 30)) + (' (sunrise)' if night else ' (sunset)')
            print(f'backlight rests {"on" if night else "off"}{till}', file=sys.stderr)


class Envelope:
    """Hits become a full flash whose length carries the strength, then an exponential fade; glow is a steady half level.
    If the light is already up when a hit lands, a short dark gap goes first so the new flash reads as a fresh strike.
    While idle (no audio) the light is simply on, like a normal backlight.

    hit() strikes now (the gap, if needed, delays the flash). schedule() books a strike for a future tick, so the
    gap can be placed ahead of it and the flash lands exactly on that tick; replace() hands a booked strike to a
    later hit. After each step(), onset is (hit id, strength, ticks on, dark ticks before) on the tick a flash
    lights up, else None."""
    def __init__(self, tick=TICK, ev=None, lit=False):
        self.tick = tick; self.n = 0; self.gap = 0; self.hold = 0; self.level = 0.0; self.tau = 0.05
        self.rest = lit if isinstance(lit, Resting) else Resting(lit)
        self.glow = 0.0; self.idle = False; self.recent = 0.0; self.age = 99; self.strength = 0.0
        self.pending = []                                  # [tick to flash on, strength, state, hit id]
        self.ev = ev or EventLog(); self.why = ''          # state: booked, set (gap decided), fired, drowned, replaced
        self.fresh = None; self.onset = None; self.dark = 0; self.cur = None
    @property
    def least(self): return 2 if self.rest.lit else 1      # shown inverted, a one-tick dip in a lit backlight is hard to see
    def _strike(self, s, hid=None):
        self.hold = max(self.least, round(6 * s))          # 1..6 ticks: a lone tick reads about 60% bright, 5+ reads full
        self.level = 1.0 if s >= 0.3 else 0.0              # weak hits are a bare spark with no tail
        self.tau = 0.030 + 0.090 * s
        self.age = 0; self.strength = s; self.cur = hid; self.fresh = (hid, s)
    def hit(self, s, hid=None):
        """Strike now. False, with the reason in why, if a dark gap is running or a stronger flash is still up."""
        s = max(0.0, min(1.0, s))
        if self.gap: self.why = 'gap'; return False
        if self.level >= GATE and s < self.level * 0.8: self.why = 'drowned'; return False     # a stronger flash is still lit
        self.gap = 3 if self.recent > 0.3 else 0           # 31 ms of dark dips full light to ~0.6 perceived, glow to ~0.4
        self._strike(s, hid)
        return True
    def schedule(self, n_on, s, hid=None):
        h = [n_on, max(0.0, min(1.0, s)), 'booked', hid]; self.pending.append(h)
        return h
    def replace(self, old, n_on, s, hid=None):
        """Hand a booked strike that has not fired to a later, stronger hit. If the dark gap ahead of the old one
        has begun, it runs on to the new strike: one longer dip instead of two."""
        gapped = old[2] == 'set' and self.gap > 0
        self.pending.remove(old); old[2] = 'replaced'
        h = self.schedule(n_on, s, hid)
        if gapped: h[2] = 'set'; self.gap = max(self.gap, n_on - self.n)
        return h
    def boost(self, s):
        """The hit that just started turned out louder than it first looked: lengthen it without a new strike."""
        s = max(0.0, min(1.0, s))
        if self.age > 3 or s <= self.strength: return
        self.hold = max(self.hold, max(self.least, round(6 * s)) - self.age)
        if s >= 0.3: self.level = 1.0
        self.tau = 0.030 + 0.090 * s; self.strength = s
        self.ev.add('boost', id=self.cur, n=self.n, s=round(s, 3))
    def step(self):
        self.onset = None
        if self.pending:
            keep = []
            for h in self.pending:
                lead = h[0] - self.n
                if h[2] == 'booked' and lead <= 3:         # decide once, where the gap would have to begin
                    left = self.level * math.exp(-max(0, lead - self.hold) * self.tick / self.tau)   # level when the flash is due
                    if left >= GATE and h[1] < left * 0.8 and not self.gap:      # drowned by a stronger flash still lit
                        h[2] = 'drowned'; self.ev.add('drop', id=h[3], n=self.n, why='drowned'); continue
                    h[2] = 'set'
                    if self.recent > 0.3 and lead > 0: self.gap = lead
                if lead <= 0: self.gap = 0; h[2] = 'fired'; self._strike(h[1], h[3])
                else: keep.append(h)
            self.pending = keep
        if self.gap: self.gap -= 1; self.dark += 1; d = 0.0
        elif self.hold:
            if self.fresh: self.onset = self.fresh + (self.hold, self.dark); self.fresh = None
            self.hold -= 1; self.dark = 0; d = 1.0
        else:
            self.level *= math.exp(-self.tick / self.tau); self.dark = 0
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


class Regularity:
    """How periodic the onsets of the last 4 s are, 0..1. add() takes one block's onset strength. The value is the
    autocorrelation of that envelope at the best period between 0.2 and 0.75 s, counting for each period the weaker
    of its values at one and at two periods, so that two stray bangs do not pass for a beat. One sweep over the
    periods takes about 0.7 s, two lags a block, to keep each block cheap."""
    N = 388; L0 = 19; L1 = 146
    def __init__(self):
        self.buf = [0.0] * self.N; self.i = 0; self.a = self.b = 0.0; self.y = None; self.d = 0.0; self.lag = 0; self.r = {}
        self.value = 0.0
    def add(self, v):
        self.buf[self.i] = (v + self.a + self.b) / 3; self.b = self.a; self.a = v      # three-block average: a beat may wobble by a block
        self.i = (self.i + 1) % self.N
        if self.y is None:                                 # start a sweep on a copy of the window
            x = self.buf[self.i:] + self.buf[:self.i]; m = sum(x) / self.N
            self.y = [u - m for u in x]; self.d = sum(map(mul, self.y, self.y)); self.lag = self.L0; self.r = {}
            if self.d < 1e-6: self.value = 0.0; self.y = None
            return
        for _ in range(2):
            l = self.lag; self.r[l] = sum(map(mul, self.y[l:], self.y)) / self.d; self.lag += 1
            if self.lag > self.L1:
                self.value = max(min(self.r[k], self.r[2 * k]) for k in range(self.L0, self.L1 // 2 + 1)); self.y = None
                break


class AudioFollower:
    """Mono 16 kHz samples in, one block at a time. feed() returns (hit strength, boost, sample index of the onset
    within the block); the glow and idle states are attributes. A hit inside the 90 ms spacing of the last one is
    not returned: its strength is left in spaced (with since, the time from the last hit), and the caller may
    still flash it and say so with take().

    smart: only music gets a response. kind says what the sound is taken for: 'music' (the onsets keep a beat, or
    the sound is continuous), 'speech' (voice-like bass onsets about once a second or more) or 'unknown'.
    - A bass onset where the mid band is much louder than the bass, and the high band much weaker than the mid
      band, is a voice and never counts. If the next block shows the bass after all (a kick whose click came
      first) it counts one block late, and feed() gives its onset as a negative sample index.
    - During speech nothing else counts either, except a clearly bass-heavy onset, and the light rests (idle).
    - While the kind is unknown, mid and high onsets need a sharp attack; three seconds without a hit is idle.
    - Glow is kept for music.
    ignored lists what was turned down in the last block as (band, strength, why). raw is the strength of the
    strongest onset before any of this (raw_idx its sample index), for timing the audio delay."""
    def __init__(self, smart=True):
        self.a_lo = 1 - math.exp(-2 * math.pi * 150 / RATE)      # bass: two cascaded one-pole low-passes at 150 Hz
        self.a_hi = 1 - math.exp(-2 * math.pi * 2500 / RATE)     # treble: what is left above a 2.5 kHz low-pass
        self.l1 = self.l2 = self.m1 = 0.0
        self.low = Band(4.0, 0.12, 0.3, 1.0)        # kicks and bass notes: long flashes with fades
        self.mid = Band(6.0, 0.12, 0.15, 0.8)       # snares, chords, vocals
        self.high = Band(7.0, 0.15, 0.1, 0.28)      # hats and cymbals: sparks
        self.t = 0.0; self.last_hit = -1e9; self.hits = []
        self.slow = -90.0; self.tpeak = -30.0; self.fpeak = -30.0; self.quiet = 1e9
        self.glow = False; self.idle = True; self.level_db = -120.0
        self.spaced = 0.0; self.since = 0.0; self.band = None
        self.smart = smart; self.kind = 'unknown' if smart else None; self.ignored = []; self.raw = 0.0; self.raw_idx = 0
        self.voice = 0.0; self.vk = math.exp(-(BLOCK / RATE) / VOICE_TAU); self.beat = Regularity()
        self.qbuf = bytearray(round(3.0 * RATE / BLOCK)); self.qi = 0; self.qsum = 0; self.qfill = 0
        self.db1 = self.db2 = (-120.0, -120.0, -120.0)     # band levels one and two blocks back
        self.held = None; self.held_idx = 0; self.kept = [True, True, True]
    def _judge(self, res, db, tot):
        """Smart mode: turn down the onsets in res that are not music. Returns 'hold' when a bass onset is kept back
        for one block, 'late' when the one kept back counts after all, else None."""
        q = tot < self.fpeak - 20
        self.qsum += q - self.qbuf[self.qi]; self.qbuf[self.qi] = q; self.qi = (self.qi + 1) % len(self.qbuf)
        if self.qfill < len(self.qbuf): self.qfill += 1
        self.beat.add(sum(min(30.0, max(0.0, db[b] - self.db1[b])) for b in range(3) if db[b] > -55))
        self.voice *= self.vk
        kind = 'music' if self.beat.value >= BEAT else 'speech' if self.voice >= SPEECH else \
            'music' if self.qsum <= STEADY * self.qfill else 'unknown'
        self.kind = kind; self.ignored = []; verdict = None
        low = res[0]; bal = db[0] - db[1]
        if self.held is not None:                          # the bass onset of the last block looked like a voice
            s0 = self.held; self.held = None
            if bal >= VOICE_BAL: low[0] = max(s0, low[1]); verdict = 'late'       # the bass came up behind the click: an instrument
            else: self.voice += 1.0; self.ignored.append(('low', s0, 'voice'))
            low[1] = 0.0
        elif low[0] and bal < VOICE_BAL and db[2] - db[1] < VOICE_HIGH and (db[1] - self.db2[1]) - (db[0] - self.db2[0]) > VOICE_RISE:
            self.held = low[0]; low[0] = 0.0; verdict = 'hold'
        for b, name in enumerate(('low', 'mid', 'high')):
            r = res[b]
            if r[0]:
                why = None
                if kind == 'speech': why = 'speech' if b or bal < SPEECH_BAL else None
                elif kind == 'unknown' and b and db[b] - self.db2[b] < SHARP: why = 'soft'
                self.kept[b] = why is None
                if why: self.ignored.append((name, r[0], why)); r[0] = 0.0
            elif r[1] and not self.kept[b]: r[1] = 0.0      # no boost for an onset that was turned down
        if verdict == 'hold': self.kept[0] = False
        self.db2 = self.db1; self.db1 = db
        return verdict
    def take(self, t, instead):
        """The caller flashes a spaced hit (detected at follower time t) after all: instead of the last hit, or
        because that one never lit up."""
        self.last_hit = t
        if instead and self.hits: self.hits[-1] = t
        else: self.hits.append(t)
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
        res = [list(self.low.update(el, self.t, dt)), list(self.mid.update(em, self.t, dt, loudness)), list(self.high.update(eh, self.t, dt))]
        self.raw = max(r[0] for r in res); verdict = None
        if self.smart:
            verdict = self._judge(res, (10 * math.log10(el + 1e-12), 10 * math.log10(em + 1e-12), 10 * math.log10(eh + 1e-12)), tot)
        s = max(r[0] for r in res); boost = max(r[1] for r in res)
        self.band = ('low', 'mid', 'high')[max(range(3), key=lambda i: res[i][0])] if s else None
        self.spaced = 0.0; self.since = self.t - self.last_hit
        if s and self.since < SPACING: self.spaced, s = s, 0.0      # never more than about 11 flashes a second
        idx = 0
        if self.raw or s or self.spaced:                            # where in the block the sound starts
            thr = 0.3 * max(max(x), -min(x))
            idx = next((i for i, v in enumerate(x) if v > thr or v < -thr), 0)
        self.raw_idx = idx
        if verdict == 'hold': self.held_idx = idx
        elif verdict == 'late' and self.band == 'low': idx = self.held_idx - n     # it began in the block before this one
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
        if self.smart:
            if self.kind != 'music': self.glow = False
            if self.kind == 'speech' or (self.kind == 'unknown' and self.t - self.last_hit > 3.0): self.idle = True
        return s, boost, idx


def wait_until(t):
    while True:
        d = t - time.monotonic()
        if d <= 0: return
        if d > 0.0004: time.sleep(d - 0.0003)


def run(source, tick=TICK, log=None, report=False, ev=None, kb=None, lit=False):
    """source(n, t, t_abs) is called shortly before each tick with the tick number, the time since start and the
    absolute (monotonic) time the tick will be written; it returns the Envelope to sample, or None to stop.
    lit: the backlight rests on, and what would be light is shown as dark. True, False or a Resting."""
    kb = kb or Keyboard(); mod = Modulator(); bits = []; cur = None; late = 0; worst = 0.0; writes = 0; n = 0
    ev = ev or EventLog(); rest = lit if isinstance(lit, Resting) else Resting(lit)
    try: os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(5))
    except OSError: pass
    t0 = time.monotonic() + 0.05
    ev.add('clock', t0=round(t0, 6), tick=tick)            # tick n is written at t0 + n * tick (monotonic clock)
    try:
        while True:
            wait_until(t0 + n * tick - 0.0035)             # decide as late as possible so audio is fresh
            rest.check(n)                                  # sunset or sunrise may turn the resting state over
            env = source(n, n * tick, t0 + n * tick)
            if env is None: break
            b = mod.step(env.step())
            if rest.lit: b = 1 - b
            if log: bits.append(b)
            wait_until(t0 + n * tick)
            lt = took = None
            if b != cur:
                ts = time.monotonic(); lt = ts - (t0 + n * tick); writes += 1
                if lt > 0.0004: late += 1
                if lt > worst: worst = lt
                kb.set(b); cur = b
                took = time.monotonic() - ts
            if ev.f:
                o = env.onset                              # a flash lights up on this tick
                if o: ev.add('flash', id=o[0], n=n, t=round(t0 + n * tick, 6), s=round(o[1], 3), on_ticks=o[2], dark_ticks=o[3],
                             late_us=None if lt is None else round(lt * 1e6), write_us=None if took is None else round(took * 1e6))
                if n % 97 == 96: ev.flush()
            n += 1
    except KeyboardInterrupt:
        pass
    finally:
        kb.restore()
        if report: print(f'{writes} LED writes, {late} started more than 0.4 ms late (worst {worst * 1000:.2f} ms)', file=sys.stderr)
        ev.add('end', n=n, writes=writes, late=late, worst_us=round(worst * 1e6)); ev.flush()
        if log:
            with open(log, 'w') as f: f.write(f'{t0:.6f} {tick:.9f}\n' + ''.join(map(str, bits)) + '\n')
            give_to_caller(log)


def demo_source(tick, lit=False):
    ev = [(0.3 + 0.5 * i, s) for i, s in enumerate((0.15, 0.3, 0.45, 0.6, 0.7, 0.8, 0.9, 1.0))]      # strength scale
    for bar in range(4):                                                                                # 120 BPM groove
        b0 = 4.8 + bar * 2.0
        ev += [(b0, 1.0), (b0 + 0.5, 0.7), (b0 + 1.0, 1.0), (b0 + 1.5, 0.7)]
        ev += [(b0 + 0.25 + 0.5 * i, 0.2) for i in range(4)]
        if bar == 3: ev += [(b0 + 1.625, 0.5), (b0 + 1.75, 0.6), (b0 + 1.875, 0.8)]
    glow = (13.2, 16.2)                                                                                 # sustained glow with accents
    ev += [(13.7 + 0.5 * i, 0.9) for i in range(5)]
    ev.sort(); env = Envelope(tick, None, lit); i = 0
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


def configured_sink():
    """What `pw-metadata` prints for the default output the user configured (it survives restarts of PipeWire)."""
    meta = shutil.which('pw-metadata')
    return user_out([meta, '0', 'default.configured.audio.sink']) if meta else ''


def remember_output(name=None):
    """With a name: note the real output behind the delay, in the calling user's state directory, written as that
    user. Without: the output noted by the last run, or None."""
    user = os.environ.get('SUDO_USER', '') if os.geteuid() == 0 else ''
    d = os.path.join(os.path.expanduser(f'~{user}'), '.local', 'state', 'kbviz')
    if name is None:
        try: return open(os.path.join(d, 'output')).read(300).strip() or None
        except OSError: return None
    user_out(['/bin/sh', '-c', 'mkdir -p "$1" && printf "%s\\n" "$2" > "$1/output"', 'sh', d, name])


def real_output(name, sinks, configured, last):
    """The output to play into: the default in effect (name), unless the configured default is still the delayed
    output of a run that could not clean up (logout, power-off). Then the default in effect is only what PipeWire
    fell back to, and the output that run noted (last) is taken if it still exists."""
    return last if DELAY_SINK in configured and any(s[1] == last for s in sinks) else name


def default_sink():
    info = user_out(['wpctl', 'inspect', '@DEFAULT_AUDIO_SINK@'])
    return next((l.split('"')[1] for l in info.splitlines() if 'node.name' in l and '"' in l), None)


class OutputWatch:
    """Buffer size (quantum) and rate the real output is running at, read from a running `pw-top -b`. The speaker
    latency was calibrated at one buffer size and moves by one buffer length when that changes."""
    def __init__(self, sink):
        self.sink = sink.encode() if sink else None; self.q = self.rate = 0; self.buf = b''; self.proc = None
        if self.sink and shutil.which('pw-top'):
            cmd = (['stdbuf', '-oL'] if shutil.which('stdbuf') else []) + ['pw-top', '-b']
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, **as_user())
            os.set_blocking(self.proc.stdout.fileno(), False)
    def poll(self):
        """Take in what pw-top has printed since the last call; True when the buffer size or rate changed."""
        if not self.proc: return False
        try: self.buf += os.read(self.proc.stdout.fileno(), 1 << 16)
        except BlockingIOError: return False
        *lines, self.buf = self.buf.split(b'\n')
        changed = False
        for l in lines:
            f = l.split()
            if len(f) > 4 and f[-1] == self.sink and f[2].isdigit() and int(f[2]) > 0 and f[3].isdigit():
                now = (int(f[2]), int(f[3]))
                if now != (self.q, self.rate): self.q, self.rate = now; changed = True
        return changed
    def close(self):
        if self.proc: self.proc.terminate()


def loopback_setting(extra, rate=48000, max_quantum=2048):
    """The pw-loopback --delay setting that delays the sound by `extra` seconds.

    pw-loopback delivers less than its setting. Measured on PipeWire 1.6.2: settings of 82, 142, 163.2 and 172.5 ms
    gave 60.1, 98.9, 120.2 and 129.3 ms. That is the setting minus 21.33, 42.67, 42.67 and 42.67 ms, minus 0.55 ms
    each time: the loopback asks for a buffer of a third of its delay, rounded down to a power of two (2048
    samples at most), and shortens its delay line by that buffer, while this program's captures keep the real
    buffer at 512 samples. Some starts gave more delay than this predicts: 70.7 instead of 60 ms once, and about
    151 instead of 120 ms once while other programs had audio streams open. That fits the loopback taking off
    only the buffer the graph was already running at (512) when it started, which was not verified. No start
    gave less. The delay actually in effect is measured while running (DelayTracker, anywhere from the
    predicted delay up to the full setting), so the difference only changes how much look-ahead there is, not
    where the flashes land."""
    for q in (64, 128, 256, 512, 1024, 2048):
        setting = extra + q / rate + 0.00055
        asked = max(1, int(setting * rate / 3))
        if min(max_quantum, 1 << (asked.bit_length() - 1)) == q: return setting
    return extra + max_quantum / rate + 0.00055


def start_delay(delay_s):
    """Insert a virtual output that plays into the current default output after delay_s, and make it the default.
    Returns what stop_delay() needs to undo it."""
    name = default_sink()
    sinks = find_sinks()
    if name == DELAY_SINK: sys.exit('the delayed output from another kbviz run is still the default; stop that run first')
    name = real_output(name, sinks, configured_sink(), remember_output())
    old = next((s for s in sinks if s[1] == name), None)
    if not old: sys.exit('could not identify the default audio output')
    desc = old[2].replace('"', '') or 'output'
    proc = subprocess.Popen(
        ['pw-loopback', '-n', 'kbviz-delay', '--delay', f'{delay_s:.4f}', '-P', name,
         '--capture-props', '{ media.class = Audio/Sink node.name = %s node.description = "%s (delayed for keyboard lights)" }' % (DELAY_SINK, desc),
         '--playback-props', '{ node.name = %s.out }' % DELAY_SINK],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **as_user())
    state = proc, old[0], name
    try:
        for _ in range(40):
            time.sleep(0.1)
            new = next((s for s in find_sinks() if s[1] == DELAY_SINK), None)
            if new: break
        else: sys.exit('the delayed output did not appear')
        user_out(['wpctl', 'set-default', str(new[0])])
        remember_output(name)
    except BaseException:                                  # also a stop signal that arrives during start-up
        stop_delay(state); raise
    return state


def stop_delay(state):
    """Hand the default back to the output it was before, unless the user picked another one meanwhile. The
    configured default is looked at as well as the one in effect: when the virtual output is already gone (its
    pw-loopback was stopped first, as happens when a service manager stops everything at once), the one in effect
    is whatever PipeWire fell back to, and the configured one still names the virtual output."""
    proc, old_id, old_name = state
    meta = shutil.which('pw-metadata')
    if DELAY_SINK in configured_sink() or DELAY_SINK in user_out(['wpctl', 'inspect', '@DEFAULT_AUDIO_SINK@']):
        if meta: user_out([meta, '0', 'default.configured.audio.sink', json.dumps({'name': old_name}), 'Spa:String:JSON'])
        else: user_out(['wpctl', 'set-default', str(old_id)])
        time.sleep(0.2)                                    # playback moves back first, then the virtual output goes
    proc.terminate()


class DelayTracker:
    """The delay of the delayed output, measured: an onset heard in the delayed audio is matched to the onsets
    heard earlier in the undelayed audio. The delay is the median of the last 25 matches.

    The delay can be anywhere from lo to hi: pw-loopback shortens its setting by the buffer the audio graph was
    running at when it started, and that depends on what else was playing. Until a delay is locked, every pairing
    inside that range is a candidate, and the delay is taken once four of the last six onsets agree on one within
    2 ms. Once locked, an onset must match within 8 ms; six unmatched onsets in a row that agree on another delay
    move the lock there."""
    def __init__(self, guess, lo=None, hi=None):
        self.delay = guess; self.seen = []; self.stray = []; self.locked = False
        self.lo = guess - 0.03 if lo is None else lo; self.hi = guess + 0.03 if hi is None else hi
    def _agreed(self, need):
        """The pairings of the collected onsets that agree with one of the newest onset's, if `need` or more do."""
        best = None
        for c in self.stray[-1]:
            near = [v for v in (min(w, key=lambda v: abs(v - c)) for w in self.stray) if abs(v - c) < 0.002]
            if len(near) >= need and (best is None or len(near) > len(best)): best = near
        return best
    def add(self, t_late, early):
        """Take in one onset of the delayed audio; True if it gave a measurement."""
        d = self.delay
        m = [t_late - e for e in early if abs(t_late - e - d) < 0.008] if self.locked else None
        if m:
            self.seen.append(min(m, key=lambda v: abs(v - d))); del self.seen[:-25]; self.stray.clear()
        else:
            w = [t_late - e for e in early if self.lo <= t_late - e <= self.hi]
            if not w: return False
            self.stray.append(w); del self.stray[:-6]
            got = self._agreed(6 if self.locked else 4)
            if not got: return False
            self.seen = got; self.stray = []; self.locked = True
        self.delay = sorted(self.seen)[len(self.seen) // 2]
        return True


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


def live_source(args, tick, target, look, ref_target=None, guess=0.0, ev=None, sink=None, span=(None, None), rest=None):
    """look: seconds from a sound reaching this program to its flash. With ref_target (the real output behind the
    delay), look is measured instead: the same onsets are timed in the delayed audio, and the speakers' own latency
    is added. sink names the real output, whose buffer size is watched."""
    ev = ev or EventLog()
    main = Stream(sys.stdin.fileno() if args.stdin else open_capture(target))
    ref = Stream(open_capture(ref_target, 'kbviz-ref')) if ref_target else None
    watch = OutputWatch(sink)
    out_lat = args.output_latency_ms / 1000
    rest = rest or Resting(args.backlight == 'on')
    fol = AudioFollower(args.smart == 'on'); env = Envelope(tick, ev, rest)
    reffol = AudioFollower(False) if ref else None         # the delay is timed on every onset, whatever it is
    stat = {'hits': 0, 'next': 1.0, 'blocks': 0, 'peak': -120.0, 'rushed': 0, 'id': 0, 'state': None, 'delay': None, 'kind': None}
    early = []          # onset times seen in the undelayed audio, waiting to be matched in the delayed audio
    trk = DelayTracker(guess, *span)
    cal = {'look': look}
    pend = None         # look-ahead: a hit held back one block so a louder second reading can be folded in
    last = None         # look-ahead: the strike booked for the latest accepted hit...
    last_t = -1e9       # ...and when that hit's sound arrived
    def onset(t_on, s, n, spaced):
        stat['id'] += 1
        return {'id': stat['id'], 't': t_on, 's': s, 'band': fol.band, 'n': n, 'spaced': spaced, 'ft': fol.t}
    def note(p, n, action, **kw):
        ev.add('onset', id=p['id'], t=round(p['t'], 6), s=round(p['s'], 3), band=p['band'], n=n, action=action, **kw)
    def commit(p, n, t_abs):
        # light the keyboard when the sound of this onset leaves the speakers
        nonlocal last, last_t
        n_on = round((p['t'] + cal['look'] - LATCH - (t_abs - n * tick)) / tick)
        lead = n_on - n; n_on = max(n_on, n)
        info = dict(n_on=n_on, lead=lead, look_ms=round(cal['look'] * 1000, 2))
        if p['spaced'] and last is not None and last[2] != 'drowned':      # inside the spacing of a hit that lit or will light
            open_ = last[2] in ('booked', 'set')                           # its flash has not fired: it can still be changed
            gap_ms = round((p['t'] - last_t) * 1000, 1)
            if open_ and p['t'] - last_t < MERGE:                          # one event: first time, larger strength
                last[1] = max(last[1], min(1.0, p['s']))
                note(p, n, 'merged', into=last[3], gap_ms=gap_ms); return
            if not (open_ and p['s'] >= STRONGER * last[1]):
                note(p, n, 'spacing', after=last[3], gap_ms=gap_ms); return
            note(p, n, 'replaces', other=last[3], gap_ms=gap_ms, **info)
            ev.add('drop', id=last[3], n=n, why='replaced', by=p['id'])
            last = env.replace(last, n_on, p['s'], p['id']); fol.take(p['ft'], True)
        else:
            last = env.schedule(n_on, p['s'], p['id']); stat['hits'] += 1
            if p['spaced']: fol.take(p['ft'], False)
            note(p, n, 'scheduled', **info)
        last_t = p['t']
        if lead < 3: stat['rushed'] += 1                   # detected too late for a full gap ahead of the beat
    def source(n, t, t_abs):
        nonlocal pend
        main.read()
        if main.eof:
            print('audio capture ended', file=sys.stderr); return None
        cand = None; boost = 0.0
        for x, t_blk in main.blocks():
            h, b, idx = fol.feed(x); stat['blocks'] += 1
            if fol.level_db > stat['peak']: stat['peak'] = fol.level_db
            c = h or fol.spaced
            if fol.smart:
                for band, s_no, why in fol.ignored: ev.add('ignored', n=n, t=round(t_blk, 6), band=band, s=round(s_no, 3), why=why)
                if fol.kind != stat['kind']: stat['kind'] = fol.kind; ev.add('kind', n=n, kind=fol.kind)
            if ref and fol.raw: early.append(t_blk + fol.raw_idx / RATE); del early[:-12]
            if look:
                if pend:
                    if b > pend['s']: pend['s'] = b
                    commit(pend, n, t_abs); pend = None
                if c: pend = onset(t_blk + idx / RATE, c, n, not h)
            else:                                          # no look-ahead: a flash that has started cannot be given away
                boost = max(boost, b)
                if h: cand = onset(t_blk + idx / RATE, h, n, False)
                elif c:
                    p = onset(t_blk + idx / RATE, c, n, True)
                    if fol.since < MERGE: boost = max(boost, c); note(p, n, 'merged')
                    else: note(p, n, 'spacing')
        if look:
            if pend and n - pend['n'] >= 2: commit(pend, n, t_abs); pend = None
        elif cand:
            cand['s'] = max(cand['s'], boost)
            if env.hit(cand['s'], cand['id']): stat['hits'] += 1; note(cand, n, 'struck')
            else: note(cand, n, env.why)
        elif boost: env.boost(boost)
        if ref:
            ref.read()
            for x, t_blk in ref.blocks(2):
                h, b, idx = reffol.feed(x)
                if not (h or reffol.spaced): continue
                if trk.add(t_blk + idx / RATE, early):
                    cal['look'] = trk.delay + out_lat
                    if stat['delay'] is None or abs(trk.delay - stat['delay']) >= 0.0002:
                        stat['delay'] = trk.delay; ev.add('delay', n=n, ms=round(trk.delay * 1000, 2), samples=len(trk.seen))
        env.glow = 0.5 if (fol.glow and not args.no_glow) else 0.0
        env.idle = fol.idle and not args.dark_when_silent and not rest.lit     # resting on: silence is level 0, which is shown lit
        state = 'idle' if fol.idle else 'glow' if fol.glow else 'active'
        if state != stat['state']: stat['state'] = state; ev.add('state', n=n, state=state)
        if t >= stat['next']:
            if args.while_pid and not os.path.exists(f'/proc/{args.while_pid}'):
                print(f'process {args.while_pid} is gone', file=sys.stderr); return None
            if watch.poll(): ev.add('audio', n=n, quantum=watch.q, rate=watch.rate)
            if args.verbose:
                extra = (f'  hears {fol.kind}' if fol.smart else '') + (f'  rushed {stat["rushed"]}' if look else '')
                if ref: extra += f'  music delay {trk.delay * 1000:.1f} ms ({len(trk.seen)} measurements)'
                if watch.q: extra += f'  buffer {watch.q}' + ('' if watch.q == CAL_QUANTUM else f' (speaker latency was calibrated at {CAL_QUANTUM})')
                print(f'{t:7.1f}s  peak level {stat["peak"]:6.1f} dB  hits/s {stat["hits"]:2d}  audio blocks/s {stat["blocks"]:3d}  {state}{extra}', file=sys.stderr, flush=True)
            stat['hits'] = stat['blocks'] = stat['rushed'] = 0; stat['peak'] = -120.0; stat['next'] += 1.0
        if args.seconds and t >= args.seconds: return None
        return env
    def close():
        main.close(); watch.close()
        if ref: ref.close()
    return source, close


def place(text):
    """LAT,LON from the command line."""
    try: lat, lon = (float(v) for v in text.split(','))
    except ValueError: raise argparse.ArgumentTypeError('expected LAT,LON in degrees, such as 51.5,-0.1')
    if not (-90 <= lat <= 90 and -180 <= lon <= 180): raise argparse.ArgumentTypeError('latitude is -90 to 90, longitude -180 to 180')
    return lat, lon


def main():
    ap = argparse.ArgumentParser(description='Keyboard backlight visualizer for a one-bit Scroll Lock backlight.')
    ap.add_argument('mode', nargs='?', default='demo', choices=('demo', 'live'))
    ap.add_argument('--tick-ms', type=float, default=TICK * 1000, help='keyboard LED tick period (default %(default).4f)')
    ap.add_argument('--log', help='write the rendered on/off sequence to this file')
    ap.add_argument('--events', help='write one JSON line per detected onset, flash, dropped hit and audio setting to this file')
    ap.add_argument('--lookahead-ms', type=float, default=0, help='live: flash this long after a sound is detected, and delay the '
                    'music to match (80 gives room for the dark gap ahead of each beat; 140 also lets a stronger hit up to 90 ms '
                    'later take the flash; 0 = no delay, flashes trail the sound)')
    ap.add_argument('--output-latency-ms', type=float, default=20, help='live: time from a sound reaching this program to it '
                    'leaving the speakers, without added delay (default %(default)s, measured on the laptop speakers at the 512-sample '
                    'buffer this program asks PipeWire for; raise it if the light is early, lower it if the light is late)')
    ap.add_argument('--target', help='live: PipeWire sink to follow instead of the default output (not with --lookahead-ms)')
    ap.add_argument('--stdin', action='store_true', help='live: read raw mono s16 16 kHz audio from stdin instead of running pw-record')
    ap.add_argument('--backlight', choices=('off', 'on'), default='off', help='resting state of the backlight. off (default): dark '
                    'between sounds, a beat flashes it on. on: lit between sounds and in silence, a beat blinks it off')
    ap.add_argument('--backlight-after-sunset', type=place, metavar='LAT,LON', help='with --backlight off: rest on from sunset to '
                    'sunrise at this latitude and longitude (degrees, north and east positive; write a negative latitude as '
                    '--backlight-after-sunset=-33.9,151.2). The times are worked out here, nothing is looked up')
    ap.add_argument('--smart', choices=('on', 'off'), default='on', help='live: on (default) responds to music only: a voice does '
                    'not count as a bass hit, speech turns the response off until a beat or a continuous sound takes over, and '
                    'other sound needs a sharp attack. off: every onset flashes')
    ap.add_argument('--no-glow', action='store_true', help='live: no half-level glow during loud passages without beats')
    ap.add_argument('--dark-when-silent', action='store_true', help='live, with --backlight off: keep the backlight off during silence instead of steady on')
    ap.add_argument('--seconds', type=float, default=0, help='live: stop after this many seconds')
    ap.add_argument('--while-pid', type=int, default=0, help='live: stop when this process is gone (the panel indicator passes its own)')
    ap.add_argument('-v', '--verbose', action='store_true', help='live: print level and hit counts once a second')
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))  # a stop at any point, start-up included, runs the cleanup below
    tick = args.tick_ms / 1000
    ev = EventLog(args.events)
    rest = Resting(args.backlight == 'on', args.backlight_after_sunset, ev, args.verbose)
    start = dict(t=round(time.monotonic(), 6), mode=args.mode, argv=sys.argv[1:], tick_ms=tick * 1000, latch_ms=LATCH * 1000,
                 backlight=args.backlight)
    if args.mode == 'demo':
        ev.add('start', **start)
        try: run(demo_source(tick, rest), tick, args.log, False, ev, None, rest)
        finally: ev.close()
        return
    kb = Keyboard()                                        # before the audio is rerouted: without the keyboard nothing else is worth starting
    look = args.lookahead_ms / 1000; target = args.target; delay = None; ref = None; guess = 0.0; setting = None; span = (None, None)
    if look:
        extra = look - args.output_latency_ms / 1000
        if extra > 0.001 and not args.stdin and not args.target:
            setting = loopback_setting(extra)
            delay = start_delay(setting); target = DELAY_SINK; ref = delay[2]; guess = extra
            span = (extra - 0.003, setting + 0.001)        # least if the graph was idle at the start, most if it ran on a tiny buffer
        else:
            look = max(look, args.output_latency_ms / 1000)        # the output is slow enough already: only the light waits
    sink = None if args.stdin else ref or target or default_sink()   # the real output, whose buffer size is watched
    ev.add('start', lookahead_ms=look * 1000, output_latency_ms=args.output_latency_ms, sink=sink,
           loopback_setting_ms=None if setting is None else round(setting * 1000, 1), capture_latency='20ms', rate=RATE, block=BLOCK,
           spacing_ms=SPACING * 1000, merge_ms=MERGE * 1000, stronger=STRONGER, calibrated_quantum=CAL_QUANTUM, smart=args.smart, **start)
    try:
        source, close = live_source(args, tick, target, look, ref, guess, ev, sink, span, rest)   # capture starts before realtime priority is taken
        try: run(source, tick, args.log, args.verbose, ev, kb, rest)
        finally: close()
    finally:
        if delay: stop_delay(delay)
        ev.close()


if __name__ == '__main__':
    main()
