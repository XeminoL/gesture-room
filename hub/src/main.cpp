#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "gesture_link.h"
#include "ota.h"
#include "secrets.h"

constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;
constexpr uint32_t WIFI_POLL_MS = 100;
constexpr size_t QUEUE_LENGTH = 16;
constexpr size_t MAC_LENGTH = 6;
constexpr int LIGHT_PIN = 48;

struct ReceivedPacket {
  uint8_t sender[MAC_LENGTH];
  int rssi;
  LinkPacket packet;
};

QueueHandle_t receivedPackets;
bool hasLastSequence = false;
uint32_t lastSequence = 0;
uint32_t missedPackets = 0;
bool lightOn = false;

void onReceive(const esp_now_recv_info_t *info, const uint8_t *data, int length) {
  if (length != sizeof(LinkPacket)) {
    return;
  }
  ReceivedPacket received;
  memcpy(&received.packet, data, sizeof(LinkPacket));
  if (received.packet.magic != LINK_MAGIC) {
    return;
  }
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

void printPacket(const ReceivedPacket &received) {
  const uint8_t *mac = received.sender;
  Serial.printf("%s seq=%lu gesture=%u from=%02X:%02X:%02X:%02X:%02X:%02X rssi=%d missed=%lu\n",
                kindName(received.packet.kind),
                received.packet.sequence,
                received.packet.gesture,
                mac[0], mac[1], mac[2], mac[3], mac[4], mac[5],
                received.rssi,
                missedPackets);
}

void applyGesture(uint8_t gesture) {
  if (gesture != GESTURE_TOGGLE_LIGHT) {
    return;
  }
  lightOn = !lightOn;
  digitalWrite(LIGHT_PIN, lightOn ? HIGH : LOW);
  Serial.printf("# light %s\n", lightOn ? "on" : "off");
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
  if (WiFi.status() == WL_CONNECTED) {
    reportFirmware();
  }
}

void loop() {
  checkFirmwareIfDue();
  ReceivedPacket received;
  while (xQueueReceive(receivedPackets, &received, 0) == pdTRUE) {
    if (isDuplicate(received.packet.sequence)) {
      continue;
    }
    countMissed(received.packet.sequence);
    printPacket(received);
    if (received.packet.kind == LINK_GESTURE) {
      applyGesture(received.packet.gesture);
    }
  }
  delay(10);
}