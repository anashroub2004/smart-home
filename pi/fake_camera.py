"""
A pretend ESP32-CAM: speaks like firmware/door_cam and sends the drawn pictures of door_demo_photos/.
Used by the tests, and by hand while the real camera is not there:
    CAMERA_KEY=<key> python pi/fake_camera.py --host <Pi>
"""
import argparse
import os
import socket
import threading
import time

import camera
from door_demo import PHOTOS


class FakeCamera:
    def __init__(self, key, port, host="127.0.0.1", beat_s=5.0, fps=10):
        self.key, self.addr, self.beat_s, self.fps = key, (host, port), beat_s, fps
        self.pictures = [p.read_bytes() for p in PHOTOS]
        self.live, self.sent, self.answers = False, 0, True      # answers False: connected, but no photo comes
        self.sock = None

    def connect(self):
        """-> True when the Pi accepted the key."""
        self.sock = socket.create_connection(self.addr, timeout=5)
        nonce = camera.read_line(self.sock).split()[1]
        self.sock.sendall((camera.answer(self.key, nonce) + "\n").encode())
        try:
            ok = camera.read_line(self.sock) == "OK"
        except OSError:
            ok = False
        if ok:
            self.sock.settimeout(None)
            self.lock = threading.Lock()
            threading.Thread(target=self._listen, daemon=True).start()
            threading.Thread(target=self._film, daemon=True).start()
        return ok

    def send(self, kind, data=b""):
        with self.lock:
            self.sock.sendall(kind + len(data).to_bytes(4, "big") + data)

    def picture(self):
        self.sent += 1
        return self.pictures[self.sent % len(self.pictures)]

    def _listen(self):
        try:
            while True:
                word = camera.read_line(self.sock)
                if word == "photo" and self.answers:
                    self.send(b"P", self.picture())
                elif word.startswith("live "):
                    self.live = word == "live on"
        except OSError:
            self.live = None

    def _film(self):
        beat = time.monotonic()
        try:
            while self.live is not None:
                if self.live:
                    self.send(b"V", self.picture())
                if time.monotonic() - beat >= self.beat_s:
                    beat = time.monotonic()
                    self.send(b".")
                time.sleep(1 / self.fps)
        except OSError:
            self.live = None

    def close(self):
        camera.hang_up(self.sock)
        self.sock.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="A pretend door camera")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    cam = FakeCamera(os.environ["CAMERA_KEY"], camera.LINK_PORT, a.host)
    print("connected" if cam.connect() else "refused: wrong key")
    while cam.live is not None:
        time.sleep(1)
