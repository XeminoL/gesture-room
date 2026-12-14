"""Simulated temperature -> CoreIOT rules -> USB Tasmota: fan levels on relays 1/3/4, light on relay 2.

Run with the relay contacts disconnected. The device access token is never saved.
"""
import argparse
from collections import deque
import json
import math
import queue
import threading
import time
from datetime import datetime
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener, HTTPRedirectHandler

import serial


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Cloud:
    def __init__(self, token):
        self.base = 'https://app.coreiot.io/api/v1/' + quote(token, safe='') + '/'

    def request(self, resource, data=None, timeout=10):
        body = None if data is None else json.dumps(data, allow_nan=False).encode()
        req = Request(self.base + resource, data=body,
                      headers={'Content-Type': 'application/json'})
        try:
            with build_opener(NoRedirect).open(req, timeout=timeout) as response:
                raw = response.read()
                return json.loads(raw) if raw.strip() else None
        except HTTPError as exc:
            raise RuntimeError('CoreIOT HTTP ' + str(exc.code)) from None
        except (URLError, OSError, ValueError):
            # Never expose an exception containing the token-bearing URL.
            raise RuntimeError('CoreIOT connection/response error') from None


class Relay:
    def __init__(self, port):
        self.serial = serial.Serial(port=None, baudrate=115200, timeout=.15)
        self.serial.dtr = False
        self.serial.rts = False
        self.serial.port = port
        self.serial.open()

    def command(self, enabled=None, *, channel=1):
        if type(channel) is not int or channel not in (1, 2, 3, 4):
            raise ValueError('Only relay channels 1 to 4 are supported')
        key = 'POWER' + str(channel)
        command = 'Power' + str(channel)
        if enabled is not None:
            command += ' ' + ('ON' if enabled else 'OFF')
        self.serial.reset_input_buffer()
        self.serial.write((command + '\r\n').encode())
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            line = self.serial.readline().decode(errors='replace')
            start = line.find('{')
            if start < 0:
                continue
            try:
                result = json.loads(line[start:].strip())
            except ValueError:
                continue
            state = result.get(key)
            if state in ('ON', 'OFF'):
                actual = state == 'ON'
                if enabled is None or actual == enabled:
                    return actual
        raise RuntimeError('No matching ' + key + ' acknowledgement from Tasmota')


def log(event, **values):
    row = {'time': datetime.now().isoformat(timespec='seconds'), 'event': event, **values}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with Path(__file__).with_name('events.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def rpc_target(call):
    if not isinstance(call, dict) or type(call.get('id')) is not int:
        raise ValueError('Invalid RPC envelope')
    if call.get('method') in ('getRelay1', 'getRelay2', 'getFanLevel'):
        return None
    if call.get('method') == 'setFanLevel':
        level = call.get('params')
        if isinstance(level, str) and level in ('0', '1', '2', '3'):
            level = int(level)
        if type(level) is not int or level not in (0, 1, 2, 3):
            raise ValueError('Fan level must be an integer from 0 to 3')
        return level
    if call.get('method') not in ('setRelay1', 'setRelay2') or type(call.get('params')) is not bool:
        raise ValueError('Expected setRelay1/setRelay2 with boolean params')
    return call['params']


def poll(cloud, inbox, stop):
    while not stop.is_set():
        try:
            call = cloud.request('rpc?timeout=20000', timeout=25)
            if call:
                inbox.put(('rpc', call))
        except RuntimeError as exc:
            print(str(exc) + '; retrying RPC in 3 seconds', flush=True)
            stop.wait(3)


def parse_gesture(payload):
    event = json.loads(payload)
    if not isinstance(event, dict) or event.get('action') not in ('circle', 'flick'):
        raise ValueError('Expected circle/flick event')
    if not isinstance(event.get('id'), str) or not 1 <= len(event['id']) <= 128:
        raise ValueError('Gesture needs a unique id, 1-128 characters')
    return {'action': event['action'], 'id': event['id']}


def start_gesture_mqtt(host, port, inbox):
    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    def connected(connection, userdata, flags, reason, properties):
        if not reason.is_failure:
            connection.subscribe('gesture-room/sim/event', qos=1)
            print('Gesture MQTT connected', flush=True)
    def received(connection, userdata, message):
        if message.retain:
            return  # Never replay an old gesture on reconnect.
        try:
            inbox.put(('gesture', parse_gesture(message.payload)))
        except (ValueError, UnicodeError):
            print('Ignored malformed gesture MQTT event', flush=True)
    client.on_connect = connected
    client.on_message = received
    client.reconnect_delay_set(1, 20)
    client.connect_async(host, port, keepalive=30)
    client.loop_start()
    return client


FAN_CHANNELS = (1, 3, 4)


def read_outputs(relay):
    states = {'relay' + str(ch): relay.command(channel=ch) for ch in (1, 2, 3, 4)}
    enabled = [level for level, ch in enumerate(FAN_CHANNELS, 1) if states['relay' + str(ch)]]
    if len(enabled) > 1:
        raise RuntimeError('Multiple fan relays ON: turn channels 1, 3, 4 OFF in Tasmota')
    states['fanLevel'] = enabled[0] if enabled else 0
    return states


def set_fan(relay, level):
    # Break before make: every OFF must be acknowledged before the next ON.
    for ch in FAN_CHANNELS:
        relay.command(False, channel=ch)
    if level:
        relay.command(True, channel=FAN_CHANNELS[level - 1])
    states = read_outputs(relay)
    if states['fanLevel'] != level:
        raise RuntimeError('Fan relay state does not match requested level')
    return states


def worker(cloud, relay, inbox, stop, ready, feedback=None):
    temperature = 26.0
    seen = deque(maxlen=2048)
    gesture_info = {}
    dirty = True
    next_publish = 0
    try:
        states = set_fan(relay, 0)
        relay.command(False, channel=2)
        states = read_outputs(relay)
        def publish():
            cloud.request('telemetry', {'temperature': temperature, **states,
                                       **gesture_info,
                                       'highTemperature': temperature >= 30,
                                       'simulated': True, 'temperatureSource': 'laptop-demo'})
            if feedback:
                # the hub's web page shows the temperature and raises its own high-temperature alert
                feedback({**states, 'temperature': temperature})
        log('startup_relays_off', **states)
        publish()
        log('cloud_connected', temperature=temperature, **states)
        ready.set()
        while not stop.is_set():
            try:
                kind, value = inbox.get(timeout=.25)
            except queue.Empty:
                kind, value = None, None
            if kind == 'temperature':
                temperature = value
                dirty = True
                next_publish = 0
                log('temperature_input', temperature=temperature)
            elif kind == 'gesture':
                if value['id'] in seen:
                    continue
                # Reserve id before applying: duplicate delivery must not toggle twice.
                seen.append(value['id'])
                try:
                    states = read_outputs(relay)
                    if value['action'] == 'circle':
                        relay.command(not states['relay2'], channel=2)
                        states = read_outputs(relay)
                    else:
                        states = set_fan(relay, (states['fanLevel'] + 1) % 4)
                    gesture_info = {'lastGesture': value['action'],
                                    'lastGestureId': value['id'],
                                    'lastGestureTs': time.time_ns() // 1_000_000,
                                    'gestureSource': 'hub-mqtt'}
                    log('gesture_applied', gesture=value['action'], gesture_id=value['id'], **states)
                except RuntimeError as exc:
                    log('gesture_failed', gesture_id=value['id'], reason=str(exc))
                dirty = True
                next_publish = 0
            elif kind == 'rpc':
                try:
                    target = rpc_target(value)
                    method = value['method']
                    if method == 'setFanLevel':
                        states = set_fan(relay, target)
                        result = states['fanLevel']
                    elif method == 'getFanLevel':
                        states = read_outputs(relay)
                        result = states['fanLevel']
                    elif method == 'setRelay1':
                        # Compatibility for the existing temperature Rule Chain.
                        states = set_fan(relay, 1 if target else 0)
                        result = states['fanLevel'] > 0
                    elif method == 'getRelay1':
                        states = read_outputs(relay)
                        result = states['fanLevel'] > 0
                    else:
                        result = relay.command(target, channel=2)
                        states = read_outputs(relay)
                    log('coreiot_rpc_ack', method=method, temperature=temperature, **states)
                except (ValueError, RuntimeError) as exc:
                    result = {'error': str(exc)}
                    log('rpc_failed', reason=str(exc))
                try:
                    cloud.request('rpc/' + str(value['id']), result)
                except RuntimeError as exc:
                    log('rpc_reply_failed', reason=str(exc))
                dirty = True
                next_publish = 0
            now = time.monotonic()
            if now >= next_publish:
                try:
                    states = read_outputs(relay)
                    publish()
                    if dirty:
                        log('telemetry_sent', temperature=temperature, **states)
                    dirty = False
                    next_publish = now + 10
                except RuntimeError as exc:
                    log('telemetry_retry', reason=str(exc))
                    next_publish = now + 3
    except (RuntimeError, serial.SerialException, OSError) as exc:
        log('bridge_stopped', reason=str(exc))
        stop.set()
    finally:
        for channel in (1, 2, 3, 4):
            try:
                relay.command(False, channel=channel)
            except (RuntimeError, OSError):
                pass
        relay.serial.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', required=True, help='Current Tasmota COM port')
    parser.add_argument('--gesture-mqtt-host', help='Optional broker already used by the YoloUNO hub')
    parser.add_argument('--gesture-mqtt-port', type=int, default=1884)
    args = parser.parse_args()
    token = getpass('Access token of Gesture Room Relay (hidden): ').strip()
    if not token:
        parser.error('Token must not be empty')
    try:
        relay = Relay(args.port)
    except serial.SerialException:
        print('Cannot open serial port. Close browser serial tools and check COM number.')
        return 1
    cloud = Cloud(token)
    inbox, stop, ready = queue.Queue(), threading.Event(), threading.Event()
    mqtt_client = None
    if args.gesture_mqtt_host:
        try:
            mqtt_client = start_gesture_mqtt(args.gesture_mqtt_host, args.gesture_mqtt_port, inbox)
        except (ImportError, OSError):
            relay.serial.close()
            print('Cannot start gesture MQTT. Install requirements and check broker settings.')
            return 1
    def feedback(states):
        if mqtt_client and mqtt_client.is_connected():
            mqtt_client.publish('gesture-room/sim/state', json.dumps({'state': {
                'lightOn': states['relay2'], 'fanLevel': states['fanLevel'],
                'temperature': states.get('temperature')}}), qos=1, retain=True)
    bridge = threading.Thread(target=worker, args=(cloud, relay, inbox, stop, ready, feedback))
    bridge.start()
    try:
        while not ready.wait(.2):
            if stop.is_set():
                return 1
        threading.Thread(target=poll, args=(cloud, inbox, stop), daemon=True).start()
        print('Enter 32 to test ON; 26 to test OFF; 29 to hold state; q to quit.')
        print('Fan levels 1/2/3 = relays 1/3/4; light = relay 2. All start OFF.')
        print('Temperature rules affect fan only; CoreIOT setRelay2 controls the light.')
        while not stop.is_set():
            raw = input('Simulated temperature: ').strip()
            if raw.lower() == 'q':
                break
            try:
                value = float(raw)
                if not math.isfinite(value) or not -40 <= value <= 85:
                    raise ValueError()
                inbox.put(('temperature', value))
            except ValueError:
                print('Enter a number between -40 and 85, or q.')
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        stop.set()
        bridge.join(timeout=25)
        if mqtt_client:
            mqtt_client.disconnect()
            mqtt_client.loop_stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
