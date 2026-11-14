#include "radio.h"

#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "gesture_link.h"

constexpr uint8_t BROADCAST_ADDRESS[] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
constexpr uint32_t COPY_GAP_MS = 3;

uint32_t nextSequence = 0;

bool startRadio() {
  WiFi.mode(WIFI_STA);
  if (esp_wifi_set_channel(LINK_CHANNEL, WIFI_SECOND_CHAN_NONE) != ESP_OK) {
    return false;
  }
  if (esp_now_init() != ESP_OK) {
    return false;
  }
  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST_ADDRESS, sizeof(BROADCAST_ADDRESS));
  peer.channel = LINK_CHANNEL;
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  return esp_now_add_peer(&peer) == ESP_OK;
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