#pragma once

#include <stdint.h>

using RoomStateHandler = void (*)(bool lightOn, int fanLevel, float temperature);

void startRoomLink(RoomStateHandler onState);
void updateRoomLink();
bool publishGesture(uint8_t gesture, const char *source = "wand");
bool roomLinkConnected();
void setBrokerAddress(const char *address);