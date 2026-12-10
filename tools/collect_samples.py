"""Save one labeled MPU6050 gesture recording from the wand's Serial output."""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
import time
from datetime import datetime
from pathlib import Path


HEADER = ("t_ms", "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps")
LABELS = ("idle", "circle", "flick")


def parse_sample(line: str) -> tuple[str, ...] | None:
    """Ignore firmware diagnostics and reject malformed sample rows."""
    line = line.strip()
    if not line or line.startswith("#") or line == ",".join(HEADER):
        return None
    row = next(csv.reader([line]))
    # Some wand builds append one auxiliary numeric field after the six IMU axes.
    # Keep the recorded CSV format stable for training by discarding that field.
    if len(row) not in (len(HEADER), len(HEADER) + 1):
        return None
    try:
        timestamp = int(row[0])
        values = [float(value) for value in row[1:len(HEADER)]]
        if len(row) == len(HEADER) + 1 and not math.isfinite(float(row[-1])):
            return None
    except ValueError:
        return None
    if timestamp < 0 or not all(math.isfinite(value) for value in values):
        return None
    return tuple([str(timestamp), *(str(value) for value in values)])


def demo_samples(label: str, seconds: float):
    """Yield synthetic rows for checking the recording workflow only."""
    count = max(1, round(seconds * 100))
    for i in range(count):
        phase = 2 * math.pi * i / max(1, count)
        if label == "circle":
            values = (0.35 * math.cos(phase), 0.35 * math.sin(phase), 1.0,
                      15.0 * math.cos(phase), 15.0 * math.sin(phase), 90.0)
        elif label == "flick":
            pulse = math.sin(math.pi * min(i / max(1, count // 3), 1)) if i < count // 3 else 0.0
            values = (1.2 * pulse, 0.0, 1.0, 0.0, 120.0 * pulse, 0.0)
        else:
            values = (0.005 * math.sin(phase), 0.0, 1.0, 0.0, 0.0, 0.0)
        yield (str(i * 10), *(f"{value:.3f}" for value in values))


def serial_samples(port: str, baud: int, seconds: float):
    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install pyserial first: python -m pip install pyserial") from exc
    with serial.Serial(port, baudrate=baud, timeout=0.25) as connection:
        # Opening the port may reset the ESP32. Wait for its ready message, or
        # briefly for a board that was already running before sending 's'.
        ready_deadline = time.monotonic() + 3.0
        while time.monotonic() < ready_deadline:
            line = connection.readline().decode("utf-8", errors="replace")
            if line.startswith("# imu ready"):
                break

        connection.write(b"s")
        ack_deadline = time.monotonic() + 5.0
        while time.monotonic() < ack_deadline:
            line = connection.readline().decode("utf-8", errors="replace")
            if line.startswith("# streaming on"):
                break
            if line.startswith("# streaming off"):
                connection.write(b"s")
        else:
            raise RuntimeError("The wand did not confirm streaming; check firmware and Serial port")

        try:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                line = connection.readline().decode("utf-8", errors="replace")
                sample = parse_sample(line)
                if sample is not None:
                    yield sample
        finally:
            connection.write(b"s")


def file_samples(path: Path):
    """Read a saved copy of the wand's Serial output."""
    with path.open(encoding="utf-8-sig") as handle:
        for line in handle:
            sample = parse_sample(line)
            if sample is not None:
                yield sample


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip()).strip("_")
    if not cleaned:
        raise ValueError("Person must contain a letter or digit")
    return cleaned.lower()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="Generate fake data to verify CSV saving")
    source.add_argument("--port", help="Serial port, for example COM5")
    source.add_argument("--input", type=Path, help="Replay a saved Serial text log")
    parser.add_argument("--label", choices=LABELS, required=True)
    parser.add_argument("--person", required=True, help="Short identifier, for example person1")
    parser.add_argument("--seconds", type=float, default=2.0)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--output", type=Path, help="Output directory; defaults to data/demo, data/replay, or data/raw")
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error("--seconds must be a finite positive number")
    if args.baud <= 0:
        parser.error("--baud must be positive")
    try:
        person = safe_name(args.person)
    except ValueError as exc:
        parser.error(str(exc))

    default_subdir = "demo" if args.demo else "replay" if args.input else "raw"
    output_dir = args.output or Path("data") / default_subdir
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{args.label}_{person}_{datetime.now():%Y%m%d_%H%M%S}"
    path = output_dir / f"{stem}.csv"
    suffix = 2
    while path.exists():
        path = output_dir / f"{stem}_{suffix}.csv"
        suffix += 1

    if args.demo:
        samples = demo_samples(args.label, args.seconds)
    elif args.input:
        samples = file_samples(args.input)
    else:
        samples = serial_samples(args.port, args.baud, args.seconds)
    try:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            count = 0
            for row in samples:
                writer.writerow(row)
                count += 1
    except (OSError, RuntimeError) as exc:
        path.unlink(missing_ok=True)
        print(f"Recording failed: {exc}", file=sys.stderr)
        return 1
    if count == 0:
        path.unlink(missing_ok=True)
        print("No valid MPU6050 samples received; no CSV saved.", file=sys.stderr)
        return 1
    print(f"Saved {count} {args.label} samples to {path}")
    if args.demo:
        print("Demo data is synthetic; do not use it to train or evaluate the model.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
