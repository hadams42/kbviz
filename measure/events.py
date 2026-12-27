"""Summarise a kbviz --events file. With a truth list from trials.py, also say what each trial got.

    python3 events.py run.jsonl [run.trials.json]

Times are on the host monotonic clock. A flash record's t is the intended write time of its tick; the light
follows a mean 5.7 ms later (latch_ms in the start record).
"""
import json, sys
rec = [json.loads(l) for l in open(sys.argv[1])]
by = {}
for r in rec: by.setdefault(r['ev'], []).append(r)
start = by['start'][0]; latch = start['latch_ms'] / 1000; look0 = start.get('lookahead_ms', 0) / 1000
med = lambda v: sorted(v)[len(v) // 2]
on = {r['id']: r for r in by.get('onset', [])}; fl = {r['id']: r for r in by.get('flash', []) if r['id'] is not None}
raised = {}
for r in by.get('boost', []): raised[r['id']] = max(raised.get(r['id'], 0), r['s'])
print(f"look-ahead {start.get('lookahead_ms', 0):.0f} ms, speaker latency {start.get('output_latency_ms', '-')} ms, "
      f"loopback setting {start.get('loopback_setting_ms')} ms, output {start.get('sink')}")
for r in by.get('audio', []): print(f"  output buffer {r['quantum']} samples at {r['rate']} Hz (calibrated at {start.get('calibrated_quantum')})")
d = by.get('delay', [])
if d: print(f"  music delay measured {len(d)} times: last {d[-1]['ms']} ms, range {min(r['ms'] for r in d)}..{max(r['ms'] for r in d)}")
acts = {}
for r in on.values(): acts[r['action']] = acts.get(r['action'], 0) + 1
print(f"{len(on)} onsets: " + ', '.join(f'{v} {k}' for k, v in sorted(acts.items(), key=lambda kv: -kv[1])))
drops = {}
for r in by.get('drop', []): drops[r['why']] = drops.get(r['why'], 0) + 1
print(f"{len(by.get('flash', []))} flashes; booked strikes dropped later: " + (', '.join(f'{v} {k}' for k, v in drops.items()) or 'none'))
leads = [r['lead'] for r in on.values() if 'lead' in r]
if leads: print(f"  ticks between booking a flash and its tick: least {min(leads)}, median {med(leads)}; booked with under 3 ticks: {sum(l < 3 for l in leads)}")
err = [(fl[i]['t'] + latch - (on[i]['t'] + on[i]['look_ms'] / 1000)) * 1000 for i in fl if i in on and 'look_ms' in on[i]]
if err: print(f"  light minus the moment its sound is due: median {med(err):+.1f} ms, range {min(err):+.1f}..{max(err):+.1f} ({len(err)} flashes)")
w = [r for r in by.get('flash', []) if r['late_us'] is not None]
if w: print(f"  flash writes: started {med([r['late_us'] for r in w])} us after the tick (worst {max(r['late_us'] for r in w)}), took {med([r['write_us'] for r in w])} us (worst {max(r['write_us'] for r in w)})")
dark = {}
for r in by.get('flash', []): dark[r['dark_ticks']] = dark.get(r['dark_ticks'], 0) + 1
print('  dark ticks placed before a flash: ' + ', '.join(f'{k} ticks x{v}' for k, v in sorted(dark.items())))
e = by.get('end', [{}])[-1]
if e: print(f"  {e.get('writes')} LED writes in {e.get('n')} ticks, {e.get('late')} started more than 0.4 ms late (worst {e.get('worst_us')} us)")
if by.get('ignored'):
    why = {}
    for r in by['ignored']: why[(r['band'], r['why'])] = why.get((r['band'], r['why']), 0) + 1
    print('  smart mode turned down: ' + ', '.join(f'{v} {b} ({w})' for (b, w), v in sorted(why.items())))
if by.get('kind'): print('  taken for: ' + ' '.join(f"{r['kind']}@{r['n'] * by['clock'][0]['tick']:.1f}s" for r in by['kind']))
if by.get('state'): print('  states: ' + ' '.join(f"{r['state']}@{r['n'] * by['clock'][0]['tick']:.1f}s" for r in by['state']))

if len(sys.argv) > 2:
    truth = json.load(open(sys.argv[2]))
    first = min(on.values(), key=lambda r: r['t']); a0 = first['t'] - truth[0]['t']      # arrival time of file time 0
    look = look0
    trials = {}
    for ev in truth: trials.setdefault(ev['trial'], []).append(ev)
    print('\nper trial: what was done with each onset, and where the light came on relative to each sound (ms, + = light late)')
    for label, evs in trials.items():
        if label == 'warm-up': continue
        lo = a0 + min(e['t'] for e in evs) - 0.03; hi = a0 + max(e['t'] for e in evs) + 0.12
        o = sorted((r for r in on.values() if lo <= r['t'] < hi), key=lambda r: r['t'])
        f = sorted((r for r in by.get('flash', []) if lo + look <= r['t'] + latch < hi + look + 0.05), key=lambda r: r['t'])
        acts = ', '.join(f"{r['band']} {r['s']:.2f} {r['action']}" for r in o) or 'no onset'
        dr = ', '.join(f"{on[r['id']]['band']} dropped ({r['why']})" for r in by.get('drop', []) if r['id'] in {q['id'] for q in o})
        fs = []
        for r in f:
            t_light = r['t'] + latch - look - a0
            near = min(evs, key=lambda e: abs(t_light - e['t']))
            fs.append(f"{near['name']} {(t_light - near['t']) * 1000:+.0f} (strength {r['s']:.2f}{', raised to %.2f after lighting' % raised[r['id']] if r['id'] in raised else ''}, {r['on_ticks']} ticks on, {r['dark_ticks']} dark before)")
        print(f"  {label}\n      onsets: {acts}{'; ' + dr if dr else ''}\n      flash:  {'; '.join(fs) or 'none'}")
