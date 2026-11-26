#pragma once

#include <stddef.h>

// same rules as tools/segmenter.py
constexpr float SEGMENT_START_DPS = 120.0f;
constexpr float SEGMENT_STOP_DPS = 40.0f;
constexpr size_t SEGMENT_QUIET_SAMPLES = 8;
constexpr size_t SEGMENT_PRE_ROLL = 5;
constexpr size_t SEGMENT_MAX_SAMPLES = 150;
constexpr size_t SEGMENT_MIN_SAMPLES = 12;
constexpr size_t SEGMENT_COOLDOWN_SAMPLES = 40;

bool pushMotionSample(const float values[6]);
