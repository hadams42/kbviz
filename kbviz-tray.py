#!/usr/bin/python3
"""Panel indicator for kbviz: switches the keyboard's visual response to music on and off.

    kbviz-tray.py                      start the indicator
    kbviz-tray.py --on | --off | --toggle | --status | --quit
                                       tell the running indicator (a second start never opens a second one)
    kbviz-tray.py --install            add it to the application menu
    kbviz-tray.py --location LAT,LON   the place whose sunset and sunrise are used (degrees, north and east positive);
                                       --location auto goes back to the city of the system time zone

On means kbviz.py (beside this file) is running in live mode; off means it is not, so the music delay is gone too.
The engine needs root for the keyboard's raw HID node and is started with `sudo -n`, so sudo must not ask for a
password. Settings are kept in ~/.config/kbviz/settings.json.

With "Normally on from sunset to sunrise" the engine turns the backlight's resting state on at sunset and back at
sunrise without a restart. The times are worked out on this machine from a latitude and longitude: the one given
with --location, else the last one GNOME stored for its night light, else the city of the system time zone.
"""
import importlib.util, json, os, re, signal, sys, time, types
import gi
gi.require_version('Gtk', '3.0'); gi.require_version('AyatanaAppIndicator3', '0.1')
from gi.repository import AyatanaAppIndicator3 as AppIndicator, Gio, GLib, Gtk
try:
    gi.require_version('GLibUnix', '2.0'); from gi.repository import GLibUnix
    unix_signal_add = GLibUnix.signal_add
except (ValueError, ImportError, AttributeError):
    unix_signal_add = GLib.unix_signal_add

APP_ID = 'local.kbviz.Tray'
HERE = os.path.dirname(os.path.realpath(__file__))
ENGINE = os.path.join(HERE, 'kbviz.py')
CONFIG = os.path.join(GLib.get_user_config_dir(), 'kbviz', 'settings.json')
AUTOSTART = os.path.join(GLib.get_user_config_dir(), 'autostart', 'kbviz-tray.desktop')
LAUNCHER = os.path.join(GLib.get_user_data_dir(), 'applications', 'kbviz-tray.desktop')
SYNC = (('best', 140, 'Music delayed 120 ms (best match)'),        # key, --lookahead-ms, menu label
        ('short', 80, 'Music delayed 60 ms'),
        ('none', 0, 'No delay (light trails the sound)'))
REST = (('off', 'Backlight normally off: beats flash it on'),      # key (--backlight), menu label
        ('on', 'Backlight normally on: beats blink it off'))
DEFAULTS = {'enabled': True, 'smart': True, 'backlight': 'off', 'sunset': True, 'sync': 'best', 'lit_when_silent': True}
ICON_ON, ICON_OFF = 'keyboard-brightness-symbolic', 'input-keyboard-symbolic'
STATUS_LINE = re.compile(r'^\s*[\d.]+s\s+peak level')              # the engine's once-a-second -v line
RETRIES = 3                  # restarts after the engine ends on its own, e.g. audio not up yet at login
DELAY_SINK = 'kbviz_delayed' # the engine's delayed output, which is the default output while it runs with a delay
OPTIONS = (('on', 'Turn the visual response on'), ('off', 'Turn it off'), ('toggle', 'Switch it over'),
           ('status', 'Print the current state'), ('quit', 'Stop the engine and close the indicator'),
           ('install', 'Add the indicator to the application menu'))


def sun_function():
    """The engine's sun_state(now, lat, lon), so the times shown here are the ones the engine acts on."""
    try:
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location('kbviz_engine', os.path.join(HERE, 'kbviz.py'))
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        return m.sun_state
    except Exception as e:
        print('no sunset times:', e, file=sys.stderr); return None


def parse_place(text):
    """'LAT,LON' -> [lat, lon]; 'auto' -> None. ValueError if it is neither."""
    if text.strip().lower() == 'auto': return None
    lat, lon = (float(v) for v in text.split(','))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180): raise ValueError('out of range')
    return [lat, lon]


def saved_place(v):
    ok = isinstance(v, list) and len(v) == 2 and all(type(x) in (int, float) for x in v) and abs(v[0]) <= 90 and abs(v[1]) <= 180
    return [float(v[0]), float(v[1])] if ok else None


def gnome_place():
    """The coordinates GNOME last stored for its night light (location services), or None."""
    try:
        src = Gio.SettingsSchemaSource.get_default(); schema = src and src.lookup('org.gnome.settings-daemon.plugins.color', True)
        if not schema or not schema.has_key('night-light-last-coordinates'): return None
        lat, lon = Gio.Settings.new('org.gnome.settings-daemon.plugins.color').get_value('night-light-last-coordinates').unpack()
        return (lat, lon, 'GNOME location') if abs(lat) <= 90 and abs(lon) <= 180 else None
    except (GLib.Error, ValueError, TypeError): return None


TZ_CACHE = [None, None]
def tz_place():
    """The reference city of the system time zone, from the tz database: (lat, lon, label) or None."""
    try:
        zone = os.path.realpath('/etc/localtime').split('/zoneinfo/', 1)[1]
        if TZ_CACHE[0] == zone: return TZ_CACHE[1]
        found = None
        for line in open('/usr/share/zoneinfo/zone1970.tab'):
            f = line.rstrip('\n').split('\t')
            if line.startswith('#') or len(f) < 3 or f[2] != zone: continue
            m = re.fullmatch(r'([+-])(\d\d)(\d\d)(\d\d)?([+-])(\d\d\d)(\d\d)(\d\d)?', f[1])
            lat = (int(m[2]) + int(m[3]) / 60 + int(m[4] or 0) / 3600) * (1 if m[1] == '+' else -1)
            lon = (int(m[6]) + int(m[7]) / 60 + int(m[8] or 0) / 3600) * (1 if m[5] == '+' else -1)
            found = (lat, lon, 'time zone city ' + zone.rsplit('/', 1)[-1].replace('_', ' ')); break
        TZ_CACHE[:] = [zone, found]
        return found
    except (OSError, IndexError, TypeError): return None


def desktop_entry():
    path = os.path.realpath(__file__)
    for c in '\\"`$': path = path.replace(c, '\\' + c)
    return ('[Desktop Entry]\nType=Application\nName=Keyboard Light\n'
            'Comment=Flash the keyboard backlight in time with the music\n'
            f'Exec=/usr/bin/python3 -I "{path}"\nIcon=input-keyboard\nTerminal=false\n'
            'Categories=AudioVideo;Audio;\nStartupNotify=false\n')


def write_file(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w') as f: f.write(text)
    os.replace(path + '.tmp', path)


def reason(tail):
    """Why the engine stopped, from the last thing it wrote."""
    last = tail[-1] if tail else 'the engine stopped'
    if 'keyboard not found' in last or 'No such device' in last: return 'keyboard not connected'
    if 'password' in last: return 'sudo asked for a password'
    return last[:90]


class Tray(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        for name, text in OPTIONS:
            self.add_main_option(name, 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, text, None)
        self.add_main_option('location', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'Place for the sunset and sunrise times, or auto for the city of the time zone', 'LAT,LON')
        self.cfg = dict(DEFAULTS); self.cfg['location'] = None; self.sun = None
        try:
            saved = json.load(open(CONFIG))
            self.cfg.update({k: saved[k] for k in DEFAULTS if type(saved.get(k)) is type(DEFAULTS[k])})
            self.cfg['location'] = saved_place(saved.get('location'))
        except (OSError, ValueError, AttributeError): pass
        if self.cfg['sync'] not in [k for k, _, _ in SYNC]: self.cfg['sync'] = DEFAULTS['sync']
        if self.cfg['backlight'] not in [k for k, _ in REST]: self.cfg['backlight'] = DEFAULTS['backlight']
        self.ind = None          # the panel icon, built on the first start
        self.run_ = None         # the running engine: its process, command line and what it last reported
        self.error = None        # why the engine is not running although the switch was on
        self.tries = 0; self.retry_id = 0
        self.quitting = False; self.syncing = False; self.icon = None; self.checking = False

    # ---- command line ----

    def do_handle_local_options(self, options):
        if options.contains('install'):
            write_file(LAUNCHER, desktop_entry()); print('wrote', LAUNCHER); return 0
        loc = options.lookup_value('location', GLib.VariantType('s'))
        if loc is not None:
            try: parse_place(loc.get_string())
            except ValueError:
                print('--location takes LAT,LON in degrees, such as 51.5,-0.1 (--location=-33.9,151.2 for a southern latitude), or auto',
                      file=sys.stderr); return 1
        self.register(None)
        if not self.get_is_remote() and any(options.contains(k) for k in ('off', 'status', 'quit')):
            print('not running'); return 0
        return -1

    def do_command_line(self, cl):
        o = cl.get_options_dict(); first = self.ind is None
        loc = o.lookup_value('location', GLib.VariantType('s'))
        if loc is not None:
            self.cfg['location'] = parse_place(loc.get_string()); self.save()
        want = True if o.contains('on') or (first and o.contains('toggle')) else False if o.contains('off') else \
            not self.state()[0] if o.contains('toggle') else None
        if first:                                                      # this start: follow the saved switch unless told otherwise
            if want is not None: self.cfg['enabled'] = want; self.save()
            self.build()
        elif o.contains('quit'):
            self.quit_app(); return 0
        elif want is not None: self.set_enabled(want)
        elif loc is not None: self.apply(); self.show()
        if o.contains('status'):
            sun = self.cfg['sunset'] and self.cfg['backlight'] == 'off'
            cl.print_literal(self.state()[1] + '\n' + ('Backlight normally on from sunset to sunrise. ' + self.sun_text() + '\n' if sun else ''))
        return 0

    # ---- panel icon and menu ----

    def build(self):
        self.hold()
        menu = Gtk.Menu()
        def add(item, handler=None, signal_name='toggled'):
            if handler: item.connect(signal_name, handler)
            menu.append(item); return item
        self.item_on = add(Gtk.CheckMenuItem(label='Visual response'), lambda i: self.syncing or self.set_enabled(i.get_active()))
        self.item_status = add(Gtk.MenuItem(label='')); self.item_status.set_sensitive(False)
        def radios(setting, choices):
            items = {}; group = []
            for key, label in choices:
                it = add(Gtk.RadioMenuItem.new_with_label(group, label),
                         lambda i, k=key: i.get_active() and not self.syncing and self.set(setting, k))
                group = it.get_group(); items[key] = it
            return items
        self.item_smart = add(Gtk.CheckMenuItem(label='Smart mode: respond to music, not to talking'),
                              lambda i: self.syncing or self.set('smart', i.get_active()))
        add(Gtk.SeparatorMenuItem())
        self.item_rest = radios('backlight', REST)
        self.item_sun = add(Gtk.CheckMenuItem(label='Normally on from sunset to sunrise'),
                            lambda i: self.syncing or self.set('sunset', i.get_active()))
        self.item_suninfo = add(Gtk.MenuItem(label='')); self.item_suninfo.set_sensitive(False)
        self.item_lit = add(Gtk.CheckMenuItem(label='Stay lit when nothing is playing'),
                            lambda i: self.syncing or self.set('lit_when_silent', i.get_active()))
        add(Gtk.SeparatorMenuItem())
        self.item_sync = radios('sync', [(key, label) for key, _, label in SYNC])
        add(Gtk.SeparatorMenuItem())
        self.item_auto = add(Gtk.CheckMenuItem(label='Start at login'), self.on_autostart)
        add(Gtk.SeparatorMenuItem())
        add(Gtk.MenuItem(label='Quit'), lambda i: self.quit_app(), 'activate')
        menu.show_all()
        self.ind = AppIndicator.Indicator.new('kbviz-tray', ICON_OFF, AppIndicator.IndicatorCategory.HARDWARE)
        self.ind.set_title('Keyboard light'); self.ind.set_menu(menu)
        self.ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            unix_signal_add(GLib.PRIORITY_HIGH, sig, self.on_signal)
        GLib.timeout_add_seconds(2, self.watch_output)
        GLib.timeout_add_seconds(30, self.sun_tick)
        self.apply()

    def state(self):
        """(switch shown as on, status text)"""
        on = self.cfg['enabled'] and not self.error
        r = self.run_
        if self.error: return on, 'Stopped: ' + self.error
        if not on: return on, 'Stopping…' if r else 'Off'
        return on, (r and not r.stopping and r.status) or 'Starting…'

    def show(self):
        on, text = self.state()
        self.syncing = True
        self.item_on.set_active(on)
        if self.item_status.get_label() != text: self.item_status.set_label(text)
        self.item_smart.set_active(self.cfg['smart'])
        self.item_sync[self.cfg['sync']].set_active(True)
        self.item_rest[self.cfg['backlight']].set_active(True)
        self.item_sun.set_active(self.cfg['sunset'])
        self.item_sun.set_sensitive(self.cfg['backlight'] == 'off' and self.place() is not None)    # resting on, it is on at all hours
        text = self.sun_text()
        if self.item_suninfo.get_label() != text: self.item_suninfo.set_label(text)
        self.item_lit.set_active(self.cfg['lit_when_silent'])
        self.item_lit.set_sensitive(self.cfg['backlight'] == 'off')        # resting on, it is lit in silence anyway
        self.item_auto.set_active(os.path.exists(AUTOSTART))
        self.syncing = False
        icon = ICON_ON if on else ICON_OFF
        if icon != self.icon:
            self.icon = icon; self.ind.set_icon_full(icon, 'Keyboard light ' + ('on' if on else 'off'))

    # ---- sunset ----

    def place(self):
        """(latitude, longitude, what it is) used for the sun times, to a tenth of a degree, or None."""
        if self.sun is None: self.sun = sun_function() or False
        if not self.sun: return None
        loc = self.cfg['location']
        p = (loc[0], loc[1], f'{loc[0]:.1f}, {loc[1]:.1f}') if loc else gnome_place() or tz_place()
        return p and (round(p[0], 1), round(p[1], 1), p[2])

    def sun_text(self):
        p = self.place()
        if not p: return 'No place known for the sunset: kbviz-tray.py --location LAT,LON'
        night, nxt = self.sun(time.time(), p[0], p[1])
        if nxt is None: return f'No {"sunrise" if night else "sunset"} in the next day ({p[2]})'
        return f'{"Sunrise" if night else "Sunset"} at {time.strftime("%H:%M", time.localtime(nxt + 30))} ({p[2]})'

    def sun_tick(self):
        """Every 30 s: keep the time shown current, and restart the engine if the place changed (another time zone)."""
        r = self.run_
        if r and not r.stopping and r.argv != self.argv(): self.apply()
        self.show(); return True

    # ---- settings ----

    def save(self):
        try: write_file(CONFIG, json.dumps(self.cfg, indent=1) + '\n')
        except OSError as e: print('could not save settings:', e, file=sys.stderr)

    def set_enabled(self, on):
        self.cfg['enabled'] = bool(on); self.fresh(); self.save(); self.apply()

    def set(self, key, value):
        self.cfg[key] = value; self.fresh(); self.save(); self.apply()

    def fresh(self):
        """A choice by the user clears an earlier failure and its pending retry."""
        self.error = None; self.tries = 0
        if self.retry_id: GLib.source_remove(self.retry_id); self.retry_id = 0

    def on_autostart(self, item):
        if self.syncing: return
        try:
            if item.get_active(): write_file(AUTOSTART, desktop_entry())
            elif os.path.exists(AUTOSTART): os.remove(AUTOSTART)
        except OSError as e: print('could not change the login entry:', e, file=sys.stderr)
        self.show()

    # ---- the engine ----

    def argv(self):
        look = next(ms for key, ms, _ in SYNC if key == self.cfg['sync'])
        a = ['sudo', '-n', '/usr/bin/python3', '-I', '-B', ENGINE, 'live', '-v', '--while-pid', str(os.getpid())]
        if look: a += ['--lookahead-ms', str(look)]
        if not self.cfg['smart']: a += ['--smart', 'off']
        if self.cfg['backlight'] == 'on': a += ['--backlight', 'on']
        else:
            p = self.place() if self.cfg['sunset'] else None
            if p: a.append(f'--backlight-after-sunset={p[0]:.1f},{p[1]:.1f}')
            if not self.cfg['lit_when_silent']: a.append('--dark-when-silent')
        return a

    def apply(self):
        """Bring the engine in line with the settings. A changed setting stops it; finish() then starts it again."""
        want = self.cfg['enabled'] and not self.error and not self.quitting
        r = self.run_
        if r:
            if not want or r.argv != self.argv(): self.stop()
        elif want and not self.retry_id: self.start()
        self.show()

    def start(self):
        r = types.SimpleNamespace(argv=self.argv(), t0=time.monotonic(), status=None, tail=[], buf=b'', stopping=False,
                                  exited=False, eof=False, done=False, timer=0, sink=None)
        try: r.proc = Gio.Subprocess.new(r.argv, Gio.SubprocessFlags.STDERR_PIPE | Gio.SubprocessFlags.STDOUT_SILENCE)
        except GLib.Error as e:
            self.error = e.message; return
        self.run_ = r
        r.proc.get_stderr_pipe().read_bytes_async(4096, GLib.PRIORITY_DEFAULT, None, self.on_data, r)
        r.proc.wait_async(None, self.on_exit, r)

    def stop(self):
        r = self.run_
        if r.stopping or r.exited: return
        r.stopping = True; r.proc.send_signal(signal.SIGTERM)          # sudo passes it on; the engine restores the LEDs and the audio output
        r.timer = GLib.timeout_add_seconds(5, self.on_slow_stop, r)

    def watch_output(self):
        """Every 2 s while the engine runs: is the default audio output still the one it was started for?"""
        r = self.run_
        if r and r.status and not r.stopping and not self.checking:
            try:
                p = Gio.Subprocess.new(['wpctl', 'inspect', '@DEFAULT_AUDIO_SINK@'],
                                       Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
                p.communicate_utf8_async(None, None, self.on_output, r); self.checking = True
            except GLib.Error: pass
        return True

    def on_output(self, p, result, r):
        self.checking = False
        try: out = p.communicate_utf8_finish(result)[1] or ''
        except GLib.Error: return
        m = re.search(r'node\.name = "([^"]+)"', out)
        if m: self.output_is(r, m.group(1))

    def output_is(self, r, name):
        """The engine listens to the output that was the default when it started (through its delayed output, if it
        delays). When another output becomes the default, it is restarted so that it follows. Only once the expected
        default has been seen in this run: an engine that never got its delayed output made the default is left alone."""
        if r is not self.run_ or r.stopping: return
        want = DELAY_SINK if '--lookahead-ms' in r.argv else r.sink
        if want is None or name == want: r.sink = name
        elif r.sink is not None:
            print('audio output changed to', name, '- restarting the engine', file=sys.stderr)
            self.stop()                                                # finish() starts it again, on the new output

    def on_slow_stop(self, r):
        r.timer = 0
        if not r.exited: r.proc.send_signal(signal.SIGTERM)
        return False

    def on_data(self, pipe, result, r):
        try: data = pipe.read_bytes_finish(result).get_data()
        except GLib.Error: data = None
        if not data:                                                   # end of the engine's output: stop reading
            r.eof = True
            if r.exited: self.finish(r)
            return
        *lines, r.buf = (r.buf + data).split(b'\n')
        for raw in lines: self.on_line(r, raw.decode('utf-8', 'replace').rstrip())
        pipe.read_bytes_async(4096, GLib.PRIORITY_DEFAULT, None, self.on_data, r)

    def on_line(self, r, line):
        if STATUS_LINE.match(line):
            d = re.search(r'music delay ([\d.]+) ms', line); q = re.search(r'buffer (\d+)', line)
            text = f'On, music delayed {float(d.group(1)):.0f} ms' if d else 'On, no music delay'
            if q and q.group(1) != '512': text += f' (audio buffer {q.group(1)}, timing was calibrated at 512)'
            if text != r.status:
                r.status = text
                if r is self.run_: self.show()
        elif line:
            r.tail.append(line); del r.tail[:-5]

    def on_exit(self, proc, result, r):
        try: proc.wait_finish(result)
        except GLib.Error: pass
        r.exited = True
        if r.eof: self.finish(r)
        else: GLib.timeout_add(1000, self.finish, r)                   # its last lines may still be on the way

    def finish(self, r):
        if r.done: return False
        r.done = True
        if r.timer: GLib.source_remove(r.timer); r.timer = 0
        if r is self.run_: self.run_ = None
        if self.quitting:
            self.quit(); return False
        if not r.stopping:                                             # the engine ended on its own
            if time.monotonic() - r.t0 > 60: self.tries = 0
            if self.tries < RETRIES:
                self.tries += 1; self.retry_id = GLib.timeout_add_seconds(3, self.on_retry)
            else:
                self.error = reason(r.tail); print('engine stopped:', '; '.join(r.tail), file=sys.stderr)
        self.apply(); return False

    def on_retry(self):
        self.retry_id = 0; self.apply(); return False

    # ---- leaving ----

    def on_signal(self):
        self.quit_app(); return True

    def quit_app(self):
        if self.quitting: return
        self.quitting = True
        if self.retry_id: GLib.source_remove(self.retry_id); self.retry_id = 0
        if self.run_:
            self.stop(); GLib.timeout_add_seconds(8, self.quit)       # do not wait for ever on an engine that will not stop
        else: self.quit()


if __name__ == '__main__':
    sys.exit(Tray().run(sys.argv))
