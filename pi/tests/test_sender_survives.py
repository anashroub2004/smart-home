"""The thread that writes to Firebase must never die (2026-12-28: a fast series of wall-switch presses killed it with
"sqlite3.OperationalError: not an error", the service stayed "active" and the app froze until a restart).
Run: python -m unittest discover -s pi/tests"""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import mqtt_ingest  # noqa: E402
import outbox  # noqa: E402
from ai import store  # noqa: E402
from firebase_writer import Writer  # noqa: E402
from outbox import LocalFirstWriter, Outbox  # noqa: E402
from test_security import FlakyDB  # noqa: E402

CONFIG = json.loads((HERE.parent / "docs" / "seed.json").read_text(encoding="utf-8"))["config"]


def until(what, seconds=20):
    t = time.time()
    while not what() and time.time() - t < seconds:
        time.sleep(0.02)
    return what()


class SenderSurvivesTest(unittest.TestCase):
    def setUp(self):
        self.said, self.died = [], []
        keep = mqtt_ingest.say, outbox.say, mqtt_ingest.FLUSH_S, mqtt_ingest.RETRY_S, threading.excepthook
        mqtt_ingest.say = outbox.say = lambda *a: self.said.append(" ".join(map(str, a)))
        mqtt_ingest.FLUSH_S = mqtt_ingest.RETRY_S = 0.02
        threading.excepthook = lambda a: self.died.append(a.exc_value)

        def back():
            mqtt_ingest.say, outbox.say, mqtt_ingest.FLUSH_S, mqtt_ingest.RETRY_S, threading.excepthook = keep
        self.addCleanup(back)
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.dir.cleanup)
        self.con = store.connect(Path(self.dir.name) / "home.db")            # a real file, like on the Pi
        self.addCleanup(self.con.close)
        self.db = FlakyDB()
        self.ing = mqtt_ingest.Ingest(Writer(self.db), self.con, CONFIG, SimpleNamespace(verbose=False, memory=True))
        self.addCleanup(lambda: self.ing.out.con.close())
        self.stop = threading.Event()

    def start(self, target):
        t = threading.Thread(target=target, args=(self.stop,), daemon=True)
        t.start()

        def end():
            self.stop.set()
            t.join(10)
        self.addCleanup(end)
        return t

    def press(self, n):
        for i in range(n):
            self.ing.on_message(None, None, SimpleNamespace(
                topic="home/living/living_fan/state", payload=json.dumps({"v": (i + 1) % 2, "src": "button"}).encode()))

    def test_fast_presses_reach_the_app_and_the_sender_lives(self):
        t = self.start(self.ing.sender)
        self.press(500)
        self.assertTrue(until(lambda: self.died or self.ing.out.pending() == 0, 60))
        self.assertEqual(self.died, [])
        self.assertTrue(t.is_alive())
        self.assertEqual(len(self.db.get("events")), 500)                   # none lost, none twice
        self.assertEqual([s for s in self.said if s.startswith("!!")], [])

    def test_an_unexpected_error_is_logged_and_the_sender_goes_on(self):
        real, left = self.ing.send_energy, [2]

        def boom():
            if left[0]:
                left[0] -= 1
                raise RuntimeError("something new")
            return real()
        self.ing.send_energy = boom
        t = self.start(self.ing.sender)
        self.press(1)
        self.assertTrue(until(lambda: not left[0]))
        self.press(1)
        self.assertTrue(until(lambda: self.ing.out.pending() == 0))
        self.assertTrue(t.is_alive())
        self.assertTrue(any("something new" in s for s in self.said))

    def test_the_other_services_sender_goes_on_too(self):
        lf = LocalFirstWriter(Writer(self.db), Outbox(self.con, Writer(self.db), table="commands_outbox"), retry_s=0.02)
        self.addCleanup(lambda: lf.out.con.close())
        real, left = lf.out.flush, [1]

        def boom(*a, **k):
            if left[0]:
                left[0] -= 1
                raise RuntimeError("something new")
            return real(*a, **k)
        lf.out.flush = boom
        t = self.start(lf.sender)
        lf.log_event("device", "manual", "Fan turned on", "button", "Switch")
        self.assertTrue(until(lambda: not left[0] and lf.out.pending() == 0))
        self.assertTrue(t.is_alive())

    def test_what_the_house_is_now_does_not_wait_behind_old_history(self):
        self.press(300)
        real = self.db.post

        def slow(*a, **k):                                                   # a slow connection: 300 lines = 6 s
            time.sleep(0.02)
            return real(*a, **k)
        self.db.post = slow
        self.start(self.ing.sender)
        self.assertTrue(until(lambda: len(self.db.root.get("events") or {}) >= 3))
        self.ing.on_message(None, None, SimpleNamespace(topic="home/living/temp", payload=b"27.5"))
        self.assertTrue(until(lambda: self.db.get("home_state/rooms/living/temp") == 27.5, 3))
        self.assertGreater(self.ing.out.pending(), 0)                        # the old lines are still on their way
        self.assertTrue(until(lambda: self.ing.out.pending() == 0))


if __name__ == "__main__":
    unittest.main()
