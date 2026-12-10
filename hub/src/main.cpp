#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "gesture_link.h"
#include "ota.h"
#include "room_link.h"
#include "web_panel.h"
#include "secrets.h"

constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;
constexpr uint32_t WIFI_POLL_MS = 100;
constexpr size_t QUEUE_LENGTH = 128;
constexpr size_t MAC_LENGTH = 6;
constexpr int LIGHT_PIN = 48;
constexpr uint8_t BLINK_COUNT = 4;
constexpr uint32_t BLINK_HALF_PERIOD_MS = 120;
constexpr char SAMPLES_ON_COMMAND = 'r';
constexpr char SAMPLES_OFF_COMMAND = 'x';
constexpr size_t SAMPLE_LINE_LENGTH = 80;
constexpr char BROKER_COMMAND = 'b';
constexpr size_t COMMAND_LINE_LENGTH = 32;

struct ReceivedPacket {
  uint8_t sender[MAC_LENGTH];
  int rssi;
  int length;
  uint8_t data[sizeof(SamplePacket)];
};

QueueHandle_t receivedPackets;
bool hasLastSequence = false;
uint32_t lastSequence = 0;
uint32_t missedPackets = 0;
bool lightOn = false;
bool roomLightOn = false;
uint8_t blinkStepsLeft = 0;
uint32_t nextBlinkMs = 0;
bool samplesRequested = false;

void onReceive(const esp_now_recv_info_t *info, const uint8_t *data, int length) {
  if (length != sizeof(LinkPacket) && length != sizeof(SamplePacket)) {
    return;
  }
  uint32_t magic;
  memcpy(&magic, data, sizeof(magic));
  if (magic != LINK_MAGIC) {
    return;
  }
  ReceivedPacket received;
  received.length = length;
  memcpy(received.data, data, length);
  memcpy(received.sender, info->src_addr, MAC_LENGTH);
  received.rssi = info->rx_ctrl->rssi;
  xQueueSend(receivedPackets, &received, 0);
}

bool connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t startMs = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startMs < WIFI_CONNECT_TIMEOUT_MS) {
    delay(WIFI_POLL_MS);
  }
  return WiFi.status() == WL_CONNECTED;
}

bool startRadio() {
  if (connectWifi()) {
    Serial.printf("# wifi %s, ip %s\n", WIFI_SSID, WiFi.localIP().toString().c_str());
  } else {
    Serial.printf("# wifi %s failed, using channel %u\n", WIFI_SSID, LINK_FALLBACK_CHANNEL);
    WiFi.disconnect();
    if (esp_wifi_set_channel(LINK_FALLBACK_CHANNEL, WIFI_SECOND_CHAN_NONE) != ESP_OK) {
      return false;
    }
  }
  if (esp_now_init() != ESP_OK) {
    return false;
  }
  return esp_now_register_recv_cb(onReceive) == ESP_OK;
}

const char *kindName(uint8_t kind) {
  switch (kind) {
    case LINK_HEARTBEAT:
      return "heartbeat";
    case LINK_GESTURE:
      return "gesture";
    case LINK_SAMPLE:
      return "sample";
    default:
      return "unknown";
  }
}

bool isDuplicate(uint32_t sequence) {
  return hasLastSequence && sequence == lastSequence;
}

void countMissed(uint32_t sequence) {
  if (hasLastSequence && sequence > lastSequence + 1) {
    missedPackets += sequence - lastSequence - 1;
  }
  hasLastSequence = true;
  lastSequence = sequence;
}

void printLinkPacket(const ReceivedPacket &received, const LinkPacket &packet) {
  const uint8_t *mac = received.sender;
  Serial.printf("%s seq=%lu gesture=%u from=%02X:%02X:%02X:%02X:%02X:%02X rssi=%d missed=%lu\n",
                kindName(packet.kind),
                packet.sequence,
                packet.gesture,
                mac[0], mac[1], mac[2], mac[3], mac[4], mac[5],
                received.rssi,
                missedPackets);
}

// samples only go out while a recorder asked for them and USB has room
void printSamplePacket(const SamplePacket &packet) {
  if (!samplesRequested) {
    return;
  }
  int16_t v[SAMPLE_AXES];
  memcpy(v, packet.values, sizeof(v));
  char line[SAMPLE_LINE_LENGTH];
  int length = snprintf(line, sizeof(line), "sample,%u,%lu,%.3f,%.3f,%.3f,%.1f,%.1f,%.1f\n",
                        packet.segment,
                        packet.sequence,
                        v[0] / SAMPLE_ACCEL_SCALE, v[1] / SAMPLE_ACCEL_SCALE, v[2] / SAMPLE_ACCEL_SCALE,
                        v[3] / SAMPLE_GYRO_SCALE, v[4] / SAMPLE_GYRO_SCALE, v[5] / SAMPLE_GYRO_SCALE);
  if (length > 0 && Serial.availableForWrite() >= length) {
    Serial.write(line, length);
  }
}

void handleSerialCommands() {
  while (Serial.available() > 0) {
    char command = Serial.read();
    if (command == SAMPLES_ON_COMMAND) {
      samplesRequested = true;
    } else if (command == SAMPLES_OFF_COMMAND) {
      samplesRequested = false;
    } else if (command == BROKER_COMMAND) {
      // "b 10.0.0.5" saves the broker address, a bare "b" goes back to the Wi-Fi gateway
      char address[COMMAND_LINE_LENGTH];
      size_t length = Serial.readBytesUntil('\n', address, sizeof(address) - 1);
      address[length] = '\0';
      String trimmed(address);
      trimmed.trim();
      setBrokerAddress(trimmed.c_str());
    }
  }
}

const char *gestureName(uint8_t gesture) {
  switch (gesture) {
    case GESTURE_CIRCLE:
      return "circle";
    case GESTURE_FLICK:
      return "flick";
    default:
      return "none";
  }
}

// blink in the loop so packets keep flowing while the light flashes
void updateBlink() {
  if (blinkStepsLeft == 0 || static_cast<int32_t>(millis() - nextBlinkMs) < 0) {
    return;
  }
  lightOn = !lightOn;
  digitalWrite(LIGHT_PIN, lightOn ? HIGH : LOW);
  blinkStepsLeft--;
  nextBlinkMs += BLINK_HALF_PERIOD_MS;
  if (blinkStepsLeft == 0) {
    lightOn = roomLightOn;
    digitalWrite(LIGHT_PIN, lightOn ? HIGH : LOW);
  }
}

// the LED follows the light state the gateway reports
void onRoomState(bool light, int fanLevel, float temperature) {
  Serial.printf("# room light=%s fan=%d\n", light ? "on" : "off", fanLevel);
  roomLightOn = light;
  notePanelRoomState(light, fanLevel, temperature);
  if (blinkStepsLeft == 0) {
    lightOn = light;
    digitalWrite(LIGHT_PIN, lightOn ? HIGH : LOW);
  }
}

void applyGesture(uint8_t gesture) {
  bool sent = publishGesture(gesture);
  notePanelGesture(gestureName(gesture), sent);
  Serial.printf("# gesture %s%s\n", gestureName(gesture), sent ? " published" : ", mqtt offline");
  lightOn = false;
  blinkStepsLeft = 2 * BLINK_COUNT;
  nextBlinkMs = millis();
}

bool sendWebCommand(uint8_t gesture) {
  return publishGesture(gesture, "web");
}

void handlePacket(const ReceivedPacket &received) {
  if (received.length == sizeof(SamplePacket)) {
    SamplePacket packet;
    memcpy(&packet, received.data, sizeof(packet));
    countMissed(packet.sequence);
    printSamplePacket(packet);
    return;
  }
  LinkPacket packet;
  memcpy(&packet, received.data, sizeof(packet));
  if (isDuplicate(packet.sequence)) {
    return;
  }
  countMissed(packet.sequence);
  printLinkPacket(received, packet);
  notePanelWandPacket(received.rssi, missedPackets);
  if (packet.kind == LINK_GESTURE) {
    applyGesture(packet.gesture);
  }
}

void setup() {
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);
  pinMode(LIGHT_PIN, OUTPUT);
  digitalWrite(LIGHT_PIN, LOW);
  delay(1000);
  receivedPackets = xQueueCreate(QUEUE_LENGTH, sizeof(ReceivedPacket));
  if (startRadio()) {
    Serial.printf("# hub mac %s, channel %ld\n", WiFi.macAddress().c_str(), static_cast<long>(WiFi.channel()));
  } else {
    Serial.println("# radio start failed");
  }
  startRoomLink(onRoomState);
  startWebPanel(sendWebCommand);
  if (WiFi.status() == WL_CONNECTED) {
    reportFirmware();
  }
}

void loop() {
  checkFirmwareIfDue();
  updateRoomLink();
  updateWebPanel();
  handleSerialCommands();
  updateBlink();
  ReceivedPacket received;
  while (xQueueReceive(receivedPackets, &received, 0) == pdTRUE) {
    handlePacket(received);
  }
  delay(10);
}