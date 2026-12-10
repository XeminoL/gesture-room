#include <Arduino.h>
#include <WiFi.h>

#include "classifier.h"
#include "gesture_link.h"
#include "imu.h"
#include "log.h"
#include "radio.h"
#include "segmenter.h"

constexpr char STREAM_TOGGLE_COMMAND = 's';
constexpr char CALIBRATE_COMMAND = 'c';
constexpr char CSV_HEADER[] = "t_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps";
constexpr uint32_t SAMPLE_PERIOD_US = 10000;
constexpr uint32_t RETRY_PERIOD_MS = 1000;
constexpr uint32_t HEARTBEAT_PERIOD_MS = 1000;
constexpr uint32_t BOOT_DELAY_MS = 1000;
constexpr uint8_t HEARTBEAT_COPIES = 1;
constexpr uint8_t GESTURE_COPIES = 3;
constexpr uint8_t STREAM_SEGMENT = 0;
constexpr float CONFIDENCE_THRESHOLD = 0.7f;
// one command per motion: ignore what follows a sent gesture for a moment
constexpr uint32_t GESTURE_COOLDOWN_MS = 700;
// one circle takes longer than 0.55 s and one flick less than 1.2 s (100 Hz samples)
constexpr size_t CIRCLE_MIN_SAMPLES = 55;
constexpr size_t FLICK_MAX_SAMPLES = 120;
// a long flick is often the end of a circle, so it has to be a confident one
constexpr size_t FLICK_LONG_SAMPLES = 90;
constexpr float FLICK_LONG_MIN_CONFIDENCE = 0.9f;
// quick twitches of the hand look like very short flicks: drop the shortest, demand confidence from the rest
constexpr size_t FLICK_MIN_SAMPLES = 25;
constexpr size_t FLICK_SHORT_SAMPLES = 35;
constexpr float FLICK_SHORT_MIN_CONFIDENCE = 0.9f;
constexpr int CIRCLE_LABEL = 1;
constexpr int FLICK_LABEL = 2;
constexpr int IDLE_LABEL = 0;

uint32_t nextSampleUs = 0;
uint32_t nextHeartbeatMs = 0;
uint32_t nextRetryMs = 0;
bool streaming = false;
bool hasSentGesture = false;
uint32_t lastGestureMs = 0;

void sendHeartbeatIfDue() {
  if (static_cast<int32_t>(millis() - nextHeartbeatMs) < 0) {
    return;
  }
  nextHeartbeatMs = millis() + HEARTBEAT_PERIOD_MS;
  if (!sendLinkPacket(LINK_HEARTBEAT, GESTURE_NONE, HEARTBEAT_COPIES)) {
    logWithoutBlocking("# heartbeat send failed\n");
  }
}

void classifyMotion() {
  uint32_t startUs = micros();
  Classification result = classifyGesture();
  uint32_t elapsedUs = micros() - startUs;
  logWithoutBlocking("# gesture %s %.2f (%u samples, %lu us)\n", gestureLabelName(result.label), result.confidence,
                     static_cast<unsigned>(gestureSampleCount()), elapsedUs);
  if (result.label == IDLE_LABEL || result.confidence < CONFIDENCE_THRESHOLD) {
    return;
  }
  size_t samples = gestureSampleCount();
  if ((result.label == CIRCLE_LABEL && samples < CIRCLE_MIN_SAMPLES) ||
      (result.label == FLICK_LABEL && samples > FLICK_MAX_SAMPLES) ||
      (result.label == FLICK_LABEL && samples > FLICK_LONG_SAMPLES && result.confidence < FLICK_LONG_MIN_CONFIDENCE) ||
      (result.label == FLICK_LABEL && samples < FLICK_MIN_SAMPLES) ||
      (result.label == FLICK_LABEL && samples < FLICK_SHORT_SAMPLES && result.confidence < FLICK_SHORT_MIN_CONFIDENCE)) {
    return;
  }
  if (hasSentGesture && millis() - lastGestureMs < GESTURE_COOLDOWN_MS) {
    return;
  }
  hasSentGesture = true;
  lastGestureMs = millis();
  uint8_t gesture = static_cast<uint8_t>(result.label);
  if (!sendLinkPacket(LINK_GESTURE, gesture, GESTURE_COPIES)) {
    logWithoutBlocking("# gesture send failed\n");
  }
}

void sendSample(const float values[CLASSIFIER_AXES]) {
  int16_t packed[SAMPLE_AXES];
  for (int axis = 0; axis < SAMPLE_AXES; axis++) {
    float scale = axis < 3 ? SAMPLE_ACCEL_SCALE : SAMPLE_GYRO_SCALE;
    packed[axis] = static_cast<int16_t>(lroundf(values[axis] * scale));
  }
  sendSamplePacket(STREAM_SEGMENT, packed);
}

void toggleStreaming() {
  streaming = !streaming;
  Serial.printf("# streaming %s\n", streaming ? "on" : "off");
  if (streaming) {
    Serial.println(CSV_HEADER);
  }
}

void handleSerialCommands() {
  while (Serial.available() > 0) {
    char command = Serial.read();
    if (command == STREAM_TOGGLE_COMMAND) {
      toggleStreaming();
    } else if (command == CALIBRATE_COMMAND && imuConnected()) {
      calibrateGyro();
    }
  }
}

void retryImuIfDue() {
  if (static_cast<int32_t>(millis() - nextRetryMs) < 0) {
    return;
  }
  nextRetryMs = millis() + RETRY_PERIOD_MS;
  if (!connectImu()) {
    return;
  }
  calibrateGyro();
  logWithoutBlocking("# imu ready, send '%c' to stream, '%c' to calibrate\n", STREAM_TOGGLE_COMMAND,
                     CALIBRATE_COMMAND);
  nextSampleUs = micros();
}

void sampleImuIfDue() {
  if (static_cast<int32_t>(micros() - nextSampleUs) < 0) {
    return;
  }
  nextSampleUs += SAMPLE_PERIOD_US;
  ImuSample sample;
  if (!readImu(sample)) {
    return;
  }
  float values[CLASSIFIER_AXES] = {sample.ax, sample.ay, sample.az, sample.gx, sample.gy, sample.gz};
  sendSample(values);
  if (pushMotionSample(values)) {
    classifyMotion();
  }
  if (streaming) {
    Serial.printf("%lu,%.3f,%.3f,%.3f,%.2f,%.2f,%.2f\n",
                  millis(), sample.ax, sample.ay, sample.az, sample.gx, sample.gy, sample.gz);
  }
}

void setup() {
  Serial.begin(115200);
  beginImuBus();
  delay(BOOT_DELAY_MS);
  if (startRadio()) {
    logWithoutBlocking("# wand mac %s, channel %u\n", WiFi.macAddress().c_str(), radioChannel());
  } else {
    logWithoutBlocking("# radio start failed\n");
  }
  listI2cDevices();
}

void loop() {
  sendHeartbeatIfDue();
  handleSerialCommands();
  if (!imuConnected()) {
    retryImuIfDue();
    return;
  }
  sampleImuIfDue();
}
