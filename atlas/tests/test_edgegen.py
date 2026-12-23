"""Edge scenarios: made from the fields the explorer saw, run for real against a page with native rules."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import edgegen  # noqa: E402
import flowrun  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

D = {"screens": [{"name": "Profile", "path": "/profile", "surfaces": {"boxes": [
    {"tag": "input", "type": "email", "label": "Work email", "required": True, "inForm": True},
    {"tag": "input", "type": "text", "label": "Search", "required": False, "inForm": False},
    {"tag": "input", "type": "number", "label": "Seats", "min": "1", "max": "10", "inForm": True, "required": False}]}}]}


def test_items_come_from_the_fields_and_know_the_browser_rules():
    items = edgegen.make_items(D)
    titles = [i["title"] for i in items]
    assert any("left empty" in t and "Work email" in t for t in titles)
    assert any("not an e-mail address" in t for t in titles)
    assert any("above the highest" in t for t in titles) and any("below the lowest" in t for t in titles)
    odd = [i for i in items if "odd values" in i["title"]]
    assert len(odd) == 3 and all(i["variant"] == "edge" for i in items)
    assert [i["form_typing"] for i in odd] == [True, False, True]            # only fields inside a form can save by themselves


PAGE = """<form><label>Work email <input type=email required aria-label="Work email"></label>
<label>Search <input type=text aria-label="Search"></label><label>Seats <input type=number min=1 max=10 aria-label="Seats"></label></form>"""
CRASH = """<form><label>Search <input type=text aria-label="Search" oninput="if(this.value.length>100)document.body.innerHTML='Something went wrong'"></label></form>"""


def _serve(html):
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


def _run(html, items):
    srv = _serve(html)
    base = f"http://127.0.0.1:{srv.server_port}"
    out = {}
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            for it in items:
                st = []
                for x in it["steps"]:
                    st.append(flowrun.do_step(pg, base, x, 3000, {"allow_write": True}))
                    if st[-1][0] == "failed":                               # a scenario stops at its first failed step, as in a real run
                        break
                out[it["title"]] = [r[0] for r in st]
            b.close()
    finally:
        srv.shutdown()
    return out


def test_rules_are_enforced_by_a_real_page_and_a_crash_is_caught():
    items = edgegen.make_items(D)
    res = _run(PAGE, items)
    assert all(s == ["passed"] * len(s) for s in res.values()), res
    crash = edgegen.make_items({"screens": [{"name": "Find", "path": "/", "surfaces": {"boxes": [{"tag": "input", "type": "text", "label": "Search", "inForm": False}]}}]})
    res2 = _run(CRASH, crash)
    assert "failed" in list(res2.values())[0], res2


def test_a_field_the_user_cannot_type_into_gets_no_scenario():
    d = {"screens": [{"name": "Account", "path": "/a", "surfaces": {"boxes": [{"tag": "input", "type": "text", "label": "Email", "readonly": True}, {"tag": "input", "type": "text", "label": "Name"}]}}]}
    assert [i["title"] for i in edgegen.make_items(d)] and all("Email" not in i["title"] for i in edgegen.make_items(d))


def test_a_closed_screen_gets_an_access_scenario_in_its_own_words():
    d = {"screens": [{"name": "FX rates", "path": "/", "via": "FX rates", "denied": True, "shows": ["FX rates", "You do not have access to this page"]},
                     {"name": "Home", "path": "/", "shows": ["Hello"]}]}
    items = edgegen.make_role_items(d)
    assert len(items) == 1 and items[0]["steps"][-1] == {"do": "expect_text", "value": "You do not have access to this page"} and items[0]["variant"] == "negative"


def _form_page(kind):
    """A button that opens a dialog. kind: disabled (button off until typed), message (button works, says what is missing), accepts (saves an empty form)."""
    js = {"disabled": "b2.disabled = true;",
          "message": "b2.onclick = () => { if (!n.value) m.textContent = 'Name is required'; };",
          "accepts": "b2.onclick = () => { document.body.innerHTML = '<p>Saved</p>'; };"}[kind]
    return """<body><button id=o>New tender</button><script>
    o.onclick = () => { const d = document.createElement('div'); d.setAttribute('role', 'dialog');
      d.innerHTML = '<input id=n aria-label=Name><span id=m></span><button>Cancel</button><button id=b2>Create</button>'; document.body.appendChild(d);
      const b2 = d.querySelector('#b2'), n = d.querySelector('#n'), m = d.querySelector('#m'); """ + js + """ };
    </script></body>"""


def test_an_empty_form_is_refused_or_the_scenario_fails():
    items = edgegen.make_negative_items({"screens": [{"name": "Home", "path": "/", "surfaces": {"btns": [{"text": "New tender"}, {"text": "Start a conversation"}]}}]})
    assert len(items) == 1 and items[0]["steps"][-2:] == [{"do": "submit_form"}, {"do": "expect_refused"}] and items[0]["writes"] is True
    out = {}
    for kind in ("disabled", "message", "accepts"):
        srv = _serve(_form_page(kind))
        base = f"http://127.0.0.1:{srv.server_port}"
        hooks = {"allow_write": True, "negative": True}
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            res = []
            for st in items[0]["steps"]:
                res.append(flowrun.do_step(pg, base, st, 3000, hooks)[0])
                if res[-1] == "failed":
                    break
            out[kind] = res
            b.close()
        srv.shutdown()
    assert out["disabled"][-1] == "passed" and out["message"][-1] == "passed" and out["accepts"][-1] == "failed", out
    assert flowrun.do_step(None, "", {"do": "submit_form"}, 1000, {"allow_write": False})[0] == "skipped"
