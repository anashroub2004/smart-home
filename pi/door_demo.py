"""
The new front door before its parts exist (sim_house.py --door-demo): a card reader and a camera with DRAWN pictures.
Works with the emulator, --twin-only and the real Firebase. docs/contract.md, "الباب بالبطاقة والكاميرا".

    http://127.0.0.1:8090          this PC only: buttons for a known card, an unknown card, camera on / off
    http://<PC on Wi-Fi>:8090/live the one-time page the app opens ("TEST VIDEO")

While it runs, /config lists the RC522 and the ESP32-CAM at the door; the old list comes back when it stops.
"""
import base64
import ipaddress
import json
import queue
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8090
LINK_S = 60
POLL_S = 1.0
PARTS = ["RC522 RFID", "SG90 servo (lock)", "ESP32-CAM"]
SEED = Path(__file__).resolve().parents[1] / "docs" / "seed.json"
PHOTOS = sorted((Path(__file__).resolve().parent / "door_demo_photos").glob("*.jpg"))

CONTROL = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Door demo</title>
<style>body{background:#0E1013;color:#F2F3F5;font:16px sans-serif;max-width:420px;margin:40px auto;padding:0 16px}
button{display:block;width:100%;min-height:52px;margin:10px 0;border:0;border-radius:26px;font:600 16px sans-serif;background:#22262C;color:#F2F3F5}
p{color:#9BA1AA}</style><h1>Front door (demo)</h1><p>These buttons stand in for the real card reader and camera.</p>
<button data-a=known>Known card</button><button data-a=unknown>Unknown card</button><button data-a=camera>Camera on / off</button>
<p id=s></p><script>document.querySelectorAll('button').forEach(b=>b.onclick=async()=>{const r=await fetch('/do/'+b.dataset.a,
{method:'POST',headers:{'X-Door-Demo':'1'}});s.textContent=await r.text()})</script>"""

VIDEO = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Front door</title>
<body style="margin:0;background:#000;display:grid;place-items:center;height:100vh"><canvas id=c width=640 height=480
style="max-width:100%"></canvas><script>const x=c.getContext('2d');setInterval(()=>{x.fillStyle='#39414d';x.fillRect(0,0,640,480);
x.fillStyle='#7a5a3a';x.fillRect(220,90,200,390);x.fillStyle='#f5a524';x.beginPath();x.arc(320+200*Math.sin(Date.now()/900),300,40,0,7);
x.fill();x.fillStyle='#fff';x.font='22px sans-serif';x.fillText('TEST VIDEO - no real camera  '+new Date().toLocaleTimeString(),20,40)},50)</script>"""


def lan_ip():
    """This PC's address on the home network. A VPN can hide it: then use --lan-ip."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))                    # sends nothing: only asks Windows which address it would use
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    home = [ip for ip in found if ip.startswith(("192.168.", "10."))]
    private = [ip for ip in found if ipaddress.ip_address(ip).is_private and not ip.startswith(("127.", "169.254."))]
    return (home or private or ["127.0.0.1"])[0]


class DoorDemo:
    def __init__(self, writer, ip=None, port=PORT):
        self.w, self.ip, self.port = writer, ip or lan_ip(), port
        self.todo, self.links, self.expiring = queue.Queue(), {}, {}
        self.lock = threading.Lock()
        self.camera, self.shot, self.polled = True, 0, 0.0
        self.house = self.old_parts = self.room = self.seen = None

    # ---- /config
    @staticmethod
    def lock_room(config):
        return next((r for r, room in config["rooms"].items()
                     if any("lock" in (d.get("caps") or {}) for d in (room.get("devices") or {}).values())), None)

    def install(self, config):
        self.room = self.lock_room(config)
        if not self.room:
            raise SystemExit("--door-demo: this home has no door lock in /config")
        old = config["rooms"][self.room].get("hardware") or []
        if old == PARTS:                                   # the last run was killed before it could clean up
            old = json.loads(SEED.read_text(encoding="utf-8"))["config"]["rooms"].get(self.room, {}).get("hardware") or []
        self.old_parts = old
        return self.set_parts(config, PARTS)

    def set_parts(self, config, parts):
        config["rooms"][self.room]["hardware"] = parts
        config["version"] = int(config.get("version") or 0) + 1
        self.w.put_config(config)
        return config

    def uninstall(self):
        try:
            config = self.w.get_config()                   # fresh: keep what was changed in the app meanwhile
            if config and self.room in config.get("rooms", {}):
                self.set_parts(config, self.old_parts)
            for uid in self.w.get_camera_live():
                self.w.reply_camera_live(uid, None)
            print("door demo off: the door's old parts are back in /config")
        except Exception as e:  # noqa: BLE001
            print(f"! could not put the door's old parts back ({e}). Run --door-demo again and stop it with Ctrl+C.")

    # ---- the house
    def attach(self, house):
        self.house, house.door_demo = house, self
        house.security.take_photo = self.take_photo
        demo = self

        class Page(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body):
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body.encode())

            def here(self):
                return self.client_address[0] == "127.0.0.1"

            def do_GET(self):
                if self.path.startswith("/live?t="):
                    ok = demo.use_link(self.path.split("t=", 1)[1])
                    return self.send(200, VIDEO) if ok else self.send(403, "This link was used or has expired. Ask for a new one in the app.")
                if self.path == "/" and self.here():
                    return self.send(200, CONTROL)
                self.send(404, "Not found")

            def do_POST(self):
                action = self.path.rsplit("/", 1)[-1]
                if not self.here() or self.headers.get("X-Door-Demo") != "1" or action not in ("known", "unknown", "camera"):
                    return self.send(403, "Not allowed")
                if action == "camera":
                    demo.camera = not demo.camera
                    return self.send(200, f"Camera {'on' if demo.camera else 'off'}")
                demo.todo.put(action)
                house.wake.set()
                self.send(200, f"{action.capitalize()} card sent")

        try:
            server = ThreadingHTTPServer(("0.0.0.0", self.port), Page)
        except OSError as e:
            self.uninstall()
            raise SystemExit(f"--door-demo: port {self.port} is busy ({e})")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"door demo: buttons http://127.0.0.1:{self.port} · live page for phones http://{self.ip}:{self.port} (same Wi-Fi)")

    def take_photo(self):
        if not self.camera or not PHOTOS:
            return None
        self.shot += 1
        return base64.b64encode(PHOTOS[(self.shot - 1) % len(PHOTOS)].read_bytes()).decode()

    def use_link(self, token):
        with self.lock:
            return self.links.pop(token, 0) > time.time()

    def tick(self):
        while not self.todo.empty():
            self.house.card(self.todo.get() == "known")
        now = time.time()
        if now - self.polled < POLL_S:
            return
        self.polled = now
        try:
            self.answer_camera(now)
        except (RuntimeError, OSError) as e:               # the camera must never stop the house
            print(f"! door demo: camera link not answered ({e})")

    def answer_camera(self, now):
        for uid, until in list(self.expiring.items()):
            if now > until:
                del self.expiring[uid]
                self.w.reply_camera_live(uid, None)
        asks = {uid: (v or {}).get("ask") for uid, v in self.w.get_camera_live().items()}
        if self.seen is None:                              # what was asked before we started is old
            self.seen = asks
        for uid, ask in asks.items():
            if not ask or self.seen.get(uid) == ask:
                continue
            if self.camera:
                token = secrets.token_urlsafe(16)
                with self.lock:
                    self.links = {t: u for t, u in self.links.items() if u > now}
                    self.links[token] = now + LINK_S
                reply = {"ask": ask, "url": f"http://{self.ip}:{self.port}/live?t={token}", "secs": LINK_S}
            else:
                reply = {"ask": ask, "error": "camera_offline"}
            self.w.reply_camera_live(uid, reply)
            self.seen[uid] = ask
            self.expiring[uid] = now + LINK_S
