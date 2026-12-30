"""pi/live_status.py: what the live screen says about each part, with a clock the test moves by hand.
Run: python -m unittest discover -s pi/tests"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import live_status as L  # noqa: E402

SEED = json.loads((HERE.parent / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]
OUTSIDE = L.OFF


class LiveStatusTest(unittest.TestCase):
    def setUp(self):
        self.t = 1000.0
        self.h = L.House(SEED, self.t)
        self.h.broker(True, "", self.t)
        for node in ("living", "bedroom", "door"):
            rooms = {r: c for r, c in SEED["rooms"].items() if c.get("node") == node}
            self.say(f"home/{node}/config", json.dumps({"version": 2, "rooms": rooms}), True)

    def say(self, topic, payload, retained=False):
        self.h.feed(topic, payload, retained, self.t)

    def on(self, *nodes):
        for n in nodes or ("living", "bedroom", "door"):
            self.say(f"home/{n}/status", "online")

    def row(self, room, part):
        found = [r for b in self.h.boards(self.t) for r in b[4] if r.room == room and r.part.startswith(part)]
        self.assertEqual(len(found), 1, f"{room} / {part}: {[r.part for r in found]}")
        return found[0]

    def board(self, node):
        return next(b for b in self.h.boards(self.t) if b[0] == node)

    # ------------------------------------------------ every part has its line
    def test_every_part_is_listed_once(self):
        rows = [(r.room, r.part) for b in self.h.boards(self.t) for r in b[4]]
        self.assertEqual(len(rows), len(set(rows)))
        self.assertEqual([b[0] for b in self.h.boards(self.t)], ["living", "bedroom", "door"])
        for room, part in [("Living room", "Temperature DHT11"), ("Living room", "Light BH1750"), ("Living room", "Radar"),
                           ("Living room", "Motion FC-51"), ("Living room", "Fan servo"), ("Living room", "Fan meter"),
                           ("Living room", "Light LED"), ("Living room", "Fan wall switch"), ("Living room", "Light wall switch"),
                           ("Kitchen", "Motion FC-51"), ("Kitchen", "Light LED"), ("Kitchen", "Light wall switch"),
                           ("Bedroom", "Temperature DHT11"), ("Bedroom", "Light LDR"), ("Bedroom", "Radar"),
                           ("Bedroom", "Fan meter"), ("Bathroom", "Motion FC-51"), ("Bathroom", "Washer servo"),
                           ("Bathroom", "Washer meter"), ("Entrance", "Card reader"), ("Entrance", "Lock servo"),
                           ("Entrance", "Exit button"), ("Entrance", "Motion FC-51"), ("Entrance", "Camera"),
                           ("Whole house", "MAIN METER")]:
            self.row(room, part)
        self.assertEqual(self.row("Bathroom", "Washer meter").wire, "D21/D22 0x44")      # the real solder, not /config's
        self.assertEqual(self.row("Living room", "Fan servo").wire, "D25")
        self.assertEqual(self.row("Kitchen", "Light wall switch").wire, "D14")

    def test_no_config_uses_the_seed(self):
        h = L.House(SEED, 0)
        self.assertEqual([b[0] for b in h.boards(0)], ["living", "bedroom", "door"])
        self.assertEqual(L.House({}, 0).boards(0), [])

    # ------------------------------------------------ connected or not
    def test_board_states(self):
        self.assertIn("NEVER CONNECTED", self.board("living")[3])
        self.say("home/living/status", "offline", True)
        self.assertIn("OFFLINE", self.board("living")[3])
        self.on("living")
        self.assertEqual(self.board("living")[3], "POWERED, ONLINE")           # a first switch-on is not a restart
        self.t += 5
        self.say("home/living/status", "offline")
        self.say("home/living/status", "online")
        self.assertIn("came back 1 time in", self.board("living")[3])
        self.t += 400
        self.say("home/living/temp", "20")
        self.assertEqual(self.board("living")[3], "POWERED, ONLINE")           # old news

    def test_old_retained_value_is_not_connected(self):
        self.say("home/living/temp", "24.5", True)
        self.say("home/living/hum", "50", True)
        self.assertEqual(self.row("Living room", "Temperature").status, OUTSIDE)
        self.on("living")
        r = self.row("Living room", "Temperature")
        self.assertEqual((r.status, r.now), (L.WAIT, "(last: 24.5 °C   50 % humidity)"))
        self.t += 80
        self.assertEqual(self.row("Living room", "Temperature").status, L.BAD)

    def test_sensor_connected_then_unplugged(self):
        self.on("living")
        self.say("home/living/temp", "24.8")
        self.say("home/living/hum", "45")
        r = self.row("Living room", "Temperature")
        self.assertEqual((r.status, r.now, r.fix), (L.OK, "24.8 °C   45 % humidity", None))
        self.t += 70                                                            # an unchanged value comes every 60 s
        self.assertEqual(self.row("Living room", "Temperature").status, L.OK)
        self.t += 10
        self.assertEqual(self.row("Living room", "Temperature").status, L.BAD)
        self.say("home/living/temp", "24.9")
        self.say("home/living/hum", "45")
        self.assertEqual(self.row("Living room", "Temperature").status, L.OK)

    def test_impossible_value(self):
        self.on("living")
        for bad in ("nan", "inf", "abc", "150", ""):
            self.say("home/living/temp", bad)
            self.say("home/living/hum", "45")
            self.assertEqual(self.row("Living room", "Temperature").status, L.CHECK, bad)

    def test_board_goes_away(self):
        self.on("living")
        self.say("home/living/temp", "24")
        self.say("home/living/status", "offline")
        self.assertTrue(all(r.status == L.OFF for r in self.board("living")[4]))

    def test_broker_lost_and_back(self):
        self.on("living")
        self.say("home/living/temp", "24")
        self.say("home/living/hum", "40")
        self.h.broker(False, "connection lost", self.t)
        self.assertEqual(self.row("Living room", "Temperature").status, L.OFF)
        self.t += 500
        self.h.broker(True, "", self.t)
        self.assertEqual(self.row("Living room", "Temperature").status, L.WAIT)  # not a fault of the sensor

    # ------------------------------------------------ the parts that must prove themselves
    def test_motion_proves_itself(self):
        self.on("living")
        self.say("home/kitchen/pir", "0")
        self.assertEqual(self.row("Kitchen", "Motion").status, L.TEST)
        self.say("home/kitchen/pir", "1")
        r = self.row("Kitchen", "Motion")
        self.assertEqual((r.status, r.now), (L.TEST, "SOMEBODY - now go away, 30 s"))
        self.t += 35
        self.say("home/kitchen/pir", "0")
        self.assertEqual(self.row("Kitchen", "Motion").status, L.OK)
        self.say("home/kitchen/pir", "1")
        self.assertEqual(self.row("Kitchen", "Motion").now, "SOMEBODY")

    def test_empty_motion_pin(self):
        self.on("bedroom")                                   # the first 0 after a boot, then 1 for ever = no wire
        self.say("home/bathroom/pir", "0")
        for _ in range(3):
            self.t += 60
            self.say("home/bathroom/pir", "1")
        r = self.row("Bathroom", "Motion")
        self.assertEqual(r.status, L.CHECK)
        self.assertIn("D34", r.fix)
        self.say("home/bedroom/status", "online")            # it restarts: that first 0 must not count as "it works"
        self.say("home/bathroom/pir", "0")
        self.say("home/bathroom/pir", "1")
        self.assertEqual(self.row("Bathroom", "Motion").status, L.TEST)

    def test_radar_room_motion_is_never_claimed_without_usb(self):
        self.on("living")
        for v in "0101":
            self.say("home/living/pir", v)
        self.say("home/living/pir", "0")
        self.assertEqual(self.row("Living room", "Motion").status, L.TEST)
        self.h.usb_open("p")
        for line in ("MQTT connected as living (192.168.0.9)",
                     "wires: D18 35% (0 short) MOTION | D34 0% (0 short) clear | radar 3000 bytes, 100 frames"):
            self.h.usb_line("p", line, self.t)
        r = self.row("Living room", "Motion")
        self.assertEqual((r.status, r.now), (L.OK, "nobody (pin 35 %)"))
        self.say("home/kitchen/pir", "0")
        self.assertEqual(self.row("Kitchen", "Motion").status, L.TEST)

    def test_radar(self):
        self.on("living")
        self.say("home/living/mmwave", "1")
        self.assertEqual((self.row("Living room", "Radar").status, self.row("Living room", "Radar").now), (L.OK, "SOMEBODY"))
        self.say("home/living/mmwave", "")                   # its wire came loose
        r = self.row("Living room", "Radar")
        self.assertEqual((r.status, r.now), (L.BAD, ""))
        self.assertIn("5V", r.fix)

    def test_ldr_needs_a_change(self):
        self.on("bedroom")
        self.say("home/bedroom/lux", "60")
        self.assertEqual(self.row("Bedroom", "Light LDR").status, L.TEST)
        self.say("home/bedroom/lux", "0")
        self.assertEqual(self.row("Bedroom", "Light LDR").status, L.OK)
        self.say("home/bedroom/status", "online")
        self.say("home/bedroom/lux", "0")
        self.assertEqual(self.row("Bedroom", "Light LDR").status, L.CHECK)

    def test_simulated_value_is_not_the_sensor(self):
        self.on("living")
        self.say("home/living/sim/state", json.dumps({"kitchen": {"set": {"pir": 1}, "left_s": 60}}))
        self.say("home/kitchen/pir", "1")
        self.assertEqual(self.row("Kitchen", "Motion").status, L.CHECK)
        self.say("home/living/sim/state", "{}")
        self.say("home/kitchen/pir", "0")
        self.assertEqual(self.row("Kitchen", "Motion").status, L.TEST)

    def test_on_and_off(self):
        lamp = "home/living/living_light/state"
        self.on("living")
        self.assertEqual(self.row("Living room", "Light LED").status, L.WAIT)
        for v, want in ((1, "ON"), (0, "OFF")):
            self.say(lamp, json.dumps({"v": v}))
            self.assertEqual(self.row("Living room", "Light LED").status, want)
        self.say("home/living/living_fan/state", '{"v":1,"level":70,"src":"web"}')
        r = self.row("Living room", "Fan servo")
        self.assertEqual((r.status, r.now[:10]), ("ON", "level 70 %"))
        self.assertEqual(self.row("Living room", "Fan wall switch").status, L.TEST)
        self.say("home/living/living_fan/state", '{"v":1,"level":100,"src":"button"}')
        self.assertEqual(self.row("Living room", "Fan wall switch").status, L.OK)
        self.t += 5
        self.say("home/living/status", "offline")
        self.assertEqual(self.row("Living room", "Light LED").status, L.OFF)
        self.say("home/living/status", "online")             # it restarted: what it said before is not true any more
        self.assertEqual(self.row("Living room", "Light LED").status, L.WAIT)

    def test_boards_are_asked_for_their_states(self):
        self.assertEqual(self.h.to_ask(self.t), [])          # nobody is online
        self.on("living", "door")
        self.assertEqual(self.h.to_ask(self.t), [])          # a new board tells it by itself in a moment
        self.t += 2
        want = {"home/living/living_fan/set", "home/living/living_light/set", "home/kitchen/kitchen_light/set"}
        self.assertEqual(set(self.h.to_ask(self.t)), want)   # never the door: it would open
        self.assertEqual(self.h.to_ask(self.t), [])
        self.say("home/living/living_light/state", '{"v":0}')
        asked = 0
        for _ in range(60):
            self.t += 1
            topics = self.h.to_ask(self.t)
            self.assertNotIn("home/living/living_light/set", topics)
            asked += len(topics)
        self.assertEqual(asked, 2 * (L.ASK_TIMES - 1))
        self.assertEqual(self.row("Kitchen", "Light LED").status, L.CHECK)

    def test_a_normal_move_is_seen_by_the_meter(self):
        self.on("living")
        state, power = "home/living/living_fan/state", "home/living/living_fan/power"
        self.say(state, '{"v":0,"level":40}')
        self.say(power, '{"w":0.03}')
        self.assertIn("press t", self.row("Living room", "Fan servo").now)
        self.say(state, '{"v":1,"level":100}')
        self.assertIn("moving?", self.row("Living room", "Fan servo").now)
        self.t += 4
        self.say(power, '{"w":0.09}')
        self.assertIn("MOVED 4 s ago (0.03 -> 0.09 W)", self.row("Living room", "Fan servo").now)
        self.t += 60
        self.say(power, '{"w":0.03}')
        self.say(state, '{"v":1,"level":100}')               # the same angle again: no new move
        self.assertIn("MOVED 64 s ago", self.row("Living room", "Fan servo").now)
        self.say(state, '{"v":0,"level":100}')
        self.t += 12
        self.say(power, '{"w":0.04}')
        r = self.row("Living room", "Fan servo")
        self.assertEqual(r.status, "OFF")                    # not sure is not "it did not move"
        self.assertIn("too short", r.now)

    def shake(self, watts, answers=True, online=True, stop_after=None, before='{"v":0,"level":40}'):
        """The servo test with a pretended board: answers every /set, its meter says `watts` every 5 s."""
        self.on("living")
        self.say("home/living/living_fan/state", before)
        self.say("home/living/living_fan/power", '{"w":0.04}')
        sent, test = [], self

        def publish(topic, body):
            sent.append((topic, json.loads(body)))
            if answers:
                test.say("home/living/living_fan/state", body)

        class Stop:
            flag, last = False, 0

            def is_set(self):
                return self.flag

            def wait(self, seconds):
                test.t += seconds
                if watts is not None and test.t - self.last >= 5:
                    self.last = test.t
                    test.say("home/living/living_fan/power", json.dumps({"w": watts}))
                self.flag = self.flag or (stop_after is not None and len(sent) >= stop_after)
                return self.flag

        self.t += 1
        servo = self.h.servos("living")[0]
        L.test_servo(self.h, publish, *servo, Stop(), clock=lambda: self.t)
        self.assertTrue(all(t == "home/living/living_fan/set" and b["src"] == "test" for t, b in sent))
        return sent, self.row("Living room", "Fan servo")

    def test_servo_test_moved(self):
        sent, r = self.shake(0.4)
        self.assertEqual(r.status, "OFF")
        self.assertIn("MOVED (test 0 s ago: 0.04 -> 0.4 W)", r.now)
        self.assertEqual(sent[-1][1], {"v": 0, "level": 40, "src": "test"})     # back as it was
        self.assertEqual({b["v"] for _, b in sent[:-1]}, {0, 1})

    def test_servo_test_not_moving(self):
        _, r = self.shake(0.05)
        self.assertEqual(r.status, L.STUCK)
        self.assertIn("orange wire on D25", r.fix)

    def test_servo_test_no_current(self):
        _, r = self.shake(0.0)
        self.assertEqual(r.status, L.STUCK)
        self.assertIn("red wire", r.fix)

    def test_servo_test_that_proves_nothing(self):
        _, r = self.shake(None)
        self.assertEqual(r.status, "OFF")
        self.assertIn("no reading from its meter", r.now)

    def test_servo_test_board_silent(self):
        _, r = self.shake(0.05, answers=False)
        self.assertIn("did not answer", r.now)

    def test_servo_test_interrupted_puts_it_back(self):
        sent, r = self.shake(0.4, stop_after=3, before='{"v":1}')
        self.assertEqual(len(sent), 4)
        self.assertEqual(sent[-1][1], {"v": 1, "level": 70, "src": "test"})
        self.assertNotEqual(r.status, L.STUCK)

    def test_only_metered_servos_are_tested(self):
        self.on()
        for room, dev in (("living", "living_fan"), ("bedroom", "bedroom_fan"), ("bathroom", "washer"), ("living", "living_light")):
            self.say(f"home/{room}/{dev}/state", '{"v":0}')
        self.assertEqual([s[2] for s in self.h.servos()], ["living_fan", "bedroom_fan", "washer"])
        self.assertEqual([s[2] for s in self.h.servos("bedroom")], ["bedroom_fan", "washer"])
        self.assertEqual(self.h.servos("door"), [])

    def test_servo_without_current(self):
        self.on("living")
        self.say("home/living/living_fan/power", '{"w":0.0}')
        self.assertIn("draws nothing", self.row("Living room", "Fan meter").now)
        self.say("home/living/living_fan/power", '{"w":0.03}')
        self.assertEqual(self.row("Living room", "Fan meter").now, "0.03 W")

    def test_main_meter(self):
        self.on("living")
        self.say("home/hub/power", '{"w":2.1}')
        self.assertEqual(self.row("Whole house", "MAIN").status, L.OK)
        self.say("home/hub/power", '{"w":0.01}')
        self.assertEqual(self.row("Whole house", "MAIN").status, L.CHECK)
        self.t += 25
        self.assertEqual(self.row("Whole house", "MAIN").status, L.BAD)

    def test_silent_i2c_is_one_fault(self):
        self.on("living")
        self.t += 90
        self.say("home/living/temp", "24")
        fixes = [r.fix for r in self.board("living")[4] if "D21/D22" in r.wire]
        self.assertEqual(sum(f is not None for f in fixes), 1)
        self.assertIn("ALL the I2C", next(f for f in fixes if f))

    def test_door(self):
        self.on("door")
        self.assertEqual(self.row("Entrance", "Card reader").status, L.TEST)
        self.say("home/door/event", '{"type":"rfid","ok":true,"card":2}')
        self.assertEqual((self.row("Entrance", "Card reader").status, self.row("Entrance", "Card reader").now), (L.OK, "card 2: known"))
        self.say("home/door/event", '{"type":"rfid","ok":false,"n":1}')
        self.assertEqual(self.row("Entrance", "Card reader").now, "unknown card")
        self.say("home/door/event", '{"type":"exit_button","ok":true}')
        self.assertEqual(self.row("Entrance", "Exit button").status, L.OK)
        self.say("home/entrance/door_lock/state", '{"v":1,"src":"rfid"}')
        self.assertEqual(self.row("Entrance", "Lock servo").status, "OPEN")
        self.say("home/entrance/door_lock/state", '{"v":0,"src":"system"}')
        self.assertEqual(self.row("Entrance", "Lock servo").status, "LOCKED")
        self.h.usb_open("p")
        self.h.usb_line("p", "RC522: NO ANSWER - check its 7 wires and 3.3V", self.t)
        self.assertEqual(self.row("Entrance", "Card reader").status, L.BAD)
        for state, want in (("connected", L.OK), ("none", L.BAD), ("closed", L.CHECK), (None, L.WAIT)):
            self.h.system = {"camera": state}
            self.assertEqual(self.row("Entrance", "Camera").status, want)

    def test_lock_is_known_after_its_open_time(self):
        self.on("door")
        self.assertEqual(self.row("Entrance", "Lock servo").status, L.WAIT)
        self.t += 16                                         # open_s = 10: it would have locked itself by now
        self.assertEqual(self.row("Entrance", "Lock servo").status, "LOCKED")

    def test_usb_says_why_it_does_not_connect(self):
        self.h.usb_open("p")
        for line, want in (("=== room node living ===", "still connecting"),
                           ("WiFi: not connected (status 1)", "network not found"),
                           ("MQTT failed rc=-2 (4 = bad user/pass, 5 = not authorised, -2 = Pi not reachable)", "MQTT_HOST"),
                           ("MQTT failed rc=5 (4 = bad user/pass, 5 = not authorised, -2 = Pi not reachable)", "password")):
            self.h.usb_line("p", line, self.t)
            self.assertIn("POWERED (USB cable)", self.board("living")[3])
            self.assertIn(want, self.board("living")[3])

    # ------------------------------------------------ strange input never breaks it
    def test_garbage(self):
        self.on()
        self.h.usb_open("p")
        for topic in list(self.h.value) + ["home", "home/", "home//", "x", "home/living/living_fan/state",
                                           "home/living/living_fan/power", "home/living/sim/state", "home/door/event",
                                           "home/entrance/door_lock/state", "home/hub/power", "home/bedroom/lux",
                                           "home/living/mmwave", "home/kitchen/pir", "home/new/config"]:
            for body in ("", "null", "[]", "1", '"x"', "{", '{"w":null}', '{"v":[1]}', '{"rooms":[]}', '{"rooms":{"a":1}}',
                         '{"type":[1]}', '{"living":5}', '{"living":{"set":3}}', "\x1b[2J\x00", "\ufffd" * 50):
                self.say(topic, body)
                self.h.usb_line("p", body, self.t)
                L.draw(self.h, self.t)

    def test_screen(self):
        self.on("living")
        lines, n = L.draw(self.h, self.t)
        self.assertEqual(n, 3)
        for height in (6, 20, 35, 200):
            kept = L.fit(lines, height)
            self.assertLessEqual(len(kept), height)
            for line in kept:
                self.assertLessEqual(len(L.paint(line, 79, False)), 79)
        self.t += 90                                         # every hint is readable to its last word, also at 80 columns
        for width in (80, 100, 160):
            lines, _ = L.draw(self.h, self.t, width=width)
            text = " ".join(" ".join(L.paint(l, width - 1, False).split()) for k, l in lines if k == "fix")
            self.assertIn("plug back one by one)".split()[-1], text)
            self.assertNotIn("~", "".join(L.paint(l, width - 1, False) for k, l in lines if k == "row"))
        self.shake(0.4, before='{"v":1,"level":70}')         # the long verdict of a servo: not cut either
        for width in (80, 100):
            lines, _ = L.draw(self.h, self.t, only=1, width=width)
            text = " ".join(" ".join(L.paint(l, width - 1, False) for _, l in lines).split())
            self.assertIn("0.4 W)", text)
            self.assertNotIn("draws nothing", text)
        one, _ = L.draw(self.h, self.t, only=3)
        text = "\n".join(L.paint(l, 300, False) for _, l in one)
        self.assertIn("DOOR BOARD", text)
        self.assertNotIn("LIVING BOARD", text)

    def test_camera_link(self):
        head = "  sl  local_address rem_address   st\n"
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "tcp"
            for body, want in (("", "closed"), ("   0: 00000000:1F9B 00000000:0000 0A 0\n", "none"),
                               ("   0: 00000000:1F9B 00000000:0000 0A 0\n   1: 0A00A8C0:1F9B 1400A8C0:C001 01 0\n", "connected"),
                               ("   0: 00000000:1F90 00000000:0000 0A 0\n", "closed")):
                f.write_text(head + body)
                self.assertEqual(L.camera_link((str(f),)), want)
            self.assertIsNone(L.camera_link((str(Path(d) / "no"),)))


@unittest.skipUnless(sys.platform.startswith("linux"), "needs a Linux terminal (runs in CI and on the Pi)")
class LinuxTest(unittest.TestCase):
    def test_usb_cable(self):
        """A pseudo terminal instead of /dev/ttyUSB0: read, unplugged, plugged again."""
        import pty
        with tempfile.TemporaryDirectory() as d:
            h, stop = L.House(SEED, time.monotonic()), threading.Event()
            watch = L.UsbWatch(h, stop, folder=d)
            watch.start()
            try:
                for _ in range(2):
                    master, slave = pty.openpty()
                    link = Path(d) / "ttyUSB0"
                    link.symlink_to(os.ttyname(slave))
                    self.wait(lambda: h.usb)
                    os.write(master, b"\xff\xfe junk\n=== room node bedroom ===\r\nI2C found: 0x40")
                    os.write(master, b" 0x44\r\n")
                    self.wait(lambda: (h.usb_of("bedroom") or {}).get("i2c") == ["0x40", "0x44"])
                    link.unlink()
                    os.close(slave)
                    os.close(master)
                    self.wait(lambda: not h.usb)
            finally:
                stop.set()
                watch.join(5)
            self.assertFalse(watch.is_alive())

    def test_real_terminal(self):
        """The program itself in a terminal, no broker: it draws, takes keys, and gives the terminal back."""
        import pty
        import select
        import termios
        pid, fd = pty.fork()
        if pid == 0:
            os.environ["TERM"] = "xterm"
            os.execv(sys.executable, [sys.executable, str(HERE / "live_status.py"), "--port", "1", "--every", "0.5",
                                      "--user", "x", "--password", "y"])
        out, before, end = b"", termios.tcgetattr(fd)[3], time.monotonic() + 20

        def read_until(word):
            nonlocal out
            while word not in out and time.monotonic() < end:
                if select.select([fd], [], [], 0.2)[0]:
                    try:
                        out += os.read(fd, 65536)
                    except OSError:
                        break
            self.assertIn(word, out, out[-3000:].decode("utf-8", "replace"))

        read_until(b"NOT CONNECTED - Mosquitto does not answer")
        read_until(b"LIVING BOARD")
        out = b""
        os.write(fd, b"3")
        time.sleep(1)
        read_until(b"DOOR BOARD")
        os.write(fd, b"t")                                   # no board is there: it must say so, not stop
        read_until(b"no servo to test")
        os.write(fd, b"\x1b[A")                              # an arrow key must not stop it
        time.sleep(1)
        os.write(fd, b"q")
        read_until(b"\x1b[?1049l")
        after = termios.tcgetattr(fd)[3]
        while select.select([fd], [], [], 1)[0]:
            try:
                if not os.read(fd, 65536):
                    break
            except OSError:
                break
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0)
        self.assertEqual(before & (termios.ICANON | termios.ECHO), after & (termios.ICANON | termios.ECHO))

    def wait(self, fn, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if fn():
                return
            time.sleep(0.05)
        self.fail("nothing happened in time")


if __name__ == "__main__":
    unittest.main()
