#include "web_panel.h"

#include <ArduinoJson.h>
#include <ESPmDNS.h>
#include <WebServer.h>
#include <WiFi.h>
#include <stdarg.h>
#include <time.h>

#include "gesture_link.h"
#include "room_link.h"

// file-local state, kept apart from main.cpp's names
namespace {

constexpr uint16_t WEB_PORT = 80;
constexpr char HOST_NAME[] = "gesture-hub";
constexpr size_t EVENT_COUNT = 40;
constexpr size_t EVENT_TEXT_LENGTH = 72;
// the wand sends a heartbeat every second, so three missing ones mean it is gone
constexpr uint32_t WAND_TIMEOUT_MS = 3000;
constexpr long TIME_ZONE_OFFSET_S = 7 * 3600;
constexpr time_t CLOCK_VALID_AFTER = 1700000000;
// same band as the CoreIOT rule chain: the fan comes on at 30 °C and goes off at 28 °C
constexpr float HIGH_TEMPERATURE_C = 30.0f;
constexpr float NORMAL_TEMPERATURE_C = 28.0f;

struct Event {
  uint32_t id;
  time_t epoch;
  uint32_t uptimeMs;
  char text[EVENT_TEXT_LENGTH];
};

WebServer server(WEB_PORT);
WebCommandHandler commandHandler = nullptr;
Event events[EVENT_COUNT];
uint32_t eventCount = 0;

bool roomKnown = false;
bool roomLightOn = false;
int roomFanLevel = 0;
float roomTemperature = NAN;
bool highTemperature = false;
bool wandOnline = false;
uint32_t lastWandMs = 0;
int wandRssi = 0;
uint32_t wandMissed = 0;
bool brokerOnline = false;
char lastGesture[16] = "";

const char PAGE[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gesture Hub</title>
<style>
body{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:0;background:#f4f5f7;color:#1d2433}
main{max-width:720px;margin:auto;padding:16px}
h1{font-size:22px;margin:4px 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.card{background:#fff;border-radius:10px;padding:12px;box-shadow:0 1px 2px #0002}
.label{font-size:12px;color:#5b6475}.value{font-size:22px;font-weight:600;margin-top:4px}
.on{color:#1a7f37}.off{color:#8a93a3}.bad{color:#c0392b}
.buttons{display:flex;gap:10px;margin:14px 0}
button{flex:1;font-size:16px;padding:12px;border:0;border-radius:10px;background:#2f5fd0;color:#fff;cursor:pointer}
button:disabled{background:#9aa6c2}
table{width:100%;border-collapse:collapse;background:#fff;border-radius:10px;overflow:hidden;font-size:14px}
td{padding:7px 10px;border-top:1px solid #eef0f3}td:first-child{color:#5b6475;width:80px;font-variant-numeric:tabular-nums}
.alert{background:#c0392b;color:#fff;border-radius:10px;padding:12px;margin-bottom:12px;font-weight:600}
#msg{min-height:18px;font-size:13px;color:#c0392b}
</style></head><body><main>
<h1>Gesture Room &middot; Hub</h1>
<div id="alert" class="alert" hidden></div>
<div class="grid">
<div class="card"><div class="label">Đèn</div><div class="value" id="light">-</div></div>
<div class="card"><div class="label">Quạt</div><div class="value" id="fan">-</div></div>
<div class="card"><div class="label">Nhiệt độ</div><div class="value" id="temp">-</div></div>
<div class="card"><div class="label">Wand</div><div class="value" id="wand">-</div></div>
<div class="card"><div class="label">MQTT tới gateway</div><div class="value" id="mqtt">-</div></div>
</div>
<div class="buttons"><button id="b1" onclick="send('light')">Bật / tắt đèn</button>
<button id="b2" onclick="send('fan')">Quạt mức kế tiếp</button></div>
<div id="msg"></div>
<h1>Lịch sử sự kiện</h1>
<table><tbody id="log"></tbody></table>
</main><script>
const $=id=>document.getElementById(id);
function show(id,text,cls){$(id).textContent=text;$(id).className='value '+cls}
async function refresh(){
 try{
  const s=await (await fetch('/api/state')).json();
  if(s.roomKnown){show('light',s.lightOn?'Bật':'Tắt',s.lightOn?'on':'off');show('fan',s.fanLevel?'Mức '+s.fanLevel:'Tắt',s.fanLevel?'on':'off')}
  if(s.temperature!==null){show('temp',s.temperature.toFixed(1)+' °C',s.highTemperature?'bad':'on')}else{show('temp','-','off')}
  $('alert').hidden=!s.highTemperature;
  $('alert').textContent='Cảnh báo: nhiệt độ cao ('+(s.temperature??0).toFixed(1)+' °C, ngưỡng '+s.highLimit+' °C)';
  show('wand',s.wandOnline?'Đã nối · '+s.rssi+' dBm':'Mất kết nối',s.wandOnline?'on':'bad');
  show('mqtt',s.mqtt?'Đã nối':'Mất kết nối',s.mqtt?'on':'bad');
  $('b1').disabled=$('b2').disabled=!s.mqtt;
  $('log').innerHTML=s.events.map(e=>'<tr><td>'+e.time+'</td><td>'+e.text.replace(/</g,'&lt;')+'</td></tr>').join('');
 }catch(e){$('msg').textContent='Không đọc được hub'}
}
async function send(action){
 $('msg').textContent='';
 const r=await fetch('/api/control?action='+action,{method:'POST'});
 if(!r.ok)$('msg').textContent='Không gửi được lệnh: '+await r.text();
 refresh();
}
refresh();setInterval(refresh,1000);
</script></body></html>)HTML";

}  // namespace

void recordEvent(const char *format, ...) {
  Event &event = events[eventCount % EVENT_COUNT];
  event.id = ++eventCount;
  event.uptimeMs = millis();
  time_t now = time(nullptr);
  event.epoch = now > CLOCK_VALID_AFTER ? now : 0;
  va_list args;
  va_start(args, format);
  vsnprintf(event.text, sizeof(event.text), format, args);
  va_end(args);
  Serial.printf("# event %s\n", event.text);
}

void formatEventTime(const Event &event, char *out, size_t length) {
  if (event.epoch != 0) {
    struct tm local;
    localtime_r(&event.epoch, &local);
    strftime(out, length, "%H:%M:%S", &local);
  } else {
    snprintf(out, length, "+%lus", static_cast<unsigned long>(event.uptimeMs / 1000));
  }
}

void sendState() {
  JsonDocument state;
  state["roomKnown"] = roomKnown;
  state["lightOn"] = roomLightOn;
  state["fanLevel"] = roomFanLevel;
  if (isnan(roomTemperature)) {
    state["temperature"] = nullptr;
  } else {
    state["temperature"] = roomTemperature;
  }
  state["highTemperature"] = highTemperature;
  state["highLimit"] = HIGH_TEMPERATURE_C;
  state["wandOnline"] = wandOnline;
  state["rssi"] = wandRssi;
  state["missed"] = wandMissed;
  state["mqtt"] = brokerOnline;
  state["lastGesture"] = lastGesture;
  JsonArray list = state["events"].to<JsonArray>();
  // newest first
  uint32_t kept = eventCount < EVENT_COUNT ? eventCount : EVENT_COUNT;
  for (uint32_t i = 0; i < kept; i++) {
    const Event &event = events[(eventCount - 1 - i) % EVENT_COUNT];
    char when[16];
    formatEventTime(event, when, sizeof(when));
    JsonObject row = list.add<JsonObject>();
    row["time"] = when;
    row["text"] = event.text;
  }
  String body;
  serializeJson(state, body);
  server.send(200, "application/json", body);
}

void handleControl() {
  String action = server.arg("action");
  uint8_t gesture = action == "light" ? GESTURE_CIRCLE : action == "fan" ? GESTURE_FLICK : GESTURE_NONE;
  if (gesture == GESTURE_NONE) {
    server.send(400, "text/plain", "unknown action");
    return;
  }
  if (commandHandler == nullptr || !commandHandler(gesture)) {
    server.send(503, "text/plain", "MQTT offline");
    return;
  }
  recordEvent("Web: %s", gesture == GESTURE_CIRCLE ? "bật/tắt đèn" : "quạt mức kế tiếp");
  server.send(200, "text/plain", "ok");
}

void startWebPanel(WebCommandHandler onCommand) {
  commandHandler = onCommand;
  configTime(TIME_ZONE_OFFSET_S, 0, "pool.ntp.org", "time.google.com");
  server.on("/", HTTP_GET, [] { server.send_P(200, "text/html; charset=utf-8", PAGE); });
  server.on("/api/state", HTTP_GET, sendState);
  server.on("/api/control", HTTP_POST, handleControl);
  server.onNotFound([] { server.send(404, "text/plain", "not found"); });
  server.begin();
  if (MDNS.begin(HOST_NAME)) {
    MDNS.addService("http", "tcp", WEB_PORT);
  }
  Serial.printf("# web panel http://%s/ or http://%s.local/\n", WiFi.localIP().toString().c_str(), HOST_NAME);
  recordEvent("Hub khởi động, firmware %s", HUB_FIRMWARE_VERSION);
}

void updateWebPanel() {
  server.handleClient();
  if (wandOnline && millis() - lastWandMs > WAND_TIMEOUT_MS) {
    wandOnline = false;
    recordEvent("Mất kết nối wand");
  }
  bool connected = roomLinkConnected();
  if (connected != brokerOnline) {
    brokerOnline = connected;
    recordEvent(connected ? "MQTT đã nối tới gateway" : "MQTT mất kết nối");
  }
}

void notePanelWandPacket(int rssi, uint32_t missed) {
  lastWandMs = millis();
  wandRssi = rssi;
  wandMissed = missed;
  if (!wandOnline) {
    wandOnline = true;
    recordEvent("Wand đã nối (%d dBm)", rssi);
  }
}

void notePanelGesture(const char *name, bool published) {
  snprintf(lastGesture, sizeof(lastGesture), "%s", name);
  recordEvent("Wand: %s%s", name, published ? "" : " (MQTT mất, không gửi được)");
}

void notePanelTemperature(float temperature) {
  roomTemperature = temperature;
  // no reading from the gateway: show nothing rather than an old number
  if (isnan(temperature)) {
    highTemperature = false;
    return;
  }
  // two thresholds so a reading hovering around 30 °C does not flood the log
  if (!highTemperature && temperature >= HIGH_TEMPERATURE_C) {
    highTemperature = true;
    recordEvent("Cảnh báo: nhiệt độ cao %.1f °C", temperature);
  } else if (highTemperature && temperature <= NORMAL_TEMPERATURE_C) {
    highTemperature = false;
    recordEvent("Hết cảnh báo nhiệt độ (%.1f °C)", temperature);
  }
}

void notePanelRoomState(bool lightOn, int fanLevel, float temperature) {
  notePanelTemperature(temperature);
  if (roomKnown && lightOn != roomLightOn) {
    recordEvent("Đèn %s", lightOn ? "bật" : "tắt");
  }
  if (roomKnown && fanLevel != roomFanLevel) {
    if (fanLevel == 0) {
      recordEvent("Quạt tắt");
    } else {
      recordEvent("Quạt mức %d", fanLevel);
    }
  }
  roomKnown = true;
  roomLightOn = lightOn;
  roomFanLevel = fanLevel;
}