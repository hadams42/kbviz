# kbviz

Music visualizer for a USB keyboard (c0f4:07f5) whose backlight is a single on/off LED, the Scroll Lock LED.
The keyboard firmware applies the LED state once per 10.2835 ms tick, so there is no PWM dimming.
The engine makes one on/off decision per tick.

Write-up of the light and audio sync work: https://claude.ai/artifact/Wh88qSULsgdY6tcy5qjYA1

## Run

    sudo python3 kbviz.py live --lookahead-ms 80 -v    # music delayed 60 ms so flashes land on the sound
    sudo python3 kbviz.py live -v                      # no delay, flashes trail the sound
    sudo python3 kbviz.py demo                         # built-in pattern, no audio

Stop it with SIGTERM or Ctrl-C. It restores the keyboard LEDs and the default audio output.
`--output-latency-ms` (default 20) is the speaker latency, calibrated on the internal speakers at a 512-sample PipeWire buffer.

## Layout

- `kbviz.py`: the engine.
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

Earlier work on the tick period and the rendering, not rerun since the engine changed: `exp1.py` to `exp6.py`,
`verify.py`, `eye.py`, `render.py`, `kbpwm.py`, `chunks.py`, runs `e1` to `e10`, `sq50`, `t`.

The scripts assume this machine: camera at `/dev/video4`, its USB port path in `tt_run.sh`, and the PipeWire
node names of the internal speakers and the webcam microphone.
