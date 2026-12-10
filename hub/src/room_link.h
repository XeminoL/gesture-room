#pragma once

#include <stdint.h>

// called whenever the gateway reports a new room state
// temperature is NAN when the gateway does not send one
using RoomStateHandler = void (*)(bool lightOn, int fanLevel, float temperature);

void startRoomLink(RoomStateHandler onState);
void updateRoomLink();
// source tells the gateway where the command came from: "wand" or "web"
bool publishGesture(uint8_t gesture, const char *source = "wand");
bool roomLinkConnected();
// an empty address goes back to the Wi-Fi gateway
void setBrokerAddress(const char *address);