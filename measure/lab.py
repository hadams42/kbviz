"""Shared helpers: camera controls, waiting for the capture to start, loading a capture."""
import fcntl, os, struct, sys, time
S_CTRL, G_CTRL = 0xC008561C, 0xC008561B
AE, EXP, DYN, AWB, GAIN = 0x009a0901, 0x009a0902, 0x009a0903, 0x0098090c, 0x00980913
H = 720

class Cam:
    def __init__(self, dev='/dev/video4'): self.fd = os.open(dev, os.O_RDWR)
    def set(self, cid, val): fcntl.ioctl(self.fd, S_CTRL, struct.pack('Ii', cid, val))
    def get(self, cid): return struct.unpack('Ii', fcntl.ioctl(self.fd, G_CTRL, struct.pack('Ii', cid, 0)))[1]

def wait_stream(prefix, frames=4, timeout=8):
    t = time.monotonic()
    while time.monotonic() - t < timeout:
        try:
            if os.path.getsize(prefix + '.raw') >= frames * H: return True
        except OSError: pass
        time.sleep(0.01)
    sys.exit('camera stream did not start')

def load(prefix):
    d = open(prefix + '.raw', 'rb').read(); n = len(d) // H
    pts = [float(x) for x in open(prefix + '.pts')][:n]
    return [d[i*H:(i+1)*H] for i in range(n)], pts
