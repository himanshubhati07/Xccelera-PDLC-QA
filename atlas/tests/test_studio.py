"""Studio pieces that need no AI and no real site: reading documents, parsing the AI's JSON, running read-only steps."""
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import brain, docs, fake_site, flowrun   # noqa: E402,E401


def test_documents_are_read_and_shared_fairly(tmp_path):
    (tmp_path / "a.md").write_text("# Guide\nThe Team page lists members.", encoding="utf-8")
    with zipfile.ZipFile(tmp_path / "b.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Billing rules</w:t></w:p><w:p><w:t>Second line</w:t></w:p>")
    a, b = docs.read_doc(tmp_path / "a.md"), docs.read_doc(tmp_path / "b.docx")
    assert "Team page" in a and "Billing rules\nSecond line" in b
    packed = docs.pack([{"name": "a.md", "text": a}, {"name": "b.docx", "text": "x" * 100000}], cap=20000)
    assert "DOCUMENT: a.md" in packed and "Team page" in packed and len(packed) < 21000


def test_ai_json_is_found_inside_prose_and_fences():
    assert brain._json_in('Sure!\n```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]}
    assert brain._json_in('Here: {"ok": true} done') == {"ok": True}


def test_fake_brain_is_used_when_set(monkeypatch):
    monkeypatch.setattr(brain, "IMPL", lambda p, s: '{"x": 1}')
    assert brain.ask_json("anything") == {"x": 1} and brain.available()


def test_flow_steps_are_read_only_and_report_what_the_page_offered():
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    srv, base = fake_site.start()
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page()
            assert ui_login(page, base, fake_site.USER, fake_site.PASSWORD)
            steps = [{"do": "goto", "value": "/team"}, {"do": "expect_text", "value": "Team"}, {"do": "click", "value": "Items"}, {"do": "expect_url", "value": "/items"},
                     {"do": "click", "target": "Delete account"}, {"do": "click", "target": "No such button"}, {"do": "expect_text", "value": "never reached"}]
            r = flowrun.run_flow(page, base, steps)
            br.close()
    finally:
        srv.shutdown()
    st = [x["status"] for x in r["steps"]]
    assert st[:4] == ["passed"] * 4, r["steps"]
    assert st[4] == "skipped" and "never presses" in r["steps"][4]["detail"], "a destructive click must not be pressed"
    assert st[5] == "failed" and r["steps"][5]["hint"]["buttons"], "a failed step must say what the page offered"
    assert len(st) == 6 and not r["ok"], "the run stops at the first failed step"


def test_writes_files_and_approvals_follow_the_tester(tmp_path):
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    import agents
    asked = []

    def need_file(label, fmt):
        asked.append(("file", label, fmt))
        name, data, _ = agents.sample_file(fmt or "pdf", label)
        (tmp_path / name).write_bytes(data)
        return str(tmp_path / name)

    def gate(label):
        asked.append(("gate", label))
        return "skip"
    srv, base = fake_site.start()
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page()
            assert ui_login(page, base, fake_site.USER, fake_site.PASSWORD)
            steps = [{"do": "goto", "value": "/upload"}, {"do": "upload", "target": "Drawings", "file": "pdf"}, {"do": "click", "target": "Run extraction"},
                     {"do": "goto", "value": "/flow/1"}, {"do": "click", "target": "BOQ reconciliation"}, {"do": "click", "target": "Approve Gate 1"}]
            ro = flowrun.run_flow(page, base, steps, hooks={"need_file": need_file, "gate": gate, "allow_write": False})
            asked.clear()
            rw = flowrun.run_flow(page, base, steps, hooks={"need_file": need_file, "gate": gate, "allow_write": True})
            br.close()
    finally:
        srv.shutdown()
    assert [x["status"] for x in ro["steps"]][1:3] == ["skipped", "skipped"], "read-only: no upload and no run button"
    assert [x["status"] for x in rw["steps"]][1:3] == ["passed", "passed"] and asked[0][:2] == ("file", "Drawings")
    assert ("gate", "Approve Gate 1") in asked and rw["steps"][5]["status"] == "skipped", "an approval is always the tester's decision"


def test_scenarios_become_structured_test_cases():
    import studio
    brief = {"scenarios": [{"id": "S1", "title": "Rules tabs", "area": "Rules and standards", "promise": "Six tabs are listed", "priority": "p1", "preconditions": "Signed in as admin",
                            "test_data": "none", "expected": "Six tabs are visible",
                            "steps": [{"do": "goto", "value": "/knowledge/rules"}, {"do": "click", "target": "Engineering rules"}, {"do": "expect_text", "value": "Rules"}]},
                           {"id": "S2", "title": "Second", "area": "Rules and standards", "steps": [{"do": "goto", "value": "/x"}]},
                           {"id": "S3", "title": "No steps", "steps": []}]}
    items = studio._items_from_brief(brief)
    assert [i["tc"] for i in items] == ["TC-RAS-001", "TC-RAS-002"], "ids are per module and numbered"
    a = items[0]
    assert a["priority"] == "P1" and a["preconditions"] == "Signed in as admin" and a["expected"] == "Six tabs are visible"
    assert a["steps_text"] == ["Open the page /knowledge/rules", "Click “Engineering rules”", "Check that “Rules” is shown"]
    b = items[1]
    assert b["priority"] == "P2" and b["preconditions"] and b["test_data"] == "none", "missing fields get sensible defaults"
    assert studio._items_from_brief(brief, "NEW-")[0]["tc"] == "NEW-TC-RAS-001"


def test_same_root_cause_becomes_one_bug_with_evidence(tmp_path):
    import types
    import studio
    studio.API = types.SimpleNamespace(cdir=lambda cid: tmp_path)
    item1 = {"id": "api-a", "tc": "TC-AAA-001", "title": "Tab A"}
    item2 = {"id": "api-b", "tc": "TC-BBB-001", "title": "Tab B"}
    card = {"key": "BAD", "tester": "Asking for limit=-1 crashes the server", "owner": "Developer (backend)", "class": "product bug", "causes": ["no check on limit"],
            "where": {"tab": "Billing", "feature": "Invoices", "endpoint": "/api/invoices"}, "developer": {"path": "/api/invoices?limit=-1", "http": 500, "detail": "Internal Server Error", "response": "trace"}}
    b1 = studio.record_api_bugs(tmp_path.name, item1, [card], "run1", "https://x.test")[0]
    b2 = studio.record_api_bugs(tmp_path.name, item2, [card], "run1", "https://x.test")[0]
    assert b1[1] is True and b2[1] is False, "second hit joins the first bug"
    bugs = studio.bugs_of(tmp_path.name)
    assert len(bugs) == 1 and bugs[0]["id"] == "BUG-001" and bugs[0]["affected"] == ["TC-AAA-001", "TC-BBB-001"]
    assert bugs[0]["severity"] == "High" and bugs[0]["steps"] and bugs[0]["expected"] and "500" in bugs[0]["actual"]
    res = {"status": "failed", "steps": [{"n": 1, "do": "goto", "status": "passed", "detail": "ok"}, {"n": 2, "do": "click", "target": "Save", "status": "failed", "detail": "no such button"}],
           "api_errors": [], "evidence": {"url": "https://x.test/p", "console": ["TypeError: x is undefined"], "network": [{"method": "GET", "path": "/api/p", "status": 404}], "screenshot": b"\xff\xd8jpeg"}}
    item3 = {"id": "flow-1", "tc": "TC-FLW-001", "title": "Save works", "area": "Forms", "steps_text": ["Open /p", "Click Save"], "expected": "Saved"}
    b3, new = studio.record_flow_bug(tmp_path.name, item3, res, "run1")
    assert new and b3["id"] == "BUG-002" and b3["evidence"]["console"] and (tmp_path / "evidence" / "BUG-002.jpg").read_bytes() == b"\xff\xd8jpeg"
    assert "BUG-002" in studio.bugs_csv(tmp_path.name) and "TC-AAA-001, TC-BBB-001" in studio.bugs_csv(tmp_path.name)


def test_tester_can_pause_skip_stop_and_ask_while_a_run_is_alive(tmp_path):
    import queue
    import threading
    import types
    import studio
    cid = tmp_path.name
    msgs = []
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    st = studio.state(cid)
    st["suite"] = [{"id": f"i{n}", "title": f"Item {n}", "type": "api"} for n in range(4)]
    st["run"] = {"state": "running", "idx": 1, "total": 4, "results": [{"item": "i0", "title": "Item 0", "status": "failed", "summary": "boom", "diagnosis": {"plain": "The server crashed."}}]}
    studio.CMDS[cid] = queue.Queue()
    studio.CTL[cid] = {"pause": False, "stop": False, "skip": set(), "go": threading.Event(), "ids": ["i0", "i1", "i2", "i3"]}
    assert studio.talk_live(cid, "please pause") and studio.CTL[cid]["pause"]
    assert studio.talk_live(cid, "resume") and not studio.CTL[cid]["pause"]
    assert studio.talk_live(cid, "skip the next one") and studio.CTL[cid]["skip"] == {"i2"}, "running item 1 -> next is item 2"
    assert studio.talk_live(cid, "why did this fail?")
    card = [m for m in studio.state(cid)["msgs"] if m["kind"] == "card"][-1]
    assert "Item 0" in card["title"] and "The server crashed." in card["lines"]
    studio.bugs_of(cid)
    assert studio.talk_live(cid, "stop") and studio.CTL[cid]["stop"]
    studio.CTL.pop(cid)
    assert studio.talk_live(cid, "pause") is False, "no live run: the words are left for the normal chat"


def test_documents_versus_application_report(tmp_path, monkeypatch):
    import json
    import types
    import brain
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "Shop", "url": "https://x.test"})
    (tmp_path / "discovery.json").write_text(json.dumps({"screens": [{"name": "Dashboard", "path": "/dashboard"}, {"name": "Team", "path": "/team"}, {"name": "Secret admin", "path": "/secret"}], "endpoints": []}), encoding="utf-8")
    (tmp_path / "docs.json").write_text(json.dumps([{"name": "guide.md", "kind": "user_guide", "text": "Dashboard shows numbers. Team lists members. Billing shows invoices."}]), encoding="utf-8")
    st = studio.state(cid)
    st["suite"] = [{"id": "flow-1", "tc": "TC-DSH-001", "title": "Dashboard numbers", "type": "flow", "area": "Dashboard"}]
    answer = {"features": [{"name": "Dashboard numbers", "document": "guide", "screen": "/dashboard", "covered_by": ["flow-1", "ghost-id"], "note": "shows numbers"},
                           {"name": "Team list", "document": "guide", "screen": "/team", "covered_by": [], "note": "lists members"},
                           {"name": "Billing invoices", "document": "guide", "screen": "/billing-invented", "covered_by": [], "note": "invoices"}]}
    monkeypatch.setattr(brain, "IMPL", lambda p, sys_: json.dumps(answer))
    rep = studio.docs_vs_app(cid, lambda m: None)
    by = {f["name"]: f for f in rep["features"]}
    assert by["Dashboard numbers"]["status"] == "tested" and by["Dashboard numbers"]["covered_by"] == ["flow-1"], "unknown item ids are dropped"
    assert by["Team list"]["status"] == "not_tested"
    assert by["Billing invoices"]["status"] == "missing_in_app", "a page the AI invented is not trusted"
    assert [u["path"] for u in rep["undocumented"]] == ["/secret"] and rep["counts"] == {"tested": 1, "not_tested": 1, "missing_in_app": 1}
    assert studio.gap_report_of(cid)["counts"]["tested"] == 1


def test_guardrails_count_limit_and_log(tmp_path, monkeypatch):
    import types
    import brain
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://tender.example.com"})
    assert studio.looks_live("https://tender.xccelera.ai") and studio.looks_live("https://app.example.com")
    assert not studio.looks_live("https://pdlc-staging.xccelera.ai") and not studio.looks_live("http://127.0.0.1:8000") and not studio.looks_live("https://studio-demo.test.io")
    monkeypatch.setattr(brain, "IMPL", lambda p, s: "{}")
    monkeypatch.setattr(studio, "MAX_AI_CALLS", 2)
    monkeypatch.setattr(studio.modelcfg, "CFG", tmp_path / "no_model_config.json")      # the real limit on this computer must not change the test
    with brain.project(cid):
        brain.ask("a")
        studio._ai_record(cid, {"cost_usd": 0.5, "tokens_in": 100, "tokens_out": 20})          # what a real call reports
        studio._ai_record(cid, {"cost_usd": 0.5, "tokens_in": 100, "tokens_out": 20})
        try:
            brain.ask("b")
            raise AssertionError("the third call must be refused")
        except brain.BrainError as e:
            assert "limit of 2 AI calls" in str(e)
    u = studio.ai_usage(cid)
    assert u["calls"] == 2 and u["tokens_in"] == 200 and u["limit"] == 2
    brain.ask("outside any project is never limited")
    studio.audit(cid, "test_data_allowed", "on a site that looks LIVE", "tester")
    rows = studio.audit_of(cid)
    assert rows[0]["action"] == "test_data_allowed" and rows[0]["who"] == "tester" and rows[1]["action"] == "ai_limit", "newest first"


def test_self_healing_finds_a_renamed_label_but_never_crosses_risk_classes():
    from playwright.sync_api import sync_playwright
    srv, base = fake_site.start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page()
            pg.set_content("<nav><a href='#'>Dashboard</a> <button>Save changes</button> <button>Delete team</button> <button>Approve gate</button></nav><label>Full name<input placeholder='Your full name'></label>")
            assert flowrun.heal(pg, "Dashbord") == "Dashboard", "a typo"
            assert flowrun.heal(pg, "Save") == "Save changes", "an extra word (a write label stays a write label)"
            assert flowrun.heal(pg, "Open") is None, "nothing close: do not guess"
            assert flowrun.heal(pg, "Delete tea") == "Delete team", "a destructive label may only heal to a destructive label"
            assert flowrun.heal(pg, "Gate 1") is None, "an ordinary label never becomes an approval button"
            hooks = {}
            st, detail = flowrun.do_step(pg, base, {"do": "expect_visible", "target": "Dashbord"}, hooks=hooks)
            assert st == "passed" and hooks["healed_now"] == {"was": "Dashbord", "now": "Dashboard"} and "now calls it" in detail
            r = flowrun.run_flow(pg, base, [{"do": "expect_visible", "target": "Dashbord"}, {"do": "expect_visible", "target": "Nothing like it"}])
            assert r["healed"] == [{"n": 1, "was": "Dashbord", "now": "Dashboard"}] and not r["ok"], "heals what is close, still fails what is not"
            b.close()
    finally:
        srv.shutdown()


def test_regression_impact_names_the_existing_tests_that_touch_what_changed():
    import impact

    def scr(path, name, btns):
        return {"path": path, "name": name, "surfaces": {"btns": [{"text": b, "inNav": False} for b in btns], "chips": [], "files": [], "boxes": []}}

    def ep(m, p, keys):
        return {"method": m, "path": p, "shape": {"keys": keys}}
    old = {"screens": [scr("/team", "Team", ["Add member", "Export"]), scr("/items", "Items", ["Search"]), scr("/old", "Old page", [])], "endpoints": [ep("GET", "/api/team", ["id", "email"]), ep("GET", "/api/items", ["id"]), ep("GET", "/api/gone", ["x"])]}
    new = {"screens": [scr("/team", "Team", ["Add member"]), scr("/items", "Items", ["Search"]), scr("/fresh", "Fresh", [])], "endpoints": [ep("GET", "/api/team", ["id", "email", "role"]), ep("GET", "/api/items", ["id"]), ep("GET", "/api/fresh", ["y"])]}
    d = impact.diff(old, new)
    assert d["added_pages"] == {"/fresh": "Fresh"} and d["gone_pages"] == {"/old": "Old page"} and d["changed_pages"]["/team"]["removed"] == ["Export"]
    assert d["added_eps"] == ["GET /api/fresh"] and d["gone_eps"] == ["GET /api/gone"] and d["changed_eps"]["GET /api/team"]["added"] == ["role"] and impact.total(d) == 6
    suite = [{"id": "f1", "type": "flow", "title": "Export the team", "steps": [{"do": "goto", "value": "/team"}, {"do": "click", "target": "Export"}]},
             {"id": "f2", "type": "flow", "title": "Search items", "steps": [{"do": "goto", "value": "/items?x=1"}, {"do": "click", "target": "Search"}]},
             {"id": "a1", "type": "api", "title": "API checks: Team", "cases": ["TC-TEA-001", "TC-TEA-002"]},
             {"id": "a2", "type": "api", "title": "API checks: Items", "cases": ["TC-ITE-001"]},
             {"id": "a3", "type": "api", "title": "API checks: Gone", "cases": ["TC-GON-001"]}, {"id": "n1", "type": "flow", "title": "new one", "new": True, "steps": [{"do": "goto", "value": "/team"}]}]
    cmap = {"TC-TEA-001": "GET /api/team", "TC-TEA-002": "GET /api/team", "TC-ITE-001": "GET /api/items"}
    hit = {h["id"]: h["reasons"] for h in impact.impacted(suite, d, cmap)}
    assert set(hit) == {"f1", "a1", "a3"}, "unchanged items (f2, a2) and brand-new items are left alone"
    assert any("Export" in r for r in hit["f1"]) and any("role" in r for r in hit["a1"]) and any("does not exist" in r for r in hit["a3"])


def _proj(tmp_path, saved):
    import types
    import studio
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: saved.get("c"), save_conn=lambda c, password="": saved.update(c=c))
    return tmp_path.name


def test_quality_score_test_data_replay_and_environments(tmp_path):
    import studio
    saved = {"c": {"id": "x", "name": "Shop", "url": "https://shop-staging.example.com"}}
    cid = _proj(tmp_path, saved)
    st = studio.state(cid)
    st["suite"] = [{"id": "a", "title": "A", "type": "flow", "tc": "TC-A-001", "steps": [{"do": "fill", "target": "Name", "value": "{{Tender name}}"}]}, {"id": "b", "title": "B", "type": "api", "cases": []}]
    # --- quality: two runs, B flips back and forth, one open High bug
    for n, (sa, sb) in enumerate([("passed", "failed"), ("passed", "passed"), ("passed", "failed")]):
        studio.store.save_run(tmp_path, {"id": f"r{n}", "started": 1000 + n, "state": "done", "results": [{"item": "a", "title": "A", "status": sa}, {"item": "b", "title": "B", "status": sb}]})
    studio.store.save_bugs(tmp_path, [{"id": "BUG-001", "severity": "High", "status": "open", "item": "b", "affected": ["b"]}])
    q = studio.quality(cid)
    assert q["pass_rate"] == 50 and q["open_bugs"] == 1 and q["severity"]["High"] == 1 and q["unstable"][0]["item"] == "b" and len(q["trend"]) == 3
    assert q["score"] == studio.quality_score(0.5, q["coverage"] / 100, [{"severity": "High"}]) and 0 <= q["score"] <= 100
    assert studio.quality_score(None, 1, []) is None and studio.quality_score(1.0, 1.0, []) == 100
    # --- a passing run marks the open bug fixed; a failing one does not
    studio._mark_fixed(cid, {"id": "r9", "results": [{"item": "a", "status": "passed"}]})
    assert studio.bugs_of(cid)[0]["status"] == "open"
    assert studio._mark_fixed(cid, {"id": "r9", "results": [{"item": "b", "status": "passed"}]}) == ["BUG-001"] and studio.bugs_of(cid)[0]["status"] == "verified"
    # --- test data: own values, {{vars}}, secrets refused, created list + csv
    studio.td_save(cid, [{"key": "Tender name", "value": "ATLAS-TEST-Tower"}, {"key": "", "value": "x"}])
    assert studio.td_values(cid) == {"Tender name": "ATLAS-TEST-Tower"}
    assert studio.td_vars(st["suite"][0]["steps"], studio.td_values(cid))[0]["value"] == "ATLAS-TEST-Tower" and st["suite"][0]["steps"][0]["value"] == "{{Tender name}}", "the saved scenario is not changed"
    try:
        studio.td_save(cid, [{"key": "Admin password", "value": "x"}])
        raise AssertionError("secrets must be refused")
    except ValueError as e:
        assert "never saved" in str(e)
    st["allow_write"] = True
    studio.record_created(cid, st["suite"][0], {"steps": [{"do": "fill", "target": "Name", "value": "ATLAS-TEST-Tower", "status": "passed"}, {"do": "click", "target": "Save", "status": "passed"},
                                                          {"do": "click", "target": "Save", "status": "skipped"}]}, "r9")
    cr = studio.td_of(cid)["created"]
    assert [c["kind"] for c in cr] == ["text typed", "button pressed"] and "ATLAS-TEST-Tower" in studio.td_csv(cid)
    st["allow_write"] = False
    studio.record_created(cid, st["suite"][0], {"steps": [{"do": "fill", "value": "ATLAS-TEST-x", "status": "passed"}]}, "r9")
    assert len(studio.td_of(cid)["created"]) == 2, "read-only runs create nothing, so nothing is listed"
    # --- replay comparison
    cmp_ = studio.compare_runs([{"item": "a", "status": "failed"}, {"item": "b", "status": "passed"}, {"item": "c", "status": "failed"}, {"item": "d", "status": "passed"}],
                               [{"item": "a", "status": "passed"}, {"item": "b", "status": "failed"}, {"item": "c", "status": "failed"}, {"item": "d", "status": "passed"}])
    assert [c["change"] for c in cmp_] == ["fixed", "new_failure", "still_failing", "same"]
    # --- environments
    v = studio.env_view(cid)
    assert v["active"] == "Main" and v["envs"][0]["live"] is False
    studio.env_change(cid, "add", "Production", "shop.example.com")
    assert saved["c"]["envs"][-1] == {"name": "Production", "url": "https://shop.example.com"} and studio.env_view(cid)["envs"][-1]["live"] is True
    for bad in (("add", "Production", "https://x.example.com"), ("add", "", "https://x.example.com"), ("add", "Bad", "not a url"), ("remove", "Main", ""), ("use", "Nope", "")):
        try:
            studio.env_change(cid, *bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    st["allow_write"], st["approved_agents"] = True, True
    studio.env_change(cid, "use", "Production")
    assert saved["c"]["url"] == "https://shop.example.com" and st["allow_write"] is None and st["approved_agents"] is False, "every environment asks for approval again"
    assert any(m["kind"] == "card" and "CARE" in " ".join(m["lines"]) for m in st["msgs"][-2:]), "a live-looking environment warns"
    assert studio.env_change(cid, "remove", "Main")["envs"][0]["name"] == "Production"


def test_upload_summary_and_status_banner(tmp_path):
    import types
    import docs
    import studio
    from pypdf import PdfWriter
    good = tmp_path / "guide.md"
    good.write_text("# Guide\n\n1. Dashboard\nThe dashboard shows numbers for every tender and more words to make it long enough. " * 8 + "\n2. Team page\n\nTeam members are listed here.\n" * 6, encoding="utf-8")
    info = docs.describe(good, good.read_text(encoding="utf-8"))
    assert info["chars"] > 300 and not info["warn"] and any("Dashboard" in h for h in info["headings"])
    pdf = tmp_path / "scan.pdf"
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(300, 300)
    w.write(str(pdf))
    bad = docs.describe(pdf, docs.read_doc(pdf))
    assert bad["pages"] == 3 and "Almost no text" in bad["warn"], "a scanned/empty PDF is flagged instead of silently used"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "guide.md").write_text(good.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "uploads" / "scan.pdf").write_bytes(pdf.read_bytes())
    studio.add_docs(cid, ["guide.md", "scan.pdf", "missing.pdf"], "user_guide")
    card = [m for m in studio.state(cid)["msgs"] if m["kind"] == "card"][-1]
    assert card["title"].startswith("2 documents uploaded and read") and any(x.startswith("✓ guide.md") for x in card["lines"]) and any(x.startswith("⚠ scan.pdf") for x in card["lines"])
    assert any("could not read missing.pdf" in m["text"] for m in studio.state(cid)["msgs"] if m["kind"] == "text")
    op = studio.state(cid)["op"]
    assert op["ended"] and op["ok"] and [s["state"] for s in op["steps"]] == ["done", "done", "done"] and op["summary"] == "2 of 3 read"
    studio.op_start(cid, "Building", ["a", "b", "c"])
    studio.op_step(cid, 1, "half way")
    o = studio.state(cid)["op"]
    assert [s["state"] for s in o["steps"]] == ["done", "doing", "todo"] and o["steps"][1]["detail"] == "half way" and o["ended"] is None
    studio.op_end(cid, False, "boom")
    o = studio.state(cid)["op"]
    assert o["ok"] is False and [s["state"] for s in o["steps"]] == ["done", "failed", "todo"]
    assert studio.view(cid)["op"]["summary"] == "boom" and "now" in studio.view(cid)


def test_forms_reach_the_ai_failed_tests_can_be_rewritten_and_chat_knows_the_facts(tmp_path, monkeypatch):
    import json
    import types
    import brain
    import studio
    d = {"screens": [{"path": "/tenders", "name": "Tenders", "deep": [{"via": "New tender", "boxes": [
        {"label": "Client", "placeholder": "Choose a client or type a new name", "required": True, "tag": "input"}, {"label": "Tender name", "placeholder": "", "tag": "input"}],
        "checks": [{"label": "CCTV", "kind": "checkbox"}], "files": [], "btns": [{"text": "Close dialog", "inDialog": True}, {"text": "Cancel", "inDialog": True}, {"text": "Create and open", "inDialog": True}]}]}]}
    ft = studio.forms_text(d)
    assert "“New tender” opens a form" in ft and "Client (required)" in ft and "CCTV (checkbox)" in ft and "Create and open" in ft and "Close dialog" not in ft
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    (tmp_path / "discovery.json").write_text(json.dumps(d), encoding="utf-8")
    item = {"id": "S2", "tc": "TC-HOM-002", "type": "flow", "title": "Create a test tender", "area": "Home", "promise": "creates a tender", "test_data": "ATLAS-TEST Tender 1",
            "steps": [{"do": "goto", "value": "/tenders"}, {"do": "click", "target": "New tender"}, {"do": "fill", "target": "Name", "value": "ATLAS-TEST Tender 1"}, {"do": "click", "target": "Create"}]}
    st = studio.state(cid)
    st["suite"] = [item]
    res = {"steps": [{"n": 4, "do": "click", "target": "Create", "status": "failed", "detail": "nothing happened", "hint": {"buttons": ["Cancel", "Create and open"], "fields": ["Client", "Tender name"], "headings": [], "url": "x"}}]}
    seen = {}

    def fake(prompt, system):
        seen["p"] = prompt
        return json.dumps({"what_was_wrong": "The form also needs a Client and a Project.", "steps": [{"do": "goto", "value": "/tenders"}, {"do": "click", "target": "New tender"}, {"do": "fill", "target": "Client", "value": "ATLAS-TEST Client"},
                                                                                                    {"do": "fill", "target": "Tender name", "value": "ATLAS-TEST Tender 1"}, {"do": "click", "target": "Create and open"}, {"do": "dance"}]})
    monkeypatch.setattr(brain, "IMPL", fake)
    assert studio.repair_item(cid, item, res) is True
    assert "Client (required)" in seen["p"] and "Create and open" in seen["p"] and "fields: ['Client', 'Tender name']" in seen["p"], "the AI sees the real form and the real page"
    assert [x["do"] for x in item["steps"]][-1] == "click" and len(item["steps"]) == 5 and item["repairs"] == 1, "an invented step is dropped"
    assert item["steps_text"][2] == "Type “ATLAS-TEST Client” into “Client”" or "Client" in item["steps_text"][2]
    assert studio.repair_item(cid, item, res) is True and studio.repair_item(cid, item, res) is False, "at most two rewrites per test"
    monkeypatch.setattr(brain, "IMPL", lambda p, s_: json.dumps({"steps": [{"do": "click", "target": "x"}]}))
    item["repairs"] = 0
    assert studio.repair_item(cid, item, res) is False, "unusable steps are not accepted"
    # an unclear failure is saved as an unverified bug, not as a confirmed product bug
    fl = {"status": "failed", "steps": [{"n": 6, "do": "expect_text", "value": "ATLAS-TEST Tender 1", "status": "failed", "detail": "did not appear"}], "api_errors": [], "evidence": {},
          "diagnosis": {"verdict": "unclear", "plain": "Not sure.", "for_developer": "Check the Create tender flow."}}
    b, new = studio.record_flow_bug(cid, item, fl, "r1")
    assert new and b["title"].startswith("Needs review:") and b["confidence"] == "unverified" and b["severity"] == "Medium"
    # the chat is given the latest problem, its steps, the forms and the documents
    studio.say(cid, "Problem in: Create a test tender", "issue", item="S2", lines=["Step 6: expect_text ATLAS-TEST Tender 1 -> did not appear"])
    (tmp_path / "docs.json").write_text(json.dumps([{"name": "guide.pdf", "kind": "user_guide", "text": "A tender belongs to a client and a project."}]), encoding="utf-8")
    ctx = studio._chat_context(cid)
    assert "did not appear" in ctx and "ATLAS-TEST Tender 1" in ctx and "Client (required)" in ctx and "belongs to a client" in ctx


def test_application_map_and_tab_walk(tmp_path):
    import json
    import types
    import discover
    import studio
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        html = """<div role=tablist><button role=tab onclick="document.getElementById('x').innerHTML='<button>Export rules</button><input placeholder=Search>'">Rules</button><button role=tab onclick="document.getElementById('x').innerHTML='<button>Add country</button>'">Countries</button></div><div id=x></div>"""
        pg.route("http://x.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
        pg.goto("http://x.test/")
        tabs = discover.tab_walk(pg, "/", "http://x.test", lambda m: None)
        b.close()
    assert [t["name"] for t in tabs] == ["Rules", "Countries"] and "Export rules" in tabs[0]["buttons"] and tabs[1]["buttons"] == ["Add country"], "each tab is clicked and what it shows is noted"
    d = {"at": 1, "login": {}, "endpoints": [{"method": "GET", "path": "/api/team", "screens": ["Team"]}], "screens": [
        {"name": "Team", "path": "/team", "title": "Team", "surfaces": {"btns": [{"text": "Invite", "inNav": False}, {"text": "Home", "inNav": True}], "boxes": [{"label": "Search"}], "files": []}, "tabs": tabs,
         "deep": [{"via": "New member", "boxes": [{"label": "Email", "required": True}], "checks": [{"label": "Admin"}], "btns": [{"text": "Close", "inDialog": True}, {"text": "Save", "inDialog": True}], "files": []}]},
        {"name": "Items", "path": "/items", "surfaces": {"btns": [], "boxes": [], "files": []}}]}
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    (tmp_path / "discovery.json").write_text(json.dumps(d), encoding="utf-8")
    studio.state(cid)["suite"] = [{"id": "f1", "type": "flow", "title": "Team page", "steps": [{"do": "goto", "value": "/team"}]}, {"id": "a1", "type": "api", "title": "API checks: Team", "area": "Team"}]
    (tmp_path / "gap_report.json").write_text(json.dumps({"features": [{"name": "Team list", "screen": "/team"}], "undocumented": [{"path": "/items", "name": "Items"}]}), encoding="utf-8")
    m = studio.app_map(cid)
    t, i = m["pages"]
    assert m["totals"] == {"pages": 2, "apis": 1, "forms": 1, "tabs": 2, "workflows": 0, "uploads": 0, "untested": 1}
    assert t["buttons"] == ["Invite"] and t["forms"][0]["required"] == ["Email"] and t["forms"][0]["buttons"] == ["Save"] and t["apis"] == ["GET /api/team"] and [x["id"] for x in t["tests"]] == ["f1", "a1"] and t["documented"] == "Team list"
    assert i["undocumented"] is True and i["tests"] == []
    assert "tabs: “Rules” (shows: Export rules" in studio.tabs_text(d)


def test_retry_only_for_network_problems_and_pass_needs_proof(tmp_path, monkeypatch):
    import studio
    flow = {"type": "flow", "id": "t1", "tc": "TC-1"}
    net = {"status": "failed", "steps": [{"status": "failed", "do": "goto", "detail": "Page.goto: net::ERR_CONNECTION_TIMED_OUT at https://x"}], "api_errors": []}
    wrong = {"status": "failed", "steps": [{"status": "failed", "do": "expect_text", "detail": "did not find the text 'Saved'"}], "api_errors": []}
    five = {"status": "failed", "steps": [{"status": "failed", "do": "click", "detail": "no such button"}], "api_errors": [{"status": 500}]}
    assert studio.transient_failure(flow, net)
    assert not studio.transient_failure(flow, wrong)           # a wrong answer is a finding, never retried
    assert not studio.transient_failure(flow, five)             # a 500 from the product is a bug, not the network
    assert studio.transient_failure(flow, {"status": "failed", "steps": [], "api_errors": [{"status": 503}]})
    # retries: first call fails with a network error, second passes -> flaky, not a bug
    calls = []
    def fake_once(cid, item, ctx, progress):
        calls.append(1)
        return dict(net) if len(calls) == 1 else {"status": "passed", "summary": "ok", "steps": [{"status": "passed", "do": "expect_text", "detail": "ok"}], "evidence": {"screenshot": b"x"}}
    monkeypatch.setattr(studio, "_run_item_once", fake_once)
    monkeypatch.setattr(studio, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(studio, "say", lambda *a, **k: None)
    monkeypatch.setattr(studio, "audit", lambda *a, **k: None)
    res = studio._run_item("p", flow, {}, lambda *a, **k: None)
    assert res["status"] == "passed" and res["flaky"] and res["retries"] == 1 and len(calls) == 2
    # always down -> blocked, never failed
    monkeypatch.setattr(studio, "_run_item_once", lambda *a, **k: dict(net))
    assert studio._run_item("p", flow, {}, lambda *a, **k: None)["status"] == "blocked"
    # a pass without a proving check is not counted as passed
    only_clicks = {"status": "passed", "summary": "ok", "steps": [{"status": "passed", "do": "click", "detail": ""}], "evidence": {"screenshot": b"x"}}
    assert studio.verified(flow, only_clicks)["status"] == "unverified"
    no_shot = {"status": "passed", "summary": "ok", "steps": [{"status": "passed", "do": "expect_text", "detail": ""}], "evidence": {}}
    assert studio.verified(flow, no_shot)["status"] == "unverified"
    good = {"status": "passed", "summary": "ok", "steps": [{"status": "passed", "do": "expect_text", "detail": ""}], "evidence": {"screenshot": b"x"}}
    assert studio.verified(flow, good)["status"] == "passed"


def test_report_document_delete_and_retry_word(tmp_path, monkeypatch):
    import json
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P <b>", "url": "https://x.test"})
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "guide.md").write_text("hi", encoding="utf-8")
    (tmp_path / "docs.json").write_text(json.dumps([{"name": "guide.md", "kind": "user_guide", "text": "hi"}]), encoding="utf-8")
    studio.state(cid)["suite"] = [{"id": "f1", "type": "flow", "title": "Team page", "area": "Team", "steps": []}]
    ok, msg = studio.remove_doc(cid, "guide.md")
    assert ok and studio.docs_of(cid) == [] and not (tmp_path / "uploads" / "guide.md").exists() and "Rebuild" in msg
    assert studio.remove_doc(cid, "guide.md")[0] is False
    html = studio.report_html(cid)
    assert "QA report: P &lt;b&gt;" in html and "<b>" not in html.split("<h1>")[1].split("</h1>")[0], "project names are escaped"
    assert "Pass rate by module" in html and "Team" in html
    q = studio.quality(cid)
    assert q["modules"][0]["name"] == "Team" and q["modules"][0]["not_run"] == 1 and q["blocked"] == 0
    assert "BUGS FOUND BEFORE" not in studio.known_bugs_text(cid)


def test_renamed_label_waits_for_the_testers_decision(tmp_path, monkeypatch):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    sent = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: sent.append((kind, text, k)))
    item = {"id": "f1", "type": "flow", "title": "Add member", "area": "Team", "steps": [{"do": "goto", "value": "/team"}, {"do": "click", "target": "Add member"}]}
    studio.state(cid)["suite"] = [item]
    studio._offer_heal(cid, item, [{"n": 2, "was": "Add member", "now": "Invite member"}])
    studio._offer_heal(cid, item, [{"n": 2, "was": "Add member", "now": "Invite member"}])
    assert len(studio.state(cid)["pending_heal"]) == 1 and [b["action"] for b in sent[0][2]["buttons"]] == ["heal_yes", "heal_no"]
    studio.heal_apply(cid, True)
    assert item["steps"][1]["target"] == "Invite member" and studio.state(cid)["pending_heal"] == []
    studio._offer_heal(cid, item, [{"n": 2, "was": "Invite member", "now": "Add person"}])
    studio.heal_apply(cid, False)
    bugs = studio.bugs_of(cid)
    assert len(bugs) == 1 and bugs[0]["confidence"] == "unverified" and "Add person" in bugs[0]["title"] and item["steps"][1]["target"] == "Invite member"


def test_excel_and_jira_exports(tmp_path):
    import io
    import types
    import studio
    from openpyxl import load_workbook
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    item = {"id": "f1", "type": "flow", "title": "Team page", "area": "Team", "steps": [{"do": "goto", "value": "/team"}]}
    studio.state(cid)["suite"] = [item]
    studio._record(cid, item, "r1", "k1", "Save button does nothing", "Team", "members", "High", ["Open Team", "Press Save"], "It saves", "Nothing happens", "JS error", None, None, "Frontend")
    wb = load_workbook(io.BytesIO(studio.export_xlsx(cid)))
    assert wb.sheetnames == ["Overview", "Test Cases", "All details", "Bugs", "Manual results", "Latest run"]
    sh = wb["Test Cases"]
    assert [c.value for c in sh[1]] == studio.SHEET_HEAD == ["ID", "Module / Screen", "Use case / Title", "Steps", "Expected result", "Priority", "Status", "Actual result", "Defect ID", "Executed on"]
    assert sh["G2"].value == "Not run" and sh["I2"].value == "BUG-001" and sh["C2"].value and sh["D2"].value.startswith(("1.", "Before you start")) and sh.auto_filter.ref.startswith("A1:J")
    tc = wb["All details"]
    assert [c.value for c in tc[1]] == studio.CASE_HEAD and tc["L2"].value == "Not run" and tc["S2"].value == "Automated" and tc["D2"].value == "Positive"
    assert tc.freeze_panes == "C2" and tc.auto_filter.ref.startswith("A1:S") and tc.page_setup.orientation == "landscape" and tc["O2"].value == "BUG-001"
    assert tc["E2"].value == "Functional", "the Category column says what kind of testing it is, not how it runs"
    assert wb["Overview"]["A1"].value == "TEST CASE DOCUMENT" and wb["Bugs"]["B2"].value == "Save button does nothing"
    rows = studio.bugs_jira_csv(cid).splitlines()
    assert rows[0].lstrip("\ufeff").startswith("Summary,Issue Type,Priority") and "[BUG-001] Save button does nothing" in rows[1] and ",Bug,High," in rows[1]


def test_workflow_target_is_found_on_the_real_site_saved_and_typed_addresses_are_cleaned(tmp_path, monkeypatch):
    import types
    import agentrun
    import fake_site
    import studio
    base = "https://tender.xccelera.ai"
    assert agentrun.norm_target(base, "https://tender.xccelera.ai/portfolio/jaroudi-10") == "/portfolio/jaroudi-10"
    assert agentrun.norm_target(base, "tender.xccelera.ai/portfolio/jaroudi-10?x=1#top") == "/portfolio/jaroudi-10?x=1"
    assert agentrun.norm_target(base, " portfolio/jaroudi-10 ") == "/portfolio/jaroudi-10"
    assert agentrun.norm_target(base, "https://evil.example.com/x") == "" and agentrun.norm_target(base, "") == ""
    srv, site = fake_site.start()
    try:
        ctx = {"c": {"url": site}, "d": {"screens": [{"path": "/team"}, {"path": "/dashboard"}]}, "email": fake_site.USER, "pw": fake_site.PASSWORD}
        found = studio.find_workflow_pages("x", ctx, {"path": "/tenders/45"})
        assert [f["path"] for f in found] == ["/flow/1"] and found[0]["stages"] >= 4, found
        assert studio.find_workflow_pages("x", ctx, {"path": "/tenders/45"}, verify="/flow/1") and not studio.find_workflow_pages("x", ctx, {"path": "/x"}, verify="/team")
    finally:
        srv.shutdown()
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": "target", "value": g["target"]["value"]}])
    sent = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: sent.append((kind, text, k)))
    monkeypatch.setattr(studio, "find_workflow_pages", lambda *a, **k: [{"path": "/tenders/45", "label": "Existing tender", "stages": 7, "fresh": True}])
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": []}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing may run on an existing tender")))
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "")
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the tester is never asked for an address")))
    res = studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert res["status"] == "blocked" and "could not make a test record" in res["summary"] or "could not be tested" in res["summary"]
    assert not any(k == "form" or "address" in t.lower() for k, t, _x in sent), "no address form, no existing tender offered"


def test_bug_lifecycle_reopen_and_comments(tmp_path):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    item = {"id": "f1", "type": "flow", "title": "Team page", "area": "Team", "steps": []}
    b, new = studio._record(cid, item, "r1", "k1", "Save does nothing", "Team", "members", "High", ["Open", "Press Save"], "It saves", "Nothing", "JS error", None, None, "Frontend")
    assert new and b["status"] == "new" and b["history"][0]["to"] == "new" and studio.bug_open(b)
    bug, err = studio.bug_set(cid, "BUG-001", "verified")
    assert err and "can move to" in err, "a new bug cannot jump to verified"
    assert studio.bug_set(cid, "BUG-001", "assigned", "to Ravi", assignee="Ravi")[0]["assignee"] == "Ravi"
    assert studio.bug_set(cid, "BUG-001", "fixed", "deployed in 1.4")[1] is None and not studio.bug_open(studio.bugs_of(cid)[0])
    assert studio.bug_set(cid, "BUG-001", "retest")[1] is None
    studio._mark_fixed(cid, {"id": "r2", "results": [{"item": "f1", "status": "passed"}]})
    assert studio.bugs_of(cid)[0]["status"] == "verified" and studio.bugs_of(cid)[0]["history"][-1]["by"] == "atlas"
    again, new2 = studio._record(cid, item, "r3", "k1", "Save does nothing", "Team", "members", "High", [], "", "", "", None, None, "Frontend")
    assert not new2 and again["id"] == "BUG-001" and again["status"] == "reopened" and len(studio.bugs_of(cid)) == 1, "a returning problem reopens the same bug"
    assert studio.bug_comment(cid, "BUG-001", "seen again on staging")["comments"][0]["text"] == "seen again on staging"
    q = studio.quality(cid)
    assert q["open_bugs"] == 1 and q["fixed_bugs"] == 0


def test_workflow_page_comes_from_the_tender_just_created_never_from_a_typed_address(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://tender.xccelera.ai"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": "target", "value": g["target"]["value"]}])
    sent = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: sent.append((kind, text)))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": [{"name": "Inputs"}]}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    seen = []
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.append(a[4][0]["value"]) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not ask the tester for an address")))
    ctx = {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}
    item = {"id": "f1", "type": "flow", "writes": True, "title": "Create a tender", "steps": []}
    # list pages and other sites are not remembered; the page of one record is
    studio._remember_end_page(cid, item, base + "/portfolio", base)
    studio._remember_end_page(cid, item, "https://other.example.com/tenders/5", base)
    assert not studio.state(cid).get("flow_urls")
    studio._remember_end_page(cid, item, base + "/tenders/77?tab=stages", base)
    assert studio.state(cid)["flow_urls"]["f1"]["path"] == "/tenders/77?tab=stages"
    # 1. the page the earlier scenario ended on is used
    monkeypatch.setattr(studio, "find_workflow_pages", lambda *a, **k: [{"path": "/tenders/77?tab=stages", "label": "Jaroudi tender", "stages": 7}] if k.get("verify") else [])
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "passed" and seen[-1] == "/tenders/77?tab=stages"
    # 2. nothing is known: Atlas creates a test tender itself
    studio.state(cid).update(flow_urls={}, workflow_target=None)
    monkeypatch.setattr(studio, "find_workflow_pages", lambda *a, **k: [])
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "/tenders/99")
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "passed" and seen[-1] == "/tenders/99" and studio.state(cid)["workflow_target"] == "/tenders/99"
    # 3. creation fails: the item is blocked with the reason, the tester is never asked for an address
    studio.state(cid).update(workflow_target=None)
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "")
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "blocked"


def test_create_test_record_runs_the_creating_scenario_and_returns_the_page_it_ends_on(tmp_path, monkeypatch):
    import types
    import fake_site
    import studio
    srv, site = fake_site.start()
    try:
        cid = tmp_path.name
        studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": site, "envs": []})
        monkeypatch.setattr(studio, "say", lambda *a, **k: None)
        ctx = {"c": {"url": site}, "d": {}, "email": fake_site.USER, "pw": fake_site.PASSWORD}
        s = studio.state(cid)
        s["suite"] = [{"id": "x1", "type": "flow", "title": "Create a tender", "writes": True, "steps": [{"do": "goto", "value": "/team"}, {"do": "click", "target": "Tender"}, {"do": "expect_text", "value": "Tender 1"}]},
                      {"id": "x2", "type": "flow", "title": "Open the team page", "steps": [{"do": "goto", "value": "/team"}]}]
        s["allow_write"] = False
        assert studio.create_test_record(cid, ctx) == "", "read-only: nothing is created"
        s["allow_write"] = True
        assert studio.create_test_record(cid, ctx) == "/flow/1"
        assert any(c["kind"] == "record" and c["name"] == "/flow/1" for c in studio.td_of(cid)["created"]), "the made record is on the clean-up list"
        s["suite"] = [s["suite"][1]]
        assert studio.create_test_record(cid, ctx) == "", "no scenario creates a tender"
    finally:
        srv.shutdown()


def test_fill_handles_select_lists_and_choose_or_type_comboboxes():
    import flowrun
    from playwright.sync_api import sync_playwright
    html = """<label>Country <select id=c><option>Select a country</option><option>India</option><option>UAE</option></select></label>
    <label>Client <input id=cl role=combobox placeholder="Choose a client or type a new name" autocomplete=off></label><ul id=lb role=listbox style="display:none"></ul><div id=out></div>
    <script>const names=['Home Center','Jaroudi 1','ATLAS-TEST Client'];const cl=document.getElementById('cl'),lb=document.getElementById('lb');
    cl.oninput=()=>{lb.innerHTML='';const m=names.filter(n=>n.toLowerCase().includes(cl.value.toLowerCase()));m.forEach(n=>{const li=document.createElement('li');li.setAttribute('role','option');li.textContent=n;li.onclick=()=>{cl.value=n;lb.style.display='none';out.textContent='picked:'+n};lb.appendChild(li)});lb.style.display=m.length?'block':'none'};
    cl.onkeydown=e=>{if(e.key==='Enter'){out.textContent='new:'+cl.value;lb.style.display='none'}}</script>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        sel = pg.locator("#c")
        assert "chose “UAE”" in flowrun.fill_smart(pg, sel, "UAE", "Country") and sel.input_value() == "UAE"
        assert "first option “India”" in flowrun.fill_smart(pg, sel, "Narnia", "Country")
        cl = pg.locator("#cl")
        assert "existing entry “ATLAS-TEST Client”" in flowrun.fill_smart(pg, cl, "ATLAS-TEST Client", "Client") and pg.locator("#out").inner_text() == "picked:ATLAS-TEST Client"
        assert "new name" in flowrun.fill_smart(pg, cl, "Brand New Client Ltd", "Client") and pg.locator("#out").inner_text() == "new:Brand New Client Ltd"
        pg.set_content("<input id=t>")
        assert flowrun.fill_smart(pg, pg.locator("#t"), "hello", "Name").startswith("typed into")
        b.close()


def test_deleting_a_project_stops_its_running_job_and_it_cannot_recreate_the_folder(tmp_path, monkeypatch):
    import threading
    import time as _t
    import server
    import studio
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(studio, "DATA", tmp_path)
    studio.API = server._studio_api()
    cid = "doomed"
    (tmp_path / cid).mkdir()
    out = {}
    started = threading.Event()

    def long_job(progress):
        started.set()
        for _ in range(60):
            _t.sleep(0.1)
            server.cdir(cid)                                   # every touch of the project is checked
        out["finished_normally"] = True

    job, err = server.start_job(cid, "studio", long_job)
    assert started.wait(5) and not err
    studio.state(cid)
    server.JOBS.pop(cid)["cancel"] = True                      # what the delete handler does
    studio.forget(cid)
    job_thread_done = _t.time() + 5
    while job["state"] == "running" and _t.time() < job_thread_done:
        _t.sleep(0.1)
    assert job["state"] == "error" and "deleted" in job["msg"] and "finished_normally" not in out
    assert not (tmp_path / cid).exists(), "a deleted project's job must not bring its folder back"
    assert server.JOBS.get(cid) is None, "the new project with the same name starts without that job's feed"


def test_address_without_https_is_fixed_not_refused(tmp_path, monkeypatch):
    import types
    import studio
    cid = tmp_path.name
    saved = {}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": ""}, save_conn=lambda c, pw: saved.update(c), creds=lambda c: ("", ""))
    sent = []
    monkeypatch.setattr(studio, "say", lambda *a, **k: sent.append(a[1] if len(a) > 1 else ""))
    monkeypatch.setattr(studio, "ask_access", lambda *a, **k: sent.append("ASK"))
    monkeypatch.setattr(studio, "_start", lambda *a, **k: None)
    studio.submit_access(cid, {"url": " tender.xccelera.ai/ ", "email": "a@b.c", "password": "x"})
    assert saved["url"] == "https://tender.xccelera.ai" and "ASK" not in sent
    studio.submit_access(cid, {"url": "not a site", "email": "a@b.c", "password": "x"})
    assert "ASK" in sent and any("does not look like a website address" in x for x in sent)


def test_gaps_are_labelled_by_where_they_come_from_and_junk_is_dropped(tmp_path, monkeypatch):
    import json
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    sent = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: sent.append(k.get("lines", [])))
    brief = {"summary": "s", "gaps": ["No user guide supplied, so promised behaviours are inferred", "Review queue actions", "Permission enforcement for non-admin users"]}
    assert studio.real_gaps(cid, brief) == (["Review queue actions", "Permission enforcement for non-admin users"], False)
    studio._suite_card(cid, [], brief)
    lines = sent[-1]
    assert any(l.startswith("Not covered yet (my own list from exploring the site; no documents were given): Review queue") for l in lines) and not any("No user guide" in l for l in lines)
    (tmp_path / "docs.json").write_text(json.dumps([{"name": "guide.md", "kind": "user_guide", "text": "hello"}]), encoding="utf-8")
    studio._suite_card(cid, [], brief)
    assert any(l.startswith("Not covered yet (from the documents): Review queue") for l in sent[-1]) and studio.suite_view(cid)["gaps_from_docs"] is True


def test_a_site_the_tester_calls_a_test_site_is_never_blocked_again(tmp_path, monkeypatch):
    import types
    import studio
    cid = tmp_path.name
    conn = {"id": cid, "name": "P", "url": "https://tender.xccelera.ai", "envs": []}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: conn, save_conn=lambda c, pw="": conn.update(c), creds=lambda c: ("a", "b"))
    cards = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: cards.append((k.get("title", ""), [b["action"] for b in k.get("buttons", [])])))
    assert studio.looks_live("https://tender.xccelera.ai", conn) is True and studio.looks_live("https://shop-staging.example.com", conn) is False
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: {"cmd": "write_safe"})
    assert studio._ok_write(cid) is True
    assert "write_safe" in cards[0][1] and "LIVE SITE" in cards[0][0] and conn["safe_hosts"] == ["tender.xccelera.ai"]
    assert studio.looks_live("https://tender.xccelera.ai/portfolio", conn) is False and studio.env_view(cid)["envs"][0]["live"] is False
    studio.state(cid)["allow_write"] = None                           # the next environment switch or project asks again, but without the live warning
    cards.clear()
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: {"cmd": "write_yes"})
    assert studio._ok_write(cid) is True and cards[0][0] == "Test data"


def test_fill_finds_the_real_text_box_inside_a_dropdown_wrapper_or_behind_a_button():
    import flowrun
    from playwright.sync_api import sync_playwright
    wrapper = """<div id=w role=combobox tabindex=0><input id=i placeholder="Choose a client or type a new name"></div><div id=out></div>
    <script>document.getElementById('i').onkeydown=e=>{if(e.key==='Enter')document.getElementById('out').textContent='new:'+e.target.value}</script>"""
    button = """<button id=b role=combobox onclick="document.getElementById('pop').style.display='block';document.getElementById('s').focus()">Select client</button>
    <div id=pop style="display:none"><input id=s placeholder="Search client"></div><div id=out></div>
    <script>document.getElementById('s').onkeydown=e=>{if(e.key==='Enter')document.getElementById('out').textContent='new:'+e.target.value}</script>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(wrapper)
        msg = flowrun.fill_smart(pg, pg.locator("#w"), "ATLAS-TEST Client", "Client")      # the label led to the wrapper, not to the input
        assert "new name" in msg and pg.locator("#i").input_value() == "ATLAS-TEST Client" and pg.locator("#out").inner_text() == "new:ATLAS-TEST Client"
        pg.set_content(button)
        msg = flowrun.fill_smart(pg, pg.locator("#b"), "ATLAS-TEST Client", "Client")      # a button that opens a search list
        assert pg.locator("#s").input_value() == "ATLAS-TEST Client" and "new name" in msg
        b.close()


def test_a_field_name_finds_the_box_in_the_open_dialog_not_the_card_behind_it():
    import flowrun
    from playwright.sync_api import sync_playwright
    html = """<main><h3><button aria-label="Open client Jaroudi 10" title="Jaroudi 10">Jaroudi 10</button></h3><input placeholder="Search clients, projects, tenders"></main>
    <div role="dialog" aria-modal="true" style="position:fixed;top:40px;left:40px;width:500px;background:#fff">
      <div><label for="new-client">Client</label><input id="new-client" role="combobox" placeholder="Choose a client or type a new name"></div>
      <div><label for="new-project">Project</label><input id="new-project" role="combobox" placeholder="Choose a project or type a new name"></div>
      <div><label for="t">Tender name</label><input id="t"></div><div><label for="r">Reference (optional)</label><input id="r"></div>
      <label><input type="checkbox" id="c0"> CCTV</label></div>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        got = {}
        for name in ("Client", "Project", "Tender name", "Reference"):
            loc, how = flowrun._find(pg, name, {}, field=True)
            got[name] = loc.evaluate("e => e.id")
        assert got == {"Client": "new-client", "Project": "new-project", "Tender name": "t", "Reference": "r"}, got
        pg.evaluate("() => document.querySelector('[role=dialog]').remove()")
        loc, how = flowrun._find(pg, "Search", {}, field=True)             # no dialog: the whole page is searched
        assert loc.evaluate("e => e.placeholder").startswith("Search clients")
        b.close()


def test_a_form_that_asks_for_more_after_create_is_completed_and_pressed_again():
    import flowrun
    from playwright.sync_api import sync_playwright
    html = """<div role="dialog" aria-modal="true" style="position:fixed;top:20px;left:20px;background:#fff;width:520px">
      <div><label for="n">Name</label><input id="n" value="ATLAS-TEST Tender"></div>
      <div id="cw" style="display:none"><label for="c">Country</label><select id="c"><option value="">Choose the country</option><option>India</option><option>UAE</option></select><span class="text-red-600" id="ce">Choose the country of the project</span></div>
      <div><label for="d">Due date</label><input id="d" type="date" required></div>
      <label><input type="checkbox" id="s0"> CCTV</label> <label><input type="checkbox" id="s1"> Fire alarm</label><div id="sy" style="display:none" role="alert">Choose at least one system</div>
      <button id="go">Create and open</button></div><div id="out"></div>
    <script>
    document.getElementById('cw').style.display='block';
    document.getElementById('go').onclick=()=>{ const c=document.getElementById('c'), d=document.getElementById('d'); const any=document.getElementById('s0').checked||document.getElementById('s1').checked;
      c.setAttribute('aria-invalid', c.value?'false':'true'); document.getElementById('sy').style.display=any?'none':'block';
      if(c.value && d.value && any) document.getElementById('out').textContent='created:'+c.value+':'+d.value };
    </script>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        btn = pg.locator("#go")
        btn.click()
        msg = flowrun.complete_invalid(pg, btn)
        assert pg.locator("#out").inner_text() == "created:India:2030-01-15", msg
        assert "Country" in msg and "pressed it again" in msg and "ticked the first option" in msg
        pg.set_content("<div role=dialog aria-modal=true><input id=a value=x><button id=b>Save</button></div>")
        assert flowrun.complete_invalid(pg, pg.locator("#b")) == "", "a form that accepted the first press needs nothing"
        b.close()


def test_only_pages_atlas_created_are_chosen_automatically_for_the_workflow(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://tender.xccelera.ai"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": "target", "value": g["target"]["value"]}])
    monkeypatch.setattr(studio, "say", lambda *a, **k: None)
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": []}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    seen, asked = [], []
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.append(a[4][0]["value"]) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    checked = []
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: (checked.append(verify), [{"path": p, "label": "T", "stages": 7} for p in (verify or [])])[1] if verify else [])
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "")
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: asked.append(1) or {"cmd": "skip"})
    s = studio.state(cid)
    s["flow_urls"] = {"S3": {"path": "/portfolio/home-center/pr-123/2cda", "writes": False, "at": 9}, "S2": {"path": "/portfolio/atlas-test-client/atlas-test-project/ed68", "writes": True, "at": 5}}
    ctx = {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "passed"
    assert checked == [["/portfolio/atlas-test-client/atlas-test-project/ed68"]] and seen == ["/portfolio/atlas-test-client/atlas-test-project/ed68"] and not asked, "an existing tender is never used without asking"
    s["flow_urls"] = {"S3": {"path": "/portfolio/home-center/pr-123/2cda", "writes": False, "at": 9}}
    s["workflow_target"] = None
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "blocked" and not asked, "with only existing tenders around, nothing runs and nobody is asked"


def test_a_control_is_found_by_what_a_person_sees_not_by_a_helper_icon_with_a_similar_hidden_name():
    import flowrun
    from playwright.sync_api import sync_playwright
    html = """<div role=tablist><button role=tab aria-selected=true>People</button><button role=tab>Roles</button><button role=tab>Permissions</button></div>
    <h3>Roles <button aria-label="About roles">i</button></h3><button>Edit roles</button><button id=newrole>New role</button>
    <button aria-label="Actions for Quotations created" aria-haspopup=menu>...</button>
    <div role=dialog aria-modal=true style="position:fixed;top:30px;left:30px;background:#fff"><label>Name <input></label><button id=cancel>Cancel</button><button id=create>Create</button></div>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        loc, how = flowrun.locate(pg, "Create")
        assert loc.evaluate("e => e.id") == "create" and how == "button 'Create'", "inside the open dialog, never the card menu 'Actions for … created'"
        pg.evaluate("() => document.querySelector('[role=dialog]').remove()")
        loc, how = flowrun.locate(pg, "Roles")
        assert loc.evaluate("e => e.getAttribute('role')") == "tab" and how == "tab 'Roles'", "the Roles tab, not the (i) icon 'About roles' and not 'Edit roles'"
        assert flowrun.locate(pg, "New role")[0].evaluate("e => e.id") == "newrole"
        assert flowrun.locate(pg, "Permissions")[0].evaluate("e => e.getAttribute('role')") == "tab"
        pg.set_content("<button aria-label='Close'>x</button><a href='/a'>Dashboard</a>")
        assert flowrun.locate(pg, "Close")[0] is not None and flowrun.locate(pg, "Dashboard")[0] is not None, "icon buttons named by aria-label and plain links still work"
        pg.set_content("<nav><a href='/repo' aria-current=page>Code</a><a href='/repo/issues'>Issues</a></nav><button id=codebtn aria-haspopup=true>Code</button>")
        assert flowrun.locate(pg, "Code")[0].evaluate("e => e.id") == "codebtn", "the button that opens a menu, not the site menu's link to the page we are on"
        pg.set_content("<nav><a href='/repo' aria-current=page>Code</a></nav>")
        assert flowrun.locate(pg, "Code")[0] is not None, "the link alone is still found"
        pg.set_content("<button id=srch aria-label='Search or jump to, type / to search'>Search <kbd>/</kbd></button><button>Search tips</button>")
        assert flowrun.locate(pg, "Search or jump to...")[0].evaluate("e => e.id") == "srch", "a short visible text with the full name hidden in aria-label"
        b.close()


def test_a_workflow_page_whose_first_stage_is_already_used_is_never_reused_a_new_test_tender_is_made(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://tender.xccelera.ai"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": "target", "value": g["target"]["value"]}])
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append(text))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": []}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    seen = []
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.append(a[4][0]["value"]) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not ask")))
    used = "/portfolio/atlas-test-client/atlas-test-project/OLD"
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": p, "label": "T", "stages": 7, "fresh": False} for p in (verify or [])] if verify else [])
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "/portfolio/atlas-test-client/atlas-test-project/NEW")
    s = studio.state(cid)
    s["workflow_target"] = used
    s["flow_urls"] = {"S2": {"path": used, "writes": True, "at": 5}}
    assert studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)["status"] == "passed"
    assert seen == ["/portfolio/atlas-test-client/atlas-test-project/NEW"] and s["workflow_target"].endswith("NEW")
    assert any("already used" in t for t in said)


def test_continue_from_where_it_is_reuses_the_saved_tender_and_adds_no_files(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://tender.xccelera.ai"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": k, "value": v["value"]} for k, v in g.items()])
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append((kind, text, k)))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": []}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    got = {}
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: got.update({i["name"]: i["value"] for i in a[4]}) or {"runs": [], "findings": [], "notes": ["Stopped before 'Approve gate 2': it is a human gate. Atlas never approves."]})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": p, "label": "T", "stages": 7, "fresh": False, "done": 3, "waiting": True} for p in ([verify] if isinstance(verify, str) else (verify or []))])
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the saved tender must be used without asking")))
    s = studio.state(cid)
    s["suite"] = [{"id": "AGENT-workflow", "type": "workflow", "title": "Workflow", "entry": "AG"}]
    s["workflow_target"] = "/portfolio/atlas-test-client/atlas-test-project/ABC"
    s["wf_resume"] = True
    res = studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert res["status"] == "waiting" and got["target"].endswith("/ABC") and got["resume"] == "yes" and "wf_resume" not in s
    card = next(x for x in said if x[0] == "card" and "human decision" in x[2].get("title", "").lower() or x[0] == "card" and "Waiting for a human" in x[2].get("title", ""))
    assert [b["action"] for b in card[2]["buttons"]] == ["open_url", "wf_resume"] and card[2]["buttons"][0]["url"] == "https://tender.xccelera.ai/portfolio/atlas-test-client/atlas-test-project/ABC", "after a gate the tester gets an Open button and the continue button"
    # an ordinary run (no resume) never sends resume=yes
    got.clear()
    s["workflow_target"] = None
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": "/p/NEW", "label": "T", "stages": 7, "fresh": True}] if verify else [])
    s["flow_urls"] = {"S2": {"path": "/p/NEW", "writes": True, "at": 1}}
    studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert "resume" not in got


def test_atlas_makes_its_own_test_tender_before_it_ever_offers_an_existing_one(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://tender.xccelera.ai"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": "target", "value": g["target"]["value"]}])
    sent = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: sent.append((kind, text, k)))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": []}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    seen = []
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.append(a[4][0]["value"]) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [] if verify else [{"path": "/tenders/52", "label": "Stadium", "stages": 7, "fresh": True}])
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "/portfolio/atlas-test-client/atlas-test-project/NEW")
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: (_ for _ in ()).throw(AssertionError("an existing tender must not even be offered")))
    assert studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)["status"] == "passed"
    assert seen == ["/portfolio/atlas-test-client/atlas-test-project/NEW"] and not any("Stadium" in str(x) or "/tenders/52" in str(x) for x in sent)


def test_chat_messages_are_never_removed_so_the_browsers_count_stays_right(tmp_path, monkeypatch):
    import types
    import studio
    cid = tmp_path.name
    saved = {}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": ""}, save_conn=lambda c, pw="": saved.update(c), creds=lambda c: ("", ""), usage_paths=lambda d: [])
    monkeypatch.setattr(studio, "_start", lambda *a, **k: None)
    studio.ask_access(cid)
    studio.submit_access(cid, {"url": "not a site", "email": "a@b.c", "password": "x"})            # refused: asks again
    before = studio.view(cid, 0)
    seen = before["total"]                                                                          # what the browser has counted so far
    studio.submit_access(cid, {"url": "tender.xccelera.ai", "email": "a@b.c", "password": "x"})
    after = studio.view(cid, seen)
    assert saved["url"] == "https://tender.xccelera.ai"
    assert after["total"] >= seen and len(after["msgs"]) == after["total"] - seen and after["msgs"], "the browser must receive the new messages after saving"
    assert [m["n"] for m in studio.state(cid)["msgs"]] == list(range(len(studio.state(cid)["msgs"]))), "message numbers stay unique and in order"
    assert not any(m["kind"] == "form" and m.get("name") == "access" for m in studio.state(cid)["msgs"]), "the old forms no longer ask anything"


def test_a_typed_message_shows_a_thinking_banner_while_it_is_answered(tmp_path, monkeypatch):
    import time
    import types
    import activity
    import brain
    import chatagent
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    seen = {}
    monkeypatch.setattr(brain, "available", lambda *a: False)
    monkeypatch.setattr(studio, "_route", lambda c, t: seen.update(now=activity.activity(c)))
    chatagent.later(cid, "hi")
    for _ in range(200):
        if "now" in seen and cid not in activity.THINKING:
            break
        time.sleep(0.02)
    assert seen["now"]["state"] == "thinking" and seen["now"]["title"] == "Reading your message"
    assert activity.activity(cid)["state"] == "idle", "the indicator ends when the answer is there"


def test_the_button_that_opens_a_form_is_pressed_once_only_the_create_inside_it_is_completed():
    import flowrun
    from playwright.sync_api import sync_playwright
    html = """<button id=open onclick="document.getElementById('d').style.display='block';window.opened=(window.opened||0)+1">New tender</button>
    <div id=d role=dialog aria-modal=true style="display:none;position:fixed;top:20px;left:20px;background:#fff"><label>Name <input id=n></label>
      <label><input type=checkbox id=s0> CCTV</label><div role=alert>Systems (choose at least one)</div><button id=go onclick="window.created=document.getElementById('s0').checked">Create and open</button></div>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        st = {"do": "click", "target": "New tender"}
        status, detail = flowrun.do_step(pg, "http://x.test", st, hooks={"allow_write": True})
        assert status == "passed" and "pressed it again" not in detail and pg.evaluate("window.opened") == 1 and not pg.locator("#s0").is_checked(), detail
        status, detail = flowrun.do_step(pg, "http://x.test", {"do": "click", "target": "Create and open"}, hooks={"allow_write": True})
        assert "ticked the first option" in detail and pg.evaluate("window.created") is True, detail
        b.close()


def test_test_records_get_a_fresh_name_and_a_renamed_main_button_is_still_found():
    import flowrun
    import studio
    steps = [{"do": "fill", "target": "Client", "value": "ATLAS-TEST Client"}, {"do": "fill", "target": "Tender name", "value": "ATLAS-TEST Tender"}, {"do": "fill", "target": "Reference (optional)", "value": "ATLAS-REF-1"},
             {"do": "click", "target": "Create and open"}, {"do": "expect_text", "value": "ATLAS-TEST Tender"}, {"do": "expect_text", "value": "Home"}]
    out = studio.unique_names(steps, "1219-1130")
    assert [x["value"] for x in out if x["do"] != "click"] == ["ATLAS-TEST Client", "ATLAS-TEST Tender 1219-1130", "ATLAS-REF-1", "ATLAS-TEST Tender 1219-1130", "Home"], "client/project stay shared, the tender name is new, the check follows it"
    from playwright.sync_api import sync_playwright
    html = """<div role=dialog aria-modal=true style="position:fixed;top:10px;left:10px;background:#fff"><button>Cancel</button><button id=go>Create anyway</button></div>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        loc, how = flowrun._find(pg, "Create and open", {"allow_write": True})
        assert loc.evaluate("e => e.id") == "go" and "Create anyway" in how
        pg.set_content("<div role=dialog aria-modal=true><button>Cancel</button><button id=del>Delete anyway</button></div>")
        assert flowrun._find(pg, "Create and open", {})[0] is None, "a different kind of action is never swapped in"
        b.close()


def test_atlas_asks_who_provides_the_inputs_before_it_makes_or_uploads_anything(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://tender.xccelera.ai"
    cid = tmp_path.name
    (tmp_path / "uploads").mkdir()
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [],
                                       resolve_inputs=lambda c, pi, g: [{"name": k, **v} for k, v in g.items()])
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append((kind, text, k)))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/tenders/45", "stages": []}, {}))
    slots = [{"name": "file0", "label": "Drawing files", "kind": "file", "format": "dxf", "accept": ".dxf,.dwg", "mode": "auto"}, {"name": "file1", "label": "BOQ file", "kind": "file", "format": "csv", "accept": ".csv", "mode": "auto"}]
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": slots})
    seen = {}
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.update(ins={i["name"]: i for i in a[4]}) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": p, "label": "T", "stages": 7, "fresh": True} for p in (verify or [])] if verify else [])
    ctx = {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}
    s = studio.state(cid)
    # 1. the tester provides: it asks once, then asks for each file, and the real files go in
    up = {"n": 0}
    def wait_own(*a, **k):
        up["n"] += 1
        if up["n"] == 1:
            return {"cmd": "in_own"}
        if up["n"] == 4:
            return {"cmd": "opt_0"}                                    # "Go ahead" on the check-the-files card
        (tmp_path / "uploads" / f"real{up['n']}.x").write_bytes(b"real")
        return {"cmd": "file", "path": str(tmp_path / "uploads" / f"real{up['n']}.x")}
    monkeypatch.setattr(studio, "_wait", wait_own)
    s["workflow_target"] = "/portfolio/a/b/NEW"
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "passed"
    assert seen["ins"]["file0"]["files"] == ["real2.x"] and seen["ins"]["file1"]["files"] == ["real3.x"] and "mode" not in seen["ins"]["file0"]
    card = next(x for x in said if x[0] == "card" and x[2].get("title", "").startswith("Inputs"))
    assert [b["action"] for b in card[2]["buttons"]] == ["in_own", "in_auto", "skip"] and any("almost empty" in l for l in card[2]["lines"])
    assert sum(1 for x in said if x[0] == "card" and x[2].get("title", "").startswith("Inputs")) == 1, "asked once in a run"
    # 2. generated samples: a clear note about the risk
    s.pop("input_mode"); said.clear(); s["workflow_target"] = "/portfolio/a/b/NEW"
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: {"cmd": "in_auto"})
    studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)
    assert seen["ins"]["file0"]["mode"] == "auto" and any("a file was not read" in x[1] for x in said)
    # 3. skip: nothing is made or uploaded
    s.pop("input_mode"); s["workflow_target"] = "/portfolio/a/b/NEW"; seen.clear()
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: {"cmd": "skip"})
    assert studio._exec_workflow(cid, {"entry": "AG"}, ctx, lambda m: None)["status"] == "skipped" and not seen
    # 4. a scenario's upload step follows the same choice
    s["input_mode"] = "skip"
    assert studio._hooks(cid)["need_file"]("Drawings", "pdf") is None
    s["input_mode"] = "auto"
    assert studio._hooks(cid)["need_file"]("Drawings", "pdf").endswith(".pdf")
    # 5. nobody is watching: samples, no question
    s.pop("input_mode"); studio.UNATTENDED[cid] = __import__("time").time()
    assert studio.input_mode(cid) == "auto"
    studio.UNATTENDED.pop(cid)


def test_big_drawings_upload_raw_keep_their_ending_and_each_file_slot_is_asked_with_its_own_types(tmp_path, monkeypatch):
    import threading
    import types
    import urllib.request
    from http.server import ThreadingHTTPServer
    import server
    import studio
    monkeypatch.setattr(server, "DATA", tmp_path)
    studio.JOB_LOCAL.job = None
    monkeypatch.setattr(server, "conn", lambda cid: {"id": cid, "name": "P", "url": "https://x.test"} if cid == "p1" else None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        name = "RCS-038-SS04A-EL-DD-700-00 (700-704) AKC CCTV System Ground Floor and a very long extra part of the file name that goes on.dwg"
        big = b"D" * (30 * 1024 * 1024)                                              # 30 MB: more than the old 25 MB limit
        req = urllib.request.Request(f"{base}/api/upload-raw?id=p1&name={urllib.request.quote(name)}", big, {"Content-Type": "application/octet-stream"}, method="POST")
        r = __import__("json").load(urllib.request.urlopen(req, timeout=60))
        assert r["bytes"] == len(big) and r["file"].endswith(".dwg") and len(r["file"]) <= 80, r
        assert (tmp_path / "p1" / "uploads" / r["file"]).stat().st_size == len(big)
        monkeypatch.setattr(server, "MAX_UPLOAD", 1024)
        try:
            urllib.request.urlopen(urllib.request.Request(f"{base}/api/upload-raw?id=p1&name=x.dwg", b"x" * 2048, method="POST"), timeout=20)
            raise AssertionError("over the limit must be refused")
        except urllib.error.HTTPError as e:
            assert e.code == 413 and "limit" in e.read().decode()
        try:
            urllib.request.urlopen(urllib.request.Request(f"{base}/api/upload-raw?id=nope&name=x.dwg", b"x", method="POST"), timeout=20)
            raise AssertionError("unknown project")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()
    # each file slot is asked on its own, with every type it accepts and a position
    cid = "q1"
    (tmp_path / cid).mkdir()
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path / c, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append((kind, text, k)))
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: {"cmd": "file", "path": str(tmp_path / "a.dwg"), "paths": [str(tmp_path / "a.dwg"), str(tmp_path / "b.pdf")]})
    got = studio.ask_file(cid, "Drawing files", "dxf", ".dxf,.dwg,.pdf", True, (1, 3))
    assert got == [str(tmp_path / "a.dwg"), str(tmp_path / "b.pdf")]
    kind, text, k = said[-1]
    assert kind == "need_file" and "File 1 of 3" in text and ".dxf, .dwg, .pdf" in text and "several files" in text and k["accept"] == ".dxf,.dwg,.pdf" and k["multiple"] is True
    assert studio.accepted_types("", "dxf") == [".dxf"] and studio.accepted_types(".csv", "") == [".csv"]


def test_status_questions_are_answered_from_the_run_itself_not_guessed(tmp_path, monkeypatch):
    import types
    import time as _t
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    s = studio.state(cid)
    s["suite"] = [{"id": f"i{k}", "type": "flow", "title": f"Test {k}", "steps": []} for k in range(5)]
    assert studio.status_now(cid).startswith("Nothing is running")
    s["run"] = {"state": "running", "idx": 2, "total": 5, "started": _t.time() - 600, "results": [{"title": "Test 1", "status": "passed"}, {"title": "Test 0", "status": "failed"}]}
    s["op"] = {"title": "Run", "detail": "Waiting for the page to answer", "ended": None, "started": _t.time()}
    studio.CTL[cid] = {"ids": [i["id"] for i in s["suite"]]}
    out = studio.status_now(cid)
    assert "test 3 of 5" in out and "Test 2" in out and "10 min" in out and "Waiting for the page to answer" in out and "1 passed, 1 failed" in out and "more minutes" in out
    assert "A run is going" in studio._chat_context(cid), "the AI that answers free questions is told the truth too"
    sent = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: sent.append(text))
    studio.CTL[cid]["go"] = __import__("threading").Event()
    monkeypatch.setattr(studio, "live", lambda c: True)
    for q in ("what are you doing right now?", "kya ho raha hai", "abhi kya kar rahe ho", "are you stuck?", "how long is left"):
        sent.clear()
        assert studio.talk_live(cid, q) is True and sent and "A run is going" in sent[0], q
    s["run"]["state"] = "paused"
    assert "waiting for YOU" in studio.status_now(cid)
    studio.CTL.pop(cid, None)


def test_every_call_is_written_to_the_live_feed_once():
    import re
    src = open(__import__("pathlib").Path(__file__).resolve().parent.parent / "agentrun.py", encoding="utf-8").read()
    assert "emitted" in src and 'if n % 2 == 0 and hasattr(progress, "emit") and calls' not in src


def test_the_product_speaks_english_only(monkeypatch):
    import pathlib
    import re
    import brain
    seen = {}
    monkeypatch.setattr(brain, "IMPL", lambda p, s: seen.setdefault("system", s) and "ok")
    brain.ask("hello", "You are a QA engineer.")
    assert "Always write in English" in seen["system"] and "Hinglish" in seen["system"]
    root = pathlib.Path(__file__).resolve().parent.parent
    hindi = re.compile(r"\b(jawab|nahi|raha|rahe|bahut|karo|kardo|chahiye|padhta|dikh|waqt|saaf|gayab|mana kar|ke baad|hota hai|hoti hai)\b", re.I)
    allowed = ("YES = ", "NO = ", "LIVE_TALK", "re.compile", "chalu karo", "band karo", "aage badho", "words = {w for w in re.findall")          # words the tester may TYPE are still understood
    bad = [f"{f.name}:{i + 1}" for f in list(root.glob("*.py")) + list((root / "ui").glob("*.js")) + [root / "ui" / "index.html"] for i, ln in enumerate(f.read_text(encoding="utf-8").splitlines()) if hindi.search(ln) and not any(a in ln for a in allowed)]
    assert not bad, "Hindi or Hinglish text is left in the product: " + ", ".join(bad[:8])


def test_a_remembered_password_is_kept_in_the_ignored_env_file_and_a_project_with_a_suite_is_not_taken_back_to_the_first_question(tmp_path, monkeypatch):
    import types
    import core
    import studio
    env = tmp_path / ".env"
    env.write_text("KEEP=1\nPROJ_P1_ADMIN_EMAIL=old@x.y\n", encoding="utf-8")
    monkeypatch.setattr(core, "REPO", tmp_path)
    monkeypatch.setattr(studio, "core_write_env", lambda pairs: core.write_env(pairs))
    monkeypatch.setattr(core.subprocess if hasattr(core, "subprocess") else __import__("subprocess"), "run", lambda *a, **k: types.SimpleNamespace(returncode=0), raising=False)
    saved = {}
    cid = "p1"
    (tmp_path / cid).mkdir()
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path / c, conn=lambda c: {"id": c, "name": "P", "url": "", "email": ""}, save_conn=lambda c, pw="": saved.update(c, _pw=pw), creds=lambda c: ("", ""))
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append((kind, text)))
    s = studio.state(cid)
    s["suite"] = [{"id": "a", "type": "flow", "title": "T", "steps": []}]
    studio.submit_access(cid, {"url": "my-site.example.com", "email": "a@b.c", "password": "s3cret!", "remember": True})
    txt = env.read_text(encoding="utf-8")
    assert "KEEP=1" in txt and "PROJ_P1_ADMIN_EMAIL=a@b.c" in txt and "PROJ_P1_ADMIN_PASSWORD=s3cret!" in txt and txt.count("PROJ_P1_ADMIN_EMAIL") == 1, txt
    assert saved["cred_prefix"] == "PROJ_P1" and saved["url"] == "https://my-site.example.com"
    assert not any(k == "upload" for k, _t in said) and any("Ready" in t for _k, t in said) and any("Remembered" in t for _k, t in said), said
    assert "s3cret!" not in " ".join(t for _k, t in said), "the password is never repeated in the chat"
    # not ticked: nothing is written
    env.write_text("KEEP=1\n", encoding="utf-8")
    studio.submit_access(cid, {"url": "https://my-site.example.com", "email": "a@b.c", "password": "s3cret!"})
    assert env.read_text(encoding="utf-8") == "KEEP=1\n"
    # a brand-new project is still asked for its documents
    s["suite"] = []
    said.clear()
    studio.submit_access(cid, {"url": "https://my-site.example.com", "email": "a@b.c", "password": "x"})
    assert any(k == "upload" for k, _t in said)


def test_files_are_never_chosen_silently_back_and_confirm_work_and_a_dropped_file_answers_the_question(tmp_path, monkeypatch):
    import types
    import studio
    cid = "f1"
    (tmp_path / cid / "uploads").mkdir(parents=True)
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path / c, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test", "envs": []}, usage_paths=lambda d: [],
                                       resolve_inputs=lambda c, pi, g: [{"name": k, **v} for k, v in g.items()])
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append((kind, text, k)))
    up = tmp_path / cid / "uploads"
    for n in ("boq.xlsx", "spec.pdf", "dwg1.dwg", "dwg2.dwg"):
        (up / n).write_bytes(b"x")
    # 1. a file given earlier for the BOQ slot is NOT used for the Specification slot, and is only offered, never used on its own
    tf = tmp_path / cid / "testfiles" / "boq-file"
    tf.mkdir(parents=True)
    (tf / "BOQ_ELV.xlsx").write_bytes(b"b")
    answers = iter([{"cmd": "file", "path": str(up / "spec.pdf"), "paths": [str(up / "spec.pdf")]}])
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: next(answers))
    got = studio.ask_file(cid, "Specification file", "docx", ".docx,.xlsx,.pdf", False, (3, 3), can_back=True)
    card = next(x for x in said if x[0] == "need_file")
    assert got == [str(up / "spec.pdf")] and not any("Use BOQ_ELV" in b["label"] for b in card[2]["buttons"]) and "← Back" in card[2]["buttons"][0]["label"], [b["label"] for b in card[2]["buttons"]]
    said.clear()
    answers = iter([{"cmd": "opt_0"}])
    assert studio.ask_file(cid, "BOQ file", "csv", ".csv,.xlsx", False, (2, 3)) == [str(tf / "BOQ_ELV.xlsx")]
    assert any("Use BOQ_ELV.xlsx (given earlier)" in b["label"] for b in said[-1][2]["buttons"]), "offered on a button, the tester decides"
    # 2. Back
    answers = iter([{"cmd": "back"}])
    assert studio.ask_file(cid, "BOQ file", "csv", ".csv", False, (2, 3), can_back=True) is studio.BACK
    # 3. 'that was wrong': asks again and offers nothing from before
    answers = iter([{"cmd": "again"}, {"cmd": "file", "path": str(up / "boq.xlsx"), "paths": [str(up / "boq.xlsx")]}])
    said.clear()
    assert studio.ask_file(cid, "BOQ file", "csv", ".csv,.xlsx", False) == [str(up / "boq.xlsx")]
    assert len([x for x in said if x[0] == "need_file"]) == 2 and not any("given earlier" in b["label"] for b in [b for x in said[1:] if x[0] == "need_file" for b in x[2]["buttons"]])
    # 4. the whole own-files flow: back to the first file, then confirm card, change one file, go ahead
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/t/1", "stages": []}, {}))
    slots = [{"name": "file0", "label": "Drawing files", "kind": "file", "format": "dxf", "accept": ".dxf,.dwg,.pdf", "mode": "auto"},
             {"name": "file1", "label": "BOQ file", "kind": "file", "format": "csv", "accept": ".csv,.xlsx", "mode": "auto"}]
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": slots})
    seen = {}
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.update(ins={i["name"]: i for i in a[4]}) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": p, "label": "T", "stages": 7, "fresh": True} for p in (verify or [])] if verify else [])
    studio.state(cid)["workflow_target"] = "/t/1"
    script = iter([{"cmd": "in_own"}, {"cmd": "file", "path": str(up / "dwg1.dwg"), "paths": [str(up / "dwg1.dwg")]}, {"cmd": "back"},
                   {"cmd": "file", "path": str(up / "dwg2.dwg"), "paths": [str(up / "dwg2.dwg")]}, {"cmd": "file", "path": str(up / "boq.xlsx"), "paths": [str(up / "boq.xlsx")]},
                   {"cmd": "opt_1"}, {"cmd": "file", "path": str(up / "dwg1.dwg"), "paths": [str(up / "dwg1.dwg")]}, {"cmd": "opt_0"}])
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: next(script))
    said.clear()
    assert studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": "https://x.test"}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)["status"] == "passed"
    assert seen["ins"]["file0"]["files"] == ["dwg1.dwg"] and seen["ins"]["file1"]["files"] == ["boq.xlsx"], "the changed drawing, the BOQ, nothing else"
    check = [x for x in said if x[0] == "card" and x[2].get("title", "").startswith("Check the files")]
    assert len(check) == 2 and any("Nothing has been uploaded yet" in l for l in check[0][2]["lines"]) and any("Drawing files: dwg2.dwg" in l for l in check[0][2]["lines"])
    # 5. cancel: nothing at all is sent
    studio.state(cid).pop("input_mode", None)
    seen.clear()
    script = iter([{"cmd": "in_own"}, {"cmd": "file", "path": str(up / "dwg1.dwg"), "paths": [str(up / "dwg1.dwg")]}, {"cmd": "file", "path": str(up / "boq.xlsx"), "paths": [str(up / "boq.xlsx")]}, {"cmd": "opt_3"}])
    res = studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": "https://x.test"}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert res["status"] == "skipped" and "cancelled" in res["summary"] and not seen
    # 6. a file dropped (as a document) while Atlas waits for one is the answer; a typed 'wrong' re-asks
    s = studio.state(cid)
    q = __import__("queue").Queue()
    studio.CMDS[cid] = q
    studio.CTL[cid] = {"ids": [], "go": __import__("threading").Event()}
    s["run"]["state"] = "running"
    s["waiting_file"] = {"label": "Specification file"}
    monkeypatch.setattr(studio, "live", lambda c: True)
    studio.handle(cid, {"type": "docs", "files": ["SPECS_ELV.pdf"], "kind": "other"})
    got = q.get_nowait()
    assert got["cmd"] == "file" and got["path"].endswith("SPECS_ELV.pdf") and not studio.docs_of(cid), "not added as a document"
    studio.handle(cid, {"type": "text", "text": "you did it wrong i will provide specification file too"})
    assert q.get_nowait()["cmd"] == "again"
    studio.handle(cid, {"type": "text", "text": "hmm ok"})
    assert q.empty() and "waiting for your file" in said[-1][1]
    studio.CMDS.pop(cid); studio.CTL.pop(cid)


def test_minor_p3_findings_do_not_stop_an_agent_item_but_real_ones_do():
    import studio
    c = {"url": "https://x.test"}
    bt = {"id": "b", "totals": {"runs": 2, "seconds": 300, "calls": 40, "tokens": {"total": 0}}, "notes": [], "runs": [
        {"findings": [{"symptom": "agent_slow", "priority": "P3", "title": "slow", "detail": "took 176 s", "check": "AGENT", "http": 0}]}, {"findings": []}]}
    r = studio._batch_result(bt, c)
    assert r["status"] == "passed" and "1 minor note" in r["summary"] and not r["cards"]
    bt["runs"][1]["findings"].append({"symptom": "agent_stage_failed", "priority": "P1", "title": "stage failed", "detail": "x", "check": "AGENT", "http": 0})
    r = studio._batch_result(bt, c)
    assert r["status"] == "failed" and len(r["cards"]) == 1 and "1 minor note" in r["summary"]


def test_run_the_workflow_runs_only_the_staged_workflow_and_a_login_that_is_slow_is_retried(tmp_path, monkeypatch):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test", "envs": []})
    s = studio.state(cid)
    s["suite"] = [{"id": "S3", "type": "flow", "title": "Tender 7-stage workflow", "steps": []}, {"id": "AGENT-workflow", "type": "workflow", "title": "Workflow: 7-stage", "entry": "AG"}]
    got = []
    monkeypatch.setattr(studio, "handle", lambda c, ev, quiet=False: got.append(ev))
    monkeypatch.setattr(studio.brain, "available", lambda: False)
    for q in ("run the workflow", "please start the staged workflow", "test the 7 stages workflow"):
        got.clear()
        studio._route(cid, q)
        assert got and got[0]["action"] == "run_items" and got[0]["ids"] == ["AGENT-workflow"], q
    got.clear()
    studio._route(cid, "run everything including the workflow")
    assert got[0]["action"] == "run", "'everything' still means the whole suite"
    # a slow login page is retried, and a failure says why
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append(text))
    monkeypatch.setattr(studio, "_nap", lambda *a, **k: None)
    monkeypatch.setattr(studio, "_ok_write", lambda c: True)
    tries = {"n": 0}
    monkeypatch.setattr(studio.discover, "ui_login", lambda *a, **k: tries.update(n=tries["n"] + 1) or False)
    s["suite"].append({"id": "S2", "type": "flow", "title": "Create a new tender", "writes": True, "steps": [{"do": "goto", "value": "/p"}]})
    out = studio.create_test_record(cid, {"c": {"url": "https://x.test"}, "email": "a", "pw": "b", "entry": {"tab": "Tenders › detail"}})
    assert out == "" and tries["n"] == 4 and any("could not sign in to create a test record" in t for t in said) and sum("Trying again in" in t for t in said) == 3


def test_a_workflow_stopped_at_an_approval_is_waiting_not_passed(tmp_path, monkeypatch):
    import types
    import aieval
    import studio
    base = "https://x.test"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": "target", "value": g["target"]["value"]}])
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append((kind, text, k)))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/t/1", "stages": [{"name": f"S{i}"} for i in range(7)]}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    bt = {"id": "b", "runs": [{"label": "1. Inputs", "findings": [], "answer": "x", "calls": [1]}, {"label": "2. CAD", "findings": [], "answer": "x", "calls": [1]}], "totals": {"runs": 2, "seconds": 9, "calls": 4, "tokens": {"total": 0}},
          "notes": ["Stopped: 'BOQ reconciliation' is a human gate ('Awaiting approval'). Atlas never approves."]}
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: bt)
    studio.state(cid)["workflow_target"] = "/t/1"
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": p, "label": "T", "stages": 7, "fresh": True} for p in (verify or [])] if verify else [])
    res = studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert res["status"] == "waiting" and res["summary"].startswith("NOT FINISHED") and "2 of 7 stages" in res["summary"], res["summary"]
    v = {x["n"]: x for x in res["validation"]}
    assert v[6]["status"] == "info" and "NOT FINISHED" in v[6]["detail"], "the 'workflow completed' check no longer says pass at a gate"
    q = studio.quality(cid)
    assert q["pass_rate"] is None, "a waiting item is neither a pass nor a fail"


def test_the_waiting_card_says_where_and_how_to_approve_with_a_link_that_opens_the_page():
    import types
    import studio
    cid = "x1"
    here = __import__("pathlib").Path(studio.__file__).parent
    src = "\n".join(open(here / f"{m}.py", encoding="utf-8").read() for m in ("studio", "suitebuild", "checks", "runner", "reports", "bugtrack", "chatflow", "chatactions", "aichecks", "wfchecks", "mapflow"))
    assert 'btn("Open the page", "open_url", "pri", url=link)' in src.replace("S.btn(", "btn(") and "How to approve:" in src and "Page: {link}" in src
    chat = open(__import__("pathlib").Path(studio.__file__).parent / "ui" / "chat.js", encoding="utf-8").read()
    assert "b.url && /^(https?:" in chat and "window.open(b.url" in chat, "the button opens the link, only an http(s) or Atlas-own /api/ one"
    assert "/^mailto:/.test(b.url)" in chat and "javascript:" not in chat.split("function")[0], "a mail link opens the mail app; no script link is ever opened"


def test_links_in_every_card_line_are_clickable_including_old_path_only_lines():
    src = open(__import__("pathlib").Path(__import__("studio").__file__).parent / "ui" / "index.html", encoding="utf-8").read()
    assert "const lk=s=>" in src and src.count("${lk(l)}") >= 2, "card and 'now' lines go through the link maker"
    assert "(?:Tender|Tender page|Page|Open|Link|Address)" in src and 'target="_blank" rel="noopener"' in src


def test_the_continue_button_stays_usable_while_a_workflow_waits_for_the_tester(tmp_path):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    s = studio.state(cid)
    s["run"] = {"state": "done", "results": [{"item": "w", "title": "W", "status": "waiting"}]}
    assert studio.view(cid)["resume"] is True
    s["run"] = {"state": "done", "results": [{"item": "w", "title": "W", "status": "passed"}]}
    assert studio.view(cid)["resume"] is False
    s["pending_resume"] = True
    assert studio.view(cid)["resume"] is True
    chat = open(__import__("pathlib").Path(studio.__file__).parent / "ui" / "chat.js", encoding="utf-8").read()
    assert 'b.action === "wf_resume"' in chat and "S.resume && !live" in chat and "strong: true" in chat, "an old card's button and a chip both stay active"


def test_resume_picks_the_tender_that_moved_on_after_the_approval_not_the_newest_one(tmp_path, monkeypatch):
    import types
    import studio
    base = "https://x.test"
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base, "envs": []}, usage_paths=lambda d: [], resolve_inputs=lambda c, pi, g: [{"name": k, **v} for k, v in g.items()])
    said = []
    monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append(text))
    monkeypatch.setattr(studio, "_entry", lambda c, e: ({"id": "AG", "kind": "workflow", "path": "/t", "stages": []}, {}))
    monkeypatch.setattr(studio.agents, "plan", lambda e: {"inputs": []})
    seen = {}
    monkeypatch.setattr(studio.agentrun, "run_batch", lambda *a, **k: seen.update(ins={i["name"]: i.get("value") for i in a[4]}) or {"runs": [], "findings": [], "notes": []})
    monkeypatch.setattr(studio, "_batch_result", lambda bt, c: {"status": "passed", "summary": "ok"})
    pages = {"/p/NEW": {"waiting": True, "done": 2, "states": [("Inputs", "Done"), ("CAD", "Done"), ("BOQ", "Awaiting approval")]},
             "/p/OLD": {"waiting": False, "done": 3, "states": [("Inputs", "Done"), ("CAD", "Done"), ("BOQ", "Approved"), ("Specs", "To do")]},
             "/p/FRESH": {"waiting": False, "done": 0, "states": [("Inputs", "To do")]}}
    monkeypatch.setattr(studio, "find_workflow_pages", lambda c, x, e, verify=None, **k: [{"path": p, "label": "T", "stages": 7, "fresh": True, **pages[p]} for p in (verify or []) if p in pages])
    s = studio.state(cid)
    s["workflow_target"] = "/p/NEW"                                                      # the newest, still waiting for its approval
    s["flow_urls"] = {"a": {"path": "/p/OLD", "writes": True, "at": 1}, "b": {"path": "/p/NEW", "writes": True, "at": 9}, "c": {"path": "/p/FRESH", "writes": True, "at": 5}}
    s["wf_resume"] = True
    res = studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert seen["ins"]["target"] == "/p/OLD" and s["workflow_target"] == "/p/OLD", seen
    assert any("Specs: To do" in t for t in said), "it tells which stages the chosen tender has"
    # when every tender still waits, it continues on the furthest one and says it is waiting
    pages["/p/OLD"].update(waiting=True, states=[("BOQ", "Awaiting approval")], done=2)
    s["wf_resume"] = True
    studio._exec_workflow(cid, {"entry": "AG"}, {"c": {"url": base}, "d": {}, "email": "a", "pw": "b"}, lambda m: None)
    assert any("still waiting for an approval" in t for t in said), said[-3:]


def test_stop_wakes_a_job_that_waits_for_an_answer():
    import studio
    import threading
    import time as _t
    cid = "stopwait-test"
    studio.CMDS[cid] = __import__("queue").Queue()
    got = {}
    t = threading.Thread(target=lambda: got.update(studio._wait(cid)), daemon=True)
    t.start()
    for _ in range(50):
        if cid in studio.WAITING:
            break
        _t.sleep(0.05)
    assert cid in studio.WAITING
    studio.CMDS[cid].put({"cmd": "stop"})
    t.join(3)
    assert got.get("cmd") == "stop" and cid not in studio.WAITING




def test_no_two_tests_share_an_id_also_in_a_suite_saved_before(tmp_path, monkeypatch):
    import collections
    import types
    import atlas as atlas_mod
    import manual
    import studio
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "http://x.test"}))
    get = lambda p, s: {"method": "GET", "path": p, "sample_path": p, "params": [], "statuses": [200], "screens": [s], "sources": [], "tag": ""}
    post = lambda p, s: {**get(p, s), "method": "POST", "body": {"types": ["application/json"], "fields": [{"name": "name", "type": "string", "required": True}]}}
    eps = [get("/api/boards", "Dashboard"), get("/api/one", "Dashboard detail"), post("/api/boards", "Dashboard"), post("/api/one", "Dashboard detail")]
    studio.save_json(tmp_path / "discovery.json", {"endpoints": eps, "screens": []})
    old = [f"TC-DAS-{i:03d}" for i in range(1, 6)]
    flow = lambda i, tc, area: {"id": i, "tc": tc, "type": "flow", "title": i, "area": area, "steps": []}
    suite = [{"id": "API-dashboard", "type": "api", "title": "a", "area": "Dashboard", "cases": list(old)}, {"id": "API-dashboard-detail", "type": "api", "title": "b", "area": "Dashboard detail", "cases": list(old)},
             {"id": "APIW-a", "type": "apiwrite", "title": "w", "area": "Dashboard", "endpoints": ["POST /api/boards"]}, {"id": "APIW-b", "type": "apiwrite", "title": "w", "area": "Dashboard detail", "endpoints": ["POST /api/one"]},
             flow("S1", "TC-DAS-001", "Dashboard"), flow("S2", "TC-RAS-001", "Rules and standards"), flow("NEG-S1", "NEW-TC-RAS-001", "Rules and standards"), flow("GAP-S1", "NEW-TC-RAS-001", "Rules and standards"),
             flow("EDGE-1", "TC-EDG-001", "Dashboard")]
    studio.save_json(tmp_path / "studio.json", {"msgs": [], "suite": suite, "brief": None, "run": {"state": "idle"}})
    man = manual.default()
    manual.set_approval(man, "TC-DAS-001", "approved")
    manual.save(tmp_path, man)
    cid = "ids-" + tmp_path.name
    rows = studio.structured(cid)
    assert [k for k, n in collections.Counter(r["id"] for r in rows).items() if n > 1] == []
    by = {i["id"]: i for i in studio.state(cid)["suite"]}
    assert by["API-dashboard"]["cases"] == old and by["API-dashboard-detail"]["cases"][0] == "TC-DAD-001" and by["S1"]["tc"] == "TC-DASH-001" and by["S2"]["tc"] == "TC-RAS-001"
    assert by["NEG-S1"]["tc"] == "NEW-TC-RAS-001" and by["GAP-S1"]["tc"] == "NEW-TC-RAS-002" and by["EDGE-1"]["tc"] == "TC-EDG-001"
    assert {r["item"] for r in rows if r["module"] == "Dashboard detail"} == {"API-dashboard-detail", "APIW-b"}
    assert next(r for r in rows if r["item"] == "S1")["approval"] == "approved", "what a person decided is not lost"
    before = [i.get("tc") for i in studio.state(cid)["suite"]]
    studio.save(cid)
    studio.ST.pop(cid)
    studio.ID_SEEN.pop(cid, None)
    assert [i.get("tc") for i in studio.state(cid)["suite"]] == before, "the ids stay what they are after a restart"


def test_a_helper_browser_never_asks_in_the_chat_it_hands_the_test_back():
    import pytest
    import core
    import flowrun
    import runner
    from playwright.sync_api import sync_playwright
    with pytest.raises(core.NeedsTester):
        runner._needs_tester("Clone with HTTPS url", False)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content("<button>Code</button>")
        hooks = {"ask_target": runner._needs_tester, "learned": {}}
        with pytest.raises(core.NeedsTester):                       # not a failed step: the whole test goes back to the main browser, which may ask
            flowrun.run_flow(pg, "about:blank", [{"do": "click", "target": "Something that is not there"}], hooks=hooks)
        b.close()


def test_the_category_of_a_test_case_is_the_kind_of_testing():
    import studio
    t = studio.testing_type
    assert t({"kind": "API check", "check": "FAST"}) == "Performance" and t({"kind": "API check", "check": "LEAK"}) == "Security"
    assert t({"kind": "API check", "check": "SHAPE"}) == "Regression" and t({"kind": "API check", "check": "LOAD"}) == "Load"
    assert t({"kind": "API check", "check": "NOTFOUND"}) == "Negative" and t({"kind": "API create/update", "check": "MISSING:name"}) == "Negative"
    assert t({"kind": "Browser scenario", "variant": "negative"}) == "Negative" and t({"kind": "Browser scenario"}) == "Functional"
    assert t({"kind": "Boundary value", "variant": "edge"}) == "Boundary" and t({"kind": "Cross-browser"}) == "Compatibility"
    assert t({"kind": "Privacy and compliance"}) == "Compliance" and t({"kind": "Agent test", "itype": "aisec"}) == "AI security"


def test_test_sheet_uses_simple_words():
    import studio
    assert studio.simple_actual("Passed", "Passed: every check of this group passed in the run of 2026-12-22 (that run did not keep what the site answered; the next run does)") == "As expected"
    assert studio.simple_actual("Passed", "7/7 steps ok") == "As expected"
    assert studio.simple_actual("Passed", "answered in 0.4 s with the fields items") == "As expected: answered in 0.4 s with the fields items"
    assert studio.simple_actual("Failed", "the page has no main heading") == "The page has no main heading"
    full = ["TC-1", "Team", "Team page opens", "Positive", "Functional", "P1", "Signed in", "none", "1. Open /team", "The list shows", "Failed: nothing loads", "Failed",
            "Atlas (automated)", "2026-12-22 12:09", "BUG-004", "", "Draft", "", "Automated"]
    assert studio.sheet_row(full) == ["TC-1", "Team", "Team page opens", "Before you start: Signed in\n1. Open /team", "The list shows", "P1", "Fail", "Nothing loads", "BUG-004", "2026-12-22"]


def test_test_sheet_text_has_no_code_words():
    import plainwords as P
    assert P.plain("Refuses a visitor who is not signed in: GET /api/v1/agents/architect/file (a sample for 36 addresses that give the same reply: /api/v1/agents/*/file)") == \
        "Refuses a visitor who is not signed in: the “agents › architect › file” data (one sample for 36 similar addresses)"
    assert P.plain("2. Send GET /api/activity?limit=40.") == "2. Ask the site for the “activity” data."
    assert P.plain("3. Look at the status code, the time and the reply.") == "3. Check that it answers, how fast it answers and what it sends back."
    assert P.plain("GET /api/activity answers real JSON with a JSON content type (the fields items, next_before).") == "The “activity” data sends data in the expected format."
    assert P.plain("As expected: HTTP 200 in 59 ms: fields unchanged; reply fields: rows") == "As expected: answered normally in 0.06 seconds: the same information as before"
    assert P.plain("HTTP 401 in 20 ms") == "Refused it in 0.02 seconds (code 401)"
    assert P.plain("Opens the Team page and shows the list") == "Opens the Team page and shows the list", "plain sentences are left alone"
