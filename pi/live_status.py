"""
Live status of every part of the house, in the Pi's terminal: is each board powered and connected, does each part
answer, and what does it say now (temperature, light, somebody / nobody ...). The screen refreshes every 2 seconds.
It can stay open next to the services: it listens, asks each board once if its lamps and motors are on (an empty /set,
which changes nothing), and never writes to Firebase. It moves something only when you press t.

Run on the Pi (sudo only to read the hub's MQTT login from /etc/smart-home/mqtt.env):
    cd ~/smart-home
    sudo /opt/smart-home/.venv/bin/python pi/live_status.py
Keys: 1 2 3 = one board only, 0 = everything, t = test the servos (of the board on the screen), q or Ctrl+C = quit (the last screen stays in the terminal, to copy).
    --once        one plain report after 80 s, then quit
    --every 5     refresh every 5 s

Where it comes from: MQTT (the boards over Wi-Fi). A board that is also plugged into the Pi by USB is read there too:
that says why it does not connect, what arrives on the motion and radar pins, and if the RC522 answers.
USB and 5V on VIN never together (firmware/WIRING.md).

What the words mean:
    CONNECTED   the part itself proved it: a reading arrived from it, or it reacted while this screen was open
    NO SIGNAL   its board is online but the part sends nothing: not connected, no power, or broken
    CHECK       something arrives but it looks wrong (always 1, impossible value, a simulation)
    TEST IT     an electric "nothing happens" and a loose wire look the same here: do what the line says to know
    ON / OFF    a lamp or a motor: what its board is doing with it now, said by the board itself (OPEN / LOCKED = the
                door). A lamp cannot answer: ON in green and a dark lamp = its wires or the lamp
    NOT MOVING  the servo test (t) moved it for 6 s and its power meter saw no motor working

The servo test: t moves each fan / washer servo back and forth for 6 s and puts it back as it was. A turning motor
draws current and its INA226 sees that: "MOVED" or "NOT MOVING", and which wire to look at. In normal use a single
move is short (a fraction of a second): it says MOVED when the meter caught it, and nothing when it is not sure.
The door's servo has no meter: only its order is known.
    waiting     nothing heard yet since this screen opened (or since the board came back)
    NO DATA     its board is not connected to the Pi, so nothing can be said about the part

How fresh: a board reads its sensors every 5 s and sends what changed, and repeats an unchanged value every 60 s. So a
change shows within about 7 s, and an unplugged DHT11 / BH1750 / INA226 turns into NO SIGNAL after 75 s at most
(the radar after about 20 s, a whole board after about 15 s).
Needs: pip install "paho-mqtt>=2.0,<3"
"""
import argparse
import json
import os
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from hw_check import LIGHT_ADDR, RANGES, SEED, is_ldr, login, node_i2c, soldered  # noqa: E402

try:
    import paho.mqtt.client as mqtt
except ImportError:
    sys.exit('paho-mqtt is missing: pip install "paho-mqtt>=2.0,<3"')

QUIET_S = 75          # a working part is heard at least every 60 s (HEARTBEAT_MS in the firmware)
METER_QUIET_S = 20    # the main meter speaks every 5 s
REBOOT_NEWS_S = 300   # a board that came back is news for this long
ASK_EVERY_S = 8       # a board that did not say its states is asked again after this long
ASK_TIMES = 3
MOVE_W = 0.03         # one move lifts the 5 s average of the servo's meter by about this (SG90: 0.01-0.06 W at rest)
SHAKE_W = 0.08        # and 6 s of moving by much more than this
SHAKES, SHAKE_S = 14, 0.45
USB_QUIET_S = 25      # the "wires:" line comes every 10 s
CAMERA_PORT = 8091    # pi/camera.py: the ESP32-CAM connects here
SERVICES = ("mosquitto", "smart-home-ingest", "smart-home-commands", "smart-home-automation", "smart-home-security")

OK, BAD, CHECK, TEST, WAIT, OFF = ("CONNECTED", "NO SIGNAL", "CHECK", "TEST IT", "waiting",
                                         "NO DATA")
IS_ON, IS_OFF, IS_OPEN, IS_LOCKED, STUCK = "ON", "OFF", "OPEN", "LOCKED", "NOT MOVING"
ORDER = (OK, IS_ON, IS_OFF, IS_OPEN, IS_LOCKED, BAD, STUCK, CHECK, TEST, WAIT, OFF)
COLOR = {OK: "32", BAD: "1;31", CHECK: "33", TEST: "36", WAIT: "2", OFF: "2",
         IS_ON: "1;32", IS_OFF: "0", IS_OPEN: "1;32", IS_LOCKED: "0", STUCK: "1;31"}
WIFI_WHY = {1: "network not found: wrong name, or 5 GHz only", 4: "wrong Wi-Fi password",
            6: "not joined yet: wrong password?"}
MQTT_WHY = {-2: "the Pi does not answer: is MQTT_HOST in secrets.h its address?", 4: "wrong MQTT password",
            5: "wrong MQTT password or not allowed"}


def clean(text):
    """Text from a wire or the network, safe to print: no control characters (they would move the cursor)."""
    return "".join(c if c.isprintable() else " " for c in str(text)).strip()


def number(text):
    try:
        x = float(json.loads(text)["w"]) if text.lstrip().startswith("{") else float(text)
        return x if x == x and abs(x) != float("inf") else None
    except (ValueError, KeyError, TypeError):
        return None


def as_dict(text):
    try:
        body = json.loads(text)
    except (ValueError, TypeError):
        return {}
    return body if isinstance(body, dict) else {}


class Row:
    def __init__(self, room, part, wire, status, now="", age=None, fix=None):
        self.room, self.part, self.wire, self.status = room, part, wire, status
        self.now, self.age, self.fix = now, age, fix


class House:
    """Everything heard so far. feed() / usb_line() fill it, boards() turns it into rows. No screen and no network in
    here, and the time is always given, so the tests can play a whole evening in a millisecond."""

    def __init__(self, seed, now=0.0):
        self.seed = seed or {}
        self.lock = threading.RLock()
        self.broker_since = None          # connected since; None = no broker now
        self.broker_why = "connecting ..."
        self.value = {}                   # topic -> last payload (also a retained, old one)
        self.live = {}                    # topic -> when it last arrived live
        self.was = {}                     # motion / light topic -> what it did since the board came: see _proof
        self.presses = {}                 # device -> when its wall switch was last flipped
        self.power = {}                   # device -> its last meter readings [(when, W)]
        self.moves = {}                   # device -> {"at", "base", "w"}: its last ordered move, "w" = the meter saw it
        self.tests = {}                   # device -> {"at", "running", "ok", "why", "base", "top"}: the servo test
        self.asked = {}                   # /set topic -> [how often, when]
        self.door = {}                    # "rfid" / "exit_button" -> (when, event)
        self.online_at = {}               # node -> online since (or since this screen opened)
        self.seen_on = set()              # nodes that were online while we watched
        self.reboots = {}                 # node -> when it came back while we watched
        self.pins = {}                    # (node, pin) -> [lowest, highest] % of the USB "wires:" line
        self.node_live = {}               # node -> last time anything came from it
        self.usb = {}                     # port -> {"node", "at", "why", "wires", "rc522", "i2c", "boots"}
        self.system = {}                  # service -> active / failed ..., "camera" -> ...
        self.started = now

    # ------------------------------------------------ what should exist
    def nodes(self):
        """{node: {room id: room}} from the Pi's retained home/<node>/config, else docs/seed.json."""
        out = {}
        for topic, body in self.value.items():
            m = re.fullmatch(r"home/([^/]+)/config", topic)
            if m:
                cfg = as_dict(body)
                rooms = (cfg.get("config") if isinstance(cfg.get("config"), dict) else cfg).get("rooms")
                if isinstance(rooms, dict):
                    out[m.group(1)] = {r: c for r, c in rooms.items() if isinstance(c, dict)}
        if not out:
            for rid, rc in (self.seed.get("rooms") or {}).items():
                if rc.get("node"):
                    out.setdefault(rc["node"], {})[rid] = rc
        order = ["living", "bedroom", "door"]
        return dict(sorted(out.items(), key=lambda kv: (order.index(kv[0]) if kv[0] in order else 9, kv[0])))

    def has_config(self):
        return any(re.fullmatch(r"home/[^/]+/config", t) for t in self.value)

    def node_of(self, topic):
        part = topic.split("/")[1] if topic.count("/") else ""
        nodes = self.nodes()
        for node, rooms in nodes.items():
            if part in rooms:
                return node
        if part == "hub":
            return self.meter_node()
        return part if part in nodes else None

    def meter_node(self):
        return next((n for n in (self.seed.get("nodes") or {}) if "0x44" in node_i2c(self.seed, n)), "living")

    # ------------------------------------------------ what arrives
    def broker(self, up, why="", now=0.0):
        with self.lock:
            if up:
                self.broker_since = now
                for node in list(self.online_at):       # nothing was heard meanwhile: start waiting again
                    self.online_at[node] = now
            else:
                self.broker_since = None
            self.broker_why = clean(why)

    def feed(self, topic, payload, retained, now):
        with self.lock:
            before = self.value.get(topic)
            self.value[topic] = payload
            m = re.fullmatch(r"home/([^/]+)/status", topic)
            if m:
                self._status(m.group(1), payload, retained, before, now)
                return
            if topic.endswith(("/config", "/set", "/sim", "/open")):      # the Pi's own words, not a board's
                return
            if retained:
                return
            self.live[topic] = now
            node = self.node_of(topic)
            if node:
                self.node_live[node] = now
            kind = topic.rsplit("/", 1)[-1]
            if kind in ("pir", "lux"):
                self._proof(topic, kind, payload, now)
            elif kind == "power" and topic.count("/") == 3:
                self._power(topic.split("/")[2], number(payload), now)
            elif kind == "state" and topic.count("/") == 3:
                self._moved(topic.split("/")[2], as_dict(before), as_dict(payload), now)
                if as_dict(payload).get("src") == "button":
                    self.presses[topic.split("/")[2]] = now
            elif topic == "home/door/event":
                ev = as_dict(payload)
                if isinstance(ev.get("type"), str):
                    self.door[ev["type"]] = (now, ev)

    def _moved(self, dev, old, new, now):
        """A servo got another angle: from now on its meter should see the motor work."""
        if "v" not in old or (self.tests.get(dev) or {}).get("running"):
            return
        angle = [(x.get("level", 100) if x.get("v") else 0) for x in (old, new)]
        if angle[0] != angle[1]:
            rest = [w for t, w in self.power.get(dev, []) if now - t < 400]
            self.moves[dev] = {"at": now, "base": max(rest) if rest else None, "w": None}

    def _power(self, dev, w, now):
        if w is None:
            return
        move = self.moves.get(dev)
        if move and move["w"] is None and move["base"] is not None and now - move["at"] <= 11 and w >= move["base"] + MOVE_W:
            move["w"] = w                                   # not kept below: that is what it draws at rest
            return
        self.power[dev] = (self.power.get(dev, []) + [(now, w)])[-12:]

    def outputs(self):
        """-> [(node, room, device, its config)]: everything a room board switches (not the door's lock)."""
        return [(node, rid, dev, cfg) for node, rooms in self.nodes().items() for rid, rc in rooms.items()
                for dev, cfg in (rc.get("devices") or {}).items()
                if isinstance(cfg, dict) and (cfg.get("caps") or {}).get("power") == "write"
                and not isinstance((cfg.get("caps") or {}).get("lock"), dict)]

    def servos(self, node=None):
        """The servos that can be tested: with their own meter, on a board that is online and told us their state."""
        with self.lock:
            return [(n, rid, dev, cfg) for n, rid, dev, cfg in self.outputs() if node in (None, n) and self.is_on(n)
                    and (cfg.get("hw") or {}).get("out") == "servo" and (cfg.get("hw") or {}).get("ina")
                    and self.state(n, rid, dev)]

    def state(self, node, rid, dev):
        """What the board said about a device since it came (an older answer may be wrong by now), or {}."""
        topic = f"home/{rid}/{dev}/state"
        since = max(self.online_at.get(node, 0), self.broker_since or 0)
        return as_dict(self.value.get(topic)) if self.is_on(node) and self.live.get(topic, -1) >= since else {}

    def to_ask(self, now):
        """-> /set topics to send an empty {} to: the board changes nothing and answers with the device's state."""
        with self.lock:
            out = []
            for node, rid, dev, _ in self.outputs():
                topic = f"home/{rid}/{dev}/set"
                if not self.is_on(node) or self.state(node, rid, dev):
                    self.asked.pop(topic, None)
                    continue
                n, at = self.asked.get(topic, (0, self.online_at.get(node, now) - ASK_EVERY_S + 2))
                if n < ASK_TIMES and now - at >= ASK_EVERY_S:
                    self.asked[topic] = (n + 1, now)
                    out.append(topic)
            return out

    def _status(self, node, payload, retained, before, now):
        if payload == "online":
            if not retained:
                if node in self.seen_on:                 # not the first switch-on
                    self.reboots.setdefault(node, []).append(now)
                self.node_live[node] = now
            self.seen_on.add(node)
            if not retained or node not in self.online_at:
                self.online_at[node] = now
                for topic in [t for t in self.was if self.node_of(t) == node]:
                    del self.was[topic]                  # its first 0 after a boot proves nothing
        else:
            self.online_at.pop(node, None)

    def _proof(self, topic, kind, payload, now):
        """A motion sensor proves itself by 1 -> 0: an empty pin or a stuck one never goes back. A light sensor by a
        clear change (cover it)."""
        if kind in self._sim(self.node_of(topic), topic.split("/")[1]):
            self.was.pop(topic, None)                    # a chosen value proves nothing about the sensor
            return
        w = self.was.setdefault(topic, {"last": None, "since": now, "ok": False, "lo": None, "hi": None})
        if kind == "pir":
            if payload != w["last"]:
                w["ok"] = w["ok"] or (w["last"] == "1" and payload == "0")
                w["last"], w["since"] = payload, now
            return
        x = number(payload)
        if x is not None:
            w["lo"] = x if w["lo"] is None else min(w["lo"], x)
            w["hi"] = x if w["hi"] is None else max(w["hi"], x)
            w["ok"] = w["hi"] - w["lo"] >= 30 and w["hi"] >= 1.5 * w["lo"]

    # ------------------------------------------------ a board on a USB cable (its Serial text)
    def usb_open(self, port):
        with self.lock:
            self.usb[port] = {"node": None, "at": None, "why": None, "wires": None, "rc522": None, "i2c": None,
                              "boots": 0}

    def usb_close(self, port):
        with self.lock:
            self.usb.pop(port, None)

    def usb_line(self, port, line, now):
        with self.lock:
            u = self.usb.get(port)
            if u is None or not line.strip():
                return
            u["at"] = now
            m = re.search(r"=== room node (\w+) ===", line)
            name = m.group(1) if m else "camera" if "=== front door camera ===" in line \
                else "door" if "=== front door ===" in line else None
            if name:
                u.update(node=name, why=None, wires=None, rc522=None, i2c=None, boots=u["boots"] + 1)
                self.pins = {k: v for k, v in self.pins.items() if k[0] != name}
                return
            m = re.search(r"MQTT connected as (\w+)", line)
            if m:
                u.update(node=m.group(1), why=None)
                return
            m = re.match(r"(?:->|\(offline, not sent\)) (home/\S+)", line)
            if m and not u["node"]:
                u["node"] = self.node_of(m.group(1))
            m = re.search(r"(?:WiFi: not connected|looking for the Wi-Fi) \(status (\d+)\)", line)
            if m:
                u["why"] = f"Wi-Fi: {WIFI_WHY.get(int(m.group(1)), 'not connected')} (status {m.group(1)})"
            m = re.search(r"MQTT failed rc=(-?\d+)", line)
            if m:
                u["why"] = f"{MQTT_WHY.get(int(m.group(1)), 'the Pi was not reached')} (rc={m.group(1)})"
            if re.search(r"the Pi (does not answer|refused)|camera not found|is CAM_KEY empty", line):
                u["why"] = clean(line).lstrip("! ")
            if "connected to the Pi" in line:
                u["why"] = None
            m = re.search(r"I2C found:(.*)", line)
            if m:
                u["i2c"] = [a.lower() for a in re.findall(r"0x[0-9A-Fa-f]{2}", m.group(1))]
            if "RC522:" in line:
                u["rc522"] = "NO ANSWER" not in line
                u["node"] = u["node"] or "door"
            if line.startswith("wires:"):
                pins = {int(p): int(pc) for p, pc in re.findall(r"D(\d+) (\d+)% \(", line)}
                m = re.search(r"radar (\d+) bytes, (\d+) frames", line)
                u["wires"] = {"at": now, "pins": pins, "radar": (int(m.group(1)), int(m.group(2))) if m else None}
                for p, pc in pins.items() if u["node"] else ():
                    lo, hi = self.pins.get((u["node"], p), (pc, pc))
                    self.pins[u["node"], p] = (min(lo, pc), max(hi, pc))

    def usb_of(self, node):
        return next((u for u in self.usb.values() if u["node"] == node), None)

    def wires(self, node, now):
        w = (self.usb_of(node) or {}).get("wires")
        return w if w and now - w["at"] <= USB_QUIET_S else None

    # ------------------------------------------------ the verdicts
    def boards(self, now):
        """-> [(node, title, level, text, [Row])], the door camera and the main meter with the board they belong to."""
        with self.lock:
            out = []
            for node, rooms in self.nodes().items():
                level, text = self._board(node, now)
                rows = []
                for rid, rc in rooms.items():
                    if any(isinstance((d.get("caps") or {}).get("lock"), dict)
                           for d in (rc.get("devices") or {}).values()):
                        rows += self._door(node, rid, rc, now)
                    else:
                        rows += self._room(node, rid, rc, now)
                if node == self.meter_node():
                    rows.append(self._meter(node, now))
                title = f"{node.upper()} BOARD (ESP32)"
                i2c = [r for r in rows if "D21/D22" in r.wire]
                if len(i2c) > 1 and all(r.status == BAD for r in i2c):
                    for r in i2c[1:]:
                        r.fix = None
                    i2c[0].fix = ("ALL the I2C parts are silent = one fault: SDA on D21, SCL on D22, their 3V3 and GND, "
                                  "or one part blocks the line (unplug them, plug back one by one)")
                out.append((node, title, level, text, rows))
            return out

    def is_on(self, node):
        return self.broker_since is not None and self.value.get(f"home/{node}/status") == "online"

    def _board(self, node, now):
        u = self.usb_of(node)
        fresh = u and u["at"] is not None and now - u["at"] <= USB_QUIET_S
        if self.broker_since is None:
            if fresh:
                return CHECK, "POWERED (USB cable) - the Pi's MQTT is down"
            return WAIT, "unknown: this screen has no MQTT connection"
        status = self.value.get(f"home/{node}/status")
        if status == "online":
            n = sum(now - t < REBOOT_NEWS_S for t in self.reboots.get(node, []))
            if n:
                return CHECK, (f"POWERED, ONLINE - but it came back {n} time{'s' if n > 1 else ''} in the last 5 min: "
                               "weak 5V, a loose wire, or its reset button")
            heard = max(self.node_live.get(node, 0), self.online_at.get(node, now))
            if now - heard > QUIET_S:
                return CHECK, f"online, but silent for {int(now - heard)} s: does it know its rooms (/config)?"
            return OK, "POWERED, ONLINE"
        if fresh:
            return BAD, "POWERED (USB cable) but NOT CONNECTED - " + (u["why"] or "still connecting")
        if status == "offline":
            return BAD, "OFFLINE - no power, or lost the Wi-Fi (is its red lamp on?)"
        return BAD, "NEVER CONNECTED - no power, or wrong Wi-Fi / Pi address / password in its secrets.h"

    def _heard(self, node, topic, now, quiet=QUIET_S):
        """-> (status, age): OK = live and recent, BAD = silent too long, WAIT = too early to say, OFF."""
        if not self.is_on(node):
            return OFF, None
        since = max(self.online_at.get(node, now), self.broker_since or now, self.started)
        at = self.live.get(topic)
        if at is not None and at >= since - 1 and now - at <= quiet:
            return OK, now - at
        if now - max(since, at or 0) > quiet:
            return BAD, now - at if at is not None else None
        return WAIT, None

    def _sim(self, node, rid):
        body = as_dict(self.value.get(f"home/{node}/sim/state")).get(rid)
        chosen = body.get("set") if isinstance(body, dict) else None
        return chosen if isinstance(chosen, dict) else {}

    def _room(self, node, rid, rc, now):
        name = clean(rc.get("name") or rid)
        hw = " ".join(str(h) for h in rc.get("hardware") or []).lower()
        sensors, sim, rows = rc.get("sensors") or [], self._sim(node, rid), []
        base = f"home/{rid}/"

        def add(part, wire, status, text="", age=None, fix=None, kinds=()):
            if status != OFF and any(k in sim for k in kinds):
                status, fix = CHECK, "a simulated value, not the sensor's: pi/sim_panel.py -> Back to real sensors"
            rows.append(Row(name, part, wire, status, text, age, fix))

        if "temp" in sensors or "hum" in sensors:
            kinds = [k for k in ("temp", "hum") if k in sensors]
            got = [(k, *self._heard(node, base + k, now), number(self.value.get(base + k, ""))) for k in kinds]
            status = next((s for s in (OFF, BAD, WAIT) if any(g[1] == s for g in got)), OK)
            unit = {"temp": "°C", "hum": "% humidity"}
            text = "   ".join(f"{x:g} {unit[k]}" for k, _, _, x in got if x is not None)
            ages = [g[2] for g in got if g[2] is not None]
            fix = "DHT11: signal on D4, its + on 3V3, GND" if status == BAD else None
            if status == OK and any(x is None or not RANGES[k][0] <= x <= RANGES[k][1] for k, _, _, x in got):
                status, fix = CHECK, "an impossible value: a bad wire or a broken sensor"
            add("Temperature DHT11", "D4", status, self._old(status, text), min(ages) if ages and status != WAIT else None, fix, kinds)

        if "lux" in sensors:
            topic, ldr = base + "lux", is_ldr(hw)
            status, age = self._heard(node, topic, now)
            x = number(self.value.get(topic, ""))
            text = f"{x:g} lux" if x is not None else ""
            chip = next((n for n in LIGHT_ADDR if n in hw), None)
            wire = "D35" if ldr else f"D21/D22 {LIGHT_ADDR.get(chip, '')}".strip()
            fix = None
            if status == BAD:
                fix = "LDR module: AO on D35, + on 3V3, GND" if ldr else f"{(chip or 'light sensor').upper()}: SDA D21, SCL D22, + on 3V3, GND"
            elif status == OK and ldr and not (self.was.get(topic) or {}).get("ok"):
                status, text = TEST, f"{text} - cover it, then light it"
                if x == 0 or (x or 0) >= 70000:
                    status, fix = CHECK, "stuck at the end of its scale: is AO really on D35? (or total darkness / a lamp on it)"
            add("Light LDR" if ldr else f"Light {(chip or 'sensor').upper()}", wire, status, self._old(status, text), age, fix, ["lux"])

        radar = "occ" in sensors and "mmwave" in hw
        if radar:
            topic = base + "mmwave"
            status, age = self._heard(node, topic, now)
            v, w = self.value.get(topic), self.wires(node, now)
            text = {"1": "SOMEBODY", "0": "nobody"}.get(v, "")
            if status == OK and v not in ("0", "1") or w and w["radar"] and not w["radar"][1]:
                status, text = BAD, ""
            fix = None
            if status == BAD:
                fix = "radar: its TX on D16, its RX on D17, + on 5V, GND"
                if w and w["radar"] and w["radar"][0]:
                    fix = "the radar sends, but nothing readable: a bad TX wire or GND, or a wrong baud rate"
            add("Radar LD2410C", "D16/D17", status, self._old(status, text), age, fix, ["mmwave"])
        if "occ" in sensors and any(k in hw for k in ("fc-51", "pir", "ld2410")):
            add("Motion FC-51" + (" + radar" if radar else ""), "D18" if radar else "D34",
                *self._motion(node, base + "pir", 18 if radar else 34, now, radar), kinds=["pir"])

        for dev, cfg in (rc.get("devices") or {}).items():
            rows += self._device(node, rid, name, dev, cfg, now)
        return rows

    def _old(self, status, text):
        """A value nobody confirms now is only its last known one."""
        return f"(last: {text})" if text and status in (BAD, WAIT, OFF) else text

    def _motion(self, node, topic, pin, now, radar=False):
        """-> status, text, age, fix of an FC-51. An empty pin and "somebody" look the same, so it must prove itself:
        seen both ways on its pin (USB), or 1 then 0. In a radar room the board mixes the radar's movement into this
        reading, so there only the pin itself (USB) can prove the FC-51."""
        status, age = self._heard(node, topic, now)
        v, w = self.value.get(topic), self.was.get(topic) or {}
        text = {"1": "SOMEBODY", "0": "nobody"}.get(v, "")
        if status != OK:
            fix = "the board does not send it: old /config? sudo systemctl restart smart-home.target" if status == BAD else None
            return status, self._old(status, text), age, fix
        wire = self.wires(node, now)
        pc = wire["pins"].get(pin) if wire else None
        lo, hi = self.pins.get((node, pin), (0, 0))
        if pc is not None:
            text += f" (pin {pc} %)"
        if (lo < 100 and hi > 0) or (w.get("ok") and not radar):
            return OK, text, age, None
        if pc == 100 or (not radar and pc is None and v == "1" and now - w.get("since", now) > QUIET_S):
            return CHECK, text + " all the time", age, (f"nobody in front of it? then OUT is not on D{pin}, it has no "
                                                        "3V3, or it is too sensitive (turn its screw until its lamp goes off)")
        if radar and pc is None:
            return TEST, text + " (radar or FC-51)", age, "FC-51 alone: wave at it and look at its own small lamp, or plug this board's USB into the Pi"
        return TEST, text + (" - now go away, 30 s" if v == "1" else " - wave a hand at it"), age, None

    def _device(self, node, rid, name, dev, cfg, now):
        caps, hw, rows = cfg.get("caps") or {}, cfg.get("hw") or {}, []
        label, on = clean(cfg.get("name") or dev), self.is_on(node)
        label = "Light" if label == "Lights" else label
        state = self.state(node, rid, dev)
        power, v = number(self.value.get(f"home/{rid}/{dev}/power", "")), state.get("v")
        measured = bool(hw.get("ina")) and (caps.get("energy") == "ina" or caps.get("power") == "read")
        servo = hw.get("out") == "servo"
        if caps.get("power") == "write":
            n = self.asked.get(f"home/{rid}/{dev}/set", (0, 0))
            fix = None
            if not on:
                status, text = OFF, ""
            elif v is None and n[0] >= ASK_TIMES and now - n[1] > ASK_EVERY_S:
                status, text = CHECK, "the board does not answer about it"
                fix = "it has an old /config without this device? sudo systemctl restart smart-home.target"
            elif v is None:
                status, text = WAIT, "asking the board ..."
            else:
                status = IS_ON if v else IS_OFF
                text = f"level {state['level']} %" if v and state.get("level") is not None else ""
                if servo and measured:
                    status, text, fix = self._servo(dev, hw, status, text, now)
            rows.append(Row(name, f"{label} {'servo' if servo else 'LED'}", f"D{hw.get('pin', '?')}", status, text, None, fix))
        if measured:
            status, age = self._heard(node, f"home/{rid}/{dev}/power", now)
            addr = soldered(hw["ina"])
            text = f"{power:g} W" if power is not None else ""
            proved = (self.tests.get(dev) or {}).get("ok") or (self.moves.get(dev) or {}).get("w") is not None
            if status == OK and servo and not proved and power is not None and power < 0.005:
                text += " - the servo draws nothing: is its red wire on this meter's IN-?"
            rows.append(Row(name, f"{label} meter INA226", f"D21/D22 {addr}", status, self._old(status, text), age,
                            f"INA226 {addr}: SDA D21, SCL D22, + on 3V3, GND, and its address solder" if status == BAD else None))
        if (cfg.get("control") or {}).get("button") and hw.get("button") is not None:
            at = self.presses.get(dev)
            rows.append(Row(name, f"{label} wall switch", f"D{hw['button']}", OFF if not on else OK if at else TEST,
                            "" if not on else "it works" if at else "flip it", now - at if on and at else None))
        return rows

    def _servo(self, dev, hw, status, text, now):
        """-> status, text, fix: did it really move? Its own meter says so."""
        def say(more):
            return f"{text} - {more}" if text else more

        t, move = self.tests.get(dev), self.moves.get(dev)
        if t and t["running"]:
            return status, "TESTING: it should turn back and forth now", None
        if move and (not t or move["at"] > t["at"]):
            if move["w"] is not None:
                return status, say(f"MOVED {ago(now - move['at'])} ago ({move['base']:g} -> {move['w']:g} W)"), None
            if now - move["at"] <= 11:
                return status, say("moving? the meter tells in a few seconds"), None
            if not t or t["ok"] is None:
                return status, say("too short for its meter to see: press t to test it"), None
        if not t:
            return status, say("press t to test if it moves"), None
        seen = f"test {ago(now - t['at'])} ago"
        if t["ok"]:
            return status, say(f"MOVED ({seen}: {t['base']:g} -> {t['top']:g} W)"), None
        if t["ok"] is None:
            return status, say(f"{seen}: {t['why']}"), None
        fix = (f"it has 5V but does not turn: its orange wire on D{hw.get('pin', '?')}, its brown on GND, or it is blocked / broken"
               if t["top"] >= 0.01 else "no current at all: its red wire on the meter's IN-, its brown on GND, 5V on IN+")
        return STUCK, f"ordered {status} ({seen}: {t['base']:g} -> {t['top']:g} W)", fix

    def _door(self, node, rid, rc, now):
        name, on, u = clean(rc.get("name") or rid), self.is_on(node), self.usb_of(node)
        rows = []
        at, ev = self.door.get("rfid", (None, {}))
        text = "" if at is None else f"card {clean(ev.get('card', '?'))}: known" if ev.get("ok") else "unknown card"
        reader = u["rc522"] if u and u["at"] is not None and now - u["at"] < 3600 else None
        status, fix = (OFF if not on else OK if at else TEST), None
        if reader is False:
            status, text, fix = BAD, "", "RC522: SDA 5, SCK 18, MOSI 23, MISO 19, RST 22, + on 3V3 (never 5V), GND"
        elif reader and not at:
            status, text = OK, "it answers - hold a card on it"
        elif status == TEST:
            text = "hold a card on it"
        rows.append(Row(name, "Card reader RC522", "D5 18 23 19 22", status, text, now - at if on and at else None, fix))
        for dev, cfg in (rc.get("devices") or {}).items():
            if not isinstance((cfg.get("caps") or {}).get("lock"), dict):
                continue
            v = self.state(node, rid, dev).get("v")
            quiet = float(number(str(cfg["caps"]["lock"].get("open_s"))) or 10) + 5
            if v is None and on and now - max(self.online_at.get(node, now), self.broker_since) > quiet:
                v = 0                                       # it closes by itself after open_s: open would have ended by now
            status = OFF if not on else WAIT if v is None else IS_OPEN if v else IS_LOCKED
            rows.append(Row(name, "Lock servo SG90", f"D{(cfg.get('hw') or {}).get('pin', 25)}", status,
                            "" if v is None or not on else "ordered by the board; no meter on it: look if it turned"))
        at = self.door.get("exit_button", (None,))[0]
        rows.append(Row(name, "Exit button", "D33", OFF if not on else OK if at else TEST,
                        "" if not on else "it works" if at else "press it (it opens the door)", now - at if on and at else None))
        status, text, age, fix = self._motion(node, f"home/{rid}/pir", 34, now)
        rows.append(Row(name, "Motion FC-51 outside", "D34", status, text, age, fix))
        rows.append(self._camera(name, now))
        return rows

    def _camera(self, name, now):
        cam, u = self.system.get("camera"), self.usb_of("camera")
        why = u["why"] if u else None
        if cam == "connected":
            return Row(name, "Camera ESP32-CAM", "Wi-Fi", OK, "connected to the Pi")
        if cam == "none":
            return Row(name, "Camera ESP32-CAM", "Wi-Fi", BAD, "not connected", None,
                       why or "5V and GND on it? HUB_HOST and CAM_KEY in its secrets.h? (its small red lamp blinks)")
        if cam == "closed":
            return Row(name, "Camera ESP32-CAM", "Wi-Fi", CHECK, "the Pi does not listen", None,
                       "smart-home-security is not running: sudo systemctl restart smart-home.target")
        return Row(name, "Camera ESP32-CAM", "Wi-Fi", WAIT, "only seen on the Pi")

    def _meter(self, node, now):
        status, age = self._heard(node, "home/hub/power", now, METER_QUIET_S)
        w = number(self.value.get("home/hub/power", ""))
        text, fix = (f"{w:g} W" if w is not None else ""), None
        if status == BAD:
            fix = ("INA226 0x45 (A0 soldered) on this board's D21/D22, + on 3V3. Its address is there but nothing "
                   "comes? sudo bash pi/deploy/install.sh")
        elif status == OK and (w or 0) < 0.3:
            status, fix = CHECK, "almost nothing passes through it: boards on USB power, or its IN+ / IN- / VBS wires"
        return Row("Whole house", "MAIN METER INA226", "D21/D22 0x45", status, self._old(status, text), age, fix)


# ------------------------------------------------------------------ the Pi itself
def camera_link(paths=("/proc/net/tcp", "/proc/net/tcp6")):
    """Is a camera connected to pi/camera.py now? "connected" / "none" / "closed" (nobody listens), None = not Linux."""
    states, read = set(), False
    for path in paths:
        try:
            lines = Path(path).read_text().splitlines()[1:]
        except OSError:
            continue
        read = True
        for line in lines:
            f = line.split()
            if len(f) > 3 and f[1].rsplit(":", 1)[-1] == f"{CAMERA_PORT:04X}":
                states.add(f[3])
    if not read:
        return None
    return "connected" if "01" in states else "none" if "0A" in states else "closed"


def services():
    try:
        out = subprocess.run(["systemctl", "is-active", *SERVICES], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(zip(SERVICES, out)) if len(out) == len(SERVICES) else {}


class PiWatch(threading.Thread):
    def __init__(self, house, stop):
        super().__init__(daemon=True)
        self.house, self.stop = house, stop

    def run(self):
        while not self.stop.is_set():
            found = {**services(), "camera": camera_link()}
            with self.house.lock:
                self.house.system = found
            self.stop.wait(3)


class Asker(threading.Thread):
    """Asks the boards for the state of their lamps and motors when this screen opens (they say it only on a change)."""

    def __init__(self, house, client, stop):
        super().__init__(daemon=True)
        self.house, self.client, self.stop = house, client, stop

    def run(self):
        while not self.stop.wait(1):
            for topic in self.house.to_ask(time.monotonic()):
                self.client.publish(topic, "{}", qos=1)


def test_servo(house, publish, node, rid, dev, cfg, stop, clock=time.monotonic):
    """Move one servo back and forth, see what its meter says, put it back. src "test" = not a person: the AI and the
    rules do not take it for manual control."""
    steps = (((cfg.get("caps") or {}).get("level") or {}).get("steps")) or []
    topic = f"home/{rid}/{dev}/set"
    with house.lock:
        before, t0 = house.state(node, rid, dev), clock()
        rest = [w for _, w in house.power.get(dev, [])[-3:]]
        test = {"at": t0, "running": True, "ok": None, "why": "stopped", "base": min(rest) if rest else 0.0, "top": 0.0}
        house.tests[dev] = test
    if not before:
        test.update(running=False, why="its state is not known yet")
        return
    back = {"v": int(bool(before.get("v"))), "src": "test"}
    if steps:                                               # never used yet: the middle one, as the board would choose
        back["level"] = before["level"] if before.get("level") is not None else steps[len(steps) // 2]
    try:
        for i in range(SHAKES):
            body = {"v": (i + 1) % 2, "src": "test"}
            if steps and body["v"]:
                body["level"] = max(steps)
            publish(topic, json.dumps(body))
            if stop.wait(SHAKE_S):
                return
        end = clock() + 6                                   # the board reads the meter every 5 s
        while clock() < end and not stop.wait(0.25):
            pass
    finally:
        publish(topic, json.dumps(back))
        with house.lock:
            seen = [w for t, w in house.power.get(dev, []) if t > t0 + 0.5]
            answered = house.live.get(f"home/{rid}/{dev}/state", 0) > t0
            house.power[dev] = [x for x in house.power.get(dev, []) if x[0] <= t0]
            test["running"], test["at"] = False, clock()
            if stop.is_set():
                pass
            elif not answered or not house.is_on(node):
                test["why"] = "the board did not answer"
            elif not seen:
                test["why"] = "no reading from its meter, so nobody knows"
            else:
                test["top"] = max(seen)
                test["ok"] = test["top"] >= test["base"] + SHAKE_W


class ServoTest(threading.Thread):
    """All the servos of one board (or of the house), one after the other: two at once would pull the 5V down."""

    def __init__(self, house, client, stop, node=None):
        super().__init__(daemon=True)
        self.house, self.client, self.stop, self.node = house, client, stop, node

    def run(self):
        for servo in self.house.servos(self.node):
            if self.stop.is_set():
                return
            test_servo(self.house, lambda t, body: self.client.publish(t, body, qos=1), *servo, self.stop)


# ------------------------------------------------------------------ boards on a USB cable (Linux only, no pyserial needed)
class UsbWatch(threading.Thread):
    """Reads /dev/ttyUSB* and /dev/ttyACM* (115200). Only reads: nothing is ever written to a board."""

    def __init__(self, house, stop, patterns=("ttyUSB*", "ttyACM*"), folder="/dev"):
        super().__init__(daemon=True)
        self.house, self.stop, self.patterns, self.folder = house, stop, patterns, Path(folder)
        self.open, self.rest, self.errors = {}, {}, {}      # port -> fd / unfinished line / why it cannot be read

    def run(self):
        try:
            import fcntl
            import termios
            import tty
        except ImportError:
            return                                          # Windows
        while not self.stop.is_set():
            ports = {str(p) for pat in self.patterns for p in self.folder.glob(pat)}
            self.errors = {p: e for p, e in self.errors.items() if p in ports}
            for port in ports - set(self.open):
                try:
                    fd = os.open(port, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
                except OSError as e:
                    self.errors[port] = e.strerror
                    continue
                try:
                    tty.setraw(fd)
                    a = termios.tcgetattr(fd)
                    a[2] = (a[2] | termios.CLOCAL | termios.CREAD) & ~termios.HUPCL
                    a[4] = a[5] = termios.B115200
                    termios.tcsetattr(fd, termios.TCSANOW, a)
                    try:                                    # both lines released together = "run" (else some boards,
                        fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("I", termios.TIOCM_DTR | termios.TIOCM_RTS))
                    except OSError:                         # like the camera's USB base, stay in reset)
                        pass
                except (OSError, termios.error) as e:
                    os.close(fd)
                    self.errors[port] = str(e)
                    continue
                self.errors.pop(port, None)
                self.open[port], self.rest[port] = fd, b""
                self.house.usb_open(port)
            for port in set(self.open) - ports:
                self._close(port)
            self._read(time.monotonic() + 1)
        for port in list(self.open):
            self._close(port)

    def _close(self, port):
        try:
            os.close(self.open.pop(port))
        except OSError:
            pass
        self.rest.pop(port, None)
        self.house.usb_close(port)

    def _read(self, until):
        while not self.stop.is_set():
            left = until - time.monotonic()
            if left <= 0:
                return
            if not self.open:
                self.stop.wait(left)
                return
            ready, _, _ = select.select(list(self.open.values()), [], [], min(left, 0.5))
            for port in [p for p, fd in self.open.items() if fd in ready]:
                try:
                    data = os.read(self.open[port], 4096)
                except BlockingIOError:
                    continue
                except OSError:
                    data = b""
                if not data:                                # unplugged
                    self._close(port)
                    self.stop.wait(0.2)
                    continue
                *lines, rest = (self.rest[port] + data).split(b"\n")
                self.rest[port] = rest[-2000:]
                for line in lines:
                    self.house.usb_line(port, line.decode("utf-8", "replace").rstrip("\r"), time.monotonic())


# ------------------------------------------------------------------ MQTT
def connect(house, args):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"live-status-{os.getpid()}")
    user, password = login(args)
    if user:
        c.username_pw_set(user, password)

    def on_connect(client, userdata, flags, reason, properties):
        if reason.is_failure:
            house.broker(False, f"login refused ({reason})", time.monotonic())
        else:
            house.broker(True, "", time.monotonic())
            client.subscribe("home/#", qos=1)

    def on_disconnect(client, userdata, flags, reason, properties):
        with house.lock:                                    # a refused login says why; the hang-up after it does not
            why = house.broker_why if house.broker_since is None and house.broker_why else "connection lost, trying again"
        house.broker(False, why, time.monotonic())

    def on_connect_fail(client, userdata):
        house.broker(False, f"Mosquitto does not answer at {args.host}:{args.port} (sudo systemctl restart mosquitto)",
                     time.monotonic())

    def on_message(client, userdata, msg):
        try:                                                # one strange message must not end the listening
            house.feed(msg.topic, msg.payload.decode("utf-8", "replace"), bool(msg.retain), time.monotonic())
        except Exception as e:  # noqa: BLE001
            house.last_error = clean(f"{msg.topic}: {type(e).__name__}: {e}")

    c.on_connect, c.on_disconnect, c.on_connect_fail, c.on_message = on_connect, on_disconnect, on_connect_fail, on_message
    c.reconnect_delay_set(1, 5)
    c.connect_async(args.host, args.port, keepalive=30)
    c.loop_start()
    return c


# ------------------------------------------------------------------ the screen
def cell(text, width):
    text = clean(text)
    return (text if len(text) <= width else text[:width - 1] + "~").ljust(width)


def ago(s):
    return "" if s is None else f"{int(s)} s" if s < 100 else f"{int(s // 60)} min" if s < 6000 else f"{int(s // 3600)} h"


def draw(house, now, only=None, usb_errors=None, width=120):
    """-> [(kind, line)], number of boards. A line is a list of (text, colour or None); see fit() for the kinds."""
    lines, count = [], {}
    boards = house.boards(now)
    with house.lock:
        system, broker_up, why = dict(house.system), house.broker_since is not None, house.broker_why
        usb = {p: dict(u) for p, u in house.usb.items()}
        seed_only, error = broker_up and not house.has_config(), getattr(house, "last_error", None)
    for i, (node, title, level, text, rows) in enumerate(boards, 1):
        for r in rows:
            count[r.status] = count.get(r.status, 0) + 1
        if only and only != i:
            continue
        lines.append(("gap", []))
        lines.append(("row", [(f"[{i}] {title}  ", "1"), (text, COLOR[level])]))
        room = None
        for r in rows:
            wire = [(cell(r.wire, 15), "2")] if width >= 95 else []
            left = 57 + 15 * len(wire)
            now_color = COLOR[r.status] if r.status in (BAD, CHECK, STUCK) else None
            says = textwrap.wrap(clean(r.now), max(20, width - left - 1)) or [""]
            lines.append(("row", [("  " + cell(r.room if r.room != room else "", 12), "2"), (cell(r.part, 24), None), *wire,
                                  (cell(r.status, 11), COLOR[r.status]), (f"{ago(r.age):>6}  ", "2"), (says[0], now_color)]))
            lines += [("fix", [(" " * left, None), (more, now_color)]) for more in says[1:]]
            room = r.room
            if r.fix:
                for j, part in enumerate(textwrap.wrap(r.fix, max(30, width - 19))):
                    lines.append(("fix", [("               -> " if j == 0 else " " * 18, "2"), (part, "33")]))
    top = [("row", [("SMART HOME - LIVE STATUS   ", "1"), (time.strftime("%Y-%m-%d %H:%M:%S"), None)])]
    pi = [("Raspberry Pi: ", "1"), ("MQTT ", None), ("connected" if broker_up else f"NOT CONNECTED - {why}", "32" if broker_up else "1;31")]
    for s in SERVICES[1:]:
        if s in system:
            pi += [(f"   {s.removeprefix('smart-home-')} ", None), (system[s], "32" if system[s] == "active" else "1;31")]
    top.append(("row", pi))
    top.append(("row", [("Parts: ", "1")] + [(f"{count[s]} {s}   ", COLOR[s]) for s in ORDER if count.get(s)]))
    if seed_only:
        top.append(("row", [("No /config from the Pi (is smart-home-ingest running?): the list is from docs/seed.json", "33")]))
    names = ", ".join(f"{p.rsplit('/', 1)[-1]} = {u['node'] or '? (press its EN button)'}" for p, u in sorted(usb.items()))
    if names:
        top.append(("row", [("USB cables: ", "1"), (names, None)]))
    for port, err in (usb_errors or {}).items():
        top.append(("row", [(f"USB {port}: {err} (is the Serial Monitor open on it?)", "33")]))
    if error:
        top.append(("row", [(f"!! {error}", "33")]))
    return top + lines, len(boards)


def fit(lines, height):
    """Small terminal: first drop the empty lines, then the "->" lines, then say how many lines are missing."""
    for drop in ((), ("gap",), ("gap", "fix")):
        kept = [l for k, l in lines if k not in drop]
        if len(kept) <= height:
            return kept
    return kept[:height - 1] + [[(f"... {len(kept) - height + 1} more lines: press 1, 2 or 3 for one board, or enlarge the window", "1;33")]]


def paint(line, width, color):
    out, left = [], width
    for text, c in line:
        text = clean_keep(text)[:left]
        left -= len(text)
        out.append(f"\033[{c}m{text}\033[0m" if color and c and text else text)
        if left <= 0:
            break
    return "".join(out).rstrip()


def clean_keep(text):
    return "".join(c if c.isprintable() else " " for c in text)


class Keys:
    """Single key presses without Enter; a Linux terminal is put back at the end. Windows: only for trying it on a PC."""

    def __init__(self):
        self.old = self.windows = None
        if os.name == "nt" and sys.stdin.isatty():
            import msvcrt
            self.windows = msvcrt
            os.system("")                                   # an old console window understands colours after this
            return
        try:
            import termios
            import tty
            self.fd = sys.stdin.fileno()
            if os.isatty(self.fd):
                self.old = termios.tcgetattr(self.fd)
                tty.setcbreak(self.fd)
        except (ImportError, OSError, ValueError):
            self.old = None

    def wait(self, seconds):
        """-> the key pressed within the time, or None."""
        if self.windows:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if self.windows.kbhit():
                    key = self.windows.getwch()
                    if key in ("\0", "\xe0"):               # an arrow key is two
                        self.windows.getwch()
                        return ""
                    if key == "\x03":
                        raise KeyboardInterrupt
                    return key
                time.sleep(0.05)
            return None
        if self.old is None:
            time.sleep(seconds)
            return None
        if select.select([self.fd], [], [], seconds)[0]:
            data = os.read(self.fd, 64).decode("ascii", "ignore")
            return data if len(data) == 1 else ""           # an arrow key is three characters: ignored
        return None

    def close(self):
        if self.old is not None:
            import termios
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)
            self.old = None


def main():
    ap = argparse.ArgumentParser(description="Live status of every part of the house, refreshed every 2 seconds")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user", help="MQTT user (default: MQTT_USER, else /etc/smart-home/mqtt.env)")
    ap.add_argument("--password")
    ap.add_argument("--every", type=float, default=2, metavar="S", help="refresh every S seconds (default 2)")
    ap.add_argument("--once", nargs="?", type=float, const=80, metavar="S",
                    help="print one plain report after S seconds (default 80: every part had time to speak), then quit")
    ap.add_argument("--no-usb", action="store_true", help="do not read the boards' USB cables")
    args = ap.parse_args()
    args.every = max(0.5, args.every)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    seed = {}
    try:
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        seed = seed.get("config", seed)
    except (OSError, ValueError):
        pass
    house, stop = House(seed, time.monotonic()), threading.Event()
    client = connect(house, args)
    PiWatch(house, stop).start()
    Asker(house, client, stop).start()
    servo_test, note = None, ""
    usb = UsbWatch(house, stop)
    if not args.no_usb:
        usb.start()

    def report():
        lines, _ = draw(house, time.monotonic(), usb_errors=usb.errors)
        print("\n".join(paint(l, 400, False) for _, l in lines), flush=True)

    def on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)                  # killed: still give the terminal back as it was
    screen = sys.stdout.isatty() and args.once is None
    keys, only = None, None
    try:
        if args.once is not None:
            print(f"listening for {args.once:g} s ...", flush=True)
            time.sleep(max(0.0, args.once))
            report()
            return
        if not screen:                                      # into a file or a pipe: plain reports one after another
            while True:
                time.sleep(args.every)
                report()
        time.sleep(1)                                       # the retained messages arrive
        keys = Keys()
        sys.stdout.write("\033[?1049h\033[?25l")            # its own screen, no cursor
        while True:
            size = shutil.get_terminal_size((100, 40))
            lines, n = draw(house, time.monotonic(), only, usb.errors, size.columns)
            busy = servo_test is not None and servo_test.is_alive()
            foot = [("1-%d one board   0 everything   t test the servos (they move)   q quit   " % n, "2"),
                    ("testing the servos, one after the other ..." if busy else note, "36")]
            kept = fit(lines, max(5, size.lines - 1)) + [foot]
            sys.stdout.write("\033[H" + "\r\n".join(paint(l, size.columns - 1, True) + "\033[K" for l in kept) + "\033[J")
            sys.stdout.flush()
            key = keys.wait(args.every)
            if key in ("q", "Q"):
                break
            if key == "0":
                only = None
            elif key in ("t", "T") and not busy:
                node = list(house.nodes())[only - 1] if only else None
                note = "" if house.servos(node) else "no servo to test: its board is offline or has not answered yet"
                servo_test = ServoTest(house, client, stop, node)
                servo_test.start()
            elif key and key.isdigit() and 1 <= int(key) <= n:
                only = int(key)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    finally:
        stop.set()
        if servo_test:
            servo_test.join(3)                              # it puts the servo back first
        if keys:
            keys.close()
            sys.stdout.write("\033[?25h\033[?1049l")
            sys.stdout.flush()
            report()                                        # the last state stays in the terminal
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
