"""Site health checks find broken links and pictures, missing headings and a dead phone menu, and say nothing about a clean page."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import sitecheck   # noqa: E402

BAD = """<html><head><title>Home</title></head><body><nav><a href="/ok">Ok page</a><a href="/gone">Gone page</a><a href="/logout">Log out</a></nav>
<img src="/missing.png" width="40" height="40"><input name="user_email" type="text"><h1>A</h1><h1>B</h1></body></html>"""
GOOD = """<html lang="en"><head><title>Home</title><meta name="description" content="A good description of this page, long enough to count."><meta name="viewport" content="width=device-width">
</head><body><nav><a href="/ok">Ok page</a></nav><h1>Welcome</h1><input name="user_email" type="email"></body></html>"""
HITS = []


class H(BaseHTTPRequestHandler):
    def do_GET(self):                                             # noqa: N802
        HITS.append(self.path)
        page = {"/": BAD, "/good": GOOD, "/ok": GOOD}.get(self.path)
        code = 200 if page else 404
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((page or "nope").encode())

    def log_message(self, *a):                                    # noqa: D102
        pass


def _run(path):
    from playwright.sync_api import sync_playwright
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        cards, rows = sitecheck.run(pg, base, [{"name": "Home", "path": path}])
        b.close()
    srv.shutdown()
    return cards, rows


def test_a_careless_page_is_reported_and_a_clean_one_is_not():
    del HITS[:]
    cards, rows = _run("/")
    keys = {c["key"] for c in cards}
    assert {"s_link", "s_img", "s_h1x", "s_meta", "s_view", "s_mail"} <= keys, keys
    link = next(c for c in cards if c["key"] == "s_link")
    assert "/gone" in link["tester"] and "404" in link["tester"] and link["owner"] == "Frontend"
    assert "/logout" not in HITS, "a log-out link must never be fetched"
    clean, rows = _run("/good")
    assert [c for c in clean if c["class"] != "security"] == [] and rows[0]["findings"] == 0      # the test server sends no protection headers: those cards are judged in the security test below


def test_only_plain_links_are_ever_fetched():
    assert sitecheck.safe_link("https://x.test/about", "About")
    for href, text in (("https://x.test/logout", "Log out"), ("https://x.test/a", "Delete account"), ("mailto:a@b.c", ""), ("https://x.test/pay/now", "Pay"), ("https://x.test/a", "Approve")):
        assert not sitecheck.safe_link(href, text), href


def test_the_mail_draft_lists_each_distinct_problem_once_and_is_not_sent(tmp_path):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "Shop", "url": "http://x.test"})
    cards = [sitecheck._card("s_link", p, f"the link \"Gone\" (/gone) answers 404", p) for p in ("/a", "/b", "/c")] + [sitecheck._card("s_img", "/a", "1 picture(s) did not load", "/a")]
    studio.record_api_bugs(cid, {"id": "SITE-health", "type": "sitecheck", "title": "Site health", "area": "Whole site"}, cards, "r1", "http://x.test")
    d = studio.mail_draft(cid)
    assert d["subject"].startswith("[QA] 2 open problem(s) on Shop")
    assert "affects 3 pages" in d["body"] and d["body"].count("[Medium]") == 2 and "Nothing" not in d["body"]
    assert d["mailto"].startswith("mailto:?subject=") and len(d["mailto"]) < 2600


def test_a_heading_that_comes_late_is_not_missing():
    import sitecheck
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        pg.route("**/*", lambda r: r.fulfill(content_type="text/html", body="<html lang=en><meta name=description content='A long enough description'><meta name=viewport content=x><body><script>setTimeout(()=>document.body.innerHTML='<h1>Rentals</h1>',2000)</script>"))
        cards, _ = sitecheck.check_page(pg, "http://x.test", "/rentals", "Rentals", {}, {}, False)
        assert "s_h1" not in [c["key"] for c in cards]


def test_security_look_names_missing_headers_unsafe_cookies_and_plain_http():
    """A page that sends no protection headers and sets a session cookie with no flags: each gap is one card. A page that sends them all gives none."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from playwright.sync_api import sync_playwright

    def serve(safe):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Set-Cookie", "session_id=abc" + ("; HttpOnly; SameSite=Lax" if safe else ""))
                if safe:
                    for k, v in (("Content-Security-Policy", "default-src 'self'"), ("X-Frame-Options", "DENY"), ("X-Content-Type-Options", "nosniff")):
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(b"<html><body>hello</body></html>")
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv
    out = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for name, safe in (("weak", False), ("safe", True)):
            srv = serve(safe)
            pg = b.new_page()
            pg.goto(f"http://127.0.0.1:{srv.server_port}/")
            out[name] = {c["key"] for c in sitecheck.security_checks(pg, f"http://127.0.0.1:{srv.server_port}", "/")}
            srv.shutdown()
        b.close()
    assert {"s_csp", "s_frame", "s_sniff", "s_cookie"} <= out["weak"] and "s_https" not in out["weak"], out      # a local server is never reported for lacking https
    assert out["safe"] == set(), out
