"""Auto-approve is off unless the tester turned it on for a TEST site; then, and only then, the gate's approve control is pressed and its confirmation read out."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import agentrun   # noqa: E402

GATE = """<html><body><nav><button id="top">Approve all (menu)</button></nav><h3>GATE A: Approve the design</h3><p>Check the quantities.</p>
<button id="rej">Reject</button><button id="ok" onclick="document.body.insertAdjacentHTML('beforeend','<div role=dialog><p>1 design check did not pass: CCTV</p><button id=cancel>Cancel</button><button id=conf onclick=&quot;window.signed=true&quot;>Confirm sign off</button></div>')">Sign off the design</button></body></html>"""


def test_the_gate_control_is_pressed_confirmed_and_what_it_warned_is_reported():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(GATE)
        ok, note = agentrun.approve_gate(pg)
        signed = pg.evaluate("() => !!window.signed")
        b.close()
    assert ok and signed, note
    assert "Sign off the design" in note and "1 design check did not pass" in note, note


def test_a_page_without_an_approve_button_is_not_pressed_at_all():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content("<html><body><h3>GATE A</h3><button>Reject</button><button>Cancel</button></body></html>")
        ok, note = agentrun.approve_gate(pg)
        b.close()
    assert not ok and "no approve button" in note


def test_auto_approve_is_off_by_default_and_works_only_on_a_marked_test_site(tmp_path, monkeypatch):
    import studio
    conn = {"id": "p1", "name": "P", "url": "https://tender.example.test", "email": "a@b.c"}
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: conn, save_conn=lambda c2, password="": conn.update(c2)))
    assert studio.approval_policy("p1") == {"on": False, "test_site": False, "active": False}
    conn["auto_approve"] = True
    assert not studio.approval_policy("p1")["active"], "turned on but the site is not marked as a test site: nothing is ever approved"
    conn["safe_hosts"] = ["tender.example.test"]
    assert studio.approval_policy("p1")["active"]
    conn["auto_approve"] = False
    assert not studio.approval_policy("p1")["active"]


def test_turning_it_on_marks_the_site_logs_it_and_turning_it_off_stops_it(tmp_path, monkeypatch):
    import studio
    conn = {"id": "p2", "name": "P", "url": "https://tender.example.test"}
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: conn, save_conn=lambda c2, password="": conn.update(c2)))
    monkeypatch.setattr(studio, "state", lambda cid: {"msgs": [], "suite": [], "run": {}})
    said = []
    monkeypatch.setattr(studio, "say", lambda cid, text="", kind="text", who="atlas", **d: said.append(text))
    studio.handle("p2", {"type": "action", "action": "autoapprove_on"}, quiet=True)
    assert studio.approval_policy("p2")["active"] and "tender.example.test" in conn["safe_hosts"]
    studio.handle("p2", {"type": "action", "action": "autoapprove_off"}, quiet=True)
    assert not studio.approval_policy("p2")["active"]
    log = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "auto_approve_on" in log and "auto_approve_off" in log and said
