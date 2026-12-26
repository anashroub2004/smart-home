"""A room, device, board or sensor removed in the app while the services run (house_state.forget_removed)."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT)]

from house_state import HouseState  # noqa: E402

SEED = json.loads((ROOT / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]


class RemovedFromConfig(unittest.TestCase):
    def setUp(self):
        self.cfg = copy.deepcopy(SEED)
        self.h = HouseState(copy.deepcopy(SEED))

    def test_room(self):
        self.h.handle("home/bathroom/pir", "1")
        del self.cfg["rooms"]["bathroom"]
        self.h.load_config(self.cfg)
        self.h.check_holds()                                        # was: KeyError, the service stopped
        self.assertFalse(self.h.handle("home/bathroom/pir", "0"))   # a late message is ignored
        self.assertFalse(self.h.handle("home/bathroom/washer/power", '{"w": 1}'))
        self.assertNotIn("bathroom", self.h.rooms)
        self.assertNotIn("washer", self.h.devices)
        self.h.values()

    def test_device_leaves_the_power_estimate(self):
        self.h.handle("home/living/living_fan/power", '{"w": 1.5}')
        before = self.h.power()[0]
        del self.cfg["rooms"]["living"]["devices"]["living_fan"]
        self.h.load_config(self.cfg)
        self.assertAlmostEqual(before - self.h.power()[0], 1.5)

    def test_a_broken_reading_is_ignored(self):
        self.h.handle("home/living/temp", "24.5")
        self.h.handle("home/living/hum", "50")
        for bad in ("nan", "inf", "-127", "999", "abc", ""):        # a broken sensor or wire
            self.h.handle("home/living/temp", bad)
            self.h.handle("home/living/hum", bad)                    # was: OverflowError, the brain went deaf
        self.h.handle("home/living/living_fan/power", '{"w": NaN}')
        self.assertEqual((self.h.rooms["living"]["temp"], self.h.rooms["living"]["hum"]), (24.5, 50))
        self.assertNotIn("watts", self.h.devices["living_fan"])

    def test_board(self):
        del self.cfg["nodes"]["door"]
        self.h.load_config(self.cfg)
        self.assertFalse(self.h.handle("home/door/status", "online"))

    def test_sensor(self):
        self.h.handle("home/living/temp", "24.5")
        self.h.handle("home/living/mmwave", "1")
        room = self.cfg["rooms"]["living"]
        room["sensors"] = ["lux", "occ"]
        room["hardware"] = ["BH1750", "FC-51 motion"]
        self.h.load_config(self.cfg)
        self.assertNotIn("temp", self.h.rooms["living"])
        self.assertNotIn("mmwave", self.h.rooms["living"])

    def test_nothing_removed_keeps_everything(self):
        self.h.handle("home/living/temp", "24.5")
        self.h.handle("home/living/mmwave", "1")
        self.h.load_config(copy.deepcopy(SEED))
        self.assertEqual(self.h.rooms["living"]["temp"], 24.5)
        self.assertEqual(self.h.rooms["living"]["mmwave"], 1)


if __name__ == "__main__":
    unittest.main()
