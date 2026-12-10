#include "room_link.h"

#include <ArduinoJson.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <esp_random.h>

#include "gesture_link.h"

// the broker runs on the laptop: the Wi-Fi gateway when the laptop shares the hotspot,
// otherwise the address saved with setBrokerAddress
constexpr uint16_t BROKER_PORT = 1884;
constexpr char EVENT_TOPIC[] = "gesture-room/sim/event";
constexpr char STATE_TOPIC[] = "gesture-room/sim/state";
constexpr uint32_t RECONNECT_PERIOD_MS = 5000;
constexpr uint16_t SOCKET_TIMEOUT_S = 2;
constexpr uint16_t KEEPALIVE_S = 30;
constexpr size_t BUFFER_SIZE = 1024;
constexpr size_t ID_LENGTH = 40;
constexpr char SETTINGS_NAMESPACE[] = "room";
constexpr char BROKER_KEY[] = "broker";

WiFiClient brokerSocket;
PubSubClient broker(brokerSocket);
RoomStateHandler stateHandler = nullptr;
uint32_t nextConnectMs = 0;
uint32_t bootNonce = 0;
uint32_t publishedCount = 0;
char clientId[24];
IPAddress savedBroker;

const char *actionName(uint8_t gesture) {
  switch (gesture) {
    case GESTURE_CIRCLE:
      return "circle";
    case GESTURE_FLICK:
      return "flick";
    default:
      return nullptr;
  }
}

void onBrokerMessage(char *topic, uint8_t *payload, unsigned int length) {
  JsonDocument event;
  if (deserializeJson(event, payload, length) != DeserializationError::Ok) {
    return;
  }
  JsonVariant state = event["state"];
  if (!state["lightOn"].is<bool>() || !state["fanLevel"].is<int>()) {
    return;
  }
  if (stateHandler != nullptr) {
    float temperature = state["temperature"].is<float>() ? state["temperature"].as<float>() : NAN;
    stateHandler(state["lightOn"].as<bool>(), state["fanLevel"].as<int>(), temperature);
  }
}

void startRoomLink(RoomStateHandler onState) {
  stateHandler = onState;
  bootNonce = esp_random();
  uint8_t mac[6];
  WiFi.macAddress(mac);
  snprintf(clientId, sizeof(clientId), "gesture-hub-%02x%02x%02x", mac[3], mac[4], mac[5]);
  broker.setBufferSize(BUFFER_SIZE);
  broker.setSocketTimeout(SOCKET_TIMEOUT_S);
  broker.setKeepAlive(KEEPALIVE_S);
  broker.setCallback(onBrokerMessage);
  Preferences settings;
  settings.begin(SETTINGS_NAMESPACE, true);
  savedBroker.fromString(settings.getString(BROKER_KEY, ""));
  settings.end();
}

void setBrokerAddress(const char *address) {
  IPAddress parsed;
  if (address[0] != '\0' && !parsed.fromString(address)) {
    Serial.printf("# broker address '%s' is not an IPv4 address\n", address);
    return;
  }
  Preferences settings;
  settings.begin(SETTINGS_NAMESPACE, false);
  settings.putString(BROKER_KEY, address);
  settings.end();
  savedBroker = parsed;
  Serial.printf("# broker set to %s\n", address[0] != '\0' ? address : "wifi gateway");
  broker.disconnect();
  nextConnectMs = millis();
}

void updateRoomLink() {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (broker.connected()) {
    broker.loop();
    return;
  }
  if (static_cast<int32_t>(millis() - nextConnectMs) < 0) {
    return;
  }
  nextConnectMs = millis() + RECONNECT_PERIOD_MS;
  IPAddress host = savedBroker != IPAddress() ? savedBroker : WiFi.gatewayIP();
  broker.setServer(host, BROKER_PORT);
  if (broker.connect(clientId) && broker.subscribe(STATE_TOPIC)) {
    Serial.printf("# mqtt connected to %s:%u\n", host.toString().c_str(), BROKER_PORT);
  } else {
    Serial.printf("# mqtt %s:%u unreachable (state %d)\n", host.toString().c_str(), BROKER_PORT, broker.state());
  }
}

bool roomLinkConnected() {
  return broker.connected();
}

bool publishGesture(uint8_t gesture, const char *source) {
  const char *action = actionName(gesture);
  if (action == nullptr || !broker.connected()) {
    return false;
  }
  char id[ID_LENGTH];
  snprintf(id, sizeof(id), "%s-%08lx-%lu", clientId, static_cast<unsigned long>(bootNonce),
           static_cast<unsigned long>(++publishedCount));
  JsonDocument event;
  event["action"] = action;
  event["id"] = id;
  event["source"] = source;
  char body[128];
  size_t length = serializeJson(event, body, sizeof(body));
  return broker.publish(EVENT_TOPIC, reinterpret_cast<const uint8_t *>(body), length);
}