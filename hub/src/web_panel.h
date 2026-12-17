#pragma once

#include <stdint.h>

using WebCommandHandler = bool (*)(uint8_t gesture);

void startWebPanel(WebCommandHandler onCommand);
void updateWebPanel();

void notePanelWandPacket(int rssi, uint32_t missed);
void notePanelGesture(const char *name, bool published);
void notePanelRoomState(bool lightOn, int fanLevel, float temperature);
void recordEvent(const char *format, ...);