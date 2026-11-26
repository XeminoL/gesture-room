#pragma once

#include <stdint.h>

bool startRadio();
uint8_t radioChannel();
bool sendLinkPacket(uint8_t kind, uint8_t gesture, uint8_t copies);
bool sendSamplePacket(uint8_t segment, const int16_t *values);