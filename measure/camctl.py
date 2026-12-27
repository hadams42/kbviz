import fcntl, os, struct, sys
QUERYCTRL, G_CTRL, S_CTRL, NEXT = 0xC0445624, 0xC008561B, 0xC008561C, 0x80000000
fd = os.open(sys.argv[1], os.O_RDWR)
def listing():
    cid = NEXT
    while True:
        buf = bytearray(struct.pack('II32siiiiI8x', cid, 0, b'', 0, 0, 0, 0, 0))
        try: fcntl.ioctl(fd, QUERYCTRL, buf)
        except OSError: break
        i, typ, name, mn, mx, step, dflt, flags = struct.unpack('II32siiiiI8x', buf)
        try: val = struct.unpack('Ii', fcntl.ioctl(fd, G_CTRL, struct.pack('Ii', i, 0)))[1]
        except OSError: val = None
        print(f'0x{i:08x} {name.rstrip(b"\0").decode():32s} min={mn} max={mx} default={dflt} value={val} flags=0x{flags:x}')
        cid = i | NEXT
if len(sys.argv) == 2: listing()
for a in sys.argv[2:]:
    k, v = a.split('='); fcntl.ioctl(fd, S_CTRL, struct.pack('Ii', int(k, 16), int(v)))
