import argparse
import time
from datetime import datetime
from pathlib import Path

import serial

BAUD_RATE = 115200
SKIP_PREFIXES = ("sample,", "heartbeat")


def main():
    parser = argparse.ArgumentParser(description="Show and log what the hub receives without touching the wand port")
    parser.add_argument("--hub", required=True)
    parser.add_argument("--seconds", type=int, default=600, help="0 runs until Ctrl+C")
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--all", action="store_true", help="also show heartbeats, to see that the wand is alive")
    args = parser.parse_args()
    hub = serial.Serial()
    hub.port = args.hub
    hub.baudrate = BAUD_RATE
    hub.timeout = 0.2
    hub.dtr = False
    hub.rts = False
    stop_at = time.monotonic() + args.seconds if args.seconds > 0 else float("inf")
    with hub, args.log.open("w", encoding="utf-8") as log:
        try:
            while time.monotonic() < stop_at:
                line = hub.readline().decode("utf-8", errors="replace").strip()
                skipped = ("sample,",) if args.all else SKIP_PREFIXES
                if not line or line.startswith(skipped):
                    continue
                entry = f"{datetime.now().strftime('%H:%M:%S')} {line}"
                print(entry, flush=True)
                log.write(entry + "\n")
                log.flush()
        except KeyboardInterrupt:
            # Ctrl+C still closes the port cleanly, so Windows does not keep it locked
            print("stopped", flush=True)

if __name__ == "__main__":
    main()