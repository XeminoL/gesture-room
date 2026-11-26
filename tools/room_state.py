"""Store simulated room state and events for the dashboard and MQTT gateway."""

import json
import math
import sqlite3
import time
from contextlib import closing
from pathlib import Path


DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "room_demo.sqlite3"
HEAT_THRESHOLD = 30.0
INITIAL = {
    "lightOn": False, "fanLevel": 0, "temperature": None, "humidity": None,
    "highTemperature": False, "simulated": True,
}


class RoomStore:
    def __init__(self, path: Path = DEFAULT_DB):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY,
                    ts INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    action TEXT NOT NULL,
                    state TEXT NOT NULL,
                    message_id TEXT UNIQUE
                )"""
            )

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=3)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def decode(row):
        if row is None:
            return {"id": 0, "ts": 0, "source": "", "action": "", "state": INITIAL.copy()}
        event = dict(row)
        event["state"] = json.loads(event["state"])
        del event["message_id"]
        return event

    def recent(self, limit=30):
        with closing(self.connect()) as connection:
            rows = connection.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
            return [self.decode(row) for row in rows]

    def latest(self):
        events = self.recent(1)
        return events[0] if events else self.decode(None)

    def after(self, event_id):
        with closing(self.connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM events WHERE id > ? ORDER BY id LIMIT 100", (event_id,)
            )
            return [self.decode(row) for row in rows]

    def apply(self, action, value=None, *, source, message_id=None, auto_fan=False):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if message_id is not None and connection.execute(
                "SELECT 1 FROM events WHERE message_id = ?", (message_id,)
            ).fetchone():
                return None

            previous = connection.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()
            state = self.decode(previous)["state"]
            update_room(state, action, value, auto_fan=auto_fan)
            cursor = connection.execute(
                "INSERT INTO events(ts, source, action, state, message_id) VALUES (?, ?, ?, ?, ?)",
                (time.time_ns() // 1_000_000, source, action, json.dumps(state), message_id),
            )
            return self.decode(connection.execute(
                "SELECT * FROM events WHERE id = ?", (cursor.lastrowid,)
            ).fetchone())


def validated_number(value, low, high, key):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{key} must be between {low} and {high}")
    return value


def update_room(state, action, value, *, auto_fan):
    if action == "circle":
        state["lightOn"] = not state["lightOn"]
    elif action == "flick":
        state["fanLevel"] = (state["fanLevel"] + 1) % 4
    elif action == "reset":
        state.update(lightOn=False, fanLevel=0)
    elif action == "setLight" and type(value) is bool:
        state["lightOn"] = value
    elif action == "setFanLevel" and type(value) is int and 0 <= value <= 3:
        state["fanLevel"] = value
    elif action == "ensureFanOn" and value in (None, {}):
        state["fanLevel"] = max(1, state["fanLevel"])
    elif action == "environment" and isinstance(value, dict):
        temperature = validated_number(value.get("temperature"), -40, 85, "temperature")
        humidity = validated_number(value.get("humidity"), 0, 100, "humidity")
        hot = temperature >= HEAT_THRESHOLD
        if auto_fan and hot and not state["highTemperature"]:
            state["fanLevel"] = max(1, state["fanLevel"])
        state.update(temperature=temperature, humidity=humidity, highTemperature=hot)
    else:
        raise ValueError(f"Invalid room action or parameters: {action}")
