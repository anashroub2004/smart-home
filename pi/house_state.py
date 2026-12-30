"""
The picture of the house, built from the nodes' MQTT messages (docs/contract.md) — written once, used by every
Pi service that needs to know "who is where, how warm, what is on": mqtt_ingest (to record and show it) and
automation (to decide). Each service listens to MQTT itself and builds its own copy with this same code, so a
service keeps working when another one stops, and the house keeps working without the internet.

    hs = HouseState(config, listener)
    hs.handle(topic, payload)    # every MQTT message from home/#
    hs.check_holds()             # every few seconds: PIR-only rooms empty after their hold time

The listener hears what changed (all methods optional, see Listener).
Standard library only.
"""
import json
import math
import time

import sensor_sim

SENSORS = ("temp", "hum", "lux")
PRESENCE = ("mmwave", "pir")
PIR_HOLD_S = 300          # default for thresholds.pir_hold_s
BASE_W = 6.8              # the Pi + the nodes + their sensors, when there is no main meter (the simulator's figure)
HUB_FRESH_S = 120         # a main meter reading older than this = no meter (back to the estimate)
DOOR_MAX_S = 3 * 3600     # a doorway room counts as empty this long after its last pass at the latest (a missed pass)
CONFIRM_S = 60            # confirm_with: the radar must have seen someone this recently (seed 6, 2026-12-16)


def lux_sources(config, rid):
    """Rooms whose light sensor a room without one uses, best first: the rooms on its own node (the kitchen
    is open to the living room, both on the living node), then the others. Not the order of /config: Firebase
    sorts the keys, and "bedroom" came before "living" (2026-12-16: the kitchen read the bedroom's 250 lx)."""
    rooms = config.get("rooms") or {}
    node = (rooms.get(rid) or {}).get("node")
    have = [r for r, rc in rooms.items() if r != rid and "lux" in (rc.get("sensors") or [])]
    return sorted(have, key=lambda r: (rooms[r].get("node") != node, rooms[r].get("order", 99), r))


def doorway_room(rc):
    """An FC-51 at the room's door is its only presence sensor (the bathroom): the node sends motion (1 while it
    sees something, 0 thirty seconds after the last detection) and the Pi counts the passes (docs/contract.md)."""
    hw = " ".join(rc.get("hardware") or []).lower()
    return "fc-51" in hw and "doorway" in hw and "mmwave" not in hw


def now_ms(clock=time.time):
    return int(clock() * 1000)


# what a room can really have: outside of it the sensor or its wire is broken (a DS18B20 without contact says -127)
LIMITS = {"temp": (-30, 70), "hum": (0, 100), "lux": (0, 200_000)}


def number(payload):
    """-> None for anything that is not a real number ("nan" and "inf" too)."""
    try:
        v = float(payload)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


class Listener:
    """What a service wants to hear. Override what you need."""

    def reading(self, key, value):
        """A raw value for SQLite: '<room>/temp', '<room>/occ', 'device/<id>', 'level/<id>', 'power/<id>'."""

    def room_changed(self, rid):
        """Something in /home_state/rooms/<rid> changed."""

    def occ_changed(self, rid, occ):
        """Somebody came into the room (1) or it became empty (0)."""

    def device_changed(self, dev, before, src, changed):
        """A state message from the node: before = {v, level, mode} before it, src as the node sent it."""

    def power_changed(self, dev):
        """New watts for the device (and maybe on/off of a monitor-only device)."""

    def node_status(self, node, online):
        """A node came online or went offline (its last will)."""

    def config_ack(self, node, version):
        """A node runs this /config version."""

    def door_event(self, ev):
        """home/door/event: rfid / fingerprint / keypad / exit_button."""

    def hub_power(self, w):
        """home/hub/power: the main meter measured the whole house (watts)."""


class HouseState:
    def __init__(self, config, listener=None, clock=time.time):
        self.hold_s = None          # test only: a motion room is empty this long after its last motion
        self.l = listener or Listener()
        self.clock = clock          # time.time, or the shared test clock (pi/hub_clock.py, --sim-clock)
        self.rooms, self.devices, self.nodes = {}, {}, {}
        self.hub = {"w": None, "at": 0.0}   # the main meter (after the 5V supply, on the living node)
        self.sims = {}                      # node -> its home/<node>/sim/state (pi/sensor_sim.py)
        self.sim_keys, self.sim_rooms = set(), set()
        self.heard = {}          # node -> its last status, also of boards /config does not have (yet)
        self.load_config(config)

    # ------------------------------------------------------------------ /config: what exists, which node
    def load_config(self, config):
        self.config = config
        self.th = config.get("thresholds") or {}
        self.dev_room = {d: rid for rid, rc in config["rooms"].items() for d in (rc.get("devices") or {})}
        for rid, rc in config["rooms"].items():
            if rc.get("sensors"):
                self.rooms.setdefault(rid, {"occ": 0})
        for dev in self.dev_room:
            self.devices.setdefault(dev, {"v": 0})
        for node in config.get("nodes") or {}:
            self.nodes.setdefault(node, {"online": False, "version": None})
        self.forget_removed(config)
        for node in self.nodes:                 # a new board may have connected before the hub read about it:
            if node in self.heard:              # its "online" is said only once
                self.on_status(node, self.heard[node])

    def forget_removed(self, config):
        """What the app removed from /config (a room, a device, a board, one sensor of a room) must leave the
        picture too: a leftover room or device has no /config entry any more, and looking it up would fail."""
        for rid in [r for r in self.rooms if not (config["rooms"].get(r) or {}).get("sensors")]:
            del self.rooms[rid]
        for dev in [d for d in self.devices if d not in self.dev_room]:
            del self.devices[dev]
        for node in [n for n in self.nodes if n not in (config.get("nodes") or {})]:
            del self.nodes[node]
        for rid, room in self.rooms.items():
            rc = config["rooms"][rid]
            sensors, hw = rc["sensors"], " ".join(rc.get("hardware") or []).lower()
            gone = [k for k in SENSORS if k not in sensors]
            if "occ" not in sensors:
                gone += list(PRESENCE)
            elif hw and "mmwave" not in hw:
                gone.append("mmwave")           # else the room would wait for a radar that is not there
            gone = [k for k in gone if room.pop(k, None) is not None]
            if gone:
                self.l.room_changed(rid)

    def dev_cfg(self, dev):
        return self.config["rooms"][self.dev_room[dev]]["devices"][dev]

    def node_of(self, dev):
        return self.config["rooms"][self.dev_room[dev]].get("node")

    def room_lux(self, rid):
        """Light in a room: its own BH1750, else dark if windowless, else a room with a light sensor
        (the kitchen is open to the living room) — like the simulator's room_lux."""
        own = (self.rooms.get(rid) or {}).get("lux")
        if own is not None:
            return own
        if (self.config["rooms"].get(rid) or {}).get("windowless"):
            return 0
        for r in lux_sources(self.config, rid):
            if (self.rooms.get(r) or {}).get("lux") is not None:
                return self.rooms[r]["lux"]
        return None

    # ------------------------------------------------------------------ one MQTT message
    def handle(self, topic, payload):
        """-> True when the message was about the house. Raises ValueError on a broken payload."""
        p = topic.split("/")
        if len(p) == 3 and p[2] == "status":
            self.heard[p[1]] = payload
        if len(p) == 3 and p[1] in self.nodes and p[2] == "status":
            self.on_status(p[1], payload)
        elif len(p) == 4 and p[1] in self.nodes and p[2:] == ["config", "ack"]:
            self.nodes[p[1]]["version"] = json.loads(payload).get("version")
            self.l.config_ack(p[1], self.nodes[p[1]]["version"])
        elif len(p) == 4 and p[1] in self.nodes and p[2:] == ["sim", "state"]:
            self.on_sim_state(p[1], json.loads(payload) if payload.strip() else {})
        elif len(p) == 3 and p[1] == "door" and p[2] == "event":
            self.l.door_event(json.loads(payload))
        elif p == ["home", "hub", "power"]:
            w = number(str(json.loads(payload).get("w")))
            if w is not None and w >= 0:
                self.hub = {"w": round(w, 2), "at": self.clock()}
                self.l.reading("hub/power", self.hub["w"])
                self.l.hub_power(self.hub["w"])
        elif len(p) == 3 and p[1] in self.rooms and p[2] in SENSORS:
            self.on_sensor(p[1], p[2], number(payload))
        elif len(p) == 3 and p[1] in self.rooms and p[2] in PRESENCE:
            if p[2] == "mmwave" and not payload.strip():
                self.radar_gone(p[1])
            else:
                self.on_presence(p[1], p[2], number(payload))
        elif len(p) == 4 and p[2] in self.devices and p[3] == "state":
            self.on_state(p[2], json.loads(payload))
        elif len(p) == 4 and p[2] in self.devices and p[3] == "power":
            self.on_power(p[2], json.loads(payload))
        else:
            return False            # config we sent, /set and door/open from other services
        return True

    def on_sim_state(self, node, body):
        """A node says which of its sensors send chosen values (a test on the real mockup, pi/sensor_sim.py)."""
        self.sims[node] = body if isinstance(body, dict) else {}
        keys, rooms = set(), set()
        for b in self.sims.values():
            k, r = sensor_sim.simulated(b)
            keys |= k
            rooms |= r
        self.sim_keys, self.sim_rooms = keys, rooms

    def is_simulated(self, key):
        """A SQLite key whose value comes from a sensor simulation (or a device in a simulated room, switched
        because of it): the AI must not learn from it."""
        if key in self.sim_keys:
            return True
        if key.startswith(("device/", "power/")):
            return self.dev_room.get(key.split("/", 1)[1]) in self.sim_rooms
        return False

    def on_status(self, node, payload):
        online = payload.strip() == "online"
        if self.nodes[node]["online"] != online:
            self.nodes[node]["online"] = online
            self.l.node_status(node, online)

    def on_sensor(self, rid, kind, value):
        lo, hi = LIMITS.get(kind, (-math.inf, math.inf))
        if value is None or not lo <= value <= hi:      # a broken reading: the last good one stays
            return
        value = round(value, 1) if kind == "temp" else round(value)
        room = self.rooms[rid]
        if room.get(kind) != value:
            room[kind] = value
            self.l.room_changed(rid)
        self.l.reading(f"{rid}/{kind}", value)

    def confirmed(self, rid):
        """A room with "confirm_with" (the kitchen, seed 6): its FC-51 counts only when that room's radar sees
        someone now or saw someone in the last CONFIRM_S seconds — the walk to the kitchen passes the radar, a
        detection nobody walked to is a false one. A radar that never reported (offline, missing) = no check."""
        other = (self.config["rooms"].get(rid) or {}).get("confirm_with")
        radar = self.rooms.get(other) if other else None
        if radar is None or radar.get("mmwave") is None:
            return True
        return bool(radar["mmwave"]) or self.clock() - radar.get("_radar_at", -1e12) < CONFIRM_S

    def on_presence(self, rid, kind, value):
        if value is None:
            return
        room, v = self.rooms[rid], int(value >= 0.5)
        if kind == "mmwave" and (v or room.get("mmwave")):
            room["_radar_at"] = self.clock()            # last moment the radar saw someone (confirm_with)
        if kind == "pir" and not v:
            room["_moving"] = False
        if kind == "pir" and v and not self.confirmed(rid):
            room["_unconfirmed_at"] = self.clock()      # FC-51 with nobody near the radar: not an entry
        elif kind == "pir" and v:
            room["_moving"] = True
            if not room.get("pir") and room.get("mmwave") is None:
                self.on_pass(rid)               # a new detection in a room without a radar
            room["_motion"] = self.clock()
        if room.get(kind) != v:
            room[kind] = v
            self.l.room_changed(rid)
        self.l.reading(f"{rid}/{kind}", v)
        self.update_occ(rid)

    def radar_gone(self, rid):
        """An empty mmwave message: the board gets nothing from its radar (a loose wire). Its last word must not count
        for ever, so until it speaks again the room works like one without a radar (its FC-51 + the hold time), and
        a kitchen with "confirm_with" is not checked against it."""
        if self.rooms[rid].pop("mmwave", None) is None:
            return
        self.l.reading(f"{rid}/mmwave", 0)              # SQLite: no endless "someone is here" for the AI
        self.l.room_changed(rid)
        self.update_occ(rid)

    def power(self):
        """-> (power_w, base_w, measured): the whole house. With the main meter: what it measures, and base_w =
        that minus the devices' own INA226 / estimates (the Pi, the nodes, the sensors). Without it (not bought
        yet, or silent for HUB_FRESH_S): the estimate base + devices."""
        devices = sum(st.get("watts") or 0 for st in self.devices.values())
        if self.hub["w"] is not None and self.clock() - self.hub["at"] < HUB_FRESH_S:
            return self.hub["w"], round(max(0.0, self.hub["w"] - devices), 2), True
        return round(BASE_W + devices, 2), BASE_W, False

    def on_pass(self, rid):
        """Somebody passed the FC-51 of a room without a radar. One person lives here: in a doorway room
        (bathroom) a pass while empty = he came in, while occupied = he went out; a detection in any other
        room without a radar means he is not in the doorway room any more (those sensors don't see through walls,
        a radar may)."""
        now = self.clock()
        for r, rc in self.config["rooms"].items():
            room = self.rooms.get(r)
            if room is None or not doorway_room(rc):
                continue
            if r == rid:
                room["_inside"] = not room.get("_inside")
                room["_pass"] = now
            elif room.get("_inside"):
                room["_inside"] = False
                self.update_occ(r)

    def update_occ(self, rid):
        """Is someone in the room? Radar room: the radar (it sees you sitting still) or the PIR / FC-51.
        Doorway room (bathroom): in after a pass, out after the next one (on_pass), DOOR_MAX_S at most.
        Other room without a radar (kitchen): motion in the last pir_hold_s seconds (the room's own value,
        else thresholds.pir_hold_s)."""
        room, rc = self.rooms[rid], self.config["rooms"][rid]
        if "occ" not in (rc.get("sensors") or []):
            return
        if room.get("mmwave") is not None:
            occ, by = int(bool(room.get("mmwave") or room.get("pir"))), "mmwave" if room.get("mmwave") else "pir"
        elif doorway_room(rc):
            occ, by = int(bool(room.get("_inside")) and self.clock() - room.get("_pass", 0) < DOOR_MAX_S), "pir"
            if not occ:
                room["_inside"] = False
        else:
            hold = float(rc.get("pir_hold_s", self.th.get("pir_hold_s", PIR_HOLD_S)))
            if self.hold_s is not None:                 # test: automation.py --empty-off-s
                hold = self.hold_s
            # someone is there while the sensor says 1 (a real FC-51: 30 s, far below the hold; the simulation
            # can hold it at 1 for minutes), and for the hold after the last detection
            occ, by = int(bool(room.get("_moving")) or self.clock() - room.get("_motion", 0) < hold), "pir"
        if occ != room.get("occ"):
            room["occ"], room["occ_since"] = occ, now_ms(self.clock)
            if occ:
                room["occ_by"] = by
            self.l.room_changed(rid)
            self.l.reading(f"{rid}/occ", occ)
            self.l.occ_changed(rid, occ)

    def check_holds(self):
        for rid, room in self.rooms.items():
            if room.get("mmwave") is None and "_motion" in room:
                self.update_occ(rid)

    def on_state(self, dev, body):
        st = self.devices[dev]
        before = {k: st.get(k) for k in ("v", "level", "mode")}
        st["v"] = int(bool(body.get("v")))
        for k in ("level", "mode"):
            if body.get(k) is not None:
                st[k] = body[k]
        src = body.get("src")
        if src:
            st["src"] = src
        changed = before != {k: st.get(k) for k in ("v", "level", "mode")}
        if changed:
            st["at"] = now_ms(self.clock)
        self.l.reading(f"device/{dev}", st["v"])
        if st.get("level") is not None:
            self.l.reading(f"level/{dev}", st["level"])
        self.l.device_changed(dev, before, src, changed)

    def on_power(self, dev, body):
        w = number(str(body.get("w")))
        if w is None:
            return
        st, cfg = self.devices[dev], self.dev_cfg(dev)
        st["watts"] = round(w, 2)
        caps = cfg.get("caps") or {}
        if (caps.get("energy") or "none") != "none" or caps.get("power") == "read":
            self.l.reading(f"power/{dev}", st["watts"])
        if caps.get("power") == "read":
            # monitor-only device (fridge, kettle): on/off comes from the current it draws
            on = int(st["watts"] > float((cfg.get("hw") or {}).get("on_above_w", 0.5)))
            if on != st.get("v"):
                st.update(v=on, src="system", at=now_ms(self.clock))
                self.l.reading(f"device/{dev}", on)
        self.l.power_changed(dev)

    # ------------------------------------------------------------------ for the AI / snapshots
    def values(self):
        """Every current value under its SQLite key (the Recorder's heartbeat)."""
        vals = {}
        for rid, room in self.rooms.items():
            for k in SENSORS + PRESENCE + ("occ",):
                if room.get(k) is not None:
                    vals[f"{rid}/{k}"] = room[k]
        for dev, st in self.devices.items():
            vals[f"device/{dev}"] = st.get("v", 0)
        return vals

    def public_room(self, rid):
        """The room as /home_state shows it (no internal fields)."""
        return {k: v for k, v in self.rooms[rid].items() if not k.startswith("_")}
