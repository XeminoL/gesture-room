import argparse
import threading
import time
from datetime import datetime
from pathlib import Path

import serial

BAUD_RATE = 115200
SKIP_PREFIXES = ("sample,", "heartbeat")


def watch(name, port, stop_at, log, lock):
    link = serial.Serial()
    link.port = port
    link.baudrate = BAUD_RATE
    link.timeout = 0.2
    link.dtr = False
    link.rts = False
    with link:
        while time.monotonic() < stop_at:
            line = link.readline().decode("utf-8", errors="replace").strip()
            if not line or line.startswith(SKIP_PREFIXES):
                continue
            stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            with lock:
                log.write(f"{stamp} {name}: {line}\n")
                log.flush()


def main():
    parser = argparse.ArgumentParser(description="Log gesture results from the wand and the hub")
    parser.add_argument("--wand", required=True)
    parser.add_argument("--hub", required=True)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    stop_at = time.monotonic() + args.seconds
    lock = threading.Lock()
    with args.log.open("w", encoding="utf-8") as log:
        threads = [threading.Thread(target=watch, args=(name, port, stop_at, log, lock))
                   for name, port in (("wand", args.wand), ("hub", args.hub))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()


if __name__ == "__main__":
    main()
