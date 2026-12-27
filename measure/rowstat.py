import sys
p = sys.argv[1]; d = open(p + '.raw', 'rb').read(); H = 720; n = len(d) // H
pts = [float(x) for x in open(p + '.pts')]
fr = [d[i*H:(i+1)*H] for i in range(n)][3:]
means = [sum(f) / H for f in fr]; last = fr[-1]
dt = [b - a for a, b in zip(pts[3:], pts[4:])]
print(f'{sys.argv[2]} frames={n} dt={1000*min(dt):.1f}..{1000*max(dt):.1f}ms mean={sum(means)/len(means):.1f} (frame-to-frame {min(means):.1f}..{max(means):.1f}) rows: min={min(last)} max={max(last)} top={sum(last[:60])/60:.0f} mid={sum(last[330:390])/60:.0f} bottom={sum(last[660:])/60:.0f}')
