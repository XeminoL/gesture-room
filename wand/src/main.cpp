#include <Arduino.h>
#include <WiFi.h>
#include <Wire.h>

#include "gesture_link.h"
#include "radio.h"

constexpr int SDA_PIN = IMU_SDA_PIN;
constexpr int SCL_PIN = IMU_SCL_PIN;
constexpr uint32_t I2C_CLOCK_HZ = 400000;

constexpr uint8_t IMU_ADDRESSES[] = {0x68, 0x69};
constexpr uint8_t REG_SMPLRT_DIV = 0x19;
constexpr uint8_t REG_CONFIG = 0x1A;
constexpr uint8_t REG_GYRO_CONFIG = 0x1B;
constexpr uint8_t REG_ACCEL_CONFIG = 0x1C;
constexpr uint8_t REG_ACCEL_XOUT_H = 0x3B;
constexpr uint8_t REG_PWR_MGMT_1 = 0x6B;
constexpr uint8_t REG_WHO_AM_I = 0x75;

constexpr uint8_t CLOCK_PLL_GYRO_X = 0x01;
constexpr uint8_t DLPF_44_HZ = 0x03;
constexpr uint8_t SAMPLE_DIV_100_HZ = 9;
constexpr uint8_t GYRO_RANGE_500_DPS = 0x08;
constexpr uint8_t ACCEL_RANGE_8_G = 0x10;
constexpr float ACCEL_LSB_PER_G = 4096.0f;
constexpr float GYRO_LSB_PER_DPS = 65.5f;

constexpr char STREAM_TOGGLE_COMMAND = 's';
constexpr char CSV_HEADER[] = "t_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps";
constexpr uint32_t SAMPLE_PERIOD_US = 10000;
constexpr uint32_t RETRY_PERIOD_MS = 1000;
constexpr uint32_t HEARTBEAT_PERIOD_MS = 1000;
constexpr int BUTTON_PIN_NUMBER = BUTTON_PIN;
constexpr uint32_t DEBOUNCE_MS = 30;
constexpr uint8_t HEARTBEAT_COPIES = 1;
constexpr uint8_t GESTURE_COPIES = 3;

uint8_t imuAddress = 0;
uint32_t nextSampleUs = 0;
uint32_t nextHeartbeatMs = 0;
uint32_t nextRetryMs = 0;
bool buttonPressed = false;
bool streaming = false;
uint32_t lastButtonChangeMs = 0;

void sendHeartbeatIfDue() {
  if (static_cast<int32_t>(millis() - nextHeartbeatMs) < 0) {
    return;
  }
  nextHeartbeatMs = millis() + HEARTBEAT_PERIOD_MS;
  if (!sendLinkPacket(LINK_HEARTBEAT, GESTURE_NONE, HEARTBEAT_COPIES)) {
    Serial.println("# heartbeat send failed");
  }
}

void sendGestureOnButtonPress() {
  bool pressed = digitalRead(BUTTON_PIN_NUMBER) == LOW;
  if (pressed == buttonPressed || millis() - lastButtonChangeMs < DEBOUNCE_MS) {
    return;
  }
  buttonPressed = pressed;
  lastButtonChangeMs = millis();
  if (!pressed) {
    return;
  }
  if (sendLinkPacket(LINK_GESTURE, GESTURE_TOGGLE_LIGHT, GESTURE_COPIES)) {
    Serial.println("# gesture toggle_light sent");
  } else {
    Serial.println("# gesture send failed");
  }
}

bool writeRegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(imuAddress);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool readRegisters(uint8_t reg, uint8_t *buffer, size_t length) {
  Wire.beginTransmission(imuAddress);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom(imuAddress, static_cast<uint8_t>(length)) != length) {
    return false;
  }
  for (size_t i = 0; i < length; i++) {
    buffer[i] = Wire.read();
  }
  return true;
}

void listI2cDevices() {
  Serial.print("# i2c devices:");
  int found = 0;
  for (uint8_t address = 1; address < 127; address++) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf(" 0x%02X", address);
      found++;
    }
  }
  Serial.println(found == 0 ? " none" : "");
}

uint8_t findImu() {
  for (uint8_t address : IMU_ADDRESSES) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      return address;
    }
  }
  return 0;
}

bool configureImu() {
  if (!writeRegister(REG_PWR_MGMT_1, CLOCK_PLL_GYRO_X)) {
    return false;
  }
  delay(100);
  uint8_t whoAmI = 0;
  readRegisters(REG_WHO_AM_I, &whoAmI, 1);
  Serial.printf("# imu at 0x%02X, who_am_i 0x%02X\n", imuAddress, whoAmI);
  return writeRegister(REG_CONFIG, DLPF_44_HZ) &&
         writeRegister(REG_SMPLRT_DIV, SAMPLE_DIV_100_HZ) &&
         writeRegister(REG_GYRO_CONFIG, GYRO_RANGE_500_DPS) &&
         writeRegister(REG_ACCEL_CONFIG, ACCEL_RANGE_8_G);
}

bool connectImu() {
  imuAddress = findImu();
  if (imuAddress == 0) {
    Serial.println("# imu not found at 0x68 or 0x69");
    return false;
  }
  if (!configureImu()) {
    Serial.println("# imu configuration failed");
    imuAddress = 0;
    return false;
  }
  Serial.printf("# imu ready at 0x%02X, send '%c' to toggle streaming\n", imuAddress, STREAM_TOGGLE_COMMAND);
  return true;
}

void handleSerialCommands() {
  while (Serial.available() > 0) {
    if (Serial.read() != STREAM_TOGGLE_COMMAND) {
      continue;
    }
    streaming = !streaming;
    Serial.printf("# streaming %s\n", streaming ? "on" : "off");
    if (streaming) {
      Serial.println(CSV_HEADER);
    }
  }
}

int16_t toInt16(const uint8_t *bytes) {
  return static_cast<int16_t>((bytes[0] << 8) | bytes[1]);
}

void sampleImu() {
  uint8_t raw[14];
  if (!readRegisters(REG_ACCEL_XOUT_H, raw, sizeof(raw))) {
    Serial.println("# imu read failed");
    imuAddress = 0;
    return;
  }
  if (!streaming) {
    return;
  }
  Serial.printf("%lu,%.3f,%.3f,%.3f,%.2f,%.2f,%.2f\n",
                millis(),
                toInt16(raw + 0) / ACCEL_LSB_PER_G,
                toInt16(raw + 2) / ACCEL_LSB_PER_G,
                toInt16(raw + 4) / ACCEL_LSB_PER_G,
                toInt16(raw + 8) / GYRO_LSB_PER_DPS,
                toInt16(raw + 10) / GYRO_LSB_PER_DPS,
                toInt16(raw + 12) / GYRO_LSB_PER_DPS);
}

void retryImuIfDue() {
  if (static_cast<int32_t>(millis() - nextRetryMs) < 0) {
    return;
  }
  nextRetryMs = millis() + RETRY_PERIOD_MS;
  if (connectImu()) {
    nextSampleUs = micros();
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(BUTTON_PIN_NUMBER, INPUT_PULLUP);
  Wire.begin(SDA_PIN, SCL_PIN, I2C_CLOCK_HZ);
  delay(1000);
  if (startRadio()) {
    Serial.printf("# wand mac %s, channel %u\n", WiFi.macAddress().c_str(), radioChannel());
  } else {
    Serial.println("# radio start failed");
  }
  listI2cDevices();
}

void loop() {
  sendHeartbeatIfDue();
  sendGestureOnButtonPress();
  handleSerialCommands();
  if (imuAddress == 0) {
    retryImuIfDue();
    return;
  }
  if (static_cast<int32_t>(micros() - nextSampleUs) < 0) {
    return;
  }
  nextSampleUs += SAMPLE_PERIOD_US;
  sampleImu();
}