import math, struct, sys, wave
SR = 48000; N_CLICK = 12; GAP = 0.3; LEAD = 0.5
def make(path, amp=0.5):
    n = int((LEAD + N_CLICK * GAP + 0.3) * SR); y = [0.0] * n
    for c in range(N_CLICK):
        i0 = int((LEAD + c * GAP) * SR)
        for i in range(int(0.008 * SR)): y[i0 + i] = amp * math.sin(2 * math.pi * 2000 * i / SR) * (1 - i / (0.008 * SR)) ** 0.5
    with wave.open(path, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(b''.join(struct.pack('<hh', int(v * 32767), int(v * 32767)) for v in y))
if __name__ == '__main__': make(sys.argv[1])
