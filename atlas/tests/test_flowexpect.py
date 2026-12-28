import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flowrun  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PAGE = """<body><form onsubmit="event.preventDefault();setTimeout(()=>{document.getElementById('m').textContent='Wrong email or password'},1200)">
<input name=email><button>Sign in</button></form><div id=m class="msg-error"></div></body>"""


def test_a_late_error_message_in_other_words_counts_as_the_refusal_the_test_wanted():
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(PAGE)
        pg.click("button")
        status, detail = flowrun.do_step(pg, "http://x", {"do": "expect_text", "value": "failed"}, wait_ms=3000)
        assert status == "passed" and "Wrong email or password" in detail
        pg.set_content("<body><p>Welcome back</p></body>")
        status, _ = flowrun.do_step(pg, "http://x", {"do": "expect_text", "value": "failed"}, wait_ms=1000)
        assert status == "failed"                                                  # no error message at all is still a failure
        status, _ = flowrun.do_step(pg, "http://x", {"do": "expect_text", "value": "Dashboard"}, wait_ms=1000)
        assert status == "failed"                                                  # an ordinary text is never replaced by an error message
        b.close()


def test_a_check_with_no_text_is_skipped_not_run():
    import flowrun
    for do in ("expect_text", "expect_no_text", "expect_url"):
        for empty in (None, "", "undefined"):
            assert flowrun.do_step(None, "http://x", {"do": do, "value": empty})[0] == "skipped"


def _page_with(html):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html.encode())
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


SLOW = "<body><div class='spinner' style='width:20px;height:20px'>loading</div><script>setTimeout(()=>{document.body.innerHTML='<p>Report ready</p>'},5500)</script></body>"
SLOW_NO_SPINNER = "<body><p>wait</p><script>setTimeout(()=>{document.body.innerHTML='<p>Report ready</p>'},5500)</script></body>"


def test_a_slow_page_with_a_spinner_is_given_more_time_but_one_without_is_not():
    import flowrun
    from playwright.sync_api import sync_playwright
    res = {}
    for name, html in (("spinner", SLOW), ("plain", SLOW_NO_SPINNER)):
        srv = _page_with(html)
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            pg.goto(f"http://127.0.0.1:{srv.server_port}/")
            res[name] = flowrun.do_step(pg, "", {"do": "expect_text", "value": "Report ready"}, 2000)[0]
            b.close()
        srv.shutdown()
    assert res == {"spinner": "passed", "plain": "failed"}, res


def test_a_hidden_copy_of_the_words_does_not_decide():
    """A closed menu repeats page names, a list has choices, and a page may draw itself late."""
    from playwright.sync_api import sync_playwright
    html = """<ul style="display:none"><li>My account</li><li>Gone</li></ul><h1>My account</h1><select><option>Pick one</option><option>Select a subject</option></select>
              <div id=d></div><script>setTimeout(()=>{d.innerHTML='<button>Next</button>'},1500)</script>"""
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        pg.set_content(html)
        ok = lambda do, **k: flowrun.do_step(pg, "http://x.test", {"do": do, **k}, hooks={}, wait_ms=1500)[0]
        assert ok("expect_visible", target="Next") == "passed"
        assert ok("expect_text", value="My account") == "passed" and ok("expect_text", value="Select a subject") == "passed"
        assert ok("expect_text", value="Gone") == "failed" and ok("expect_no_text", value="Gone") == "passed"
        assert ok("expect_no_text", value="My account") == "failed"                 # the visible one counts, although a hidden one comes first


def test_a_tick_box_with_the_exact_name_beats_a_link_that_only_contains_it():
    import discover
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        pg.set_content("<a href='#p'>Combination Pliers</a><label><input type=checkbox id=c> Pliers</label><section><h1>Claw Hammer</h1><input name=quantity type=text></section>")
        assert flowrun.do_step(pg, "http://x.test", {"do": "click", "target": "Pliers"}, hooks={})[0] == "passed" and pg.is_checked("#c")
        assert [b["label"] for b in pg.evaluate(discover.SURFACE_JS)["boxes"]] == ["quantity"], "the page title is not the name of a field"


def test_clicking_a_choice_of_a_list_chooses_it():
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        pg.set_content("<select id=q><option disabled selected>Select a subject</option><option>Other</option></select><select id=s><option>Newest</option><option>Name (Z - A)</option><option>Approve</option></select>")
        flowrun.do_step(pg, "http://x.test", {"do": "click", "target": "Approve"}, hooks={})
        assert pg.eval_on_selector("#s", "e => e.value") == "Newest", "an approval is never chosen without asking"
        assert flowrun.do_step(pg, "http://x.test", {"do": "click", "target": "Name (Z - A)"}, hooks={})[0] == "passed"
        assert pg.eval_on_selector("#s", "e => e.value") == "Name (Z - A)"
        assert flowrun.do_step(pg, "http://x.test", {"do": "click", "target": "Select a subject"}, hooks={})[0] == "passed", "the grey first line only opens the list"


def test_a_disabled_submit_button_is_the_refusal_in_a_negative_scenario_and_a_clear_failure_otherwise():
    import flowrun
    from playwright.sync_api import sync_playwright
    srv = _page_with("<body><button disabled>Create</button></body>")
    out = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_port}/")
        out["neg"] = flowrun.do_step(pg, "", {"do": "click", "target": "Create"}, 2000, {"negative": True, "allow_write": True})
        out["pos"] = flowrun.do_step(pg, "", {"do": "click", "target": "Create"}, 2000, {"allow_write": True})
        b.close()
    srv.shutdown()
    assert out["neg"][0] == "passed" and "disabled" in out["neg"][1]
    assert out["pos"][0] == "failed" and "disabled" in out["pos"][1]


def test_a_button_that_appears_a_moment_after_the_click_is_found_not_asked_about():
    import flowrun
    from playwright.sync_api import sync_playwright
    srv = _page_with("<body><button id=o onclick=\"setTimeout(()=>{document.body.insertAdjacentHTML('beforeend','<button>Create and open</button>')},1500)\">New tender</button></body>")
    asked = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_port}/")
        pg.click("#o")
        loc, how = flowrun._find(pg, "Create and open", {"ask_target": lambda label, field: asked.append(label)})
        b.close()
    srv.shutdown()
    assert loc is not None and not asked


def test_words_split_over_two_lines_or_hidden_behind_a_panel_are_found():
    import flowrun
    from playwright.sync_api import sync_playwright
    html = """<body><h1>Find your next<br>set of notes</h1><button onclick="document.getElementById('p').hidden=false">Filters</button>
    <div id=p hidden><b>Sort by</b><label><input type=radio name=s> Price: low to high</label></div></body>"""
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        pg.route("http://x.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
        pg.goto("http://x.test/")
        one = flowrun.do_step(pg, "http://x.test", {"do": "expect_text", "value": "Find your next set of notes"}, 1500, {})
        two = flowrun.do_step(pg, "http://x.test", {"do": "expect_text", "value": "Sort by"}, 1500, {})
        three = flowrun.do_step(pg, "http://x.test", {"do": "expect_text", "value": "Nothing like this anywhere"}, 800, {})
        b.close()
    assert one[0] == "passed" and "more than one line" in one[1], one
    assert two[0] == "passed" and "Filters" in two[1], two
    assert three[0] == "failed" and "not behind a menu" in three[1], three
