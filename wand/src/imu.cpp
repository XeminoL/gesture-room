#include "imu.h"

#include <Arduino.h>
#include <Wire.h>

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
constexpr uint8_t GYRO_RANGE_2000_DPS = 0x18;
constexpr uint8_t ACCEL_RANGE_16_G = 0x18;
constexpr float ACCEL_LSB_PER_G = 2048.0f;
constexpr float GYRO_LSB_PER_DPS = 16.4f;
constexpr size_t RAW_LENGTH = 14;

constexpr int CALIBRATION_SAMPLES = 100;
constexpr uint32_t CALIBRATION_PERIOD_MS = 10;
constexpr float STILL_LIMIT_DPS = 5.0f;
constexpr uint32_t SETTLE_MS = 300;

uint8_t imuAddress = 0;
float gyroBiasX = 0;
float gyroBiasY = 0;
float gyroBiasZ = 0;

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

int16_t toInt16(const uint8_t *bytes) {
  return static_cast<int16_t>((bytes[0] << 8) | bytes[1]);
}

void beginImuBus() {
  Wire.begin(SDA_PIN, SCL_PIN, I2C_CLOCK_HZ);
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
         writeRegister(REG_GYRO_CONFIG, GYRO_RANGE_2000_DPS) &&
         writeRegister(REG_ACCEL_CONFIG, ACCEL_RANGE_16_G);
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
  return true;
}

bool imuConnected() {
  return imuAddress != 0;
}

bool readRaw(ImuSample &sample) {
  uint8_t raw[RAW_LENGTH];
  if (!readRegisters(REG_ACCEL_XOUT_H, raw, sizeof(raw))) {
    Serial.println("# imu read failed");
    imuAddress = 0;
    return false;
  }
  sample.ax = toInt16(raw + 0) / ACCEL_LSB_PER_G;
  sample.ay = toInt16(raw + 2) / ACCEL_LSB_PER_G;
  sample.az = toInt16(raw + 4) / ACCEL_LSB_PER_G;
  sample.gx = toInt16(raw + 8) / GYRO_LSB_PER_DPS;
  sample.gy = toInt16(raw + 10) / GYRO_LSB_PER_DPS;
  sample.gz = toInt16(raw + 12) / GYRO_LSB_PER_DPS;
  return true;
}

bool readImu(ImuSample &sample) {
  if (!readRaw(sample)) {
    return false;
  }
  sample.gx -= gyroBiasX;
  sample.gy -= gyroBiasY;
  sample.gz -= gyroBiasZ;
  return true;
}

bool calibrateGyro() {
  constexpr int AXES = 3;
  delay(SETTLE_MS);
  float sum[AXES] = {0, 0, 0};
  float low[AXES] = {1e9f, 1e9f, 1e9f};
  float high[AXES] = {-1e9f, -1e9f, -1e9f};
  ImuSample sample;
  for (int count = 0; count < CALIBRATION_SAMPLES; count++) {
    if (!readRaw(sample)) {
      return false;
    }
    float values[AXES] = {sample.gx, sample.gy, sample.gz};
    for (int axis = 0; axis < AXES; axis++) {
      sum[axis] += values[axis];
      low[axis] = min(low[axis], values[axis]);
      high[axis] = max(high[axis], values[axis]);
    }
    delay(CALIBRATION_PERIOD_MS);
  }
  for (int axis = 0; axis < AXES; axis++) {
    if (high[axis] - low[axis] > STILL_LIMIT_DPS) {
      Serial.println("# calibration skipped, keep the wand still and send 'c'");
      return false;
    }
  }
  gyroBiasX = sum[0] / CALIBRATION_SAMPLES;
  gyroBiasY = sum[1] / CALIBRATION_SAMPLES;
  gyroBiasZ = sum[2] / CALIBRATION_SAMPLES;
  Serial.printf("# gyro bias %.2f %.2f %.2f dps\n", gyroBiasX, gyroBiasY, gyroBiasZ);
  return true;
}