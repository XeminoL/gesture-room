#pragma once

#include <stdint.h>

constexpr uint32_t LINK_MAGIC = 0x47524D31;
constexpr uint8_t LINK_FALLBACK_CHANNEL = 1;

enum LinkKind : uint8_t {
  LINK_HEARTBEAT = 0,
  LINK_GESTURE = 1,
};

enum Gesture : uint8_t {
  GESTURE_NONE = 0,
  GESTURE_TOGGLE_LIGHT = 1,
};

struct __attribute__((packed)) LinkPacket {
  uint32_t magic;
  uint8_t kind;
  uint8_t gesture;
  uint32_t sequence;
};