# kbviz

Music visualizer for a USB keyboard (c0f4:07f5) whose backlight is a single on/off LED, the Scroll Lock LED.
The keyboard firmware applies the LED state once per 10.2835 ms tick, so there is no PWM dimming.
The engine makes one on/off decision per tick.

Write-up of the light and audio sync work: https://claude.ai/artifact/Wh88qSULsgdY6tcy5qjYA1

## Run

    sudo python3 kbviz.py live --lookahead-ms 140 -v   # music delayed 120 ms so flashes land on the sound
    sudo python3 kbviz.py live --lookahead-ms 80 -v    # 60 ms delay: less lag against video, weaker hit selection
    sudo python3 kbviz.py live -v                      # no delay, flashes trail the sound
    sudo python3 kbviz.py live --lookahead-ms 140 --backlight on   # backlight rests on, a beat blinks it off
    sudo python3 kbviz.py live --lookahead-ms 140 --smart off      # respond to every onset, talking included
    sudo python3 kbviz.py live --lookahead-ms 140 --backlight-after-sunset=51.5,-0.1   # rests on from sunset to sunrise there
    sudo python3 kbviz.py demo                         # built-in pattern, no audio

Stop it with SIGTERM or Ctrl-C. It restores the keyboard LEDs and the default audio output. While it runs with a
delay, its delayed output is the configured default, and PipeWire saves that. So the real output's name is also
kept in `~/.local/state/kbviz/output`: a run that could not clean up (logout, power-off) leaves the delayed output
configured, and the next start then plays into the output noted there instead of whatever PipeWire fell back to.
`--output-latency-ms` (default 20) is the speaker latency, calibrated on the internal speakers at a 512-sample PipeWire buffer.
The `-v` line shows the buffer the output is running at and says so when it is not 512.

Which sound gets the flash: flashes stay at least 90 ms apart. Onsets within 30 ms count as one event, lit at the
first one's time with the larger strength. A later onset inside the 90 ms takes the flash from the earlier one
only if it is at least 1.3 times as strong and the earlier flash has not fired. At 140 ms look-ahead that covers
gaps up to 80 ms; at 80 ms it covers about 40 ms.

Smart mode (`--smart on`, the default) keeps the response for music. The detector alone cannot tell: on a
video with dialogue it flashed 2.7 times a second during talking and 3.0 during the music. Smart mode adds:

- A bass-band onset where the mid band is more than 7 dB louder than the bass, and the high band more than
  12 dB under the mid band, is taken for a voice and gets no flash. A kick whose click arrives a block before
  its bass looks the same for one block, so such an onset is held for one block (10 ms) and counts if the bass
  has come up by then.
- The engine keeps a verdict on what is playing, shown as `hears music|speech|unknown` in the `-v` line.
  Music: the onsets keep a beat (autocorrelation of the onset envelope over 4 s, at a lag and at twice that
  lag, 0.25 or more), or the sound has almost no pauses (12% or less of the last 3 s more than 20 dB under the
  loud level). Speech: voice-like bass onsets about once a second or more. A beat wins over speech, so talking
  over a beat counts as music.
- During speech only clearly bass-heavy onsets flash, and the backlight goes to its resting state. While the
  verdict is unknown, mid and high onsets need a rise of 10 dB within two blocks, and three seconds without a
  flash is rest. The glow between hits is kept for music.

The music delay is still measured from every onset, so talking calibrates it too.
`measure/smart.py AUDIO.s16 [LABELS.json] [--timeline]` scores it offline: flashes per second with smart mode
off and on, per labelled span. Limits: music with no beat, pauses and a singing or speaking voice on top (a
cappella, a solo instrument played in short notes) can be taken for speech; a slow swell out of silence gets a
weaker response than with smart mode off until the passage counts as music.

`--events FILE` writes one JSON line per detected onset (with what was done to it: scheduled, merged, replaces,
spacing), per flash (tick, intended time, write lateness and duration, ticks on, dark ticks before), per booked
strike dropped later, and for the audio settings (delay measured, output buffer and rate). With smart mode
on there is also a line per onset turned down (`ignored`, with the reason: `voice`, `speech` or `soft`) and
per change of verdict (`kind`).
`measure/events.py FILE` summarises one.

`--backlight on` turns the display over: the backlight is lit between sounds and in silence, and each beat blinks
it off for as long as it would otherwise have been lit, two ticks at least. The default, `off`, is dark between
sounds with a flash on each beat; in silence it is steady on unless `--dark-when-silent` is given.

`--backlight-after-sunset=LAT,LON` (with `--backlight off`) turns the resting state on at sunset and back off at
sunrise at that place, on the tick, without a restart. The times come from the sunrise equation, worked out
locally and good to about a minute; nothing is looked up. Degrees, north and east positive.

## Panel indicator

`kbviz-tray.py` puts an icon in the GNOME panel (GTK 3 and the Ayatana indicator library, shown by the
AppIndicator shell extension). Its menu has the on/off switch, smart mode, the backlight's resting state, normally
on from sunset to sunrise (on by default, with the next sunset or sunrise shown under it), whether it stays lit in
silence, the amount of music delay, and start at login. On means the engine is running; off means it is not,
so the music delay is gone as well.

    ./kbviz-tray.py --install        # add "Keyboard Light" to the application menu
    ./kbviz-tray.py                  # start it; a second start never opens a second icon
    ./kbviz-tray.py --on | --off | --toggle | --status | --quit
    ./kbviz-tray.py --location 48.86,2.35   # place for the sunset times; --location auto to go back

It starts the engine with `sudo -n`, so sudo must not ask for a password. If the engine ends on its own it is
restarted up to three times, then the menu shows why it stopped. The engine gets `--while-pid` with the
indicator's process id and exits when that process is gone. The engine listens to the audio output that was
the default when it started; the indicator checks the default every 2 s and restarts the engine when another
output has been chosen.

The place for the sunset times is the one given with `--location`, else the coordinates GNOME last stored for its
night light, else the city of the system time zone from the tz database. The last is only as close as that city
is: within one zone the sunset can differ by a quarter of an hour or more. The place is passed to the engine
rounded to a tenth of a degree. The setting acts only while the visual response is on, since the engine is what
drives the backlight. Settings are in `~/.config/kbviz/settings.json`;
start at login is a file in `~/.config/autostart`.

## Layout

- `kbviz.py`: the engine.
- `kbviz-tray.py`: the panel indicator.
- `test/`: the 20 s test track (WAV and MP3) and the source of its web page.
- `measure/`: capture and analysis scripts behind the timing figures. Most take the `measure` folder as the
  first argument and a capture prefix such as `measure/captures/t3` as the second.
- `measure/captures/`: data from each run. Text logs are tracked. Camera row data and audio recordings are
  ignored by git and exist on disk only.

## Measurement scripts

Shared: `lab.py` (camera controls, capture loading), `analyze.py` (frame times, tick fit, edges), `kbdrive.py`
(timed LED writes), `camctl.py`, `cap.sh`, `cap2.sh`, `reduce.py`, `rowstat.py`, `tone.json`.

Speaker latency: `clicks.py` (click track), `avprobe.py` (microphone against output monitor), `qtest.py`
(same across buffer sizes), `calcam.py` (camera clock offset).

Sync checks: `synctest.py` and `exp7.py` with `camsync.py` (click track, runs `la` and `e11`), `drumsync.py`
(drum track from the engine log, runs `e12` and `e13`), `hs_cap.py` and `hs_an.py` (real music, runs `h1` and `h2`),
`tt_run.sh` with `tt_watch.py` and `tt_an.py` (test track, runs `t0`, `t2`, `t3`; `t3` is the external player).

Test track: `synth.py` generates it and holds the event list. `offline.py` prints what the detector makes of it.

Hit selection, without sound: `trials.py` writes a 26 s stream of onset pairs (hat then snare at several gaps and
the like) with its truth list, `feed.py` pipes it into `kbviz.py live --stdin` in real time, and `events.py` reports
what each trial got (runs `sel-0`, `sel-80`, `sel-140`). `drumsync.py` takes a playback volume as an optional
fourth argument; at 0.15 the hi-hats were too quiet to be detected. Runs `d80` and `d140` are the drum
track after these changes.

Smart mode: `smart.py` scores a recording with smart mode off and on. `captures/video-3ilbzSRA9xE.labels.json`
holds the spans used for the test video (talking, music, talk over a beat) and how to fetch its audio; the
spans were picked from the caption track and from which passages keep a beat, not by ear. On that video
talking went from 2.68 to 0.26 flashes a second and the music passages from 3.00 to 2.81; the real-music
captures `h1` and `h2` and the drum track kept 97 to 100% of their flashes. Run `d140s` is the drum track
played with smart mode on.

Earlier work on the tick period and the rendering, not rerun since the engine changed: `exp1.py` to `exp6.py`,
`verify.py`, `eye.py`, `render.py`, `kbpwm.py`, `chunks.py`, runs `e1` to `e10`, `sq50`, `t`.

The scripts assume this machine: camera at `/dev/video4`, its USB port path in `tt_run.sh`, and the PipeWire
node names of the internal speakers and the webcam microphone.
