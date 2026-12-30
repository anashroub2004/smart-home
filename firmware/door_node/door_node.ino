// Front door firmware - Arduino IDE, board: ESP32 Dev Module, Serial Monitor 115200.
// Libraries: ArduinoJson (7), PubSubClient, ESP32Servo (the card reader's code is in rc522.h).
//
//   known card / exit button inside / "unlock" in the app -> the bolt opens for caps.lock.open_s seconds, then locks
//   unknown card                                          -> stays locked; the Pi takes the photo and warns the owner
//   somebody in front of the door (FC-51)                 -> home/<room>/pir, the Pi decides what to do with it
//
// The door decides by itself: the cards are kept in this board's flash, so it opens with no Pi and no internet.
// Messages: docs/contract.md ("MQTT" and the card + camera section). A card's own number (UID) never leaves the
// board: the Pi only hears "card 2", and its name is in /config/cards.
//
// Serial Monitor commands (also with no Wi-Fi): help, cards, add 2, del 2, open, angle lock 10, angle open 100
//
// Copy secrets.example.h to secrets.h and fill it in.

#include "secrets.h"
#include "rc522.h"
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <ESP32Servo.h>

// ------------------------------------------------------------------ pins (firmware/WIRING.md, "door")
#define PIN_SS      5      // RC522 SDA   (its VCC on 3V3 only!)
#define PIN_SCK     18     // RC522 SCK
#define PIN_MISO    19     // RC522 MISO
#define PIN_MOSI    23     // RC522 MOSI
#define PIN_RST     22     // RC522 RST
#define PIN_SERVO   25     // SG90 bolt, orange wire
#define PIN_EXIT    33     // push button inside -> GND
#define PIN_MOTION  34     // FC-51 outside, OUT (VCC on 3V3 only!)
#define PIN_BUZZER  26     // free: for a buzzer later

const uint32_t OPEN_MS_DEFAULT = 10000;   // until the first /config; then caps.lock.open_s
const uint32_t FC51_HOLD_MS    = 30000;   // motion stays 1 this long after the last detection (as in the rooms)
const int      FC51_MIN_READS  = 5;       // "somebody" only after 5 readings in a row: not a noise pulse (as in the rooms)
const uint32_t HEARTBEAT_MS    = 60000;
const uint32_t RETRY_MS        = 5000;    // MQTT reconnect
const uint16_t KEEPALIVE_S     = 10;      // the broker sends our last will ~15 s after we vanish
const uint32_t ADD_MS          = 20000;   // "add 2" waits this long for the card
const int      MAX_CARD        = 10;
const char*    NODE            = "door";

// ------------------------------------------------------------------ shared between the two tasks
// doorTask owns the reader, the bolt, the button and the cards: it never waits for the network.
// loop() owns Wi-Fi and MQTT. They talk through these two queues only.
struct Msg { enum Kind : uint8_t { CARD_OK, CARD_BAD, EXIT, LOCK_STATE } kind; int n; const char* src; };
QueueHandle_t toNet;                      // doorTask -> loop
QueueHandle_t appOpen;                    // loop -> doorTask: "unlock" from the app
volatile uint32_t openMs = OPEN_MS_DEFAULT;
volatile bool motionNow = false, lockOpen = false;

Preferences prefs;                        // cards + angles (doorTask); the settings from /config have their own (loop)

// ================================================================== the door itself
Rc522 reader(PIN_SS, PIN_RST);
Servo bolt;
Uid cards[MAX_CARD + 1];                  // cards[1..MAX_CARD]; len 0 = free
int lockAngle = 0, openAngle = 90;
int unknownInRow = 0, addId = 0;
uint32_t tOpen = 0, tMove = 0, tAdd = 0;

void tell(Msg::Kind kind, int n, const char* src) { Msg m = {kind, n, src}; xQueueSend(toNet, &m, 0); }

void moveBolt(int angle) {
  if (!bolt.attached()) bolt.attach(PIN_SERVO, 500, 2400);
  bolt.write(angle);
  tMove = millis();                       // let go after a second: no buzzing, and less current
}

void openDoor(const char* src) {
  Serial.printf("** OPEN (%s) for %lu s\n", src, (unsigned long)(openMs / 1000));
  if (strcmp(src, "exit_button")) unknownInRow = 0;
  tOpen = millis();
  lockOpen = true;
  moveBolt(openAngle);
  tell(Msg::LOCK_STATE, 1, src);
}

void lockDoor() {
  Serial.println("** LOCKED");
  lockOpen = false;
  moveBolt(lockAngle);
  tell(Msg::LOCK_STATE, 0, "system");
}

int findCard(const Uid& u) {
  for (int i = 1; i <= MAX_CARD; i++)
    if (cards[i].len && cards[i].len == u.len && !memcmp(cards[i].b, u.b, u.len)) return i;
  return 0;
}

void saveCards() { prefs.putBytes("cards", cards, sizeof(cards)); }

void onCard(const Uid& u) {
  int id = findCard(u);
  if (addId) {
    if (id && id != addId) cards[id] = Uid();              // the same card gets a new number
    cards[addId] = u;
    saveCards();
    Serial.printf("** card %d saved\n", addId);
    addId = 0;
    return;                                                // teaching a card does not open the door
  }
  if (id) {
    Serial.printf("** card %d\n", id);
    tell(Msg::CARD_OK, id, nullptr);
    openDoor("rfid");
  } else {
    unknownInRow++;
    Serial.printf("** UNKNOWN card (%d in a row) - stays locked\n", unknownInRow);
    tell(Msg::CARD_BAD, unknownInRow, nullptr);
  }
}

// A card counts once, however long it stays: again only after it was away for half a second.
void cardPoll() {
  static uint32_t t = 0, tCheck = 0;
  static int misses = 99;
  static bool ok = true;
  if (millis() - tCheck > 3000) {                          // a loose wire or a power dip: start the reader again
    tCheck = millis();
    bool now = reader.alive() || reader.begin();
    if (now != ok) Serial.println(now ? "RC522: answers again" : "RC522: NO ANSWER - check its 7 wires and 3.3V");
    ok = now;
  }
  if (!ok || millis() - t < 60) return;
  t = millis();
  Uid u;
  if (reader.read(u)) { if (misses >= 8) onCard(u); misses = 0; }
  else if (misses < 99) misses++;
}

void buttonPoll() {
  static bool raw = HIGH, stable = HIGH;
  static uint32_t t = 0;
  bool r = digitalRead(PIN_EXIT);
  if (r != raw) { raw = r; t = millis(); }
  if (raw == stable || millis() - t < 40) return;
  stable = raw;
  if (stable == LOW) { tell(Msg::EXIT, 0, nullptr); openDoor("exit_button"); }     // always: nobody is locked in
}

void motionPoll() {
  static uint32_t seen = 0;
  static int run = 0;
  if (digitalRead(PIN_MOTION) == LOW) {
    if (run < FC51_MIN_READS && ++run < FC51_MIN_READS) return;
    if (!motionNow) Serial.println("** somebody at the door");
    seen = millis(); motionNow = true;
  } else {
    run = 0;
    if (motionNow && millis() - seen >= FC51_HOLD_MS) motionNow = false;
  }
}

void command(String s) {
  s.trim(); s.toLowerCase();
  int id = s.substring(4).toInt();
  bool goodId = id >= 1 && id <= MAX_CARD;
  if (s == "cards") {
    int n = 0;
    for (int i = 1; i <= MAX_CARD; i++) if (cards[i].len) { Serial.printf("card %d: saved\n", i); n++; }
    if (!n) Serial.println("no cards yet: type  add 1  and hold the card on the reader");
  } else if (s.startsWith("add ") && goodId) {
    addId = id; tAdd = millis();
    Serial.printf("hold card %d on the reader (20 s)%s\n", id, cards[id].len ? " - it replaces the old one" : "");
  } else if (s.startsWith("del ") && goodId) {
    cards[id] = Uid(); saveCards();
    Serial.printf("card %d deleted\n", id);
  } else if (s == "open") {
    openDoor("system");
  } else if (s.startsWith("angle lock ") || s.startsWith("angle open ")) {
    bool lock = s.startsWith("angle lock ");
    int a = constrain(s.substring(11).toInt(), 0, 180);
    (lock ? lockAngle : openAngle) = a;
    prefs.putInt(lock ? "a_lock" : "a_open", a);
    moveBolt(a);                                           // only to look at it: the lock's state does not change
    Serial.printf("%s angle = %d (saved)\n", lock ? "lock" : "open", a);
  } else {
    Serial.printf("commands:  cards | add 1 | del 1 | open | angle lock %d | angle open %d\n", lockAngle, openAngle);
  }
}

void serialPoll() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { if (line.length()) command(line); line = ""; }
    else if (line.length() < 40) line += c;
  }
}

void doorTask(void*) {
  while (true) {
    buttonPoll();
    motionPoll();
    cardPoll();
    serialPoll();
    uint8_t x;
    if (xQueueReceive(appOpen, &x, 0) == pdTRUE) openDoor("web");
    if (lockOpen && millis() - tOpen >= openMs) lockDoor();
    if (bolt.attached() && millis() - tMove > 1000) bolt.detach();
    if (addId && millis() - tAdd > ADD_MS) { addId = 0; Serial.println("no card came: nothing saved"); }
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

// ================================================================== the network
WiFiClient wifi;
PubSubClient mqtt(wifi);
Preferences net;                          // the last /config: room, lock id, open_s
String roomId = "entrance", lockId = "door_lock";
long cfgVersion = -1;
bool sayState = false;                    // just connected: tell the Pi whether the door is open

String T(const String& a) { return String("home/") + a; }

bool pub(const String& topic, const String& body, bool retain = false) {
  bool ok = mqtt.connected() && mqtt.publish(topic.c_str(), body.c_str(), retain);
  Serial.printf("%s %s %s\n", ok ? "->" : "(offline, not sent)", topic.c_str(), body.c_str());
  return ok;
}

// Our part of /config: the room with a device that has caps.lock.
void onConfig(const byte* payload, unsigned len) {
  JsonDocument doc;
  if (deserializeJson(doc, payload, len)) { Serial.println("config: not JSON - ignored"); return; }
  for (JsonPairConst r : doc["rooms"].as<JsonObjectConst>())
    for (JsonPairConst d : r.value()["devices"].as<JsonObjectConst>()) {
      JsonVariantConst lock = d.value()["caps"]["lock"];
      if (lock.isNull()) continue;
      roomId = r.key().c_str(); lockId = d.key().c_str();
      int s = constrain(lock["open_s"] | (int)(OPEN_MS_DEFAULT / 1000), 2, 120);
      openMs = s * 1000UL;
      if (net.getString("room") != roomId) net.putString("room", roomId);          // write flash only on a change
      if (net.getString("lock") != lockId) net.putString("lock", lockId);
      if (net.getInt("open_s") != s) net.putInt("open_s", s);
    }
  cfgVersion = doc["version"] | -1L;
  Serial.printf("config v%ld: %s/%s, opens for %lu s\n", cfgVersion, roomId.c_str(), lockId.c_str(), (unsigned long)(openMs / 1000));
  pub(T(String(NODE) + "/config/ack"), String("{\"version\":") + cfgVersion + "}");
}

void onMessage(char* topic, byte* payload, unsigned len) {
  String t = topic;
  if (t == T(String(NODE) + "/config")) onConfig(payload, len);
  else if (t == T("door/open")) { uint8_t x = 1; xQueueSend(appOpen, &x, 0); }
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
  String status = T(String(NODE) + "/status");
  if (mqtt.connect("esp-door", NODE, MQTT_PASS, status.c_str(), 1, true, "offline")) {
    Serial.printf("MQTT connected as %s (%s)\n", NODE, WiFi.localIP().toString().c_str());
    pub(status, "online", true);
    mqtt.subscribe(T(String(NODE) + "/config").c_str(), 1);      // retained: the Pi's copy arrives at once
    mqtt.subscribe(T("door/open").c_str(), 0);                   // QoS 0: an old "unlock" must never arrive late
    sayState = true;
  } else {
    Serial.printf("MQTT failed rc=%d (4 = bad user/pass, 5 = not authorised, -2 = Pi not reachable)\n", mqtt.state());
  }
}

// What happened at the door. With no Pi it is only printed: sent later, it would carry the wrong time.
void sendMessages() {
  Msg m;
  while (xQueueReceive(toNet, &m, 0) == pdTRUE) {
    if (m.kind == Msg::CARD_OK) pub("home/door/event", String("{\"type\":\"rfid\",\"ok\":true,\"card\":") + m.n + "}");
    else if (m.kind == Msg::CARD_BAD) pub("home/door/event", String("{\"type\":\"rfid\",\"ok\":false,\"n\":") + m.n + "}");
    else if (m.kind == Msg::EXIT) pub("home/door/event", "{\"type\":\"exit_button\",\"ok\":true}");
    else pub(T(roomId + "/" + lockId + "/state"), String("{\"v\":") + m.n + ",\"src\":\"" + m.src + "\"}");
  }
  if (!mqtt.connected()) return;
  if (sayState) { sayState = false; pub(T(roomId + "/" + lockId + "/state"), String("{\"v\":") + (lockOpen ? 1 : 0) + "}"); }
  static int sent = -1;
  static uint32_t tSent = 0;
  int now = motionNow ? 1 : 0;
  if (now != sent || millis() - tSent >= HEARTBEAT_MS)
    if (pub(T(roomId + "/pir"), String(now), true)) { sent = now; tSent = millis(); }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n=== front door ===");
  pinMode(PIN_EXIT, INPUT_PULLUP);
  pinMode(PIN_MOTION, INPUT);
  toNet = xQueueCreate(16, sizeof(Msg));
  appOpen = xQueueCreate(1, sizeof(uint8_t));

  prefs.begin("door", false);
  lockAngle = prefs.getInt("a_lock", lockAngle);
  openAngle = prefs.getInt("a_open", openAngle);
  if (prefs.getBytesLength("cards") == sizeof(cards)) prefs.getBytes("cards", cards, sizeof(cards));
  net.begin("door_cfg", false);
  roomId = net.getString("room", roomId);
  lockId = net.getString("lock", lockId);
  openMs = net.getInt("open_s", OPEN_MS_DEFAULT / 1000) * 1000UL;

  moveBolt(lockAngle);                                     // after a power cut the door is locked
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
  bool ok = reader.begin();
  Serial.printf("RC522: %s (version 0x%02X)\n", ok ? "OK" : "NO ANSWER - check its 7 wires and 3.3V", reader.version());
  command("cards");
  command("help");
  xTaskCreatePinnedToCore(doorTask, "door", 6144, nullptr, 2, nullptr, 1);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
  mqtt.setBufferSize(4096);
  mqtt.setKeepAlive(KEEPALIVE_S);
  mqtt.setSocketTimeout(3);
}

void loop() {
  netPoll();
  sendMessages();
  delay(5);
}
