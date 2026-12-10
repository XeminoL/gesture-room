#pragma once

#include <stdint.h>

constexpr uint32_t LINK_MAGIC = 0x47524D31;
constexpr uint8_t LINK_FALLBACK_CHANNEL = 1;
constexpr int SAMPLE_AXES = 6;
constexpr float SAMPLE_ACCEL_SCALE = 1000.0f;
constexpr float SAMPLE_GYRO_SCALE = 10.0f;

enum LinkKind : uint8_t {
  LINK_HEARTBEAT = 0,
  LINK_GESTURE = 1,
  LINK_SAMPLE = 2,
};

// codes match the label order in tools/train_gestures.py (idle = 0)
enum Gesture : uint8_t {
  GESTURE_NONE = 0,
  GESTURE_CIRCLE = 1,
  GESTURE_FLICK = 2,
};

struct __attribute__((packed)) LinkPacket {
  uint32_t magic;
  uint8_t kind;
  uint8_t gesture;
  uint32_t sequence;
};

struct __attribute__((packed)) SamplePacket {
  uint32_t magic;
  uint8_t kind;
  uint8_t segment;
  uint32_t sequence;
  int16_t values[SAMPLE_AXES];
};