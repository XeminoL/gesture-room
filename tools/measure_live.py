"""Prompt gestures one by one and measure, from the hub's serial port, what was recognised and how long the
room took to answer.

Latency here runs from the hub publishing the gesture to the hub receiving the new room state, so it covers
MQTT to the laptop, the relay bridge switching the relay and its report back. It does not include the time the
wand needs to notice the end of the motion (8 quiet samples, 80 ms) or the radio hop from wand to hub.
"""
import argparse
import random
import statistics
import time
from datetime import datetime
from pathlib import Path

import serial

BAUD_RATE = 115200
PROMPT_SECONDS = 5.0
STATE_WAIT_SECONDS = 8.0
GESTURES = ("circle", "flick")


def open_hub(port):
    hub = serial.Serial()
    hub.port = port
    hub.baudrate = BAUD_RATE
    hub.timeout = 0.05
    hub.dtr = False
    hub.rts = False
    hub.open()
    return hub


def read_lines(hub, seconds, stop_on=None):
    """Yield (time, line) until the time runs out or a line starts with stop_on."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        line = hub.readline().decode("utf-8", errors="replace").strip()
        if not line:
            continue
        now = time.monotonic()
        yield now, line
        if stop_on and line.startswith(stop_on):
            return


def run_round(hub, expected, log):
    print(f"\n>>> do one {expected.upper()} now", flush=True)
    hub.reset_input_buffer()
    recognised, sent_at, answered_at = None, None, None
    for now, line in read_lines(hub, PROMPT_SECONDS, stop_on="# gesture"):
        if line.startswith("# gesture"):
            recognised = line.split()[2].rstrip(",")
            sent_at = now if "published" in line else None
    if sent_at is not None:
        for now, line in read_lines(hub, STATE_WAIT_SECONDS, stop_on="# room"):
            if line.startswith("# room"):
                answered_at = now
    latency_ms = None if answered_at is None else round((answered_at - sent_at) * 1000)
    verdict = "ok" if recognised == expected else ("missed" if recognised is None else f"wrong ({recognised})")
    print(f"    {verdict}" + ("" if latency_ms is None else f", room answered in {latency_ms} ms"), flush=True)
    log.write(f"{datetime.now():%H:%M:%S},{expected},{recognised or ''},{'' if latency_ms is None else latency_ms}\n")
    log.flush()
    # give the hand time to come back to rest before the next prompt
    time.sleep(1.5)
    return recognised, latency_ms


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hub", required=True)
    parser.add_argument("--per-gesture", type=int, default=10)
    parser.add_argument("--idle-seconds", type=int, default=30,
                        help="at the end, move normally for this long; any command counts as a false trigger")
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    order = [g for g in GESTURES for _ in range(args.per_gesture)]
    random.Random(args.seed).shuffle(order)
    results = []
    with open_hub(args.hub) as hub, args.log.open("w", encoding="utf-8") as log:
        log.write("time,expected,recognised,latency_ms\n")
        print(f"{len(order)} prompts in shuffled order. Keep still between prompts.", flush=True)
        time.sleep(2)
        for expected in order:
            results.append((expected, *run_round(hub, expected, log)))
        false_triggers = 0
        if args.idle_seconds:
            print(f"\n>>> now move NORMALLY for {args.idle_seconds} s: pick up, put down, turn, point. No gestures.",
                  flush=True)
            hub.reset_input_buffer()
            for _, line in read_lines(hub, args.idle_seconds):
                if line.startswith("# gesture"):
                    false_triggers += 1
                    print(f"    false trigger: {line}", flush=True)
                    log.write(f"{datetime.now():%H:%M:%S},idle,{line.split()[2].rstrip(',')},\n")
    print("\n=== summary ===")
    for gesture in GESTURES:
        rows = [r for r in results if r[0] == gesture]
        hits = sum(1 for r in rows if r[1] == gesture)
        print(f"{gesture:6s} {hits}/{len(rows)} recognised")
    latencies = [r[2] for r in results if r[2] is not None]
    if latencies:
        latencies.sort()
        p90 = latencies[min(len(latencies) - 1, int(0.9 * len(latencies)))]
        print(f"room answer: median {statistics.median(latencies):.0f} ms, 90% under {p90} ms, "
              f"min {latencies[0]} ms, max {latencies[-1]} ms ({len(latencies)} samples)")
    if args.idle_seconds:
        print(f"false triggers in {args.idle_seconds} s of normal movement: {false_triggers}")


if __name__ == "__main__":
    main()