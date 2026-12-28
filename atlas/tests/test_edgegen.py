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
    assert len(odd) == 3 and all(i["variant"] == "edge" for i in odd)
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


BOUNDS = {"screens": [{"name": "Order", "path": "/", "surfaces": {"boxes": [
    {"tag": "input", "type": "number", "label": "Seats", "min": "1", "max": "10", "inForm": True},
    {"tag": "input", "type": "text", "label": "Code", "maxlength": 8, "inForm": True},
    {"tag": "input", "type": "email", "label": "Work email", "inForm": True}]}}]}
BOUND_PAGE = """<form><label>Seats <input type=number min=1 max=10 aria-label="Seats"></label>
<label>Code <input type=text maxlength=8 aria-label="Code"></label><label>Work email <input type=email aria-label="Work email"></label></form>"""
WRONG_PAGE = BOUND_PAGE.replace("max=10", "max=5")                           # the page really allows 5, the form advertises 10: the boundary test must notice


def test_boundaries_and_equivalence_groups_are_named_and_checked_on_a_real_page():
    items = edgegen.make_items(BOUNDS)
    tech = {i["title"]: i["technique"] for i in items}
    assert any("exactly the lowest" in t and v == "Boundary value" for t, v in tech.items())
    assert any("exactly the highest" in t and v == "Boundary value" for t, v in tech.items())
    assert any("exactly 8 characters" in t and v == "Boundary value" for t, v in tech.items())
    assert any("in the middle of the range" in t and v == "Equivalence partitioning (valid group)" for t, v in tech.items())
    assert any("normal e-mail address" in t for t in tech) and any(v == "Equivalence partitioning (invalid group)" for v in tech.values())
    assert all(i["technique"] for i in items)
    res = _run(BOUND_PAGE, items)
    assert all(s == ["passed"] * len(s) for s in res.values()), res
    wrong = _run(WRONG_PAGE, [i for i in items if "exactly the highest" in i["title"]])
    assert "failed" in list(wrong.values())[0], wrong


def test_a_field_that_cuts_a_value_at_its_limit_is_caught():
    cut = BOUND_PAGE.replace("maxlength=8", "maxlength=5")
    items = [i for i in edgegen.make_items(BOUNDS) if "exactly 8 characters" in i["title"]]
    assert "failed" in list(_run(cut, items).values())[0]


def test_article_buttons_are_not_form_openers_and_get_no_empty_form_check():
    assert edgegen.is_form_opener("New tender", "/tenders") and edgegen.is_form_opener("+ Create project", "/") and edgegen.is_form_opener("Add user", "/team")
    for text, path in (("Add & Norm", "/x"), ("Add the result to the history", "/x"), ("New vectors", "/blog/transformer"), ("Add them up", "/blog/self-attention"), ("Adds up to 1", "/x")):
        assert not edgegen.is_form_opener(text, path), text
    d = {"screens": [{"name": "Article", "path": "/blog/a", "surfaces": {"btns": [{"text": "New vectors"}, {"text": "Add & Norm"}]}},
                     {"name": "Tenders", "path": "/tenders", "surfaces": {"btns": [{"text": "New tender"}]}}]}
    assert [i["title"] for i in edgegen.make_negative_items(d)] == ["Tenders: “New tender” refuses an empty form"]


def test_a_button_that_opens_no_form_is_skipped_not_failed():
    page = """<body><h1>Article</h1><button id=b onclick="document.getElementById('s').textContent='Step shown'">Add &amp; Norm</button><p id=s></p></body>"""
    item = {"title": "x", "steps": [{"do": "goto", "value": "/"}, {"do": "click", "target": "Add & Norm"}, {"do": "submit_form"}, {"do": "expect_refused"}]}
    srv = _serve(page)
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            r = flowrun.run_flow(b.new_page(), f"http://127.0.0.1:{srv.server_port}", item["steps"], hooks={"allow_write": True})
            b.close()
    finally:
        srv.shutdown()
    assert [x["status"] for x in r["steps"]] == ["passed", "passed", "skipped", "skipped"], r["steps"]
    assert flowrun.NOT_A_FORM_TEXT in r["steps"][2]["detail"] and "no form" in r["steps"][3]["detail"]
