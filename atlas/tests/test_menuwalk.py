import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover  # noqa: E402
from driver import never_press  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

HTML = """<body><aside><button onclick="go('Dashboard')">Dashboard</button><button onclick="go('Reports')">Reports</button>
<div role=button onclick="go('Users and roles')">Users and roles</div><button onclick="document.body.innerHTML='bye'">Sign out</button></aside>
<main id=m>Welcome</main><script>function go(n){document.getElementById('m').textContent=n+' page';fetch('/api/'+n.split(' ')[0].toLowerCase())}</script></body>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if not self.path.startswith("/api/") else 200)
        self.send_header("Content-Type", "text/html" if not self.path.startswith("/api/") else "application/json")
        self.end_headers()
        self.wfile.write(HTML.encode() if not self.path.startswith("/api/") else b"{}")

    def log_message(self, *a):
        pass


def test_a_menu_made_of_buttons_is_walked_and_sign_out_is_never_pressed():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    calls, screens, cur = {}, [], {"name": "Home"}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page()
            pg.on("response", lambda r: calls.setdefault(r.url, {"screens": [cur["name"]]}) if "/api/" in r.url else None)
            pg.goto(base)
            n = discover.menu_walk(pg, base, cur, calls, screens, lambda m: None, lambda m: None, 20, "Home", never_press)
            b.close()
        names = [s["name"] for s in screens]
        assert n == 3 and names == ["Dashboard", "Reports", "Users and roles"], names
        assert all(s.get("via") == s["name"] for s in screens) and len(calls) == 3
        assert all(s.get("shows") for s in screens), "each screen keeps the words the page really shows"
    finally:
        srv.shutdown()
