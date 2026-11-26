import argparse
import random
import time
from pathlib import Path

import serial

from record_gestures import BAUD_RATE, DEFAULT_OUTPUT, MIN_SAMPLES, READ_TIMEOUT_SECONDS, SEGMENT_GAP_SECONDS, \
    parse_sample, save_segment

LABELS = ["up", "down", "left", "right", "idle"]


def make_sequence(per_label, seed):
    sequence = [label for label in LABELS for _ in range(per_label)]
    random.Random(seed).shuffle(sequence)
    return sequence


def record(port, sequence, output, start):
    hub = serial.Serial()
    hub.port = port
    hub.baudrate = BAUD_RATE
    hub.timeout = READ_TIMEOUT_SECONDS
    hub.dtr = False
    hub.rts = False
    counters = {label: 0 for label in LABELS}
    with hub:
        hub.reset_input_buffer()
        position = start - 1
        rows = []
        current_segment = None
        last_sample_time = time.monotonic()
        print(f"next {position + 1}/{len(sequence)}: {sequence[position]}")
        while position < len(sequence):
            line = hub.readline().decode("utf-8", errors="replace").strip()
            sample = parse_sample(line) if line else None
            gap = time.monotonic() - last_sample_time
            if rows and (gap > SEGMENT_GAP_SECONDS or (sample and sample[0] != current_segment)):
                if len(rows) < MIN_SAMPLES:
                    print(f"too short ({len(rows)} samples), do '{sequence[position]}' again")
                else:
                    label = sequence[position]
                    folder = output / label
                    folder.mkdir(parents=True, exist_ok=True)
                    counters[label] += 1
                    path = save_segment(folder, label, counters[label], rows)
                    position += 1
                    print(f"saved {position}/{len(sequence)} {label}: {path.name} ({len(rows)} samples)")
                    if position < len(sequence):
                        print(f"next {position + 1}/{len(sequence)}: {sequence[position]}")
                rows = []
            if sample is None:
                continue
            current_segment = sample[0]
            rows.append(sample[1])
            last_sample_time = time.monotonic()
    print("done")


def main():
    parser = argparse.ArgumentParser(description="Record gestures in a shuffled order so holding style and time do not "
                                                 "line up with the labels")
    parser.add_argument("--port", required=True)
    parser.add_argument("--per-label", type=int, default=12)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--start", type=int, default=1, help="position to continue from")
    parser.add_argument("--show", action="store_true", help="only print the sequence")
    args = parser.parse_args()
    sequence = make_sequence(args.per_label, args.seed)
    if args.show:
        print(" ".join(sequence))
        return
    record(args.port, sequence, args.output, args.start)


if __name__ == "__main__":
    main()
