# Gesture Room

A hand-held wand recognises two hand gestures on the device and switches a room light and a three-speed fan. Course project for CO3037 Internet of Things, HCMUT, semester 261.

- **circle**: toggles the light
- **flick**: steps the fan 0 → 1 → 2 → 3 → 0
- anything else is classified as **idle** and ignored

The recognition runs on the wand (ESP32-C6 + MPU6050). The wand sends only the result to a YoloUNO hub over ESP-NOW. The hub publishes it over MQTT to a laptop gateway, which switches a Tasmota relay board and keeps CoreIOT in sync. CoreIOT shows the room on a dashboard, can switch the relays remotely, turns the fan on above 30 °C and raises an alarm. The hub serves its own web page and updates its firmware over the air from CoreIOT.

```
wand (C6 + MPU6050) --ESP-NOW--> hub (YoloUNO) --MQTT--> broker --MQTT--> gateway (laptop) --USB serial--> relay board (Tasmota)
                                  |  web page                                  |
                                  +--HTTP: OTA------------> CoreIOT <--HTTPS: telemetry, RPC
```

## Repository layout

```
gesture-room/
├── wand/                    # ESP32-C6 firmware: IMU at 100 Hz, motion segmenter, MLP classifier, ESP-NOW sender
│   └── src/gesture_model.h  # weights exported by tools/train_gestures.py
├── hub/                     # YoloUNO firmware: ESP-NOW receiver, MQTT client, web panel, CoreIOT OTA
├── shared/                  # gesture_link.h (packet format), secrets.example.h
├── tools/                   # Python: recording, training, checks, MQTT broker, test scripts
│   └── relay_coreiot_demo/  # gateway: gesture MQTT -> Tasmota relays, CoreIOT telemetry and RPC, rule chain JSON
├── docs/                    # setup notes, rule chain export, evidence (logs, screenshots, photos)
└── data/, data_stream/      # recorded IMU samples (kept out of Git)
```

## Hardware

| Part | Role |
|---|---|
| ESP32-C6 Super Mini + MPU6050 (SDA GPIO6, SCL GPIO7, 3V3, GND) | wand |
| YoloUNO (ESP32-S3) | hub; LED on GPIO48 follows the room light |
| YD-ESP32-C3-4IN4OUT with Tasmota | relays: R2 light, R1/R3/R4 fan levels 1/2/3 |
| One or two Windows laptops | MQTT broker and gateway |
| Phone hotspot | Wi-Fi for hub and laptops |

## Software

- PlatformIO Core 6.x (platform espressif32, Arduino framework); the hub uses ArduinoJson 7 and PubSubClient 2.8
- Python 3.12 with `pip install -r tools/requirements.txt` (paho-mqtt, amqtt, pyserial) and `pip install -r tools/relay_coreiot_demo/requirements.txt`
- numpy for training; g++ (MSYS2) only for `tools/check_classifier.py`
- A CoreIOT account (app.coreiot.io)

## Configuration

1. Copy `shared/secrets.example.h` to `shared/secrets.h` and fill in the hotspot name, password and the access token of the hub device on CoreIOT. `secrets.h` is ignored by Git; never commit it.
2. On CoreIOT create two devices: **gesture-hub** (the YoloUNO) and **Gesture Room Relay** (the gateway). Import `tools/relay_coreiot_demo/rule-chain.json` as a rule chain and set it as the root chain of the relay's device profile. Add an alarm rule on the `highTemperature` telemetry key in that profile.
3. On the relay board open the Tasmota console and check that `Power1` to `Power4` answer. The gateway talks to Tasmota over the USB serial port, so no MQTT setting is needed on the relay board.
4. Windows: set the hotspot network to **Private** and allow TCP 1884 inbound (`New-NetFirewallRule -DisplayName "Gesture Room MQTT" -Direction Inbound -Protocol TCP -LocalPort 1884 -Action Allow` in an Administrator PowerShell). On a Public network Windows drops the hub's connection even with the rule in place.

## Build and flash

```powershell
pio run -d wand -e c6_supermini -t upload     # wand
pio run -d hub -e yolo_uno -t upload          # hub, firmware 0.6.0
```

After flashing the C6 unplug and replug it once: the MPU6050 stays stuck until power is cycled. Keep the wand still for the first second after power-up while it measures the gyro bias.

## Run

Order: hotspot → broker → gateway → hub → wand.

```powershell
# laptop A: MQTT broker on port 1884, reachable from the hotspot
python tools/room_gateway.py --broker --bind 0.0.0.0

# laptop B (the one with the relay board on USB): gateway; asks for the relay device token at start
python tools/relay_coreiot_demo/relay_demo.py --port COM5 --gesture-mqtt-host <IP of laptop A>
```

The gateway accepts a simulated temperature on its console (`32` → fan rule on, `26` → off, `29` → hold). Both programs can run on the same laptop.

The hub uses its Wi-Fi gateway address as the broker. When the broker runs on a laptop that is not the hotspot, open the hub's serial port (115200) and type `b <IP of laptop A>`; the address is kept in flash. A bare `b` goes back to the Wi-Fi gateway.

Checks:

- hub serial: `# mqtt connected to ...:1884`, then `heartbeat seq=... rssi=...` once a second from the wand
- draw a circle in the air, pause briefly: the hub prints `# gesture circle published`, relay 2 clicks, the hub LED follows
- open `http://gesture-hub.local` or the hub's IP: light, fan, temperature, wand link, MQTT link, two control buttons and the event log
- CoreIOT dashboard of Gesture Room Relay: the same state within a second; its buttons switch the relays through RPC

## Over-the-air update of the hub

Change `HUB_FIRMWARE_VERSION` in `hub/platformio.ini`, build, and upload `hub/.pio/build/yolo_uno/firmware.bin` to CoreIOT as an OTA package with title `gesture-hub`. Assign the package to the gesture-hub device. The hub checks the `fw_title`/`fw_version` shared attributes every 30 s, downloads the image, reports `DOWNLOADING`, `UPDATING`, `UPDATED` and restarts. Logs of two updates are in `docs/evidence/2026-11-14-hub-ota-*.log`.

## Recording and training gestures

```powershell
python tools/record_stream.py --wand --port COM6 --label circle --count 25 --output data_stream   # one CSV per detected motion, into data_stream/circle
python tools/check_gestures.py data_stream/circle                           # sample count, peaks, clipping
python tools/train_gestures.py                                              # 5-fold cross-validation, writes wand/src/gesture_model.h
python tools/check_classifier.py                                            # C++ classifier on the PC must match Python
```

Rebuild and flash the wand after training. `tools/watch_wand.py --port COM6 --log <file>` prints every classification with its confidence, length and inference time.

The current model was trained on 207 segments (idle 77, circle 69, flick 61); 5-fold accuracy over five splits is 93.9 % (91.8–96.1 %). The model is 45 statistics → 24 hidden units → 3 classes, about 5 KB of weights, and takes 2–6 ms on the C6.

## Measuring

```powershell
python tools/watch_hub.py --hub COM7 --log docs/evidence/<name>.log --all    # hub log with heartbeats, gestures and room state
python tools/measure_live.py --hub COM7 --log docs/evidence/<name>.log       # prompts gestures and times the room response
```

## Team

| Member | Main work |
|---|---|
| Đặng Thái Khang (XeminoL) | wand and hub firmware, ESP-NOW, TinyML pipeline and data, hub web panel, OTA, measurements |
| Nguyễn Đình Khoa (Khoanguyene) | laptop gateway, Tasmota relay control, CoreIOT dashboard, rule chain and alarm, room simulator |

AI tools (Claude Code) were used for parts of the code and documentation; the report states the extent.