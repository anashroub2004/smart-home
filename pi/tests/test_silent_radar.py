"""A radar whose wire came loose: the board sends an empty home/<room>/mmwave, and its last word must not count for
ever (2026-12-30: the living room stayed "occupied", and the kitchen waits for that radar's "yes").
Run: python -m unittest discover -s pi/tests"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import house_state  # noqa: E402

CONFIG = json.loads((HERE.parent / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]


class Heard(house_state.Listener):
    def __init__(self):
        self.readings = {}

    def reading(self, key, value):
        self.readings[key] = value


class SilentRadarTest(unittest.TestCase):
    def setUp(self):
        self.t = 1_000_000.0
        self.heard = Heard()
        self.hs = house_state.HouseState(CONFIG, self.heard, clock=lambda: self.t)

    def say(self, topic, payload):
        self.hs.handle(f"home/{topic}", payload)

    def occ(self, rid):
        return self.hs.rooms[rid]["occ"]

    def test_the_last_one_does_not_hold_the_room(self):
        self.say("living/mmwave", "1")
        self.assertEqual(self.occ("living"), 1)
        self.say("living/mmwave", "")
        self.assertEqual(self.occ("living"), 0)
        self.assertNotIn("mmwave", self.hs.public_room("living"))
        self.assertEqual(self.heard.readings["living/mmwave"], 0)

    def test_the_fc51_takes_over(self):
        self.say("living/mmwave", "")
        self.say("living/pir", "1")
        self.assertEqual(self.occ("living"), 1)
        self.say("living/pir", "0")
        self.t += 3600
        self.hs.check_holds()
        self.assertEqual(self.occ("living"), 0)

    def test_the_kitchen_does_not_wait_for_it(self):
        self.say("living/mmwave", "0")
        self.t += 600
        self.say("kitchen/pir", "1")
        self.assertEqual(self.occ("kitchen"), 0, "nobody near a working radar: a false detection")
        self.say("kitchen/pir", "0")
        self.say("living/mmwave", "")
        self.say("kitchen/pir", "1")
        self.assertEqual(self.occ("kitchen"), 1)

    def test_it_comes_back(self):
        self.say("living/mmwave", "")
        self.say("living/mmwave", "1")
        self.assertEqual(self.occ("living"), 1)
        self.say("living/mmwave", "0")
        self.assertEqual(self.occ("living"), 0)

    def test_a_broken_number_changes_nothing(self):
        self.say("living/mmwave", "1")
        self.say("living/mmwave", "nan")
        self.assertEqual(self.occ("living"), 1)


if __name__ == "__main__":
    unittest.main()
