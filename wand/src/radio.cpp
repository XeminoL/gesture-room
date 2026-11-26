#include "radio.h"

#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "gesture_link.h"
#include "secrets.h"

constexpr uint8_t BROADCAST_ADDRESS[] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
constexpr uint32_t COPY_GAP_MS = 3;
constexpr uint8_t CHANNEL_NOT_FOUND = 0;

uint32_t nextSequence = 0;

uint8_t findHubChannel() {
  uint8_t channel = CHANNEL_NOT_FOUND;
  int networkCount = WiFi.scanNetworks();
  for (int index = 0; index < networkCount; index++) {
    if (WiFi.SSID(index) == WIFI_SSID) {
      channel = WiFi.channel(index);
      break;
    }
  }
  WiFi.scanDelete();
  return channel;
}

bool startRadio() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  uint8_t channel = findHubChannel();
  if (channel == CHANNEL_NOT_FOUND) {
    Serial.printf("# %s not found, using channel %u\n", WIFI_SSID, LINK_FALLBACK_CHANNEL);
    channel = LINK_FALLBACK_CHANNEL;
  }
  if (esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE) != ESP_OK) {
    return false;
  }
  if (esp_now_init() != ESP_OK) {
    return false;
  }
  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST_ADDRESS, sizeof(BROADCAST_ADDRESS));
  peer.channel = 0;
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  return esp_now_add_peer(&peer) == ESP_OK;
}

uint8_t radioChannel() {
  return WiFi.channel();
}

bool sendSamplePacket(uint8_t segment, const int16_t *values) {
  SamplePacket packet = {LINK_MAGIC, LINK_SAMPLE, segment, nextSequence++, {}};
  memcpy(packet.values, values, sizeof(packet.values));
  return esp_now_send(BROADCAST_ADDRESS, reinterpret_cast<const uint8_t *>(&packet), sizeof(packet)) == ESP_OK;
}

bool sendLinkPacket(uint8_t kind, uint8_t gesture, uint8_t copies) {
  LinkPacket packet = {LINK_MAGIC, kind, gesture, nextSequence++};
  bool anySent = false;
  for (uint8_t copy = 0; copy < copies; copy++) {
    if (copy > 0) {
      delay(COPY_GAP_MS);
    }
    if (esp_now_send(BROADCAST_ADDRESS, reinterpret_cast<const uint8_t *>(&packet), sizeof(packet)) == ESP_OK) {
      anySent = true;
    }
  }
  return anySent;
}