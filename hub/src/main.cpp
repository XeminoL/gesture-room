#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "gesture_link.h"

constexpr size_t QUEUE_LENGTH = 16;
constexpr size_t MAC_LENGTH = 6;

struct ReceivedPacket {
  uint8_t sender[MAC_LENGTH];
  int rssi;
  LinkPacket packet;
};

QueueHandle_t receivedPackets;
bool hasLastSequence = false;
uint32_t lastSequence = 0;
uint32_t missedPackets = 0;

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

bool startRadio() {
  WiFi.mode(WIFI_STA);
  if (esp_wifi_set_channel(LINK_CHANNEL, WIFI_SECOND_CHAN_NONE) != ESP_OK) {
    return false;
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

void setup() {
  Serial.begin(115200);
  delay(1000);
  receivedPackets = xQueueCreate(QUEUE_LENGTH, sizeof(ReceivedPacket));
  if (startRadio()) {
    Serial.printf("# hub mac %s, channel %u\n", WiFi.macAddress().c_str(), LINK_CHANNEL);
  } else {
    Serial.println("# radio start failed");
  }
}

void loop() {
  ReceivedPacket received;
  while (xQueueReceive(receivedPackets, &received, 0) == pdTRUE) {
    countMissed(received.packet.sequence);
    printPacket(received);
  }
  delay(10);
}