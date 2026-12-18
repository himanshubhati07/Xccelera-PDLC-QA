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
