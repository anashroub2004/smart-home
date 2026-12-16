"""Sensor simulation on the real mockup (pi/sensor_sim.py, docs/contract.md "home/<node>/sim"): the rules of a
/sim message, the node's sim/state, and the Pi keeping simulated readings out of the AI's history.
Run: python -m unittest discover -s pi/tests"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "deploy"))
import house_state  # noqa: E402
import sensor_sim  # noqa: E402
from mqtt_setup import acl_text  # noqa: E402

CONFIG = json.loads((HERE.parent / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]
KINDS = {"living": {"temp", "hum", "lux", "mmwave", "pir"}, "kitchen": {"pir"}}


class SimMessageTest(unittest.TestCase):
    def setUp(self):
        self.sims = {}

    def test_presence_sets_both_and_a_named_kind_wins(self):
        sensor_sim.apply(self.sims, {"room": "living", "presence": 1, "pir": 0, "lux": 20}, KINDS, now=0)
        self.assertEqual(self.sims["living"]["set"], {"mmwave": 1, "pir": 0, "lux": 20.0})
        self.assertEqual(self.sims["living"]["until"], sensor_sim.DEFAULT_TTL_S)

    def test_only_kinds_the_room_has(self):
        sensor_sim.apply(self.sims, {"room": "kitchen", "presence": 1, "lux": 5}, KINDS, now=0)
        self.assertEqual(self.sims["kitchen"]["set"], {"pir": 1})

    def test_null_is_the_real_sensor_again_and_missing_is_unchanged(self):
        sensor_sim.apply(self.sims, {"room": "living", "lux": 20, "temp": 30}, KINDS, now=0)
        sensor_sim.apply(self.sims, {"room": "living", "lux": None}, KINDS, now=10)
        self.assertEqual(self.sims["living"]["set"], {"temp": 30.0})
        sensor_sim.apply(self.sims, {"room": "living", "temp": None}, KINDS, now=20)
        self.assertNotIn("living", self.sims)                        # nothing chosen any more: room is real

    def test_ttl_is_clamped_and_counts_from_each_change(self):
        sensor_sim.apply(self.sims, {"room": "living", "lux": 20, "ttl_s": 99999}, KINDS, now=100)
        self.assertEqual(self.sims["living"]["until"], 100 + sensor_sim.MAX_TTL_S)
        sensor_sim.apply(self.sims, {"room": "living", "lux": 30, "ttl_s": 60}, KINDS, now=200)
        self.assertEqual(self.sims["living"]["until"], 260)

    def test_clear_one_room_or_all(self):
        sensor_sim.apply(self.sims, {"room": "living", "lux": 20}, KINDS, now=0)
        sensor_sim.apply(self.sims, {"room": "kitchen", "pir": 1}, KINDS, now=0)
        self.assertEqual(sensor_sim.apply(self.sims, {"room": "kitchen", "clear": True}, KINDS), ["kitchen"])
        self.assertEqual(sensor_sim.apply(self.sims, {"clear": True}, KINDS), ["living"])
        self.assertEqual(self.sims, {})

    def test_unknown_room_and_bad_values_are_ignored(self):
        self.assertEqual(sensor_sim.apply(self.sims, {"room": "garage", "lux": 1}, KINDS), [])
        sensor_sim.apply(self.sims, {"room": "living", "lux": "dark", "pir": True}, KINDS)
        self.assertEqual(self.sims, {})

    def test_expire_and_state(self):
        sensor_sim.apply(self.sims, {"room": "living", "lux": 20, "presence": 1, "ttl_s": 60}, KINDS, now=0)
        body = sensor_sim.state(self.sims, {"living": {"lux": 90.0, "mmwave": 1, "pir": 0, "temp": 15}}, now=20)
        self.assertEqual(body, {"living": {"set": {"lux": 20.0, "mmwave": 1, "pir": 1},
                                           "real": {"lux": 90.0, "mmwave": 1, "pir": 0}, "left_s": 40}})
        self.assertEqual(sensor_sim.expire(self.sims, now=59), [])
        self.assertEqual(sensor_sim.expire(self.sims, now=60), ["living"])
        self.assertEqual(sensor_sim.state(self.sims, {}), {})


class PiSideTest(unittest.TestCase):
    def setUp(self):
        self.hs = house_state.HouseState(CONFIG, clock=lambda: 1000.0)

    def test_simulated_keys_rooms_and_devices(self):
        self.hs.handle("home/living/sim/state", json.dumps({"living": {"set": {"lux": 20, "pir": 1}, "left_s": 5}}))
        for key in ("living/lux", "living/pir", "living/occ", "device/living_light", "power/living_fan"):
            self.assertTrue(self.hs.is_simulated(key), key)
        for key in ("living/temp", "kitchen/pir", "device/kitchen_light", "bedroom/lux"):
            self.assertFalse(self.hs.is_simulated(key), key)

    def test_an_empty_state_ends_it(self):
        self.hs.handle("home/living/sim/state", json.dumps({"living": {"set": {"lux": 20}}}))
        self.hs.handle("home/living/sim/state", "{}")
        self.assertFalse(self.hs.is_simulated("living/lux"))

    def test_sim_state_is_not_a_device_or_a_sensor(self):
        self.assertTrue(self.hs.handle("home/living/sim/state", "{}"))
        self.assertNotIn("sim", self.hs.devices)

    def test_simulated_values_still_drive_the_house(self):
        """The rules must see the chosen value (that is the point): only the AI's history skips it."""
        self.hs.handle("home/living/sim/state", json.dumps({"living": {"set": {"lux": 20}}}))
        self.hs.handle("home/living/lux", "20")
        self.assertEqual(self.hs.room_lux("living"), 20)


class AclTest(unittest.TestCase):
    def test_each_node_reads_its_sim_and_writes_its_state(self):
        acl = acl_text(CONFIG)
        for node in CONFIG["nodes"]:
            block = acl.split(f"user {node}\n", 1)[1].split("\n\n", 1)[0]
            self.assertIn(f"topic read home/{node}/sim\n", block + "\n")
            self.assertIn(f"topic write home/{node}/sim/state", block)


if __name__ == "__main__":
    unittest.main()
