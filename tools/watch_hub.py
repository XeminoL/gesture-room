import argparse
import time
from datetime import datetime
from pathlib import Path

import serial

BAUD_RATE = 115200
SKIP_PREFIXES = ("sample,", "heartbeat")


def main():
    parser = argparse.ArgumentParser(description="Log what the hub receives without touching the wand port")
    parser.add_argument("--hub", required=True)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    hub = serial.Serial()
    hub.port = args.hub
    hub.baudrate = BAUD_RATE
    hub.timeout = 0.2
    hub.dtr = False
    hub.rts = False
    stop_at = time.monotonic() + args.seconds
    with hub, args.log.open("w", encoding="utf-8") as log:
        while time.monotonic() < stop_at:
            line = hub.readline().decode("utf-8", errors="replace").strip()
            if not line or line.startswith(SKIP_PREFIXES):
                continue
            log.write(f"{datetime.now().strftime('%H:%M:%S')} {line}\n")
            log.flush()


if __name__ == "__main__":
    main()