// Copy this file to secrets.h (same folder) and fill it in. secrets.h never goes to git (.gitignore).
// One copy per board: the only difference between the living and the bedroom node is NODE_NAME.
#pragma once

#define NODE_NAME   "living"                 // "living" (micro-USB board) or "bedroom" (USB-C board)

#define WIFI_SSID   "YOUR_WIFI"
#define WIFI_PASS   "YOUR_WIFI_PASSWORD"

#define MQTT_HOST   "192.168.0.132"          // the Pi (give it a fixed address in the router)
#define MQTT_PORT   1883
#define MQTT_PASS   "PASSWORD_OF_THIS_NODE"  // the line for NODE_NAME in /etc/smart-home/mqtt-users.txt on the Pi
