import argparse
import time
from datetime import datetime
from pathlib import Path

import serial

BAUD_RATE = 115200
READ_TIMEOUT_SECONDS = 0.05
SEGMENT_GAP_SECONDS = 0.3
SAMPLE_PREFIX = "sample"
SAMPLE_FIELD_COUNT = 9
CSV_HEADER = "seq,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps"
MIN_SAMPLES = 20
DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "data"


def parse_args():
    parser = argparse.ArgumentParser(description="Save one file per gesture sent by the wand through the hub")
    parser.add_argument("--port", required=True, help="serial port of the YoloUNO hub")
    parser.add_argument("--label", required=True)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


def parse_sample(line):
    fields = line.split(",")
    if len(fields) != SAMPLE_FIELD_COUNT or fields[0] != SAMPLE_PREFIX:
        return None
    return int(fields[1]), fields[2:]


def save_segment(folder, label, index, rows):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = folder / f"{label}-{stamp}-{index:02d}.csv"
    lines = [CSV_HEADER] + [",".join(row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def finish_segment(folder, label, saved, rows):
    if len(rows) < MIN_SAMPLES:
        print(f"too short ({len(rows)} samples), hold the button a bit longer")
        return saved
    saved += 1
    path = save_segment(folder, label, saved, rows)
    sequences = [int(row[0]) for row in rows]
    lost = sequences[-1] - sequences[0] + 1 - len(rows)
    print(f"saved {saved}: {path.name} ({len(rows)} samples, {lost} lost)")
    return saved


def record(port, label, count, output):
    folder = output / label
    folder.mkdir(parents=True, exist_ok=True)
    hub = serial.Serial()
    hub.port = port
    hub.baudrate = BAUD_RATE
    hub.timeout = READ_TIMEOUT_SECONDS
    hub.dtr = False
    hub.rts = False
    with hub:
        hub.reset_input_buffer()
        print(f"hold the wand button while doing '{label}', release when done ({count} times)")
        saved = 0
        current_segment = None
        rows = []
        last_sample_time = time.monotonic()
        while saved < count:
            line = hub.readline().decode("utf-8", errors="replace").strip()
            sample = parse_sample(line) if line else None
            gap = time.monotonic() - last_sample_time
            if rows and (gap > SEGMENT_GAP_SECONDS or (sample and sample[0] != current_segment)):
                saved = finish_segment(folder, label, saved, rows)
                rows = []
            if sample is None:
                continue
            current_segment = sample[0]
            rows.append(sample[1])
            last_sample_time = time.monotonic()
    print(f"done, {saved} files in {folder}")


def main():
    args = parse_args()
    record(args.port, args.label, args.count, args.output)


if __name__ == "__main__":
    main()