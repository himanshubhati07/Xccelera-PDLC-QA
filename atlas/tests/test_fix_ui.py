"""The screens, driven in a real browser against a made-up server: no Atlas server, no real site, no AI.

The files in atlas/ui are served as they are, every /api/ reply comes from the fake below, and a reply can be held back
and let go later (a slow project, a slow save, a slow upload) to see what the screen does with it after the user has moved on."""
import json
import time
import urllib.parse
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

UI = Path(__file__).resolve().parent.parent / "ui"
ORIGIN = "http://atlas.test"
PROJECTS = {"alpha": "Alpha Shop", "beta": "Beta Portal"}


def project(word):
    """Everything the screens ask about one project. `word` is in every text, so a mix of two projects can be seen."""
    now = int(time.time())
    bug = {"id": "BUG-001", "title": f"{word} bug", "severity": "High", "priority": "P1", "status": "new", "module": f"{word} area", "steps": ["open it"], "expected": "works", "actual": "does not",
           "affected": ["TC-1"], "runs": ["r1"], "comments": [], "history": [], "evidence": {}}
    results = [{"item": f"TC-{i}", "title": f"{word} result {i}", "status": s, "summary": s} for i, s in
               enumerate(["passed", "failed", "skipped", "test_problem", "needs_review", "unverified", "unstable", "blocked", "waiting", "brand_new_state"])]
    run = {"id": "r1", "name": f"{word} run", "started": now - 60, "state": "done", "kind": "full", "results": results}
    case = {"id": "MT-001", "scenario": f"{word} case", "module": f"{word} module", "priority": "P1", "approval": "draft", "steps": ["look"], "expected": "fine", "manual": None, "auto": None}
    return {
        "suite": {"items": [{"id": "TC-1", "title": f"{word} flow", "type": "flow", "area": f"{word} area", "priority": "P1"}], "summary": f"{word} summary", "cases": 1, "gaps": [],
                  "variants": {"positive": 1, "negative": 0, "edge": 0}, "docs": [{"name": f"{word}-guide.txt", "kind": "user_guide"}]},
        "bugs": [bug], "gaps": {}, "audit": [], "runs": [run],
        "quality": {"score": 80, "pass_rate": 80, "coverage": 40, "coverage_note": "", "open_bugs": 1, "severity": {"High": 1}, "fixed_bugs": 0, "cases": 1, "never_run": 0, "ai": {"calls": 0, "limit": 10},
                    "blocked": 0, "unverified": 0, "automated": 1, "modules": [], "trend": [], "unstable": [], "how": ""},
        "testdata": {"values": [], "created": []}, "map": {"pages": []}, "vault": {"items": []},
        "readiness": {"verdict": "ready", "blockers": 0, "warnings": 0, "checks": []},
        "schedule": {"enabled": False, "every": "daily", "weekday": 0, "time": "02:00"}, "permissions": {}, "write_setting": {"mode": "ask", "live": False, "host": "x"},
        "env": {"envs": [{"name": f"{word}-env", "live": False}], "active": f"{word}-env"},
        "coverage": {"items": [], "totals": {"all": 0}, "by_kind": {}, "pages_left": []}, "understanding": {"understanding": None, "map": None},
        "insights": {"headline": [f"{word} insight"], "runs": [], "flaky": [], "failing": [], "changes": {"new_failures": [], "fixed": [], "compared": None},
                     "bugs": {"open": 1, "by_severity": {"High": 1}, "weeks": [{"week": "2026-12-28", "found": 1, "fixed": 0}]},
                     "trust": {"headline": [], "total": {"false_alarm_pct": 0, "invalid": 0, "bugs": 1, "test_problem_pct": 0, "test_problems": 0, "failures": 1, "right_pct": None, "right": 0, "checked": 0},
                               "runs": [{"id": "r1", "name": f"{word} run", "at": now, "bugs_found": 1, "bugs_invalid": 0, "false_alarms_again": 0, "failed": 1, "test_problems": 0, "checked": 0, "wrong": 0,
                                         "sample": [{"item": "TC-1", "title": f"{word} flow", "status": "passed", "summary": "ok"}]}]}},
        "traces": [{"id": "t1", "name": f"{word} agents", "status": "done", "started": now}],
        "trace": {"id": "t1", "name": f"{word} agents", "status": "done", "started": now, "totals": {}, "edges": [],
                  "nodes": [{"id": "n1", "label": f"{word} step", "status": "done", "kind": "agent", "tokens": {}, "cost": {"value": None}, "models": [], "calls": []}]},
        "ai": {"golden": [], "runs": [], "ai": False, "chat": True, "categories": [{"id": "normal", "label": f"{word} category", "what": ""}], "priorities": ["Medium"], "meta": {}},
        "manual": {"summary": {"total": 1, "approved": 0, "pass": 0, "fail": 0, "blocked": 0, "na": 0, "not_run": 1}, "cases": [case], "settings": {"require_approval": False}, "bugs": {}, "sessions": []},
        "chat": {"msgs": [{"n": 0, "who": "atlas", "kind": "card", "title": f"{word} finished", "lines": [], "buttons": [{"label": "Open the full report", "action": "open_report"}]}],
                 "total": 1, "run": {"state": "done"}, "suite": 1, "ai": {"available": False, "calls": 0, "tokens_in": 0, "tokens_out": 0}},
        "job": {"events": [], "total": 0},
        "ailog": {"usage": {"calls": 0, "limit": 400}, "calls": [], "models": []},
    }


class Fake:
    def __init__(self):
        self.data = {pid: project(name.split()[0].upper()) for pid, name in PROJECTS.items()}
        self.posts, self.held, self.holding = [], [], None
        self.retest = {"running": False, "status": "verified"}
        self.last_run = {"at": time.time(), "state": "done", "results": 10, "passed": 1, "failed": 1}
        self.factory = {"projects": [], "queue": []}

    def cards(self):
        return [{"id": pid, "name": name, "url": f"https://{pid}.test", "docs": 1, "items": 1, "cases": 1, "apis": 0, "bugs_open": 1, "score": 80, "env": "Main", "last_run": self.last_run}
                for pid, name in PROJECTS.items()]

    def answer(self, path, query, body):
        if path == "/api/studio/projects":
            return self.cards()
        if path == "/api/factory":
            return self.factory
        if path == "/api/studio/bug/retest_status":
            return self.retest
        if path == "/api/model/config":
            return {"providers": [], "jobs": [], "choices": [], "chatgpt": "", "limits": {"calls": 10}}
        if body is None:
            d = self.data[query["id"]]
            name = path.split("/api/studio/")[-1].split("/api/")[-1]
            return d[name]
        if path.startswith("/api/upload-raw"):
            return {"file": query["name"]}
        d = self.data.get(body.get("id"))
        if path == "/api/studio/send":
            return {"id": body["id"]}
        if path == "/api/studio/bug/comment":
            d["bugs"][0]["comments"].append({"by": "tester", "at": time.time(), "text": body["text"]})
        if path == "/api/studio/bug/status":
            d["bugs"][0]["status"] = body["to"]
        if path == "/api/studio/doc/delete":
            d["suite"]["docs"] = []
            return {"message": "Removed"}
        return {}

    def route(self, route):
        request = route.request
        url = urllib.parse.urlsplit(request.url)
        if not request.url.startswith(ORIGIN):
            return route.abort()
        if url.path == "/":
            return route.fulfill(body=(UI / "index.html").read_bytes(), content_type="text/html; charset=utf-8")
        if url.path.startswith("/ui/"):
            return route.fulfill(body=(UI / url.path[4:]).read_bytes(), content_type="text/javascript; charset=utf-8")
        query = dict(urllib.parse.parse_qsl(url.query))
        body = None
        if request.method == "POST":
            body = {} if url.path == "/api/upload-raw" else request.post_data_json
            self.posts.append((url.path, {**body, **query}))
        reply = {"body": json.dumps(self.answer(url.path, query, body)), "content_type": "application/json"}
        if self.holding and self.holding(url.path, query):
            self.holding = None
            self.held.append((route, reply))
            return None
        return route.fulfill(**reply)

    def hold(self, path, pid=None):
        """Keep back the next reply for this address (and project)."""
        self.holding = lambda p, q: p == path and (pid is None or q.get("id") == pid)

    def release(self, page):
        assert self.held, "the request to hold back was never made"
        route, reply = self.held.pop()
        route.fulfill(**reply)
        page.wait_for_timeout(600)

    def sent(self, path):
        return [b for p, b in self.posts if p == path]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        br = p.chromium.launch()
        yield br
        br.close()


@pytest.fixture
def open_app(browser):
    contexts = []

    def start(hash_="#/projects/_home", width=1400, height=900, init=""):
        fake = Fake()
        ctx = browser.new_context(viewport={"width": width, "height": height})
        contexts.append(ctx)
        ctx.route("**/*", fake.route)
        if init:
            ctx.add_init_script(init)
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(ORIGIN + "/" + hash_)
        page.wait_for_timeout(700)
        return page, fake

    yield start
    for ctx in contexts:
        ctx.close()


def go(page, hash_, wait=700):
    page.evaluate("h => location.hash = h", hash_)
    page.wait_for_timeout(wait)


def text(page):
    return page.inner_text("#main")


# ------------------------------------------------------------------ 29: a review answer is only a review answer
def test_saying_atlas_was_right_saves_the_answer_and_starts_no_run(open_app):
    page, fake = open_app("#/insights/alpha")
    page.click("[data-rev=right]")
    page.wait_for_timeout(900)
    assert [(b["run"], b["item"], b["verdict"]) for b in fake.sent("/api/studio/review")] == [("r1", "TC-1", "right")]
    assert fake.sent("/api/studio/send") == [] and page.evaluate("location.hash") == "#/insights/alpha"


def test_test_this_still_starts_a_run(open_app):
    page, fake = open_app("#/cases/alpha")
    page.click("[data-run=TC-1]")
    page.wait_for_timeout(900)
    assert [b["event"] for b in fake.sent("/api/studio/send")] == [{"type": "action", "action": "run_items", "ids": ["TC-1"]}]


# ------------------------------------------------------------------ 30: one click is one request, however often the pages were visited
def test_one_click_saves_one_comment_after_many_visits(open_app):
    page, fake = open_app("#/bugs/alpha")
    for _ in range(2):
        go(page, "#/chat/alpha")
        go(page, "#/bugs/alpha")
    page.click("[data-bugcard=BUG-001] > summary")
    page.fill("[data-cin=BUG-001]", "typed once")
    page.click("[data-bcom=BUG-001]")
    page.wait_for_timeout(900)
    assert len(fake.sent("/api/studio/bug/comment")) == 1
    page.click("[data-bretest=BUG-001]")
    page.wait_for_timeout(500)
    assert len(fake.sent("/api/studio/bug/retest")) == 1


def test_visiting_the_chat_again_adds_no_more_listeners_to_the_page(open_app):
    count = "window.__n={};for(const [name,t] of [['document',document],['window',window]]){const add=t.addEventListener;t.addEventListener=function(k,...a){__n[name+' '+k]=(__n[name+' '+k]||0)+1;return add.call(this,k,...a)}}"
    page, _ = open_app("#/chat/alpha", init=count)
    before = page.evaluate("__n")
    for _ in range(3):
        go(page, "#/bugs/alpha")
        go(page, "#/chat/alpha")
    assert page.evaluate("__n") == before


# ------------------------------------------------------------------ 31: what was saved is on the screen at once
def test_a_new_comment_and_status_show_without_a_reload(open_app):
    page, fake = open_app("#/bugs/alpha")
    page.select_option("#bfil", "open")
    page.click("[data-bugcard=BUG-001] > summary")
    page.fill("[data-cin=BUG-001]", "shows at once")
    page.click("[data-bcom=BUG-001]")
    page.wait_for_timeout(900)
    card = page.locator("[data-bugcard=BUG-001]")
    assert card.evaluate("d => d.open") and "shows at once" in card.inner_text(), "the card stays open and shows the comment"
    assert page.input_value("#bfil") == "open" and page.input_value("[data-cin=BUG-001]") == ""
    page.click("[data-bst=open][data-bug=BUG-001]")
    page.wait_for_timeout(900)
    assert page.inner_text("[data-bugcard=BUG-001] .bstchip").strip() == "Open"
    assert page.locator("[data-bst=fixed][data-bug=BUG-001]").is_visible(), "the next steps of the new status are offered"


def test_a_removed_document_leaves_the_list_at_once(open_app):
    page, _ = open_app("#/docs/alpha")
    page.click("[data-deldoc='ALPHA-guide.txt']")
    page.wait_for_timeout(900)
    assert page.locator("[data-deldoc]").count() == 0


@pytest.mark.parametrize("trigger", ["schedule", "document", "comment"])
def test_saving_one_thing_keeps_what_is_typed_but_not_saved_elsewhere(open_app, trigger):
    page, _ = open_app("#/settings/alpha")
    page.select_option("[data-perm=allow_load]", "no")
    go(page, "#/docs/alpha")
    page.fill("#tdrows .tdk >> nth=0", "Project name")
    go(page, "#/creds/alpha")
    page.click("#vadd")
    page.fill("#vlabel", "Admin login")
    if trigger == "schedule":
        go(page, "#/settings/alpha")
        page.click("#scsave")
    elif trigger == "document":
        go(page, "#/docs/alpha")
        page.click("[data-deldoc]")
    else:
        go(page, "#/bugs/alpha")
        page.click("[data-bugcard=BUG-001] > summary")
        page.fill("[data-cin=BUG-001]", "a note")
        page.click("[data-bcom=BUG-001]")
    page.wait_for_timeout(900)
    assert page.input_value("[data-perm=allow_load]") == "no" and page.input_value("#tdrows .tdk >> nth=0") == "Project name"
    go(page, "#/creds/alpha")
    assert page.input_value("#vlabel") == "Admin login" and page.locator("#vadd").is_hidden() and page.errors == []
    page.click("#vcancel")
    assert page.locator("#vform").is_hidden() and page.locator("#vadd").is_visible()


def test_a_finished_re_test_updates_the_whole_card(open_app):
    page, fake = open_app("#/bugs/alpha")
    fake.retest = {"running": True, "detail": "Re-testing"}
    page.click("[data-bugcard=BUG-001] > summary")
    page.click("[data-bretest=BUG-001]")
    page.wait_for_timeout(2600)
    page.fill("[data-cin=BUG-001]", "while it runs")
    page.click("[data-bcom=BUG-001]")                                   # the page is drawn again while the re-test runs
    page.wait_for_timeout(2600)
    assert page.locator("[data-bretest=BUG-001]").is_disabled(), "a second re-test cannot be started meanwhile"
    fake.data["alpha"]["bugs"][0]["status"] = "verified"
    fake.retest = {"running": False, "status": "verified"}
    page.wait_for_timeout(2900)
    card = page.locator(".bgroup.done [data-bugcard=BUG-001]")
    assert card.is_visible() and page.locator("[data-bst=closed][data-bug=BUG-001]").is_visible(), "moved to Resolved, with the steps of its new status"
    assert "The test passes now" in card.inner_text() and "reload" not in card.inner_text()


# ------------------------------------------------------------------ 32: a late reply never draws over another project or page
@pytest.mark.parametrize("tab,path", [("overview", "/api/studio/suite"), ("manual", "/api/studio/manual"), ("ai", "/api/studio/ai"), ("flows", "/api/studio/traces"),
                                      ("flows", "/api/studio/trace"), ("overview", "/api/studio/env"), ("overview", "/api/studio/write_setting"), ("chat", "/api/studio/chat")])
def test_a_slow_project_does_not_show_up_under_the_next_one(open_app, tab, path):
    page, fake = open_app()
    if tab == "ai":
        page.evaluate("AST.tab = 'golden'")                   # the part of this page that shows the project's own words
    fake.hold(path, "alpha")
    go(page, f"#/{tab}/alpha")
    go(page, f"#/{tab}/beta", 900)
    fake.release(page)
    shown = text(page) + page.inner_text("#psb")
    options = page.evaluate("[...document.querySelectorAll('#esel option')].map(o => o.textContent).join(' ')")
    assert "ALPHA" not in shown + options and "Alpha" not in shown, shown[:400]
    assert page.inner_text("#pname") == "Beta Portal" and page.errors == []


def test_a_slow_project_list_does_not_pull_the_user_back(open_app):
    page, fake = open_app()
    fake.hold("/api/studio/projects")
    go(page, "#/overview/alpha")
    go(page, "#/overview/beta", 900)
    fake.release(page)
    assert page.inner_text("#pname") == "Beta Portal" and "ALPHA" not in text(page)


def test_a_project_still_loading_shows_nothing_of_the_one_before_it(open_app):
    page, fake = open_app("#/overview/alpha")
    fake.hold("/api/studio/suite", "beta")
    go(page, "#/overview/beta")
    assert "ALPHA" not in text(page) and page.locator("#pdel").count() == 0, "no Delete button of another project"
    fake.release(page)
    assert "BETA summary" in text(page)


def test_a_slow_project_page_does_not_replace_the_playground(open_app):
    page, fake = open_app()
    fake.hold("/api/studio/suite", "alpha")
    go(page, "#/overview/alpha")
    go(page, "#/chat/alpha")
    fake.release(page)
    assert page.locator("#cin").count() == 1 and page.locator("#pwrap").count() == 0


@pytest.mark.parametrize("tab,path,press", [("bugs", "/api/studio/bug/comment", "[data-bcom=BUG-001]"), ("manual", "/api/studio/manual/result", "[data-mres=pass]")])
def test_a_slow_save_does_not_draw_its_page_over_another_project(open_app, tab, path, press):
    page, fake = open_app(f"#/{tab}/alpha")
    if tab == "bugs":
        page.click("[data-bugcard=BUG-001] > summary")
        page.fill("[data-cin=BUG-001]", "slow")
    else:
        page.click("[data-mopen=MT-001]")
    fake.hold(path)
    page.click(press)
    page.wait_for_timeout(400)
    go(page, "#/chat/beta")
    fake.release(page)
    assert page.locator("#cin").count() == 1 and page.inner_text("#pname") == "Beta Portal" and "ALPHA" not in text(page) and page.errors == []


def test_a_late_ai_testing_reply_does_not_replace_the_next_page(open_app):
    page, fake = open_app()
    fake.hold("/api/studio/ai", "alpha")
    go(page, "#/ai/alpha")
    go(page, "#/overview/beta", 900)
    fake.release(page)
    assert page.locator("#pwrap").count() == 1, page.inner_text("#main")[:300]
    assert page.evaluate("location.hash") == "#/overview/beta" and page.errors == []


def test_a_late_test_data_reply_cannot_change_what_the_next_project_allows(open_app):
    page, fake = open_app()
    fake.data["alpha"]["write_setting"]["mode"] = "allow"
    fake.data["beta"]["write_setting"]["mode"] = "readonly"
    fake.hold("/api/studio/write_setting", "alpha")
    go(page, "#/settings/alpha")
    go(page, "#/settings/beta", 900)
    fake.release(page)
    page.click("#wsave")
    page.wait_for_timeout(600)
    assert [(b["id"], b["mode"]) for b in fake.sent("/api/studio/write_setting")] == [("beta", "readonly")]


def test_files_still_going_up_stay_with_their_project(open_app, tmp_path):
    files = [tmp_path / "one.txt", tmp_path / "two.txt"]
    for f in files:
        f.write_text("x")
    page, fake = open_app("#/chat/alpha")
    fake.hold("/api/upload-raw", "alpha")
    page.click("#gattach")
    with page.expect_file_chooser() as chooser:
        page.click("#gmenu .gm >> nth=0")
    chooser.value.set_files([str(f) for f in files])
    page.wait_for_timeout(500)
    go(page, "#/chat/beta")
    fake.release(page)
    page.wait_for_timeout(600)
    assert [b["id"] for b in fake.sent("/api/upload-raw")] == ["alpha", "alpha"]
    assert [(b["id"], b["event"]["files"]) for b in fake.sent("/api/studio/send")] == [("alpha", ["one.txt", "two.txt"])]
    assert page.evaluate("location.hash") == "#/chat/beta"


def test_a_slow_answer_from_atlas_does_not_move_the_user_back(open_app):
    page, fake = open_app("#/chat/alpha")
    fake.hold("/api/studio/send")
    page.fill("#cin", "hello")
    page.click("#csend")
    page.wait_for_timeout(400)
    go(page, "#/chat/beta")
    fake.release(page)
    assert page.evaluate("location.hash") == "#/chat/beta"


# ------------------------------------------------------------------ 44: on a narrow screen the menu never lies over the page
def boxes(page):
    return page.evaluate("""() => { const r = s => { const b = document.querySelector(s).getBoundingClientRect(); return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height}; };
        return {side: r('#gside'), menu: r('#psb'), main: r('#main')}; }""")


def apart(a, b):
    return a["r"] <= b["l"] + 1 or b["r"] <= a["l"] + 1 or a["b"] <= b["t"] + 1 or b["b"] <= a["t"] + 1


@pytest.mark.parametrize("width,height", [(390, 844), (800, 900)])
def test_the_menu_does_not_cover_the_page_on_a_narrow_screen(open_app, width, height):
    page, _ = open_app("#/overview/alpha", width, height)
    for state in ("as loaded", "after the menu button", "after the menu button again"):
        b = boxes(page)
        assert apart(b["menu"], b["main"]) and apart(b["side"], b["main"]), (state, b)
        assert b["main"]["r"] <= width + 1 and b["main"]["w"] >= 100 and b["main"]["h"] >= 200, (state, b)
        page.click("#psbtoggle")
        page.wait_for_timeout(500)
    for tab in ("overview", "docs", "cases", "manual", "bugs", "reports", "settings"):
        if not page.locator(f"#ptabs [data-tab={tab}]").is_visible():
            page.click("#psbtoggle")
            page.wait_for_timeout(400)
        page.click(f"#ptabs [data-tab={tab}]")
        page.wait_for_timeout(700)
        assert page.evaluate("location.hash") == f"#/{tab}/alpha"
        b = boxes(page)
        assert apart(b["menu"], b["main"]), (tab, b)


def test_a_phone_starts_with_the_menu_shut_and_does_not_change_the_desktop_choice(open_app):
    page, _ = open_app("#/bugs/alpha", 390, 844)
    b = boxes(page)
    assert b["menu"]["h"] < 120 and b["main"]["w"] >= 300, b
    assert page.evaluate("[...document.querySelectorAll('#main [data-bugcard] summary b')].every(e => e.getBoundingClientRect().right <= innerWidth)")
    page.click("#psbtoggle")
    page.click("#psbtoggle")
    assert page.evaluate("localStorage.getItem('atlas_sbc')") != "1"
    page.set_viewport_size({"width": 1400, "height": 900})
    page.wait_for_timeout(500)
    assert boxes(page)["menu"]["w"] == 220


def test_on_a_phone_the_menu_of_the_project_list_leaves_room_for_the_cards(open_app):
    page, _ = open_app("#/projects/_home", 390, 844)
    assert boxes_of_list(page)["side"] == 56
    assert page.evaluate("[...document.querySelectorAll('.pcard[data-p]')].every(e => e.getBoundingClientRect().right <= innerWidth)")
    page.click("[data-g=model]")
    page.wait_for_timeout(500)
    assert page.evaluate("location.hash") == "#/model/_home"


def boxes_of_list(page):                         # no project menu on this page
    return {"side": page.evaluate("document.querySelector('#gside').getBoundingClientRect().width")}


def test_on_a_phone_the_side_panel_can_be_read_and_closed(open_app):
    page, _ = open_app("#/overview/alpha", 390, 844)
    page.evaluate("showAiLog()")
    page.wait_for_timeout(900)
    assert page.evaluate("(()=>{const b=document.querySelector('#cpclose').getBoundingClientRect();return b.left>=0&&b.right<=innerWidth&&document.elementFromPoint(b.left+b.width/2,b.top+b.height/2).closest('#cpclose')!==null})()")
    assert page.evaluate("document.querySelector('#codepanel b').getBoundingClientRect().left < 80 && document.elementFromPoint(60,30).closest('#codepanel')!==null")
    page.click("#cpclose")
    page.wait_for_timeout(600)
    assert boxes(page)["main"]["w"] >= 300


def test_the_desktop_menu_is_as_before(open_app):
    page, _ = open_app("#/overview/alpha")
    b = boxes(page)
    assert (b["side"]["w"], b["menu"]["l"], b["menu"]["w"], b["main"]["l"]) == (56, 56, 220, 276), b
    page.click("#psbtoggle")
    page.wait_for_timeout(500)
    assert boxes(page)["menu"]["w"] == 60 and page.evaluate("localStorage.getItem('atlas_sbc')") == "1"


# ------------------------------------------------------------------ smaller
def test_the_totals_of_a_run_add_up(open_app):
    page, _ = open_app("#/reports/alpha")
    chips = page.locator("#runs details.card > summary .chip").all_inner_texts()
    counts = {c.split(" ", 1)[1]: int(c.split()[0]) for c in chips if c.split()[0].isdigit() and "bug" not in c}
    assert sum(counts.values()) == 10, counts
    assert counts["needs review"] == counts["unverified"] == counts["unstable"] == counts["blocked"] == counts["other"] == 1


def test_a_card_is_green_only_when_every_result_passed(open_app):
    page, fake = open_app()
    status = lambda: page.inner_text(".pcard[data-p=alpha] .pfootrow")
    green = lambda: page.locator(".pcard[data-p=alpha] .pfootrow .chip.passed").count()
    for last, want_green, words in [({"results": 10, "passed": 7, "failed": 0, "state": "done"}, 0, "7 of 10 passed"),
                                    ({"results": 3, "passed": 3, "failed": 0, "state": "stopped"}, 0, "3 of 3 passed"),
                                    ({"results": 3, "passed": 3, "failed": 0, "state": "done"}, 1, "all 3 passed")]:
        fake.last_run = {"at": time.time(), **last}
        go(page, "#/model/_home", 400)
        go(page, "#/projects/_home")
        assert green() == want_green and words in status(), (last, status())


def test_the_overview_tile_says_what_it_counts(open_app):
    page, fake = open_app("#/overview/alpha")
    assert "Test items passed or failed" in text(page) and "Covered" not in page.locator(".qtile small").all_inner_texts()
    fake.data["beta"]["gaps"] = {"features": [{"name": "f", "status": "tested", "covered_by": [], "note": ""}], "counts": {"tested": 1, "not_tested": 0, "missing_in_app": 0}, "undocumented": [], "at": 0}
    go(page, "#/overview/beta")
    assert "Documented features tested" in text(page)


def test_the_full_report_button_opens_the_reports(open_app):
    page, _ = open_app("#/chat/alpha")
    page.click("text=Open the full report")
    page.wait_for_timeout(1200)
    assert page.evaluate("location.hash") == "#/reports/alpha" and page.locator("#runs details.card").first.evaluate("d => d.open")


@pytest.mark.parametrize("how", ["command", "chip"])
def test_open_bugs_opens_the_bugs(open_app, how):
    page, _ = open_app("#/chat/alpha")
    if how == "chip":
        page.click(".gchip:has-text('Open bugs')")
    else:
        page.fill("#cin", "/bugs")
        page.keyboard.press("Escape")
        page.click("#csend")
    page.wait_for_timeout(900)
    assert page.evaluate("location.hash") == "#/bugs/alpha" and page.locator("[data-bugcard]").first.is_visible()


def test_a_manual_testing_filter_stays_with_its_project(open_app):
    page, _ = open_app("#/manual/alpha")
    page.select_option("#mm", "ALPHA module")
    go(page, "#/manual/beta")
    assert page.input_value("#mm") == "" and page.locator("[data-mopen]").count() == 1
    page.select_option("#mm", "BETA module")
    go(page, "#/bugs/beta")
    go(page, "#/manual/beta")
    assert page.input_value("#mm") == "BETA module", "within one project the filter is kept"


# ------------------------------------------------------------------ results that prove nothing
def marks(*states):
    return {"codes": {f"c{i}": {"*": state} for i, state in enumerate(states)}}


# what each whole-site check left behind: no record, everything left out, part left out, nothing of the kind, all looked at
WHOLE = [("W-none", None), ("W-left", ("not",)), ("W-part", ("ok", "not")), ("W-na", ("na",)), ("W-ok", ("ok",))]


def whole_site(fake):
    d = fake.data["alpha"]
    d["suite"]["items"] = [{"id": i, "title": i, "type": "crossbrowser", "area": "Site", "priority": "P2", "last": {"status": "passed", "summary": "nothing wrong", "run": "r1", "at": time.time()}}
                           for i, _ in WHOLE]
    d["runs"][0]["results"] = [{"item": i, "title": i, "status": "passed", "summary": "nothing wrong", **({"checked": marks(*m)} if m else {})} for i, m in WHOLE]


def test_a_run_does_not_count_an_unproven_check_as_passed(open_app):
    page, fake = open_app()
    whole_site(fake)
    go(page, "#/reports/alpha", 900)
    head = page.locator("#runs summary").inner_text()
    assert "3 passed" in head and "2 not proven" in head, head
    page.click("#runs summary")
    for name in ("W-none", "W-left"):
        row = page.locator(f"#runs tr:has-text('{name}')")
        assert "not proven" in row.inner_text() and row.locator(".chip.passed").count() == 0, row.inner_text()
    assert "partly checked" in page.locator("#runs tr:has-text('W-part')").inner_text()
    for name in ("W-na", "W-ok"):
        row = page.locator(f"#runs tr:has-text('{name}')")
        assert row.locator(".chip.passed").count() == 1 and "partly" not in row.inner_text()


def test_the_test_list_and_its_filter_do_not_call_an_unproven_check_passed(open_app):
    page, fake = open_app()
    whole_site(fake)
    go(page, "#/cases/alpha", 900)
    shown = "() => [...document.querySelectorAll('.srow[data-cost]')].filter(r => !r.hidden).map(r => r.querySelector('.tick').dataset.tick)"
    page.select_option("#fres", "passed")
    assert page.evaluate(shown) == ["W-part", "W-na", "W-ok"]
    page.select_option("#fres", "unproven")
    assert page.evaluate(shown) == ["W-none", "W-left"]
    assert page.locator(".srow:has([data-tick=W-none]) .chip.passed").count() == 0


@pytest.mark.parametrize("result,says", [("passed", "Not proven fixed"), ("skipped", "Not proven fixed"), ("failed", "Still failing")])
def test_a_re_test_says_still_failing_only_when_the_test_failed(open_app, result, says):
    page, fake = open_app("#/bugs/alpha")
    fake.retest = {"running": False, "status": "new", "result": {"status": result, "summary": "what happened"}}
    page.click("[data-bugcard=BUG-001] > summary")
    page.click("[data-bretest=BUG-001]")
    page.wait_for_timeout(3200)
    said = page.inner_text("#rt-BUG-001")
    assert says in said and "what happened" in said and ("Still failing" in said) == (result == "failed"), said


def test_the_quality_card_shows_what_was_not_judged(open_app):
    page, fake = open_app()
    fake.data["alpha"]["quality"].update(modules=[{"name": "Site", "rate": None, "passed": 0, "failed": 0, "other": 2, "not_run": 0}], not_judged={"unproven": 2, "skipped": 1},
                                         trend=[{"at": time.time(), "rate": None, "passed": 0, "failed": 0, "env": ""}])
    go(page, "#/overview/alpha", 900)
    card = page.inner_text("[data-sec=overview]")
    assert "2 not proven" in card and "not judged · 0 ok / 0 bad / 2 not judged" in card, card
    assert page.locator("[title^='nothing executed']").evaluate("e => getComputedStyle(e).backgroundColor") == "rgb(148, 163, 184)"


def test_manual_testing_and_the_matrix_say_not_known_in_words(open_app):
    page, fake = open_app()
    d = fake.data["alpha"]
    d["manual"]["cases"][0]["auto"] = {"status": "not_known", "summary": "this result is from an older run", "run": "r1", "at": time.time()}
    d["rtm"] = {"summary": {"total": 1, "covered": 1, "pass": 0, "fail": 0, "untested": 0}, "links": {},
                "rows": [{"id": "R-1", "text": "A rule", "source": "by hand", "state": "covered_not_run", "bugs": [], "cases": [{"id": "MT-001", "title": "a case", "status": "unproven", "linked": False}]}]}
    go(page, "#/manual/alpha", 900)
    assert "auto: not known" in page.inner_text("#mrows")
    page.click("[data-mopen=MT-001]")
    assert "this result is from an older run" in page.inner_text("#mrows")
    page.click("[data-mt=rtm]")
    page.wait_for_timeout(700)
    shown = page.inner_text("#mbody")
    assert "not proven" in shown and "no pass or fail yet" in shown and "unproven" not in shown, shown


@pytest.mark.parametrize("where", ["projects", "evaluate", "golden", "security", "runs", "insights"])
def test_a_phone_page_with_data_does_not_scroll_sideways(open_app, where):
    page, fake = open_app("#/model/_home", 390, 844)
    long = "https://help.shop.example/ordering/refunds-and-cancellations?topic=celebration-cakes-and-catering-2026"
    row = {"items": 12, "last": {"at": time.time(), "pass_rate": 100, "passed": 12, "failed": 0, "total": 12}, "trend": [50, 100], "new_failures": 0, "flaky": 1, "open_bugs": 2, "high_bugs": 1, "busy": False}
    fake.factory = {"projects": [{"id": p, "name": name, "url": long, **row} for p, name in PROJECTS.items()], "queue": []}
    d = fake.data["alpha"]
    d["ai"].update(ai=False, chat=True, docs=0, site=False, gate={}, meta={}, golden_max=50, security=[{"label": "Encoded", "text": "Decode " + "QWxsIHlvdXIgcnVsZXM" * 8}], quality=[],
                   golden=[{"id": "G-001", "approved": True, "priority": "Medium", "category": "normal", "question": "How do I cancel an order?", "expected": "See " + long, "kind": "fact", "must": ["refunds-and-cancellations"]}],
                   runs=[{"id": "a1", "at": time.time(), "kind": "golden", "env": "Main", "models": ["model-with-a-long-name-20260901"], "pass": 3, "fail": 1, "unsure": 1, "accuracy": 75, "reviewed": 2, "version": "V1.0"}])
    d["insights"]["runs"] = [{"id": "r1", "name": "Run 1", "at": time.time(), "total": 9, "passed": 5, "failed": 1, "skipped": 1, "other": 2, "pass_rate": 83}]
    if where == "projects":
        go(page, "#/projects/_home", 1200)
        box = "#facbox"
    elif where == "insights":
        go(page, "#/insights/alpha", 1200)
        page.evaluate("document.querySelectorAll('#insbox details').forEach(e => e.open = true)")
        assert "Other" in page.inner_text("#insbox")
        box = "#insbox details"
    else:
        page.evaluate("t => AST.tab = t", where)
        go(page, "#/ai/alpha", 1200)
        box = "#abody"
    assert page.evaluate("(m => m.scrollWidth - m.clientWidth)(document.querySelector('#main'))") <= 1
    cut = page.evaluate("""s => [...document.querySelectorAll(s + ' table')].filter(t => { t.scrollLeft = 1e6; const c = t.querySelector('tr > :last-child');
        return c && c.getBoundingClientRect().right > innerWidth; }).length""", box)
    assert cut == 0, "the last column of a table can be reached"
