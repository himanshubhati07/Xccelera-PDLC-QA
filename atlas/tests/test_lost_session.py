"""A site signs people out by itself. A test that then sees the login page says nothing about the product: sign in again and judge the real page."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover        # noqa: E402
import studio          # noqa: E402
import studio_ext      # noqa: E402

LOGIN = "<title>L</title><a href=/logout>Logout</a><form method=post action=/login><input name=user type=text><input name=pw type=password><button>Log in</button></form>"
ROOMS = "<title>R</title><h1>Rooms</h1><a href=/logout>Logout</a><table><tr><td><input name=roomName></td><td><select name=type><option>Single<option>Double</select></td></tr></table>"


def test_signs_in_again_and_a_list_choice_is_not_a_field_name(monkeypatch):
    live, logins = set(), []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def out(self, code, body=b"", **h):
            self.send_response(code)
            for k, v in h.items():
                self.send_header(k.replace("_", "-"), v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/logout":
                live.clear()
            ok = any(f"s={x}" in (self.headers.get("Cookie") or "") for x in live)
            if self.path == "/rooms" and not ok:
                return self.out(302, Location="/login")
            self.out(200, (ROOMS if self.path == "/rooms" else LOGIN).encode(), Content_Type="text/html")

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            logins.append(1)
            live.add(str(len(logins)))
            self.out(302, Location="/rooms", Set_Cookie=f"s={len(logins)}; Path=/")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    for name in ("audit", "save_film"):
        monkeypatch.setattr(studio, name, lambda *a, **k: "")
    monkeypatch.setattr(studio, "td_values", lambda cid: {})
    monkeypatch.setattr(studio, "_diagnose", lambda *a: {"verdict": "product_bug"})

    def progress(*a):
        pass
    progress.shot = progress.emit = lambda *a, **k: None
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        assert discover.ui_login(pg, base, "a@b.c", "x")
        assert [b["label"] for b in pg.evaluate(discover.SURFACE_JS)["boxes"]][0] == "roomName"          # not "Single", the first choice of the list beside it
        ctx = {"page": pg, "c": {"url": base}, "email": "a@b.c", "pw": "x", "hooks": {}}
        studio_ext.remember_signed_in(ctx)
        item = {"id": "S1", "type": "flow", "title": "Rooms", "steps": [{"do": "goto", "value": "/rooms"}, {"do": "expect_text", "value": "Rooms"}]}
        live.clear()                                                        # the site ends the session
        r = studio._exec_flow("x", item, ctx, progress)
        assert r["status"] == "passed" and len(logins) == 2
        live.clear()
        r = studio._exec_flow("x", {**item, "writes": True}, ctx, progress)     # a test that saves, but pressed nothing yet: nothing can be saved, so it runs once more
        assert r["status"] == "passed" and len(logins) == 3
        live.clear()
        pressed = {**item, "writes": True, "steps": [{"do": "goto", "value": "/rooms"}, {"do": "press", "value": "Tab"}, {"do": "expect_text", "value": "Rooms"}]}
        r = studio._exec_flow("x", pressed, ctx, progress)                  # it pressed something: it may have saved, so never done twice, never called a bug
        assert r["status"] == "needs_review" and "signed the test user out" in r["summary"] and len(logins) == 4
        bad = {**item, "steps": [{"do": "goto", "value": "/rooms"}, {"do": "expect_text", "value": "Suites"}]}
        assert studio._exec_flow("x", bad, ctx, progress)["status"] == "failed" and len(logins) == 4           # still signed in: a real failure stays one
        out = {**item, "steps": [{"do": "goto", "value": "/rooms"}, {"do": "click", "target": "Logout"}, {"do": "goto", "value": "/rooms"}, {"do": "expect_no_text", "value": "Log in"}]}
        r = studio._exec_flow("x", out, ctx, progress)
        assert r["status"] == "skipped" and "Sign-out check" in r["summary"] and len(logins) == 4, "a read-only project signs out only with the permission"
        ctx["hooks"]["allow_signout"] = True
        r = studio._exec_flow("x", out, ctx, progress)
        assert r["status"] == "failed" and len(logins) == 5, "a test that signs out itself is judged, and the browser is signed in again for the next one"
    srv.shutdown()


def test_never_asks_for_a_name_on_a_sign_in_or_sign_up_page():
    import flowrun
    from playwright.sync_api import sync_playwright
    asked = []
    hooks = {"ask_target": lambda label, field: asked.append(label) or "x"}
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        pg.set_content("<h1>Create your admin account</h1><input type=email><input type=password><input type=password><button>Create account</button>")
        loc, how = flowrun._find(pg, "New workspace", hooks)
        assert loc is None and not asked and hooks.get("signed_out_seen") and "sign-in page" in how
        pg.set_content("<h1>Home</h1><button>Other</button>")
        flowrun._find(pg, "New workspace", hooks)
        assert asked == ["New workspace"], "a signed-in page with no such button still asks the tester"
