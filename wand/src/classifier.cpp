#include "classifier.h"

#include <math.h>

#include "gesture_model.h"

using namespace gesture_model;

constexpr size_t ACCEL_AXES = 3;
constexpr size_t STATS_PER_BLOCK = 6;

float samples[CLASSIFIER_MAX_SAMPLES][CLASSIFIER_AXES];
size_t sampleCount = 0;

void clearGesture() {
  sampleCount = 0;
}

bool addGestureSample(const float values[CLASSIFIER_AXES]) {
  if (sampleCount >= CLASSIFIER_MAX_SAMPLES) {
    return false;
  }
  for (size_t axis = 0; axis < CLASSIFIER_AXES; axis++) {
    samples[sampleCount][axis] = values[axis];
  }
  sampleCount++;
  return true;
}

size_t gestureSampleCount() {
  return sampleCount;
}

float scaled(size_t row, size_t axis) {
  return samples[row][axis] / (axis < ACCEL_AXES ? ACCEL_SCALE_G : GYRO_SCALE_DPS);
}

void blockStats(size_t firstAxis, float *out) {
  float length = static_cast<float>(sampleCount);
  for (size_t offset = 0; offset < ACCEL_AXES; offset++) {
    size_t axis = firstAxis + offset;
    float sum = 0.0f;
    float minimum = scaled(0, axis);
    float maximum = minimum;
    size_t minimumAt = 0;
    size_t maximumAt = 0;
    for (size_t row = 0; row < sampleCount; row++) {
      float value = scaled(row, axis);
      sum += value;
      if (value > maximum) {
        maximum = value;
        maximumAt = row;
      }
      if (value < minimum) {
        minimum = value;
        minimumAt = row;
      }
    }
    float mean = sum / length;
    float squares = 0.0f;
    for (size_t row = 0; row < sampleCount; row++) {
      float difference = scaled(row, axis) - mean;
      squares += difference * difference;
    }
    out[0 * ACCEL_AXES + offset] = mean;
    out[1 * ACCEL_AXES + offset] = sqrtf(squares / length);
    out[2 * ACCEL_AXES + offset] = minimum;
    out[3 * ACCEL_AXES + offset] = maximum;
    out[4 * ACCEL_AXES + offset] = maximumAt / length;
    out[5 * ACCEL_AXES + offset] = minimumAt / length;
  }
}

void extractFeatures(float *features) {
  blockStats(0, features);
  blockStats(ACCEL_AXES, features + STATS_PER_BLOCK * ACCEL_AXES);
  float *rest = features + 2 * STATS_PER_BLOCK * ACCEL_AXES;
  for (size_t offset = 0; offset < ACCEL_AXES; offset++) {
    float angle = 0.0f;
    for (size_t row = 0; row < sampleCount; row++) {
      angle += samples[row][ACCEL_AXES + offset];
    }
    rest[offset] = angle * SAMPLE_PERIOD_S / ANGLE_SCALE_DEG;
    rest[ACCEL_AXES + offset] = scaled(0, offset);
    rest[2 * ACCEL_AXES + offset] = scaled(sampleCount - 1, offset);
  }
}

Classification classifyGesture() {
  Classification result = {0, 0.0f};
  if (sampleCount < CLASSIFIER_MIN_SAMPLES) {
    return result;
  }
  float features[FEATURES];
  extractFeatures(features);
  for (size_t i = 0; i < FEATURES; i++) {
    features[i] = (features[i] - MEAN[i]) / STD[i];
  }
  float hidden[HIDDEN];
  for (size_t j = 0; j < HIDDEN; j++) {
    float sum = B1[j];
    for (size_t i = 0; i < FEATURES; i++) {
      sum += features[i] * W1[i * HIDDEN + j];
    }
    hidden[j] = sum > 0.0f ? sum : 0.0f;
  }
  float logits[CLASSES];
  float largest = -INFINITY;
  for (size_t k = 0; k < CLASSES; k++) {
    float sum = B2[k];
    for (size_t j = 0; j < HIDDEN; j++) {
      sum += hidden[j] * W2[j * CLASSES + k];
    }
    logits[k] = sum;
    if (sum > largest) {
      largest = sum;
      result.label = static_cast<int>(k);
    }
  }
  float total = 0.0f;
  for (size_t k = 0; k < CLASSES; k++) {
    total += expf(logits[k] - largest);
  }
  result.confidence = 1.0f / total;
  return result;
}

const char *gestureLabelName(int label) {
  return LABELS[label];
}
