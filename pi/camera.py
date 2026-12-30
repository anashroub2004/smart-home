"""
The front door camera on the Pi (ESP32-CAM, firmware/door_cam). docs/contract.md, "الباب بالبطاقة والكاميرا".

    ESP32-CAM --TCP 8091--> CameraLink --take_photo()--> security.py -> /door_photos (Firebase)
                                       --frames--------> LivePage, http://<Pi>:8090/live?t=... (home network only)
    /camera_live/{uid} "ask" (the app) --> LiveRequests --> "reply" with a one-time link

The camera calls the Pi, never the other way round: nobody has to know the camera's address, and the camera itself
has no page that anybody on the Wi-Fi could open. It proves that it is ours with CAMERA_KEY; the key is never sent.

    Pi -> camera   "HELLO <nonce>\\n"             camera -> Pi   HMAC-SHA256(CAMERA_KEY, nonce) in hex + "\\n"
    Pi -> camera   "OK\\n", then "photo\\n" | "live on\\n" | "live off\\n"
    camera -> Pi   kind (1 byte) + length (4 bytes, big endian) + that many bytes of JPEG
                   kind: P photo 320x240 · V video frame · . heartbeat, length 0 (the Pi answers "live on" / "live off")

security.py runs all of this. To try the camera alone, without Firebase (it prints links to open on a phone):
    sudo systemctl stop smart-home-security
    cd ~/smart-home && sudo /opt/smart-home/.venv/bin/python pi/camera.py
    sudo systemctl start smart-home-security
Standard library only.
"""
import argparse
import base64
import hashlib
import hmac
import os
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from door_demo import lan_ip  # noqa: E402

LINK_PORT = 8091          # the camera connects here
PAGE_PORT = 8090          # phones open the live page here
SILENT_S = 15.0           # the camera sends something every 5 s; this long without a byte = it is gone
PHOTO_S = 3.0             # a photo must arrive within this, the alert does not wait longer
PHOTO_MAX = 40_000        # bytes, docs/contract.md
FRAME_MAX = 400_000       # anything bigger is not a picture of ours
LINK_S = 60               # the app's link opens once, within a minute
FROZEN_S = 10             # no picture for this long: the video closes, the page opens it again
WATCH_S = 600             # and the live view ends after 10 minutes
ASK_MAX_AGE_S = 15        # an older request from the app is not answered
MAX_VIEWERS = 3
RETRY_S = 5.0
KEY_FILE = "/etc/smart-home/camera.env"

PRINT_LOCK = threading.Lock()


def say(*parts):
    with PRINT_LOCK:
        print(time.strftime("%H:%M:%S"), *parts, flush=True)


def answer(key, nonce):
    return hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()


def is_jpeg(data):
    return data[:2] == b"\xff\xd8" and b"\xff\xd9" in data[-64:]


def hang_up(sock):
    """End a connection that another thread may be reading. On Linux (the Pi) close() alone neither wakes that thread
    nor tells the other side; shutdown() does both, and the thread that reads closes the socket itself."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:                               # already gone
        pass


def read_exact(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(min(65536, n - len(data)))
        if not part:
            raise ConnectionError("closed")
        data += part
    return bytes(data)


def read_line(sock, limit=200):
    line = bytearray()
    while not line.endswith(b"\n"):
        if len(line) >= limit:
            raise ConnectionError("line too long")
        line += read_exact(sock, 1)
    return line.decode("ascii", "replace").strip()


# ------------------------------------------------------------------ the camera <-> the Pi
class CameraLink:
    def __init__(self, key, port=LINK_PORT, host="0.0.0.0"):
        if not key:
            raise ValueError("CAMERA_KEY is empty")
        self.key, self.host, self.port = key, host, port
        self.changed = threading.Condition()      # guards everything below; notified on each picture and disconnect
        self.sock = None                          # the camera that is connected now
        self.photo, self.photo_no = None, 0
        self.frame, self.frame_no, self.frame_at = None, 0, 0.0
        self.viewers = 0
        self.sending = threading.Lock()
        self.server = None

    @property
    def online(self):
        return self.sock is not None

    def start(self):
        self.server = socket.create_server((self.host, self.port))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def stop(self):
        hang_up(self.server)
        self.server.close()
        self._drop(self.sock)

    def _accept(self):
        while True:
            try:
                sock, addr = self.server.accept()
            except OSError:
                if self.server.fileno() < 0:      # stop()
                    return
                time.sleep(1)
                continue
            threading.Thread(target=self._serve, args=(sock, addr[0]), daemon=True).start()

    def _serve(self, sock, ip):
        try:
            sock.settimeout(5)
            nonce = secrets.token_hex(16)
            sock.sendall(f"HELLO {nonce}\n".encode())
            if not hmac.compare_digest(read_line(sock).encode(), answer(self.key, nonce).encode()):
                say(f"!! camera link: {ip} has the wrong key (CAM_KEY in firmware/door_cam/secrets.h)")
                sock.close()
                return
            sock.sendall(b"OK\n")
            sock.settimeout(SILENT_S)
        except OSError:
            sock.close()
            return
        with self.changed:
            old, self.sock = self.sock, sock      # a camera that restarted: the new connection counts
            watching = self.viewers > 0
        if old:
            hang_up(old)
        say(f"camera connected ({ip})")
        try:
            if watching:
                self._send(sock, "live on")
            while True:
                head = read_exact(sock, 5)
                kind, size = head[:1], int.from_bytes(head[1:], "big")
                if size > FRAME_MAX or kind not in (b"P", b"V", b"."):
                    raise ConnectionError("not our camera's messages")
                data = read_exact(sock, size)
                if kind == b".":
                    self._send(sock, "live on" if self.viewers else "live off")
                elif is_jpeg(data):
                    with self.changed:
                        if kind == b"P":
                            self.photo, self.photo_no = data, self.photo_no + 1
                        else:
                            self.frame, self.frame_no, self.frame_at = data, self.frame_no + 1, time.monotonic()
                        self.changed.notify_all()
        except OSError as e:
            if self._drop(sock):
                say(f"!! camera disconnected ({e or type(e).__name__})")
        finally:
            sock.close()

    def _send(self, sock, text):
        with self.sending:
            sock.sendall(f"{text}\n".encode())

    def _drop(self, sock):
        """-> True when it was the camera in use (not one already replaced)."""
        with self.changed:
            mine = sock is not None and self.sock is sock
            if mine:
                self.sock = None
                self.changed.notify_all()
        if sock:
            hang_up(sock)
        return mine

    def take_photo(self, wait_s=PHOTO_S):
        """-> base64 JPEG, or None (no camera, or no good picture in time). Never raises: the alert matters more."""
        with self.changed:
            sock, before = self.sock, self.photo_no
        if not sock:
            return None
        try:
            self._send(sock, "photo")
        except OSError:
            self._drop(sock)
            return None
        with self.changed:
            self.changed.wait_for(lambda: self.photo_no > before or self.sock is not sock, wait_s)
            data = self.photo if self.photo_no > before else None
        if not data:
            say("!! the camera did not answer with a photo")
        elif len(data) > PHOTO_MAX:
            say(f"!! the photo is too big ({len(data)} bytes): not used")
            data = None
        return base64.b64encode(data).decode() if data else None

    # ---- live view: the camera films only while somebody watches
    def watch(self, step):
        """+1 when a viewer comes, -1 when one leaves. -> False when there is no room for another one."""
        with self.changed:
            if step > 0 and self.viewers >= MAX_VIEWERS:
                return False
            was, self.viewers = self.viewers, self.viewers + step
            sock, now = self.sock, self.viewers
        if sock and (was == 0) != (now == 0):
            try:
                self._send(sock, "live on" if now else "live off")
            except OSError:
                self._drop(sock)
        return True

    def next_frame(self, after, wait_s):
        """-> (number, JPEG) of a picture newer than `after`, or (after, None)."""
        with self.changed:
            if self.changed.wait_for(lambda: self.frame_no > after, wait_s):
                return self.frame_no, self.frame
            return after, None

    def live_now(self):
        return self.online and time.monotonic() - self.frame_at < 3


# ------------------------------------------------------------------ the page a phone opens
PAGE = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">
<meta name=referrer content=no-referrer><title>Front door</title>
<style>body{margin:0;min-height:100vh;background:#0E1013;color:#F2F3F5;font:16px system-ui,sans-serif;display:grid;
place-content:center;justify-items:center;gap:12px;text-align:center}img{width:min(100vw,960px);background:#000;aspect-ratio:4/3}
p{margin:0;color:#9BA1AA;padding:0 16px}img.old{opacity:.25}</style>
<img id=v src="/video?s=%s" alt="Live video of the front door"><p id=t aria-live=polite>Connecting to the camera…</p>
<script>let w=0;const url=v.src,say=(m,old)=>{t.textContent=m;v.className=old?'old':''};
const check=async()=>{let s='gone';try{const r=await fetch('/state?s=%s',{cache:'no-store'});s=r.ok?await r.text():'over'}catch(e){}
if(s==='over'){v.removeAttribute('src');v.hidden=true;say('The live view is over. Ask for a new link in the app.');return}
if(s==='live'){w=0;say('Live · front door. It ends by itself after 10 minutes.')}else if(++w%%6===0)v.src=url+'&again='+w;
if(s==='wait')say('No picture from the camera right now. Trying again…',1);
if(s==='gone')say('The hub does not answer. Is this phone on the home Wi-Fi?',1);setTimeout(check,2000)};setTimeout(check,1500)</script></html>"""


class LivePage:
    def __init__(self, link, port=PAGE_PORT, host="0.0.0.0", ip=None, test=False):
        self.link, self.port, self.host, self.ip, self.test = link, port, host, ip, test
        self.lock = threading.Lock()
        self.tokens = {}                          # one-time link -> until when it opens
        self.sessions = {}                        # opened page -> until when it shows the video
        self.server = None

    def start(self):
        page = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10                          # a phone that went away must not hold the camera on

            def log_message(self, *a):
                pass

            def do_GET(self):
                try:
                    page.serve(self)
                except OSError:                   # the phone closed the page
                    self.close_connection = True

        self.server = ThreadingHTTPServer((self.host, self.port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def new_link(self, path="live"):
        token, now = secrets.token_urlsafe(18), time.monotonic()
        with self.lock:
            self.tokens = {t: u for t, u in self.tokens.items() if u > now}
            self.sessions = {s: u for s, u in self.sessions.items() if u > now}
            self.tokens[token] = now + LINK_S
        return f"http://{self.ip or lan_ip()}:{self.port}/{path}?t={token}"

    def _use(self, token):
        with self.lock:
            return self.tokens.pop(token, 0) > time.monotonic()

    def _left(self, session):
        with self.lock:
            return self.sessions.get(session, 0) - time.monotonic()

    @staticmethod
    def _send(h, code, body, kind="text/plain; charset=utf-8"):
        body = body if isinstance(body, bytes) else body.encode()
        h.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Frame-Options", "DENY")):
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(body)

    def serve(self, h):
        url = urlsplit(h.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path in ("/live", "/photo"):
            if (url.path == "/photo" and not self.test) or not self._use(q.get("t", "")):
                return self._send(h, 403, "This link was used or has expired. Ask for a new one in the app.")
            if url.path == "/photo":
                jpg = self.link.take_photo()
                return self._send(h, 200, base64.b64decode(jpg), "image/jpeg") if jpg else self._send(h, 503, "No photo")
            session = secrets.token_urlsafe(18)
            with self.lock:
                self.sessions[session] = time.monotonic() + WATCH_S
            return self._send(h, 200, PAGE % (session, session), "text/html; charset=utf-8")
        if url.path not in ("/video", "/state"):
            return self._send(h, 404, "Not found")
        session = q.get("s", "")
        if self._left(session) <= 0:
            return self._send(h, 403, "over")
        if url.path == "/state":
            return self._send(h, 200, "live" if self.link.live_now() else "wait")
        self._video(h, session)

    def _video(self, h, session):
        """MJPEG: every phone shows it in a plain <img>. A slow phone skips pictures, it does not fall behind."""
        if not self.link.watch(+1):
            return self._send(h, 503, f"{MAX_VIEWERS} phones are watching already")
        say("live view: started")
        try:
            h.send_response(200)
            h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
            h.close_connection = True
            with self.link.changed:
                no = self.link.frame_no           # not the last picture of the last time somebody watched
            last = time.monotonic()
            while (left := self._left(session)) > 0 and time.monotonic() - last < FROZEN_S:
                no, jpg = self.link.next_frame(no, min(left, 1.0))
                if jpg:
                    last = time.monotonic()
                    h.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg) + jpg + b"\r\n")
        finally:
            self.link.watch(-1)
            say("live view: ended")


# ------------------------------------------------------------------ the app asks for a link
class LiveRequests:
    """/camera_live/{uid}: only the owner may write "ask" there (database.rules.json); we answer in "reply"."""

    def __init__(self, writer, link, page, clock=time.time):
        self.w, self.link, self.page, self.clock = writer, link, page, clock
        self.seen = {}                            # uid -> the last ask we looked at
        self.expiring = {}                        # uid -> when its reply is removed
        self.lock = threading.Lock()

    def look(self):
        now = self.clock()
        with self.lock:
            for uid, v in self.w.get_camera_live().items():
                v = v if isinstance(v, dict) else {}
                ask, reply = v.get("ask"), v.get("reply")
                if ask and self.seen.get(uid) != ask and (reply or {}).get("ask") != ask \
                        and now - (v.get("asked_at") or 0) / 1000 <= ASK_MAX_AGE_S:
                    if self.link.online:
                        reply = {"ask": ask, "url": self.page.new_link(), "secs": LINK_S}
                    else:
                        reply = {"ask": ask, "error": "camera_offline"}
                    self.w.reply_camera_live(uid, reply)
                    self.expiring[uid] = now + LINK_S
                    say("live view: the app asked ->", "link sent" if self.link.online else "camera offline")
                elif reply and uid not in self.expiring:       # left from before a restart: its link is dead
                    self.expiring[uid] = now
                self.seen[uid] = ask

    def clean(self):
        with self.lock:
            for uid in [u for u, until in self.expiring.items() if self.clock() >= until]:
                self.w.reply_camera_live(uid, None)
                del self.expiring[uid]

    def start(self):
        threading.Thread(target=self._listen, daemon=True).start()
        threading.Thread(target=self._clean_forever, daemon=True).start()

    def _clean_forever(self):
        while True:
            time.sleep(2)
            try:
                self.clean()
            except Exception:  # noqa: BLE001 — no internet: next time
                pass

    def _listen(self):
        """A stream (as commands.py): Firebase tells us when something changes, a quiet house downloads almost nothing."""
        lost = False
        while True:
            try:
                for _ in self.w.db.stream("camera_live"):
                    self.look()
                    lost = False
                continue                          # the 1 h token expired: open it again
            except Exception as e:  # noqa: BLE001 — the camera must never stop the door
                if not lost:
                    say(f"!! /camera_live lost ({type(e).__name__}): trying again every {RETRY_S:.0f} s")
                    lost = True
            time.sleep(RETRY_S)


def attach(security, writer, key=None):
    """security.py: photos for the alerts and the live page. The door works the same without a camera."""
    key = key or os.environ.get("CAMERA_KEY")
    if not key:
        say("camera: off (no CAMERA_KEY)")
        return None
    link = CameraLink(key)
    page = LivePage(link)
    try:
        link.start()
        page.start()
    except OSError as e:
        say(f"!! camera: off ({e})")
        return None
    security.take_photo = link.take_photo
    if hasattr(writer.db, "stream"):              # not with --memory
        LiveRequests(writer, link, page).start()
    say(f"camera: waiting for it on port {link.port}, live page on port {page.port}")
    return link


# ------------------------------------------------------------------ the camera alone, without Firebase
def jpeg_size(data):
    i = 2
    while i + 9 < len(data) and data[i] == 0xFF:
        if data[i + 1] in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return 0, 0


def read_key(path):
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith("CAMERA_KEY="):
                return line.split("=", 1)[1].strip()
    except OSError as e:
        sys.exit(f"cannot read {path} ({e.strerror}): run it with sudo, after pi/deploy/install.sh")
    return None


def main():
    ap = argparse.ArgumentParser(description="Try the door camera alone (no Firebase, no alerts)")
    ap.add_argument("--key-file", default=KEY_FILE)
    args = ap.parse_args()
    link = CameraLink(os.environ.get("CAMERA_KEY") or read_key(args.key_file))
    page = LivePage(link, test=True)
    try:
        link.start()
        page.start()
    except OSError as e:
        sys.exit(f"port busy ({e}). First:  sudo systemctl stop smart-home-security")
    say(f"waiting for the camera on port {link.port} (HUB_HOST in its secrets.h = {lan_ip()}). Ctrl+C to stop.")
    try:
        while True:
            while not link.online:
                time.sleep(0.2)
            time.sleep(1)
            started = time.monotonic()
            jpg = link.take_photo()
            if jpg:
                data = base64.b64decode(jpg)
                say("PHOTO OK: %d x %d, %.1f KB, in %.1f s" % (*jpeg_size(data), len(data) / 1000, time.monotonic() - started))
            print("\nOpen on a phone or PC on the same Wi-Fi. Each link opens once, within a minute:\n"
                  f"  photo  {page.new_link('photo')}\n  live   {page.new_link()}\nPress Enter for new links.\n", flush=True)
            if sys.stdin.readline() == "":        # no keyboard: just keep running
                while True:
                    time.sleep(60)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
