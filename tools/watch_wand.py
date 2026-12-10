import argparse
import time
from datetime import datetime
from pathlib import Path

import serial

BAUD_RATE = 115200
GESTURE_PREFIX = "# gesture "


def main():
    parser = argparse.ArgumentParser(description="Show every motion the wand classifies, with its confidence")
    parser.add_argument("--port", required=True)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    wand = serial.Serial()
    wand.port = args.port
    wand.baudrate = BAUD_RATE
    wand.timeout = 0.2
    wand.dtr = False
    wand.rts = False
    stop_at = time.monotonic() + args.seconds
    print("waiting for motions, Ctrl+C is not needed: the script stops by itself", flush=True)
    with wand, args.log.open("w", encoding="utf-8") as log:
        while time.monotonic() < stop_at:
            line = wand.readline().decode("utf-8", errors="replace").strip()
            if not line.startswith(GESTURE_PREFIX):
                continue
            entry = f"{datetime.now().strftime('%H:%M:%S')} {line[len(GESTURE_PREFIX):]}"
            print(entry, flush=True)
            log.write(entry + "\n")
            log.flush()


if __name__ == "__main__":
    main()