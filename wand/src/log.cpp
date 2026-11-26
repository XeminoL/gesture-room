#include "log.h"

#include <Arduino.h>
#include <stdarg.h>

constexpr size_t LOG_LINE_LENGTH = 96;

// skip the line when USB is not read, printing would block the loop
void logWithoutBlocking(const char *format, ...) {
  char line[LOG_LINE_LENGTH];
  va_list args;
  va_start(args, format);
  int length = vsnprintf(line, sizeof(line), format, args);
  va_end(args);
  if (length > 0 && Serial.availableForWrite() >= length) {
    Serial.write(line, length);
  }
}
