"""Role comparison: the same screens for two users, a saved baseline, and a warning when a lower role opens an admin screen."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rolecheck  # noqa: E402


class Site(BaseHTTPRequestHandler):
    role = "viewer"

    def do_GET(self):
        p = self.path.split("#")[0]
        if p == "/users" and Site.role == "viewer":
            body = "<h1>You do not have access to this page</h1>"
        elif p == "/gone":
            self.send_response(302); self.send_header("Location", "/login"); self.end_headers(); return
        else:
            body = "<h1>" + p + "</h1>" + "<p>some real content here</p>" * 60
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body.encode())

    def log_message(self, *a): pass


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright
    srv = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page()
        pg.base = f"http://127.0.0.1:{srv.server_port}"
        yield pg
        br.close()
    srv.shutdown()


SCREENS = [{"name": "Home", "path": "/"}, {"name": "Users and roles", "path": "/users"}, {"name": "Old page", "path": "/gone"}]


def test_each_screen_is_classified(page):
    Site.role = "viewer"
    got = rolecheck.probe_user(page, page.base, SCREENS)
    assert got["/"][0] == "open" and got["/users"][0] == "closed" and got["/gone"][0] in ("login", "broken")


def test_a_lower_role_opening_an_admin_screen_is_a_warning_and_a_change_is_a_failure(page):
    Site.role = "viewer"
    mainp = {"/": ("open", ""), "/users": ("open", "")}
    viewer = rolecheck.probe_user(page, page.base, SCREENS[:2])
    rows = rolecheck.matrix({"Main user": mainp, "Viewer": viewer}, SCREENS[:2])
    problems, warns = rolecheck.judge(rows, "Main user")
    assert not problems and not warns
    base = rolecheck.snapshot(rows)
    Site.role = "admin"                                   # the viewer now opens "Users and roles"
    viewer2 = rolecheck.probe_user(page, page.base, SCREENS[:2])
    rows2 = rolecheck.matrix({"Main user": mainp, "Viewer": viewer2}, SCREENS[:2])
    problems, warns = rolecheck.judge(rows2, "Main user", base)
    assert any("Users and roles" in x and "closed" in x and "open" in x for x in problems)
    assert any("Users and roles" in w for w in warns)


def test_idor_finds_a_record_that_opens_by_address_but_not_one_that_is_refused(page):
    """The other user is not shown these records. One opens anyway (possible IDOR); one says not found; one says no access; one is the user's own."""
    pages = {"/orders/101": "<h1>Order 101</h1><p>Customer: Meera, total 52,000. Delivery to Pune.</p>",
             "/orders/102": "<h1>Not found</h1><p>This order does not exist.</p>",
             "/orders/103": "<h1>Access denied</h1><p>You do not have access to this page.</p>",
             "/list": '<a href="/orders/101">a</a><a href="/orders/104">b</a><a href="/about">c</a>'}
    pg = page                                                                          # its own made-up host, so the other tests' site is not touched
    pg.route("http://x.test/**", lambda r: r.fulfill(body="<html><body>" + pages.get(r.request.url.replace("http://x.test", ""), "<p>other page with enough words to count</p>") + "</body></html>", content_type="text/html"))
    pg.goto("http://x.test/list")
    assert rolecheck.record_links(pg) == {"/orders/101", "/orders/104"}                # /about names no record
    found = rolecheck.idor(pg, "http://x.test", {"/orders/101", "/orders/102", "/orders/103", "/orders/104"}, {"/orders/104"})
    pg.unroute("http://x.test/**")
    assert [x[0] for x in found] == ["/orders/101"], found
    assert "Order 101" in found[0][1]
