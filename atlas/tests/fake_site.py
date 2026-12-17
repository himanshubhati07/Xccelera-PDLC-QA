"""A tiny fake product used to test QA Atlas without touching a real site.

Pages: /login, /dashboard, /team, /items  (each fetches its own APIs, like a single-page app).
Planted bugs (Atlas must find every one of them):
  1. GET /api/open     answers a visitor who is not signed in                  -> AUTH check fails
  2. GET /api/items?limit=-1  crashes with HTTP 500                            -> BAD check fails
  3. GET /api/debug    returns a stack trace in its JSON                       -> LEAK check fails
  4. GET /api/team     is missing the field "email" that discovery saw          -> SHAPE check fails (after FIELDS_DROPPED is set)
Also serves /openapi.json with one API the UI never calls (/api/hidden) so "API only" grouping can be tested.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD = "qa@example.com", "pw-for-tests-only"
STATE = {"fields_dropped": False}

NAV = '<nav><a href="/dashboard">Dashboard</a> <a href="/team">Team</a> <a href="/items">Items</a> <a href="/logout">Log out</a></nav>'
PAGES = {
    "/dashboard": ("Dashboard", ["/api/me", "/api/stats", "/api/open"]),
    "/team": ("Team", ["/api/me", "/api/team", "/api/debug"]),
    "/items": ("Items", ["/api/me", "/api/items?limit=10", "/api/items/7"]),
}
LOGIN_HTML = """<html><body><h1>Sign in</h1><input type="text" name="user"><input type="password" name="pw">
<button onclick="go()">Log in</button><script>
fetch('/api/me');   // like a real SPA: asks who I am before login (answers 401 with a different body)
const pw=document.querySelector('input[type=password]');pw.addEventListener('keydown',e=>{if(e.key==='Enter')go()});
async function go(){const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({email:document.querySelector('input[type=text]').value,password:pw.value})});if(r.ok)location='/dashboard'}</script></body></html>"""


def page(title, apis):
    calls = ";".join(f"fetch('{a}')" for a in apis)
    return f"<html><head><title>{title}</title></head><body>{NAV}<h1>{title}</h1><script>{calls}</script></body></html>"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, body, ctype="application/json", cookie=None):
        b = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(b)

    def authed(self):
        return "sid=ok" in (self.headers.get("Cookie") or "")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/auth/login":
            if body.get("email") == USER and body.get("password") == PASSWORD:
                return self.out(200, {"ok": True}, cookie="sid=ok; Path=/")
            return self.out(401, {"detail": "Email or password is not correct."})
        self.out(404, {"detail": "nope"})

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/openapi.json":
            ops = {p: {"get": {"tags": [t], "summary": s}} for p, t, s in [
                ("/api/me", "account", "Who am I"), ("/api/stats", "dashboard", "Numbers"), ("/api/team", "team", "Members"),
                ("/api/hidden", "admin", "Never called by the UI"), ("/api/items", "items", "List items")]}
            return self.out(200, {"openapi": "3.0.0", "paths": ops})
        if path in ("/", "/login"):
            return self.out(200, LOGIN_HTML, "text/html")
        if path in PAGES:
            if not self.authed():
                return self.out(200, LOGIN_HTML, "text/html")
            return self.out(200, page(*PAGES[path]), "text/html")
        if path == "/api/open":
            return self.out(200, {"announcement": "hello"})                      # planted bug 1: no login needed
        if not path.startswith("/api/"):
            return self.out(404, "not found", "text/plain")
        if not self.authed():
            return self.out(401, {"detail": "Sign in to continue."})
        if path == "/api/me":
            return self.out(200, {"id": 1, "email": USER, "role": "admin"})
        if path == "/api/stats":
            return self.out(200, {"total": 5, "open": 2})
        if path == "/api/team":
            row = {"id": 1, "name": "Ada"} if STATE["fields_dropped"] else {"id": 1, "name": "Ada", "email": "ada@example.com"}
            return self.out(200, [row])
        if path == "/api/debug":
            return self.out(200, {"error": "Traceback (most recent call last): File app.py line 3"})      # planted bug 3
        if path == "/api/items":
            if "limit=-1" in query:
                return self.out(500, {"detail": "Internal Server Error"})                              # planted bug 2
            return self.out(200, [{"id": 7, "title": "A"}])
        if path == "/api/items/7":
            return self.out(200, {"id": 7, "title": "A"})
        if path == "/api/hidden":
            return self.out(200, {"secret": False})
        self.out(404, {"detail": "not found"})


def start():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
