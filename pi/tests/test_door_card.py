"""Card reader and door camera: security.py, firebase_writer.py and the simulator's door demo."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT)]

from door_demo import PARTS, DoorDemo  # noqa: E402
from firebase_writer import Writer, now_ms  # noqa: E402
from memory_db import MemoryDB  # noqa: E402
from rest_db import RestDB  # noqa: E402
from security import Security  # noqa: E402

CONFIG = json.loads((ROOT / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]


class Cards(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDB()
        self.sec = Security(Writer(self.db), json.loads(json.dumps(CONFIG)), take_photo=lambda: "anBn")
        t = iter(range(now_ms(), now_ms() + 10**6, 1000))
        self.sec.now_ms = lambda: next(t)

    def bad(self, n):
        self.sec.on_door_event({"type": "rfid", "ok": False, "n": n})

    def alerts(self):
        return list((self.db.get("alerts") or {}).values())

    def test_known_card_opens(self):
        self.sec.on_door_event({"type": "rfid", "ok": True, "card": 1})
        entry = list(self.db.get("access_log").values())[0]
        self.assertEqual((entry["method"], entry["ok"], entry["who"]), ("rfid", True, "Owner"))
        self.assertEqual(self.sec.door["last_open"]["method"], "rfid")

    def test_third_unknown_card_is_the_red_alarm(self):
        for n in (1, 2, 3):
            self.bad(n)
        a = self.alerts()
        self.assertEqual([x["level"] for x in a], ["warning", "warning", "critical"])
        self.assertEqual(len(a[2]["photos"]), 3)
        self.assertEqual(a[2]["photos"][2], a[0]["photos"][0])              # newest first
        self.assertTrue(set(a[2]["photos"]) <= set(self.db.get("door_photos")))
        self.assertEqual(self.sec.door["lockout_until"], 0)                 # cards never lock the door out

    def test_no_camera_still_warns(self):
        self.sec.take_photo = lambda: None
        self.bad(1)
        self.assertNotIn("photos", self.alerts()[0])
        self.assertNotIn("photo", list(self.db.get("access_log").values())[0])

    def test_old_photos_are_deleted(self):
        w = Writer(self.db)
        w.put_door_photo("old", "x", now_ms() - 8 * 86_400_000)
        for i in range(25):
            w.put_door_photo(f"p{i}", "x", now_ms() + i)
        kept = self.db.get("door_photos")
        self.assertEqual(len(kept), 20)
        self.assertNotIn("old", kept)
        self.assertIn("p24", kept)


class Demo(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDB()
        self.w = Writer(self.db)
        self.w.put_config(json.loads(json.dumps(CONFIG)))
        self.demo = DoorDemo(self.w, "192.168.1.9")
        self.config = self.demo.install(self.w.get_config())

    def tick(self):
        self.demo.polled = 0
        self.demo.tick()

    def test_parts_come_back(self):
        self.assertEqual(self.w.get_config()["rooms"]["entrance"]["hardware"], PARTS)
        self.demo.uninstall()
        self.assertEqual(self.w.get_config()["rooms"]["entrance"]["hardware"], CONFIG["rooms"]["entrance"]["hardware"])

    def test_parts_come_back_after_a_killed_run(self):
        again = DoorDemo(self.w, "192.168.1.9")
        again.install(self.w.get_config())
        again.uninstall()
        self.assertEqual(self.w.get_config()["rooms"]["entrance"]["hardware"], CONFIG["rooms"]["entrance"]["hardware"])

    def test_link_answers_the_new_ask_and_works_once(self):
        self.db.put("camera_live/u/ask", "old")
        self.tick()
        self.assertIsNone(self.db.get("camera_live/u/reply"))               # asked before we started
        self.db.put("camera_live/u/ask", "new")
        self.tick()
        reply = self.db.get("camera_live/u/reply")
        self.assertEqual(reply["ask"], "new")
        token = reply["url"].split("t=")[1]
        self.assertTrue(reply["url"].startswith("http://192.168.1.9:8090/live?t="))
        self.assertTrue(self.demo.use_link(token))
        self.assertFalse(self.demo.use_link(token))

    def test_expired_link_is_deleted_and_an_error_never_stops_the_house(self):
        self.tick()
        self.db.put("camera_live/u/ask", "a")
        self.tick()
        self.demo.expiring["u"] = 0
        def broken(*_):
            raise RuntimeError("400")
        real, self.w.reply_camera_live = self.w.reply_camera_live, broken
        self.tick()                                                         # must not raise
        self.w.reply_camera_live = real
        self.demo.expiring["u"] = 0
        self.tick()
        self.assertIsNone(self.db.get("camera_live/u/reply"))

    def test_rest_put_none_deletes(self):
        calls = []
        db = RestDB(base_url="http://x", namespace="")
        db._req = lambda method, path, body=None, **q: calls.append((method, path))
        db.put("a/b", None)
        self.assertEqual(calls, [("DELETE", "a/b")])

    def test_camera_off(self):
        self.tick()
        self.demo.camera = False
        self.db.put("camera_live/u/ask", "a")
        self.tick()
        self.assertEqual(self.db.get("camera_live/u/reply"), {"ask": "a", "error": "camera_offline"})


if __name__ == "__main__":
    unittest.main()
