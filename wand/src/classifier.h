#pragma once

#include <stddef.h>

constexpr size_t CLASSIFIER_AXES = 6;
constexpr size_t CLASSIFIER_MAX_SAMPLES = 300;
constexpr size_t CLASSIFIER_MIN_SAMPLES = 12;

struct Classification {
  int label;
  float confidence;
};

void clearGesture();
bool addGestureSample(const float values[CLASSIFIER_AXES]);
size_t gestureSampleCount();
Classification classifyGesture();
const char *gestureLabelName(int label);
