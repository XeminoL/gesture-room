# MPU6050 sample collector

Run from the repository root. The collector saves one labeled recording per CSV file using `t_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps`. It accepts the seven-column stream from `wand/src/main.cpp` and an eight-column stream with one extra numeric field after `gz_dps`; the extra field is ignored. Firmware debug lines beginning with `#` are ignored.

Check the workflow before the sensor is connected:

```powershell
python tools/collect_samples.py --demo --label circle --person person1 --seconds 2
```

The example writes 200 synthetic rows to `data/demo/`. These rows only test CSV creation; never use them for training or accuracy claims.

Replay a saved Serial log to check the parser without connecting a board:

```powershell
python tools/collect_samples.py --input tools/examples/wand_serial.txt --label idle --person person1
```

The example saves three valid sensor rows to `data/replay/`. Lines beginning with `#`, CSV headers, and invalid rows are skipped. `--input` reads the entire file; `--seconds` applies only to `--demo` and `--port`.

For the current wand firmware, the collector sends `s` to start streaming, waits for `# streaming on`, records for the requested duration, then sends `s` again to stop. Install PySerial and record one gesture at a time:

```powershell
python -m pip install pyserial
python tools/collect_samples.py --port COM5 --label flick --person person1 --seconds 2
```

Replace `COM5` with the wand's actual port. Real recordings go to `data/raw/`. Use `idle`, `circle`, or `flick` for `--label`. Do not run a second serial monitor on the same port while recording.

Generated recordings under `data/` are ignored by Git. Keep a separate backup of real measurements if needed.


## Offline room demo

Run from the repository root with Python on Windows:

```powershell
python tools/room_demo.py
```

**Circle** toggles the light and **Flick** steps the fan through Off, 1, 2, 3, then Off. The dashboard also shows simulated temperature, humidity, heat alerts, and event history. See the [laptop setup guide](../docs/gesture-room-setup.md) for the local MQTT gateway, CoreIOT, and offline model training.
