// Front door camera firmware - Arduino IDE, board: "AI Thinker ESP32-CAM", Serial Monitor 115200. No extra libraries.
//
//   the Pi says "photo"             -> one 320x240 picture (it goes with the alert)
//   the Pi says "live on" / "off"   -> 640x480 video, only while somebody watches in the app
//
// The camera calls the Pi (pi/camera.py explains the messages) and has no page of its own: nobody on the Wi-Fi can
// open it. It keeps nothing, and it knows nothing about cards or alerts: security.py on the Pi decides.
//
// Small red LED on the back: on = connected to the Pi, blinking = looking for the Wi-Fi or the Pi.
//
// Copy secrets.example.h to secrets.h and fill it in.

#include "secrets.h"
#include <WiFi.h>
#include <esp_camera.h>
#include <esp_timer.h>
#include <psa/crypto.h>

#define PIN_LED     33     // small red LED, on when LOW
#define PIN_FLASH   4      // the bright white LED: kept off

const uint16_t HUB_PORT     = 8091;
const uint32_t RETRY_MS     = 3000;     // look for the Pi again
const uint32_t HEARTBEAT_MS = 5000;     // the Pi answers each one ...
const uint32_t SILENT_MS    = 15000;    // ... so this long without a word = the connection is dead
const uint32_t FRAME_MS     = 45;       // at most ~20 pictures a second (what the sensor gives at CAM_CLOCK)
const uint32_t REPORT_MS    = 10000;    // while live: how many pictures a second really left

// The camera's clock disturbs this board's own Wi-Fi. Measured on 2026-12-30 (router on channel 3, 640x480, 3 rounds):
// 20 MHz 4-14 pictures/s, 16 MHz 20, 10 MHz 2-11, 8 MHz 10. A slow video on another channel? Try other values here.
const int CAM_CLOCK = 16000000;
const framesize_t PHOTO_SIZE = FRAMESIZE_QVGA, LIVE_SIZE = FRAMESIZE_VGA;

WiFiClient hub;
String line;                            // what the Pi is saying
bool live = false;
int noPicture = 0;
framesize_t sizeNow = LIVE_SIZE;
int64_t sizeSince = 0;                  // pictures older than this still have the old size
uint32_t tTry = 0, tBeat = 0, tHeard = 0, tFrame = 0, tReport = 0, sentFrames = 0;

// ================================================================== the camera
bool startCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = 5;   c.pin_d1 = 18;  c.pin_d2 = 19;  c.pin_d3 = 21;     // wired on the AI Thinker board
  c.pin_d4 = 36;  c.pin_d5 = 39;  c.pin_d6 = 34;  c.pin_d7 = 35;
  c.pin_xclk = 0; c.pin_pclk = 22; c.pin_vsync = 25; c.pin_href = 23;
  c.pin_sccb_sda = 26; c.pin_sccb_scl = 27; c.pin_pwdn = 32; c.pin_reset = -1;
  c.xclk_freq_hz = CAM_CLOCK;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = LIVE_SIZE;             // the bigger one: the buffers must fit it
  c.jpeg_quality = 12;                  // 0 best .. 63 worst
  bool psram = psramFound();
  c.fb_count = psram ? 2 : 1;
  c.fb_location = psram ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  esp_err_t e = esp_camera_init(&c);
  if (e != ESP_OK) {
    Serial.printf("!! camera not found (0x%x): press its flat cable in and close the black clip\n", e);
    return false;
  }
  sensor_t* s = esp_camera_sensor_get();
  s->set_vflip(s, CAM_UPSIDE_DOWN);
  s->set_hmirror(s, CAM_UPSIDE_DOWN);
  Serial.printf("camera OK (sensor 0x%x, %s)\n", s->id.PID, psram ? "PSRAM" : "no PSRAM");
  return true;
}

void setSize(framesize_t size) {
  if (size == sizeNow) return;
  sensor_t* s = esp_camera_sensor_get();
  s->set_framesize(s, size);
  sizeNow = size;
  sizeSince = esp_timer_get_time() + 200000;      // the picture on its way is still the old size
}

// A picture that began after `since` (us): the one waiting in the buffer may be old.
camera_fb_t* takePicture(int64_t since) {
  if (since < sizeSince) since = sizeSince;
  for (int i = 0; i < 12; i++) {
    camera_fb_t* fb = esp_camera_fb_get();
    if (!fb) break;
    if ((int64_t)fb->timestamp.tv_sec * 1000000 + fb->timestamp.tv_usec >= since) { noPicture = 0; return fb; }
    esp_camera_fb_return(fb);
  }
  Serial.println("!! no picture from the camera");
  if (++noPicture >= 3) ESP.restart();
  return nullptr;
}

// ================================================================== the Pi
void sendToHub(char kind, const uint8_t* data, uint32_t len) {
  uint8_t head[5] = {(uint8_t)kind, (uint8_t)(len >> 24), (uint8_t)(len >> 16), (uint8_t)(len >> 8), (uint8_t)len};
  if (hub.write(head, 5) != 5 || (len && hub.write(data, len) != len)) {
    Serial.println("!! the Pi did not take it: connecting again");
    hub.stop();
  }
}

void sendPicture(char kind, int64_t since) {
  camera_fb_t* fb = takePicture(since);
  if (!fb) return;
  sendToHub(kind, fb->buf, fb->len);
  if (kind == 'P') Serial.printf("photo sent: %dx%d, %u bytes\n", fb->width, fb->height, (unsigned)fb->len);
  esp_camera_fb_return(fb);
}

String readLine(uint32_t waitMs) {
  hub.setTimeout(waitMs);
  String s = hub.readStringUntil('\n');
  s.trim();
  return s;
}

// The Pi sends a random text; only somebody who has the key can answer it. The key itself is never sent.
String answerTo(const String& nonce) {
  uint8_t out[32] = {0};
  size_t n = 0;
  psa_key_id_t key = 0;
  psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
  psa_set_key_usage_flags(&a, PSA_KEY_USAGE_SIGN_MESSAGE);
  psa_set_key_algorithm(&a, PSA_ALG_HMAC(PSA_ALG_SHA_256));
  psa_set_key_type(&a, PSA_KEY_TYPE_HMAC);
  psa_crypto_init();
  if (psa_import_key(&a, (const uint8_t*)CAM_KEY, strlen(CAM_KEY), &key) != PSA_SUCCESS ||
      psa_mac_compute(key, PSA_ALG_HMAC(PSA_ALG_SHA_256), (const uint8_t*)nonce.c_str(), nonce.length(), out, sizeof(out), &n) != PSA_SUCCESS)
    Serial.println("!! could not compute the answer: is CAM_KEY empty in secrets.h?");
  psa_destroy_key(key);
  char hex[65];
  for (int i = 0; i < 32; i++) sprintf(hex + 2 * i, "%02x", out[i]);
  return String(hex);
}

void connectHub() {
  if (!hub.connect(HUB_HOST, HUB_PORT, 3000)) { Serial.println("the Pi does not answer on " HUB_HOST ", trying again"); return; }
  hub.setNoDelay(true);
  String hello = readLine(4000);
  if (hello.startsWith("HELLO ")) {
    hub.print(answerTo(hello.substring(6)) + "\n");
    if (readLine(4000) == "OK") {
      Serial.println("connected to the Pi");
      live = false;
      line = "";
      tHeard = tBeat = millis();
      return;
    }
  }
  Serial.println("!! the Pi refused: check CAM_KEY in secrets.h (on the Pi: sudo cat /etc/smart-home/camera.env)");
  hub.stop();
}

void onLine() {
  tHeard = millis();
  if (line == "photo") {
    setSize(PHOTO_SIZE);
    sendPicture('P', esp_timer_get_time());
    if (live) setSize(LIVE_SIZE);
  } else if (line == "live on" || line == "live off") {
    bool on = line == "live on";
    if (on != live) { Serial.println(on ? "live view on" : "live view off"); tReport = millis(); sentFrames = 0; }
    live = on;
    setSize(live ? LIVE_SIZE : PHOTO_SIZE);
  }
}

// ================================================================== setup / loop
void setup() {
  pinMode(PIN_FLASH, OUTPUT);
  digitalWrite(PIN_FLASH, LOW);
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);
  Serial.begin(115200);
  delay(300);
  Serial.println("\n=== front door camera ===");
  if (!startCamera()) { delay(10000); ESP.restart(); }
  setSize(PHOTO_SIZE);                             // ready for a photo at any moment
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

void loop() {
  uint32_t now = millis();
  static bool wifiWas = false;
  bool wifi = WiFi.status() == WL_CONNECTED;
  if (wifi != wifiWas) {
    wifiWas = wifi;
    Serial.println(wifi ? "Wi-Fi OK: " + WiFi.localIP().toString() + ", signal " + String(WiFi.RSSI()) + " dBm" : String("Wi-Fi lost"));
    if (!wifi) hub.stop();
  }
  if (!hub.connected()) {
    digitalWrite(PIN_LED, (now / 300) % 2);        // blinking
    if (!wifi && now - tTry >= 10000) { tTry = now; Serial.printf("looking for the Wi-Fi (status %d)\n", WiFi.status()); }
    if (wifi && now - tTry >= RETRY_MS) { tTry = now; connectHub(); }
    delay(10);
    return;
  }
  digitalWrite(PIN_LED, LOW);
  while (hub.available()) {
    char ch = hub.read();
    if (ch == '\n') { onLine(); line = ""; }
    else if (line.length() < 40) line += ch;
  }
  now = millis();
  if (now - tHeard > SILENT_MS) { Serial.println("!! the Pi is silent: connecting again"); hub.stop(); return; }
  if (now - tBeat >= HEARTBEAT_MS) { tBeat = now; sendToHub('.', nullptr, 0); }
  if (live && now - tFrame >= FRAME_MS) { tFrame = now; sendPicture('V', 0); sentFrames++; }
  if (live && now - tReport >= REPORT_MS) {
    Serial.printf("live: %.1f pictures/s, signal %d dBm\n", sentFrames * 1000.0 / (now - tReport), WiFi.RSSI());
    tReport = now; sentFrames = 0;
  }
  delay(1);
}
