"""Fish Audio voice-over retry: run against a local fake Fish Audio server (no internet, no API credit).

    python tests/fish_retry_test.py

Each case makes the fake server fail in one way (502, a reply that never comes, a dropped connection,
429 with Retry-After, bad key, no credit, empty audio) and checks that MrCaptions tries again only when
that can help, and ends with a clear message when it still fails. Needs ffmpeg/ffprobe on PATH or in tools/."""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from acs import fish_audio as F  # noqa: E402
from acs.paths import tool  # noqa: E402

WORK = tempfile.mkdtemp(prefix="fish_retry_test_")
MP3 = os.path.join(WORK, "tone.mp3")
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1",
                "-c:a", "libmp3lame", "-b:a", "64k", MP3], check=True)
AUDIO = open(MP3, "rb").read()

PLAN = []      # what the server does for each request, in order; the last one repeats
HITS = []      # requests the server got
STALL = threading.Event()  # set at the end so stalled handlers finish


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        HITS.append(self.rfile.read(n))
        act = PLAN[min(len(HITS) - 1, len(PLAN) - 1)]
        if act == "ok":
            self._send(200, AUDIO, "audio/mpeg")
        elif act == "empty":
            self._send(200, b"", "audio/mpeg")
        elif act == "stall":            # never answers inside the client's timeout
            STALL.wait(5)
        elif act == "drop":             # connection closed with no reply at all
            self.connection.shutdown(socket.SHUT_RDWR)
            self.close_connection = True
        elif act.startswith("429"):
            self._send(429, b'{"message":"rate limited"}', "application/json", {"Retry-After": "1"})
        else:
            self._send(int(act), b"error code: %s" % act.encode(), "text/plain")

    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
F.TTS_URL = "http://127.0.0.1:%d/v1/tts" % srv.server_address[1]
F.REQUEST_TIMEOUT = 0.5
F.RETRY_BASE_DELAY = 0.01
WAITS = []
_real_backoff = F._backoff


def _backoff(attempt, retry_after=None):
    d = _real_backoff(attempt, retry_after)
    WAITS.append(round(d, 2))
    return d


F._backoff = _backoff

FAILED = []


def case(name, plan, text="Hello there, this is a test.", expect_ok=True, hits=None, kind=None,
         says=(), cancel=None):
    PLAN[:] = plan
    HITS.clear()
    WAITS.clear()
    progress = []
    out = os.path.join(WORK, name.replace(" ", "_") + ".mp3")
    err = None
    t0 = time.time()
    try:
        F.synthesize_to_file(text, out, api_key="test-key", on_progress=lambda f, s: progress.append(s),
                             cancel=cancel)
    except Exception as e:
        err = e
    took = time.time() - t0
    problems = []
    if expect_ok and err is not None:
        problems.append("failed: %s" % err)
    if not expect_ok and err is None:
        problems.append("should have failed")
    if expect_ok and err is None and not os.path.isfile(out):
        problems.append("no output file")
    if hits is not None and len(HITS) != hits:
        problems.append("server got %d requests, expected %d" % (len(HITS), hits))
    if kind and getattr(err, "kind", None) != kind:
        problems.append("kind %r, expected %r" % (getattr(err, "kind", None), kind))
    for s in says:
        if s not in str(err):
            problems.append("message lacks %r" % s)
    status = "PASS" if not problems else "FAIL"
    if problems:
        FAILED.append(name)
    print("%s  %-34s requests=%d waits=%s %.1fs" % (status, name, len(HITS), WAITS, took))
    if err is not None:
        print("      message: %s" % err)
    retry_lines = [p for p in progress if "trying again" in p]
    if retry_lines:
        print("      progress: %s" % retry_lines[0])
    for p in problems:
        print("      !! %s" % p)


case("works first time", ["ok"], hits=1)
case("502 twice then works", ["502", "502", "ok"], hits=3)
case("timeout once then works", ["stall", "ok"], hits=2)
case("dropped connection then works", ["drop", "ok"], hits=2)
case("empty audio then works", ["empty", "ok"], hits=2)
case("429 waits Retry-After", ["429", "ok"], hits=2)
case("502 every time", ["502"], expect_ok=False, hits=4, kind="server",
     says=("error 502", "after 4 tries", "Fish Audio's side"))
case("timeout every time", ["stall"], expect_ok=False, hits=4, kind="timeout",
     says=("did not answer in time", "after 4 tries"))
case("bad key, no retry", ["401"], expect_ok=False, hits=1, kind="auth", says=("API key", "error 401"))
case("no credit, no retry", ["402"], expect_ok=False, hits=1, kind="credit", says=("no credit", "error 402"))
case("bad request, no retry", ["400"], expect_ok=False, hits=1, kind="request", says=("error 400",))
case("part 2 of 3 keeps failing", ["ok", "503"], text="First line.\nSecond line.\nThird line.",
     expect_ok=False, hits=5, kind="server", says=("part 2 of 3", "error 503"))

# Cancel pressed while waiting to try again: stops at once, no more requests
F.RETRY_BASE_DELAY = 3.0
ev = threading.Event()
threading.Timer(0.3, ev.set).start()
case("cancel during the wait", ["502"], expect_ok=False, hits=1, says=("cancelled",), cancel=ev)

STALL.set()
srv.shutdown()
print("\n%d failed: %s" % (len(FAILED), FAILED) if FAILED else "\nall passed")
sys.exit(1 if FAILED else 0)
