"""The main meter (INA226 0x44 right after the 5V supply, decision 2026-12-07): home/hub/power {"w": ...}.
/home_state/power_w is what it measures, base_w = that minus the devices; without it, the estimate as before.
Run: python -m unittest discover -s pi/tests"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import house_state  # noqa: E402
import mqtt_ingest  # noqa: E402
import outbox  # noqa: E402
from ai import store  # noqa: E402
from firebase_writer import Writer  # noqa: E402
from test_security import FlakyDB  # noqa: E402

CONFIG = json.loads((HERE.parent / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]


class MainMeterTest(unittest.TestCase):
    def setUp(self):
        self.t = 1_000_000.0
        mqtt_ingest.say = outbox.say = lambda *a: None
        self.db = FlakyDB()
        self.ing = mqtt_ingest.Ingest(Writer(self.db), store.connect(":memory:"), CONFIG,
                                      SimpleNamespace(verbose=False, memory=False),
                                      clock=SimpleNamespace(now=lambda: self.t, ready=SimpleNamespace(is_set=lambda: True)))
        self.msg("home/bedroom/status", "online")
        self.msg("home/living/living_fan/power", json.dumps({"w": 2.0}))

    def msg(self, topic, payload):
        self.ing.on_message(None, None, SimpleNamespace(topic=topic, payload=payload.encode()))

    def home_state(self):
        self.assertTrue(self.ing.flush())
        hs = self.db.root["home_state"]
        return hs["power_w"], hs["base_w"]

    def test_the_seed_puts_the_meter_on_the_bedroom_node(self):
        self.assertIn("0x44", CONFIG["nodes"]["bedroom"]["i2c"])

    def test_without_the_meter_the_estimate(self):
        self.assertEqual(self.home_state(), (round(house_state.BASE_W + 2.0, 2), house_state.BASE_W))

    def test_with_the_meter_what_it_measures(self):
        self.msg("home/hub/power", json.dumps({"w": 11.5}))
        self.assertEqual(self.home_state(), (11.5, 9.5))          # base = measured - the fan's own INA226

    def test_a_silent_meter_falls_back_to_the_estimate(self):
        self.msg("home/hub/power", json.dumps({"w": 11.5}))
        self.home_state()
        self.t += house_state.HUB_FRESH_S + 1
        self.ing.check_holds()
        self.assertEqual(self.home_state(), (round(house_state.BASE_W + 2.0, 2), house_state.BASE_W))

    def test_a_broken_reading_is_ignored(self):
        self.msg("home/hub/power", json.dumps({"w": -3}))
        self.msg("home/hub/power", "not json")                    # logged, the MQTT thread goes on
        self.assertEqual(self.home_state(), (round(house_state.BASE_W + 2.0, 2), house_state.BASE_W))


if __name__ == "__main__":
    unittest.main()
