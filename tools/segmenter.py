import numpy as np

START_DPS = 120.0
STOP_DPS = 40.0
QUIET_SAMPLES = 8
PRE_ROLL = 5
MAX_SAMPLES = 150
MIN_SAMPLES = 12
COOLDOWN_SAMPLES = 40


class Segmenter:
    """Cut a 100 Hz IMU stream into motion segments; the wand runs the same rules in C++."""

    def __init__(self):
        self.history = []
        self.segment = None
        self.quiet = 0
        self.cooldown = 0

    def push(self, sample):
        speed = float(np.linalg.norm(sample[3:]))
        finished = None
        if self.segment is None:
            if self.cooldown > 0:
                self.cooldown -= 1
            elif speed > START_DPS:
                self.segment = list(self.history[-PRE_ROLL:])
                self.quiet = 0
        if self.segment is not None:
            self.segment.append(sample)
            self.quiet = self.quiet + 1 if speed < STOP_DPS else 0
            if self.quiet >= QUIET_SAMPLES or len(self.segment) >= MAX_SAMPLES:
                if len(self.segment) >= MIN_SAMPLES:
                    finished = np.array(self.segment, dtype=np.float32)
                self.segment = None
                self.cooldown = COOLDOWN_SAMPLES
        self.history.append(sample)
        del self.history[:-PRE_ROLL]
        return finished


def segments_in(stream):
    segmenter = Segmenter()
    found = []
    for sample in stream:
        segment = segmenter.push(sample)
        if segment is not None:
            found.append(segment)
    return found


def crop(recording):
    """Main motion segment inside a button-held recording, padded so a short take still ends."""
    padded = np.vstack([recording, np.tile(recording[-1:] * [1, 1, 1, 0, 0, 0], (QUIET_SAMPLES + 1, 1))])
    found = segments_in(padded)
    if not found:
        return None
    return max(found, key=lambda s: np.abs(s[:, 3:]).sum())
