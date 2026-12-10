"""Run the Gesture Room simulator as a CoreIOT HTTPS device (no ESP32 needed).

Uses the access token of the *Gesture Room Simulator* device. The token is read
from a hidden prompt and is never printed or written to the project directory.
"""

import argparse
import json
import sqlite3
import sys
import threading
import time
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from room_state import DEFAULT_DB, RoomStore


def validate_host(host):
    parsed = urlsplit(host)
    if parsed.scheme == "https" and parsed.hostname:
        pass
    elif parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        pass
    else:
        raise ValueError("Use HTTPS for CoreIOT; HTTP is allowed only on localhost")
    if parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Host must be an origin such as https://app.coreiot.io")
    return host.rstrip("/")


class DeviceHTTP:
    def __init__(self, host, token):
        self.base = validate_host(host) + "/api/v1/" + quote(token, safe="")
        self.opener = build_opener(NoRedirect)

    def request(self, resource, data=None, *, timeout=10):
        body = None if data is None else json.dumps(data, allow_nan=False).encode("utf-8")
        request = Request(
            self.base + "/" + resource,
            data=body,
            headers={"Content-Type": "application/json"},
            method="GET" if data is None else "POST",
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                payload = response.read()
                if not payload.strip():
                    return None
                try:
                    return json.loads(payload)
                except json.JSONDecodeError:
                    return payload.decode("utf-8", errors="replace")
        except HTTPError as exc:
            # urllib exceptions include the token-bearing URL; do not print them.
            raise RuntimeError(f"CoreIOT returned HTTP {exc.code} for {resource.split('/')[0]}") from None
        except URLError as exc:
            reason = getattr(exc, "reason", None)
            safe_reason = type(reason).__name__ if reason is not None else "connection error"
            raise RuntimeError(f"CoreIOT connection failed ({safe_reason})") from None
        except OSError as exc:
            raise RuntimeError(f"CoreIOT connection failed ({type(exc).__name__})") from None

    def telemetry(self, event, *, snapshot=False):
        values = {key: value for key, value in event["state"].items() if value is not None}
        if not snapshot and event["action"] != "environment":
            values.pop("temperature", None)
            values.pop("humidity", None)
        data = values if snapshot else {"ts": event["ts"], "values": values}
        self.request("telemetry", data)


def handle_rpc(store, call):
    if not isinstance(call, dict) or type(call.get("id")) is not int:
        raise ValueError("Invalid RPC request")
    method = call.get("method")
    params = call.get("params")
    if method == "getState":
        method = "getLight"
    elif method == "setState":
        method = "setLight"
    if isinstance(params, str):
        if method == "setFanLevel" and params in ("0", "1", "2", "3"):
            params = int(params)
        elif method == "setLight" and params in ("true", "false"):
            params = params == "true"

    if method == "getLight":
        result = store.latest()["state"]["lightOn"]
    elif method == "getFanLevel":
        result = store.latest()["state"]["fanLevel"]
    elif method in ("setLight", "setFanLevel", "ensureFanOn"):
        try:
            state = store.apply(method, params, source="CoreIOT")["state"]
            result = state["lightOn"] if method == "setLight" else state["fanLevel"]
        except ValueError as exc:
            result = {"error": str(exc)}
    else:
        result = {"error": "Unknown RPC method"}
    return call["id"], method, result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def publish_changes(device, store, stop, previous_id):
    while not stop.is_set():
        try:
            for event in store.after(previous_id):
                device.telemetry(event)
                previous_id = event["id"]
                print(f"CoreIOT received local event #{previous_id}", flush=True)
        except (RuntimeError, OSError, sqlite3.Error) as exc:
            print(f"Telemetry retry: {exc}", file=sys.stderr, flush=True)
            stop.wait(3)
        stop.wait(0.25)


def serve(device, store):
    snapshot = store.latest()
    device.telemetry(snapshot, snapshot=True)
    print("CoreIOT HTTPS connected. Keep this window open for remote controls. Ctrl+C to stop.", flush=True)
    stop = threading.Event()
    writer = threading.Thread(target=publish_changes, args=(device, store, stop, snapshot["id"]), daemon=True)
    writer.start()
    try:
        while True:
            try:
                call = device.request("rpc?timeout=20000", timeout=25)
                if call:
                    rpc_id, method, result = handle_rpc(store, call)
                    device.request("rpc/" + str(rpc_id), result)
                    print(f"CoreIOT RPC {method}: {result}", flush=True)
            except (RuntimeError, ValueError, OSError, sqlite3.Error) as exc:
                print(f"RPC retry: {exc}", file=sys.stderr, flush=True)
                stop.wait(3)
    finally:
        stop.set()
        writer.join(timeout=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="https://app.coreiot.io")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--once", action="store_true", help="Send current simulator values and exit")
    args = parser.parse_args()
    try:
        token = getpass("Gesture Room Simulator access token: ").strip()
        if not token:
            parser.error("Enter the Gesture Room Simulator device access token")
        device = DeviceHTTP(args.host, token)
        store = RoomStore(args.db)
        if args.once:
            device.telemetry(store.latest(), snapshot=True)
            print("Sent simulated room state to CoreIOT", flush=True)
        else:
            serve(device, store)
    except KeyboardInterrupt:
        return 0
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(f"CoreIOT HTTPS error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
