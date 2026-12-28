"""Read-only runs: a form may be opened, nothing may be saved, and what could not be done is neither a pass nor a bug."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flowrun  # noqa: E402

PAGE = """<h1>Tenders</h1>
<button onclick="document.getElementById('d').innerHTML='<div role=dialog><form onsubmit=\\'fetch(&quot;/save&quot;,{method:&quot;POST&quot;});return false\\'><label>Tender name <input name=n></label><button>Create</button></form></div>'">New tender</button>
<button onclick="fetch('/import',{method:'POST'}).catch(()=>0)">Import now</button><div id=d></div>"""


def go(steps, allow=False):
    from playwright.sync_api import sync_playwright
    posts = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context()
        ctx.route("http://shop.example/**", lambda r: (posts.append(r.request.url) if r.request.method == "POST" else None, r.fulfill(status=200, content_type="text/html", body=PAGE)))
        r = flowrun.run_flow(ctx.new_page(), "http://shop.example", [{"do": "goto", "value": "/"}] + steps, hooks={"allow_write": allow})
        br.close()
    return r, [s["status"] for s in r["steps"]][1:], posts


def test_a_form_opens_read_only_but_nothing_is_saved():
    r, st, posts = go([{"do": "click", "target": "New tender"}, {"do": "expect_visible", "target": "Tender name"}])
    assert st == ["passed", "passed"] and r["ok"] and not posts
    r, st, posts = go([{"do": "click", "target": "New tender"}, {"do": "click", "target": "Create"}, {"do": "expect_text", "value": "Tender saved"}])
    assert st == ["passed", "skipped", "skipped"] and r["ok"] and not posts                 # the missing result is not a bug
    r, st, posts = go([{"do": "click", "target": "Import now"}, {"do": "expect_text", "value": "Imported"}])
    assert st == ["skipped", "skipped"] and not posts


def test_with_permission_a_missing_result_still_fails():
    r, st, posts = go([{"do": "click", "target": "New tender"}, {"do": "click", "target": "Create"}, {"do": "expect_text", "value": "Tender saved"}], allow=True)
    assert not r["ok"] and st[-1] == "failed" and posts
