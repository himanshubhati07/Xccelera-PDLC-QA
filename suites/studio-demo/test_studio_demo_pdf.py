"""Xccelera Studio - everything in "PDLC demo on 15 December" (the PDF), turned into checks.

Part A  Workflows   : the two workflows in the PDF (New product build, 11 phases / Feature enhancement, 9 phases):
                      phase names and order, who approves after each phase, no gate after Development,
                      automatic health check after release.
Part B  Setup       : organisation sign-up, invite by e-mail, member sign-up, admin creates a project and assigns the
                      eight roles, requirement on the home page.
Part C  Demo-ready  : Org B style data (finished runs, outputs, approvals), team accounts, Atlassian and Figma connectors.
Part D  Opt-in E2E  : steps that WRITE data or use AI. Skipped unless the matching switch is set in .env:
                      STUDIO_E2E_WRITE=1 (creates users/projects) and STUDIO_E2E_AI=1 (starts an intake, costs AI calls).

Everything outside Part D is read-only. A red test here means "the platform does not match the demo document yet".
"""
import json
import os
import re
import time

import pytest

from studio_helpers import call, need_credentials, tokens, token, get, projects, roles  # noqa: F401

PROJECT_ROLES = {"ba": "Business analyst", "pm": "Product manager", "arch": "Architect", "techlead": "Tech lead",
                 "ux": "UX", "platform": "Platform", "qa": "QA", "sec": "Security"}

# ---- the PDF, page 2: (phase name, [gates after it]). A gate = (set of roles, "all" | "any").
# "A and B approve" means both must approve; "A, then B approves go-live" is two gates in a row.
NEW_PRODUCT_BUILD = [
    ("Requirement intake", [({"ba"}, "all")]),
    ("Requirements and PRD", [({"ba", "pm"}, "all")]),
    ("Solution architecture", [({"arch", "techlead"}, "all")]),
    ("UI/UX design", [({"ux"}, "all")]),
    ("Environment and CI/CD", [({"platform"}, "all")]),
    ("Task and sprint planning", [({"pm"}, "all")]),
    ("Development", []),
    ("Code review", [({"techlead"}, "all")]),
    ("Testing, QA and UAT", [({"qa"}, "all")]),
    ("Security and compliance", [({"sec"}, "all"), ({"pm"}, "all")]),
    ("Release and deploy", []),
]
FEATURE_ENHANCEMENT = [
    ("Change request intake", [({"ba"}, "all")]),
    ("Impact analysis", [({"arch", "techlead"}, "all")]),
    ("Requirements update", [({"ba", "pm"}, "all")]),
    ("UI/UX changes", [({"ux"}, "all")]),
    ("Sprint planning", [({"pm"}, "all")]),
    ("Development", []),
    ("Code review", [({"techlead"}, "all")]),
    ("Regression testing and QA", [({"qa"}, "all"), ({"pm"}, "all")]),
    ("Release and deploy", []),
]
WORKFLOWS = {"New product build": ("pdlc", NEW_PRODUCT_BUILD), "Feature enhancement": ("enhancement", FEATURE_ENHANCEMENT)}


def norm(s):
    s = s.lower().replace("&", " and ").replace("/", " ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


@pytest.fixture(scope="session")
def flows(get):
    """{workflow name: ordered phases [(step node, [gate nodes after it])]} straight from the published playbooks."""
    out = {}
    for name, (key, _) in WORKFLOWS.items():
        pb = get(f"/playbooks/{key}")["published"]
        nodes = pb["flow"]["nodes"]
        phases = []
        for n in nodes:
            if n["type"] == "step":
                phases.append((n, []))
            elif n["type"] == "gate" and phases:
                phases[-1][1].append(n)
        out[name] = {"playbook": pb, "phases": phases, "nodes": nodes}
    return out


def human_gates(gates):
    return [g for g in gates if g.get("kind") == "H"]


def describe_gates(gates):
    parts = []
    for g in human_gates(gates):
        q = g.get("quorum") or {}
        parts.append(f"{'+'.join(g['roles'])} ({'both/all' if q.get('k', len(g['roles'])) >= len(g['roles']) else 'any one'})")
    return "; ".join(parts) or "no approval"


# ============================================================================================ Part A: workflows
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-WF-001")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=["new-product-build", "feature-enhancement"])
def test_workflow_is_published_under_the_demo_name(get, workflow):
    key, expected = WORKFLOWS[workflow]
    pb = get(f"/playbooks/{key}")["published"]
    assert pb["status"] == "published"
    assert norm(pb["name"]) == norm(workflow), f"the PDF calls it '{workflow}', the platform calls it '{pb['name']}'"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-WF-002")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=["new-product-build", "feature-enhancement"])
def test_workflow_has_the_phases_listed_in_the_pdf_in_order(flows, workflow):
    expected = [norm(p) for p, _ in WORKFLOWS[workflow][1]]
    actual = [norm(n["label"]) for n, _ in flows[workflow]["phases"]]
    assert len(actual) == len(expected), f"{workflow}: PDF lists {len(expected)} phases, the platform has {len(actual)}"
    assert actual == expected, "phase names/order differ from the PDF:\n  PDF     : " + " > ".join(expected) + "\n  platform: " + " > ".join(actual)


def _phase_params():
    return [pytest.param(w, i, id=f"{'npb' if w == 'New product build' else 'fe'}-{i + 1:02d}-{norm(ph).replace(' ', '-')[:24]}")
            for w, (_, spec) in WORKFLOWS.items() for i, (ph, _) in enumerate(spec)]


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-WF-003")
@pytest.mark.parametrize("workflow,idx", _phase_params())
def test_each_phase_is_approved_by_the_role_named_in_the_pdf(flows, workflow, idx):
    phase_name, expected_gates = WORKFLOWS[workflow][1][idx]
    phases = flows[workflow]["phases"]
    assert idx < len(phases), f"{workflow} has only {len(phases)} phases, the PDF has phase {idx + 1} ({phase_name})"
    node, gates = phases[idx]
    got = human_gates(gates)
    assert len(got) == len(expected_gates), (
        f"'{node['label']}': the PDF expects {len(expected_gates)} approval(s) ({' then '.join('+'.join(sorted(r)) for r, _ in expected_gates) or 'none'}), "
        f"the platform has {len(got)} ({describe_gates(gates)})")
    for (roles_exp, mode), g in zip(expected_gates, got):
        assert set(g["roles"]) == roles_exp, f"'{node['label']}': PDF says {sorted(roles_exp)} approve, platform asks {g['roles']}"
        q = g.get("quorum") or {}
        needed = q.get("k", len(g["roles"]))
        if mode == "all":
            assert needed >= len(roles_exp), f"'{node['label']}': PDF says {' and '.join(sorted(roles_exp))} must BOTH approve, the platform accepts any {needed} of {len(g['roles'])}"


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-WF-004")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=["new-product-build", "feature-enhancement"])
def test_development_goes_straight_into_code_review_without_a_gate(flows, workflow):
    labels = [norm(n["label"]) for n in flows[workflow]["nodes"]]
    assert "development" in labels, "no Development phase"
    i = labels.index("development")
    nxt = flows[workflow]["nodes"][i + 1]
    assert nxt["type"] == "step" and norm(nxt["label"]) == "code review", f"after Development comes '{nxt['label']}' ({nxt['type']}), the PDF says Code review directly"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-WF-005")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=["new-product-build", "feature-enhancement"])
def test_release_is_followed_by_an_automatic_health_check(flows, workflow):
    nodes = flows[workflow]["nodes"]
    rel = [i for i, n in enumerate(nodes) if n["type"] == "step" and n.get("deploy")]
    assert rel, "no deploy phase"
    after = nodes[rel[-1] + 1]
    assert after["type"] == "gate" and after["kind"] != "H" and not after["roles"], f"after the release comes '{after['label']}' (kind {after.get('kind')}), expected an automatic health check"


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-WF-006")
def test_every_phase_names_a_skill_and_every_skill_exists(get, flows):
    skills = {s["key"] for s in get("/skills")}
    for wf in flows.values():
        for n, _ in wf["phases"]:
            assert n.get("skill_key"), f"phase '{n['label']}' has no skill"
            assert n["skill_key"] in skills, f"phase '{n['label']}' uses unknown skill {n['skill_key']}"


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-WF-007")
def test_both_workflows_use_the_same_approval_pattern(flows):
    """Page 2: both follow 'an agent phase, then a person approves'. Every gate must have a human role or be the automatic health check."""
    for name, wf in flows.items():
        for n in wf["nodes"]:
            if n["type"] == "gate" and n["kind"] == "H":
                assert n["roles"], f"{name}: gate '{n['label']}' needs a human but names no role"
                assert n.get("on_reject"), f"{name}: gate '{n['label']}' has no reject path"


# ======================================================================================= Part B: setup of the demo
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SET-001")
def test_organisation_onboarding_exists_in_the_api(token):
    """PDF step 1: the admin enters the organisation's domain and type. Needs an organisation/onboarding endpoint."""
    status, schema, _ = call("GET", "/openapi.json")
    paths = " ".join(schema["paths"]) if isinstance(schema, dict) else ""
    assert re.search(r"/(orgs?|organi[sz]ations?|tenants?|onboarding)\b", paths), "the API has no organisation / onboarding endpoint (no /orgs, /organisations or /onboarding)"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SET-002")
def test_invite_by_email_exists_in_the_api(token):
    """PDF step 1: the admin invites members by email."""
    _, schema, _ = call("GET", "/openapi.json")
    paths = " ".join(schema["paths"]) if isinstance(schema, dict) else ""
    assert re.search(r"/(invites?|invitations?)\b", paths), "the API has no invite endpoint (no /invites or /invitations)"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SET-003")
def test_member_can_sign_up_from_an_invite(token):
    """PDF step 2: a member opens the invite email and signs up. Needs a sign-up / accept-invite endpoint."""
    _, schema, _ = call("GET", "/openapi.json")
    paths = " ".join(schema["paths"]) if isinstance(schema, dict) else ""
    assert re.search(r"/(signup|sign-up|register|accept)", paths), "the API has no sign-up / accept-invite endpoint"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SET-004")
def test_admin_can_create_a_project_and_pick_a_person_per_role(get):
    """PDF step 3: the API must offer 'create project' and 'set members' (read-only check of the schema)."""
    _, schema, _ = call("GET", "/openapi.json")
    paths = schema["paths"]
    assert "post" in paths["/api/v1/projects"], "no endpoint to create a project"
    assert "put" in paths["/api/v1/projects/{project_id}/members"], "no endpoint to set project members"
    roles_api = {r["key"] for r in get("/roles")}
    missing = set(PROJECT_ROLES) - roles_api
    assert not missing, f"roles named in the PDF are missing on the platform: {missing}"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SET-005")
def test_requirement_intake_endpoint_suggests_a_workflow(get):
    """PDF step 4: type the requirement on the home page, PDLC suggests New product build or Feature enhancement."""
    _, schema, _ = call("GET", "/openapi.json")
    paths = schema["paths"]
    assert "post" in paths["/api/v1/projects/{project_id}/intake"], "no intake endpoint"
    assert "post" in paths["/api/v1/projects/{project_id}/intake/{intake_id}/compose"], "no compose-workflow endpoint (edit the workflow before kick-off)"
    assert "post" in paths["/api/v1/projects/{project_id}/runs"], "no endpoint to start a run (kick off)"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SET-006")
def test_approval_decision_endpoint_exists_for_gate_review(get):
    """PDF: after each phase the run waits at a gate and we log in as the named role to review and approve."""
    _, schema, _ = call("GET", "/openapi.json")
    assert "post" in schema["paths"]["/api/v1/approvals/{approval_id}/decision"]
    for a in get("/approvals")[:5]:
        assert a["roles"], f"approval {a['id']} names no role"
        assert a["approvers"], f"approval {a['id']} has nobody who can approve it"


# ================================================================================== Part C: is the demo ready?
@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-RDY-001")
def test_a_project_has_a_person_for_each_of_the_eight_roles(get, projects):
    best, best_missing = None, set(PROJECT_ROLES)
    for p in projects:
        members = get(f"/projects/{p['id']}")["members"] or []
        filled = {r for m in members for r in m["roles"]}
        missing = set(PROJECT_ROLES) - filled
        if len(missing) < len(best_missing):
            best, best_missing = p["key"], missing
        if not missing:
            return
    pytest.fail(f"no project has all eight roles filled; best is {best}, missing roles: {sorted(best_missing)}")


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-RDY-002")
def test_enough_team_accounts_exist_to_approve_every_gate(get):
    """Each approval step is done by logging in as a different role, so the demo needs several real accounts."""
    users = get("/users")["items"]
    assert len(users) >= 4, f"only {len(users)} accounts exist ({', '.join(u['email'] for u in users)}); the demo needs separate logins for BA, PM, architect, tech lead, UX, platform, QA and security"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-RDY-003")
@pytest.mark.parametrize("connector", ["atlassian", "figma"])
def test_atlassian_and_figma_connectors_are_connected(get, projects, connector):
    states = {}
    for p in projects:
        for c in get(f"/projects/{p['id']}/connectors"):
            if c["key"] == connector:
                states[p["key"]] = c["status"]
    assert connector in "".join(states) or states, f"no project offers the {connector} connector"
    assert "connected" in states.values(), f"{connector} is not connected in any project: {states}"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-RDY-004")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=["new-product-build", "feature-enhancement"])
def test_a_finished_run_exists_for_the_org_b_showcase(get, projects, workflow):
    """Org B: a project where this workflow has been run to the end, with every phase's output and approval in place."""
    key = WORKFLOWS[workflow][0]
    done = []
    for p in projects:
        for r in get(f"/projects/{p['id']}/runs"):
            if r["playbook_key"] == key and r["status"] == "succeeded":
                done.append((p["key"], r["id"]))
    assert done, f"no finished '{workflow}' run on any project; the Org B showcase needs one with all outputs and approvals"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-RDY-005")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=["new-product-build", "feature-enhancement"])
def test_finished_run_has_every_phase_output_and_every_approval(get, projects, workflow):
    key = WORKFLOWS[workflow][0]
    runs = [r for p in projects for r in get(f"/projects/{p['id']}/runs") if r["playbook_key"] == key and r["status"] == "succeeded"]
    if not runs:
        pytest.fail(f"no finished '{workflow}' run to inspect (see TC-STU-RDY-004)")
    run = get(f"/runs/{runs[0]['id']}")
    steps = {s["node_id"]: s for s in run["steps"]}
    with_output = {a["node_id"] for a in run["artifacts"]}
    nodes = run["graph"]["nodes"]
    problems = []
    for n in nodes:
        if n["type"] in ("step", "gate") and n["id"] not in steps:
            continue                                   # a phase the run never needed (conditional), not a failure
        st = steps.get(n["id"], {}).get("status")
        if n["type"] in ("step", "gate") and st not in ("done", "approved", "passed", "skipped"):
            problems.append(f"'{n['label']}' ended as {st!r}")
        if n["type"] == "step" and n["id"] in steps and not n.get("deploy") and n["id"] not in with_output:
            problems.append(f"phase '{n['label']}' has no output document")
    for a in run["approvals"]:
        if a["status"] != "approved":
            problems.append(f"gate '{a['question']}' is {a['status']}")
    assert not problems, f"run {run['title']!r}: " + "; ".join(problems[:6])


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-RDY-006")
def test_finished_run_approvals_were_made_by_the_named_roles(get, projects):
    found = 0
    for p in projects:
        for r in get(f"/projects/{p['id']}/runs"):
            if r["status"] != "succeeded":
                continue
            run = get(f"/runs/{r['id']}")
            for a in run["approvals"]:
                if a["status"] != "approved":
                    continue
                found += 1
                voted = {v["role"] for v in a.get("votes", a.get("decisions", [])) if v.get("decision") == "approve"} or \
                        {x["role"] for x in a.get("approvers", []) if x.get("decision") == "approve"}
                assert voted, f"gate '{a['question']}' is approved but records no approving role"
                assert voted <= set(a["roles"]), f"gate '{a['question']}' was approved by {voted}, allowed roles are {a['roles']}"
    assert found, "there are no approved gates in any finished run"


# ============================================================================= Part D: opt-in, writes / costs AI
e2e_write = pytest.mark.skipif(os.getenv("STUDIO_E2E_WRITE") != "1", reason="writes data: set STUDIO_E2E_WRITE=1 in .env to run")
e2e_ai = pytest.mark.skipif(os.getenv("STUDIO_E2E_AI") != "1", reason="uses AI and costs money: set STUDIO_E2E_AI=1 in .env to run")


@e2e_write
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-E2E-001")
def test_admin_creates_a_project_and_assigns_the_eight_roles(token, get):
    me = get("/auth/me")
    stamp = time.strftime("%m%d%H%M%S")
    body = {"key": "QA" + stamp[-6:], "name": f"QA demo project {stamp}", "client": "QA automation", "industry": "Testing",
            "regulations": [], "data_default": "internal"}
    status, project, _ = call("POST", "/projects", token, body=body)
    assert status in (200, 201), f"create project returned {status}: {str(project)[:200]}"
    members = [{"user_id": me["id"], "roles": list(PROJECT_ROLES)}]
    status, data, _ = call("PUT", f"/projects/{project['id']}/members", token, body=members)
    assert status in (200, 204), f"set members returned {status}: {str(data)[:200]}"
    saved = get(f"/projects/{project['id']}")["members"]
    assert {r for m in saved for r in m["roles"]} >= set(PROJECT_ROLES)


@e2e_ai
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-E2E-002")
@pytest.mark.parametrize("text,expected", [
    ("Build a new vendor management portal from scratch for our procurement team", "pdlc"),
    ("Add a download-as-PDF button to the existing invoice screen of our finance app", "enhancement"),
], ids=["new-product", "enhancement"])
def test_home_page_requirement_suggests_the_right_workflow(token, get, projects, text, expected):
    project = next(p for p in projects if p["key"] == "ACME")
    status, data, _ = call("POST", f"/projects/{project['id']}/intake", token, body={"text": text})
    assert status in (200, 201), f"intake returned {status}: {str(data)[:200]}"
    assert expected in json.dumps(data).lower(), f"expected the '{expected}' workflow to be suggested, got: {json.dumps(data)[:300]}"
