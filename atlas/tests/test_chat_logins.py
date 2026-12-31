"""Logins typed in the chat are saved (never kept in the chat), and a typed "2" or "skip it" answers the question a run waits at."""
import queue
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import studio     # noqa: E402
import chatflow   # noqa: E402


def test_logins_in_text_reads_tables_and_lines():
    table = "Role\tID\tPassword\nManager\tmanager@example.com\tMgr@2024\nTech Lead\ttechlead@example.com\tLead#99"
    assert chatflow.logins_in_text(table) == [("Manager", "manager@example.com", "Mgr@2024"), ("Tech Lead", "techlead@example.com", "Lead#99")]
    assert chatflow.logins_in_text("Auditor: auditor@example.com password: secretword") == [("Auditor", "auditor@example.com", "secretword")]
    assert chatflow.logins_in_text("dev@example.com Dev123!") == [("", "dev@example.com", "Dev123!")]
    for sentence in ("write to a@b.com today", "u login with pdlc@yopmail.com and start", "my mail is a@b.com"):
        assert chatflow.logins_in_text(sentence) == [], sentence


def _project(tmp_path, monkeypatch):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test", "email": "main@x.test"},
                                       creds=lambda c: ("main@x.test", "pw"))
    saved = []
    monkeypatch.setattr(studio, "vault_save", lambda c, e: saved.append(e) or e)
    return cid, saved


def test_pasted_logins_are_saved_and_not_kept_in_the_chat(tmp_path, monkeypatch):
    cid, saved = _project(tmp_path, monkeypatch)
    chatflow.handle(cid, {"type": "text", "text": "Manager\tmanager@example.com\tMgr@2024\nDeveloper\tdeveloper@example.com\tDev@2024"})
    assert [e["username"] for e in saved] == ["manager@example.com", "developer@example.com"] and saved[0]["secret"] == "Mgr@2024"
    chat = " ".join(m.get("text", "") for m in studio.state(cid)["msgs"])
    assert "Mgr@2024" not in chat and "Dev@2024" not in chat and "manager@example.com" in chat


def test_a_waiting_login_form_takes_the_first_pasted_login(tmp_path, monkeypatch):
    cid, saved = _project(tmp_path, monkeypatch)
    q = queue.Queue()
    monkeypatch.setitem(studio.CMDS, cid, q)
    studio.WAITING.add(cid)
    try:
        studio.say(cid, "Give me a login for “Another role”.", "form", name="role_login_run", fields=[{"name": "role", "label": "Role", "value": "Another role"}])
        chatflow.handle(cid, {"type": "text", "text": "Manager\tmanager@example.com\tMgr@2024\nAuditor\tauditor@example.com\tAud@2024"})
    finally:
        studio.WAITING.discard(cid)
    cmd = q.get_nowait()
    assert cmd["cmd"] == "role_login" and cmd["values"]["email"] == "manager@example.com" and cmd["values"]["password"] == "Mgr@2024"
    assert [e["username"] for e in saved] == ["auditor@example.com"], "the run saves the first one itself"


def test_typed_number_or_skip_answers_the_waiting_question(tmp_path, monkeypatch):
    cid, _ = _project(tmp_path, monkeypatch)
    q = queue.Queue()
    monkeypatch.setitem(studio.CMDS, cid, q)
    monkeypatch.setattr(studio, "live", lambda c: True)
    studio.WAITING.add(cid)
    try:
        studio.say(cid, "I cannot find “New workspace”", "card", buttons=[studio.btn("Tell me what it is called", "opt_0"), studio.btn("Skip it and report a problem", "opt_1")])
        assert chatflow.answer_waiting(cid, "2") and q.get_nowait() == {"cmd": "opt_1"}
        assert chatflow.answer_waiting(cid, "it is an issue, remove it") and q.get_nowait() == {"cmd": "opt_1"}
        assert not chatflow.answer_waiting(cid, "what is the status?")
        studio.say(cid, "What is the button called on the page?", "form", name="answer", fields=[{"name": "value"}])
        assert chatflow.answer_waiting(cid, "skip it") and q.get_nowait() == {"cmd": "answer", "value": "", "opener": ""}
    finally:
        studio.WAITING.discard(cid)


def test_a_missing_button_never_stops_the_run_and_is_asked_once_at_the_end(tmp_path, monkeypatch):
    import checks
    cid, _ = _project(tmp_path, monkeypatch)
    s = studio.state(cid)
    s["run"] = {"state": "running", "idx": 1}
    monkeypatch.setitem(studio.CTL, cid, {"ids": ["S1", "S2"]})
    asked = []
    monkeypatch.setattr(studio, "choose", lambda *a, **k: asked.append(a) or 1)
    hooks = checks._hooks(cid)
    assert hooks["ask_target"]("New Relic", False) is None and hooks["ask_target"]("New Relic", False) is None
    assert not asked and s["run"]["unfound"] == [{"label": "New Relic", "field": False, "item": "S2"}]
    studio.say(cid, "1 button could not be found", "form", name="teach_names", fields=[{"name": "n0"}], unfound=s["run"]["unfound"])
    chatflow.handle(cid, {"type": "form", "name": "teach_names", "values": {"n0": "NewRelic connector"}})
    assert studio.load_json(tmp_path / "learned.json", {}) == {"New Relic": "NewRelic connector"}
    assert any(b.get("ids") == ["S2"] for m in s["msgs"] for b in m.get("buttons") or [])


def test_a_status_text_is_not_an_approval_button():
    import flowrun
    assert flowrun.GATE.search("Approve") and flowrun.GATE.search("Sign off")
    assert not flowrun.GATE.search("Statement of work · SOW not approved") and not flowrun.GATE.search("Approved")
