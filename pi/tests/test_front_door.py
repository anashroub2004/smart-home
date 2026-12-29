"""The front door of seed 9 (RC522 + FC-51 outside + exit button): what the Pi makes of the door board's messages.
Run: python -m unittest discover -s pi/tests"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
for p in (str(HERE.parent), str(HERE), str(HERE / "tests")):
    sys.path.insert(0, p)
import automation  # noqa: E402
import fake_nodes  # noqa: E402
import security  # noqa: E402
import sim_house  # noqa: E402
from firebase_writer import Writer  # noqa: E402
from house_state import HouseState  # noqa: E402
from test_security import CONFIG, Clock, FlakyDB, con  # noqa: E402

CARD = {"type": "rfid", "ok": True, "card": 1}


class Visitor(unittest.TestCase):
    def setUp(self):
        security.say = lambda *a: None
        self.clock, self.db = Clock(), FlakyDB()
        self.svc = security.Service(Writer(self.db), con(), CONFIG, SimpleNamespace(host="x", port=0))
        self.svc.clock = self.svc.out.clock = self.svc.sec.clock = self.clock

    def mqtt(self, topic, body, retain=False):
        self.svc.on_message(None, None, SimpleNamespace(topic=topic, payload=str(body).encode(), retain=retain))

    def motion(self, v, retain=False):
        self.mqtt("home/entrance/pir", v, retain)

    def event(self, ev):
        self.mqtt("home/door/event", json.dumps(ev))

    def wait(self, s):
        for _ in range(int(s * 5)):
            self.clock.t += 0.2
            self.svc.sec.tick()

    def alerts(self):
        self.svc.flush()
        return [a["level"] for a in (self.db.get("alerts") or {}).values()]

    def test_somebody_waits_5_seconds(self):
        self.motion(1)
        self.wait(4)
        self.assertEqual(self.alerts(), [])
        self.wait(2)
        self.assertEqual(self.alerts(), ["info"])
        self.motion(1)                                   # the board's heartbeat: still the same person
        self.wait(60)
        self.assertEqual(self.alerts(), ["info"])
        self.motion(0)
        self.motion(1)
        self.wait(6)
        self.assertEqual(self.alerts(), ["info", "info"])

    def test_the_owner_with_a_card_is_no_visitor(self):
        self.motion(1)
        self.wait(3)
        self.event(CARD)
        self.wait(60)
        self.assertEqual(self.alerts(), [])

    def test_going_out_is_no_visitor(self):
        self.event({"type": "exit_button", "ok": True})
        self.wait(4)
        self.motion(1)
        self.wait(20)
        self.assertEqual(self.alerts(), [])

    def test_an_unknown_card_gives_only_its_own_alert(self):
        self.motion(1)
        self.wait(2)
        self.event({"type": "rfid", "ok": False, "n": 1})
        self.wait(20)
        self.assertEqual(self.alerts(), ["warning"])

    def test_a_restart_of_the_service_is_no_visitor(self):
        self.motion(1, retain=True)
        self.wait(20)
        self.assertEqual(self.alerts(), [])

    def test_the_visitors_photo(self):
        self.svc.sec.take_photo = lambda: "anBn"
        self.motion(1)
        self.wait(6)
        self.svc.flush()
        alert = next(iter(self.db.get("alerts").values()))
        self.assertEqual(list(self.db.get("door_photos")), alert["photos"])


class House(unittest.TestCase):
    def test_a_card_means_somebody_came_home(self):
        a = SimpleNamespace(clock=lambda: 1000.0, door_entry_at=None, door_exit_at=None)
        automation.Automation.door_event(a, {"type": "rfid", "ok": False, "n": 1})
        self.assertIsNone(a.door_entry_at)
        automation.Automation.door_event(a, CARD)
        self.assertEqual(a.door_entry_at, 1000.0)

    def test_somebody_outside_is_not_in_the_house(self):
        hs = HouseState(CONFIG)
        before = json.dumps(hs.rooms)
        self.assertFalse(hs.handle("home/entrance/pir", "1"))
        self.assertEqual(json.dumps(hs.rooms), before)

    def test_the_old_door_in_config_gets_the_new_parts(self):
        old = json.loads(json.dumps(CONFIG))
        old["seed"], door = 8, old["rooms"]["entrance"]
        door["hardware"] = ["R503 fingerprint", "4x4 keypad", "SG90 servo (lock)", "Buzzer"]
        door["devices"]["door_lock"].update(name="My door", caps={"lock": {"open_s": 5}, "energy": "none"}, hw={"out": "servo", "pin": 18})
        new, _, skipped = sim_house.upgrade_config(old, CONFIG)
        lock = new["rooms"]["entrance"]["devices"]["door_lock"]
        self.assertEqual((lock["caps"]["lock"]["open_s"], lock["hw"]["pin"], lock["name"], skipped), (10, 25, "My door", []))
        self.assertIn("RC522 RFID", new["rooms"]["entrance"]["hardware"])


if __name__ == "__main__":
    unittest.main()
