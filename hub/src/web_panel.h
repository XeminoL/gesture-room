#pragma once

#include <stdint.h>

// sends a command from the web page the same way as a wand gesture; returns false when it could not be sent
using WebCommandHandler = bool (*)(uint8_t gesture);

void startWebPanel(WebCommandHandler onCommand);
void updateWebPanel();

// what the hub learns elsewhere, shown on the page; changes are written to the event log
void notePanelWandPacket(int rssi, uint32_t missed);
void notePanelGesture(const char *name, bool published);
void notePanelRoomState(bool lightOn, int fanLevel, float temperature);
void recordEvent(const char *format, ...);