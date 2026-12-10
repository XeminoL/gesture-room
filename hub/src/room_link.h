#pragma once

#include <stdint.h>

// called whenever the gateway reports a new room state
using RoomStateHandler = void (*)(bool lightOn, int fanLevel);

void startRoomLink(RoomStateHandler onState);
void updateRoomLink();
bool publishGesture(uint8_t gesture);