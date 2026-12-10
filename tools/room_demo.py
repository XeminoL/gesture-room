"""Desktop dashboard for Gesture Room simulation."""

import argparse
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from room_state import DEFAULT_DB, HEAT_THRESHOLD, RoomStore


FAN_LEVELS = ("Tắt", "Số 1", "Số 2", "Số 3")
BACKGROUND = "#eef3f7"
INK = "#182d40"
MUTED = "#455b6e"
EVENT_NAMES = {
    "circle": "Vẽ vòng tròn",
    "flick": "Phẩy tay",
    "reset": "Đặt lại",
    "environment": "Cập nhật môi trường",
    "setLight": "Điều khiển đèn",
    "setFanLevel": "Đổi số quạt",
    "ensureFanOn": "Bật quạt tự động",
}


def build_demo(window, store, *, auto_fan=True):
    window.title("Gesture Room")
    window.configure(background=BACKGROUND)
    window.minsize(700, 510)
    light_text = tk.StringVar(window)
    fan_text = tk.StringVar(window)
    environment_text = tk.StringVar(window)
    alert_text = tk.StringVar(window)
    last_seen = -1

    panel = tk.Frame(window, bg=BACKGROUND, padx=24, pady=20)
    panel.pack(fill="both", expand=True)
    for column in range(2):
        panel.columnconfigure(column, weight=1, uniform="device")
    panel.rowconfigure(5, weight=1)

    def text(label, size, color=MUTED, background=BACKGROUND, **options):
        return tk.Label(label, bg=background, fg=color,
                        font=("Segoe UI", size), **options)

    text(panel, 24, INK, text="Gesture Room").grid(row=0, column=0, sticky="w")
    mode = "Quạt tự bật trên máy" if auto_fan else "Quạt nhận lệnh từ gateway"
    text(panel, 10, text=f"Mô phỏng · {mode}").grid(row=0, column=1, sticky="e")

    for column, (device, state, caption, action) in enumerate((
        ("Đèn", light_text, "Circle · Vẽ vòng tròn", "circle"),
        ("Quạt", fan_text, "Flick · Phẩy tay", "flick"),
    )):
        card = tk.Frame(panel, bg="white", padx=16, pady=12)
        card.grid(row=1, column=column, sticky="nsew", pady=(12, 10),
                  padx=(0, 6) if column == 0 else (6, 0))
        text(card, 11, background="white", text=device).pack(anchor="w")
        text(card, 22, INK, "white", textvariable=state).pack(anchor="w")
        ttk.Button(card, text=caption, command=lambda name=action: apply(name)).pack(fill="x")

    text(panel, 11, INK, textvariable=environment_text).grid(row=2, column=0, sticky="w")
    text(panel, 11, "#9b391c", textvariable=alert_text).grid(row=2, column=1, sticky="e")
    controls = tk.Frame(panel, bg=BACKGROUND)
    controls.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 14))
    for temperature, humidity in ((26, 55), (32, 58)):
        ttk.Button(controls, text=f"{temperature} °C · Mô phỏng",
                   command=lambda t=temperature, h=humidity: apply(
                       "environment", {"temperature": t, "humidity": h}
                   )).pack(side="left", padx=(0, 8))
    ttk.Button(controls, text="Đặt lại đèn và quạt",
               command=lambda: apply("reset")).pack(side="right")

    text(panel, 13, INK, text="Lịch sử sự kiện").grid(row=4, column=0, sticky="w")
    history = ttk.Treeview(
        panel, columns=("time", "source", "event", "light", "fan", "temp"),
        show="headings", height=7,
    )
    for key, heading, width in (
        ("time", "Giờ", 74), ("source", "Nguồn", 90), ("event", "Sự kiện", 150),
        ("light", "Đèn", 55), ("fan", "Quạt", 55), ("temp", "Nhiệt độ", 78),
    ):
        history.heading(key, text=heading)
        history.column(key, width=width, minwidth=45)
    history.grid(row=5, column=0, columnspan=2, sticky="nsew", pady=(4, 0))

    def refresh():
        nonlocal last_seen
        events = store.recent()
        latest = events[0] if events else store.decode(None)
        if latest["id"] == last_seen:
            return
        last_seen = latest["id"]
        state = latest["state"]
        light_text.set("Bật" if state["lightOn"] else "Tắt")
        fan_text.set(FAN_LEVELS[state["fanLevel"]])
        reading = "Chưa có số đo mô phỏng"
        if state["temperature"] is not None:
            reading = f'{state["temperature"]:g} °C · {state["humidity"]:g}% độ ẩm'
        environment_text.set(reading)
        alert_text.set(f"Cảnh báo ≥ {HEAT_THRESHOLD:g} °C" if state["highTemperature"] else "")
        history.delete(*history.get_children())
        for event in events:
            stamp = datetime.fromtimestamp(event["ts"] / 1000).strftime("%H:%M:%S")
            values = event["state"]
            temperature = values["temperature"]
            history.insert("", "end", values=(
                stamp, event["source"], EVENT_NAMES[event["action"]],
                "Bật" if values["lightOn"] else "Tắt", FAN_LEVELS[values["fanLevel"]],
                "—" if temperature is None else f"{temperature:g} °C",
            ))

    def apply(action, value=None):
        store.apply(action, value, source="Laptop", auto_fan=auto_fan)
        refresh()

    def poll():
        refresh()
        window.after(400, poll)

    poll()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--cloud-rules", action="store_true",
                        help="Let the cloud or gateway decide when to turn the fan on")
    args = parser.parse_args()
    root = tk.Tk()
    build_demo(root, RoomStore(args.db), auto_fan=not args.cloud_rules)
    root.mainloop()
