"""Security extras and privacy/compliance: a careless fake site is caught on every point, and a careful one gets no finding."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import compliance   # noqa: E402
import seccheck   # noqa: E402

MODE = {"careful": False}
FAKE_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"

HOME_BAD = """<html><head><title>Shop</title><script src="/app.js"></script>
<script>document.cookie="_ga=GA1.1.123; path=/";</script></head><body><h1>Shop</h1>
<div id="cookie-banner">We use cookies to improve the site. <button>Accept all</button></div>
<footer><a href="/privacy">Privacy policy</a> <a href="/terms">Terms of use</a></footer></body></html>"""
HOME_GOOD = """<html><head><title>Shop</title><script src="/clean.js"></script></head><body><h1>Shop</h1>
<div id="cookie-banner">We use cookies. <button>Accept all</button> <button>Reject all</button></div>
<script>document.querySelectorAll('#cookie-banner button')[0].onclick=()=>{document.cookie="_ga=GA1.1.1; path=/"}</script>
<footer><a href="/privacy">Privacy policy</a> <a href="/terms">Terms of use</a></footer></body></html>"""
APP_JS = "const cfg={key:'" + FAKE_KEY + "', api:'http://10.0.0.5:8080/v1'};\n//# sourceMappingURL=app.js.map"
SIGNED = {"sid": "abc"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):                                     # noqa: D102
        pass

    def send(self, code, body, ctype="text/html", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):                                             # noqa: N802
        p, careful = self.path.split("?")[0], MODE["careful"]
        signed = "sid=abc" in (self.headers.get("Cookie") or "")
        if p == "/":
            return self.send(200, HOME_GOOD if careful else HOME_BAD)
        if p == "/app.js":
            return self.send(200, APP_JS, "application/javascript")
        if p == "/clean.js":
            return self.send(200, "console.log('hi')", "application/javascript")
        if p == "/app.js.map":
            return self.send(200, json.dumps({"version": 3, "sources": ["src/app.ts"]}), "application/json")
        if p == "/privacy":
            return self.send(200 if careful else 404, "Privacy")
        if p == "/terms":
            return self.send(200, "Terms")
        if p == "/api/data":
            if not signed:
                return self.send(401, "{}", "application/json")
            origin = self.headers.get("Origin")
            cors = {} if careful or not origin else {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true"}
            card = "**** **** **** 1111" if careful else "4111 1111 1111 1111"
            return self.send(200, json.dumps({"name": "Asha", "card": card}), "application/json", cors)
        if p.startswith("/api/"):
            return self.send(404, '{"error": "not found"}' if careful else "Traceback (most recent call last):\n  File \"/srv/app/views.py\", line 12", "text/plain")
        if p == "/upload":
            return self.send(200, '<h1>Upload</h1><input type="file"' + (' accept=".pdf,.png"' if careful else "") + ">")
        if p == "/chat":
            note = "<p>AI assistant. Answers may contain mistakes, check important facts.</p>" if careful else ""
            return self.send(200, f"<h1>Help</h1>{note}<textarea placeholder='Type a message'></textarea><button>Send</button>")
        if p == "/app":
            return self.send(200, "<h1>App</h1><button onclick=\"fetch('/logout').then(()=>{document.cookie='sid=; Max-Age=0; path=/'})\">Log out</button>")
        if p == "/logout":
            return self.send(200, "bye")                         # careless: the server never ends the login
        return self.send(404, "nope")


def _serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


EPS = [{"method": "GET", "path": "/api/data"}, {"method": "GET", "path": "/api/items/{id}"}]


def test_personal_numbers_need_a_right_check_digit():
    assert [k for k, _ in compliance.personal_numbers("card 4111 1111 1111 1111")] == ["c_card"]
    assert compliance.personal_numbers("order 4111 1111 1111 1112") == []                  # wrong check digit: an order number, not a card
    assert compliance.personal_numbers("card **** **** **** 1111") == []
    assert [k for k, _ in compliance.personal_numbers("PAN ABCPE1234F")] == ["c_pan"]
    assert compliance.verhoeff("234123412346") and not compliance.verhoeff("234123412345")
    assert seccheck.secrets_in("x='" + FAKE_KEY + "'")[0][1] == "AKIAABCD…"                  # never the whole secret in a bug
    assert seccheck.trace_in('{"stack": "TypeError: x"}') and not seccheck.trace_in("Page not found")


def test_a_careless_site_is_caught_and_a_careful_one_is_not():
    from playwright.sync_api import sync_playwright
    srv, base = _serve()
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            for careful in (False, True):
                MODE["careful"] = careful
                page = br.new_page()
                page.context.add_cookies([{"name": "sid", "value": "abc", "url": base}])
                hdr = {"Cookie": "sid=abc"}
                keys = []
                for res in (seccheck.check_sources(page, base, ["/"]), seccheck.error_pages(base, EPS, hdr), seccheck.cors(base, EPS, hdr),
                            seccheck.uploads(page, base, ["/upload"], allow_write=False), seccheck.rate_limit(base, EPS, hdr, True, n=8),
                            compliance.consent(br, base, wait_ms=600), compliance.legal_links(br, base, lambda u: seccheck.http(u)[0]),
                            compliance.scan_personal([("/api/data", seccheck.http(base + "/api/data", hdr)[2])]),
                            compliance.data_rights(["Settings: change password, Delete account"] if careful else ["Settings: change password"]),
                            compliance.ai_disclosure(page, base, "/chat")):
                    keys += [c["key"] for c in res[0]]

                def login(pg, b, email, pwd):
                    pg.context.add_cookies([{"name": "sid", "value": "abc", "url": b}])
                    pg.goto(b + "/app")
                    return True
                if not careful:
                    keys += [c["key"] for c in seccheck.session_after_signout(br, base, "qa@x.test", "pw", EPS, login)[0]]
                page.context.close()
                if careful:
                    assert keys == [], keys                                              # the missing data download is a note, not a finding
                else:
                    assert {"x_secret", "x_internal", "x_map", "x_trace", "x_cors", "x_upload_any", "x_session",
                            "c_before", "c_noreject", "c_privacy", "c_card", "c_ai_label", "c_ai_note"} <= set(keys), keys
                    assert not {"c_export", "c_delete"} & set(keys), "not seeing an option proves nothing"
            br.close()
    finally:
        srv.shutdown()


def test_the_checks_join_the_suite_and_the_map():
    import studio
    import suitebuild
    import testmap
    d = {"screens": [{"name": "Home", "path": "/"}]}
    assert suitebuild.builtin_item("x", d, "seccheck")["id"] == "SEC-extra" and suitebuild.builtin_item("x", d, "compliance")["id"] == "COMP-privacy"
    assert "seccheck" in studio.EXEC and "compliance" in studio.EXEC
    looked = {"checked": {"SEC-extra": {"codes": {"x_secret": {"/": "ok"}}}}}          # a whole-site row is "tested" only for what the check looked at
    have = testmap.coverage_keys([{"id": "SEC-extra", "type": "seccheck"}, {"id": "COMP-privacy", "type": "compliance"}], {"SEC-extra": "passed"}, [], [], {}, looked)
    rows = {r["id"]: r for r in testmap.build({}, have, {})["rows"]}
    assert rows["W.38"]["status"] == "tested" and rows["W.41"]["status"] == "planned"
    row = studio.secext.case_row("x", suitebuild.builtin_item("x", d, "compliance"))
    assert row["kind"] == "Privacy and compliance" and len(row["steps"]) == 6
