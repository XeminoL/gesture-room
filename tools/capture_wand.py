import argparse
import time
from pathlib import Path

import serial


def main():
    parser = argparse.ArgumentParser(description="Keep the wand port open and save everything it prints, crash dumps included")
    parser.add_argument("--port", required=True)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    wand = serial.Serial()
    wand.port = args.port
    wand.baudrate = 115200
    wand.timeout = 0.2
    wand.dtr = False
    wand.rts = False
    stop_at = time.monotonic() + args.seconds
    with wand, args.log.open("wb") as log:
        while time.monotonic() < stop_at:
            data = wand.read(4096)
            if data:
                log.write(data)
                log.flush()


if __name__ == "__main__":
    main()