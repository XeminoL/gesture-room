import queue
import threading
import time
import unittest
from unittest.mock import patch

import relay_demo as demo


class FakeRelay:
    def __init__(self):
        self.states = {ch: False for ch in (1, 2, 3, 4)}
        self.changes = []
        self.snapshots = []
        self.serial = self

    @property
    def state(self):
        return self.states[1]

    @property
    def light(self):
        return self.states[2]

    def command(self, value=None, *, channel=1):
        if value is not None:
            if channel == 1:
                self.changes.append(value)
            self.states[channel] = value
            self.snapshots.append(dict(self.states))
        return self.states[channel]

    def close(self):
        pass


class FakeCloud:
    def __init__(self):
        self.sent = []

    def request(self, resource, data=None, **kwargs):
        self.sent.append((resource, data))


def until(condition):
    end = time.monotonic() + 3
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(.02)
    raise AssertionError('Timed out')


class BridgeTests(unittest.TestCase):
    def test_hub_gestures_and_duplicate_delivery(self):
        cloud, relay = FakeCloud(), FakeRelay()
        inbox, stop, ready = queue.Queue(), threading.Event(), threading.Event()
        with patch.object(demo, 'log'):
            thread = threading.Thread(target=demo.worker, args=(cloud, relay, inbox, stop, ready))
            thread.start()
            try:
                self.assertTrue(ready.wait(2))
                def send(action, event_id):
                    inbox.put(('gesture', demo.parse_gesture('{"action":"'+action+'","id":"'+event_id+'"}')))
                    until(lambda: any(r == 'telemetry' and d.get('lastGestureId') == event_id for r, d in cloud.sent))
                send('circle', 'hub-boot-a-1')
                self.assertTrue(relay.light)
                inbox.put(('gesture', {'action': 'circle', 'id': 'hub-boot-a-1'}))
                for i, expected in enumerate((1, 2, 3, 0), 2):
                    send('flick', 'hub-boot-a-'+str(i))
                    self.assertEqual(demo.read_outputs(relay)['fanLevel'], expected)
                    self.assertTrue(relay.light)  # Duplicate circle did not toggle back.
                send('circle', 'hub-boot-a-6')
                self.assertFalse(relay.light)
            finally:
                stop.set()
                thread.join(3)
                self.assertFalse(thread.is_alive())

    def test_hub_parser_ignores_debug_and_invalid_ids(self):
        for payload in ('# gesture flick published', '{}', '{"action":"idle","id":"x"}',
                        '{"action":"circle","id":1}', '{"action":"flick","id":""}'):
            with self.assertRaises(ValueError):
                demo.parse_gesture(payload)

    def test_temperature_alone_does_not_switch_real_relay(self):
        cloud, relay = FakeCloud(), FakeRelay()
        inbox, stop, ready = queue.Queue(), threading.Event(), threading.Event()
        with patch.object(demo, 'log'):
            thread = threading.Thread(target=demo.worker, args=(cloud, relay, inbox, stop, ready))
            thread.start()
            try:
                self.assertTrue(ready.wait(2))
                inbox.put(('temperature', 32.0))
                until(lambda: any(r == 'telemetry' and d['temperature'] == 32 for r, d in cloud.sent))
                self.assertTrue(any(r == 'telemetry' and d['temperature'] == 32 and d.get('highTemperature') is True for r, d in cloud.sent))
                self.assertEqual(relay.changes, [False])
                inbox.put(('rpc', {'id': 1, 'method': 'setRelay1', 'params': True}))
                until(lambda: ('rpc/1', True) in cloud.sent)
                self.assertTrue(relay.state)
                inbox.put(('temperature', 26.0))
                until(lambda: any(r == 'telemetry' and d['temperature'] == 26 and d['relay1'] for r, d in cloud.sent))
                self.assertTrue(any(r == 'telemetry' and d['temperature'] == 26 and d.get('highTemperature') is False for r, d in cloud.sent))
                self.assertTrue(relay.state)
                inbox.put(('rpc', {'id': 2, 'method': 'setRelay1', 'params': False}))
                until(lambda: ('rpc/2', False) in cloud.sent)
                self.assertFalse(relay.state)
                inbox.put(('rpc', {'id': 3, 'method': 'setRelay2', 'params': True}))
                until(lambda: ('rpc/3', True) in cloud.sent)
                self.assertTrue(relay.light)
                self.assertFalse(relay.state)
                until(lambda: any(r == 'telemetry' and d.get('relay2') is True for r, d in cloud.sent))
                inbox.put(('rpc', {'id': 4, 'method': 'getRelay2'}))
                until(lambda: ('rpc/4', True) in cloud.sent)
            finally:
                stop.set()
                thread.join(3)
                self.assertFalse(thread.is_alive())

    def test_reject_malformed_rpc_before_serial_write(self):
        for call in ({'id': 1, 'method': 'setRelay1', 'params': 'ON'},
                     {'id': 2, 'method': 'setRelay1', 'params': 1},
                     {'id': 3, 'method': 'Power2', 'params': True}):
            with self.assertRaises(ValueError):
                demo.rpc_target(call)

    def test_fan_levels_exclusive_and_light_unchanged(self):
        relay = FakeRelay()
        relay.command(True, channel=2)
        for level in (1, 2, 3, 0, 3, 1, 0):
            state = demo.set_fan(relay, level)
            self.assertEqual(state['fanLevel'], level)
            self.assertTrue(relay.light)
            for ch in (1, 3, 4):
                self.assertEqual(relay.states[ch], level != 0 and ch == demo.FAN_CHANNELS[level - 1])
        for state in relay.snapshots:
            self.assertLessEqual(sum(state[ch] for ch in (1, 3, 4)), 1)

    def test_failed_off_ack_prevents_new_on(self):
        relay = FakeRelay()
        original = relay.command
        calls = []
        def fail(value=None, *, channel=1):
            calls.append((channel, value))
            if channel == 3 and value is False:
                raise RuntimeError('No OFF acknowledgement')
            return original(value, channel=channel)
        relay.command = fail
        with self.assertRaises(RuntimeError):
            demo.set_fan(relay, 3)
        self.assertFalse(any(value is True for _, value in calls))

    def test_fan_rpc_validation(self):
        for value in (0, 1, 2, 3, '2'):
            self.assertEqual(demo.rpc_target({'id': 8, 'method': 'setFanLevel', 'params': value}), int(value))
        for value in (True, 4, -1, 1.5, 'ON'):
            with self.assertRaises(ValueError):
                demo.rpc_target({'id': 8, 'method': 'setFanLevel', 'params': value})

    def test_serial_ack_required(self):
        class SilentSerial:
            def reset_input_buffer(self): pass
            def write(self, data): pass
            def readline(self): return b''
        relay = demo.Relay.__new__(demo.Relay)
        relay.serial = SilentSerial()
        with patch.object(demo.time, 'monotonic', side_effect=[0, 1, 5]):
            with self.assertRaisesRegex(RuntimeError, 'acknowledgement'):
                relay.command(True)


if __name__ == '__main__':
    unittest.main()
