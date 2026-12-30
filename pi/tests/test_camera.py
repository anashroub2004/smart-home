"""pi/camera.py with a pretend ESP32-CAM: photos with the alerts, the one-time live page, the app's requests.
Run: python -m unittest discover -s pi/tests"""
import base64
import json
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
for p in (str(HERE.parent), str(HERE), str(HERE / "tests")):
    sys.path.insert(0, p)
import camera  # noqa: E402
import security  # noqa: E402
from fake_camera import FakeCamera  # noqa: E402
from firebase_writer import Writer  # noqa: E402
from memory_db import MemoryDB  # noqa: E402
from test_security import CONFIG, Clock, FlakyDB, con  # noqa: E402

KEY = "0123456789abcdef"


def until(check, s=5):
    end = time.monotonic() + s
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    return check()


class CameraCase(unittest.TestCase):
    def setUp(self):
        camera.say = security.say = lambda *a: None
        self.link = camera.CameraLink(KEY, port=0, host="127.0.0.1")
        self.link.start()
        self.addCleanup(self.link.stop)

    def cam(self, key=KEY, **kw):
        c = FakeCamera(key, self.link.port, **kw)
        ok = c.connect()
        self.addCleanup(c.close)
        if key == KEY:
            self.assertTrue(ok and until(lambda: self.link.online))
        else:
            self.assertFalse(ok)
        return c


class Link(CameraCase):
    def test_a_photo_is_a_new_jpeg_within_the_limit(self):
        cam = self.cam()
        first, second = self.link.take_photo(), self.link.take_photo()
        for jpg in (first, second):
            data = base64.b64decode(jpg)
            self.assertTrue(camera.is_jpeg(data))
            self.assertLessEqual(len(data), camera.PHOTO_MAX)
        self.assertNotEqual(first, second)
        self.assertEqual(cam.sent, 2)

    def test_no_camera_no_photo_and_no_waiting(self):
        start = time.monotonic()
        self.assertIsNone(self.link.take_photo())
        self.assertLess(time.monotonic() - start, 0.5)

    def test_a_silent_camera_does_not_hold_the_alert(self):
        self.cam().answers = False
        start = time.monotonic()
        self.assertIsNone(self.link.take_photo(wait_s=0.3))
        self.assertLess(time.monotonic() - start, 1)

    def test_a_wrong_key_is_refused_and_the_real_camera_stays(self):
        self.cam()
        self.cam("another key")
        self.assertIsNotNone(self.link.take_photo())

    def test_unplugged_then_back(self):
        cam = self.cam()
        cam.close()
        self.assertTrue(until(lambda: not self.link.online))
        self.assertIsNone(self.link.take_photo())
        self.cam()
        self.assertIsNotNone(self.link.take_photo())

    def test_a_restarted_camera_replaces_its_old_connection(self):
        self.cam()
        old = self.link.sock
        cam = FakeCamera(KEY, self.link.port)
        self.assertTrue(cam.connect())
        self.addCleanup(cam.close)
        self.assertTrue(until(lambda: self.link.sock is not old))
        time.sleep(0.2)
        self.assertTrue(self.link.online)
        self.assertIsNotNone(self.link.take_photo())
        self.assertEqual(cam.sent, 1)

    def test_a_too_big_photo_is_not_sent_to_firebase(self):
        cam = self.cam()
        cam.pictures = [b"\xff\xd8" + bytes(camera.PHOTO_MAX) + b"\xff\xd9"]
        self.assertIsNone(self.link.take_photo())


class Page(CameraCase):
    def setUp(self):
        super().setUp()
        self.page = camera.LivePage(self.link, port=0, host="127.0.0.1", ip="127.0.0.1")
        self.page.start()
        self.addCleanup(self.page.stop)

    def get(self, url):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def open_page(self):
        code, html = self.get(self.page.new_link())
        self.assertEqual(code, 200)
        return f"http://127.0.0.1:{self.page.port}", html.split("/video?s=")[1].split('"')[0]

    def test_the_link_opens_once(self):
        url = self.page.new_link()
        self.assertEqual([self.get(url)[0], self.get(url)[0]], [200, 403])

    def test_an_old_link_and_a_guess_are_refused(self):
        url = self.page.new_link()
        self.page.tokens = {t: 0 for t in self.page.tokens}
        base = f"http://127.0.0.1:{self.page.port}"
        for u in (url, base + "/live", base + "/live?t=x", base + "/video?s=x", base + "/video", base + "/state?s=x"):
            self.assertEqual(self.get(u)[0], 403, u)
        self.assertEqual(self.get(base + "/")[0], 404)
        self.assertEqual(self.get(self.page.new_link("photo"))[0], 403)       # only with "python pi/camera.py"

    def test_the_camera_films_only_while_somebody_watches(self):
        cam = self.cam()
        base, s = self.open_page()
        self.assertFalse(cam.live)
        with urllib.request.urlopen(f"{base}/video?s={s}", timeout=5) as v:
            data = v.read(60_000)
            self.assertGreaterEqual(data.count(b"--frame"), 2)
            self.assertEqual(self.get(f"{base}/state?s={s}"), (200, "live"))
            self.assertIsNotNone(self.link.take_photo())                      # a photo for an alert still works
        self.assertTrue(until(lambda: self.link.viewers == 0 and cam.live is False, 8))

    def test_it_ends_after_its_time(self):
        self.cam()
        base, s = self.open_page()
        self.page.sessions[s] = time.monotonic() + 0.6
        with urllib.request.urlopen(f"{base}/video?s={s}", timeout=5) as v:
            while v.read(65536):                                              # it ends by itself
                pass
        self.assertEqual(self.get(f"{base}/state?s={s}"), (403, "over"))

    def test_a_frozen_video_is_closed_and_opens_again(self):
        cam = self.cam()
        base, s = self.open_page()
        cam.pictures = [b"not a picture"]
        old, camera.FROZEN_S = camera.FROZEN_S, 0.5
        self.addCleanup(setattr, camera, "FROZEN_S", old)
        with urllib.request.urlopen(f"{base}/video?s={s}", timeout=5) as v:
            self.assertEqual(v.read(), b"")
        cam.pictures = FakeCamera(KEY, 0).pictures
        with urllib.request.urlopen(f"{base}/video?s={s}", timeout=5) as v:
            self.assertIn(b"--frame", v.read(100))

    def test_the_picture_that_stopped_is_not_called_live(self):
        cam = self.cam()
        base, s = self.open_page()
        self.link.frame_at = time.monotonic()
        cam.close()
        self.assertTrue(until(lambda: self.get(f"{base}/state?s={s}") == (200, "wait")))


class App(CameraCase):
    def setUp(self):
        super().setUp()
        self.clock, self.db = Clock(), MemoryDB()
        page = SimpleNamespace(new_link=lambda: "http://192.168.1.5:8090/live?t=abc")
        self.req = camera.LiveRequests(Writer(self.db), self.link, page, self.clock)

    def ask(self, ask, ago=1, uid="u1"):
        self.db.patch(f"camera_live/{uid}", {"ask": ask, "asked_at": int((self.clock() - ago) * 1000)})
        self.req.look()
        return (self.db.get(f"camera_live/{uid}") or {}).get("reply")

    def test_link_then_removed_after_a_minute(self):
        self.cam()
        self.assertEqual(self.ask("a1"), {"ask": "a1", "url": "http://192.168.1.5:8090/live?t=abc", "secs": 60})
        self.clock.t += 61
        self.req.clean()
        self.req.look()                                                       # our own change comes back: no new link
        self.assertIsNone(self.db.get("camera_live/u1/reply"))
        self.assertEqual(self.ask("a2")["ask"], "a2")

    def test_no_camera(self):
        self.assertEqual(self.ask("a1"), {"ask": "a1", "error": "camera_offline"})

    def test_an_old_request_is_not_answered(self):
        self.cam()
        self.assertIsNone(self.ask("a1", ago=20))

    def test_a_link_from_before_a_restart_is_removed(self):
        self.db.put("camera_live/u1", {"ask": "a0", "asked_at": 1, "reply": {"ask": "a0", "url": "http://x", "secs": 60}})
        self.req.look()
        self.req.clean()
        self.assertIsNone(self.db.get("camera_live/u1/reply"))


class Alerts(CameraCase):
    """The real door service with the pretend camera."""

    def setUp(self):
        super().setUp()
        self.clock, self.db = Clock(), FlakyDB()
        self.svc = security.Service(Writer(self.db), con(), CONFIG, SimpleNamespace(host="x", port=0))
        self.svc.clock = self.svc.out.clock = self.svc.sec.clock = self.clock
        self.svc.sec.take_photo = self.link.take_photo

    def mqtt(self, topic, body):
        self.svc.on_message(None, None, SimpleNamespace(topic=topic, payload=str(body).encode(), retain=False))

    def alerts(self):
        self.svc.flush()
        return list((self.db.get("alerts") or {}).values())

    def test_three_unknown_cards(self):
        self.cam()
        for n in (1, 2, 3):
            self.clock.t += 10
            self.mqtt("home/door/event", json.dumps({"type": "rfid", "ok": False, "n": n}))
        alerts = self.alerts()
        self.assertEqual([(a["level"], len(a["photos"])) for a in alerts], [("warning", 1), ("warning", 1), ("critical", 3)])
        photos = self.db.get("door_photos")
        self.assertEqual(set(alerts[2]["photos"]), set(photos))
        self.assertTrue(all(camera.is_jpeg(base64.b64decode(p["jpg"])) for p in photos.values()))

    def test_a_visitor(self):
        self.cam()
        self.mqtt("home/entrance/pir", 1)
        self.clock.t += 6
        self.svc.sec.tick()
        self.assertEqual([(a["level"], len(a["photos"])) for a in self.alerts()], [("info", 1)])

    def test_the_alert_comes_without_a_camera_too(self):
        self.mqtt("home/door/event", json.dumps({"type": "rfid", "ok": False, "n": 1}))
        self.assertEqual([(a["level"], a.get("photos")) for a in self.alerts()], [("warning", None)])


if __name__ == "__main__":
    unittest.main()
