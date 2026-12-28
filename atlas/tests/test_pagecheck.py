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
    # the detail belongs to the page the steps name, and two different console errors are two bugs
    studio.record_api_bugs(cid, item, [pagecheck._card("p_label", "/a", "4 field(s) without a label: x", "A"), pagecheck._card("p_label", "/b", "1 field(s) without a label: y", "B"),
                                       pagecheck._card("p_console", "/a", "TypeError: name", "A"), pagecheck._card("p_console", "/b", "QR code 12 is empty", "B"), pagecheck._card("p_console", "/c", "QR code 7 is empty", "C")], "r1", "http://x.test")
    label, one, two = studio.bugs_of(cid)[1:]
    assert "/a" in label["steps"][0] and label["actual"].startswith("On /a: 4 field(s)") and "2 pages" in label["actual"]
    assert "TypeError" in one["title"] and "TypeError" in one["actual"] and two["evidence"]["pages"] == ["/b", "/c"] and two["actual"].startswith("On /b: QR code 12")


def test_screens_on_one_address_with_different_routes_are_each_checked_once(monkeypatch):
    import pagecheck
    seen = []
    monkeypatch.setattr(pagecheck, "check_page", lambda page, base, path, name="": (seen.append(path) or ([], 10)))
    screens = [{"name": "A", "path": "/", "route": "#/a"}, {"name": "B", "path": "/", "route": "#/b"}, {"name": "C", "path": "/", "route": "#/a"}, {"name": "Home", "path": "/"}]
    pagecheck.run(None, "http://x", screens)
    calls = []
    monkeypatch.setattr(pagecheck, "check_page", lambda pg, b, p, n: (calls.append(p), ([{"key": "console"}] if len(calls) == 1 else [], 5))[1])
    lost = iter([True])
    cards, rows = pagecheck.run(None, "http://x", screens[:1], signed_out=lambda: next(lost, False))          # errors of a page seen without a login are not the page's fault
    assert cards == [] and calls == ["/#/a"] * 2
    assert seen == ["/#/a", "/#/b", "/"]


def test_layout_checks_notice_tiny_clipped_and_crooked_things():
    html = """<html lang=en><head><title>t</title></head><body><p style="font-size:9px">tiny words here</p>
    <div><button style="height:60px">Save</button><button style="height:20px;margin-top:9px">Cancel</button></div>
    <button style="width:30px;overflow:hidden;white-space:nowrap">A very long label</button></body></html>"""
    cards, _ = _run(html)
    keys = {c["key"] for c in cards}
    assert {"p_smalltext", "p_crooked", "p_clipped", "p_noheading"} <= keys, keys


def _keys(body):
    return {c["key"]: c["actual"] for c in _run(f"<!doctype html><html lang=en><head><title>t</title><style>body{{font:14px Arial}}</style></head><body>{body}</body></html>")[0]}


def test_layout_checks_say_nothing_about_ordinary_pages():
    """Each line is something a normal, good site has. One wrong bug here is one wrong bug on almost every site."""
    assert _keys("""<h1>Help</h1><p>Read our <a href="/x">terms of use</a> and <a href="/y">rules</a><sup style="font-size:9px">note one</sup> 12 <span><a href="#n" aria-label="Jump up" style="font-size:8px">^</a></span><a href="#o" aria-label="Jump down"><svg width=8 height=8></svg></a>.</p>
      <ul style="line-height:1.2"><li><a href="/a">Home</a></li><li><a href="/b">Contact</a></li><li><a href="/c">About us</a></li></ul>
      <label><input type=checkbox> Agree</label><label><input type=radio name=r> One</label><label><input type=radio name=r> Two</label><label>Size <select><option>Small</option></select></label>
      <label style="position:relative;padding-left:30px"><input type=checkbox style="opacity:0;position:absolute;width:1px;height:1px">Own drawing</label>
      <a href="#m" style="position:absolute;left:-9999px">Skip to content</a>
      <button>x<span style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap">Close this window</span></button>
      <h2 style="width:80px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis">A long heading that ends in dots</h2>
      <button style="width:90px;overflow:hidden;white-space:nowrap"><span style="display:block;overflow:hidden;text-overflow:ellipsis">A long label that ends in dots</span></button>
      <div style="height:0;overflow:hidden"><button style="width:10px;height:10px">a</button><button style="width:10px;height:10px">b</button><span style="font-size:8px">closed menu</span></div>
      <div style="width:120px"><button style="display:block;height:30px;margin-bottom:4px">First</button><button style="display:block;height:30px">Second</button></div>
      <div style="display:flex;align-items:center;gap:8px"><button style="height:48px">Buy now</button><button style="height:30px" aria-label="Like">+</button></div>
      <div><button style="font-size:18px;padding:6px 10px">Save</button> <button>Cancel</button></div>""") == {}
    assert _keys("<h3>Only a small heading</h3><p>words</p>") == {}, "a heading of any level is a heading"
    assert _keys("<my-page></my-page><script>customElements.define('my-page', class extends HTMLElement{constructor(){super();this.attachShadow({mode:'open'}).innerHTML='<h1>Shop</h1>'}})</script>") == {}
    assert _keys("<div id=d></div><script>setTimeout(()=>{d.innerHTML='<h1>Late</h1>'},2600)</script>") == {}, "a page that draws itself late"


def test_layout_checks_still_find_what_is_really_wrong():
    got = _keys("""<h1>Mail</h1><div style="font-size:0"><button aria-label="Edit" style="width:14px;height:14px;padding:0">e</button><button aria-label="Delete" style="width:14px;height:14px;padding:0">d</button></div>""")
    assert set(got) == {"p_tiny"} and got["p_tiny"].startswith("2 control(s)") and "Edit" in got["p_tiny"]
    got = _keys("""<h1>Shop</h1><p style="font-size:9px">delivery conditions</p><div style="display:flex;align-items:flex-start"><button style="height:32px">Save</button><button style="height:32px;margin-top:9px">Cancel</button></div>
      <h2 style="width:90px;overflow:hidden;white-space:nowrap">Everything for the garden</h2>""")
    assert set(got) == {"p_smalltext", "p_crooked", "p_clipped"} and "Save / Cancel" in got["p_crooked"]
    assert set(_keys("<p>words without any heading</p>")) == {"p_noheading"}


SHAKY = """<html lang="en"><head><title>Team</title></head><body><h1>Team</h1>
<p style="color:#bbb;background:#fff">Grey text that is hard to read on white</p>
<div id="slot"></div><div style="height:600px;background:#eef">Read this</div>
<script>setTimeout(() => { const d = document.getElementById('slot'); d.style.height = '400px'; d.textContent = 'late banner'; }, 300);</script></body></html>"""


def test_core_web_vitals_and_axe_find_shifting_layout_and_unreadable_contrast():
    cards, rows = _run(SHAKY)
    keys = {c["key"] for c in cards}
    assert "p_cls" in keys, keys                                                 # content pushed down after load
    assert "p_axe_serious" in keys or "p_axe_critical" in keys, keys            # grey on white fails WCAG colour contrast
    axe = next(c for c in cards if c["key"].startswith("p_axe"))
    assert "color-contrast" in axe["actual"]
    assert rows[0].get("cls", 0) > 0.1 and rows[0].get("axe", 0) >= 1
