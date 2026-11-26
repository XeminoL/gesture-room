#include <Arduino.h>
#include <WiFi.h>

#include "gesture_link.h"
#include "imu.h"
#include "radio.h"

constexpr char STREAM_TOGGLE_COMMAND = 's';
constexpr char CALIBRATE_COMMAND = 'c';
constexpr char CSV_HEADER[] = "t_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps,button";
constexpr uint32_t SAMPLE_PERIOD_US = 10000;
constexpr uint32_t RETRY_PERIOD_MS = 1000;
constexpr uint32_t HEARTBEAT_PERIOD_MS = 1000;
constexpr uint32_t BOOT_DELAY_MS = 1000;
constexpr int BUTTON_PIN_NUMBER = BUTTON_PIN;
constexpr uint32_t DEBOUNCE_MS = 30;
constexpr uint8_t HEARTBEAT_COPIES = 1;

uint32_t nextSampleUs = 0;
uint32_t nextHeartbeatMs = 0;
uint32_t nextRetryMs = 0;
bool buttonPressed = false;
uint32_t lastButtonChangeMs = 0;
bool streaming = false;
uint8_t segment = 0;

void sendHeartbeatIfDue() {
  if (static_cast<int32_t>(millis() - nextHeartbeatMs) < 0) {
    return;
  }
  nextHeartbeatMs = millis() + HEARTBEAT_PERIOD_MS;
  if (!sendLinkPacket(LINK_HEARTBEAT, GESTURE_NONE, HEARTBEAT_COPIES)) {
    Serial.println("# heartbeat send failed");
  }
}

void updateButton() {
  bool pressed = digitalRead(BUTTON_PIN_NUMBER) == LOW;
  if (pressed == buttonPressed || millis() - lastButtonChangeMs < DEBOUNCE_MS) {
    return;
  }
  buttonPressed = pressed;
  lastButtonChangeMs = millis();
  if (pressed) {
    segment++;
  }
}

void sendSample(const ImuSample &sample) {
  int16_t values[SAMPLE_AXES] = {
      static_cast<int16_t>(lroundf(sample.ax * SAMPLE_ACCEL_SCALE)),
      static_cast<int16_t>(lroundf(sample.ay * SAMPLE_ACCEL_SCALE)),
      static_cast<int16_t>(lroundf(sample.az * SAMPLE_ACCEL_SCALE)),
      static_cast<int16_t>(lroundf(sample.gx * SAMPLE_GYRO_SCALE)),
      static_cast<int16_t>(lroundf(sample.gy * SAMPLE_GYRO_SCALE)),
      static_cast<int16_t>(lroundf(sample.gz * SAMPLE_GYRO_SCALE)),
  };
  sendSamplePacket(segment, values);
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
  Serial.printf("# imu ready, send '%c' to stream, '%c' to calibrate\n", STREAM_TOGGLE_COMMAND, CALIBRATE_COMMAND);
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
  if (buttonPressed) {
    sendSample(sample);
  }
  if (!streaming) {
    return;
  }
  Serial.printf("%lu,%.3f,%.3f,%.3f,%.2f,%.2f,%.2f,%d\n",
                millis(), sample.ax, sample.ay, sample.az, sample.gx, sample.gy, sample.gz,
                buttonPressed ? 1 : 0);
}

void setup() {
  Serial.begin(115200);
  pinMode(BUTTON_PIN_NUMBER, INPUT_PULLUP);
  beginImuBus();
  delay(BOOT_DELAY_MS);
  if (startRadio()) {
    Serial.printf("# wand mac %s, channel %u\n", WiFi.macAddress().c_str(), radioChannel());
  } else {
    Serial.println("# radio start failed");
  }
  listI2cDevices();
}

void loop() {
  sendHeartbeatIfDue();
  updateButton();
  handleSerialCommands();
  if (!imuConnected()) {
    retryImuIfDue();
    return;
  }
  sampleImuIfDue();
}