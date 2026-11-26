#include "segmenter.h"

#include <math.h>

#include "classifier.h"

float history[SEGMENT_PRE_ROLL][CLASSIFIER_AXES];
size_t historyCount = 0;
size_t historyNext = 0;
bool inSegment = false;
size_t quietSamples = 0;
size_t cooldownSamples = 0;

float rotationSpeed(const float values[CLASSIFIER_AXES]) {
  return sqrtf(values[3] * values[3] + values[4] * values[4] + values[5] * values[5]);
}

void remember(const float values[CLASSIFIER_AXES]) {
  for (size_t axis = 0; axis < CLASSIFIER_AXES; axis++) {
    history[historyNext][axis] = values[axis];
  }
  historyNext = (historyNext + 1) % SEGMENT_PRE_ROLL;
  if (historyCount < SEGMENT_PRE_ROLL) {
    historyCount++;
  }
}

void startSegment() {
  clearGesture();
  size_t oldest = (historyNext + SEGMENT_PRE_ROLL - historyCount) % SEGMENT_PRE_ROLL;
  for (size_t i = 0; i < historyCount; i++) {
    addGestureSample(history[(oldest + i) % SEGMENT_PRE_ROLL]);
  }
  inSegment = true;
  quietSamples = 0;
}

bool pushMotionSample(const float values[CLASSIFIER_AXES]) {
  float speed = rotationSpeed(values);
  bool finished = false;
  if (!inSegment) {
    if (cooldownSamples > 0) {
      cooldownSamples--;
    } else if (speed > SEGMENT_START_DPS) {
      startSegment();
    }
  }
  if (inSegment) {
    addGestureSample(values);
    quietSamples = speed < SEGMENT_STOP_DPS ? quietSamples + 1 : 0;
    if (quietSamples >= SEGMENT_QUIET_SAMPLES || gestureSampleCount() >= SEGMENT_MAX_SAMPLES) {
      finished = gestureSampleCount() >= SEGMENT_MIN_SAMPLES;
      inSegment = false;
      cooldownSamples = SEGMENT_COOLDOWN_SAMPLES;
    }
  }
  remember(values);
  return finished;
}
