#pragma once

#include <stdint.h>

struct ImuSample {
  float ax;
  float ay;
  float az;
  float gx;
  float gy;
  float gz;
};

void beginImuBus();
void listI2cDevices();
bool connectImu();
bool imuConnected();
bool readImu(ImuSample &sample);
bool calibrateGyro();