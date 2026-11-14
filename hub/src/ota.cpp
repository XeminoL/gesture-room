#include "ota.h"

#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <HTTPUpdate.h>
#include <WiFi.h>

#include "secrets.h"

constexpr char COREIOT_BASE_URL[] = "http://app.coreiot.io/api/v1/";
constexpr char FIRMWARE_TITLE[] = "gesture-hub";
constexpr char FIRMWARE_VERSION[] = HUB_FIRMWARE_VERSION;
constexpr uint32_t CHECK_PERIOD_MS = 30000;
constexpr uint32_t HTTP_TIMEOUT_MS = 5000;
constexpr int HTTP_OK = 200;

uint32_t nextCheckMs = 0;

String deviceUrl(const char *path) {
  return String(COREIOT_BASE_URL) + COREIOT_HUB_TOKEN + path;
}

bool postTelemetry(const JsonDocument &telemetry) {
  String body;
  serializeJson(telemetry, body);
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(deviceUrl("/telemetry"));
  http.addHeader("Content-Type", "application/json");
  int status = http.POST(body);
  http.end();
  return status == HTTP_OK;
}

void reportState(const char *state, const char *error) {
  JsonDocument telemetry;
  telemetry["fw_state"] = state;
  if (error != nullptr) {
    telemetry["fw_error"] = error;
  }
  postTelemetry(telemetry);
}

void reportFirmware() {
  JsonDocument telemetry;
  telemetry["current_fw_title"] = FIRMWARE_TITLE;
  telemetry["current_fw_version"] = FIRMWARE_VERSION;
  telemetry["fw_state"] = "UPDATED";
  if (postTelemetry(telemetry)) {
    Serial.printf("# firmware %s %s reported\n", FIRMWARE_TITLE, FIRMWARE_VERSION);
  } else {
    Serial.println("# firmware report failed");
  }
}

bool readTargetFirmware(String &title, String &version) {
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(deviceUrl("/attributes?sharedKeys=fw_title,fw_version"));
  int status = http.GET();
  if (status != HTTP_OK) {
    http.end();
    Serial.printf("# firmware check failed, http %d\n", status);
    return false;
  }
  JsonDocument attributes;
  DeserializationError error = deserializeJson(attributes, http.getString());
  http.end();
  if (error) {
    Serial.println("# firmware check failed, bad json");
    return false;
  }
  title = attributes["shared"]["fw_title"] | "";
  version = attributes["shared"]["fw_version"] | "";
  return true;
}

void installFirmware(const String &title, const String &version) {
  Serial.printf("# updating %s to %s\n", FIRMWARE_VERSION, version.c_str());
  reportState("DOWNLOADING", nullptr);
  WiFiClient client;
  String url = deviceUrl("/firmware?title=") + title + "&version=" + version;
  httpUpdate.rebootOnUpdate(false);
  t_httpUpdate_return result = httpUpdate.update(client, url);
  if (result == HTTP_UPDATE_OK) {
    reportState("UPDATING", nullptr);
    Serial.println("# update written, restarting");
    delay(500);
    ESP.restart();
  }
  String reason = httpUpdate.getLastErrorString();
  Serial.printf("# update failed: %s\n", reason.c_str());
  reportState("FAILED", reason.c_str());
}

void checkFirmwareIfDue() {
  if (WiFi.status() != WL_CONNECTED || static_cast<int32_t>(millis() - nextCheckMs) < 0) {
    return;
  }
  nextCheckMs = millis() + CHECK_PERIOD_MS;
  String title;
  String version;
  if (!readTargetFirmware(title, version) || title != FIRMWARE_TITLE || version.isEmpty()) {
    return;
  }
  if (version != FIRMWARE_VERSION) {
    installFirmware(title, version);
  }
}