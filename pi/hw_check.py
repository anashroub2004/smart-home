"""
Hardware check: is every node, sensor and device of the house really working, and if not, where is the fault?

It only listens to MQTT (docs/contract.md) and, unless --no-devices, switches each device on for a few seconds and
back to how it was. What should exist comes from /config: the Pi keeps each node's part retained on
home/<node>/config (or --config docs/seed.json). Nothing about the house is written in this file.

Run on the Pi (Linux), from the project folder after git pull — sudo only to read the hub's MQTT login from
/etc/smart-home/mqtt.env; the Python is the services' own (/opt/smart-home/.venv, made by pi/deploy/install.sh):
    cd ~/smart-home
    sudo /opt/smart-home/.venv/bin/python pi/hw_check.py               # about 3 minutes
    sudo /opt/smart-home/.venv/bin/python pi/hw_check.py --no-devices  # readings only, nothing moves
    sudo /opt/smart-home/.venv/bin/python pi/hw_check.py --node bedroom
    sudo /opt/smart-home/.venv/bin/python pi/hw_check.py --only-i2c    # light sensors, INA226s, main meter only
Plug everything at once, then run it. Two faults hide others, so it names them first:
    - the board drops out during the check  -> the 5V (or two boards with the same NODE_NAME): fix that first;
    - no I2C part answers at all             -> ONE fault on the shared bus: plug the I2C parts back one at a
                                                time and run --only-i2c after each.
While it listens: wave a hand in front of every motion sensor, cover every light sensor, flip a wall switch.

From another computer:  python pi/hw_check.py --host <pi address> --user hub --password <MQTT_PASS of the hub>
Test without hardware:  python pi/fake_nodes.py --broken bedroom/lux   then   python pi/hw_check.py --config docs/seed.json

Exit code: 0 = all OK, 1 = warnings, 2 = failures.
Needs: pip install "paho-mqtt>=2.0,<3"
"""
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_nodes import presence_sensors  # noqa: E402  (the same rule the nodes use: hardware list -> mmwave / pir)

try:
    import paho.mqtt.client as mqtt
except ImportError:
    sys.exit('paho-mqtt is missing: pip install "paho-mqtt>=2.0,<3"')

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "docs" / "seed.json"
ENV_FILE = "/etc/smart-home/mqtt.env"

# what a sensor may read (outside = broken or badly wired)
RANGES = {"temp": (-5, 60), "hum": (5, 100), "lux": (0, 70000)}
# the parts every room node has on the same pins (firmware/WIRING.md, the node's reserved_pins)
HINT = {
    "temp": "DHT11: data -> GPIO4, VCC -> 3V3, GND",
    "hum": "DHT11: data -> GPIO4, VCC -> 3V3, GND",
    "mmwave": "LD2410C radar: radar TX -> GPIO16, radar RX -> GPIO17, VCC -> 5V, GND",
    "pir_radar": "FC-51 -> GPIO18 (VCC 3V3 only), and the LD2410C radar on GPIO16/17",
    "pir_door": "FC-51 -> GPIO34 (VCC 3V3 only - 5V damages the pin)",
    "i2c": "I2C: SDA -> GPIO21, SCL -> GPIO22, VCC -> 3V3, GND",
}
LIGHT_ADDR = {"bh1750": "0x23", "tsl2561": "0x39"}
# MH LDR module (seed 8, bedroom): analog, not on I2C
LDR_HINT = ("MH LDR module: AO -> GPIO35, VCC -> 3V3 (never 5V), GND; DO unused. "
            "Serial at boot prints the AO millivolts: covering it must make them go up")


def is_ldr(hw):
    return "ldr" in hw or "photoresistor" in hw

OK, WARN, FAIL, INFO = "OK", "WARN", "FAIL", "INFO"
COLOR = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m", INFO: "\033[36m"}


# ------------------------------------------------------------------ MQTT: remember everything that arrives
class Bus:
    def __init__(self, args):
        self.lock = threading.Lock()
        self.msgs = {}                       # topic -> [(t, text, retained)]
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"hw-check-{os.getpid()}")
        user, password = login(args)
        if user:
            c.username_pw_set(user, password)
        self.ready = threading.Event()
        self.refused = None
        c.on_connect = self.on_connect
        c.on_message = self.on_message
        self.client = c
        try:
            c.connect(args.host, args.port, keepalive=30)
        except OSError as e:
            sys.exit(f"cannot reach the MQTT broker at {args.host}:{args.port} ({e}). Is Mosquitto running? "
                     f"(sudo systemctl status mosquitto)")
        c.loop_start()
        if not self.ready.wait(10):
            sys.exit(f"MQTT broker at {args.host} did not answer")
        if self.refused:
            sys.exit(f"MQTT login refused ({self.refused}). On the Pi run with sudo (reads {ENV_FILE}), "
                     f"or give --user hub --password ...")

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.refused = str(reason_code)
        else:
            client.subscribe("home/#", qos=1)
        self.ready.set()

    def on_message(self, client, userdata, msg):
        text = msg.payload.decode("utf-8", "replace")
        with self.lock:
            self.msgs.setdefault(msg.topic, []).append((time.monotonic(), text, bool(msg.retain)))

    def since(self, topic, t0):
        """Values that arrived live (not a retained copy) after t0."""
        with self.lock:
            return [v for t, v, r in self.msgs.get(topic, []) if t >= t0 and not r]

    def last(self, topic):
        with self.lock:
            m = self.msgs.get(topic)
            return m[-1][1] if m else None

    def publish(self, topic, body):
        self.client.publish(topic, json.dumps(body), qos=1)


def login(args):
    """--user/--password, else MQTT_USER/MQTT_PASS from the environment, else the hub's file on the Pi."""
    if args.user:
        return args.user, args.password or ""
    if os.environ.get("MQTT_USER"):
        return os.environ["MQTT_USER"], os.environ.get("MQTT_PASS", "")
    try:
        env = dict(line.strip().split("=", 1) for line in open(ENV_FILE, encoding="utf-8")
                   if "=" in line and not line.startswith("#"))
        return env.get("MQTT_USER"), env.get("MQTT_PASS", "")
    except PermissionError:
        sys.exit(f"{ENV_FILE} is readable by root only: run with sudo")
    except OSError:
        return None, None                                   # a broker without logins (the PC's test broker)


def wait_for(fn, seconds, step=0.25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r = fn()
        if r:
            return r
        time.sleep(step)
    return fn()


def num(text):
    try:
        return float(json.loads(text)["w"]) if text.startswith("{") else float(text)
    except (ValueError, KeyError, TypeError):
        return None


# ------------------------------------------------------------------ what should exist
def load_house(bus, args):
    """-> ({node: {room_id: room_cfg}}, seed or None). From the Pi's retained home/<node>/config, else --config."""
    seed = None
    if SEED.exists():
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        seed = seed.get("config", seed)
    if args.config:
        data = json.loads(Path(args.config).read_text(encoding="utf-8"))
        data = data.get("config", data)
        nodes = {}
        for rid, rc in data["rooms"].items():
            if rc.get("node"):
                nodes.setdefault(rc["node"], {})[rid] = rc
        return nodes, data
    time.sleep(2)                                           # the retained configs arrive at once
    nodes = {}
    with bus.lock:
        topics = [t for t in bus.msgs if t.count("/") == 2 and t.endswith("/config")]
    for t in topics:
        body = json.loads(bus.last(t))
        body = body.get("config", body)
        nodes[t.split("/")[1]] = {rid: rc for rid, rc in (body.get("rooms") or {}).items()}
    if not nodes:
        sys.exit("no home/<node>/config on the broker: is pi/mqtt_ingest.py running? "
                 "(or give --config docs/seed.json)")
    return nodes, seed


def sim_state(bus, node):
    """The node's sensor simulation (pi/sensor_sim.py): {room: {"set", "real", "left_s"}}, {} = none."""
    try:
        body = json.loads(bus.last(f"home/{node}/sim/state") or "{}")
    except ValueError:
        return {}
    return {r: s for r, s in body.items() if isinstance(s, dict) and s.get("set")} if isinstance(body, dict) else {}


def soldered(ina):
    """The address really soldered on the module: the main meter and the washer sit in each other's place on our
    mockup, /config keeps the old names (firmware/room_node/room_node.ino inaOf)."""
    return {"0x44": "0x45", "0x45": "0x44"}.get(ina, ina)


def node_i2c(seed, node):
    return ((seed or {}).get("nodes") or {}).get(node, {}).get("i2c") or []


# ------------------------------------------------------------------ the checks
class Report:
    def __init__(self, color):
        self.lines, self.counts, self.color = [], {OK: 0, WARN: 0, FAIL: 0, INFO: 0}, color

    def head(self, text):
        self.lines.append(f"\n{text}")

    def add(self, level, what, text, hint=None):
        self.counts[level] += 1
        tag = f"[{level:^4}]"
        if self.color:
            tag = f"{COLOR[level]}{tag}\033[0m"
        self.lines.append(f"  {tag} {what:<22} {text}")
        if hint and level in (WARN, FAIL):
            self.lines.append(f"         {'':<22} -> {hint}")

    def show(self):
        print("\n".join(self.lines))
        c = self.counts
        print(f"\n{c[OK]} OK, {c[WARN]} warnings, {c[FAIL]} failures")
        return 2 if c[FAIL] else 1 if c[WARN] else 0


def check_sensors(rep, bus, node, rid, rc, t0, listen, seed, only_i2c=False):
    sensors = rc.get("sensors") or []
    hw = " ".join(rc.get("hardware") or []).lower()
    for kind in ("lux",) if only_i2c else ("temp", "hum", "lux"):
        if kind not in sensors:
            continue
        topic = f"home/{rid}/{kind}"
        vals = [x for x in (num(v) for v in bus.since(topic, t0)) if x is not None]
        hint = HINT.get(kind)
        if kind == "lux" and is_ldr(hw):
            hint = LDR_HINT
        elif kind == "lux":
            addr = next((a for name, a in LIGHT_ADDR.items() if name in hw), "?")
            name = next((n.upper() for n in LIGHT_ADDR if n in hw), "light sensor")
            hint = f"{name} at {addr}: {HINT['i2c']}"
        if not vals:
            old = bus.last(topic)
            rep.add(FAIL, kind, f"no reading in {listen} s" + (f" (last known: {old})" if old else ""), hint)
            continue
        lo, hi = RANGES[kind]
        bad = [x for x in vals if not lo <= x <= hi]
        if bad:
            rep.add(FAIL, kind, f"{bad[-1]:g} is outside {lo}..{hi}", "sensor faulty or wrong wiring: " + hint)
        elif kind == "lux" and max(vals) == 0:
            rep.add(WARN, kind, "always 0 lux", "covered or dark room? shine a light on it; else " + hint)
        else:
            moved = " (changed)" if max(vals) != min(vals) else ""
            rep.add(OK, kind, f"{vals[-1]:g}{moved}")
    for kind in [] if only_i2c else presence_sensors(rc):
        topic = f"home/{rid}/{kind}"
        vals = set(bus.since(topic, t0)) - {""}            # "" = the board gets nothing from its radar
        radar_room = "mmwave" in hw
        hint = HINT["mmwave"] if kind == "mmwave" else HINT["pir_radar" if radar_room else "pir_door"]
        if not vals:
            rep.add(FAIL, kind, f"no reading in {listen} s", hint)
        elif vals == {"1"}:
            why = ("someone in the room all the time? else the radar sees something moving (fan, curtain)"
                   if kind == "mmwave" else
                   "pin not wired (it floats) or the FC-51 is too sensitive: turn its screw; " + hint)
            rep.add(WARN, kind, "always 1 (motion) during the whole check", why)
        elif vals == {"0"}:
            rep.add(WARN, kind, "never saw motion", "wave a hand in front of it during the check; else " + hint)
        else:
            rep.add(OK, kind, "saw motion and its end")


def check_power_readings(rep, bus, rid, dev, cfg, t0, listen):
    caps = cfg.get("caps") or {}
    ina = (cfg.get("hw") or {}).get("ina")
    if not ina or (caps.get("energy") != "ina" and caps.get("power") != "read"):
        return
    vals = [x for x in (num(v) for v in bus.since(f"home/{rid}/{dev}/power", t0)) if x is not None]
    if not vals:
        rep.add(FAIL, f"{dev} power", f"no reading in {listen} s",
                f"INA226 {soldered(ina)} not found: {HINT['i2c']}; check its address bridge (A0/A1)")
    else:
        rep.add(OK, f"{dev} power", f"INA226 {soldered(ina)}: {vals[-1]:g} W")


def i2c_parts(bus, node, rooms, seed, t0):
    """-> [(label, address, answered)] for every part on the node's I2C bus (light sensors, INA226s, main meter)."""
    parts = []
    for rid, rc in rooms.items():
        hw = " ".join(rc.get("hardware") or []).lower()
        if "lux" in (rc.get("sensors") or []) and not is_ldr(hw):
            addr = next((a for name, a in LIGHT_ADDR.items() if name in hw), "?")
            parts.append((f"{rid} light sensor", addr, bool(bus.since(f"home/{rid}/lux", t0))))
        for dev, cfg in (rc.get("devices") or {}).items():
            caps, ina = cfg.get("caps") or {}, (cfg.get("hw") or {}).get("ina")
            if ina and (caps.get("energy") == "ina" or caps.get("power") == "read"):
                parts.append((f"{dev} INA226", soldered(ina), bool(bus.since(f"home/{rid}/{dev}/power", t0))))
    if "0x44" in node_i2c(seed, node):
        parts.append(("main meter INA226", soldered("0x44"), bool(bus.since("home/hub/power", t0))))
    return parts


def check_i2c_bus(rep, parts):
    """All I2C parts silent = ONE fault on the shared bus, not one per part."""
    if not parts:
        return
    dead = [f"{label} {addr}" for label, addr, ok in parts if not ok]
    if len(dead) == len(parts):
        rep.add(FAIL, "I2C bus", f"none of the {len(parts)} I2C parts answers - this is ONE fault on the shared "
                f"bus, not {len(parts)}",
                "SDA/SCL swapped or not on GPIO21/22, no 3V3/GND on the bus, or one part shorts it. Unplug all "
                "I2C parts, then plug them back ONE at a time and run with --only-i2c after each")
    elif dead:
        rep.add(INFO, "I2C bus", f"works ({len(parts) - len(dead)} of {len(parts)} answer): the faults are only in "
                + ", ".join(dead) + " (their address or their own wires)")
    else:
        rep.add(OK, "I2C bus", f"all {len(parts)} parts answer")


def reconnects(bus, node, since):
    """How often the node came back (live "online") or vanished (its last will "offline") after `since`."""
    vals = bus.since(f"home/{node}/status", since)
    return vals.count("online"), vals.count("offline")


def test_device(rep, bus, rid, dev, cfg, lux_topic):
    """Switch on (top level), check the node answers and the INA226 sees current, then put it back."""
    caps = cfg.get("caps") or {}
    hw = cfg.get("hw") or {}
    steps = (caps.get("level") or {}).get("steps") or []
    state_t, power_t = f"home/{rid}/{dev}/state", f"home/{rid}/{dev}/power"
    before = json.loads(bus.last(state_t) or '{"v": 0}')
    lux0 = num(bus.last(lux_topic) or "") if lux_topic else None
    hub0 = num(bus.last("home/hub/power") or "")
    print(f"  testing {dev} ...", flush=True)
    t0 = time.monotonic()
    on = {"v": 1, "src": "test"}
    if steps:
        on["level"] = max(steps)
    bus.publish(f"home/{rid}/{dev}/set", on)
    st = wait_for(lambda: [s for s in bus.since(state_t, t0) if json.loads(s).get("v") == 1], 5)
    if not st:
        rep.add(FAIL, f"{dev}", "the node did not answer the switch-on",
                "node offline, or its firmware has no such device (old /config in flash?)")
        return
    extra = []
    if hw.get("ina") and caps.get("energy") == "ina":
        need = max(0.05, 0.3 * float(cfg.get("watts") or 0))

        def peak_w():
            seen = [x for x in (num(v) for v in bus.since(power_t, t0)) if x is not None]
            return max(seen) if seen else 0.0

        peak = wait_for(lambda: peak_w() >= need and peak_w(), 12)   # the node reads its INA226 every 5 s
        if not peak:
            if not bus.since(power_t, t0):
                rep.add(FAIL, f"{dev}", f"switched on, but no reading at all from INA226 {soldered(hw['ina'])}",
                        f"INA226 {soldered(hw['ina'])} not found: {HINT['i2c']}; check its address bridge (A0/A1)")
            else:
                rep.add(FAIL, f"{dev}", f"switched on, but INA226 {soldered(hw['ina'])} reads {peak_w():g} W",
                        f"no current: the {hw.get('out')} on GPIO{hw.get('pin')} gets no 5V from the INA226 IN- "
                        f"(red wire), or the signal wire is not on GPIO{hw.get('pin')}")
            bus.publish(f"home/{rid}/{dev}/set", {**before, "src": "test"})
            return
        extra.append(f"INA226 {soldered(hw['ina'])} {peak:g} W")
    else:
        time.sleep(6)                                       # let a light sensor / the main meter see it
    if lux_topic and lux0 is not None and hw.get("out") in ("relay", "led", "pwm"):
        lux1 = num(bus.last(lux_topic) or "")
        if lux1 is not None:
            extra.append(f"room lux {lux0:g} -> {lux1:g}")
    hub1 = num(bus.last("home/hub/power") or "")
    if hub0 is not None and hub1 is not None and abs(hub1 - hub0) >= 0.1:
        extra.append(f"main meter {hub0:g} -> {hub1:g} W")
    back = {k: before[k] for k in ("v", "level", "mode") if before.get(k) is not None}
    t1 = time.monotonic()
    bus.publish(f"home/{rid}/{dev}/set", {**back, "src": "test"})
    restored = wait_for(lambda: [s for s in bus.since(state_t, t1)
                                 if json.loads(s).get("v") == back.get("v", 0)], 5)
    note = "" if hw.get("ina") else "  (no INA226: look whether it really turned on)"
    rep.add(OK if restored else WARN, f"{dev}",
            f"node obeyed on/off ({hw.get('out')} GPIO{hw.get('pin')})"
            + (f"; {', '.join(extra)}" if extra else "") + ("" if restored else "; did not confirm going back") + note,
            None if restored else "check it in the app and set it back by hand")


def main():
    ap = argparse.ArgumentParser(description="Check every node, sensor and device of the house through MQTT")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user", help=f"MQTT user (default: MQTT_USER, else {ENV_FILE})")
    ap.add_argument("--password")
    ap.add_argument("--config", help="a /config JSON or docs/seed.json (default: the Pi's retained node configs)")
    ap.add_argument("--node", action="append", help="check only this node (repeatable)")
    ap.add_argument("--listen", type=int, default=75, help="seconds to listen (the nodes repeat every 60 s)")
    ap.add_argument("--no-devices", action="store_true", help="do not switch any device")
    ap.add_argument("--only-i2c", action="store_true",
                    help="only the I2C parts (light sensors, INA226s, main meter): plug them back one at a time")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    if args.only_i2c:
        args.no_devices = True
    if args.listen < 65:
        print(f"note: a node sends an unchanged reading only every 60 s, so {args.listen} s may miss some. "
              f"Press EN (reset) on the board just after starting: it then sends everything at once.")

    bus = Bus(args)
    nodes, seed = load_house(bus, args)
    if args.node:
        unknown = set(args.node) - set(nodes)
        if unknown:
            sys.exit(f"unknown node {', '.join(sorted(unknown))}; known: {', '.join(sorted(nodes))}")
        nodes = {n: nodes[n] for n in args.node}

    t0 = time.monotonic()
    if args.only_i2c:
        print(f"Checking the I2C parts of {', '.join(sorted(nodes))}. Listening {args.listen} s "
              f"(no reset needed: the node looks for its I2C parts every 5 s).", flush=True)
    else:
        print(f"Checking {', '.join(sorted(nodes))}. Listening {args.listen} s: wave a hand in front of every "
              f"motion sensor, cover every light sensor, flip a wall switch.", flush=True)
    while time.monotonic() - t0 < args.listen:
        time.sleep(min(15, args.listen - (time.monotonic() - t0)))
        left = int(args.listen - (time.monotonic() - t0))
        if left > 0:
            print(f"  ... {left} s", flush=True)

    rep = Report(color=sys.stdout.isatty() and not args.no_color)
    online = {}
    for node in sorted(nodes):
        status = bus.last(f"home/{node}/status")
        heard = any(t >= t0 for topic, m in bus.msgs.items() for t, _, r in m
                    if not r and topic.split("/")[1] in nodes[node])
        online[node] = status == "online" or heard
        rep.head(f"== node {node}")
        if not online[node]:
            rep.add(FAIL, "node", f"offline (status: {status or 'never seen'})",
                    "powered? on the same Wi-Fi as the Pi? Serial Monitor 115200 says why "
                    "(WiFi status 1 = network not found, MQTT rc=5 = wrong password)")
            continue
        rep.add(OK, "node", "online")
        sim = sim_state(bus, node)
        if sim:
            rep.add(WARN, "sensor sim", "; ".join(
                f"{rid}: " + ", ".join(f"{k}={v:g}" for k, v in (s.get("set") or {}).items())
                + f" ({int(s.get('left_s') or 0) // 60} min left)" for rid, s in sim.items()),
                "these rooms send CHOSEN values, not their sensors': end it (pi/sim_panel.py, Back to real) "
                "and check again")
        came, went = reconnects(bus, node, t0)
        if came or went:
            rep.add(FAIL, "node power", f"the board dropped out {max(came, went)} time(s) during the check",
                    "it restarts: the 5V sags (supply too weak, a short, a motor starting) or a loose GND/5V wire. "
                    "Fix the power before anything else - it makes every other part look broken. "
                    "Many times = two boards (or a fake node) with the same NODE_NAME knock each other off. "
                    "(Rarely: weak Wi-Fi - see the Serial Monitor)")
        i2c = node_i2c(seed, node)
        if i2c:
            rep.add(INFO, "i2c expected", " ".join(map(soldered, i2c)))
        check_i2c_bus(rep, i2c_parts(bus, node, nodes[node], seed, t0))   # first: it explains the lines below
        for rid, rc in nodes[node].items():
            rep.head(f"   room {rid}")
            check_sensors(rep, bus, node, rid, rc, t0, args.listen, seed, args.only_i2c)
            for dev, cfg in (rc.get("devices") or {}).items():
                check_power_readings(rep, bus, rid, dev, cfg, t0, args.listen)
            if args.only_i2c:
                continue
            presses = [(dev, s) for dev in (rc.get("devices") or {})
                       for s in bus.since(f"home/{rid}/{dev}/state", t0) if '"button"' in s]
            if presses:
                rep.add(OK, "wall switches", ", ".join(sorted({d for d, _ in presses})) + " pressed and reported")
        if "0x44" in i2c:
            vals = [x for x in (num(v) for v in bus.since("home/hub/power", t0)) if x is not None]
            if vals:
                rep.add(OK, "main meter", f"INA226 0x45: {vals[-1]:g} W (the whole house)")
            else:
                rep.add(FAIL, "main meter", f"no home/hub/power in {args.listen} s",
                        f"INA226 0x45 (A0 bridged to VCC, shunt R100): {HINT['i2c']}")

    if not args.no_devices:
        print("\nSwitching each device on for a few seconds, then back ...", flush=True)
        for node in sorted(nodes):
            if not online[node]:
                continue
            for rid, rc in nodes[node].items():
                lux_topic = f"home/{rid}/lux" if "lux" in (rc.get("sensors") or []) else None
                devs = [(d, c) for d, c in (rc.get("devices") or {}).items()
                        if (c.get("caps") or {}).get("power") == "write" and "lock" not in (c.get("caps") or {})]
                if devs:
                    rep.head(f"== devices {node} / {rid}")
                for dev, cfg in devs:
                    ts = time.monotonic()
                    test_device(rep, bus, rid, dev, cfg, lux_topic)
                    if any(reconnects(bus, node, ts)):
                        rep.add(FAIL, f"{dev} power", "the board restarted when it switched on",
                                "the motor pulls the 5V down: 470-1000 uF capacitor next to the servo, its red wire "
                                "from the INA226 IN- (not from the ESP32), a stronger 5V supply")

    bus.client.loop_stop()
    bus.client.disconnect()
    sys.exit(rep.show())


if __name__ == "__main__":
    main()
