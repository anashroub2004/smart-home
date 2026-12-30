// Room node firmware (living or bedroom) - Arduino IDE, board: ESP32 Dev Module, Serial Monitor 115200.
// Libraries: ArduinoJson (7), PubSubClient, DHT sensor library (Adafruit) + Adafruit Unified Sensor, ESP32Servo.
//
// The node knows nothing about the house: rooms, devices and their pins come from the Pi on home/<node>/config
// (docs/contract.md, "MQTT"), and are kept in flash so the node works again after a power cut with no Pi.
// The behaviour of every message is the one in pi/fake_nodes.py: the Pi cannot tell this board from a fake node.
//
// Fixed on the board (firmware/WIRING.md, the node's reserved_pins in docs/seed.json):
//   DHT11 4, LD2410C RX2 16 / TX2 17, FC-51 of the radar room 18, FC-51 of the other room 34 (3V3!), I2C 21/22.
//   Light sensor found by its address (BH1750 0x23 or TSL2561 0x39), or an MH LDR module (photoresistor) on its
//   AO -> GPIO35 when the room's hardware says "LDR". MAIN_METER = the whole house.
// From /config: each device's hw {"out": relay|servo|pwm, "pin", "button", "ina"}.
//
// Sensor simulation (pi/sensor_sim.py, docs/contract.md): on home/<node>/sim the Pi chooses what a room's sensors
// say for a while (dark, someone inside, 30 C); the node sends that instead of the real reading until the time is up.
//
// Copy secrets.example.h to secrets.h and fill it in (NODE_NAME, Wi-Fi, Pi address, MQTT password).

#include "secrets.h"
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <Wire.h>
#include <DHT.h>
#include <ESP32Servo.h>

// ------------------------------------------------------------------ fixed pins and timings
#define PIN_DHT      4
#define PIN_LD_RX    16
#define PIN_LD_TX    17
#define PIN_MOTION1  18    // FC-51 next to the radar (living room / bedroom)
#define PIN_MOTION2  34    // FC-51 of the room without a radar (kitchen / bathroom doorway). Input only.
#define PIN_SDA      21
#define PIN_LDR      35    // MH LDR module AO (analog). ADC1 only: ADC2 pins do not read while Wi-Fi is on. VCC 3V3!
#define PIN_SCL      22
// Two INA226 sit in each other's place on our mockup (2026-12-28): the module soldered as 0x45 is on the 5V supply
// (main meter, read by the living node), the one soldered as 0x44 is on the washer. /config still says washer = 0x45, so
// inaOf() below reads the washer from 0x44. Modules back in their places: only MAIN_METER -> 0x44.
#define MAIN_METER   0x45
#define WASHER_SWAP  0x44  // where a device that /config puts on MAIN_METER's address really is
#define SHUNT_MAIN   0.1   // main meter: one R100 (reads up to 0.8 A = 4 W). Two R100 in parallel = 0.05, one R010 = 0.01
#define SHUNT_DEV    0.1   // R100 on the devices' INA226

const uint32_t SENSOR_EVERY_MS = 5000;    // read the sensors
const uint32_t HEARTBEAT_MS    = 60000;   // send a reading again after this long even if it did not change
const uint32_t FC51_HOLD_MS    = 30000;   // motion stays 1 this long after the last detection
const int      FC51_MIN_READS  = 5;       // "something there" only after 5 readings in a row (50 ms): not a noise pulse
const uint32_t RADAR_SILENT_MS = 15000;   // no radar data for this long = the room has no radar (an empty mmwave message)
const uint32_t RETRY_MS        = 5000;    // MQTT reconnect
const uint16_t KEEPALIVE_S     = 10;      // the broker sends our last will ~15 s after we vanish

const uint32_t SIM_TTL_MS      = 900000;  // a sensor simulation lasts 15 min unless the Pi says otherwise
const uint32_t SIM_MAX_MS      = 3600000; // and never more than an hour
const uint32_t SIM_STATE_MS    = 30000;   // while one runs, its state (time left) goes out this often

// MH LDR module: the photoresistor sits between AO and GND with a 10k resistor to VCC, so AO goes UP in the dark.
// lux is an estimate from a typical GL55xx LDR: R = LDR_R10 at 10 lux, R ~ lux^-LDR_GAMMA. Good enough for the
// rules (dark below 150 lux). If covering it makes the lux go UP, set LDR_DARK_HIGH to 0.
#define LDR_DARK_HIGH 1
const float LDR_VCC_MV = 3300, LDR_R_FIXED = 10000, LDR_R10 = 15000, LDR_GAMMA = 0.7;

const int MAX_DEV = 8, MAX_ROOMS = 4, MAX_STEPS = 6, MAX_SENT = 32;

// ------------------------------------------------------------------ what /config gives us
enum Out { OUT_NONE, OUT_RELAY, OUT_SERVO, OUT_PWM };

struct Dev {
  String id, room, mode;
  bool writable = false, monitor = false, button_ok = false;
  Out out = OUT_NONE;
  int pin = -1, button = -1, ina = -1;
  String energy;                    // ina | estimate | none
  float watts = 0, onAbove = 0.5;   // rated watts (estimate) / monitor-only "on" threshold
  int steps[MAX_STEPS]; int nSteps = 0;
  int v = 0, level = -1;            // level -1 = none
  bool hasMode = false;
  bool dirty = false; String src;   // state to publish (a press while offline is sent when we are back)
  float lastW = -1; uint32_t tW = 0;
  // wall switch
  bool raw = HIGH, stable = HIGH; uint32_t tRaw = 0;
};

enum Kind { K_TEMP, K_HUM, K_LUX, K_MMWAVE, K_PIR, N_KIND };
const char* KIND_NAME[N_KIND] = {"temp", "hum", "lux", "mmwave", "pir"};

struct Room {
  String id;
  bool temp = false, hum = false, lux = false, mmwave = false, pir = false;
  bool ldr = false;                 // the light comes from the MH LDR module on PIN_LDR, not from I2C
  int motionPin = -1;
  bool pirSent = false;             // the first 0 after a boot went out
  // sensor simulation: the chosen value of each kind (simHas), until simUntil; real = the last real reading
  bool simHas[N_KIND] = {false, false, false, false, false};
  float simV[N_KIND], real[N_KIND] = {NAN, NAN, NAN, NAN, NAN};
  uint32_t simUntil = 0;
  bool has(int k) const { return k == K_TEMP ? temp : k == K_HUM ? hum : k == K_LUX ? lux : k == K_MMWAVE ? mmwave : pir; }
  bool simOn() const { for (int k = 0; k < N_KIND; k++) if (simHas[k]) return true; return false; }
  void simClear() { for (int k = 0; k < N_KIND; k++) simHas[k] = false; }
  float out(int k, float r) { real[k] = r; return simHas[k] ? simV[k] : r; }   // what to send
};

Dev devs[MAX_DEV];  int nDev = 0;
Room rooms[MAX_ROOMS]; int nRoom = 0;
long cfgVersion = -1;
Servo servos[MAX_DEV];
SemaphoreHandle_t mtx;              // devices are used by the switch task and the network loop

Preferences prefs;
WiFiClient wifi;
PubSubClient mqtt(wifi);
DHT dht(PIN_DHT, DHT11);
HardwareSerial LD(2);

String T(const String& a) { return String("home/") + a; }
const String NODE = NODE_NAME;

// ------------------------------------------------------------------ publishing (on change + heartbeat)
struct Sent { String topic, payload; uint32_t t; };
Sent sent[MAX_SENT]; int nSent = 0;

bool pub(const String& topic, const String& payload, bool retain, bool force = false) {
  if (!mqtt.connected()) return false;
  int i = 0;
  while (i < nSent && sent[i].topic != topic) i++;
  uint32_t now = millis();
  if (!force && i < nSent && sent[i].payload == payload && now - sent[i].t < HEARTBEAT_MS) return false;
  if (!mqtt.publish(topic.c_str(), payload.c_str(), retain)) return false;
  if (i == nSent && nSent < MAX_SENT) nSent++;
  if (i < MAX_SENT) sent[i] = {topic, payload, now};
  Serial.printf("-> %s %s\n", topic.c_str(), payload.c_str());
  return true;
}

// ------------------------------------------------------------------ I2C
bool i2cHas(uint8_t a) { Wire.beginTransmission(a); return Wire.endTransmission() == 0; }
uint16_t reg16(uint8_t a, uint8_t reg, bool le = false) {
  Wire.beginTransmission(a); Wire.write(reg); Wire.endTransmission(false);
  if (Wire.requestFrom(a, (uint8_t)2) < 2) return 0;
  uint8_t b0 = Wire.read(), b1 = Wire.read();
  return le ? (b1 << 8) | b0 : (b0 << 8) | b1;
}
uint8_t inaOf(int ina) { return ina == MAIN_METER ? WASHER_SWAP : ina; }

// Power = the average since the last report, not one instant: an SG90 draws current only while it turns (a fraction of
// a second), so one 1 ms sample every 5 s nearly always missed it. inaSample() collects about 100 samples of 8 ms per
// report, inaWatts() turns them into watts and starts the next period.
// Leave the chip's own averaging off: with 64 averages our 0x44 module adds 16384 to every reading (25 V, "10 W").
const uint16_t INA_CONFIG = 0x41FF;               // no averaging, 8.2 ms conversions, shunt + bus continuous
const uint32_t INA_SAMPLE_MS = 47;                // not a multiple of the servo's 20 ms pulse, so it sees every part of it
struct InaSum { float vv = 0; uint16_t n = 0; } inaSum[16];                    // by address, 0x40..0x4F

void inaSetup(uint8_t a) {
  Wire.beginTransmission(a); Wire.write(0x00); Wire.write(INA_CONFIG >> 8); Wire.write(INA_CONFIG & 0xFF); Wire.endTransmission();
}
void inaSample(uint8_t a) {
  if (a < 0x40 || a > 0x4F || !i2cHas(a)) return;
  float busV = reg16(a, 0x02) * 0.00125;
  float shuntV = (int16_t)reg16(a, 0x01) * 0.0000025;
  inaSum[a - 0x40].vv += busV * shuntV;
  inaSum[a - 0x40].n++;
}
float inaWatts(uint8_t a, float shunt) {          // NAN = this part does not answer
  if (a < 0x40 || a > 0x4F) return NAN;
  InaSum& s = inaSum[a - 0x40];
  if (!s.n) inaSample(a);
  if (!s.n) return NAN;
  float w = max(0.0f, s.vv / s.n / shunt);
  s = InaSum();
  if (i2cHas(a) && reg16(a, 0x00) != INA_CONFIG) inaSetup(a);                  // it lost its power for a moment
  return w;
}

int ldrMilliVolts() {                     // average of 16 reads: the ADC is noisy
  uint32_t sum = 0;
  for (int i = 0; i < 16; i++) sum += analogReadMilliVolts(PIN_LDR);
  return sum / 16;
}
float readLdr() {
  float mv = ldrMilliVolts();
  if (!LDR_DARK_HIGH) mv = LDR_VCC_MV - mv;
  if (mv >= LDR_VCC_MV - 15) return 0;               // AO at VCC: pitch dark (or AO not connected to GND side)
  if (mv <= 5) return 70000;                         // AO at 0 V: very bright, or AO shorted to GND
  float r = LDR_R_FIXED * mv / (LDR_VCC_MV - mv);    // the photoresistor now, in ohms
  float lux = 10 * pow(LDR_R10 / r, 1 / LDR_GAMMA);
  return lux > 70000 ? 70000 : lux;
}

uint8_t luxAddr = 0; uint32_t luxAt = 0;    // since when it measures
void luxStart() {                           // also after every reading: a sensor that lost its power for a moment
                                            // sleeps, and would say 0 lux (dark) until the next boot
  luxAt = millis();
  Wire.beginTransmission(luxAddr);
  if (luxAddr == 0x23) Wire.write(0x10);                     // BH1750: continuous high-res
  else { Wire.write(0x80); Wire.write(0x03); }               // TSL2561: power on (402 ms, gain 1x)
  Wire.endTransmission();
}
void luxBegin() {
  luxAddr = i2cHas(0x23) ? 0x23 : i2cHas(0x39) ? 0x39 : 0;
  if (luxAddr) luxStart();
}
float luxNow();
float readLux() {
  static bool zero = false;
  if (!luxAddr || !i2cHas(luxAddr)) { luxBegin(); return NAN; }
  if (millis() - luxAt < 500) return NAN;                    // still measuring
  float lux = luxNow();
  luxStart();
  bool first = lux == 0 && !zero;                            // a first 0 may be a sleeping sensor: the next one is real
  zero = lux == 0;
  return first ? NAN : lux;
}
float luxNow() {
  if (luxAddr == 0x23) {
    if (Wire.requestFrom(luxAddr, (uint8_t)2) < 2) return NAN;
    uint16_t raw = Wire.read() << 8; raw |= Wire.read();
    return raw / 1.2;
  }
  float ch0 = reg16(luxAddr, 0xAC, true), ch1 = reg16(luxAddr, 0xAE, true);
  if (ch0 >= 65535) return 40000;
  ch0 *= 16; ch1 *= 16;
  if (ch0 == 0) return 0;
  float r = ch1 / ch0, lux;
  if (r <= 0.50)      lux = 0.0304 * ch0 - 0.062 * ch0 * pow(r, 1.4);
  else if (r <= 0.61) lux = 0.0224 * ch0 - 0.031 * ch1;
  else if (r <= 0.80) lux = 0.0128 * ch0 - 0.0153 * ch1;
  else if (r <= 1.30) lux = 0.00146 * ch0 - 0.00112 * ch1;
  else                lux = 0;
  return lux < 0 ? 0 : lux;
}

// ------------------------------------------------------------------ outputs
// FS90R (continuous servo): 90 = stop, 180 = full speed, so the level is the speed.
int servoAngle(int level) { return 90 + level * 90 / 100; }

void drive(Dev& d) {
  if (!d.writable || d.pin < 0) return;
  int lvl = d.nSteps ? (d.level < 0 ? 100 : d.level) : 100;
  switch (d.out) {
    case OUT_RELAY: digitalWrite(d.pin, d.v ? HIGH : LOW); break;
    case OUT_PWM:   analogWrite(d.pin, d.v ? lvl * 255 / 100 : 0); break;
    case OUT_SERVO: servos[&d - devs].write(d.v ? servoAngle(lvl) : 90); break;
    default: break;
  }
}

void release(Dev& d) {          // the device left /config: stop its output
  if (d.pin < 0 || !d.writable) return;
  if (d.out == OUT_SERVO) { servos[&d - devs].write(90); servos[&d - devs].detach(); }
  else if (d.out == OUT_PWM) analogWrite(d.pin, 0);
  else if (d.out == OUT_RELAY) digitalWrite(d.pin, LOW);
}

void attachOut(Dev& d) {
  if (!d.writable || d.pin < 0) return;
  if (d.out == OUT_SERVO) servos[&d - devs].attach(d.pin);
  else pinMode(d.pin, OUTPUT);
  drive(d);
}

// change a device (from a /set or a wall switch); the caller holds mtx
void apply(Dev& d, JsonVariantConst body, const String& src) {
  if (!body["v"].isNull()) d.v = body["v"].as<bool>() ? 1 : 0;
  if (!body["level"].isNull() && d.nSteps) d.level = body["level"].as<int>();
  else if (d.v && d.nSteps && d.level < 0) d.level = d.steps[d.nSteps / 2];   // on without a level: the middle one
  if (!body["mode"].isNull()) { d.mode = body["mode"].as<String>(); d.hasMode = true; }
  drive(d);
  d.dirty = true; d.src = src;
}

// a flip of the wall switch, in either direction = one press (works with no Wi-Fi and no Pi)
void press(Dev& d) {
  if (d.nSteps) {                           // fan: off -> Low -> Medium -> High -> off
    int i = 0;
    while (i < d.nSteps && d.steps[i] != d.level) i++;
    if (!d.v) { d.v = 1; d.level = d.steps[0]; }
    else if (i + 1 < d.nSteps) d.level = d.steps[i + 1];
    else d.v = 0;
  } else d.v = !d.v;
  drive(d);
  d.dirty = true; d.src = "button";
  Serial.printf("switch: %s -> v %d level %d\n", d.id.c_str(), d.v, d.level);
}

// ------------------------------------------------------------------ /config
int pinOrNone(JsonVariantConst v) { return v.isNull() ? -1 : v.as<int>(); }

bool loadConfig(const char* json, size_t len) {
  JsonDocument doc;
  if (deserializeJson(doc, json, len)) { Serial.println("config: not JSON - ignored"); return false; }
  JsonVariantConst cfg = doc["config"].isNull() ? doc.as<JsonVariantConst>() : doc["config"].as<JsonVariantConst>();
  JsonObjectConst rs = cfg["rooms"];
  if (rs.isNull()) { Serial.println("config: no rooms - ignored"); return false; }

  Dev nd[MAX_DEV]; int nn = 0;
  Room nr[MAX_ROOMS]; int nnr = 0;
  bool motion1Used = false;
  for (JsonPairConst r : rs) {
    JsonObjectConst rc = r.value();
    if (rc["node"].isNull() || NODE != rc["node"].as<const char*>()) continue;
    if (nnr < MAX_ROOMS) {
      Room& R = nr[nnr++];
      R.id = r.key().c_str();
      for (JsonVariantConst s : rc["sensors"].as<JsonArrayConst>()) {
        String k = s.as<String>();
        R.temp |= k == "temp"; R.hum |= k == "hum"; R.lux |= k == "lux";
      }
      bool occ = false;
      for (JsonVariantConst s : rc["sensors"].as<JsonArrayConst>()) occ |= s.as<String>() == "occ";
      String hw;
      for (JsonVariantConst h : rc["hardware"].as<JsonArrayConst>()) hw += h.as<String>() + " ";
      hw.toLowerCase();
      R.ldr = R.lux && (hw.indexOf("ldr") >= 0 || hw.indexOf("photoresistor") >= 0);
      // same rule as pi/fake_nodes.presence_sensors(): LD2410C = mmwave + pir, an FC-51 = pir
      R.mmwave = occ && hw.indexOf("mmwave") >= 0;
      R.pir = occ && (hw.indexOf("pir") >= 0 || hw.indexOf("fc-51") >= 0 || hw.indexOf("ld2410") >= 0);
      if (R.pir && !R.mmwave && hw.indexOf("fc-51") >= 0) R.motionPin = PIN_MOTION2;
      else if (R.mmwave && !motion1Used) { R.motionPin = PIN_MOTION1; motion1Used = true; }
    }
    for (JsonPairConst dv : rc["devices"].as<JsonObjectConst>()) {
      if (nn >= MAX_DEV) break;
      JsonObjectConst c = dv.value();
      JsonObjectConst caps = c["caps"], hw = c["hw"];
      Dev& d = nd[nn++];
      d.id = dv.key().c_str(); d.room = r.key().c_str();
      String power = caps["power"] | "";
      d.writable = power == "write"; d.monitor = power == "read";
      d.energy = caps["energy"] | "none";
      d.watts = c["watts"] | 0.0f;
      d.onAbove = hw["on_above_w"] | 0.5f;
      d.button_ok = c["control"]["button"] | false;
      String out = hw["out"] | "";
      d.out = out == "servo" ? OUT_SERVO : out == "pwm" ? OUT_PWM : (out == "relay" || out == "led") ? OUT_RELAY : OUT_NONE;
      d.pin = pinOrNone(hw["pin"]); d.button = d.button_ok ? pinOrNone(hw["button"]) : -1;
      const char* ina = hw["ina"] | "";
      d.ina = *ina ? (int)strtol(ina, nullptr, 16) : -1;
      for (JsonVariantConst s : caps["level"]["steps"].as<JsonArrayConst>())
        if (d.nSteps < MAX_STEPS) d.steps[d.nSteps++] = s.as<int>();
    }
  }

  xSemaphoreTake(mtx, portMAX_DELAY);
  for (int i = 0; i < nn; i++)                 // a device we already drive keeps what it is doing
    for (int j = 0; j < nDev; j++)
      if (devs[j].id == nd[i].id) {
        nd[i].v = devs[j].v; nd[i].level = devs[j].level; nd[i].mode = devs[j].mode; nd[i].hasMode = devs[j].hasMode;
        nd[i].dirty = devs[j].dirty; nd[i].src = devs[j].src;
      }
  for (int j = 0; j < nDev; j++) release(devs[j]);
  for (int i = 0; i < nn; i++) {
    devs[i] = nd[i];
    if (devs[i].button >= 0) { pinMode(devs[i].button, INPUT_PULLUP); devs[i].raw = devs[i].stable = digitalRead(devs[i].button); }
    attachOut(devs[i]);
    devs[i].dirty = true;
  }
  nDev = nn;
  for (int i = 0; i < nnr; i++) {
    for (int j = 0; j < nRoom; j++)                 // a room we already have keeps its simulation and its first 0
      if (rooms[j].id == nr[i].id) {
        for (int k = 0; k < N_KIND; k++) { nr[i].simHas[k] = rooms[j].simHas[k] && nr[i].has(k); nr[i].simV[k] = rooms[j].simV[k]; }
        nr[i].simUntil = rooms[j].simUntil;
        nr[i].pirSent = rooms[j].pirSent;
      }
  }
  for (int i = 0; i < nnr; i++) rooms[i] = nr[i];
  nRoom = nnr;
  cfgVersion = cfg["version"] | -1L;
  xSemaphoreGive(mtx);

  Serial.printf("config v%ld: %d rooms, %d devices\n", cfgVersion, nRoom, nDev);
  return true;
}

// FC-51: LOW = something in front. 1 while it sees you and 30 s after; a new 1 only after a real 0
// (the Pi counts each 0 -> 1 on the bathroom as one pass). Read by the switch task every 10 ms, so a slow network
// never hides a pass, and one noise pulse on a long cable cannot hold the room "occupied" for 30 s.
struct Motion { int pin; volatile bool on; uint32_t tSeen; int run; volatile uint32_t reads, hits, pulses; };
Motion motion[2] = {{PIN_MOTION1, false, 0, 0, 0, 0, 0}, {PIN_MOTION2, false, 0, 0, 0, 0, 0}};
void motionPoll() {
  for (Motion& m : motion) {
    m.reads = m.reads + 1;
    if (digitalRead(m.pin) == LOW) {
      m.hits = m.hits + 1;
      if (m.run < FC51_MIN_READS) m.run++;
      if (m.run == FC51_MIN_READS) { m.tSeen = millis(); m.on = true; }
    } else {
      if (m.run && m.run < FC51_MIN_READS) m.pulses = m.pulses + 1;
      m.run = 0;
      if (m.on && millis() - m.tSeen >= FC51_HOLD_MS) m.on = false;
    }
  }
}

// ------------------------------------------------------------------ switch task: runs even with no network
void switchTask(void*) {
  for (;;) {
    xSemaphoreTake(mtx, portMAX_DELAY);
    uint32_t now = millis();
    for (int i = 0; i < nDev; i++) {
      Dev& d = devs[i];
      if (d.button < 0) continue;
      bool v = digitalRead(d.button);
      if (v != d.raw) { d.raw = v; d.tRaw = now; continue; }
      if (v == d.stable || now - d.tRaw < 50) continue;     // 50 ms debounce
      d.stable = v;
      if (d.writable) press(d);
    }
    xSemaphoreGive(mtx);
    motionPoll();
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

// ------------------------------------------------------------------ MQTT
String stateJson(const Dev& d) {
  JsonDocument s;
  s["v"] = d.v;
  if (d.level >= 0) s["level"] = d.level;
  if (d.hasMode) s["mode"] = d.mode;
  if (d.src.length()) s["src"] = d.src;
  String out; serializeJson(s, out);
  return out;
}

void subscribeDevices() {
  for (int i = 0; i < nDev; i++)
    if (devs[i].writable) mqtt.subscribe(T(devs[i].room + "/" + devs[i].id + "/set").c_str(), 1);
}

// ------------------------------------------------------------------ sensor simulation (pi/sensor_sim.py)
bool readNow = false;                       // send the readings at the next loop, not in up to 5 s

void publishSimState() {
  if (!mqtt.connected()) return;
  JsonDocument s; s.to<JsonObject>();
  uint32_t now = millis();
  for (int i = 0; i < nRoom; i++) {
    Room& R = rooms[i];
    if (!R.simOn()) continue;
    JsonObject r = s[R.id].to<JsonObject>();
    JsonObject set = r["set"].to<JsonObject>(), real = r["real"].to<JsonObject>();
    for (int k = 0; k < N_KIND; k++) {
      if (!R.simHas[k]) continue;
      if (k >= K_MMWAVE) set[KIND_NAME[k]] = (int)R.simV[k]; else set[KIND_NAME[k]] = R.simV[k];
      if (!isnan(R.real[k])) { if (k >= K_MMWAVE) real[KIND_NAME[k]] = (int)R.real[k]; else real[KIND_NAME[k]] = R.real[k]; }
    }
    r["left_s"] = (int32_t)(R.simUntil - now) > 0 ? (R.simUntil - now) / 1000 : 0;
  }
  String out; serializeJson(s, out);
  mqtt.publish(T(NODE + "/sim/state").c_str(), out.c_str(), true);
  Serial.printf("-> %s %s\n", T(NODE + "/sim/state").c_str(), out.c_str());
}

// {"room":"living","lux":20,"presence":1,"ttl_s":900}: a number = send this, null = the real sensor again,
// missing = unchanged; {"room":"living","clear":true} / {"clear":true} = back to the real sensors
void simSet(Room& R, int k, JsonVariantConst v) {
  if (!R.has(k)) return;                                   // only sensors the room really has
  if (v.isNull()) { R.simHas[k] = false; return; }
  if (!v.is<float>()) return;                              // a number (bool / text: ignored)
  float x = v.as<float>();
  R.simV[k] = k >= K_MMWAVE ? (x >= 0.5 ? 1 : 0) : x;
  R.simHas[k] = true;
}

void onSim(JsonVariantConst b) {
  JsonObjectConst o = b.as<JsonObjectConst>();
  if (o.isNull()) return;
  String rid = o["room"] | "";
  if (o["clear"] | false) {
    for (int i = 0; i < nRoom; i++) if (!rid.length() || rooms[i].id == rid) rooms[i].simClear();
  } else {
    int i = 0;
    while (i < nRoom && rooms[i].id != rid) i++;
    if (i == nRoom) { Serial.printf("sim: no room %s on this node - ignored\n", rid.c_str()); return; }
    Room& R = rooms[i];
    for (JsonPairConst kv : o)                             // "presence" = mmwave + pir ...
      if (String(kv.key().c_str()) == "presence") { simSet(R, K_MMWAVE, kv.value()); simSet(R, K_PIR, kv.value()); }
    for (JsonPairConst kv : o)                             // ... and a kind given by name wins
      for (int k = 0; k < N_KIND; k++)
        if (String(kv.key().c_str()) == KIND_NAME[k]) simSet(R, k, kv.value());
    uint32_t ttl = (uint32_t)(o["ttl_s"] | (long)(SIM_TTL_MS / 1000)) * 1000UL;
    R.simUntil = millis() + constrain(ttl, 1000UL, SIM_MAX_MS);
  }
  for (int i = 0; i < nRoom; i++)
    if (rooms[i].simOn()) Serial.printf("sim: %s for %lu s\n", rooms[i].id.c_str(), (rooms[i].simUntil - millis()) / 1000);
  publishSimState();
  readNow = true;
}

void simTick() {
  static uint32_t tState = 0;
  bool any = false, ended = false;
  for (int i = 0; i < nRoom; i++) {
    Room& R = rooms[i];
    if (!R.simOn()) continue;
    if ((int32_t)(millis() - R.simUntil) >= 0) { R.simClear(); ended = true; Serial.printf("sim: %s over (real sensors)\n", R.id.c_str()); }
    else any = true;
  }
  if (ended || (any && millis() - tState >= SIM_STATE_MS)) { tState = millis(); publishSimState(); readNow = readNow || ended; }
}

void onMessage(char* topic, byte* payload, unsigned int len) {
  String t = topic;
  Serial.printf("<- %s (%u bytes)\n", topic, len);
  if (t == T(NODE + "/config")) {
    // PubSubClient sends and receives through one buffer: keep a copy before we subscribe or publish anything
    String copy; copy.concat((const char*)payload, len);
    JsonDocument peek;
    if (deserializeJson(peek, copy)) { Serial.println("config: not JSON - ignored"); return; }
    JsonVariantConst cfg = peek["config"].isNull() ? peek.as<JsonVariantConst>() : peek["config"].as<JsonVariantConst>();
    long v = cfg["version"] | -1L;
    if (v != cfgVersion) {                                 // the same version again (Pi restarted): only ack
      for (int i = 0; i < nDev; i++)                       // a device may have been removed
        if (devs[i].writable) mqtt.unsubscribe(T(devs[i].room + "/" + devs[i].id + "/set").c_str());
      if (loadConfig(copy.c_str(), copy.length())) {
        prefs.putBytes("config", copy.c_str(), copy.length());   // the next boot starts from here, Pi or no Pi
        prefs.putUInt("len", copy.length());
      }
      subscribeDevices();
    }
    pub(T(NODE + "/config/ack"), String("{\"version\":") + cfgVersion + "}", false, true);
    return;
  }
  if (t == T(NODE + "/sim")) {
    JsonDocument body;                                     // const char*: ArduinoJson copies (we publish after)
    if (deserializeJson(body, (const char*)payload, len)) { Serial.println("sim: not JSON - ignored"); return; }
    onSim(body.as<JsonVariantConst>());
    return;
  }
  if (!t.endsWith("/set")) return;
  JsonDocument body;
  if (deserializeJson(body, payload, len)) { Serial.println("set: not JSON - ignored"); return; }
  int a = t.indexOf('/', 5), b = t.lastIndexOf('/');
  String dev = t.substring(a + 1, b);
  xSemaphoreTake(mtx, portMAX_DELAY);
  for (int i = 0; i < nDev; i++)
    if (devs[i].id == dev && devs[i].writable)
      apply(devs[i], body.as<JsonVariantConst>(), body["src"] | "");   // the node does not read src: it echoes it
  xSemaphoreGive(mtx);
}

void netPoll() {
  static uint32_t tTry = 0;
  if (mqtt.connected()) { mqtt.loop(); return; }
  if (millis() - tTry < RETRY_MS) return;
  tTry = millis();
  if (WiFi.status() != WL_CONNECTED) {
    // 1 = network not found (wrong name, or 5 GHz only), 4 = connect failed (wrong password), 6 = trying
    Serial.printf("WiFi: not connected (status %d)\n", WiFi.status());
    return;
  }
  String status = T(NODE + "/status");
  if (mqtt.connect(("esp-" + NODE).c_str(), NODE_NAME, MQTT_PASS, status.c_str(), 1, true, "offline")) {
    Serial.printf("MQTT connected as %s (%s)\n", NODE_NAME, WiFi.localIP().toString().c_str());
    nSent = 0;                                              // send everything again
    pub(status, "online", true, true);
    mqtt.subscribe(T(NODE + "/config").c_str(), 1);         // retained: the Pi's copy arrives at once
    mqtt.subscribe(T(NODE + "/sim").c_str(), 1);
    publishSimState();                                      // {} after a boot: a restart forgets every simulation
    subscribeDevices();
    xSemaphoreTake(mtx, portMAX_DELAY);
    for (int i = 0; i < nDev; i++) devs[i].dirty = true;    // tell the Pi what everything is doing now
    xSemaphoreGive(mtx);
  } else {
    Serial.printf("MQTT failed rc=%d (4 = bad user/pass, 5 = not authorised, -2 = Pi not reachable)\n", mqtt.state());
  }
}

void publishStates() {
  if (!mqtt.connected()) return;
  xSemaphoreTake(mtx, portMAX_DELAY);
  for (int i = 0; i < nDev; i++) {
    Dev& d = devs[i];
    if (!d.dirty) continue;
    String body = stateJson(d), topic = T(d.room + "/" + d.id + "/state"), src = d.src;
    d.dirty = false; d.src = "";                             // before sending: a press meanwhile marks it again
    xSemaphoreGive(mtx);
    bool ok = (!d.writable) || pub(topic, body, false, true);
    xSemaphoreTake(mtx, portMAX_DELAY);
    if (ok) d.lastW = -1;                                    // and its power right after (below)
    else { if (!d.dirty) d.src = src; d.dirty = true; }      // not sent: again next time
  }
  xSemaphoreGive(mtx);
}

// ------------------------------------------------------------------ sensors
int ldState = 0; uint32_t ldFrame = 0;          // LD2410C: 0 none, 1 moving, 2 still, 3 both
uint32_t ldBytes = 0, ldFrames = 0;             // since the last wiring line on the Serial
void ldPoll() {
  static uint8_t buf[64]; static int n = 0;
  while (LD.available()) {
    uint8_t b = LD.read(); ldBytes++;
    if (n < 64) buf[n++] = b;
    if (n >= 4 && !(buf[0] == 0xF4 && buf[1] == 0xF3 && buf[2] == 0xF2 && buf[3] == 0xF1)) { memmove(buf, buf + 1, --n); continue; }
    if (n >= 6) {
      int len = buf[4] | (buf[5] << 8);
      if (len > 40) { n = 0; continue; }
      if (n >= 10 + len) {
        if (len >= 3 && buf[7] == 0xAA) { ldState = buf[8]; ldFrame = millis(); ldFrames++; }
        n = 0;
      }
    }
  }
}

bool motionOn(int pin) { for (Motion& m : motion) if (m.pin == pin) return m.on; return false; }

// Serial, every 10 s: what really arrives on the wires. An FC-51 that sees nothing = 0 % (100 % = its lamp is
// always on, or its OUT does not reach this pin: an empty pin reads LOW too). Radar: 0 bytes = its TX is not on D16 or it has no 5V; bytes, no frames = bad signal.
void wiringLine() {
  static uint32_t t = 0;
  if (millis() - t < 10000) return;
  t = millis();
  Serial.print("wires:");
  for (Motion& m : motion) {
    Serial.printf(" D%d %lu%% (%lu short) %s |", m.pin, m.reads ? m.hits * 100 / m.reads : 0, m.pulses, m.on ? "MOTION" : "clear");
    m.reads = 0; m.hits = 0; m.pulses = 0;
  }
  Serial.printf(" radar %lu bytes, %lu frames\n", ldBytes, ldFrames);
  ldBytes = 0; ldFrames = 0;
}

void readSensors() {
  float t = NAN, h = NAN, lux = NAN;
  bool ldAlive = ldFrame && millis() - ldFrame < 3000;
  for (int i = 0; i < nRoom; i++) {
    Room& R = rooms[i];
    String base = T(R.id + "/");
    // each value: the real reading, or the simulated one while a sensor simulation runs (Room::out)
    if (R.temp || R.hum) { t = dht.readTemperature(); h = dht.readHumidity(); }
    if (R.temp) { float v = R.out(K_TEMP, t); if (!isnan(v)) pub(base + "temp", String(v, 1), true); }
    if (R.hum)  { float v = R.out(K_HUM, h);  if (!isnan(v)) pub(base + "hum", String(v, 0), true); }
    if (R.lux)  { lux = R.ldr ? readLdr() : readLux(); float v = R.out(K_LUX, lux); if (!isnan(v)) pub(base + "lux", String(lround(v / 10) * 10), true); }
    if (R.mmwave) {
      float v = R.out(K_MMWAVE, ldAlive ? (ldState ? 1 : 0) : NAN);
      if (!isnan(v)) pub(base + "mmwave", v ? "1" : "0", true);
      // silent: take back its last word, else the room stays "occupied" (or the kitchen "unconfirmed") for ever
      else if (millis() - ldFrame > RADAR_SILENT_MS) pub(base + "mmwave", "", true);
    }
    if (R.pir) {
      bool m = R.motionPin >= 0 && motionOn(R.motionPin);
      if (R.mmwave) m = m || (ldAlive && (ldState & 1));   // the radar's "moving target" counts as pir too
      m = R.out(K_PIR, m ? 1 : 0) >= 0.5;
      // after a boot the first pir is always 0. Not after a reconnect or a new /config: the Pi counts every 0 -> 1 as
      // a new pass, so a 0 in the middle of a detection would count the same person twice (bathroom: in = out)
      if (!R.pirSent) { if (pub(base + "pir", "0", true, true)) R.pirSent = true; continue; }
      pub(base + "pir", m ? "1" : "0", true);
    }
  }
}

void samplePower() {
  uint8_t addr[MAX_DEV]; int n = 0;
  xSemaphoreTake(mtx, portMAX_DELAY);
  for (int i = 0; i < nDev; i++) if (devs[i].ina >= 0 && (devs[i].energy == "ina" || devs[i].monitor)) addr[n++] = inaOf(devs[i].ina);
  xSemaphoreGive(mtx);
  for (int i = 0; i < n; i++) inaSample(addr[i]);
  inaSample(MAIN_METER);
}

void readPower() {
  for (int i = 0; i < nDev; i++) {
    Dev d;
    xSemaphoreTake(mtx, portMAX_DELAY); d = devs[i]; xSemaphoreGive(mtx);
    float w = NAN;
    if (d.ina >= 0 && (d.energy == "ina" || d.monitor)) w = inaWatts(inaOf(d.ina), SHUNT_DEV);
    else if (d.energy == "estimate") w = d.v ? d.watts * (d.nSteps && d.level >= 0 ? d.level : 100) / 100.0 : 0;
    if (isnan(w)) continue;
    // send when it moved by more than 5 % (and 0.05 W), or every minute
    bool moved = d.lastW < 0 || fabs(w - d.lastW) > max(0.05f, d.lastW * 0.05f);
    if (!moved && millis() - d.tW < HEARTBEAT_MS) continue;
    if (pub(T(d.room + "/" + d.id + "/power"), String("{\"w\":") + String(w, 2) + "}", false, true)) {
      xSemaphoreTake(mtx, portMAX_DELAY); devs[i].lastW = w; devs[i].tW = millis(); xSemaphoreGive(mtx);
    }
  }
  // the main meter (on whichever node has it: living): every 5 s, not retained - the Pi goes back to its estimate when it goes quiet
  float main = inaWatts(MAIN_METER, SHUNT_MAIN);
  if (!isnan(main) && mqtt.connected())
    mqtt.publish("home/hub/power", (String("{\"w\":") + String(main, 2) + "}").c_str(), false);
}

// ------------------------------------------------------------------ setup / loop
void setup() {
  Serial.begin(115200); delay(300);
  Serial.printf("\n=== room node %s ===\n", NODE_NAME);
  mtx = xSemaphoreCreateMutex();
  pinMode(PIN_MOTION1, INPUT); pinMode(PIN_MOTION2, INPUT);
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(50000);                            // long I2C cables in the mockup: slower = safer
  for (uint8_t a = 0x40; a <= 0x4F; a++) if (i2cHas(a)) inaSetup(a);           // the modules keep an old config over a reset
  luxBegin();
  Serial.print("I2C found:");
  for (uint8_t a = 1; a < 127; a++) if (i2cHas(a)) Serial.printf(" 0x%02X", a);
  Serial.println();
  analogSetPinAttenuation(PIN_LDR, ADC_11db);      // 0..3.3 V on GPIO35
  Serial.printf("LDR on GPIO%d: %d mV (cover it: goes up)\n", PIN_LDR, ldrMilliVolts());
  dht.begin();
  LD.setRxBufferSize(1024);
  LD.begin(256000, SERIAL_8N1, PIN_LD_RX, PIN_LD_TX);

  prefs.begin("room_node", false);                 // the last /config, kept across power cuts
  size_t len = prefs.getUInt("len", 0);
  if (len) {
    char* buf = (char*)malloc(len);
    if (buf && prefs.getBytes("config", buf, len) == len) loadConfig(buf, len);
    free(buf);
  } else Serial.println("no config in flash yet: waiting for the Pi");

  xTaskCreatePinnedToCore(switchTask, "switches", 4096, nullptr, 2, nullptr, 1);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
  mqtt.setBufferSize(4096);                        // a node's /config is ~1.7 KB
  mqtt.setKeepAlive(KEEPALIVE_S);
  mqtt.setSocketTimeout(3);
}

void loop() {
  ldPoll();
  wiringLine();
  netPoll();
  publishStates();
  simTick();
  static uint32_t tRead = 0, tPower = 0;
  if (millis() - tPower >= INA_SAMPLE_MS) { tPower = millis(); samplePower(); }
  if (readNow || millis() - tRead >= SENSOR_EVERY_MS) {
    tRead = millis(); readNow = false;
    readSensors();
    readPower();
  }
  delay(5);
}
