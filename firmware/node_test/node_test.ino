// Room node wiring test (living or bedroom) - Arduino IDE, board: ESP32 Dev Module, Serial Monitor 115200
// Libraries: DHT sensor library (Adafruit) + Adafruit Unified Sensor, ESP32Servo, PubSubClient (only if USE_MQTT 1)
//
// Pins = the FINAL pin map in docs/seed.json (the real firmware will read them from /config).
// Wire ONE part, upload, check its line in the Serial Monitor, then wire the next part (firmware/WIRING.md).
// Serial commands: 1 / 2 = toggle light 1 / 2, f = fan level, w = washer (bedroom), s = I2C scan, h = help.

// ---------- PICK THE NODE ----------
#define NODE_BEDROOM          // NODE_LIVING (living + kitchen) or NODE_BEDROOM (bedroom + bathroom)
#define KITCHEN_FC51  1       // living only: 0 if you have no FC-51 for the kitchen (D34 then stays empty)
#define USE_MQTT     0       // 1 = also publish readings to the Pi (fill the 5 values below)

const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* MQTT_HOST = "192.168.0.132";
const char* MQTT_PASS = "PASSWORD_FROM_/etc/smart-home/mqtt-users.txt";

#include <Wire.h>
#include <DHT.h>
#include <ESP32Servo.h>
#if USE_MQTT
#include <WiFi.h>
#include <PubSubClient.h>
#endif

// ---------- PINS (same on both room nodes; GPIO number = the number after D or P on the board) ----------
#define PIN_DHT       4
#define PIN_LD_RX     16   // ESP RX2 <- LD2410C TX
#define PIN_LD_TX     17   // ESP TX2 -> LD2410C RX
#define PIN_MOTION1   18   // FC-51 = extra motion sensor of the living room / bedroom (next to the radar)
#define PIN_FC51      34   // FC-51 = motion sensor of the kitchen / bathroom. Input only: power every FC-51 from 3V3
#define PIN_SDA       21
#define PIN_SCL       22
#define PIN_LDR       35   // bedroom only: MH LDR module AO. VCC on 3V3 only!
#define PIN_FAN       25   // fan servo signal
#define PIN_LIGHT1    26   // room light LED (through 220-330 ohm)
#define PIN_LIGHT2    27   // kitchen / bathroom light LED (through 220-330 ohm)
#define PIN_BTN_FAN   32
#define PIN_BTN_L1    33
#define PIN_BTN_L2    14
#define PIN_WASHER    13   // bedroom node only

#if defined(NODE_LIVING)
  const char* NODE = "living";  const char* ROOM1 = "living";  const char* ROOM2 = "kitchen";
  const uint8_t LUX_ADDR = 0x23;            // BH1750 (living room)
  // 0x45 = MAIN METER right after the 5V power supply: the whole house (the module with the A0 pad soldered to VCC)
  const uint8_t INA_ADDR[] = {0x40, 0x45};  const char* INA_NAME[] = {"living_fan", "MAIN (whole house)"};
  const float INA_SHUNT[] = {0.1, 0.1};     // ohms, printed on the board: R100 = 0.1, R020 = 0.02, R010 = 0.01
  const bool HAS_WASHER = false;
  const bool HAS_DOOR_FC51 = KITCHEN_FC51;
#elif defined(NODE_BEDROOM)
  const char* NODE = "bedroom"; const char* ROOM1 = "bedroom"; const char* ROOM2 = "bathroom";
  const uint8_t LUX_ADDR = 0;               // MH LDR module on D35 (analog), not on I2C
  // 0x44 = the module with the A1 pad soldered to VCC
  const uint8_t INA_ADDR[] = {0x40, 0x44};  const char* INA_NAME[] = {"bedroom_fan", "washer"};
  const float INA_SHUNT[] = {0.1, 0.1};
  const bool HAS_WASHER = true;
  const bool HAS_DOOR_FC51 = true;          // bathroom motion sensor
#else
  #error "define NODE_LIVING or NODE_BEDROOM"
#endif
const int INA_N = sizeof(INA_ADDR) / sizeof(INA_ADDR[0]);
const int FAN_STEPS[] = {0, 40, 70, 100};  // off + the Low / Medium / High levels in seed.json

DHT dht(PIN_DHT, DHT11);
Servo fan, washer;
HardwareSerial LD(2);
#if USE_MQTT
WiFiClient wifi;
PubSubClient mqtt(wifi);
#endif

bool light1 = false, light2 = false, washerOn = false;
int fanStep = 0;
int ldState = 0;               // radar: 0 none, 1 moving, 2 still, 3 both
uint32_t ldLastFrame = 0;
// FC-51 (IR obstacle sensor) used as a motion sensor: anything in front = motion, held FC51_HOLD_MS
const uint32_t FC51_HOLD_MS = 30000;   // motion stays "on" this long after the last detection
struct Motion { int pin; const char* room; bool on; uint32_t tSeen; bool seen; };
Motion motion1 = {PIN_MOTION1, ROOM1, false, 0, false};
Motion motion2 = {PIN_FC51, ROOM2, false, 0, false};
uint32_t tSensors = 0;

// ---------- outputs ----------
// FS90R (continuous): 90 = stop, 180 = full speed. SG90 (positional) simply moves to that angle.
int servoAngle(int level) { return 90 + level * 90 / 100; }
void setFan(int step) {
  fanStep = step % 4;
  fan.write(servoAngle(FAN_STEPS[fanStep]));
  Serial.printf("Fan level %d%%\n", FAN_STEPS[fanStep]);
}
void setWasher(bool on) {
  if (!HAS_WASHER) return;
  washerOn = on;
  washer.write(on ? 180 : 90);
  Serial.printf("Washer %s\n", on ? "ON" : "OFF");
}
void setLight(int n, bool on) {
  if (n == 1) { light1 = on; digitalWrite(PIN_LIGHT1, on); }
  else        { light2 = on; digitalWrite(PIN_LIGHT2, on); }
  Serial.printf("Light %d (%s) %s\n", n, n == 1 ? ROOM1 : ROOM2, on ? "ON" : "OFF");
}

// ---------- I2C ----------
bool i2cHas(uint8_t a) { Wire.beginTransmission(a); return Wire.endTransmission() == 0; }
void i2cScan() {
  Serial.print("I2C found:");
  int n = 0;
  for (uint8_t a = 1; a < 127; a++) if (i2cHas(a)) { Serial.printf(" 0x%02X", a); n++; }
  Serial.printf("  (%d)  expected:", n);
  if (LUX_ADDR) Serial.printf(" 0x%02X light,", LUX_ADDR);
  for (int i = 0; i < INA_N; i++) Serial.printf("%s 0x%02X %s", i ? "," : "", INA_ADDR[i], INA_NAME[i]);
  Serial.println();
}
uint16_t reg16(uint8_t a, uint8_t reg, bool littleEndian = false) {
  Wire.beginTransmission(a); Wire.write(reg); Wire.endTransmission(false);
  if (Wire.requestFrom(a, (uint8_t)2) < 2) return 0;
  uint8_t b0 = Wire.read(), b1 = Wire.read();
  return littleEndian ? (b1 << 8) | b0 : (b0 << 8) | b1;
}
void luxBegin() {
  if (!LUX_ADDR) return;
  Wire.beginTransmission(LUX_ADDR);
  if (LUX_ADDR == 0x23) { Wire.write(0x10); }                // BH1750: continuous high-res
  else { Wire.write(0x80); Wire.write(0x03); }               // TSL2561: power on (402 ms, gain 1x)
  Wire.endTransmission();
}
float readLdr() {                                            // an estimate, as in room_node.ino
  float mv = analogReadMilliVolts(PIN_LDR);
  if (mv <= 5) return 70000;
  if (mv >= 3285) return 0;
  return min(70000.0, 10 * pow(15000 / (10000 * mv / (3300 - mv)), 1 / 0.7));
}
float readLux() {
  if (!LUX_ADDR) return readLdr();
  if (!i2cHas(LUX_ADDR)) return NAN;
  if (LUX_ADDR == 0x23) {
    if (Wire.requestFrom(LUX_ADDR, (uint8_t)2) < 2) return NAN;
    uint16_t raw = Wire.read() << 8; raw |= Wire.read();
    return raw / 1.2;
  }
  float ch0 = reg16(LUX_ADDR, 0xAC, true), ch1 = reg16(LUX_ADDR, 0xAE, true);
  if (ch0 >= 65535) return 40000;                            // saturated: very bright
  ch0 *= 16; ch1 *= 16;                                      // gain 1x -> datasheet scale (16x)
  if (ch0 == 0) return 0;
  float r = ch1 / ch0, lux;
  if (r <= 0.50)      lux = 0.0304 * ch0 - 0.062 * ch0 * pow(r, 1.4);
  else if (r <= 0.61) lux = 0.0224 * ch0 - 0.031 * ch1;
  else if (r <= 0.80) lux = 0.0128 * ch0 - 0.0153 * ch1;
  else if (r <= 1.30) lux = 0.00146 * ch0 - 0.00112 * ch1;
  else                lux = 0;
  return lux < 0 ? 0 : lux;
}
float inaWatts(uint8_t a, float shuntOhms, bool print, const char* name) {
  if (!i2cHas(a)) { if (print) Serial.printf("  INA226 0x%02X %s: NOT FOUND\n", a, name); return NAN; }
  float busV = reg16(a, 0x02) * 0.00125;
  float shuntV = (int16_t)reg16(a, 0x01) * 0.0000025;
  float amps = shuntV / shuntOhms;
  if (print) Serial.printf("  INA226 0x%02X %s: %.2f V  %.3f A  %.2f W\n", a, name, busV, amps, busV * amps);
  return busV * amps;
}

// ---------- LD2410C (basic report frames) ----------
void ldPoll() {
  static uint8_t buf[64]; static int n = 0;
  while (LD.available()) {
    uint8_t b = LD.read();
    if (n < 64) buf[n++] = b;
    if (n >= 4 && !(buf[0] == 0xF4 && buf[1] == 0xF3 && buf[2] == 0xF2 && buf[3] == 0xF1)) { memmove(buf, buf + 1, --n); continue; }
    if (n >= 6) {
      int len = buf[4] | (buf[5] << 8);
      if (len > 40) { n = 0; continue; }
      if (n >= 10 + len) {
        if (len >= 3 && buf[7] == 0xAA) { ldState = buf[8]; ldLastFrame = millis(); }
        n = 0;
      }
    }
  }
}

// ---------- FC-51 motion sensors ----------
bool blocked(const Motion& m) { return digitalRead(m.pin) == LOW; }   // LOW = something in front
void motionPoll(Motion& m) {
  if (blocked(m)) { m.tSeen = millis(); m.seen = true; }
  bool on = m.seen && millis() - m.tSeen < FC51_HOLD_MS;
  if (on != m.on) { m.on = on; Serial.printf("FC-51 -> %s %s\n", m.room, on ? "MOTION" : "no motion"); }
}

// ---------- wall switches: toggle type, between the pin and GND (INPUT_PULLUP) ----------
// Every flip, in either direction, toggles the device: the app and the AI also change devices,
// so the switch position says nothing about the device state.
void buttonsPoll() {
  const int pins[3] = {PIN_BTN_L1, PIN_BTN_L2, PIN_BTN_FAN};
  static bool ready = false, raw[3], stable[3]; static uint32_t tChange[3] = {0, 0, 0};
  if (!ready) { for (int i = 0; i < 3; i++) raw[i] = stable[i] = digitalRead(pins[i]); ready = true; }
  for (int i = 0; i < 3; i++) {
    bool v = digitalRead(pins[i]);
    if (v != raw[i]) { raw[i] = v; tChange[i] = millis(); continue; }
    if (v == stable[i] || millis() - tChange[i] < 50) continue;   // 50 ms debounce
    stable[i] = v;
    Serial.printf("Switch GPIO%d flipped (%s)\n", pins[i], v ? "open" : "closed");
    if (i == 0) setLight(1, !light1);
    if (i == 1) setLight(2, !light2);
    if (i == 2) setFan(fanStep + 1);
  }
}

// ---------- MQTT (optional) ----------
#if USE_MQTT
void pub(const String& topic, const String& v) { if (mqtt.connected()) mqtt.publish(topic.c_str(), v.c_str(), true); }
void netPoll() {
  static uint32_t tTry = 0;
  if (mqtt.connected()) { mqtt.loop(); return; }
  if (millis() - tTry < 5000) return;
  tTry = millis();
  if (WiFi.status() != WL_CONNECTED) { WiFi.begin(WIFI_SSID, WIFI_PASS); Serial.println("WiFi connecting..."); return; }
  mqtt.setServer(MQTT_HOST, 1883);
  String status = String("home/") + NODE + "/status";
  if (mqtt.connect((String("esp-") + NODE).c_str(), NODE, MQTT_PASS, status.c_str(), 1, true, "offline")) {
    mqtt.publish(status.c_str(), "online", true);
    Serial.printf("MQTT connected as %s (%s)\n", NODE, WiFi.localIP().toString().c_str());
  } else Serial.printf("MQTT failed rc=%d (4 = bad user/pass, 5 = not authorised, -2 = wrong Pi address)\n", mqtt.state());
}
#endif

void help() {
  Serial.printf("\n=== %s node wiring test ===\n", NODE);
  Serial.println("1 / 2 = light 1 / 2, f = fan level, w = washer, s = I2C scan, h = help. Each switch flip does the same.");
}

void setup() {
  Serial.begin(115200); delay(300);
  pinMode(PIN_LIGHT1, OUTPUT); pinMode(PIN_LIGHT2, OUTPUT);
  pinMode(PIN_BTN_L1, INPUT_PULLUP); pinMode(PIN_BTN_L2, INPUT_PULLUP); pinMode(PIN_BTN_FAN, INPUT_PULLUP);
  pinMode(PIN_MOTION1, INPUT); pinMode(PIN_FC51, INPUT);
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(50000);                       // long I2C cables in the mockup: slower = safer
  luxBegin();
  dht.begin();
  LD.begin(256000, SERIAL_8N1, PIN_LD_RX, PIN_LD_TX);
  fan.attach(PIN_FAN); setFan(0);
  if (HAS_WASHER) { washer.attach(PIN_WASHER); setWasher(false); }
  help();
  for (int i = 0; i < 2; i++) { setLight(1, true); setLight(2, true); delay(300); setLight(1, false); setLight(2, false); delay(300); }
  i2cScan();
#if USE_MQTT
  WiFi.mode(WIFI_STA);
#endif
}

void loop() {
  ldPoll(); motionPoll(motion1); if (HAS_DOOR_FC51) motionPoll(motion2); buttonsPoll();
#if USE_MQTT
  netPoll();
#endif
  if (Serial.available()) {
    char c = Serial.read();
    if (c == '1') setLight(1, !light1);
    if (c == '2') setLight(2, !light2);
    if (c == 'f') setFan(fanStep + 1);
    if (c == 'w') setWasher(!washerOn);
    if (c == 's') i2cScan();
    if (c == 'h') help();
  }
  if (millis() - tSensors < 3000) return;
  tSensors = millis();

  float t = dht.readTemperature(), h = dht.readHumidity(), lux = readLux();
  bool ldAlive = millis() - ldLastFrame < 2000;
  Serial.printf("[%s] DHT11 ", NODE);
  if (isnan(t)) Serial.print("NO DATA"); else Serial.printf("%.0f C %.0f %%", t, h);
  if (LUX_ADDR) Serial.printf(" | light 0x%02X ", LUX_ADDR);
  else Serial.printf(" | light LDR D35 %lu mV (cover it: goes up) ", (unsigned long)analogReadMilliVolts(PIN_LDR));
  if (isnan(lux)) Serial.print("NOT FOUND"); else Serial.printf("%.0f lux", lux);
  Serial.printf(" | radar %s", ldAlive ? (ldState == 0 ? "nobody" : ldState == 2 ? "still" : "moving") : "NO DATA");
  Serial.printf(" | %s FC-51 %s, %s", ROOM1, blocked(motion1) ? "BLOCKED" : "clear", motion1.on ? "MOTION" : "no motion");
  if (HAS_DOOR_FC51) Serial.printf(" | %s FC-51 %s, %s", ROOM2, blocked(motion2) ? "BLOCKED" : "clear", motion2.on ? "MOTION" : "no motion");
  Serial.println();
  [[maybe_unused]] float mainW = NAN;
  for (int i = 0; i < INA_N; i++) {
    float w = inaWatts(INA_ADDR[i], INA_SHUNT[i], true, INA_NAME[i]);
    if (INA_ADDR[i] == 0x45) mainW = w;
  }

#if USE_MQTT
  String r1 = String("home/") + ROOM1 + "/";
  if (!isnan(t)) { pub(r1 + "temp", String(t, 0)); pub(r1 + "hum", String(h, 0)); }
  if (!isnan(lux)) pub(r1 + "lux", String(lux, 0));
  if (ldAlive) pub(r1 + "mmwave", ldState ? "1" : "0");                       // radar: someone there, even still
  pub(r1 + "pir", ((ldAlive && (ldState & 1)) || motion1.on) ? "1" : "0");       // radar "moving" OR the FC-51
  if (HAS_DOOR_FC51) pub(String("home/") + ROOM2 + "/pir", motion2.on ? "1" : "0");
  // the main meter (docs/contract.md): not retained, the Pi falls back to its estimate when it goes quiet
  if (!isnan(mainW) && mqtt.connected())
    mqtt.publish("home/hub/power", (String("{\"w\":") + String(max(0.0f, mainW), 2) + "}").c_str(), false);
#endif
}
