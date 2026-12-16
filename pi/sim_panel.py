"""
Sensor simulation panel: a web page on the Pi to choose what the REAL mockup's sensors say — "someone in the living
room", "it is night (20 lx)", "30 °C in the bedroom" — for a while, like the digital twin's person and sliders.
The nodes send the chosen values instead of their sensors' (pi/sensor_sim.py, docs/contract.md "home/<node>/sim"),
so the rules / AI / app act on them with the real lights and fans. The AI never learns from them (mqtt_ingest
skips simulated readings). When the time is up the nodes are back to their real sensors by themselves.

Why: the model is small and you sit next to it — its radar always sees you and the room's own light reaches its
light sensor, so "someone comes in at night" cannot happen for real on the table.

Run on the Pi (sudo only to read the hub's MQTT login from /etc/smart-home/mqtt.env), then open the address it
prints from the laptop or a phone on the same Wi-Fi (http://<pi address>:8766):
    cd ~/smart-home
    sudo /opt/smart-home/.venv/bin/python pi/sim_panel.py
Something must decide, or nothing switches: the normal service (rules + AI), or the rules alone for a test:
    sudo systemctl start smart-home-automation        # or: pi/automation.py --no-ai (see pi/README.md)
Ctrl+C stops the page; a simulation still running ends by itself after its time (at most an hour).

On the PC with the fake nodes:  python pi/fake_nodes.py   then   python pi/sim_panel.py --config docs/seed.json --open
Needs: pip install "paho-mqtt>=2.0,<3"
"""
import argparse
import json
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sensor_sim  # noqa: E402
from fake_nodes import presence_sensors  # noqa: E402  (the rule the nodes use: hardware list -> mmwave / pir)
from house_state import doorway_room  # noqa: E402
from hw_check import login  # noqa: E402  (--user/--password, MQTT_USER, else /etc/smart-home/mqtt.env)

try:
    import paho.mqtt.client as mqtt
except ImportError:
    sys.exit('paho-mqtt is missing: pip install "paho-mqtt>=2.0,<3"')

PAGE = HERE / "sim_panel.html"


class House:
    """Everything the page shows, from MQTT: each node's retained config, the readings, device states, sims."""

    def __init__(self, args):
        self.lock = threading.Lock()
        self.configs, self.status, self.sims, self.values, self.states = {}, {}, {}, {}, {}
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sim-panel-{socket.gethostname()}")
        user, password = login(args)
        if user:
            c.username_pw_set(user, password)
        self.ready, self.refused = threading.Event(), None
        c.on_connect, c.on_message = self.on_connect, self.on_message
        try:
            c.connect(args.host, args.port, keepalive=30)
        except OSError as e:
            sys.exit(f"cannot reach the MQTT broker at {args.host}:{args.port} ({e}). Is Mosquitto running?")
        c.loop_start()
        if not self.ready.wait(10):
            sys.exit(f"MQTT broker at {args.host} did not answer")
        if self.refused:
            sys.exit(f"MQTT login refused ({self.refused}). On the Pi run with sudo, or give --user/--password")
        self.client = c
        if args.config:                                     # no Pi services (the PC): the rooms from a file
            data = json.loads(Path(args.config).read_text(encoding="utf-8"))
            data = data.get("config", data)
            for rid, rc in data["rooms"].items():
                if rc.get("node"):
                    self.configs.setdefault(rc["node"], {})[rid] = rc
            self.fixed = True
        else:
            self.fixed = False

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.refused = str(reason_code)
        else:
            client.subscribe("home/#", qos=1)
        self.ready.set()

    def on_message(self, client, userdata, msg):
        p, text = msg.topic.split("/"), msg.payload.decode("utf-8", "replace")
        with self.lock:
            try:
                if len(p) == 3 and p[2] == "config" and text.startswith("{") and not self.fixed:
                    body = json.loads(text)
                    self.configs[p[1]] = body.get("config", body).get("rooms") or {}
                elif len(p) == 3 and p[2] == "status":
                    self.status[p[1]] = text.strip() == "online"
                elif len(p) == 4 and p[2:] == ["sim", "state"]:
                    self.sims[p[1]] = json.loads(text) if text.strip() else {}
                elif len(p) == 3 and p[2] in sensor_sim.KINDS:
                    self.values[(p[1], p[2])] = float(text)
                elif len(p) == 4 and p[3] == "state" and text.startswith("{"):
                    self.states[p[2]] = json.loads(text)
            except (ValueError, AttributeError):
                pass                                        # a broken message: the page just shows less

    def rooms(self):
        """-> [{id, name, node, kinds, doorway, now, sim, devices}] in the app's order."""
        out = []
        with self.lock:
            for node, rooms in self.configs.items():
                for rid, rc in rooms.items():
                    kinds = [k for k in ("temp", "hum", "lux") if k in (rc.get("sensors") or [])]
                    kinds += presence_sensors(rc)
                    if not kinds:
                        continue                            # the entrance: nothing to simulate on a node
                    sim = (self.sims.get(node) or {}).get(rid)
                    out.append({
                        "id": rid, "name": rc.get("name") or rid, "node": node, "order": rc.get("order", 99),
                        "online": self.status.get(node, False), "kinds": kinds, "doorway": doorway_room(rc),
                        "windowless": bool(rc.get("windowless")),
                        "confirm_with": (rooms.get(rc.get("confirm_with")) or {}).get("name") or rc.get("confirm_with"),
                        "lux_from": None if "lux" in kinds else next(   # house_state.room_lux: a room without
                            ((r2.get("name") or r2id) for r2id, r2 in rooms.items()    # its own sensor uses another's
                             if "lux" in (r2.get("sensors") or [])), None),
                        "now": {k: self.values.get((rid, k)) for k in kinds},
                        "sim": sim if isinstance(sim, dict) and sim.get("set") else None,
                        "devices": [{"id": d, "name": dc.get("name") or d, "icon": dc.get("icon"),
                                     "v": (self.states.get(d) or {}).get("v"),
                                     "level": (self.states.get(d) or {}).get("level")}
                                    for d, dc in (rc.get("devices") or {}).items()],
                    })
        return sorted(out, key=lambda r: (r["order"], r["id"]))

    def pin_room(self, node, body):
        """Full control: the first choice in a room pins ALL its sensors — what you chose, and the others at the
        value they show now. Otherwise the real radar / FC-51 next to you keeps flickering 1-0-1 and every flicker
        is a new "entry" that switches the light (2026-12-16). "Real" on one sensor (null) still frees it."""
        rid = body["room"]
        rc = self.configs[node][rid]
        with self.lock:
            chosen = ((self.sims.get(node) or {}).get(rid) or {}).get("set") or {}
            now = {k: self.values.get((rid, k)) for k in ("temp", "hum", "lux", "mmwave", "pir")}
        kinds = [k for k in ("temp", "hum", "lux") if k in (rc.get("sensors") or [])] + presence_sensors(rc)
        named = set(body) | ({"mmwave", "pir"} if "presence" in body else set())
        for k in kinds:
            if k not in named and k not in chosen and now.get(k) is not None:
                body[k] = now[k]

    def send(self, body):
        """POST /api/sim: {"node", "room", ...} -> home/<node>/sim. -> error text or None."""
        node = body.pop("node", None)
        with self.lock:
            rooms = self.configs.get(node)
        if rooms is None:
            return f"unknown node {node!r}"
        if body.get("room") and body["room"] not in rooms:
            return f"room {body['room']!r} is not on node {node}"
        if body.get("room") and not body.get("clear"):
            self.pin_room(node, body)
        self.client.publish(f"home/{node}/sim", json.dumps(body), qos=1)
        print(time.strftime("%H:%M:%S"), f"-> home/{node}/sim", json.dumps(body), flush=True)
        return None


def handler_for(house):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self.reply(200, {"rooms": house.rooms(), "ttl": {"default": sensor_sim.DEFAULT_TTL_S,
                                                                "max": sensor_sim.MAX_TTL_S}})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/api/sim":
                return self.reply(404, {"error": "not found"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
            except ValueError:
                return self.reply(400, {"error": "not JSON"})
            if not isinstance(body, dict):
                return self.reply(400, {"error": "not an object"})
            err = house.send(body)
            self.reply(400 if err else 200, {"error": err} if err else {"ok": True})

        def log_message(self, *a):
            pass                                            # quiet: the MQTT lines above say what happened

    return Handler


def lan_address():
    """The Pi's address on the Wi-Fi (for the printed link)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "localhost"
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description="Sensor simulation panel for the real mockup (web page).")
    ap.add_argument("--host", default="localhost", help="MQTT broker")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user")
    ap.add_argument("--password")
    ap.add_argument("--config", help="a /config JSON or docs/seed.json (default: the Pi's retained node configs)")
    ap.add_argument("--bind", default="0.0.0.0", help="web page address (0.0.0.0 = reachable on the Wi-Fi)")
    ap.add_argument("--http-port", type=int, default=8766)
    ap.add_argument("--open", action="store_true", help="open the page in this computer's browser")
    args = ap.parse_args()

    house = House(args)
    time.sleep(1.5)                                         # the retained configs arrive at once
    if not house.configs:
        print("!! no home/<node>/config on the broker yet: is mqtt_ingest running? (the page waits for it)")
    server = ThreadingHTTPServer((args.bind, args.http_port), handler_for(house))
    url = f"http://{lan_address() if args.bind == '0.0.0.0' else args.bind}:{args.http_port}"
    print(f"sensor simulation panel: {url}   (Ctrl+C to stop; running simulations end after their time)")
    if args.open:
        webbrowser.open(url.replace(lan_address(), "localhost"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        house.client.loop_stop()


if __name__ == "__main__":
    main()
