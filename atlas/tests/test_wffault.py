"""Staged workflows: the human-approval check is real, and a broken file at the first stage must be caught, not passed on."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import studio       # noqa: E402,F401  (studio first: suitebuild imports it)
import aieval as ev  # noqa: E402
import compreport   # noqa: E402
import suitebuild   # noqa: E402
import wfchecks     # noqa: E402

NAMES = ["Inputs", "CAD extraction", "Engineer review", "Quotation"]


def run(label, n):
    return {"label": f"{n}. {label}", "answer": "done", "calls": [1], "findings": [], "started": n}


def check7(bt):
    return next(r for r in ev.workflow_validation(bt, NAMES) if r["n"] == 7)


def test_the_approval_check_fails_when_the_workflow_walks_past_an_approval():
    allrun = {"runs": [run(x, i) for i, x in enumerate(NAMES, 1)], "notes": []}
    r = check7(allrun)
    assert r["status"] == "fail" and "Engineer review" in r["detail"]
    stopped = {"runs": [run(x, i) for i, x in enumerate(NAMES[:2], 1)], "notes": ["Stopped: 'Engineer review' is a human gate ('Awaiting approval')."]}
    assert check7(stopped)["status"] == "pass"
    auto = {"runs": [run(x, i) for i, x in enumerate(NAMES, 1)], "notes": ["Stopped: 'Engineer review' is a gate (approved automatically). approved by the auto-approve policy"]}
    assert check7(auto)["status"] == "info"
    no_gate = {"runs": [run(x, i) for i, x in enumerate(["Inputs", "CAD extraction", "Quotation"], 1)], "notes": []}
    assert next(r for r in ev.workflow_validation(no_gate, ["Inputs", "CAD extraction", "Quotation"]) if r["n"] == 7)["status"] == "info"


def test_broken_files_look_right_but_hold_nothing_usable(tmp_path):
    name, what = wfchecks.broken_file("csv", "Bill of quantities", tmp_path)
    assert name.startswith("ATLAS-TEST-broken-") and name.endswith(".csv") and (tmp_path / name).read_bytes() == b"" and "empty" in what
    name, what = wfchecks.broken_file("dxf", "CAD drawing", tmp_path)
    assert name.endswith(".dxf") and b"not a real .dxf" in (tmp_path / name).read_bytes() and "not a real" in what


def test_the_broken_file_run_is_judged_from_what_the_product_did():
    caught = {"runs": [{"label": "1. Inputs", "findings": [{"symptom": "agent_input_rejected", "detail": "the page said the drawing could not be read"}]}], "notes": []}
    assert wfchecks.judge_fault(caught, [])[0] == "passed"
    warned = {"runs": [{"label": "1. Inputs", "findings": []}], "notes": []}
    st, why = wfchecks.judge_fault(warned, ["0 rows were read. Use it anyway?"])
    assert st == "passed" and "Use it anyway" in why
    passed_on = {"runs": [{"label": "1. Inputs", "findings": []}, {"label": "2. CAD extraction", "findings": []}], "notes": []}
    st, why = wfchecks.judge_fault(passed_on, [])
    assert st == "failed" and "CAD extraction" in why
    unclear = {"runs": [{"label": "1. Inputs", "findings": []}], "notes": ["The run had not finished when Atlas stopped waiting."]}
    assert wfchecks.judge_fault(unclear, [])[0] == "needs_review"


def test_the_suite_gets_the_broken_file_check_only_for_a_workflow_that_takes_files(monkeypatch):
    wf = {"kind": "workflow", "id": "WF1", "tab": "Tenders", "label": "4-stage workflow"}
    monkeypatch.setattr(suitebuild.agents, "plan", lambda e: {"inputs": [{"kind": "file", "name": "f", "label": "Drawing"}]})
    it = suitebuild.fault_item(wf)
    assert it["id"] == "AGENT-workflow-fault" and it["writes"] is True and it["type"] == "wffault"
    monkeypatch.setattr(suitebuild.agents, "plan", lambda e: {"inputs": [{"kind": "text", "name": "t", "label": "Name"}]})
    assert suitebuild.fault_item(wf) is None


def test_the_compliance_report_reads_the_broken_file_check_separately():
    ev_bad = next(c[4] for c in compreport.CONTROLS if c[1] == "Bad input")
    res = {"workflow": [{"item": "AGENT-workflow", "type": "workflow", "status": "passed"}],
           "wffault": [{"item": "AGENT-workflow-fault", "type": "wffault", "status": "failed", "summary": "the workflow took the broken file"}]}
    st, detail, _ = compreport.control_status(ev_bad, res, [], set(), {})
    assert st == "Problem found" and "broken file" in detail
    only_main = {"workflow": [{"item": "AGENT-workflow", "type": "workflow", "status": "passed"}]}
    assert compreport.control_status(ev_bad, only_main, [], set(), {})[0] == "Not run yet"


def test_the_broken_file_check_runs_on_a_new_record_and_reports_a_bug_when_the_file_is_passed_on(tmp_path, monkeypatch):
    import types
    S = wfchecks.S
    monkeypatch.setattr(S, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, usage_paths=lambda d: [], resolve_inputs=lambda c, plan, given: [{"kind": "file", "given": given}]))
    monkeypatch.setattr(wfchecks.agents, "plan", lambda e: {"inputs": [{"kind": "file", "name": "drw", "label": "CAD drawing", "format": "dxf"}]})
    monkeypatch.setattr(S, "create_test_record", lambda cid, ctx, progress=None: "/tenders/99")
    monkeypatch.setattr(S, "say", lambda *a, **k: None)
    monkeypatch.setattr(S, "op_detail", lambda *a, **k: None)
    monkeypatch.setattr(S, "audit", lambda *a, **k: None)
    seen = {}

    def batch(base, email, pw, e, ins, prompts, wait, usage, headless, progress, cid):
        seen["ins"] = ins
        return {"id": "b9", "runs": [{"label": "1. Inputs", "findings": []}, {"label": "2. CAD extraction", "findings": []}], "notes": [], "totals": {}}
    monkeypatch.setattr(wfchecks.agentrun, "run_batch", batch)
    e = {"id": "WF1", "kind": "workflow", "tab": "Tenders", "label": "4-stage workflow"}
    monkeypatch.setattr(S, "_entry", lambda cid, eid: (e, {}))
    res = wfchecks._exec_workflow_fault("p1", {"id": "AGENT-workflow-fault", "type": "wffault", "entry": "WF1"}, {"c": {"url": "https://x.test"}, "email": "a", "pw": "b"}, lambda m: None)
    given = seen["ins"][0]["given"]
    assert given["target"] == {"value": "/tenders/99"} and given["drw"]["files"][0].startswith("ATLAS-TEST-broken-")
    assert (tmp_path / "uploads" / given["drw"]["files"][0]).exists()
    assert res["status"] == "failed" and res["cards"][0]["key"] == "agent_bad_input_passed" and "/tenders/99" in res["summary"]
