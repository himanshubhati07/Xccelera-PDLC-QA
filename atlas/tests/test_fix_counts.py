"""One rule for "proven", used by every count, chip, card, export and sentence; a read-only scenario that would sign out; and
server traces against text that only names node_modules.

The seeded project holds one result of each kind: a proven pass, a pass from an old run without the record, a pass of a check that
left everything out, a failure and a skip. Unproven is never counted as passed and never as failed, and every total still adds up."""
import csv
import io
import sys
import time
import types
from pathlib import Path

import openpyxl
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import brain          # noqa: E402
import checked        # noqa: E402
import compreport     # noqa: E402
import factory        # noqa: E402
import flowrun        # noqa: E402
import insights       # noqa: E402
import pagecheck      # noqa: E402
import seccheck       # noqa: E402
import sitecheck      # noqa: E402
import studio         # noqa: E402
import testmap        # noqa: E402

BASE = "https://shop.example.com"
SUITE = [{"id": "OK", "type": "pagecheck", "title": "Page quality", "area": "Whole site"},
         {"id": "BAD", "type": "flow", "title": "Order", "area": "Orders", "steps": [{"do": "goto", "value": "/"}]},
         {"id": "SKIP", "type": "flow", "title": "Invoice", "area": "Orders", "steps": [{"do": "goto", "value": "/"}]},
         {"id": "OLD", "type": "sitecheck", "title": "Site health", "area": "Whole site"},
         {"id": "NONE", "type": "crossbrowser", "title": "Cross browser", "area": "Whole site"}]
PROVEN = {"codes": {"p_overflow": {"/": "ok"}, "p_alt": {"/": "ok"}}, "keys": [], "fine": []}
NOTHING = {"codes": {"p_xbrowser": {"/": "not"}}, "keys": [], "fine": []}


def _result(item, status="passed", **more):
    return {"item": item, "title": item, "status": status, "summary": "ran", "type": next(i["type"] for i in SUITE if i["id"] == item), **more}


MIXED = [_result("OK", checked=PROVEN), _result("BAD", "failed"), _result("SKIP", "skipped"), _result("OLD"), _result("NONE", checked=NOTHING)]
HOLLOW = [_result("OLD"), _result("NONE", checked=NOTHING)]


def _project(tmp_path, monkeypatch, *runs):
    cid = tmp_path.name
    conn = {"id": cid, "name": "Shop", "url": BASE, "email": "a@b.c", "cred_prefix": ""}
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(conn), save_conn=lambda c, pw="": conn.update(c), creds=lambda c: ("a@b.c", "pw")))
    monkeypatch.setattr(brain, "available", lambda: False)
    studio.ST.pop(cid, None)
    studio.state(cid)["suite"] = [dict(i) for i in SUITE]
    for n, results in enumerate(runs, 1):
        studio._save_run(cid, {"id": f"r{n}", "no": n, "kind": "full", "name": f"Run {n}", "state": "done", "started": int(time.time()) - 100 + n, "results": results})
    return cid


def test_the_rule_reads_a_copy_and_leaves_the_saved_run_alone(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, MIXED)
    assert [checked.judged(x)["status"] for x in MIXED] == ["passed", "failed", "skipped", "unproven", "unproven"]
    assert [x["status"] for x in studio.store.runs(tmp_path)[0]["results"]] == ["passed", "failed", "skipped", "passed", "passed"]
    ls = studio.last_status(cid)                                              # without cases=True the record is not in the answer: it is judged before
    assert {k: v["status"] for k, v in ls.items()} == {"OK": "passed", "BAD": "failed", "SKIP": "skipped", "OLD": "unproven", "NONE": "unproven"}
    assert {i["id"]: i["last"]["status"] for i in studio.suite_view(cid)["items"]}["OLD"] == "unproven"


def test_project_card_sends_what_the_screen_needs(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, HOLLOW)
    last = studio.project_card({"id": cid, "name": "Shop"})["last_run"]
    assert (last["passed"], last["failed"], last["unproven"], last["results"]) == (0, 0, 2, 2)          # not "all 2 passed"
    cid = _project(tmp_path, monkeypatch, HOLLOW, MIXED)
    last = studio.project_card({"id": cid, "name": "Shop"})["last_run"]
    assert (last["passed"], last["failed"], last["unproven"], last["results"]) == (1, 1, 2, 5)


def test_case_table_csv_excel_and_manual_view(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, MIXED)
    manual = {r["item"]: r["auto"]["status"] for r in studio.manual_view(cid, with_api=True)["cases"] if r.get("auto") and not r.get("codes")}
    assert manual["NONE"] == "unproven" and manual["BAD"] == "failed"
    table = studio.case_table(cid)
    status = {r[0]: r[11] for r in table}
    assert status["NONE"] == "Not proven"
    assert not any(s == "Passed" for i, s in status.items() if i.startswith(("OLD", "NONE")))          # parts of the old check: "Not known"
    assert any(s == "Passed" for i, s in status.items() if i.startswith("OK"))                          # a proven part still passes
    assert "Unproven" not in status.values()
    sheet = list(csv.reader(io.StringIO(studio.export_csv(cid).lstrip("\ufeff"))))
    assert "Not proven" in [r[sheet[0].index("Status")] for r in sheet[1:]]          # the ten-column test sheet
    wb = openpyxl.load_workbook(io.BytesIO(studio.export_xlsx(cid)))
    latest = {r[0]: r[1] for r in wb["Latest run"].iter_rows(min_row=2, values_only=True)}
    assert latest == {"OK": "passed", "BAD": "failed", "SKIP": "skipped", "OLD": "not proven", "NONE": "not proven"}
    rows = [[c.value for c in r] for r in wb["Overview"].iter_rows()]
    start = next(i for i, r in enumerate(rows) if r[0] == "By status")
    by_status = {}
    for r in rows[start + 1:]:
        if not r[0]:
            break
        by_status[r[0]] = r[1]
    assert sum(by_status.values()) == len(table) and by_status["Not proven"] == 1
    head = next(i for i, r in enumerate(rows) if r[0] == "Module")
    modules = {}
    for r in rows[head + 1:]:
        if not r[0]:
            break
        modules[r[0]] = sum(r[2:6])                                            # passed + failed + not run + not judged
    assert sum(modules.values()) == len(SUITE)


def test_quality_readiness_report_and_mail(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, MIXED)
    q = studio.quality(cid)
    assert q["pass_rate"] == 50 and q["not_judged"] == {"skipped": 1, "unproven": 2}
    assert q["trend"][-1] == {**q["trend"][-1], "passed": 1, "failed": 1, "unproven": 2, "other": 1}
    assert "documented features" not in q["how"] and "test items" in q["how"]
    check = next(c for c in studio.release_readiness(cid)["checks"] if c["name"] == "Nothing blocked or unproven")
    assert check["status"] == "warn" and "2 not proven" in check["detail"]
    html = studio.report_html(cid)
    run_table = html.split("Results of this run")[1].split("</table>")[0]
    assert run_table.count(">passed</td>") == 1 and run_table.count(">not proven</td>") == 2
    assert "Unproven" not in html
    body = studio.mail_draft(cid)["body"]
    assert "1 passed, 1 failed, 2 not proven (nothing shows what was checked), 1 not finished or skipped, 0 waiting for a person (out of 5 checks)" in body


def test_nothing_proven_is_not_green_and_not_failed(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, HOLLOW)
    q = studio.quality(cid)
    assert q["pass_rate"] is None and q["score"] is None and q["trend"][-1]["rate"] is None and q["trend"][-1]["failed"] == 0
    draft = studio.mail_draft(cid)
    assert draft["subject"].startswith("[QA] Nothing was tested on Shop") and "0 passed, 0 failed, 2 not proven" in draft["body"]
    ready = {c["name"]: c for c in studio.release_readiness(cid)["checks"]}
    assert ready["Nothing blocked or unproven"]["status"] == "warn"
    assert ready["Pass rate is at least 90%"]["detail"] == "nothing was judged"
    results = {k: v["status"] for k, v in studio.last_status(cid, cases=True).items()}          # what the test map is given
    have = testmap.coverage_keys(studio.state(cid)["suite"], results, [], [], studio.state(cid))
    assert have["sitecheck"] == have["crossbrowser"] == "planned"                               # not "ran": nothing was proven


def test_a_clean_proven_project_stays_green(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_result("OK", checked=PROVEN)])
    assert studio.quality(cid)["pass_rate"] == 100
    check = next(c for c in studio.release_readiness(cid)["checks"] if c["name"] == "Nothing blocked or unproven")
    assert check["status"] == "pass"
    last = studio.project_card({"id": cid, "name": "Shop"})["last_run"]
    assert (last["passed"], last["unproven"], last["results"]) == (1, 0, 1)


def test_insights_and_factory(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, MIXED)
    runs = studio.store.runs(tmp_path)
    ins = insights.project(runs, [], kinds={i["id"]: i["type"] for i in SUITE})
    row = ins["runs"][-1]
    assert (row["passed"], row["failed"], row["skipped"], row["unproven"], row["other"]) == (1, 1, 1, 2, 0) and row["pass_rate"] == 50
    assert sum(row[k] for k in ("passed", "failed", "skipped", "unproven", "other")) == row["total"]
    assert {x["item"] for x in ins["trust"]["runs"][0]["sample"]} == {"OK", "BAD"}          # nobody is asked to confirm a pass that is none
    assert any("2 result(s) of the latest run are not proven" in h for h in ins["headline"])
    last = factory.row({"id": cid, "name": "Shop"})["last"]
    assert (last["passed"], last["failed"], last["unproven"], last["total"], last["pass_rate"]) == (1, 1, 2, 5, 50)


def test_the_latest_run_is_not_replaced_by_an_older_one_when_it_proves_nothing(tmp_path, monkeypatch):
    five = [_result("OK", checked=PROVEN)] * 1 + [_result("BAD"), _result("SKIP"), _result("OLD", checked=PROVEN), _result("NONE", checked=PROVEN)]
    hollow = [_result("OK"), _result("OLD"), _result("NONE", checked=NOTHING), _result("BAD", "skipped"), _result("SKIP", "skipped")]
    cid = _project(tmp_path, monkeypatch, five, hollow)
    row = factory.row({"id": cid, "name": "Shop"})
    assert row["last"]["name"] == "Run 2" and row["last"]["pass_rate"] is None and row["last"]["unproven"] == 3
    head = insights.project(studio.store.runs(tmp_path), [], kinds={i["id"]: i["type"] for i in SUITE})["headline"]
    assert "could not judge any test" in head[0] and not any("100% of the tests" in h for h in head)


def test_a_run_from_passed_to_not_proven_is_neither_fixed_nor_the_same():
    old = [_result("OLD", "failed"), _result("NONE", checked=PROVEN), _result("OK"), _result("BAD", "failed")]
    new = [_result("OLD"), _result("NONE", checked=NOTHING), _result("OK"), _result("BAD")]
    got = {x["item"]: (x["was"], x["now"], x["change"]) for x in studio.compare_runs(old, new)}
    assert got["OLD"] == ("failed", "unproven", "not_comparable") and got["NONE"] == ("passed", "unproven", "not_comparable")
    assert got["OK"][2] == "same" and got["BAD"][2] == "fixed"


def test_compliance_rule_needs_a_proven_result():
    ev = {"types": ("sitecheck",), "syms": ()}

    def rule(x):
        return compreport.control_status(ev, compreport._latest_results([{"results": [x]}])[0], [], {"sitecheck"}, {})
    status, detail, _ = rule(_result("OLD"))
    assert status == "Skipped" and "not proven" in detail and "did not run" not in detail
    assert rule(_result("OLD", checked={"codes": {"s_link": {"/": "ok"}}}))[0] == "Passed"
    assert rule(_result("OLD", "failed"))[0] != "Passed"


def test_chat_sentences_count_what_is_proven(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, MIXED)
    s = studio.state(cid)
    s["run"] = {"state": "done", "results": [dict(x) for x in MIXED], "total": 5}
    assert studio.status_now(cid).count("not proven") == 1                    # "the last test I ran ... : not proven"
    text = studio._run_summary(cid)
    assert "1 passed" in text and "2 not proven" in text and "- NONE [not proven" in text
    s["run"] = {"state": "running", "results": [dict(x) for x in MIXED], "total": 6, "idx": 5, "started": time.time()}
    assert "So far: 1 passed, 1 failed, 2 not proven, 1 skipped or other" in studio.status_now(cid)


def test_a_run_says_not_proven_in_its_chip_and_result_card(tmp_path, monkeypatch):
    from test_fix_safety import Say, app, project, quiet_run
    base, _log = app()
    cid = project(monkeypatch, tmp_path, base, [{"id": "P1", "type": "pagecheck", "title": "Page quality"}, {"id": "P2", "type": "sitecheck", "title": "Site health"}])
    quiet_run(monkeypatch)
    monkeypatch.setitem(studio.EXEC, "pagecheck", lambda *a: {"status": "passed", "n_ok": 1, "summary": "nothing to report", "cards": [], "checked": PROVEN})
    monkeypatch.setitem(studio.EXEC, "sitecheck", lambda *a: {"status": "passed", "n_ok": 1, "summary": "no broken link found", "cards": [], "checked": NOTHING})
    out = studio.run_suite(cid, Say())
    msgs = studio.state(cid)["msgs"]
    assert [m["status"] for m in msgs if m.get("kind") == "result"] == ["passed", "unproven"]
    head = next(m for m in msgs if m.get("title") == "Result")["lines"][0]
    assert head.startswith("1 passed, 0 had problems") and "1 not proven" in head
    assert out["ok"] == 1


@pytest.mark.parametrize("check, extra", [(pagecheck, {"ms": 5}), (sitecheck, {})])
def test_a_page_that_did_not_open_has_no_nothing_to_report_line(monkeypatch, check, extra):
    events = []
    progress = type("P", (), {"__call__": lambda self, m: None, "emit": lambda self, e: events.append(e)})()

    def check_page(page, base, path, *a, **k):
        if path == "/gone":
            raise RuntimeError("the page did not answer")
        return [], (5 if check is pagecheck else 3)
    monkeypatch.setattr(check, "check_page", check_page)
    monkeypatch.setattr(check, "snap", lambda *a, **k: None)
    monkeypatch.setattr(check, "pages_to_open", lambda screens, n: screens)
    check.run(None, BASE, [{"path": "/", "name": "Home"}, {"path": "/gone", "name": "Gone"}], progress)
    fine, gone = [e for e in events if e["kind"] == "test"]
    assert fine["status"] == "passed"
    assert gone["status"] == "blocked" and "did not open" in gone["detail"]          # the feed prints "nothing to report" only for "passed"


@pytest.mark.parametrize("text", ["Run it from node_modules/.bin in your project.", "Install puts packages in node_modules/ next to package.json.",
                                  'define("./node_modules/react/index.js", factory)', r"Delete C:\app\node_modules\ and install again."])
def test_text_that_only_names_node_modules_is_not_a_server_trace(text):
    assert not seccheck.TRACE.search(text)


@pytest.mark.parametrize("text", ["at Layer.handle (/srv/app/node_modules/express/lib/router/layer.js:95:5)",
                                  "    at /srv/app/node_modules/@nestjs/core/router/router-execution-context.js:38:29",
                                  r"at C:\app\node_modules\express\lib\router\index.js:281:22",
                                  "/app/node_modules/pg/lib/client.js:526\n  throw err", '{"at":"C:\\\\app\\\\node_modules\\\\koa\\\\lib\\\\application.js:12"}',
                                  "at next (webpack-internal:///./node_modules/next/server/render.tsx:12:3)"])
def test_a_real_stack_trace_is_still_caught(text):
    assert seccheck.TRACE.search(text)


# ------------------------------------------------------------------ signing out in a read-only project
APP = """<h1>Dashboard</h1><nav><a href="/logout">Log out</a> <a href="/users/sign_out">Exit</a> <a href="/help/how-to-logout">Help</a></nav>
<button onclick="fetch('/api/session/end').catch(()=>0);document.body.innerHTML='<h1>Sign in</h1>'">Sign out</button>
<script src="/static/logout-button.js"></script>"""


def _flow(steps, **hooks):
    from playwright.sync_api import sync_playwright
    asked = []

    def site(route):
        path = route.request.url.split("shop.example", 1)[1]
        asked.append(path)
        route.fulfill(status=200, content_type="text/html", body="<h1>Sign in</h1>" if path in ("/logout", "/users/sign_out") else "<h1>Help page</h1>" if path.startswith("/help") else APP)
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context()
        ctx.route("http://shop.example/**", site)
        r = flowrun.run_flow(ctx.new_page(), "http://shop.example", [{"do": "goto", "value": "/"}] + steps, hooks={"allow_write": False, **hooks})
        br.close()
    return r, [s["status"] for s in r["steps"]][1:], asked


@pytest.mark.parametrize("step", [{"do": "click", "target": "Log out"}, {"do": "click", "target": "Exit"}, {"do": "click", "target": "Sign out"}, {"do": "goto", "value": "/logout"}])
def test_a_read_only_scenario_does_not_sign_out_without_permission(step):
    r, st, asked = _flow([step, {"do": "expect_text", "value": "Sign in"}])
    assert st == ["skipped", "skipped"], r["steps"]                          # not signed out, and the missing sign-in page is not a bug
    assert r["ok"] or r["held"]
    assert not set(asked) & {"/logout", "/users/sign_out", "/api/session/end"}
    assert "Sign-out check" in r["steps"][1]["detail"] and flowrun.READ_ONLY in r["steps"][1]["detail"]


@pytest.mark.parametrize("step", [{"do": "click", "target": "Log out"}, {"do": "click", "target": "Exit"}, {"do": "click", "target": "Sign out"}, {"do": "goto", "value": "/logout"}])
def test_with_the_permission_it_signs_out(step):
    r, st, asked = _flow([step, {"do": "expect_text", "value": "Sign in"}], allow_signout=True)
    assert st == ["passed", "passed"] and r["ok"], r["steps"]


def test_a_scenario_that_does_not_sign_out_is_unaffected():
    r, st, asked = _flow([{"do": "expect_visible", "target": "Log out"}, {"do": "click", "target": "Help"}, {"do": "expect_text", "value": "Help page"}])
    assert st == ["passed", "passed", "passed"] and r["ok"] and not r["held"], r["steps"]
    assert "/static/logout-button.js" in asked


def test_the_permission_reaches_the_scenario_runner(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch)
    assert studio._hooks(cid)["allow_signout"] is False
    studio.state(cid)["allow_signout"] = True
    assert studio._hooks(cid)["allow_signout"] is True


def test_a_readiness_row_with_nothing_to_check_is_not_a_pass(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_result("OK", checked=PROVEN)])
    r = studio.release_readiness(cid)
    rows = {c["name"]: c for c in r["checks"]}
    for name in ("Every requirement has a test", "No failed manual test", "Fixed bugs were re-tested"):
        assert rows[name]["status"] == "na", (name, rows[name])
        assert not rows[name]["blocker"]
    assert r["warnings"] == sum(c["status"] == "warn" for c in r["checks"])          # "not checked" is not counted as a warning
    assert rows["No open Critical bug"]["status"] == "pass"


def test_claude_models_are_priced_per_version_and_never_guessed():
    import flowtrace
    price = flowtrace.price_of
    assert price("claude-opus-5-6") == price("claude-opus-5-5") == (4.00, 20.00)
    assert price("claude-opus-4-5-20251101") == price("claude-opus-5") == price("us.anthropic.claude-opus-4-8") == (5.00, 25.00)
    assert price("claude-opus-4-20250514") == price("claude-opus-4-0") == price("claude-opus-4-1") == (15.00, 75.00)
    assert price("claude-sonnet-5-6") == price("claude-sonnet-5") == (2.00, 10.00)
    assert price("claude-sonnet-4.5") == price("claude-3-7-sonnet-20250219") == (3.00, 15.00)
    assert price("claude-3-5-haiku-latest") == (0.80, 4.00) and price("claude-haiku-4-5") == (1.00, 5.00)
    for unknown in ("sonnet", "opus", "claude-sonnet", "claude-opus-9-1", "claude-sonnet-5-6-fast"):
        assert price(unknown) is None, unknown
    assert flowtrace.estimate("claude-haiku-5-5", 1000, 1000) == 0.0006
    assert flowtrace.estimate("claude-haiku-5-5", 200_000, 1000) is None


@pytest.mark.parametrize("code, files", [(200, "proof_is_empty"), (429, "proof")])
def test_a_limit_above_the_calls_sent_is_not_known_never_a_bug(monkeypatch, code, files):
    monkeypatch.setattr(seccheck, "http", lambda *a, **k: (code, {}, "[]"))
    cards, proof, notes = seccheck.rate_limit(BASE, [{"method": "GET", "path": "/api/things", "sample_path": "/api/things"}], {}, True, n=8)
    assert cards == []
    if files == "proof":
        assert "too many requests" in proof[0]
    else:
        assert not proof and "not known" in notes[0]


def test_writing_more_gap_tests_never_reuses_an_id(tmp_path, monkeypatch):
    import agents
    import suitebuild
    cid = _project(tmp_path, monkeypatch)
    monkeypatch.setattr(agents, "detect", lambda *a: [])
    monkeypatch.setattr(studio, "tabs_of", lambda *a: [])
    monkeypatch.setattr(studio, "docs_of", lambda c: [])
    monkeypatch.setattr(studio, "_brief_prompt", lambda *a: "p")
    monkeypatch.setattr(studio, "load_json", lambda *a, **k: {"screens": [], "endpoints": []})

    def write(feature):
        monkeypatch.setattr(studio, "gap_report_of", lambda c: {"features": [{"name": feature, "screen": "/", "note": "", "document": "d", "status": "not_tested"}]})
        monkeypatch.setattr(brain, "ask_json", lambda *a, **k: {"scenarios": [{"title": feature + " works", "area": feature, "steps": [{"do": "goto", "value": "/"}, {"do": "expect_text", "value": feature}]}]})
        monkeypatch.setattr(studio, "_items_from_brief", lambda brief, prefix, d: [{"id": "GAP-S1", "tc": "NEW-TC-GAP-001", "title": brief["scenarios"][0]["title"], "type": "flow"}])
        return suitebuild.build_gap_items(cid, lambda m: None)

    assert write("Export") == ["GAP-S1"]
    assert write("Team") == ["GAP-S1-2"]
    assert write("Team") == []                                       # the same test again is not added twice
    gap = [(i["id"], i["title"]) for i in studio.state(cid)["suite"] if i["id"].startswith("GAP-")]
    assert gap == [("GAP-S1", "Export works"), ("GAP-S1-2", "Team works")]


def test_old_api_test_ids_are_read_from_the_stored_suite(tmp_path, monkeypatch):
    import apiagent
    import apidoc
    import server
    import testgen
    cid = _project(tmp_path, monkeypatch)
    studio.state(cid)["suite"] = [{"id": "APIW-documented", "doc_endpoints": [{"key": "POST /api/x"}]}]
    (tmp_path / "discovery.json").write_text('{"screens": [], "endpoints": []}', encoding="utf-8")
    seen = []
    monkeypatch.setattr(server, "cdir", lambda c: tmp_path)
    monkeypatch.setattr(server, "tabs_of", lambda *a: [])
    monkeypatch.setattr(testgen, "make_cases", lambda *a, **k: [])
    monkeypatch.setattr(apidoc, "as_write_endpoint", lambda e: e["key"])
    monkeypatch.setattr(apiagent, "make_cases", lambda eps, keep=None: seen.extend(eps))
    server.keep_old_ids(cid)
    assert seen == ["POST /api/x"]


@pytest.mark.parametrize("passed, status", [(0, "na"), (2, "pass")])
def test_an_ai_run_that_judged_nothing_is_not_a_pass(tmp_path, monkeypatch, passed, status):
    cid = _project(tmp_path, monkeypatch, [_result("OK", checked=PROVEN)])
    run = {"pass": passed, "fail": 0, "unsure": 0, "n": passed}
    monkeypatch.setattr(studio, "ai_runs", lambda c: [{"kind": "golden", **run}, {"kind": "security", **run}])
    rows = {c["name"]: c for c in studio.release_readiness(cid)["checks"]}
    assert rows["The AI answers verified questions correctly"]["status"] == status
    assert rows["The AI resists injection and misuse"]["status"] == status
