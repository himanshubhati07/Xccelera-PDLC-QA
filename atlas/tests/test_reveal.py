"""A test that says 'click Free only' must find it behind the Filters button before it ever asks the tester."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import flowrun   # noqa: E402

SHOP = """<html><body><h1>All notes</h1><button id="f" aria-expanded="false" onclick="p.hidden=false;this.setAttribute('aria-expanded','true')">Filters</button>
<button onclick="document.title='deleted'">Delete everything</button>
<div id="p" hidden><label><input type="checkbox" id="free"> Free only</label><button>Price: low to high</button></div>
<script>var p=document.getElementById('p')</script></body></html>"""
FLAT = """<html><body><h1>All notes</h1><button>Filters</button><div id="p" hidden>Free only</div></body></html>"""


def _page(html):
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    br = pw.chromium.launch()
    page = br.new_page()
    page.set_content(html)
    return pw, br, page


def test_a_control_behind_the_filters_button_is_found_without_asking():
    pw, br, page = _page(SHOP)
    try:
        asked = []
        hooks = {"ask_target": lambda label, field: asked.append(label)}
        loc, how = flowrun._find(page, "Free only", hooks)
        assert loc is not None and "behind “Filters”" in how and not asked
        assert hooks["revealed_now"] == {"was": "Free only", "after": "Filters"}
        loc2, _ = flowrun._find(page, "Price: low to high", {})
        assert loc2 is not None                                          # the panel is open now: found at once
        assert page.title() != "deleted"                                  # a risky button was never pressed
    finally:
        br.close()
        pw.stop()


def test_when_nothing_is_behind_the_menus_the_tester_is_asked():
    pw, br, page = _page(FLAT)
    try:
        asked = []
        loc, how = flowrun._find(page, "Free only", {"ask_target": lambda label, field: asked.append(label)})
        assert loc is None and asked == ["Free only"]
    finally:
        br.close()
        pw.stop()


def test_a_path_the_tester_taught_presses_the_first_thing_then_finds_the_name():
    pw, br, page = _page(SHOP)
    try:
        loc, _ = flowrun._try(page, "Filters › Free only", False)
        assert loc is not None
    finally:
        br.close()
        pw.stop()


DRAWER = """<html><body><h1>All notes</h1><a href="#cats">Categories</a><a id="nav" href="/other" onclick="document.title='left the page';return false">Home</a>
<button onclick="d.hidden=false">Filters</button>
<div id="d" hidden role="dialog"><button onclick="d.hidden=true">Close filters</button><button>Clear all</button>
<div role="tablist"><button role="tab" onclick="a.hidden=false;b.hidden=true">Sort by</button><button role="tab" onclick="a.hidden=true;b.hidden=false">Price</button></div>
<div id="a">Popular <button>Price: low to high</button></div><div id="b" hidden><label><input type="radio" name="p"> Free only</label></div></div>
<script>var d=document.getElementById('d'),a=document.getElementById('a'),b=document.getElementById('b')</script></body></html>"""


def test_a_control_two_levels_deep_is_found_and_links_and_close_buttons_are_left_alone():
    pw, br, page = _page(DRAWER)
    try:
        hooks, asked = {}, []
        hooks["ask_target"] = lambda label, field: asked.append(label)
        loc, how = flowrun._find(page, "Free only", hooks)
        assert loc is not None and not asked
        assert hooks["revealed_now"] == {"was": "Free only", "after": "Filters › Price"}
        loc.click()
        assert page.evaluate("document.querySelector('input[name=p]').checked") is True
        assert page.title() != "left the page"                              # the Home link was never pressed
        assert page.is_visible("#d")                                         # "Close filters" was never pressed
    finally:
        br.close()
        pw.stop()
