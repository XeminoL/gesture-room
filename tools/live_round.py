import argparse
import subprocess
import sys
import threading
import time
from pathlib import Path

import serial

BAUD_RATE = 115200
TOOLS = Path(__file__).resolve().parent


def watch_wand(port, stop, results):
    link = serial.Serial()
    link.port = port
    link.baudrate = BAUD_RATE
    link.timeout = 0.2
    link.dtr = False
    link.rts = False
    with link:
        while not stop.is_set():
            line = link.readline().decode("utf-8", errors="replace").strip()
            if line.startswith("# gesture") and "too short" not in line:
                results.append(line.split()[2:4])


def main():
    parser = argparse.ArgumentParser(description="Record one label through the hub and log the wand predictions")
    parser.add_argument("--wand", required=True)
    parser.add_argument("--hub", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    stop = threading.Event()
    results = []
    watcher = threading.Thread(target=watch_wand, args=(args.wand, stop, results))
    watcher.start()
    subprocess.run([sys.executable, "-u", str(TOOLS / "record_gestures.py"), "--port", args.hub,
                    "--label", args.label, "--count", str(args.count), "--output", str(args.output)], check=True)
    time.sleep(0.5)
    stop.set()
    watcher.join()
    hits = sum(1 for label, _ in results if label == args.label)
    print(f"wand predictions for '{args.label}': {len(results)} classified, {hits} correct")
    for label, confidence in results:
        print(f"  {label} {confidence}")


if __name__ == "__main__":
    main()
