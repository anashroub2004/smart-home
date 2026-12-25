#!/usr/bin/env python3
"""
Check the house's DECISIONS on the real mockup with the sensor simulation (pi/sensor_sim.py): the nodes send
chosen values (night, someone in, ...), and this script watches what the lights do and WHO switched them
(state "src": rule / ai / button). Each case: PASS / FAIL and why.

    cd ~/smart-home && sudo /opt/smart-home/.venv/bin/python pi/sim_check.py            # ~6 min, lights + fan
    ... pi/sim_check.py --only fan    # the fan (servo) and the light together, ~2 min
    ... pi/sim_check.py --long        # also "empty room -> off" (waits empty_room_off_min + 1 min)
    ... pi/sim_check.py --node bedroom  # the bedroom light + fan and the bathroom light, ~3 min

Something must decide while it runs: the normal service (rules + AI), or the rules alone (pi/automation.py
--no-ai). It switches the chosen node's lights and fan off at the start (src "test": no hands-off) and
ends every simulation at the end. Do not touch the wall switches meanwhile (a press = hands off for 2 h).
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hw_check import ENV_FILE, Bus, wait_for  # noqa: E402

ROOM, KITCHEN = "living", "kitchen"
LIGHT, KLIGHT, FAN = "living_light", "kitchen_light", "living_fan"
BROOM, BATH = "bedroom", "bathroom"
BLIGHT, BATHLIGHT, BFAN = "bedroom_light", "bathroom_light", "bedroom_fan"
TTL = 900
GREEN, RED, CYAN, END = "\033[32m", "\033[31m", "\033[36m", "\033[0m"


class Check:
    def __init__(self, args):
        self.bus = Bus(args)
        self.node = args.node
        self.results = []
        self.color = not args.no_color

    def say(self, text, c=CYAN):
        print(f"{c if self.color else ''}{text}{END if self.color else ''}", flush=True)

    def sim(self, room, **kv):
        body = {"room": room, "ttl_s": TTL, **kv}
        self.bus.publish(f"home/{self.node}/sim", body)
        print(f"   sim {room}: {json.dumps(kv)}", flush=True)

    def state(self, room, dev):
        s = self.bus.last(f"home/{room}/{dev}/state")
        return json.loads(s) if s else {}

    def switches(self, room, dev, t0):
        """[(v, src)] of the device since t0."""
        return [(b.get("v"), b.get("src")) for b in map(json.loads, self.bus.since(f"home/{room}/{dev}/state", t0))]

    def off(self, room, dev):
        if self.state(room, dev).get("v"):
            t0 = time.monotonic()
            self.bus.publish(f"home/{room}/{dev}/set", {"v": 0, "src": "test"})
            wait_for(lambda: any(v == 0 for v, _ in self.switches(room, dev, t0)), 5)

    def result(self, name, ok, why):
        self.results.append((name, ok))
        self.say(f"  [{'PASS' if ok else 'FAIL'}] {name}: {why}", GREEN if ok else RED)

    def expect_on(self, name, room, dev, t0, seconds=20):
        got = wait_for(lambda: [s for s in self.switches(room, dev, t0) if s[0] == 1], seconds)
        if got:
            self.result(name, True, f"switched on by '{got[0][1]}' after {time.monotonic() - t0:.0f} s")
        else:
            self.result(name, False, f"still off after {seconds} s (nobody decided: see the hints at the end)")

    def expect_off(self, name, room, dev, t0, seconds=25):
        time.sleep(seconds)
        on = [s for s in self.switches(room, dev, t0) if s[0] == 1]
        if on:
            self.result(name, False, f"switched ON by '{on[0][1]}' — it should have stayed off")
        else:
            self.result(name, True, f"stayed off for {seconds} s")


def deciders():
    """What can decide now: the service and any automation.py started by hand."""
    out = []
    try:
        active = subprocess.run(["systemctl", "is-active", "smart-home-automation"], capture_output=True,
                                text=True).stdout.strip()
        out.append(f"service smart-home-automation: {active}" + (" (rules + AI)" if active == "active" else ""))
    except OSError:
        pass
    try:
        ps = subprocess.run(["pgrep", "-af", "automation.py"], capture_output=True, text=True).stdout
        for line in ps.splitlines():
            parts = line.split()
            if len(parts) > 2 and "python" in parts[1] and "sim_check" not in line:   # not sudo / bash / runuser
                fast = line.split("--empty-off-s", 1)[1].split()[0] if "--empty-off-s" in line else None
                out.append("by hand: " + ("rules only (--no-ai)" if "--no-ai" in line else "rules + AI")
                           + (f", empty -> off after {fast} s" if fast else "")
                           + "  [" + line.split(None, 1)[0] + "]")
    except OSError:
        pass
    return out


def light_cases(c, args, fast):
    bus = c.bus
    c.say("== 1. daytime, someone comes in -> the light stays off")
    t0 = time.monotonic()
    c.sim(ROOM, presence=1)
    c.expect_off("day + someone in", ROOM, LIGHT, t0)

    c.say("== 2. night, the room is empty -> nothing switches on")
    c.sim(ROOM, presence=0)
    time.sleep(6)
    t0 = time.monotonic()
    c.sim(ROOM, lux=10)
    c.expect_off("night + empty", ROOM, LIGHT, t0, seconds=15)

    c.say("== 3. night, someone comes in -> the light switches on")
    t0 = time.monotonic()
    c.sim(ROOM, presence=1)
    c.expect_on("night + someone comes in", ROOM, LIGHT, t0)

    c.say("== 4. kitchen at night, coming from the living room (its radar sees you) -> kitchen light on")
    t0 = time.monotonic()
    c.sim(KITCHEN, presence=1)
    c.expect_on("kitchen entry (radar saw you)", KITCHEN, KLIGHT, t0)
    t0 = time.monotonic()
    print("   you stay in the kitchen 30 s ...", flush=True)
    time.sleep(30)
    off = [s for s in c.switches(KITCHEN, KLIGHT, t0) if s[0] == 0]
    c.result("kitchen light stays on while you are there", not off,
             f"switched OFF by '{off[0][1]}' with you inside" if off else "stayed on for 30 s")

    c.say("== 5. kitchen sensor fires, nobody near the radar for 70 s -> stays off (a false detection)")
    c.sim(KITCHEN, presence=0)
    c.sim(ROOM, presence=0)
    c.off(KITCHEN, KLIGHT)
    print("   waiting 70 s ...", flush=True)
    time.sleep(70)
    t0 = time.monotonic()
    c.sim(KITCHEN, presence=1)
    c.expect_off("kitchen FC-51 without the radar", KITCHEN, KLIGHT, t0, seconds=20)
    c.sim(KITCHEN, presence=0)

    if fast:
        args.empty_min = float(fast[0]) / 60
    if args.long or fast:
        c.say(f"== 6. the living light is on and the room gets empty -> off after {args.empty_min * 60:g} s")
        c.sim(ROOM, presence=1)
        time.sleep(3)
        if not c.state(ROOM, LIGHT).get("v"):
            bus.publish(f"home/{ROOM}/{LIGHT}/set", {"v": 1, "src": "test"})
            time.sleep(3)
        t0 = time.monotonic()
        c.sim(ROOM, presence=0)
        got = wait_for(lambda: [s for s in c.switches(ROOM, LIGHT, t0) if s[0] == 0], args.empty_min * 60 + 30, 1)
        took = time.monotonic() - t0
        c.result(f"empty -> off after {args.empty_min * 60:g} s", bool(got),
                 f"off by '{got[0][1]}' after {took:.0f} s" if got else "still on")
    else:
        c.say(f"== 6. (skipped) empty room -> light off comes {args.empty_min:g} min after the room gets empty. "
              f"Start the rules with --empty-off-s 10 to check it at once, or use --long.")



def fan_cases(c, args, fast):
    """The living fan (servo): on above fan_on_temp (28 °C) when someone is in, off below fan_off_temp (26.5),
    never on in an empty room, off when the room gets empty. And the light at the same time."""
    bus = c.bus
    c.say("== fan: start — room empty, day, 22 °C, fan and light off")
    c.sim(ROOM, presence=0, lux=400, temp=22)
    c.off(ROOM, FAN)
    c.off(ROOM, LIGHT)
    time.sleep(12)

    c.say("== F1. someone in, 22 °C -> the fan stays off")
    t0 = time.monotonic()
    c.sim(ROOM, presence=1)
    c.expect_off("fan: someone in + 22 °C", ROOM, FAN, t0, seconds=15)

    c.say("== F2. someone in, it gets hot (30 °C) -> the fan switches on")
    t0 = time.monotonic()
    c.sim(ROOM, temp=30)
    c.expect_on("fan: someone in + 30 °C", ROOM, FAN, t0)
    lvl = c.state(ROOM, FAN).get("level")
    if lvl is not None:
        print(f"   fan level {lvl} % (the servo turns to it)")

    c.say("== F3. it cools down (24 °C) -> the fan switches off")
    t0 = time.monotonic()
    c.sim(ROOM, temp=24)
    got = wait_for(lambda: [s for s in c.switches(ROOM, FAN, t0) if s[0] == 0], 20)
    c.result("fan: cools to 24 °C -> off", bool(got),
             f"off by '{got[0][1]}' after {time.monotonic() - t0:.0f} s" if got else "still on after 20 s")

    c.say("== F4. hot (30 °C) but the room is empty -> the fan stays off")
    c.off(ROOM, FAN)
    c.sim(ROOM, presence=0)
    time.sleep(12)
    t0 = time.monotonic()
    c.sim(ROOM, temp=30)
    c.expect_off("fan: empty + 30 °C", ROOM, FAN, t0, seconds=15)

    c.say("== F5. night and hot, someone comes in -> the light AND the fan switch on")
    t0 = time.monotonic()
    c.sim(ROOM, lux=10)
    time.sleep(2)
    c.sim(ROOM, presence=1)
    c.expect_on("both: light on", ROOM, LIGHT, t0)
    c.expect_on("both: fan on", ROOM, FAN, t0, seconds=10)

    if fast:
        c.say(f"== F6. the room gets empty -> light and fan off after {fast[0]} s")
        t0 = time.monotonic()
        c.sim(ROOM, presence=0)
        wait = float(fast[0]) + 30
        for dev, name in ((LIGHT, "light"), (FAN, "fan")):
            got = wait_for(lambda: [s for s in c.switches(ROOM, dev, t0) if s[0] == 0], wait, 1)
            c.result(f"both: empty -> {name} off", bool(got),
                     f"off by '{got[0][1]}' after {time.monotonic() - t0:.0f} s" if got else "still on")
    else:
        c.say("== F6. (skipped) empty -> off: start the rules with --empty-off-s 10 to check it at once")


def bedroom_cases(c, args, fast):
    """The bedroom node: the bedroom light (MH LDR) and fan (servo), the bathroom light (FC-51 at the door,
    no window: dark at any hour)."""
    c.say("== B1. daytime, someone comes into the bedroom -> the light stays off")
    t0 = time.monotonic()
    c.sim(BROOM, presence=1)
    c.expect_off("bedroom: day + someone in", BROOM, BLIGHT, t0)

    c.say("== B2. night, the bedroom is empty -> nothing switches on")
    c.sim(BROOM, presence=0)
    time.sleep(15)
    t0 = time.monotonic()
    c.sim(BROOM, lux=10)
    c.expect_off("bedroom: night + empty", BROOM, BLIGHT, t0, seconds=15)

    c.say("== B3. night, someone comes into the bedroom -> the light switches on")
    t0 = time.monotonic()
    c.sim(BROOM, presence=1)
    c.expect_on("bedroom: night + someone comes in", BROOM, BLIGHT, t0)

    c.say("== B4. someone walks into the bathroom (no window: dark at any hour) -> the bathroom light switches on")
    t0 = time.monotonic()
    c.sim(BATH, presence=1)
    c.expect_on("bathroom: someone comes in", BATH, BATHLIGHT, t0)
    c.sim(BATH, presence=0)

    c.say("== B5. someone in the bedroom, 22 °C -> the fan stays off")
    c.off(BROOM, BFAN)
    t0 = time.monotonic()
    c.sim(BROOM, temp=22)
    c.expect_off("fan: someone in + 22 °C", BROOM, BFAN, t0, seconds=15)

    c.say("== B6. it gets hot (30 °C) -> the fan switches on")
    t0 = time.monotonic()
    c.sim(BROOM, temp=30)
    c.expect_on("fan: someone in + 30 °C", BROOM, BFAN, t0)

    c.say("== B7. it cools down (24 °C) -> the fan switches off")
    t0 = time.monotonic()
    c.sim(BROOM, temp=24)
    got = wait_for(lambda: [s for s in c.switches(BROOM, BFAN, t0) if s[0] == 0], 20)
    c.result("fan: cools to 24 °C -> off", bool(got),
             f"off by '{got[0][1]}' after {time.monotonic() - t0:.0f} s" if got else "still on after 20 s")

    if fast:
        c.say(f"== B8. the bedroom gets empty -> its light off after {fast[0]} s")
        t0 = time.monotonic()
        c.sim(BROOM, presence=0)
        got = wait_for(lambda: [s for s in c.switches(BROOM, BLIGHT, t0) if s[0] == 0], float(fast[0]) + 30, 1)
        c.result("bedroom: empty -> light off", bool(got),
                 f"off by '{got[0][1]}' after {time.monotonic() - t0:.0f} s" if got else "still on")
    else:
        c.say("== B8. (skipped) empty -> off: start the rules with --empty-off-s 10 to check it at once")

    c.say("== B9. hot (30 °C) but the bedroom is empty -> the fan stays off")
    c.off(BROOM, BFAN)
    c.sim(BROOM, presence=0)
    time.sleep(15)
    t0 = time.monotonic()
    c.sim(BROOM, temp=30)
    c.expect_off("fan: empty + 30 °C", BROOM, BFAN, t0, seconds=15)


def main():
    ap = argparse.ArgumentParser(description="Check the lights' decisions with the sensor simulation")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user", help=f"MQTT user (default: MQTT_USER, else {ENV_FILE})")
    ap.add_argument("--password")
    ap.add_argument("--long", action="store_true", help="also wait for 'empty room -> off' (about 11 min)")
    ap.add_argument("--empty-min", type=float, default=10, help="thresholds.empty_room_off_min (default 10)")
    ap.add_argument("--only", choices=("light", "fan"), help="only the light cases, or only the fan (+ light) cases")
    ap.add_argument("--node", choices=("living", "bedroom"), default="living",
                    help="living = living room + kitchen (default); bedroom = bedroom + bathroom")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    c = Check(args)
    bus = c.bus
    time.sleep(2)                                                # the retained messages arrive

    c.say("== who decides")
    who = deciders()
    for line in who:
        print("   " + line)
    running = [w for w in who if w.startswith("by hand") or w.endswith("(rules + AI)")]
    if not who:
        print("   (cannot tell here: no systemctl / pgrep)")
    elif not running:
        c.say("   NOTHING decides: start the service or the rules alone first (see pi/README.md)", RED)
    if len(running) > 1:
        # both log in to MQTT as "pi-automation": the broker throws one out each time the other connects, so
        # commands get lost and nothing works reliably (2026-12-16: the fan never moved)
        c.say("   TWO deciders at once: they knock each other off MQTT (same login name), nothing works reliably.\n"
              "   Stop them all:  sudo pkill -f pi/automation.py ; sudo systemctl stop smart-home-automation\n"
              "   then start ONE.", RED)
        sys.exit(1)
    if args.node == "living" and any(w.startswith("by hand") for w in who) \
            and not any("empty -> off after" in w for w in who):
        c.say("   the rules run without --empty-off-s: the kitchen stays occupied 20 min after a visit, so case 4\n"
              "   fails when you run this again within 20 min. Start the rules with --empty-off-s 10.", RED)
    node = args.node
    if bus.last(f"home/{node}/status") != "online":
        sys.exit(f"node {node} is not online")
    fast = [w.split("empty -> off after ", 1)[1].split(" s")[0] for w in who if "empty -> off after" in w]
    if node == "bedroom":
        return run_bedroom(c, args, fast)
    cfg = json.loads(bus.last(f"home/{node}/config") or "{}")
    confirm = ((cfg.get("rooms") or {}).get(KITCHEN) or {}).get("confirm_with")
    print(f"   node config v{cfg.get('version')}, kitchen confirm_with: {confirm!r}"
          + ("" if confirm else "  (old /config: run sudo bash pi/deploy/install.sh)"))

    c.say("== start: lights off, both rooms empty, temperature held at 22 °C")
    bus.publish(f"home/{node}/sim", {"clear": True})
    time.sleep(1)
    c.sim(ROOM, presence=0, lux=400, temp=22, hum=50)
    c.sim(KITCHEN, presence=0)
    c.off(ROOM, LIGHT)
    c.off(KITCHEN, KLIGHT)
    time.sleep(15)              # empty (the kitchen: --empty-off-s after its last motion); a press's hands-off ends

    if args.only != "fan":
        light_cases(c, args, fast)
    if args.only != "light":
        fan_cases(c, args, fast)

    c.say("== end: every simulation ends, lights and fan off")
    bus.publish(f"home/{node}/sim", {"clear": True})
    c.off(ROOM, FAN)
    c.off(ROOM, LIGHT)
    c.off(KITCHEN, KLIGHT)
    summary(c)


def run_bedroom(c, args, fast):
    bus = c.bus
    c.say("== start: bedroom + bathroom lights and the fan off, both rooms empty, day, 22 °C")
    bus.publish("home/bedroom/sim", {"clear": True})
    time.sleep(1)
    c.sim(BROOM, presence=0, lux=400, temp=22, hum=50)
    c.sim(BATH, presence=0)
    c.off(BROOM, BLIGHT)
    c.off(BROOM, BFAN)
    c.off(BATH, BATHLIGHT)
    time.sleep(15)
    bedroom_cases(c, args, fast)
    c.say("== end: every simulation ends, lights and fan off")
    bus.publish("home/bedroom/sim", {"clear": True})
    c.off(BROOM, BFAN)
    c.off(BROOM, BLIGHT)
    c.off(BATH, BATHLIGHT)
    summary(c)


def summary(c):
    ok = sum(1 for _, r in c.results if r)
    c.say(f"\n{ok} / {len(c.results)} PASS", GREEN if ok == len(c.results) else RED)
    if ok < len(c.results):
        print("hints: 'still off' = nothing decides (who decides, above), or the AI decided from your habits\n"
              "       (the rules alone: pi/automation.py --no-ai). 'switched ON by ai' = the AI, not a rule.\n"
              "       'by button' = a wall switch was pressed.")
    time.sleep(1)


if __name__ == "__main__":
    main()
