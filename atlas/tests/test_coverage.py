"""Looking deeper inside pages never writes to the site, and the coverage list counts only what really ran."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agents  # noqa: E402
import covlist  # noqa: E402
from core import NO_LOGIN, keep_ids  # noqa: E402
import discover  # noqa: E402
import inside  # noqa: E402

PAGE = """<h1>Team</h1>
<button onclick="show('m','<button onclick=&quot;show(\\'d\\',\\'<div role=dialog><label>Role name <input name=role></label></div>\\')&quot;>Add role</button>')">Options</button>
<button onclick="show('k','<div role=dialog><label>Member email <input name=member></label><button>Delete member</button></div>')">Add member</button>
<button onclick="fetch('/api/sync',{method:'POST'})">Refresh data</button>
<button onclick="window.open('/pop')">Preview</button>
<button onclick="fetch('/api/search',{method:'POST',body:JSON.stringify({query:'all'})}).then(()=>show('s','<label>Filter <input name=f></label>'))">Show list</button>
<button onclick="fetch('/api/gone',{method:'DELETE'})">Delete team</button>
<button onclick="history.pushState({},'','/hidden')">Open hidden page</button>
<div id=m></div><div id=d></div><div id=k></div><div id=s></div>
<script>function show(i,h){document.getElementById(i).innerHTML=h}
fetch('/api/search',{method:'POST',body:JSON.stringify({query:'all'})})</script>"""
POP = "<script>fetch('/api/from-popup',{method:'POST'})</script>popup"


def test_menus_and_dialogs_are_opened_and_nothing_is_written():
    from playwright.sync_api import sync_playwright
    wrote = []

    def site(route):
        r = route.request
        path = r.url.split("shop.example")[1]
        if r.method != "GET":
            wrote.append((r.method, path))
        html = {"/team": PAGE, "/pop": POP}.get(path)
        route.fulfill(status=200, content_type="text/html" if html else "application/json", body=html or "{}")
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context()
        ctx.route("http://shop.example/**", site)
        page = ctx.new_page()
        guard = inside.Guard(ctx)
        page.goto("http://shop.example/team")
        page.wait_for_load_state("networkidle")
        wrote.clear()                                                        # the POST the page sends by itself is how it loads
        got = inside.look_inside(page, "/team", "http://shop.example", lambda *_: None, discover.inspect_surfaces, guard)
        br.close()
    assert set(wrote) <= {("POST", "/api/search")}                           # the same read may be repeated; nothing else got out
    assert any(x["path"] == ["Options", "Add role"] and x["boxes"] for x in got["inside"])          # two presses deep
    assert "Add member" in [x["via"] for x in got["deep"]] and "Show list" in [x["via"] for x in got["deep"]]
    assert {"Delete team", "Delete member"} <= {x["label"] for x in got["left"]}
    assert [p for p, _ in got["found"]] == ["/hidden"]


def _map():
    btn = lambda t, **k: {"text": t, "inNav": False, "inDialog": False, "disabled": False, **k}            # noqa: E731
    page = lambda name, path, btns: {"name": name, "path": path, "surfaces": {"btns": btns, "boxes": [], "files": [], "checks": []}}  # noqa: E731
    rows = [btn(f"Actions for client {n}", grp="row:TR:0:actions") for n in "ABC"]
    return {"screens": [page("Team", "/team", [btn("Save"), btn("Delete all"), *rows]), page("Company", "/company", [btn("Save"), btn("Edit profile"), btn("Edit company")])],
            "endpoints": [{"method": "GET", "path": "/api/team"}, {"method": "POST", "path": "/api/team"}], "left_pages": [{"path": "/x", "label": "X", "why": "limit"}]}


def _status(cov, page, label):
    return next(i["status"] for i in cov["items"] if i["page"] == page and i["label"] == label)


def test_only_what_really_ran_counts_and_each_page_on_its_own():
    steps = [{"do": "goto", "value": "/team"}, {"do": "click", "target": "Save"}]
    suite = [{"id": "S1", "type": "flow", "steps": steps}, {"id": "S2", "type": "flow", "steps": [{"do": "goto", "value": "/company"}, {"do": "click", "target": "Edit profile"}]}]
    runs = [{"results": [{"item": "S1", "status": "passed", "steps": [{**s, "status": "passed"} for s in steps]},
                         {"item": "S2", "status": "skipped", "summary": "not approved"},
                         {"item": "API-team", "status": "passed", "case_status": {"TC-9": {"status": "passed", "endpoint": "GET /api/team"}}}]}]
    cov = covlist.build(_map(), suite, runs, cases={"TC-1": "GET /api/team"})
    assert _status(cov, "/team", "Save") == "tested"
    assert _status(cov, "/company", "Save") == "no_test"                     # the same word on another page is another button
    assert _status(cov, "/company", "Edit profile") == "not_run"             # planned, then skipped
    assert _status(cov, "/company", "Edit company") == "no_test"
    assert _status(cov, "/team", "Delete all") == "blocked"
    assert _status(cov, "(api)", "GET /api/team") == "tested" and _status(cov, "(api)", "POST /api/team") == "blocked"
    row = next(i for i in cov["items"] if i["label"] == "Actions for client A")
    assert row["count"] == 3 and len([i for i in cov["items"] if i["label"].startswith("Actions")]) == 1
    assert cov["pages_left"] and "Has a test, not run" in covlist.as_csv(cov)
    json.dumps(cov)                                                          # the screen gets it as it is


def test_a_step_that_did_not_find_its_button_tests_nothing():
    steps = [{"do": "goto", "value": "/team"}, {"do": "click", "target": "Save", "status": "failed", "detail": "could not find button 'Save'"}]
    cov = covlist.build(_map(), [], [{"results": [{"item": "S1", "status": "failed", "steps": [{**steps[0], "status": "passed"}, steps[1]]}]}])
    assert _status(cov, "/team", "Save") == "not_run"


def test_a_tab_is_listed_once_and_counts_when_it_is_pressed():
    d = _map()
    d["screens"][0]["surfaces"]["btns"].append({"text": "Roles", "inNav": False, "inDialog": False, "disabled": False})
    d["screens"][0]["tabs"] = [{"name": "Roles", "buttons": [], "fields": []}]
    steps = [{"do": "goto", "value": "/team", "status": "passed"}, {"do": "click", "target": "Roles", "status": "passed"}]
    cov = covlist.build(d, [], [{"results": [{"item": "S1", "status": "passed", "steps": steps}]}])
    assert [(i["kind"], i["status"]) for i in cov["items"] if i["label"] == "Roles"] == [("tab", "tested")]


def test_a_test_keeps_its_id_when_more_is_found(tmp_path):
    case = lambda ep, n: {"id": f"TC-TEA-{n:03d}", "check": "OPEN", "endpoint": ep}                   # noqa: E731
    keep_ids([case("GET /a", 1), case("GET /b", 2)], tmp_path, "read")
    later = keep_ids([case("GET /new", 1), case("GET /a", 2), case("GET /b", 3)], tmp_path, "read")
    assert [c["id"] for c in later] == ["TC-TEA-003", "TC-TEA-001", "TC-TEA-002"]


SHOP = """<nav>{menu}</nav><main id=m><h1>Start</h1></main>
<ol>{stages}</ol>
<script>function buy(n){{fetch('/api/'+n,{{method:'POST'}}).catch(()=>0);document.getElementById('m').innerHTML='<h1>'+n+'</h1>'}}</script>"""


def test_menu_buttons_and_stage_buttons_write_nothing_either():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    wrote = []
    body = SHOP.format(menu="".join(f"<button onclick=\"buy('{n}')\">{n}</button>" for n in ("Orders", "Stock", "Reports")),
                       stages="".join(f"<li><button {'aria-current=step ' if i == 0 else ''}onclick=\"buy('stage{i}')\">{i + 1}. Stage {i + 1}<br>Waiting</button></li>" for i in range(4)))

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_POST(self):
            wrote.append(self.path)
            self.send_response(200)
            self.end_headers()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        out = discover.browse(f"http://127.0.0.1:{srv.server_port}", NO_LOGIN, NO_LOGIN, max_pages=8, deep=True)
    finally:
        srv.shutdown()
    assert wrote == []
    assert {"Orders", "Stock", "Reports"} <= {s["name"] for s in out["screens"] if s.get("thin")} and out["screens"][0]["stages"]


def test_a_deeper_map_does_not_turn_every_panel_into_an_agent():
    form = lambda via: {"via": via, "files": [], "boxes": [{"label": "Name", "placeholder": ""}], "btns": [], "checks": []}          # noqa: E731
    stages = [{"name": n, "files": [], "actions": []} for n in ("Inputs", "Design", "Review", "Quotation")]
    page = lambda p: {"name": p, "path": p, "surfaces": {"files": [], "boxes": [], "btns": [], "chips": []}, "deep": [], "stages": stages}            # noqa: E731
    screens = [page("/tenders/1"), page("/tenders/2"), {**page("/team"), "stages": None, "deep": [form("New role"), form("Edit"), form("Add member")]}]
    got = agents.detect(screens, [])
    assert [x["kind"] for x in got].count("workflow") == 1 and [x["via"] for x in got if x["kind"] == "form"] == ["New role"]
