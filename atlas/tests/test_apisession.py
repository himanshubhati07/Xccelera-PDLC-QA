"""A site with a second login step: the plain API login gives no working session, so API checks must use the browser session."""
import http.server
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import testgen  # noqa: E402


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"{}"):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._send(200, b'{"mfa_required": true}')

    def do_GET(self):
        self._send(200 if self.headers.get("Cookie") == "sid=1" else 401, b'{"ok": true}')


def _case():
    return {"id": "X-1", "tab": "T", "feature": "F", "endpoint": "GET /api/data", "check": "OPEN", "path": "/api/data",
            "priority": "P1", "type": "api", "title": "t", "skip": ""}


def test_browser_session_is_used_when_api_login_gives_no_session():
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    spec = {"method": "POST", "path": "/api/auth/login", "email_key": "email", "password_key": "password"}
    asked = []
    res = testgen.run_cases(base, spec, "a@b.c", "x", [_case()], {}, lambda m: None, lambda: asked.append(1) or {"Cookie": "sid=1"})
    srv.shutdown()
    assert asked and res[0]["status"] != "skipped"
    assert res[0].get("http") != 401


def test_browser_session_works_inside_a_running_browser_loop():
    """The studio runs API checks while a live-preview browser is open in the same thread: the sign-in must not start Playwright there."""
    import discover
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        br.new_page()
        try:
            discover.browser_session("http://127.0.0.1:9", "a@b.c", "x")
        except Exception as e:
            assert "asyncio loop" not in str(e)
        br.close()
