"""Write a raw 16 kHz mono s16 file to stdout at real-time pace, in the chunk size pw-record delivers (10.7 ms),
so `kbviz.py live --stdin` can be exercised without any sound from the speakers.

    python3 feed.py file.s16 | sudo python3 kbviz.py live --stdin --lookahead-ms 140 --events out.jsonl
"""
import os, sys, time
d = open(sys.argv[1], 'rb').read(); out = sys.stdout.fileno(); sent = 0; k = 0
t0 = time.monotonic() + 0.5
while sent < len(d) // 2:
    k += 1; upto = min(len(d) // 2, round(k * 512 / 3))      # 512 frames at 48 kHz are 170.67 samples at 16 kHz
    while time.monotonic() < t0 + upto / 16000: time.sleep(0.0005)   # a chunk is delivered when its last sample exists
    try: os.write(out, d[sent * 2:upto * 2])
    except BrokenPipeError: break
    sent = upto
