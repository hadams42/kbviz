"""Envelope -> one bit per keyboard tick."""
class Modulator:
    """First-order error diffusion on linear light, with a gate so a fading tail ends cleanly instead of strobing."""
    def __init__(self, gate=0.25):
        self.gate = gate; self.err = 0.0
    def step(self, d):
        if d < self.gate:
            self.err = 0.0; return 0
        if d > 0.93:
            self.err = 0.0; return 1
        self.err += d
        if self.err >= 0.5:
            self.err -= 1.0; return 1
        return 0
