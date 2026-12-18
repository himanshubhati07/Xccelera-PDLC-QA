"""Visual comparison ignores small noise but catches a real change; cross-browser runs the same pages in the other browsers."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import crossbrowser as cb   # noqa: E402
import fake_site   # noqa: E402

PAGE = "<html><body style='margin:0'><h1>Team</h1><div style='width:600px;height:300px;background:%s'>%s</div></body></html>"


def _shot(pg, html):
    pg.route("http://x.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
    pg.goto("http://x.test/team")
    pg.wait_for_timeout(200)
    return pg.screenshot(type="png")


def test_visual_baseline_then_same_then_different(tmp_path):
    from playwright.sync_api import sync_playwright
    screens = [{"name": "Team", "path": "/team"}]
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.route("http://x.test/**", lambda r: r.fulfill(body=PAGE % ("#cbd5e1", "members"), content_type="text/html"))
        c, rows, d = cb.run_visual(pg, "http://x.test", screens, tmp_path)
        assert rows[0]["state"] == "baseline saved" and c == []
        c, rows, d = cb.run_visual(pg, "http://x.test", screens, tmp_path)
        assert rows[0]["state"] == "same" and c == []
        pg.unroute("http://x.test/**")
        pg.route("http://x.test/**", lambda r: r.fulfill(body=PAGE % ("#ef4444", "members"), content_type="text/html"))
        c, rows, d = cb.run_visual(pg, "http://x.test", screens, tmp_path)
        assert rows[0]["state"] == "different" and rows[0]["diff"] > 2 and c[0]["key"] == "p_visual" and d and next(iter(d.values()))[:4] == b"\x89PNG"
        assert cb.accept_new(tmp_path, "/team")
        c, rows, d = cb.run_visual(pg, "http://x.test", screens, tmp_path)
        assert rows[0]["state"] == "same"
        b.close()


def test_other_browsers_open_the_same_pages():
    from playwright.sync_api import sync_playwright
    srv, base = fake_site.start()
    try:
        with sync_playwright() as p:
            cards, rows = cb.run_cross(p, base, fake_site.USER, fake_site.PASSWORD, [{"name": "Team", "path": "/team"}, {"name": "Items", "path": "/items"}])
        used = {r["browser"] for r in rows if not r.get("error")}
        assert used <= {"firefox", "webkit"} and used, rows
        assert all(r["diff"] == [] for r in rows if not r.get("error")), rows
        assert cards == []
    finally:
        srv.shutdown()
