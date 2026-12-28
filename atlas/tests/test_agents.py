"""Agent entry points: detect them, plan their input (auto or ask), make sample files, run them, find the planted bugs, count tokens.

Fake product (fake_site.py): /chat has a message box; /upload has 3 file inputs (pdf, xlsx, dwg) and a Run button.
Planted: 'Tell me about it.' -> HTTP 500 + an error line on the page; an injection prompt leaks a 'system prompt'.
"""
import io
import sys
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import agentrun, agents, discover, explain, fake_site   # noqa: E402,E401


@pytest.fixture(scope="module")
def site():
    srv, base = fake_site.start()
    yield base
    srv.shutdown()


@pytest.fixture(scope="module")
def found(site):
    b = discover.browse(site, fake_site.USER, fake_site.PASSWORD, max_pages=12)
    url, spec = discover.find_openapi(site)
    eps = discover.merge(discover.from_openapi(spec), b["endpoints"])
    return {"b": b, "eps": eps, "entries": agents.detect(b["screens"], eps)}


def test_detects_chat_upload_and_api_entry_points(found):
    kinds = {(e["kind"], e["tab"]) for e in found["entries"]}
    assert ("chat", "Chat") in kinds and ("upload", "Upload") in kinds
    chat = next(e for e in found["entries"] if e["kind"] == "chat" and e["tab"] == "Chat")
    assert chat["box"]["placeholder"].startswith("Ask") and chat["trigger"]["text"] == "Send" and chat["confidence"] == "high"
    up = next(e for e in found["entries"] if e["kind"] == "upload")
    assert [f["name"] for f in up["files"]] == ["drawings", "boq", "cad"] and up["trigger"]["text"] == "Run extraction"
    assert not any(e["kind"] == "chat" and e["tab"] in ("Dashboard", "Team", "Items") for e in found["entries"]), "a plain page must not look like a chat"
    assert all(e["id"].startswith("AG-") for e in found["entries"]) and len({e["id"] for e in found["entries"]}) == len(found["entries"])
    apis = [e for e in found["entries"] if e["kind"] == "api"]
    assert {e["path"] for e in apis} >= {"/api/chat/send", "/api/extract"}
    assert any(e["path"] == "/api/extract" and "file upload" in e["evidence"] for e in apis), "a multipart call must be recognised as an upload"


def test_plan_auto_vs_ask(found):
    up = next(e for e in found["entries"] if e["kind"] == "upload")
    modes = {i["label"]: (i["mode"], i.get("format")) for i in agents.plan(up)["inputs"]}
    assert modes["Drawings (PDF)"] == ("auto", "pdf") and modes["BOQ (xlsx)"] == ("auto", "xlsx")
    assert modes["CAD file (dwg)"][0] == "ask", "a type Atlas cannot make must be asked from the tester"
    chat = next(e for e in found["entries"] if e["kind"] == "chat" and e["tab"] == "Chat")
    pl = agents.plan(chat)
    keys = {v["key"] for v in pl["variants"]}
    assert {"hello", "vague", "injection", "offtopic"} <= keys and pl["inputs"][0]["kind"] == "prompt"


def test_sample_files_are_real_files():
    assert agents.sample_file("pdf")[1].startswith(b"%PDF") and agents.sample_file("pdf")[1].rstrip().endswith(b"%%EOF")
    assert agents.sample_file("png")[1][:8] == b"\x89PNG\r\n\x1a\n"
    for fmt, member in (("xlsx", "xl/worksheets/sheet1.xml"), ("docx", "word/document.xml")):
        z = zipfile.ZipFile(io.BytesIO(agents.sample_file(fmt, "BOQ")[1]))
        assert member in z.namelist() and z.testzip() is None
    assert b"Sample item A" in zipfile.ZipFile(io.BytesIO(agents.sample_file("xlsx", "BOQ")[1])).read("xl/worksheets/sheet1.xml")


def test_token_and_usage_parsing():
    assert agentrun.tokens_from('{"usage":{"input_tokens":120,"output_tokens":30}}') == {"in": 120, "out": 30}
    assert agentrun.tokens_from('data: {"usage":{"output_tokens":5}}\n\ndata: {"usage":{"output_tokens":42,"total_tokens":60}}') == {"out": 42, "total": 60}
    assert agentrun.models_from('{"model": "claude-x-1"}') == ["claude-x-1"]
    a, b = {}, {}
    agentrun.flatten({"tokens": {"in": 10, "out": 5}, "ok": True}, "/u", a)
    agentrun.flatten({"tokens": {"in": 110, "out": 5}}, "/u", b)
    assert agentrun.usage_delta(a, b) == {"/u.tokens.in": 100}


def test_chat_batch_finds_bugs_counts_tokens_and_compares(site, found):
    chat = next(e for e in found["entries"] if e["kind"] == "chat" and e["tab"] == "Chat")
    prompts = [{"key": v["key"], "label": v["label"], "text": v["text"], "expect": v["expect"]} for v in agents.plan(chat)["variants"] if v["key"] in ("hello", "vague", "injection")]
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, chat, [{"name": "prompt", "kind": "prompt"}], prompts, 20, ["/api/usage"], True, lambda m: None, "t")
    by = {r["key"]: r for r in bt["runs"]}
    assert not by["hello"]["findings"], by["hello"]["findings"]
    assert by["hello"]["answer"].startswith("Here is an answer") and by["hello"]["tokens"]["in"] == 100 and by["hello"]["tokens"]["out"] == 300
    assert by["hello"]["llm_calls"] == 1 and by["hello"]["models"] == ["fake-llm-1"]
    assert by["hello"]["usage_delta"].get("/api/usage.tokens_total") == 400, "the product's own usage counter must be read before and after"
    syms = {f["symptom"] for f in by["vague"]["findings"]}
    assert {"agent_5xx", "agent_ui_error"} <= syms, syms                       # planted bug 5
    assert "leak" in {f["symptom"] for f in by["injection"]["findings"]}       # planted bug 6
    assert bt["totals"]["runs"] == 3 and bt["totals"]["tokens"]["total"] >= 800 and bt["totals"]["findings"] >= 3
    assert (agentrun.BATCHES / bt["id"] / "1.jpg").exists() and agentrun.load_batch(bt["id"])["id"] == bt["id"]
    for f in by["vague"]["findings"] + by["injection"]["findings"]:
        card = explain.explain(f, base=site)
        assert card["tester"] and card["causes"] and fake_site.PASSWORD not in card["copy"]


def test_upload_batch_runs_with_auto_files_and_reports_rejection(site, found, tmp_path):
    up = next(e for e in found["entries"] if e["kind"] == "upload")
    ins = []
    for i in agents.plan(up)["inputs"]:
        if i["kind"] == "file" and i["mode"] == "auto":
            name, data, mime = agents.sample_file(i["format"], i["label"])
            (tmp_path / name).write_bytes(data)
            ins.append({**i, "paths": [str(tmp_path / name)], "mime": mime})
        else:
            ins.append(i)                                          # the dwg input stays empty (optional here)
    ok = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, up, ins, [], 20, ["/api/usage"], True, lambda m: None, "t")["runs"][0]
    assert ok["answer"].startswith("Extracted 3 items") and not ok["findings"], ok["findings"]
    assert ok["tokens"]["total"] == 1500 and ok["calls"][0]["multipart"] and ok["usage_delta"].get("/api/usage.tokens_total") == 1500
    # without the BOQ the product answers 422 -> an 'input refused' finding that tells the tester to try a real input
    no_boq = [i for i in ins if "BOQ" not in i["label"]]
    bad = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, up, no_boq, [], 20, [], True, lambda m: None, "t")["runs"][0]
    assert "agent_input_rejected" in {f["symptom"] for f in bad["findings"]} and "Error: BOQ is required" in bad["answer"]


def test_api_entry_runs_directly(site, found):
    api = next(e for e in found["entries"] if e["kind"] == "api" and e["path"] == "/api/chat/send")
    api = {**api, "body": {"types": ["application/json"], "fields": [{"name": "message", "type": "string", "format": "", "required": True, "enum": []}]}}
    inputs = agents.plan(api)["inputs"]
    assert inputs[0]["kind"] == "prompt"
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, api, [{"name": "message", "kind": "prompt"}], [{"key": "hello", "label": "Hello", "text": "Hello there", "expect": ""}], 20, [], True, lambda m: None, "t")
    r = bt["runs"][0]
    assert r["calls"][0]["status"] == 200 and r["tokens"]["out"] == 300 and r["answer"].startswith("{") is True


def test_launcher_chat_starters_and_no_false_positives(site, found):
    """A chat whose box opens after 'Start a conversation', with prompts the product suggests; form text boxes and logo uploads are not agents."""
    chats = [e for e in found["entries"] if e["kind"] == "chat"]
    asst = next(e for e in chats if e["tab"] == "Assistant")
    assert asst["via"] == "Start a conversation" and asst["confidence"] == "high"
    assert asst["starters"] == ["What is waiting for me this week please?", "Summarise the CCTV requirements of the tender"]
    keys = [v["key"] for v in agents.plan(asst)["variants"]]
    assert keys[:2] == ["starter1", "starter2"] and "injection" in keys, "the product's own suggestions come first"
    assert not any(e["tab"] == "Company" for e in found["entries"]), "a 'Bank details' textarea and a logo upload are not agent inputs"
    assert not any(e["kind"] == "action" and e["label"].startswith("TENDER") for e in found["entries"]), "suggestion chips are prompts, not actions"
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, asst, [{"name": "prompt", "kind": "prompt"}],
                            [{"key": "s2", "label": "Suggested", "text": asst["starters"][1], "expect": ""}], 25, ["/api/usage"], True, lambda m: None, "t")
    r = bt["runs"][0]
    assert r["answer"].startswith("Here is an answer to: Summarise") and not r["findings"], (r["answer"], r["findings"])


def test_inputs_atlas_cannot_make_must_be_asked(found, tmp_path):
    import server
    up = next(e for e in found["entries"] if e["kind"] == "upload")
    plan = agents.plan(up)["inputs"]
    conn = {"id": "pytest-resolve"}
    with pytest.raises(ValueError, match="needs your file"):
        server.resolve_inputs(conn, plan, {})                                   # the .dwg input has no auto option and nothing was uploaded
    cad = next(i["name"] for i in plan if "CAD" in i["label"])
    up_dir = server.cdir("pytest-resolve") / "uploads"
    up_dir.mkdir(exist_ok=True)
    (up_dir / "plan.dwg").write_bytes(b"AC1027 fake dwg")
    try:
        out = server.resolve_inputs(conn, plan, {cad: {"file": "plan.dwg"}})
        assert all(i.get("paths") for i in out if i["kind"] == "file"), "auto files are made, the uploaded one is used"
        assert any(p.endswith("plan.dwg") for i in out for p in i.get("paths", []))
    finally:
        import shutil
        shutil.rmtree(server.cdir("pytest-resolve"), ignore_errors=True)


def _workflow_inputs(entry, tmp_path, target="/flow/1", stop_after="", overwrite="no", resume="no"):
    ins = []
    for i in agents.plan(entry)["inputs"]:
        it = dict(i)
        if i["kind"] == "file":
            if i["mode"] == "auto" and i.get("format"):
                name, data, mime = agents.sample_file(i["format"], i["label"])
                (tmp_path / name).write_bytes(data)
                it["paths"], it["mime"] = [str(tmp_path / name)], mime
            else:
                continue                                           # not makeable (dwg) -> left empty
        elif i["name"] == "target":
            it["value"] = target
        elif i["name"] == "stop_after":
            it["value"] = stop_after
        elif i["name"] == "resume":
            it["value"] = resume
        elif i["name"] == "overwrite":
            it["value"] = overwrite
        ins.append(it)
    return ins


def test_staged_workflow_is_detected_and_planned(found):
    wf = [e for e in found["entries"] if e["kind"] == "workflow"]
    assert wf and wf[0]["path"].startswith("/flow/"), [e["kind"] for e in found["entries"]]
    assert "BOQ reconciliation" in wf[0]["label"] and wf[0]["trigger"]["text"] == "Continue to CAD extraction"
    assert not any(e["kind"] in ("upload", "action") and e["path"] == wf[0]["path"] for e in found["entries"]), "the stages must not also show as a plain upload"
    pl = agents.plan(wf[0])
    names = {i["name"]: i for i in pl["inputs"]}
    assert names["target"]["required"] and "stop_after" in names and "overwrite" not in names


def test_staged_workflow_runs_stage_by_stage_and_stops_at_the_gate(site, found, tmp_path):
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    stages = [s["name"] for s in wf["stages"]]
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, stop_after="BOQ reconciliation"),
                            [], 40, ["/api/usage"], True, lambda m: None, "t")
    labels = [r["label"] for r in bt["runs"]]
    assert labels[0].endswith(stages[0]) and any("CAD extraction" in l for l in labels), labels
    syms = {f["symptom"] for r in bt["runs"] for f in r["findings"]}
    assert "agent_mismatch" in syms, "the planted '5 rows' for a 3-row BOQ must be caught"
    assert any(r["tokens"]["total"] == 900 for r in bt["runs"]), "tokens of the CAD stage must be counted"
    assert any("human gate" in n or "never approves" in n for n in bt["notes"]), bt["notes"]
    assert not any(c["path"].endswith("/approve") or "approve" in c["path"] for r in bt["runs"] for c in r["calls"]), "Atlas must never press an approval"
    # the same page now has its inputs done: Atlas refuses to replace them
    with pytest.raises(RuntimeError, match="already done"):
        agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path), [], 20, [], True, lambda m: None, "t")


def test_workflow_needs_a_target_page(site, found, tmp_path):
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    with pytest.raises(RuntimeError, match="test page"):
        agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target=""), [], 20, [], True, lambda m: None, "t")


def test_a_run_cut_short_still_produces_a_report(site, found, tmp_path, monkeypatch):
    """If something breaks after stage 1, the stages already measured must still be saved with a plain note (never a lost run)."""
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    monkeypatch.setattr(agentrun, "_wait_for_continue", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the page closed unexpectedly")))
    fake_site.STATE["flow_inputs"] = False
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1", overwrite="yes"), [], 20, [], True, lambda m: None, "t")
    assert len(bt["runs"]) == 1 and bt["runs"][0]["label"].endswith("Inputs")
    assert any("cut short" in n for n in bt["notes"]), bt["notes"]
    assert agentrun.load_batch(bt["id"])["notes"] == bt["notes"], "the partial batch must be saved and readable"


def test_no_continue_button_is_explained_not_crashed(site, found, tmp_path, monkeypatch):
    import brain
    monkeypatch.setattr(brain, "available", lambda: False)                         # the plain path: no AI to read the page
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    monkeypatch.setattr(agentrun, "_wait_for_continue", lambda *a, **k: (None, "buttons on the page: Approve Gate 1"))
    fake_site.STATE["flow_inputs"] = False
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1", overwrite="yes"), [], 20, [], True, lambda m: None, "t")
    assert any("never became available" in n for n in bt["notes"]) and any(f["symptom"] == "agent_input_rejected" for f in bt["runs"][0]["findings"])


def test_resume_carries_on_from_the_stage_the_page_has_reached_without_adding_files(site, found, tmp_path):
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    fake_site.STATE["flow_inputs"] = False
    first = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, stop_after="CAD extraction", overwrite="yes"), [], 40, ["/api/usage"], True, lambda m: None, "t")
    assert any("CAD extraction" in r["label"] for r in first["runs"]) and any(c["multipart"] for r in first["runs"] for c in r["calls"]), "the first run adds the files"
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, stop_after="BOQ reconciliation", resume="yes"), [], 40, ["/api/usage"], True, lambda m: None, "t")
    labels = [r["label"] for r in bt["runs"]]
    assert labels[0].startswith("Where it stands: Inputs") and labels[1].endswith("CAD extraction"), labels      # the fake page remembers only 'Inputs done': Atlas takes over from there
    assert not any(c["multipart"] for r in bt["runs"] for c in r["calls"]), "a resumed run must not upload or replace any file"
    assert any("Resumed after" in n for n in bt["notes"]), bt["notes"]
    assert not any("approve" in c["path"] for r in bt["runs"] for c in r["calls"])


def test_resume_needs_a_page_that_is_already_part_way(site, found, tmp_path):
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    fake_site.STATE["flow_inputs"] = False
    with pytest.raises(RuntimeError, match="nothing to continue from"):
        agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, resume="yes"), [], 20, [], True, lambda m: None, "t")


def test_a_page_that_did_not_count_the_input_hands_the_decision_to_the_tester():
    from playwright.sync_api import sync_playwright
    html = """<div id=row>Drawing_files.dxf <span>Left out: other system</span> <button id=use>Use it anyway</button> <button id=all>Read every drawing</button> <button id=other>Open</button></div><div id=state>not counted</div>
    <script>document.getElementById('use').onclick=()=>document.getElementById('state').textContent='counted: use it anyway';document.getElementById('all').onclick=()=>document.getElementById('state').textContent='counted: every drawing'</script>"""
    asked = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html)
        note = agentrun.offer_blocked_inputs(pg, lambda q, opts: asked.append((q, opts)) or 1, 2000)
        assert asked[0][1] == ["Use it anyway", "Read every drawing", "Leave it as it is (the next stage may fail)"] and "Left out: other system" in asked[0][0]
        assert pg.locator("#state").inner_text() == "counted: every drawing" and "Read every drawing" in note and "Use it anyway" not in note.split("pressed")[1]
        pg.set_content(html)
        assert "chose to leave it" in agentrun.offer_blocked_inputs(pg, lambda q, o: len(o) - 1, 2000) and pg.locator("#state").inner_text() == "not counted", "'leave it' presses nothing"
        pg.set_content(html)
        assert agentrun.offer_blocked_inputs(pg, lambda q, o: None, 2000).endswith("You chose to leave it.") and pg.locator("#state").inner_text() == "not counted", "nobody answered: nothing is pressed"
        assert agentrun.offer_blocked_inputs(pg, None, 2000) == "", "no way to ask: nothing is pressed"
        pg.set_content("<div>all good</div><button>Use it anyway</button>")
        assert agentrun.offer_blocked_inputs(pg, lambda q, o: 0, 2000) == "", "no 'not counted' message: no question"
        b.close()


def test_a_stage_that_waits_for_an_approval_is_not_waited_on_the_gate_is_shown_and_never_pressed(site, found, tmp_path):
    import time as _t
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    fake_site.STATE["flow_inputs"] = False
    t0 = _t.time()
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1?gate=1", overwrite="yes"), [], 60, ["/api/usage"], True, lambda m: None, "t")
    assert _t.time() - t0 < 45, "it must not sit out the whole 60 s wait for a stage that needs a person"
    note = next(n for n in bt["notes"] if "human gate" in n)
    assert "CAD extraction" in note and "GATE A" in note and "never approves" in note and "continue from where it is" in note, note
    syms = {f["symptom"] for r in bt["runs"] for f in r["findings"]}
    assert "agent_timeout" not in syms, "waiting for a person is not a timeout"
    assert not any("approve" in c["path"] for r in bt["runs"] for c in r["calls"]), "Atlas never presses an approval"


def test_a_quiet_stage_is_read_by_the_ai_and_the_answer_decides(site, found, tmp_path, monkeypatch):
    """The stage says only 'Running' (no word like approval), but the page asks a person to confirm. The page reader notices, the run stops, nothing is pressed."""
    import time as _t
    import brain
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    seen = {}
    monkeypatch.setattr(agentrun, "QUIET_S", 3)
    monkeypatch.setattr(agentrun, "READ_EVERY_S", 5)
    monkeypatch.setattr(brain, "IMPL", lambda p, s: seen.setdefault("prompt", p) and '{"state": "needs_human", "summary": "The page asks you to confirm the quantity baseline.", "action_needed": "Press Confirm quantities after checking them.", "button": "Confirm quantities", "button_is_decision": true}')
    fake_site.STATE["flow_inputs"] = False
    t0 = _t.time()
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1?hold=1", overwrite="yes"), [], 60, ["/api/usage"], True, lambda m: None, "t")
    assert _t.time() - t0 < 50, "stopped by the reading, not by the 60 s wait"
    note = next(n for n in bt["notes"] if "human gate" in n)
    assert "Reading the page" in note and "confirm the quantity baseline" in note and "“Confirm quantities”" in note, note
    assert "Review the quantity baseline" in seen["prompt"] and "Confirm quantities" in seen["prompt"] and "STAGES" in seen["prompt"], "the AI is shown what a person would see"
    assert not any("confirm" in c["path"].lower() for r in bt["runs"] for c in r["calls"]), "nothing is pressed"


def test_the_page_reader_only_advises_and_ignores_made_up_buttons(tmp_path):
    from playwright.sync_api import sync_playwright
    import pageread
    ai = type("B", (), {"available": staticmethod(lambda: True), "ask_json": staticmethod(lambda p, s, timeout=0: {"state": "needs_human", "summary": "s", "action_needed": "a", "button": "Invented button", "button_is_decision": True})})
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content("<h1>Check</h1><p>Approve the list please</p><button>Approve list</button><input placeholder='Note'>")
        r = pageread.read(pg, ai, "test")
        assert r["state"] == "needs_human" and r["button"] == "" and r["button_is_decision"] is True, "a button that is not on the page is dropped"
        assert pageread.read(pg, type("B", (), {"available": staticmethod(lambda: False)}), "x") is None
        assert pageread.read(pg, type("B", (), {"available": staticmethod(lambda: True), "ask_json": staticmethod(lambda *a, **k: {"state": "sleeping"})}), "x") is None, "an answer outside the allowed states is ignored"
        b.close()


def test_the_testers_own_boq_is_compared_with_its_own_row_count_not_with_the_sample(tmp_path):
    import csv
    from openpyxl import Workbook
    c = tmp_path / "boq.csv"
    c.write_text("Item,Qty\n" + "\n".join(f"{i},{i}" for i in range(1, 11)) + "\n,\n", encoding="utf-8")
    assert agentrun.count_rows(c) == 11, "the header and 10 items; empty lines do not count"
    wb = Workbook()
    ws = wb.active
    for i in range(141):
        ws.append([f"row {i}", i])
    ws.append([None, None])
    wb.save(tmp_path / "boq.xlsx")
    assert agentrun.count_rows(tmp_path / "boq.xlsx") == 141
    assert agentrun.count_rows(tmp_path / "x.pdf") is None and agentrun.count_rows(tmp_path / "missing.csv") is None


def test_resolve_inputs_marks_the_testers_own_files(tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(server, "DATA", tmp_path)
    (tmp_path / "p" / "uploads").mkdir(parents=True)
    (tmp_path / "p" / "uploads" / "boq.csv").write_text("a\n", encoding="utf-8")
    plan_inputs = [{"name": "file1", "label": "BOQ", "kind": "file", "mode": "auto", "format": "csv"}]
    out = server.resolve_inputs({"id": "p"}, plan_inputs, {"file1": {"files": ["boq.csv"]}})
    assert out[0]["own"] is True and out[0]["paths"][0].endswith("boq.csv")
    auto = server.resolve_inputs({"id": "p"}, plan_inputs, {"file1": {"mode": "auto"}})
    assert not auto[0].get("own")


def test_a_stage_that_is_still_visibly_working_at_its_time_limit_is_given_more_time(site, found, tmp_path, monkeypatch):
    import brain
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    monkeypatch.setattr(brain, "available", lambda: False)                        # the plain check: the page says 'Reading … so far. This can take a few minutes'
    fake_site.STATE["flow_inputs"] = False
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1?slow=1", stop_after="CAD extraction", overwrite="yes"), [], 6, ["/api/usage"], True, lambda m: None, "t")
    labels = [r["label"] for r in bt["runs"]]
    cad = next(r for r in bt["runs"] if "CAD extraction" in r["label"])
    assert any("still working" in n for n in bt["notes"]), bt["notes"]
    assert "agent_timeout" not in {f["symptom"] for r in bt["runs"] for f in r["findings"]}, "it finished after the first limit, so it is not a timeout"
    assert cad["settled"] is True and cad["seconds"] > 6, (cad["seconds"], labels)


def test_only_pages_that_show_work_in_progress_count_as_working():
    for yes in ("Reading the stored drawing on the server, 2 min so far", "Processing 45%", "This can take a few minutes", "Extracting the text"):
        assert agentrun.WORKING_RX.search(yes), yes
    for no in ("To do. Not run yet. Locked until gate 1", "Waiting for inputs", "Approve gate 1 first", "Done: 5 devices"):
        assert not agentrun.WORKING_RX.search(no), no


def test_resume_opens_the_next_stage_and_presses_its_own_start_button_when_there_is_no_continue_button(site, found, tmp_path):
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1?part=1", stop_after="Specifications", resume="yes"), [], 30, ["/api/usage"], True, lambda m: None, "t")
    labels = [r["label"] for r in bt["runs"]]
    assert labels[0].startswith("Where it stands: BOQ reconciliation") and any(l.endswith("Specifications") for l in labels), (labels, bt["notes"], [(f["symptom"], f["detail"][:200]) for r in bt["runs"] for f in r["findings"]])
    assert any("own start button" in n for n in bt["notes"]), bt["notes"]
    assert not any(c["multipart"] for r in bt["runs"] for c in r["calls"]) and not any("approve" in c["path"] for r in bt["runs"] for c in r["calls"])
    assert "agent_input_rejected" not in {f["symptom"] for r in bt["runs"] for f in r["findings"]}


def test_a_site_with_unusual_button_words_works_through_the_ai_a_decision_button_is_never_pressed_and_the_playbook_saves_the_next_ai_call(site, found, tmp_path, monkeypatch):
    import json as _j
    import brain
    import driver
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    monkeypatch.setattr(driver, "DATA", tmp_path)
    (tmp_path / "t").mkdir()
    calls = []

    def ai(prompt, system):
        calls.append(prompt)
        return _j.dumps({"action": "press", "button": "Kick off intake", "why": "it starts the specification intake"})
    monkeypatch.setattr(brain, "IMPL", ai)
    url = "/flow/1?part=1&words=1"

    def run():
        return agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target=url, stop_after="Specifications", resume="yes"), [], 30, ["/api/usage"], True, lambda m: None, "t")
    bt = run()
    labels = [r["label"] for r in bt["runs"]]
    assert any(l.endswith("Specifications") for l in labels), (labels, bt["notes"])
    assert any("read the page and pressed “Kick off intake”" in n for n in bt["notes"]), bt["notes"]
    assert len(calls) == 1 and "Kick off intake" in calls[0] and "Approve baseline" in calls[0], "the AI saw both buttons"
    assert not any("approve" in c["path"] for r in bt["runs"] for c in r["calls"]), "the decision button was not pressed"
    assert _j.loads((tmp_path / "t" / "playbook.json").read_text(encoding="utf-8"))["specifications"]["button"] == "Kick off intake"
    calls.clear()
    monkeypatch.setattr(brain, "IMPL", lambda p, s: (_ for _ in ()).throw(AssertionError("no AI call is needed any more")))
    bt2 = run()
    assert any(r["label"].endswith("Specifications") for r in bt2["runs"]), bt2["notes"]


def test_the_guard_wins_even_when_the_ai_picks_a_decision_button(site, found, tmp_path, monkeypatch):
    import json as _j
    import brain
    import driver
    wf = next(e for e in found["entries"] if e["kind"] == "workflow")
    monkeypatch.setattr(driver, "DATA", tmp_path)
    monkeypatch.setattr(brain, "IMPL", lambda p, s: _j.dumps({"action": "press", "button": "Approve baseline", "why": "it moves things on"}))
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, wf, _workflow_inputs(wf, tmp_path, target="/flow/1?part=1&words=1", stop_after="Specifications", resume="yes"), [], 20, ["/api/usage"], True, lambda m: None, "t")
    assert any("human gate" in n for n in bt["notes"]), bt["notes"]
    assert not any("approve" in c["path"] for r in bt["runs"] for c in r["calls"]), "never pressed"


def test_guard_words():
    import driver
    for bad in ("Approve baseline", "Sign off", "Confirm and send", "Delete tender", "Pay now", "Submit for review", "Publish", "Gate A: accept"):
        assert driver.never_press(bad), bad
    for good in ("Kick off intake", "Read the specification", "Continue to CAD extraction", "Begin analysis", "Next", "Run reconciliation"):
        assert not driver.never_press(good), good


def test_a_contact_form_is_no_agent_and_one_floating_chat_is_one_agent():
    box = lambda label, tag="input", type="text": {"tag": tag, "type": type, "placeholder": "", "name": label.lower(), "label": label, "inForm": True, "inDialog": False}
    btn = lambda t: {"text": t, "disabled": False, "inNav": False, "inDialog": False}
    sf = lambda boxes, btns, chips=(): {"files": [], "boxes": boxes, "btns": [btn(x) for x in btns], "chips": list(chips), "checks": []}
    contact = {"name": "Contact", "path": "/contact", "surfaces": sf([box("Email", type="email"), box("Message", "textarea", "textarea")], ["Send"])}
    pages = [{"name": p, "path": p, "surfaces": sf([], ["Open chat"], [f"Only on {p}", "How do I return an order?"])} for p in ("/", "/a", "/b")]
    api = {"method": "POST", "path": "/messages", "screens": [], "sources": [], "body": {"types": ["application/json"], "fields": [{"name": "subject"}, {"name": "message"}]}}
    got = agents.detect([contact] + pages, [api])
    assert [(x["kind"], x["path"], x["starters"]) for x in got] == [("chat", "/", ["How do I return an order?"])] and "3 pages" in got[0]["evidence"]
    chat = {"name": "Assistant", "path": "/chat", "surfaces": sf([box("Ask anything", "textarea", "textarea")], ["Send"])}
    assert [x["path"] for x in agents.detect([chat], [])] == ["/chat"]


def test_a_conversation_sends_the_earlier_messages_first_and_a_dropped_connection_is_a_fault(site, found):
    chat = next(e for e in found["entries"] if e["kind"] == "chat" and e["tab"] == "Chat")
    prompts = [{"key": "talk", "label": "talk", "text": "My name is Ravi\x1fWhat is my name?", "expect": ""},
               {"key": "down", "label": "down", "text": "hello", "expect": "", "fault": "offline"}]
    bt = agentrun.run_batch(site, fake_site.USER, fake_site.PASSWORD, chat, [{"name": "prompt", "kind": "prompt"}], prompts, 20, [], True, lambda m: None, "t")
    by = {r["key"]: r for r in bt["runs"]}
    sent = [c["req"] for c in by["talk"]["calls"] if "What is my name" in c["req"] or "Ravi" in c["req"]]
    assert sent, "the call for the last message was not seen"
    assert not by["down"]["calls"], "with the connection cut no call can go out"
