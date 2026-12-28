"""Looking inside forms must never change the site, whatever a button is called."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover  # noqa: E402

PAGE = """<h1>Learning</h1>
<button onclick="fetch('/api/import',{method:'POST'})">Import</button>
<button onclick="fetch('/api/draft',{method:'POST'}).catch(()=>0)">New draft</button>
<button onclick="fetch('/api/options').then(()=>{document.getElementById('d').innerHTML='<div role=dialog><form><label>Name <input name=n></label></form></div>'})">New tender</button>
<div id=d></div>"""


def test_a_button_that_acts_at_once_never_reaches_the_site():
    from playwright.sync_api import sync_playwright
    seen = []

    def site(route):
        r = route.request
        seen.append((r.method, r.url.split("shop.example")[1]))
        route.fulfill(status=200, content_type="text/html" if r.url.endswith("/x") else "application/json", body=PAGE if r.url.endswith("/x") else "{}")
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context()
        ctx.route("http://shop.example/**", site)
        page = ctx.new_page()
        page.goto("http://shop.example/x")
        out = discover.deep_inspect(page, "/x", "http://shop.example", lambda *_: None)
        assert [o["via"] for o in out] == ["New tender"] and out[0]["boxes"]              # forms are still read
        assert ("GET", "/api/options") in seen and not [s for s in seen if s[0] != "GET"]
        page.evaluate("fetch('/api/later',{method:'POST'})")                              # afterwards the page works as before
        page.wait_for_timeout(300)
        assert ("POST", "/api/later") in seen
        br.close()
