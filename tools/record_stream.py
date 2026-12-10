import argparse
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import serial

from record_gestures import BAUD_RATE, CSV_HEADER, DEFAULT_OUTPUT, READ_TIMEOUT_SECONDS, parse_sample
from segmenter import Segmenter

STREAM_HEADER = "seq,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps"
SAMPLES_ON = b"r"
SAMPLES_OFF = b"x"
WAND_STREAM_TOGGLE = b"s"
WAND_BOOT_SECONDS = 4


def parse_wand_line(line, counter):
    """The wand prints t_ms,ax,ay,az,gx,gy,gz while streaming over its own USB port."""
    fields = line.split(",")
    if len(fields) != 7:
        return None
    try:
        values = [float(v) for v in fields]
    except ValueError:
        return None
    return counter, values[1:]


def open_hub(port):
    hub = serial.Serial()
    hub.port = port
    hub.baudrate = BAUD_RATE
    hub.timeout = READ_TIMEOUT_SECONDS
    hub.dtr = False
    hub.rts = False
    return hub


def save(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n" + "\n".join(",".join(f"{v:g}" for v in row) for row in rows) + "\n",
                    encoding="utf-8")


def record(port, label, count, seconds, output, from_wand=False):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    segmenter = Segmenter()
    stream = []
    saved = 0
    hub = open_hub(port)
    hub.open()
    try:
        if from_wand:
            # opening the port can restart the C6, give it time to boot before asking for the stream
            time.sleep(WAND_BOOT_SECONDS)
        hub.reset_input_buffer()
        hub.write(WAND_STREAM_TOGGLE if from_wand else SAMPLES_ON)
        stop_at = time.monotonic() + seconds
        print(f"move the wand ('{label}'), {count} segments or {seconds} s")
        while saved < count and time.monotonic() < stop_at:
            line = hub.readline().decode("utf-8", errors="replace").strip()
            if from_wand:
                sample = parse_wand_line(line, len(stream)) if line else None
                if sample is None:
                    continue
                values = sample[1]
            else:
                sample = parse_sample(line) if line else None
                if sample is None:
                    continue
                values = [float(v) for v in sample[1][1:]]
            stream.append([float(sample[1][0])] + values)
            segment = segmenter.push(np.array(values, dtype=np.float32))
            if segment is None:
                continue
            saved += 1
            rows = [[i] + list(map(float, r)) for i, r in enumerate(segment)]
            save(output / label / f"{label}-{stamp}-s{saved:02d}.csv", CSV_HEADER, rows)
            print(f"saved {saved}: {len(segment)} samples")
    finally:
        hub.write(WAND_STREAM_TOGGLE if from_wand else SAMPLES_OFF)
        hub.close()
        save(output / "_streams" / f"{label}-{stamp}.csv", STREAM_HEADER, stream)
        print(f"done, {saved} segments, {len(stream)} stream samples")


def main():
    parser = argparse.ArgumentParser(description="Cut gestures out of the continuous wand stream and save them")
    parser.add_argument("--port", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--count", type=int, default=25)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--wand", action="store_true", help="read the C6 over its own USB port instead of the hub")
    args = parser.parse_args()
    record(args.port, args.label, args.count, args.seconds, args.output, from_wand=args.wand)


if __name__ == "__main__":
    main()
