"""Rooms without a radar (docs/seed.json seed 4): the FC-51 sends motion — 1 while it sees something, 0 thirty
seconds after the last detection — and the Pi decides who is inside (pi/house_state.py).
    bathroom  FC-51 at the door ("doorway"): in after a pass, out after the next one
    kitchen   FC-51 motion: occupied for the room's pir_hold_s after the last detection
Run: python -m unittest discover -s pi/tests"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import house_state  # noqa: E402

CONFIG = json.loads((HERE.parent / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]
EMPTY_OFF_S = CONFIG["thresholds"]["empty_room_off_min"] * 60


class Fc51RoomsTest(unittest.TestCase):
    def setUp(self):
        self.t = 1_000_000.0
        self.hs = house_state.HouseState(CONFIG, clock=lambda: self.t)
        self.pulses = []                       # (time the node sends 0, room)

    def see(self, room):
        """The FC-51 sees someone now: the node sends 1, and 0 thirty seconds later."""
        self.hs.handle(f"home/{room}/pir", "1")
        self.pulses.append((self.t + 30, room))

    def wait(self, seconds):
        """Time passes like on the Pi: pending 0s arrive, check_holds every 5 s.
        -> the longest time the room was empty while the clock ran (seconds), per room."""
        empty_for, since = {}, {}
        end = self.t + seconds
        while self.t < end:
            self.t = min(end, self.t + 5)
            for p in [p for p in self.pulses if p[0] <= self.t]:
                self.pulses.remove(p)
                self.hs.handle(f"home/{p[1]}/pir", "0")
            self.hs.check_holds()
            for rid in ("kitchen", "bathroom"):
                if self.occ(rid):
                    since.pop(rid, None)
                else:
                    since.setdefault(rid, self.t)
                    empty_for[rid] = max(empty_for.get(rid, 0), self.t - since[rid])
        return empty_for

    def occ(self, rid):
        return self.hs.rooms[rid]["occ"]

    def test_seed_marks_the_rooms(self):
        rooms = CONFIG["rooms"]
        self.assertTrue(house_state.doorway_room(rooms["bathroom"]))
        self.assertFalse(house_state.doorway_room(rooms["kitchen"]))
        self.assertFalse(house_state.doorway_room(rooms["living"]))

    def test_long_shower_keeps_the_bathroom_occupied(self):
        """The bug found on 2026-12-12: 20 min in the bathroom -> light off at minute 15 with you inside."""
        self.see("bathroom")
        self.assertEqual(self.occ("bathroom"), 1)
        empty = self.wait(45 * 60)
        self.assertEqual(empty.get("bathroom", 0), 0, "the bathroom went empty with someone inside")
        self.see("bathroom")                                  # out through the door
        self.assertEqual(self.occ("bathroom"), 0)

    def test_lingering_at_the_door_is_one_pass(self):
        self.see("bathroom")
        self.wait(10)
        self.see("bathroom")                                  # still in front of it: the node's 1 continues
        self.wait(10)
        self.see("bathroom")
        self.wait(10 * 60)
        self.assertEqual(self.occ("bathroom"), 1)

    def test_seen_elsewhere_means_out_of_the_bathroom(self):
        self.see("bathroom")
        self.wait(5 * 60)
        self.see("kitchen")                                   # a missed pass: he is in the kitchen now
        self.assertEqual(self.occ("bathroom"), 0)
        self.assertEqual(self.occ("kitchen"), 1)
        self.wait(5 * 60)
        self.see("bathroom")                                  # and back in: a new visit, not a way out
        self.assertEqual(self.occ("bathroom"), 1)

    def test_a_radar_does_not_end_the_visit(self):
        """A radar can see through a 12 mm wall: the bedroom radar seeing someone is not a way out."""
        self.see("bathroom")
        self.hs.handle("home/bedroom/mmwave", "1")
        self.hs.handle("home/bedroom/pir", "1")
        self.assertEqual(self.occ("bathroom"), 1)

    def test_a_missed_pass_ends_after_the_longest_visit(self):
        self.see("bathroom")
        self.wait(house_state.DOOR_MAX_S + 10)
        self.assertEqual(self.occ("bathroom"), 0)

    def test_kitchen_uses_its_own_hold(self):
        hold = CONFIG["rooms"]["kitchen"]["pir_hold_s"]
        self.assertGreater(hold, CONFIG["thresholds"]["pir_hold_s"])
        self.see("kitchen")
        self.wait(hold - 10)
        self.assertEqual(self.occ("kitchen"), 1)
        self.wait(20)
        self.assertEqual(self.occ("kitchen"), 0)

    def test_cooking_25_min_keeps_the_kitchen_light(self):
        """In, 25 min at the stove (out of the FC-51's reach), out: the 'off when empty' rule would need
        empty_room_off_min of emptiness before the person leaves — it must not get it."""
        self.see("kitchen")
        empty = self.wait(25 * 60)
        self.assertLess(empty.get("kitchen", 0), EMPTY_OFF_S)


class KitchenLightSensorTest(unittest.TestCase):
    def test_the_kitchen_uses_the_living_room_sensor_whatever_the_key_order(self):
        """Firebase sorts the /config keys: "bedroom" comes first, and the kitchen read the bedroom's 250 lx."""
        cfg = json.loads(json.dumps(CONFIG))
        cfg["rooms"] = dict(sorted(cfg["rooms"].items()))
        hs = house_state.HouseState(cfg, clock=lambda: 0.0)
        hs.handle("home/bedroom/lux", "250")
        hs.handle("home/living/lux", "10")
        self.assertEqual(house_state.lux_sources(cfg, "kitchen")[0], "living")
        self.assertEqual(hs.room_lux("kitchen"), 10)
        self.assertEqual(hs.room_lux("bathroom"), 0)              # windowless


class KitchenNeedsTheRadarTest(Fc51RoomsTest):
    """seed 6 (2026-12-16): the kitchen's FC-51 counts only if the living room radar saw someone in the last 60 s."""

    def radar(self, v):
        self.hs.handle("home/living/mmwave", str(v))

    def test_seed_links_the_kitchen_to_the_living_radar(self):
        self.assertEqual(CONFIG["rooms"]["kitchen"].get("confirm_with"), "living")

    def test_radar_sees_someone_then_fc51_is_an_entry(self):
        self.radar(1)
        self.see("kitchen")
        self.assertEqual(self.occ("kitchen"), 1)

    def test_walked_past_the_radar_a_moment_ago(self):
        self.radar(1)
        self.wait(20)
        self.radar(0)                    # out of the radar's view, into the kitchen
        self.wait(30)
        self.see("kitchen")
        self.assertEqual(self.occ("kitchen"), 1)

    def test_fc51_with_nobody_near_the_radar_is_ignored(self):
        self.radar(1)
        self.radar(0)
        self.wait(120)                   # nobody seen for 2 min
        self.see("kitchen")
        self.wait(5)
        self.assertEqual(self.occ("kitchen"), 0)

    def test_the_kitchen_still_empties_after_its_hold(self):
        self.radar(1)
        self.see("kitchen")
        self.wait(CONFIG["rooms"]["kitchen"]["pir_hold_s"] + 30)
        self.assertEqual(self.occ("kitchen"), 0)

    def test_occupied_while_the_sensor_stays_1(self):
        """Seen on the mockup with the simulation (sensor held at 1) and the test hold of 10 s: the kitchen went
        empty 10 s after the first 1 and the light flickered. While it says 1 someone is there."""
        self.hs.hold_s = 10
        self.radar(1)
        self.hs.handle("home/kitchen/pir", "1")
        self.wait(60)
        self.assertEqual(self.occ("kitchen"), 1)
        self.hs.handle("home/kitchen/pir", "0")         # the hold (from the last 1) is long over: empty now
        self.wait(5)
        self.assertEqual(self.occ("kitchen"), 0)

    def test_no_radar_reading_yet_means_no_check(self):
        self.see("kitchen")              # the living node is offline / just started: do not block the kitchen
        self.assertEqual(self.occ("kitchen"), 1)

    def test_an_ignored_detection_does_not_end_a_bathroom_visit(self):
        self.see("bathroom")
        self.wait(60)
        self.radar(0)
        self.wait(120)
        self.see("kitchen")              # false: nobody walked there
        self.wait(5)
        self.assertEqual(self.occ("bathroom"), 1)


if __name__ == "__main__":
    unittest.main()
