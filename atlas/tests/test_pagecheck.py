"""Page quality checks find the usual small-screen and accessibility problems, and say nothing about a clean page."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import pagecheck   # noqa: E402

BAD = """<html><body><img src="/a/logo.png"><input name="q"><button><svg></svg></button><div style="width:1200px;height:20px">wide</div></body></html>"""
GOOD = """<html lang="en"><head><title>Team</title></head><body><h1>Team</h1><img src="/a.png" alt="logo"><label for="q">Search</label><input id="q"><button>Save</button></body></html>"""


def _run(html):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.route("http://x.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
        cards, rows = pagecheck.run(pg, "http://x.test", [{"name": "Team", "path": "/team"}])
        b.close()
    return cards, rows


def test_a_careless_page_is_reported_and_a_clean_one_is_not():
    cards, rows = _run(BAD)
    keys = {c["key"] for c in cards}
    assert {"p_alt", "p_label", "p_name", "p_title", "p_lang", "p_overflow"} <= keys and rows[0]["findings"] == len(cards)
    ov = next(c for c in cards if c["key"] == "p_overflow")
    assert "390" in ov["steps"][1] or "768" in ov["steps"][1] and ov["owner"] == "Frontend" and ov["where"]["endpoint"] == "/team"
    clean, rows = _run(GOOD)
    assert clean == [] and rows[0]["findings"] == 0


def test_the_same_page_problem_on_many_pages_is_one_bug(tmp_path):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "http://x.test"})
    item = {"id": "PAGE-quality", "type": "pagecheck", "title": "Page quality", "area": "Whole site"}
    cards = []
    for path in ("/a", "/b", "/c"):
        cards.append(pagecheck._card("p_lang", path, "no lang on <html>", path))
    got = studio.record_api_bugs(cid, item, cards, "r1", "http://x.test")
    bugs = studio.bugs_of(cid)
    assert len(bugs) == 1 and bugs[0]["evidence"]["pages"] == ["/a", "/b", "/c"] and "3 pages" in bugs[0]["actual"]
    assert [new for _b, new in got] == [True, False, False]


def test_screens_on_one_address_with_different_routes_are_each_checked_once(monkeypatch):
    seen = []
    monkeypatch.setattr(pagecheck, "check_page", lambda page, base, path, name="": (seen.append(path) or ([], 10)))
    screens = [{"name": "A", "path": "/", "route": "#/a"}, {"name": "B", "path": "/", "route": "#/b"}, {"name": "C", "path": "/", "route": "#/a"}, {"name": "Home", "path": "/"}]
    pagecheck.run(None, "http://x", screens)
    assert seen == ["/#/a", "/#/b", "/"]


def test_layout_checks_notice_tiny_clipped_and_crooked_things():
    html = """<html lang=en><head><title>t</title></head><body><p style="font-size:9px">tiny words here</p>
    <div><button style="height:60px">Save</button><button style="height:20px;margin-top:9px">Cancel</button></div>
    <button style="width:30px;overflow:hidden;white-space:nowrap">A very long label</button></body></html>"""
    cards, _ = _run(html)
    keys = {c["key"] for c in cards}
    assert {"p_smalltext", "p_crooked", "p_clipped", "p_noheading"} <= keys, keys
