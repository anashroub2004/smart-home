// Copy this file to secrets.h (same folder) and fill it in. secrets.h never goes to git (.gitignore).
#pragma once

#define WIFI_SSID   "YOUR_WIFI"
#define WIFI_PASS   "YOUR_WIFI_PASSWORD"

#define MQTT_HOST   "192.168.0.132"          // the Pi (give it a fixed address in the router)
#define MQTT_PORT   1883
#define MQTT_PASS   "PASSWORD_OF_THE_DOOR"   // the "door" line in /etc/smart-home/mqtt-users.txt on the Pi
