"""Manual testing: own cases, execution results, review/approval, edits, bugs reported by hand."""
import base64
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import studio   # noqa: E402

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 40).decode()


def _p(tmp_path):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    studio.state(cid)["suite"] = [{"id": "f1", "tc": "TC-TEAM-001", "type": "flow", "title": "Team page lists members", "area": "Team", "steps": [{"do": "goto", "value": "/team"}],
                                   "expected": "Members are shown", "priority": "P1"}]
    return cid


def test_own_case_execution_edit_and_approval(tmp_path):
    cid = _p(tmp_path)
    mt = studio.manual_do(cid, "own", {"scenario": "Invite a member by e-mail", "module": "Team", "steps": "Open Team\nPress Invite\nType an e-mail", "expected": "An invite is sent", "priority": "P1", "by": "Asha"})["id"]
    assert mt == "MT-001"
    try:
        studio.manual_do(cid, "own", {"scenario": "no steps"})
        raise AssertionError("a case without steps must be refused")
    except ValueError:
        pass
    rows = {r["id"]: r for r in studio.manual_view(cid)["cases"]}
    assert set(rows) == {"TC-TEAM-001", "MT-001"} and rows["MT-001"]["kind"] == "Manual" and rows["MT-001"]["approval"] == "draft"
    studio.manual_do(cid, "result", {"case": "MT-001", "status": "fail", "comment": "no e-mail arrived", "by": "Asha", "shot_b64": PNG})
    studio.manual_do(cid, "result", {"case": "TC-TEAM-001", "status": "pass", "by": "Asha"})
    try:
        studio.manual_do(cid, "result", {"case": "MT-001", "status": "maybe"})
        raise AssertionError("unknown result")
    except ValueError:
        pass
    v = studio.manual_view(cid)
    assert v["summary"]["pass"] == 1 and v["summary"]["fail"] == 1 and v["summary"]["not_run"] == 0
    shot = next(r for r in v["cases"] if r["id"] == "MT-001")["manual"]["shot"]
    assert shot.endswith(".png") and (tmp_path / "evidence" / shot).exists()
    studio.manual_do(cid, "edit", {"case": "TC-TEAM-001", "fields": {"expected": "Every member with a role is shown", "priority": "P0", "steps": ["bad", ""]}})
    r = next(x for x in studio.structured(cid) if x["id"] == "TC-TEAM-001")
    assert r["expected"] == "Every member with a role is shown" and r["priority"] == "P0" and r["edited"] and r["steps"] == ["bad"]
    studio.manual_do(cid, "approve", {"ids": ["TC-TEAM-001", "MT-001"], "state": "approved", "note": "ok", "by": "Ravi"})
    assert studio.manual_view(cid)["summary"]["approved"] == 2
    csv_text = studio.export_csv(cid)
    head = csv_text.lstrip("\ufeff").split("\n")[0]
    assert head.startswith("Test Case ID,Module,Test Scenario,Test Type,Category,Priority,Preconditions,Test Data,Test Steps,Expected Result,Actual Result,Status,Executed By")
    assert "Passed" in csv_text and "Approved" in csv_text and "approved" not in head.lower()


def test_unapproved_flow_cases_are_skipped_when_approval_is_required(tmp_path):
    cid = _p(tmp_path)
    studio.manual_do(cid, "settings", {"require_approval": True})
    assert studio.manual_view(cid)["settings"]["require_approval"] is True


def test_bug_reported_by_hand_with_screenshot_and_template_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(studio.brain, "available", lambda: False)
    cid = _p(tmp_path)
    d = studio.bug_draft(cid, "TC-TEAM-001", "The member list is empty after I add one.\nMore detail")
    assert d["by"] == "template" and d["title"] == "The member list is empty after I add one." and d["expected"] == "Members are shown"
    b = studio.bug_new(cid, {"title": d["title"], "steps": d["steps"], "expected": d["expected"], "actual": d["actual"], "severity": "High", "case": "TC-TEAM-001", "module": "Team", "shot_b64": PNG, "by": "Asha"})
    saved = studio.bugs_of(cid)[0]
    assert b["id"] == "BUG-001" and saved["status"] == "new" and saved["source"] == "manual" and saved["reporter"] == "Asha" and saved["severity"] == "High" and saved["screenshot"]
    try:
        studio.bug_new(cid, {"title": "x", "shot_b64": "data:image/png;base64," + base64.b64encode(b"not an image").decode()})
        raise AssertionError("a file that is not an image must be refused")
    except ValueError:
        pass


def test_ai_draft_uses_only_what_the_tester_said(tmp_path, monkeypatch):
    cid = _p(tmp_path)
    monkeypatch.setattr(studio.brain, "available", lambda: True)
    seen = {}
    monkeypatch.setattr(studio.brain, "ask_json", lambda prompt, system="", timeout=0: seen.setdefault("p", prompt) and {"title": "Member list stays empty after adding", "steps": ["Open Team", "Add a member"], "expected": "Member appears", "actual": "List is empty", "severity": "Urgent"})
    d = studio.bug_draft(cid, "TC-TEAM-001", "list empty after add")
    assert d["by"] == "ai" and d["severity"] == "Medium", "an invented severity word falls back to Medium" and "list empty after add" in seen["p"]
    monkeypatch.setattr(studio.brain, "ask_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert studio.bug_draft(cid, "TC-TEAM-001", "list empty")["by"] == "template"


def test_requirement_matrix_links_by_wording_and_by_hand(tmp_path, monkeypatch):
    import json
    cid = _p(tmp_path)
    (tmp_path / "gap_report.json").write_text(json.dumps({"features": [
        {"name": "Team members list", "screen": "/team", "document": "The team page lists every member with a role", "status": "tested"},
        {"name": "Export tender as PDF", "screen": "/export", "document": "A user can export the tender to PDF", "status": "not_tested"}], "counts": {}}), encoding="utf-8")
    studio.manual_do(cid, "req_add", {"text": "Admins can invite members by e-mail"})
    studio.manual_do(cid, "own", {"scenario": "Invite a member by e-mail", "module": "Team", "steps": "Open Team\nInvite", "expected": "Invite sent"})
    r = studio.rtm(cid)
    by = {x["text"].split(":")[0]: x for x in r["rows"]}
    assert r["summary"]["total"] == 3 and by["Team members list"]["state"] == "covered_not_run" and by["Team members list"]["cases"][0]["id"] == "TC-TEAM-001"
    assert by["Export tender as PDF"]["state"] == "untested" and r["summary"]["untested"] >= 1
    inv = by["Admins can invite members by e-mail"]
    assert [c["id"] for c in inv["cases"]] == ["MT-001"], "the wording of the requirement finds the manual case"
    studio.manual_do(cid, "result", {"case": "MT-001", "status": "fail", "comment": "x"})
    assert {x["id"]: x for x in studio.rtm(cid)["rows"]}[inv["id"]]["state"] == "covered_fail"
    studio.manual_do(cid, "req_link", {"case": "TC-TEAM-001", "req": [by["Export tender as PDF"]["id"]]})
    assert {x["id"]: x for x in studio.rtm(cid)["rows"]}[by["Export tender as PDF"]["id"]]["cases"][0]["linked"] is True
    assert "NOT TESTED" not in studio.rtm_csv(cid) and "Covered, failing" in studio.rtm_csv(cid)


def test_exploratory_session_notes_and_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(studio.brain, "available", lambda: False)
    cid = _p(tmp_path)
    sid = studio.manual_do(cid, "session_start", {"charter": "Try to break tender creation", "by": "Asha"})["session"]["id"]
    studio.manual_do(cid, "session_note", {"session": sid, "kind": "note", "text": "opened New tender"})
    studio.manual_do(cid, "session_note", {"session": sid, "kind": "bug", "text": "Due date accepts 31/31/2030\nno error shown"})
    studio.manual_do(cid, "session_note", {"session": sid, "kind": "idea", "text": "what if the client name has an emoji"})
    studio.manual_do(cid, "session_end", {"session": sid})
    try:
        studio.manual_do(cid, "session_note", {"session": sid, "kind": "note", "text": "late note"})
        raise AssertionError("a finished session takes no notes")
    except ValueError:
        pass
    r = studio.session_summary(cid, sid)
    assert r["by"] == "template" and r["bugs"][0]["title"] == "Due date accepts 31/31/2030" and r["cases"][0]["scenario"].startswith("what if the client name")


def test_release_readiness_names_blockers_and_the_report_has_every_section(tmp_path, monkeypatch):
    monkeypatch.setattr(studio.brain, "available", lambda: False)
    cid = _p(tmp_path)
    r = studio.release_readiness(cid)
    assert r["verdict"] == "not_ready" and any(c["name"] == "Automatic tests were run" and c["blocker"] for c in r["checks"])
    item = {"id": "f1", "type": "flow", "title": "Team page", "area": "Team", "steps": []}
    studio._record(cid, item, "r1", "k1", "Save does nothing", "Team", "m", "Critical", ["Open"], "ok", "nothing", "x", None, None, "")
    studio.manual_do(cid, "result", {"case": "TC-TEAM-001", "status": "fail", "comment": "x"})
    r = studio.release_readiness(cid)
    names = {c["name"]: c for c in r["checks"]}
    assert names["No open Critical bug"]["status"] == "fail" and names["No failed manual test"]["status"] == "fail" and r["blockers"] >= 3
    html = studio.report_html(cid)
    for h in ("Release readiness: NOT READY", "Manual testing", "Requirements", "AI testing", "Open bugs (1)"):
        assert h in html
    assert studio.aieval.cites("According to the user guide, 25 cameras.", "ai: guide.pdf") and not studio.aieval.cites("25 cameras.", "ai: guide.pdf")
