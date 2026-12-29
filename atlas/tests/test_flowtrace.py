"""Agent flows: a workflow or playbook run as a trace (each agent's state, input, output, calls, tokens, cost), kept live while it runs,
and two runs compared to see where an output changed first and what changed after it."""
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agentrun   # noqa: E402
import flowtrace   # noqa: E402
import flowview   # noqa: E402
import studio   # noqa: E402

STAGES = ["1. Inputs", "2. CAD extraction", "3. BOQ reconciliation", "4. Quotation"]


def _res(label, answer, n=1, **kw):
    r = {"label": f"Where it stands: {label}", "answer": answer, "seconds": 4.0, "started": 1000 + n * 10, "n": n, "has_shot": True,
         "calls": [{"t": 0.5, "method": "POST", "path": "/api/run", "status": 200, "models": ["gpt-4o-mini"], "tokens": {"in": 1000, "out": 500}}],
         "tokens": {"in": 1000, "out": 500}, "models": ["gpt-4o-mini"], "findings": [], "settled": True}
    r.update(kw)
    return r


def _batch(answers, bid="b1"):
    return {"id": bid, "started": 1000, "entry": {"id": "wf", "label": "Tender", "kind": "workflow"},
            "runs": [_res(lbl, ans, i + 1) for i, (lbl, ans) in enumerate(answers)], "notes": []}


def test_costs_are_never_invented():
    assert flowtrace.cost_of(0.02, "gpt-4o-mini", 10, 10) == {"value": 0.02, "source": "reported"}
    est = flowtrace.cost_of(None, "gpt-4o-mini", 1000, 500)
    assert est["source"] == "estimated" and est["value"] > 0
    assert flowtrace.cost_of(None, "some-unknown-model", 1000, 500) == {"value": None, "source": "not reported"}
    assert flowtrace.cost_of(None, "", 0, 0)["value"] is None


def test_workflow_trace_has_every_stage_in_order_with_inputs_from_the_one_before():
    tr = flowtrace.from_workflow("p", "AGENT-workflow", STAGES, _batch([("Inputs", "files taken"), ("CAD extraction", "42 devices found")]))
    assert [n["label"] for n in tr["nodes"]] == ["Inputs", "CAD extraction", "BOQ reconciliation", "Quotation"]
    assert [n["status"] for n in tr["nodes"]] == ["done", "done", "waiting", "waiting"]
    assert tr["edges"] == [[tr["nodes"][i]["id"], tr["nodes"][i + 1]["id"]] for i in range(3)]
    cad = tr["nodes"][1]
    assert cad["input"]["from"] == [tr["nodes"][0]["id"]] and cad["input"]["text"] == "files taken"
    assert cad["output"]["text"] == "42 devices found" and cad["models"] == ["gpt-4o-mini"]
    assert cad["tokens"] == {"in": 1000, "out": 500} and cad["cost"]["source"] == "estimated"
    assert cad["shot"] == "/api/batch-shot?bid=b1&n=2"
    t = tr["totals"]
    assert t["steps"] == 4 and t["done"] == 2 and t["tokens_in"] == 2000 and t["cost_source"] == "estimated"


def test_workflow_stops_at_a_person_and_failed_stages_show():
    bt = _batch([("Inputs", "ok")])
    bt["notes"] = ["Stopped at a human gate: someone has to approve"]
    tr = flowtrace.from_workflow("p", "", STAGES, bt)
    assert tr["status"] == "gate" and tr["nodes"][1]["status"] == "gate"
    bad = _batch([("Inputs", "ok"), ("CAD extraction", "")])
    bad["runs"][1]["findings"] = [{"title": "Extraction never finished", "priority": "P1"}]
    tr = flowtrace.from_workflow("p", "", STAGES, bad)
    assert tr["status"] == "failed" and tr["nodes"][1]["status"] == "failed" and tr["nodes"][1]["findings"][0]["title"] == "Extraction never finished"


def test_playbook_trace_merges_definition_and_run_and_prefers_reported_cost():
    pb = {"name": "Proposal", "steps": [{"id": "plan", "label": "Plan", "agent": "planner"}, {"id": "write", "label": "Write", "agent": "writer"},
                                        {"id": "ok", "label": "Approve", "type": "gate"}], "edges": [["plan", "write"], ["write", "ok"]]}
    rec = {"started": 1000, "end": "waiting for you", "run_usage": {"cost": 0.5},
           "steps": [{"id": "plan", "status": "completed", "input": "brief", "output": "outline", "usage": {"in": 100, "out": 50, "model": "claude-sonnet-4", "cost": 0.01}},
                     {"id": "write", "status": "completed", "input": "outline", "output": "draft", "usage": {"in": 200, "out": 800, "model": "gpt-4o"}},
                     {"id": "ok", "status": "pending_approval"}]}
    tr = flowtrace.from_playbook("p", "", pb, rec)
    by = {n["id"]: n for n in tr["nodes"]}
    assert by["plan"]["cost"] == {"value": 0.01, "source": "reported"}
    assert by["write"]["cost"]["source"] == "estimated" and by["write"]["input"]["from"] == ["plan"]
    assert by["ok"]["status"] == "gate" and tr["status"] == "gate"
    assert tr["totals"]["cost"] == 0.5 and tr["totals"]["cost_source"] == "reported"
    running = flowtrace.from_playbook("p", "", pb, {"started": 1000, "steps": [{"id": "plan", "status": "running"}]})
    assert running["status"] == "running" and running["nodes"][0]["status"] == "running" and running["nodes"][1]["status"] == "waiting"


def test_compare_finds_where_the_output_changed_first_and_what_followed():
    a = flowtrace.from_workflow("p", "", STAGES, _batch([("Inputs", "files taken"), ("CAD extraction", "42 devices"), ("BOQ reconciliation", "42 rows"), ("Quotation", "total 100")]))
    b = flowtrace.from_workflow("p", "", STAGES, _batch([("Inputs", "files taken"), ("CAD extraction", "40 devices, 2 cameras missing"),
                                                         ("BOQ reconciliation", "40 rows, two short"), ("Quotation", "total 100")], "b2"))
    cmp = flowtrace.compare(a, b)
    kinds = {r["label"]: r["kind"] for r in cmp["rows"]}
    assert kinds == {"Inputs": "same", "CAD extraction": "changed", "BOQ reconciliation": "ripple", "Quotation": "absorbed"}
    cad = next(r for r in cmp["rows"] if r["label"] == "CAD extraction")
    assert any(line.startswith("+") for line in cad["diff"]) and any(line.startswith("-") for line in cad["diff"])
    boq = next(r for r in cmp["rows"] if r["label"] == "BOQ reconciliation")
    assert cad["id"] in boq["because_of"]
    text = " ".join(cmp["summary"])
    assert "CAD extraction" in text and "BOQ reconciliation" in text and "Quotation" in text
    assert flowtrace.compare(a, a)["summary"] == ["Every step gave the same output in both runs."]


def test_live_trace_follows_the_run(tmp_path):
    live = flowtrace.workflow_live(tmp_path, "p", "AGENT-workflow", "r1", "Tender", STAGES)
    tid = live.tr["id"]
    assert [n["status"] for n in flowtrace.get(tmp_path, tid)["nodes"]] == ["waiting"] * 4
    live.start("Where it stands: Inputs")
    assert flowtrace.get(tmp_path, tid)["totals"]["running"] == "Inputs"
    live.stage_done(_res("Inputs", "files taken"))
    live.start("2. CAD extraction")
    saved = flowtrace.get(tmp_path, tid)
    assert [n["status"] for n in saved["nodes"]][:3] == ["done", "running", "waiting"]
    assert saved["nodes"][1]["input"]["text"] == "files taken"
    live.replace(flowtrace.from_workflow("p", "", STAGES, _batch([("Inputs", "files taken")])))
    assert flowtrace.get(tmp_path, tid)["status"] != "running" and len(flowtrace.index(tmp_path)) == 1


def test_traces_are_kept_to_a_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(flowtrace, "KEEP", 3)
    for i in range(5):
        tr = flowtrace.new("workflow", "W", "p", "", "")
        tr["id"] = f"2026010{i}-000000-aaaa"
        flowtrace.save(tmp_path, flowtrace.finish(tr, "done"))
    assert [x["id"][:9] for x in flowtrace.index(tmp_path)] == ["20260104-", "20260103-", "20260102-"]


def test_earlier_runs_are_drawn_once_and_a_stopped_run_is_not_shown_running(tmp_path, monkeypatch):
    cdir = tmp_path / "proj"
    cdir.mkdir()
    batches = tmp_path / "batches"
    batches.mkdir()
    (batches / "b9.json").write_text(json.dumps({**_batch([("Inputs", "ok"), ("CAD extraction", "x")], "b9"), "conn": "proj"}), encoding="utf-8")
    (batches / "other.json").write_text(json.dumps({**_batch([("Inputs", "ok")], "other"), "conn": "someone-else"}), encoding="utf-8")
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda cid: cdir))
    monkeypatch.setattr(agentrun, "BATCHES", batches)
    monkeypatch.setattr(flowview, "_stage_names", lambda cid, entry: STAGES)
    monkeypatch.setattr(studio, "live", lambda cid: False)
    got = flowview.traces("proj")
    assert [x["id"] for x in got] == ["b-b9"] and got[0]["steps"] == 4
    assert flowview.backfill("proj") == 0                                   # only once
    live = flowtrace.workflow_live(cdir, "proj", "", "", "Tender", STAGES)
    live.start("Inputs")
    tr = flowview.one("proj", live.tr["id"])
    assert tr["status"] == "stopped" and tr["nodes"][0]["status"] == "failed"
    cmp = flowview.compare("proj", "b-b9", live.tr["id"])
    assert cmp and cmp["rows"]
