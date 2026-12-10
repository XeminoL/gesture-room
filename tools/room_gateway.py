"""Bridge the simulated Gesture Room to local MQTT and the CoreIOT Gateway API."""

import argparse
import asyncio
import json
import os
import queue
import sqlite3
import sys
import time
import uuid
from getpass import getpass
from pathlib import Path

import paho.mqtt.client as mqtt

from room_state import DEFAULT_DB, RoomStore


LOCAL_EVENT = "gesture-room/sim/event"
LOCAL_SENSOR = "gesture-room/sim/tasmota/SENSOR"
LOCAL_STATE = "gesture-room/sim/state"
LOCAL_COMMAND = "gesture-room/sim/command"
CORE_CONNECT = "v1/gateway/connect"
CORE_TELEMETRY = "v1/gateway/telemetry"
CORE_RPC = "v1/gateway/rpc"
DEMO_DEVICE = "Gesture Room Simulator"
DEMO_INPUTS = {
    "circle": {"action": "circle"},
    "flick": {"action": "flick"},
    "cool": {"action": "environment", "value": {"temperature": 26, "humidity": 55}},
    "hot": {"action": "environment", "value": {"temperature": 32, "humidity": 58}},
}


def publish(client, topic, data, *, retain=False):
    return client.publish(topic, json.dumps(data, allow_nan=False), qos=1, retain=retain)


def drive_relays(client, tasmota_topic, state):
    """Relay 1 is the light; relays 2-4 are fan levels 1-3, at most one of them on."""
    commands = [(f"cmnd/{tasmota_topic}/POWER1", state["lightOn"])]
    fan = [(f"cmnd/{tasmota_topic}/POWER{level + 1}", state["fanLevel"] == level) for level in (1, 2, 3)]
    # switch the old fan relay off before the new one comes on
    for topic, on in sorted(commands + fan, key=lambda entry: entry[1]):
        client.publish(topic, "ON" if on else "OFF", qos=1)


def process_local(store, message, *, auto_fan):
    if message.retain:
        return
    event = json.loads(message.payload)
    if not isinstance(event, dict):
        raise ValueError("Expected a JSON event object")
    if message.topic.endswith("/SENSOR"):
        if event.get("TempUnit", "C") != "C":
            raise ValueError("Expected Celsius in the Tasmota reading")
        for name, sensor in event.items():
            if name.upper() in ("DHT20", "AHT20", "AHT2X") and isinstance(sensor, dict):
                store.apply("environment", {
                    "temperature": sensor.get("Temperature"), "humidity": sensor.get("Humidity"),
                }, source="Tasmota", auto_fan=auto_fan)
                return
        raise ValueError("DHT20/AHT20 reading missing")
    action = event.get("action")
    message_id = event.get("id")
    if action not in ("circle", "flick", "environment"):
        raise ValueError("Unknown local MQTT event")
    if not isinstance(message_id, str) or not 1 <= len(message_id) <= 128:
        raise ValueError("An event must have a unique string id (1–128 characters)")
    store.apply(action, event.get("value"), source="MQTT", auto_fan=auto_fan,
                message_id=message_id)


def process_rpc(store, client, message):
    if message.retain:
        return
    envelope = json.loads(message.payload)
    if not isinstance(envelope, dict) or envelope.get("device") != DEMO_DEVICE:
        return
    request = envelope.get("data")
    if not isinstance(request, dict) or type(request.get("id")) is not int:
        return
    method = request.get("method")
    if method == "getState":
        method = "getLight"
    elif method == "setState":
        method = "setLight"
    params = request.get("params")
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
    publish(client, CORE_RPC, {"device": DEMO_DEVICE, "id": request["id"], "data": result})
    print(f"CoreIOT RPC {method}: {result}", flush=True)


def make_client(name, inbox, topic, *, host, port, token=None, tls=False):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if token is not None:
        client.username_pw_set(token)
    if tls:
        client.tls_set()
    client.reconnect_delay_set(1, 20)

    def connected(connection, userdata, flags, reason, properties):
        if reason.is_failure:
            print(f"{name}: MQTT connection rejected ({reason})", flush=True)
            return
        connection.subscribe([(entry, 1) for entry in topic])
        inbox.put((name, None))

    def received(connection, userdata, msg):
        inbox.put((name, msg))

    def failed(connection, userdata):
        print(f"{name}: could not reach {host}:{port}, retrying", flush=True)

    client.on_connect = connected
    client.on_message = received
    client.on_connect_fail = failed
    client.connect_async(host, port, keepalive=30)
    client.loop_start()
    return client


def send_state(client, name, event, *, snapshot=False):
    state = event["state"]
    if name == "Local":
        publish(client, LOCAL_STATE, event, retain=True)
    else:
        values = {key: value for key, value in state.items() if value is not None}
        if not snapshot and event["action"] != "environment":
            for key in ("temperature", "humidity"):
                values.pop(key, None)
        sample = {"values": values}
        if not snapshot:
            sample["ts"] = event["ts"]
        publish(client, CORE_TELEMETRY, {DEMO_DEVICE: [sample]})


def bridge(args, token):
    store = RoomStore(args.db)
    previous = store.latest()
    inbox = queue.Queue()
    clients = {}
    try:
        if args.local_host:
            topics = (LOCAL_EVENT, LOCAL_SENSOR)
            if args.tasmota_topic:
                topics += (f"tele/{args.tasmota_topic}/SENSOR",)
            clients["Local"] = make_client(
                "Local", inbox, topics, host=args.local_host, port=args.local_port
            )
        if args.core_host:
            clients["CoreIOT"] = make_client(
                "CoreIOT", inbox, (CORE_RPC,), host=args.core_host, port=args.core_port,
                token=token, tls=not args.core_plain,
            )
        print("Gesture Room simulator gateway. Ctrl+C to stop.", flush=True)
        while True:
            try:
                name, message = inbox.get(timeout=0.15)
                client = clients[name]
                if message is None:
                    if name == "CoreIOT":
                        publish(client, CORE_CONNECT, {"device": DEMO_DEVICE})
                    send_state(client, name, store.latest(), snapshot=True)
                    if name == "Local" and args.tasmota_topic:
                        drive_relays(client, args.tasmota_topic, store.latest()["state"])
                    print(f"{name}: MQTT connected", flush=True)
                elif name == "CoreIOT":
                    process_rpc(store, client, message)
                else:
                    process_local(store, message, auto_fan=args.auto_fan)
            except queue.Empty:
                pass
            except (ValueError, sqlite3.Error) as exc:
                print(f"MQTT event ignored: {exc}", file=sys.stderr, flush=True)

            for event in store.after(previous["id"]):
                for name, client in clients.items():
                    if client.is_connected():
                        send_state(client, name, event)
                local = clients.get("Local")
                keys = ("lightOn", "fanLevel")
                if local and local.is_connected() and any(
                    event["state"][key] != previous["state"][key] for key in keys
                ):
                    publish(local, LOCAL_COMMAND, {
                        "eventId": event["id"], "simulated": not args.tasmota_topic,
                        **{key: event["state"][key] for key in keys},
                    })
                    if args.tasmota_topic:
                        drive_relays(local, args.tasmota_topic, event["state"])
                print(f'#{event["id"]} {event["source"]}/{event["action"]} '
                      f'{json.dumps(event["state"])}', flush=True)
                previous = event
    finally:
        for client in clients.values():
            client.disconnect()
            client.loop_stop()


async def run_broker(host, port):
    from amqtt.broker import Broker

    broker = Broker({
        "listeners": {"default": {"type": "tcp", "bind": f"{host}:{port}"}},
        "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
    })
    await broker.start()
    print(f"Demo MQTT broker listening on {host}:{port}. Ctrl+C to stop.", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await broker.shutdown()


def inject(host, port, topic, event):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(host, port, keepalive=30)
    client.loop_start()
    try:
        info = publish(client, topic, event)
        info.wait_for_publish(timeout=5)
        if not info.is_published():
            raise RuntimeError("The broker did not acknowledge the event")
    finally:
        client.disconnect()
        client.loop_stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--broker", action="store_true", help="Run the loopback demo MQTT broker")
    mode.add_argument("--inject", choices=(*DEMO_INPUTS, "tasmota"),
                      help="Send one simulated local MQTT event")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--local-host", help="Local broker, e.g. 127.0.0.1")
    parser.add_argument("--local-port", type=int, default=1884)
    parser.add_argument("--bind", default="127.0.0.1",
                        help="Broker address; use the hotspot address (e.g. 192.168.137.1) so the hub can reach it")
    parser.add_argument("--tasmota-topic", help="Tasmota device topic; drives its relays and reads its sensor")
    parser.add_argument("--core-host", help="CoreIOT MQTT host from the gateway device's connection dialog")
    parser.add_argument("--core-port", type=int, help="MQTT port (default: 8883 TLS or 1883 plain)")
    parser.add_argument("--core-plain", action="store_true",
                        help="Use unencrypted MQTT only for a loopback Gateway API test")
    parser.add_argument("--auto-fan", action="store_true", help="Run the temperature rule locally")
    args = parser.parse_args()
    if args.core_plain and args.core_host not in ("127.0.0.1", "localhost", "::1"):
        parser.error("--core-plain is only available for localhost test brokers")
    if args.core_port is None:
        args.core_port = 1883 if args.core_plain else 8883
    try:
        if args.broker:
            asyncio.run(run_broker(args.bind, args.local_port))
        elif args.inject:
            if args.inject == "tasmota":
                topic, event = LOCAL_SENSOR, {
                    "AHT2X": {"Temperature": 32, "Humidity": 58}, "TempUnit": "C",
                }
            else:
                topic = LOCAL_EVENT
                event = {**DEMO_INPUTS[args.inject], "id": uuid.uuid4().hex}
            inject(args.local_host or "127.0.0.1", args.local_port, topic, event)
            print(f"Sent {args.inject} to {topic}")
        else:
            if not (args.local_host or args.core_host):
                parser.error("Specify --local-host, --core-host, --broker or --inject")
            token = None
            if args.core_host:
                token = os.environ.get("COREIOT_GATEWAY_TOKEN") or getpass("CoreIOT gateway token: ")
                if not token.strip():
                    parser.error("Please enter the CoreIOT gateway device token")
            bridge(args, token)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"Gateway error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
