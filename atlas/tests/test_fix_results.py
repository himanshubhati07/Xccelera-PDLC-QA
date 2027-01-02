"""Results that look green but are not: a whole-site check that left something out, a CI run that judged nothing, a release with
an open failure, lost new pages, bugs verified or merged wrongly, wrong words in bug text, and formulas in exported sheets.
Each false-result fix is tested from both sides: the green answer is gone, and the honest green one still comes."""
import csv
import io
import json
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import aieval        # noqa: E402
import aiextra       # noqa: E402
import brain         # noqa: E402
import caseinfo      # noqa: E402
import checked       # noqa: E402
import compreport    # noqa: E402
import flowtrace     # noqa: E402
import insights      # noqa: E402
import pagecheck     # noqa: E402
import plainbug      # noqa: E402
import seccheck      # noqa: E402
import sitecheck     # noqa: E402
import studio        # noqa: E402
import testmap       # noqa: E402
import testdatagen   # noqa: E402
import xlsxkit       # noqa: E402

BASE = "https://shop.example.com"


def _project(tmp_path, monkeypatch, suite=None):
    cid = tmp_path.name
    saved = {"id": cid, "name": "Shop", "url": BASE, "email": "a@b.c", "cred_prefix": ""}
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(saved), save_conn=lambda c, pw="": saved.update(c), creds=lambda c: ("a@b.c", "pw")))
    monkeypatch.setattr(brain, "available", lambda: False)
    studio.ST.pop(cid, None)
    studio.state(cid)["suite"] = suite if suite is not None else []
    return cid


def _run(cid, rid, results, at=None, env="", no=1):
    run = {"id": rid, "no": no, "kind": "full", "name": rid, "state": "done", "started": at or int(time.time()), "results": results, "env": env}
    studio._save_run(cid, run)
    return run


PAGE = {"id": "PAGE-quality", "type": "pagecheck", "title": "Page quality", "area": "Whole site"}


def _result(item="PAGE-quality", status="passed", **more):
    return {"item": item, "title": item, "status": status, **more}


def _record(codes, keys=(), fine=()):
    return {"codes": codes, "keys": list(keys), "fine": list(fine)}


def _serve(routes):
    """routes: {path: html}. Anything else answers 404."""
    class H(BaseHTTPRequestHandler):
        def do_GET(self):                                             # noqa: N802
            body = routes.get(self.path.split("?")[0])
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((body or "nope").encode())

        def log_message(self, *a):                                    # noqa: D102
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def _html(body):
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Shop</title><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="description" content="A small shop with fresh goods delivered every day."></head><body>' + body + "</body></html>")


# ------------------------------------------------------------------ what a whole-site check says it did (items 1, 4, 6)
def test_the_record_tells_a_looked_at_page_from_one_left_out():
    with checked.recording() as rec:
        checked.ok("p_alt", "/")
        checked.ok("p_alt", "/about")
        checked.skip("p_alt", "/about")                 # a part of /about was left out
        checked.ok("p_alt", "/about")                   # and a later ok does not prove it
    got = rec.result([])
    assert checked.proven(got, "p_alt", "/") and not checked.proven(got, "p_alt", "/about") and not checked.proven(got, "p_alt", "/never")
    assert checked.state([got], "p_alt") == "not" and checked.state([None, {}], "p_alt") is None


def test_a_page_that_did_not_open_is_not_proof_and_one_that_did_is():
    from playwright.sync_api import sync_playwright
    srv, base = _serve({"/": _html("<main><h1>Shop</h1><p>Welcome to the shop.</p></main>")})
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        with checked.recording() as rec:
            pagecheck.run(page, base, [{"name": "Home", "path": "/"}])
        good = rec.result([])
        srv.shutdown()
        srv.server_close()
        with checked.recording() as rec:
            pagecheck.run(page, base, [{"name": "Home", "path": "/"}])
        down = rec.result([])
        browser.close()
    assert checked.proven(good, "p_alt", "/") and not checked.proven(down, "p_alt", "/")


def test_the_run_that_saw_a_bug_never_verifies_it_and_a_later_one_only_with_proof(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [PAGE])
    studio.record_api_bugs(cid, PAGE, [pagecheck._card("p_alt", "/about", "1 image(s) without alt")], "r1", BASE)
    clean = _record({"p_alt": {"/about": "ok"}})
    assert studio._mark_fixed(cid, _run(cid, "r1", [_result(checked=clean)])) == []                                   # it saw the bug itself
    assert studio._mark_fixed(cid, _run(cid, "r2", [_result()])) == []                                                # an old result: nothing recorded
    assert studio._mark_fixed(cid, _run(cid, "r3", [_result(checked=_record({"p_alt": {"/": "ok"}}))])) == []          # another page only
    assert studio._mark_fixed(cid, _run(cid, "r4", [_result(checked=_record({"p_alt": {"/about": "not"}}))])) == []    # the page did not open
    assert studio._mark_fixed(cid, _run(cid, "r5", [_result(checked=clean)])) == ["BUG-001"]


def test_a_data_bug_is_verified_only_when_the_case_that_found_it_ran_and_passed(tmp_path, monkeypatch):
    item = {"id": "API-1", "type": "api", "title": "API checks", "cases": ["c1", "c2"]}
    cid = _project(tmp_path, monkeypatch, [item])
    card = {"key": "w_500", "tester": "The call crashes", "where": {"tab": "Notes", "feature": "notes", "endpoint": "GET /api/notes"}, "class": "bug", "owner": "Backend", "causes": ["x"], "check": "OK",
            "developer": {"path": "/api/notes", "method": "GET", "http": 500, "ms": 1, "detail": "boom", "response": ""}}
    studio.record_api_bugs(cid, item, [card], "r1", BASE)
    case = lambda status: {"c1": {"status": status, "endpoint": "GET /api/notes", "check": "OK"}}                     # noqa: E731
    assert studio._mark_fixed(cid, _run(cid, "r2", [_result("API-1", type="api", case_status=case("skipped"))])) == []
    assert studio._mark_fixed(cid, _run(cid, "r3", [_result("API-1", type="api")])) == []
    assert studio._mark_fixed(cid, _run(cid, "r4", [_result("API-1", type="api", case_status=case("passed"))])) == ["BUG-001"]


def test_a_part_of_a_whole_site_check_passes_only_with_its_own_record(tmp_path, monkeypatch):
    row = {"item": "SITE", "codes": ["s_meta"]}
    state = lambda record: caseinfo.sub_status(row, {"status": "passed", "run": "r1", "checked": record}, [])[0]        # noqa: E731
    assert caseinfo.sub_status(row, {"status": "passed", "run": "r1"}, [])[0] == "Not known"
    assert state(_record({})) == "Skipped" and state(_record({"s_meta": {"/": "not"}})) == "Skipped"
    assert state(_record({"s_meta": {"*": "na"}})) == "Skipped" and state(_record({"s_meta": {"/": "found"}})) == "Failed"
    assert state(_record({"s_meta": {"/": "ok"}})) == "Passed"


def test_the_test_map_counts_a_whole_site_topic_only_for_what_was_looked_at():
    status = lambda record: {r["id"]: r for r in testmap.build({}, testmap.coverage_keys(                                  # noqa: E731
        [{"id": "SEC-extra", "type": "seccheck"}], {"SEC-extra": "passed"}, [], [], {}, {"checked": {"SEC-extra": record}}), {})["rows"]}["W.38"]["status"]
    assert status(_record({"x_secret": {"/": "ok"}})) == "tested"
    assert status(_record({"x_secret": {"/": "not"}})) == "planned" and status(_record({})) == "planned"


def _rule(ref, results, ai=None, bugs=()):
    ev = {c[1]: c[4] for c in compreport.CONTROLS}[ref]
    return compreport.control_status(ev, results, list(bugs), set(results), ai or {})[0]


def test_a_compliance_rule_passes_only_when_its_checks_really_looked():
    codes = next(c[4] for c in compreport.CONTROLS if c[1] == "A07")["syms"]
    skipped = {"seccheck": [{"item": "SEC-extra", "type": "seccheck", "status": "passed", "summary": "Not checked"}]}
    assert _rule("A07", skipped) != "Passed"
    looked = {"seccheck": [{**skipped["seccheck"][0], "checked": _record({c: {"*": "ok"} for c in codes if c in compreport.WHAT})}],
              **{t: [{"item": t, "type": t, "status": "passed", "checked": _record({c: {"*": "ok"} for c in codes if c in compreport.WHAT})}]
                 for t in next(c[4] for c in compreport.CONTROLS if c[1] == "A07").get("types", ()) if t != "seccheck"}}
    assert _rule("A07", looked) == "Passed"
    unsure = {"golden": {"id": "g1", "rows": [{"gid": "G1", "verdict": "unsure"}]}}
    assert _rule("LLM09", {}, unsure) == "A person checks"
    assert _rule("A03", {"flow": [{"item": "S7", "type": "flow", "status": "failed", "summary": "no Dashboard"}]}) != "Passed"
    assert _rule("A03", {"flow": [{"item": "S1", "type": "flow", "status": "passed"}]}) != "Passed"                   # an ordinary scenario types no markup


def test_nothing_answering_is_not_proof_of_safety():
    srv, base = _serve({})
    with checked.recording() as rec:
        assert seccheck.error_pages(base, [])[1]                        # wrong addresses answered cleanly
    assert checked.proven(rec.result([]), "x_trace", "*")
    srv.shutdown()
    srv.server_close()
    with checked.recording() as rec:
        assert seccheck.error_pages(base, []) == ([], [])
        cards, proof, notes = seccheck.cors(base, [{"method": "GET", "path": "/api/me"}])
    got = rec.result([])
    assert not cards and not proof and notes and not checked.proven(got, "x_trace", "*") and not checked.proven(got, "x_cors", "/api/me")


# ------------------------------------------------------------------ item 2: CI
def test_ci_is_green_only_when_this_run_judged_something(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [PAGE])
    looked = _record({"p_alt": {"/": "ok"}})
    assert studio.ci_status(cid)["exit"] == 1                                                   # never run
    _run(cid, "r0", [_result()], at=500)                                                        # "passed", with nothing to show for it
    got = studio.ci_status(cid)
    assert got["exit"] == 1 and got["passed"] == 0 and got["unproven"] == 1
    _run(cid, "r0b", [_result(checked=_record({"p_alt": {"/": "not"}}))], at=600)               # every part was left out
    assert studio.ci_status(cid)["exit"] == 1
    _run(cid, "r1", [_result(checked=looked)], at=1000)
    assert studio.ci_status(cid)["exit"] == 0
    studio.state(cid)["ci_after"] = "r1"                                                        # CI asked for a run; it died before it made a record
    got = studio.ci_status(cid)
    assert got["exit"] == 1 and got["state"] == "did not run" and got["passed"] == 0
    _run(cid, "r2", [_result(status="skipped"), _result("S2", "blocked")], at=2000, no=2)
    assert studio.ci_status(cid)["exit"] == 1
    _run(cid, "r3", [_result(checked=looked)], at=3000, no=3)
    assert studio.ci_status(cid)["exit"] == 0


# ------------------------------------------------------------------ item 3: release readiness
def _check(cid, name):
    return next(c for c in studio.release_readiness(cid)["checks"] if c["name"] == name)


def test_a_pass_on_one_environment_does_not_hide_a_failure_on_another(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1"), _flow("S2")])
    now = int(time.time())
    studio.API.save_conn({"envs": [{"name": "Test", "url": BASE}, {"name": "Staging", "url": "https://staging.example.com"}], "env": "Test"})
    _run(cid, "r1", [_result("S1", "failed")], at=now - 100, env="Staging")
    _run(cid, "r2", [_result("S1")], at=now, env="Test", no=2)
    assert _check(cid, "No automatic test is failing")["status"] == "fail"
    assert _check(cid, "Every test has been run and judged")["status"] == "warn"                  # S2 never ran
    _run(cid, "r3", [_result("S1"), _result("S2")], at=now + 10, env="Staging", no=3)
    assert _check(cid, "No automatic test is failing")["status"] == "pass"
    assert _check(cid, "Every test has been run and judged")["status"] == "pass"


def _flow(i, steps=None):
    return {"id": i, "type": "flow", "title": f"Scenario {i}", "area": "Home", "steps": steps or [{"do": "goto", "value": "/"}]}


# ------------------------------------------------------------------ item 5: new pages are kept until they have tests
def _site(*paths):
    return {"screens": [{"path": p, "name": p.strip("/").title() or "Home", "surfaces": {"btns": [{"text": "Go"}]}} for p in paths], "endpoints": [], "public": True}


def test_new_pages_stay_listed_until_their_tests_are_written(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1")])
    (tmp_path / "discovery.json").write_text(json.dumps(_site("/")), encoding="utf-8")
    monkeypatch.setattr(studio, "_explore", lambda c, conn, p: (tmp_path / "discovery.json").write_text(json.dumps(_site("/", "/blog")), encoding="utf-8"))
    monkeypatch.setattr(studio.testgen, "make_cases", lambda *a, **k: [])
    monkeypatch.setattr(studio.agents, "detect", lambda s, e: [])
    monkeypatch.setattr(studio.atlas_mod, "build", lambda e, s, o: [])
    studio.check_changes(cid, lambda m: None)
    studio.check_changes(cid, lambda m: None)                                                   # a second look finds no difference
    assert list(studio.state(cid)["pending_new"]["pages"]) == ["/blog"]
    studio.build_new_items(cid, lambda m: None)                                                 # no AI: nothing could be written for the page
    assert list(studio.state(cid)["pending_new"]["pages"]) == ["/blog"]
    ai = {"scenarios": [{"title": "Open Blog", "area": "Blog", "steps": [{"do": "goto", "value": "/blog"}, {"do": "expect_text", "value": "Go"}], "expected": "Blog opens"}]}
    monkeypatch.setattr(brain, "available", lambda: True)
    monkeypatch.setattr(brain, "ask_json", lambda *a, **k: ai)
    monkeypatch.setattr(studio, "_brief_prompt", lambda *a, **k: "prompt")
    assert studio.build_new_items(cid, lambda m: None)
    assert not (studio.state(cid)["pending_new"] or {}).get("pages")


# ------------------------------------------------------------------ item 7 and section E: which problem is which bug
def test_two_broken_rules_are_two_bugs_and_an_old_one_is_carried_over(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [PAGE])
    contrast = "Text is hard to read (color-contrast, 4 place(s))"
    lists = "Lists are built wrongly (list, 1 place(s))"
    old = {"id": "BUG-001", "key": "page:p_axe_serious", "status": "invalid", "item": "PAGE-quality", "affected": ["PAGE-quality"], "runs": ["r0"], "title": contrast, "actual": contrast,
           "module": "Home", "feature": "page quality", "severity": "High", "priority": "P1", "steps": [], "evidence": {}, "history": [], "comments": []}
    studio.store.save_bugs(tmp_path, [old])
    studio.record_api_bugs(cid, PAGE, [pagecheck._card("p_axe_serious", "/", contrast), pagecheck._card("p_axe_serious", "/", lists)], "r1", BASE)
    bugs = studio.bugs_of(cid)
    assert [(b["status"], b["key"]) for b in bugs] == [("invalid", "page:p_axe_serious:color-contrast"), ("new", "page:p_axe_serious:list")]
    assert bugs[0]["seen_again"] == 1                                                           # "not a bug" is kept


def test_a_hand_written_bug_is_not_swallowed_by_one_with_the_same_title(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch)
    first = studio.bug_new(cid, {"title": "Save does nothing", "steps": ["Open Notes"], "actual": "nothing"})
    assert studio.bug_new(cid, {"title": "Save does nothing", "steps": ["Open Notes"], "actual": "nothing"})["id"] == first["id"]       # the same report sent twice
    other = studio.bug_new(cid, {"title": "Save does nothing", "steps": ["Open Profile"], "actual": "nothing"})
    assert other["id"] != first["id"]
    bugs = studio.bugs_of(cid)
    bugs[0]["status"] = "invalid"
    studio.store.save_bugs(tmp_path, bugs)
    again = studio.bug_new(cid, {"title": "Save does nothing", "steps": ["Open Settings"], "actual": "nothing"})
    assert again["status"] == "new" and again["id"] not in (first["id"], other["id"])


def test_a_reopened_bug_no_longer_says_fixed_and_the_first_run_found_it(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [PAGE])
    card = pagecheck._card("p_alt", "/", "1 image(s) without alt")
    studio.record_api_bugs(cid, PAGE, [card], "f0000000", BASE)
    assert studio._mark_fixed(cid, _run(cid, "a0000000", [_result(checked=_record({"p_alt": {"/": "ok"}}))])) == ["BUG-001"]
    assert studio.bugs_view(cid)[0]["fixed_in_run"] == "a0000000"
    studio.record_api_bugs(cid, PAGE, [card], "10000000", BASE)
    bug = studio.bugs_of(cid)[0]
    assert bug["status"] == "reopened" and "fixed_in_run" not in bug and "fixed_in_run" not in studio.bugs_view(cid)[0]
    assert insights.found_in(bug) == "f0000000" and bug["runs"] == ["f0000000", "10000000"]
    assert insights.found_in({"runs": ["0aaa", "ffff"], "history": [{"note": "found in run ffff"}]}) == "ffff"      # saved sorted by an earlier version


# ------------------------------------------------------------------ section E: score, report, mail
def test_unjudged_tests_do_not_count_as_covered_and_reports_say_what_was_not_judged(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1"), _flow("S2")])
    _run(cid, "r1", [_result("S1", "skipped"), _result("S2", "skipped")])
    q = studio.quality(cid)
    assert q["coverage"] == 0 and q["score"] is None and q["not_judged"]["skipped"] == 2
    assert studio.mail_draft(cid)["subject"].startswith("[QA] Nothing was tested")
    _run(cid, "r2", [_result("S1"), _result("S2", "needs_review")], no=2, at=int(time.time()) + 5)
    q = studio.quality(cid)
    assert q["coverage"] == 50 and q["not_judged"]["needs_review"] == 1
    assert "1 not finished or skipped" in studio.mail_draft(cid)["body"]


def test_a_bug_marked_not_a_bug_stays_out_of_the_shared_report(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1")])
    for key, title in (("k1", "Really broken thing"), ("k2", "Harmless thing")):
        studio._record(cid, _flow("S1"), "r1", key, title, "Home", "Home", "High", ["a"], "b", "c", "d")
    _run(cid, "r1", [_result("S1", "failed")])
    bugs = studio.bugs_of(cid)
    bugs[1]["status"] = "invalid"
    studio.store.save_bugs(tmp_path, bugs)
    html = studio.report_html(cid)
    assert "Really broken thing" in html and "Harmless thing" not in html


# ------------------------------------------------------------------ section E: cost and A/B
def test_a_model_is_priced_only_under_its_own_name():
    assert flowtrace.price_of("openai/gpt-4o-2024-08-06") == flowtrace.price_of("gpt-4o") == (2.50, 10.00)
    assert flowtrace.price_of("claude-sonnet-4-5-20250929") == (3.00, 15.00)
    assert flowtrace.price_of("o3-pro") is None and flowtrace.price_of("gpt-5-pro") is None


def test_a_cost_with_unpriced_steps_is_called_partial_and_never_passes_a_budget():
    node = lambda i, model, cost=None: flowtrace.stage_node({"label": i, "answer": "ok", "models": [model], "tokens": {"in": 1000, "out": 100},           # noqa: E731
                                                              "usage_delta": {"total_cost_usd": cost} if cost else {}, "calls": [], "settled": True}, i)
    tr = flowtrace.new("workflow", "w", "p")
    tr["nodes"] = [node("a", "gpt-4o-mini", 0.002), node("b", "my-inhouse-llm")]
    totals = flowtrace.finish(tr, "done")["totals"]
    assert totals["cost"] == 0.002
    assert totals["cost_source"].startswith("partial")
    by = lambda limit: {c["check"]: c["status"] for c in aiextra.budget_checks(tr, limit)}            # noqa: E731
    assert by(1.0)["cost limit"] == "info" and by(0.000001)["cost limit"] == "fail"
    tr["nodes"] = [node("a", "gpt-4o-mini", 0.002)]
    assert not flowtrace.finish(tr, "done")["totals"]["cost_source"].startswith("partial") and by(1.0)["cost limit"] == "pass"


def test_comparing_two_ai_runs_uses_what_a_person_decided():
    a = {"rows": [{"question": "q1", "verdict": "pass"}]}
    b = {"rows": [{"question": "q1", "verdict": "fail", "human": {"verdict": "pass"}}]}
    got = aieval.compare_runs(a, b)
    assert (got["b"]["pass"], got["b"]["fail"]) == (1, 0)
    b["rows"][0].pop("human")
    assert aieval.compare_runs(a, b)["b"]["fail"] == 1


# ------------------------------------------------------------------ items 23 and 24: the words of a bug
def test_console_messages_are_not_taken_for_a_blocked_or_certificate_problem():
    for text in ("TypeError: Cannot read properties of null (reading 'classList')", "Uncaught ReferenceError: corsProxy is not defined"):
        said = plainbug.explain(text)
        assert "certificate" not in said and "another website" not in said and "blocked" not in said, said
    assert plainbug.explain("Access to fetch at 'https://a.test' has been blocked by CORS policy")


def test_a_broken_link_is_described_with_its_real_name_and_address(tmp_path, monkeypatch):
    item = {"id": "SITE-health", "title": "Site health", "type": "sitecheck"}
    cid = _project(tmp_path, monkeypatch, [item])
    studio.record_api_bugs(cid, item, [sitecheck._card("s_link", "/", 'the link "The "Pro" plan" (/pro) answers 404'),
                                       sitecheck._card("s_link", "/", 'the link "Docs" (/wiki/Mercury_(planet)) answers 404')], "r1", BASE)
    for bug, address in zip(studio.bugs_view(cid), ("/pro", "/wiki/Mercury_(planet)")):
        said = " ".join([bug["title"], bug["simple"], bug["actual"], *bug["steps"]])
        assert address in said and "?" not in bug["title"], said
    assert "error 200" not in plainbug._status("200") and "200" in plainbug._status("200")


# ------------------------------------------------------------------ section E: exported sheets hold text, never formulas
def test_exports_keep_text_that_looks_like_a_formula_as_text(tmp_path, monkeypatch):
    bad = '=HYPERLINK("http://evil.invalid/","open")'
    assert xlsxkit.cell(bad) == "'" + bad and xlsxkit.cell("@cmd") == "'@cmd" and xlsxkit.cell("-1+cmd|' /c calc'!A1").startswith("'")
    assert [xlsxkit.cell(v) for v in ("+91 98765-43210", "-5.5", "plain", 7, None)] == ["+91 98765-43210", "-5.5", "plain", 7, None]
    cid = _project(tmp_path, monkeypatch, [{**_flow("S1"), "title": bad}])
    studio.bug_new(cid, {"title": "t", "module": bad, "actual": bad, "expected": bad})
    for text in (studio.bugs_csv(cid), studio.bugs_jira_csv(cid), studio.export_csv(cid), studio.rtm_csv(cid), testdatagen.records_csv({"records": [{"name": bad}]})):
        assert not [c for row in csv.reader(io.StringIO(text.lstrip(chr(0xFEFF)))) for c in row if c.startswith("=")]
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(studio.export_xlsx(cid)))
    cells = [c for ws in wb for row in ws.iter_rows() for c in row]
    assert any(c.value == bad for c in cells) and not [c.coordinate for c in cells if c.data_type == "f"]


def test_a_whole_site_pass_without_proof_counts_nowhere_as_a_pass(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [PAGE])
    _run(cid, "r1", [_result()])
    q = studio.quality(cid)
    assert q["coverage"] == 0 and q["score"] is None and q["not_judged"] == {"unproven": 1}
    assert studio.mail_draft(cid)["subject"].startswith("[QA] Nothing was tested")
    assert _check(cid, "No automatic test is failing")["status"] == "fail"
    assert _check(cid, "Every test has been run and judged")["status"] == "warn"
    _run(cid, "r2", [_result(checked=_record({"p_alt": {"/": "ok"}}))], no=2, at=int(time.time()) + 5)
    assert studio.quality(cid)["coverage"] == 100 and _check(cid, "Every test has been run and judged")["status"] == "pass"
    _run(cid, "r3", [_result(checked=_record({"p_alt": {"/": "ok"}, "p_cls": {"/": "not"}}))], no=3, at=int(time.time()) + 9)
    assert "left something out" in _check(cid, "Every test has been run and judged")["detail"]


def test_the_excel_overview_counts_every_status(tmp_path, monkeypatch):
    from openpyxl import load_workbook
    item = {"id": "SITE-health", "type": "sitecheck", "title": "Site health", "area": "Whole site"}
    cid = _project(tmp_path, monkeypatch, [item])
    _run(cid, "r1", [_result("SITE-health")])                                                      # an old result: every part is "Not known"
    wb = load_workbook(io.BytesIO(studio.export_xlsx(cid)))
    rows = list(wb["Overview"].iter_rows(values_only=True))
    at = next(i for i, r in enumerate(rows) if r[0] == "By status")
    counts = {r[0]: r[1] for r in rows[at + 1:rows.index(next(r for r in rows[at + 1:] if r[0] is None), at + 1)]}
    assert counts.get("Not known") == len(caseinfo.SUBCHECKS["sitecheck"]), counts


def test_a_bug_seen_on_two_environments_needs_a_clean_run_on_both(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [PAGE])
    studio.API.save_conn({"envs": [{"name": "Test", "url": BASE}, {"name": "Staging", "url": "https://staging.example.com"}], "env": "Test"})
    card = pagecheck._card("p_alt", "/", "1 image(s) without alt")
    for rid, env, at in (("r1", "Test", 100), ("r2", "Staging", 200)):
        studio.record_api_bugs(cid, PAGE, [card], rid, BASE)
        _run(cid, rid, [_result()], at=at, env=env)
    clean = [_result(checked=_record({"p_alt": {"/": "ok"}}))]
    assert studio._mark_fixed(cid, _run(cid, "r3", clean, at=300, env="Test")) == []               # Staging was not looked at again
    assert studio._mark_fixed(cid, _run(cid, "r4", clean, at=400, env="Staging")) == ["BUG-001"]


def test_a_bug_two_tests_saw_needs_both_to_pass(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1"), _flow("S2")])
    for item in ("S1", "S2"):
        studio._record(cid, _flow(item), "r1", "ui:Home:click:Save", "Save does nothing", "Home", "Save", "High", ["a"], "b", "c", "d")
    assert studio._mark_fixed(cid, _run(cid, "r2", [_result("S1")])) == []
    assert studio._mark_fixed(cid, _run(cid, "r3", [_result("S1"), _result("S2", "failed")], no=2)) == []
    assert studio._mark_fixed(cid, _run(cid, "r4", [_result("S1"), _result("S2")], no=3)) == ["BUG-001"]


def test_a_hand_written_bug_is_not_verified_by_an_automatic_pass(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1")])
    studio.bug_new(cid, {"title": "The total is wrong", "case": "S1", "steps": ["add two"]})
    assert studio._mark_fixed(cid, _run(cid, "r2", [_result("S1")])) == [] and studio.bugs_of(cid)[0]["status"] == "new"


def test_a_broken_link_that_answers_differently_is_still_broken(tmp_path, monkeypatch):
    item = {"id": "SITE-health", "title": "Site health", "type": "sitecheck"}
    cid = _project(tmp_path, monkeypatch, [item])
    studio.record_api_bugs(cid, item, [sitecheck._card("s_link", "/", 'the link "Gone" (/gone) answers 404')], "r1", BASE)
    still = _record({"s_link": {"/": "found"}}, keys=['page:s_link:the link "Gone" (/gone) answers 500'])
    assert studio._mark_fixed(cid, _run(cid, "r2", [_result("SITE-health", checked=still)])) == []
    gone = _record({"s_link": {"/": "ok"}}, fine=["/gone"])
    assert studio._mark_fixed(cid, _run(cid, "r3", [_result("SITE-health", checked=gone)], no=2)) == ["BUG-001"]


def test_two_forms_on_one_screen_are_two_bugs_and_an_old_answer_is_kept(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch)
    form = lambda n, button: {"id": n, "type": "flow", "title": f"{button} refuses an empty form", "area": "Home",          # noqa: E731
                              "steps": [{"do": "goto", "value": "/"}, {"do": "click", "target": button}]}
    failed = {"steps": [{"n": 3, "do": "expect_refused", "status": "failed", "detail": "the empty form was accepted"}], "api_errors": [], "evidence": {}}
    old = {"id": "BUG-001", "key": "ui:Home:expect_refused:", "status": "invalid", "item": "N1", "affected": ["N1"], "runs": ["r0"], "title": "t", "module": "Home",
           "feature": "f", "severity": "High", "priority": "P1", "steps": ["Open the page /", "Click “New tender”"], "evidence": {}, "history": [], "comments": []}
    studio.store.save_bugs(tmp_path, [old])
    studio.record_flow_bug(cid, form("N2", "New client"), failed, "r1")
    studio.record_flow_bug(cid, form("N1", "New tender"), failed, "r1")
    bugs = studio.bugs_of(cid)
    assert len(bugs) == 2 and bugs[0]["status"] == "invalid" and bugs[0]["seen_again"] == 1 and bugs[0]["key"].endswith("@/|New tender")
    assert bugs[1]["status"] == "new" and bugs[1]["affected"] == ["N2"]


def test_a_document_counts_as_read_only_when_tests_were_written_from_it(tmp_path, monkeypatch):
    cid = _project(tmp_path, monkeypatch, [_flow("S1")])
    (tmp_path / "discovery.json").write_text(json.dumps(_site("/")), encoding="utf-8")
    monkeypatch.setattr(studio, "_doc_sig", lambda c: {"guide.md": "abc"})
    monkeypatch.setattr(studio, "docs_of", lambda c: [{"name": "guide.md", "kind": "user_guide", "text": "Invoices can be exported."}])
    monkeypatch.setattr(studio.testgen, "make_cases", lambda *a, **k: [])
    monkeypatch.setattr(studio.agents, "detect", lambda s, e: [])
    monkeypatch.setattr(studio, "_brief_prompt", lambda *a, **k: "prompt")
    monkeypatch.setattr(brain, "available", lambda: True)

    def broken(*a, **k):
        raise RuntimeError("overloaded")
    monkeypatch.setattr(brain, "ask_json", broken)
    studio.build_new_items(cid, lambda m: None, ["guide.md"])
    assert "guide.md" not in (studio.state(cid).get("doc_sig") or {})
    monkeypatch.setattr(brain, "ask_json", lambda *a, **k: {"scenarios": [{"title": "Export", "area": "Home", "expected": "x", "steps": [{"do": "goto", "value": "/"}, {"do": "expect_text", "value": "Go"}]}]})
    studio.build_new_items(cid, lambda m: None, ["guide.md"])
    assert studio.state(cid)["doc_sig"] == {"guide.md": "abc"}


def test_a_rule_is_not_passed_without_the_kind_of_test_it_is_about():
    ok = lambda t, **more: [{"item": t, "type": t, "status": "passed", **more}]                        # noqa: E731
    session = ok("seccheck", checked=_record({"x_session": {"*": "ok"}}))
    assert _rule("A01", {"seccheck": session}) == "Skipped"
    assert _rule("A01", {"seccheck": session, "rolecheck": ok("rolecheck", summary="same screens")}) == "Passed"
    assert _rule("A03", {"aisec": ok("aisec")}) == "Skipped"
    assert _rule("A03", {"apiwrite": ok("apiwrite")}) == "Passed"
    typed, _ = compreport._latest_results([{"results": [{"item": "NEG1", "type": "flow", "status": "passed"}]}], types={"NEG1": "typed"})
    assert compreport.control_status({c[1]: c[4] for c in compreport.CONTROLS}["A03"], typed, [], {"typed"}, {})[0] == "Passed"


def test_a_crash_on_a_wrong_code_is_reported_only_when_the_site_itself_crashed():
    from playwright.sync_api import sync_playwright
    import authcheck
    target = {"url": "/check"}

    class H(BaseHTTPRequestHandler):
        def _send(self, body, code=200):
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self):                                             # noqa: N802
            self._send('<form method=post action=/login><input name=email type=email><input name=password type=password><button>Sign in</button></form>')

        def do_POST(self):                                            # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/login":
                return self._send('<h1>Verification code</h1><div role=alert></div><form onsubmit="event.preventDefault(); fetch(\'' + target["url"] + '\', {method: \'POST\'});'
                                  ' document.querySelector(\'[role=alert]\').textContent = \'That code is wrong\'">'
                                  '<label>Verification code <input name=code autocomplete=one-time-code maxlength=6></label><button>Verify</button></form>')
            self._send("broken", 500)

        def log_message(self, *a):                                    # noqa: D102
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    got = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, url in (("own", "/check"), ("tracker", f"http://localhost:{srv.server_port}/track")):
            target["url"] = url
            page = browser.new_page()
            got[name] = {c["key"] for c in authcheck.code_checks(page, base, "a@b.test", "pw")[0]}
            page.close()
        browser.close()
    srv.shutdown()
    assert "o_crash" in got["own"] and "o_crash" not in got["tracker"], got
