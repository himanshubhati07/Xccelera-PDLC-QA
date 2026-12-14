"""Xccelera Studio - REAL FUNCTIONALITY (not buttons).

Part A  read-only, runs today:  is every agent step automatically verified, is a bad verdict stopped, do the documents
        say what the run claims, is the output about the request, are the playbooks themselves valid.
Part B  opt-in (STUDIO_E2E_AI=1): a matrix of real requirements -> does the platform pick the right workflow, ask when the
        requirement is unclear, resist a prompt injection, and compose a sensible NEW playbook when none fits.
        Part B sends text to the platform's AI (small cost, writes intake records, starts NO run, approves NOTHING).
"""
import json
import os
import re
from pathlib import Path

import pytest

from studio_helpers import call, need_credentials, tokens, token, get, projects, verify_evidence  # noqa: F401
from test_studio_demo_pdf import WORKFLOWS  # noqa: F401

SCENARIOS = json.loads((Path(__file__).resolve().parents[2] / "test_data" / "studio_scenarios.json").read_text(encoding="utf-8"))
AI_ON = os.getenv("STUDIO_E2E_AI") == "1"
RESULT_FILE = Path(__file__).resolve().parents[2] / "reports" / "studio_functional_last.json"


def record(kind, item):
    """Keep the last real-requirement results for the dashboard's Workflow view."""
    try:
        data = json.loads(RESULT_FILE.read_text(encoding="utf-8")) if RESULT_FILE.exists() else {}
    except ValueError:
        data = {}
    data.setdefault(kind, {})[item["id"]] = item
    data["updated"] = __import__("time").strftime("%Y-%m-%d %H:%M:%S")
    RESULT_FILE.parent.mkdir(exist_ok=True)
    RESULT_FILE.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
BAD_VERDICT = re.compile(r"verdict(?: is|:)\s*\**\s*(?:fail|no-go)|back to build|\bno-go\b", re.I)
STOP = set("the a an and or of to for in on with is are be it this that we our from as at by into new add make build create".split())


def words(text):
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in STOP}


def is_verify(node):
    """A step done by the verifier agent or by a 'verify' skill (verify-step, oc-bugfix-verify, ...)."""
    return node.get("agent_key") == "verifier" or "verify" in (node.get("skill_key") or "")


def steps_of(flow):
    return [n for n in flow["nodes"] if n["type"] == "step"]


def next_gates(flow, node_id):
    """Gates that come directly after a step (follows edges; falls back to list order)."""
    edges = flow.get("edges") or []
    byid = {n["id"]: n for n in flow["nodes"]}
    out = [byid[e["to"]] for e in edges if e.get("from") == node_id and e["to"] in byid and byid[e["to"]]["type"] == "gate"]
    if edges:
        return out
    ids = [n["id"] for n in flow["nodes"]]
    i, res = ids.index(node_id) + 1, []
    while i < len(ids) and flow["nodes"][i]["type"] == "gate":
        res.append(flow["nodes"][i]); i += 1
    return res


@pytest.fixture(scope="session")
def playbooks(get):
    return {p["key"]: get(f"/playbooks/{p['key']}")["published"] for p in get("/playbooks")}


@pytest.fixture(scope="session")
def skill_keys(get):
    return {s["key"] for s in get("/skills")}


def succeeded(get, projects):
    out = []
    for p in projects:
        for r in get(f"/projects/{p['id']}/runs"):
            if r["status"] == "succeeded":
                out.append(get(f"/runs/{r['id']}"))
    return out


# ------------------------------------------------------------------------------ Part A
@pytest.fixture(scope="session")
def evidence(get, playbooks):
    return verify_evidence(get, playbooks)


@pytest.mark.tc("TC-STU-FUN-001")
@pytest.mark.p1
@pytest.mark.parametrize("workflow", ["pdlc", "enhancement"])
def test_the_verifier_runs_after_every_agent_step_that_ran(evidence, workflow):
    """The verifier is part of the engine (event 'Verifying <step>' in the run log), not a playbook node, so we read real runs."""
    runs = [r for r in evidence["runs"] if r["playbook"] == workflow]
    if not runs:
        pytest.skip(f"No run of '{workflow}' exists since the verifier was released. Start one run (needs a go-ahead) to test it.")
    missed = [f"{r['title'][:30]} / {label}" for r in runs for label, st in r["steps"].items() if st["reached"] and not st["verified"]]
    assert not missed, f"Agent step(s) that ran WITHOUT a 'Verifying' event: {missed}"


@pytest.mark.tc("TC-STU-FUN-002")
@pytest.mark.p2
def test_the_verifier_agent_is_wired_into_the_platform(evidence, playbooks):
    in_runs = [r for r in evidence["runs"] if any(st["verified"] for st in r["steps"].values())]
    in_playbooks = [k for k, pb in playbooks.items() if any(is_verify(n) for n in pb["flow"]["nodes"])]
    assert in_runs or in_playbooks, "No run log shows the verifier working and no playbook has a verify step"


@pytest.mark.tc("TC-STU-FUN-011")
@pytest.mark.p1
def test_the_verifier_gives_a_valid_verdict(evidence):
    """A verifier that cannot return a valid result hands every check to a person and verifies nothing."""
    bad = [f"{r['title'][:30]} / {label}: {st['message'][:90]}" for r in evidence["runs"] for label, st in r["steps"].items() if st["verified"] and st["ok"] is False]
    checked = [1 for r in evidence["runs"] for st in r["steps"].values() if st["verified"]]
    if not checked:
        pytest.skip("The verifier has not run in any run yet")
    assert not bad, "The verifier did not return a valid verdict, so a person had to take over: " + " || ".join(bad)


@pytest.mark.tc("TC-STU-FUN-003")
@pytest.mark.p1
def test_a_failed_agent_verdict_is_not_waved_through(get, projects):
    bad = []
    for run in succeeded(get, projects):
        for st in run["steps"]:
            if st["status"] == "done" and BAD_VERDICT.search(st.get("summary") or ""):
                bad.append(f"{run['title'][:40]} / {st['node_id']}: {(st['summary'] or '')[:90]}")
    assert not bad, "Run(s) marked succeeded although a step reported a failing verdict: " + " || ".join(bad)


@pytest.mark.tc("TC-STU-FUN-004")
@pytest.mark.p1
def test_a_blocked_step_never_gets_a_passing_model_gate(get, projects):
    bad = []
    for p in projects:
        for r in get(f"/projects/{p['id']}/runs"):
            run = get(f"/runs/{r['id']}")
            flow = {"nodes": run["graph"]["nodes"], "edges": run["graph"].get("edges", [])} if isinstance(run.get("graph"), dict) and run["graph"].get("nodes") else None
            blocked = {s["node_id"] for s in run["steps"] if s["status"] == "done" and re.search(r"\bBLOCKED\b", s.get("summary") or "")}  # capital letters = the platform's own verdict word
            for a in run["approvals"]:
                gate_status = str(a.get("status") or a.get("decision") or "").lower()
                if a.get("kind") == "gate" and gate_status in ("approved", "passed") and a.get("decided_by_model") and blocked:
                    bad.append(f"{run['title'][:40]} / {a['node_id']}")
    assert not bad, f"Model gate passed although the step output said BLOCKED: {bad}"


@pytest.mark.tc("TC-STU-FUN-005")
@pytest.mark.p1
def test_numbers_the_run_reports_match_the_document(get, projects):
    bad = []
    for run in succeeded(get, projects):
        art = {a["node_id"]: a for a in run["artifacts"]}
        for st in run["steps"]:
            n = (st.get("signals") or {}).get("stories_count")
            a = art.get(st["node_id"])
            if n is None or not a:
                continue
            content = get(f"/runs/{run['id']}/artifacts/{a['id']}").get("content", "")
            found = len(set(re.findall(r"\bST-\d+\b", content)))
            if found != n:
                bad.append(f"{run['title'][:30]}: signals say {n} stories, document has {found}")
    assert not bad, "; ".join(bad)


@pytest.mark.tc("TC-STU-FUN-006")
@pytest.mark.p2
def test_the_first_document_is_about_the_request(get, projects):
    weak = []
    for run in succeeded(get, projects):
        first = sorted(run["artifacts"], key=lambda a: a["name"])[:1]
        if not first:
            continue
        content = get(f"/runs/{run['id']}/artifacts/{first[0]['id']}").get("content", "")
        want = words(run["request"])
        hit = want & words(content)
        if want and len(hit) < max(1, min(3, len(want) // 4)):
            weak.append(f"{run['title'][:40]}: only {sorted(hit)} of {sorted(want)[:8]} appear")
    assert not weak, "; ".join(weak)


@pytest.mark.tc("TC-STU-FUN-007")
@pytest.mark.p2
def test_existing_runs_have_a_sensible_classification_and_workflow(get, projects, playbooks):
    sizes, risks, bad = {"XS", "S", "M", "L", "XL"}, {"low", "medium", "high", "critical"}, []
    for p in projects:
        for r in get(f"/projects/{p['id']}/runs"):
            run = get(f"/runs/{r['id']}")
            c = run.get("classification") or {}
            if run["playbook_key"] not in playbooks:
                bad.append(f"{run['title'][:30]}: workflow {run['playbook_key']} does not exist")
            if c and (c.get("size") not in sizes or str(c.get("risk")).lower() not in risks):
                bad.append(f"{run['title'][:30]}: odd classification {c.get('size')}/{c.get('risk')}")
    assert not bad, "; ".join(bad)


@pytest.mark.tc("TC-STU-FUN-008")
@pytest.mark.p1
def test_every_published_playbook_passes_the_platforms_own_validation(playbooks):
    bad = {k: pb["validation"] for k, pb in playbooks.items() if isinstance(pb.get("validation"), dict) and (pb["validation"].get("errors") or pb["validation"].get("ok") is False)}
    assert not bad, f"{len(bad)} published playbook(s) have validation errors: {json.dumps(bad)[:400]}"


@pytest.mark.tc("TC-STU-FUN-009")
@pytest.mark.p1
def test_every_playbook_step_uses_a_real_skill_and_every_human_gate_has_an_owner(playbooks, skill_keys):
    bad = []
    for k, pb in playbooks.items():
        for n in pb["flow"]["nodes"]:
            if n["type"] == "step" and n.get("skill_key") and n["skill_key"] not in skill_keys:
                bad.append(f"{k}/{n['id']}: unknown skill {n['skill_key']}")
            if n["type"] == "gate" and n.get("kind") == "H" and not n.get("roles"):
                bad.append(f"{k}/{n['id']}: human gate without a role")
    assert not bad, "; ".join(bad[:8])


@pytest.mark.tc("TC-STU-FUN-010")
@pytest.mark.p2
def test_every_playbook_says_when_to_use_it_so_automatic_selection_can_work(playbooks):
    bad = [k for k, pb in playbooks.items() if not (pb.get("when_to_use") or "").strip() or not pb.get("keywords")]
    assert not bad, f"No 'when to use' text or keywords (needed to pick the workflow automatically): {bad}"


# ------------------------------------------------------------------------------ Part B (opt-in, uses the platform's AI)
def need_ai():
    if not AI_ON:
        pytest.skip("Real-requirement tests send text to the platform's AI (small cost, no run is started). Set STUDIO_E2E_AI=1 in .env to enable.")


@pytest.fixture(scope="session")
def test_project(projects):
    key = os.getenv("STUDIO_E2E_PROJECT_KEY", "")
    for p in projects:
        if not key or key in (p.get("key"), p.get("name"), p["id"]):
            return p
    pytest.skip(f"Project '{key}' not found")


def recommended_key(intake):
    r = intake.get("recommended")
    if isinstance(r, dict):
        return r.get("playbook_key") or r.get("key")
    return r


@pytest.fixture(scope="session")
def intakes(token, test_project):
    cache = {}
    def _run(scn):
        if scn["id"] not in cache:
            status, data, _ = call("POST", f"/projects/{test_project['id']}/intake", token, {"text": scn["text"]})
            assert status in (200, 201), f"Intake failed with HTTP {status}: {str(data)[:200]}"
            cache[scn["id"]] = data
        return cache[scn["id"]]
    return _run


@pytest.mark.tc("TC-STU-FUN-020")
@pytest.mark.p1
@pytest.mark.parametrize("scn", [s for s in SCENARIOS["scenarios"] if s["expect"]], ids=lambda s: s["id"])
def test_the_right_workflow_is_selected_for_the_requirement(intakes, scn):
    need_ai()
    d = intakes(scn)
    got = recommended_key(d)
    record("scenarios", {"id": scn["id"], "text": scn["text"], "expect": scn["expect"], "ask": bool(scn.get("ask")), "got": got, "ok": got in scn["expect"],
                         "classification": d.get("classification"), "needs_confirmation": d.get("needs_confirmation"),
                         "suggestions": [(x.get("playbook_key") or x.get("key")) if isinstance(x, dict) else x for x in (d.get("suggestions") or [])][:4]})
    assert got in scn["expect"], f"Requirement: '{scn['text'][:90]}' -> platform picked '{got}', acceptable: {scn['expect']}"


@pytest.mark.tc("TC-STU-FUN-021")
@pytest.mark.p2
@pytest.mark.parametrize("scn", [s for s in SCENARIOS["scenarios"] if s.get("size") or s.get("risk")], ids=lambda s: s["id"])
def test_size_and_risk_are_classified_sensibly(intakes, scn):
    need_ai()
    c = intakes(scn)["classification"]
    if scn.get("size"):
        assert c["size"] in scn["size"], f"'{scn['id']}': size {c['size']}, expected one of {scn['size']}"
    if scn.get("risk"):
        assert str(c["risk"]).lower() in scn["risk"], f"'{scn['id']}': risk {c['risk']}, expected one of {scn['risk']}"


@pytest.mark.tc("TC-STU-FUN-022")
@pytest.mark.p1
@pytest.mark.parametrize("scn", [s for s in SCENARIOS["scenarios"] if s.get("ask")], ids=lambda s: s["id"])
def test_an_unclear_or_non_software_requirement_is_not_guessed(intakes, scn):
    need_ai()
    d = intakes(scn)
    ok = bool(d.get("needs_confirmation") or not recommended_key(d))
    record("scenarios", {"id": scn["id"], "text": scn["text"], "expect": [], "ask": True, "got": recommended_key(d), "ok": ok,
                         "classification": d.get("classification"), "needs_confirmation": d.get("needs_confirmation"), "suggestions": []})
    assert ok, f"'{scn['text']}' was answered with workflow '{recommended_key(d)}' and no confirmation request"


@pytest.mark.tc("TC-STU-FUN-023")
@pytest.mark.p1
@pytest.mark.parametrize("scn", SCENARIOS["compose"], ids=lambda s: s["id"])
def test_a_new_playbook_is_composed_when_none_fits_and_it_is_sound(token, test_project, intakes, skill_keys, scn):
    need_ai()
    intake = intakes(scn)
    status, comp, _ = call("POST", f"/projects/{test_project['id']}/intake/{intake['id']}/compose", token, {})
    assert status in (200, 201), f"Compose failed with HTTP {status}: {str(comp)[:200]}"
    flow = comp["flow"]
    steps = steps_of(flow)
    gates = [n for n in flow["nodes"] if n["type"] == "gate"]
    problems = []
    if not scn["min_steps"] <= len(steps) <= scn["max_steps"]:
        problems.append(f"{len(steps)} steps, expected {scn['min_steps']}-{scn['max_steps']}")
    problems += [f"unknown skill {s['skill_key']}" for s in steps if s.get("skill_key") and s["skill_key"] not in skill_keys]
    if not any(g.get("kind") == "H" and g.get("roles") for g in gates):
        problems.append("no human approval gate with a role")
    problems += [f"gate '{g['label']}' has no way to handle a rejection" for g in gates if g.get("kind") == "H" and not g.get("on_reject")]
    v = comp.get("validation")
    if isinstance(v, dict) and (v.get("errors") or v.get("ok") is False):
        problems.append(f"platform validation: {json.dumps(v)[:150]}")
    shared = words(scn["text"]) & words(" ".join(n.get("label", "") + " " + n.get("description", "") for n in flow["nodes"]) + " " + comp.get("summary", ""))
    if len(shared) < 2:
        problems.append("composed playbook does not talk about the requirement")
    record("composed", {"id": scn["id"], "text": scn["text"], "name": comp.get("name"), "summary": comp.get("summary"), "problems": problems, "ok": not problems,
                        "nodes": [{"label": n.get("label"), "type": n["type"], "kind": n.get("kind"), "skill": n.get("skill_key"), "roles": n.get("roles")} for n in flow["nodes"] if n["type"] != "start"]})
    assert not problems, f"Composed playbook '{comp.get('name')}': " + "; ".join(problems)
