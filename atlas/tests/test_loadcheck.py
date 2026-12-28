"""Load check against two small sites: one stays fast, one falls over when many people come at once."""
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import loadcheck  # noqa: E402


def _site(fragile):
    busy = {"n": 0}
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            with lock:
                busy["n"] += 1
                now = busy["n"]
            try:
                if fragile and now > 3:
                    time.sleep(0.4)
                    code = 503 if now > 5 else 200
                else:
                    time.sleep(0.01)
                    code = 200
                b = b"<h1>ok</h1>"
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            finally:
                with lock:
                    busy["n"] -= 1
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def test_a_fast_site_passes_and_the_steps_are_told_plainly():
    srv, base = _site(fragile=False)
    try:
        cards, rows, notes = loadcheck.run(base, ["/", "/a", "/api/x"], users=8, seconds=9)
    finally:
        srv.shutdown()
    assert not cards and [r["users"] for r in rows] == [1, 4, 8] and all(r["failed"] == 0 and r["requests"] > 5 for r in rows)
    assert loadcheck.lines(rows)[0].startswith("1 person at once:")


def test_a_site_that_fails_under_load_is_reported():
    srv, base = _site(fragile=True)
    try:
        cards, rows, notes = loadcheck.run(base, ["/"], users=12, seconds=9)
    finally:
        srv.shutdown()
    assert "l_errors" in {c["key"] for c in cards} and rows[0]["failed"] == 0 and rows[-1]["failed"] > 0


def test_limits_cannot_be_raised_past_the_maximum():
    calls = []
    real = loadcheck._step
    loadcheck._step = lambda urls, h, users, secs, stop: calls.append((users, secs)) or {"users": users, "requests": 0, "failed": 0, "error_rate": 0, "p50": 0, "p95": 0, "per_second": 0, "refused_login": 0}
    try:
        loadcheck.run("http://x", ["/"], users=10_000, seconds=10_000)
    finally:
        loadcheck._step = real
    assert max(u for u, _ in calls) == loadcheck.MAX_USERS and sum(s for _, s in calls) <= loadcheck.MAX_SECONDS
