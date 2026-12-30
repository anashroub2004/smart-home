// Copy this file to secrets.h (same folder) and fill it in. secrets.h never goes to git (.gitignore).
#pragma once

#define WIFI_SSID   "YOUR_WIFI"
#define WIFI_PASS   "YOUR_WIFI_PASSWORD"

#define HUB_HOST    "192.168.0.132"          // the Pi (give it a fixed address in the router)
#define CAM_KEY     "KEY_OF_THE_CAMERA"      // on the Pi: sudo cat /etc/smart-home/camera.env (after CAMERA_KEY=)

#define CAM_UPSIDE_DOWN 0                    // 1 when the camera is mounted upside down
