#pragma once

#include <stdint.h>

bool startRadio();
bool sendLinkPacket(uint8_t kind, uint8_t gesture, uint8_t copies);