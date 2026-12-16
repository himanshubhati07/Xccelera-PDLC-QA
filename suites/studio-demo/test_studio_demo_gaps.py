"""Xccelera Studio - the parts of the demo PDF that need more than a quick read.

Part 1  Run quality  (read-only, runs today): verifier, Atlassian/Figma per phase, outputs shown in Org B, run health, phase timing.
Part 2  Roles        (needs one account per role in .env: STUDIO_ROLE_<ROLE>_EMAIL / _PASSWORD).
Part 3  Org B        (needs STUDIO_ORGB_EMAIL / STUDIO_ORGB_PASSWORD). Org B is a READ-ONLY showcase of finished runs: these tests only read.
Part 4  Journeys     (browser; need the onboarding / invite pages to exist; selectors are written from the PDF wording and must be
                      adjusted once the pages ship).
Part 5  Full run     (STUDIO_E2E_FULL=1 + role accounts + STUDIO_E2E_PROJECT_KEY: starts a REAL run per workflow, approves every gate
                      as the named role, waits for the finish. Uses AI and writes data.)

A test that cannot run yet says exactly what it is waiting for (skip reason). Nothing here approves a gate unless STUDIO_E2E_WRITE=1
or STUDIO_E2E_FULL=1 is set.
"""
import json
import os
import re
import time
from datetime import datetime

import pytest
from playwright.sync_api import Page, expect

from studio_helpers import API, BASE, call, login, need_credentials, tokens, token, get, projects, roles, role_tokens, orgb_token  # noqa: F401
from test_studio_demo_pdf import WORKFLOWS, PROJECT_ROLES, norm  # noqa: F401  (same spec, same names)

PHASE_MAX_MIN = float(os.getenv("STUDIO_PHASE_MAX_MIN", "30"))
CONNECTOR_FAILURE = re.compile(r"\b(401|403)\b|unauthori[sz]ed|forbidden|ECONNRESET|connection lost|timed? ?out|rate limit", re.I)
FAKE_DONE = re.compile(r"no-go|nothing was deployed|not deployed|did not deploy|deployment (was )?blocked", re.I)


def iso(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def finished_runs(get, projects, key=None):
    """[(project, run detail)] for succeeded runs (of one playbook when key is given)."""
    out = []
    for p in projects:
        for r in get(f"/projects/{p['id']}/runs"):
            if r["status"] == "succeeded" and (key is None or r["playbook_key"] == key):
                out.append((p, get(f"/runs/{r['id']}")))
    return out


def need_run(get, projects, workflow):
    runs = finished_runs(get, projects, WORKFLOWS[workflow][0])
    if not runs:
        pytest.skip(f"no finished '{workflow}' run yet (see TC-STU-RDY-004); this check starts working as soon as one exists")
    return runs


WF_IDS = ["new-product-build", "feature-enhancement"]


# ================================================================================================ Part 1: run quality
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-VER-001")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_a_verifier_checks_the_work_of_every_phase(get, workflow):
    """PDF p.1: AI agents do the work 'with a verifier checking every step'. A verifier must exist in the platform
    (an agent, a skill or a step of the workflow whose name or description says it verifies)."""
    pb = get(f"/playbooks/{WORKFLOWS[workflow][0]}")["published"]
    node_text = " ".join(f"{n['label']} {n.get('description', '')} {n.get('skill_key') or ''} {n.get('agent_key') or ''}" for n in pb["flow"]["nodes"])
    agent_text = " ".join(f"{a['key']} {a['name']} {a['description']}" for a in get("/agents"))
    skill_text = " ".join(f"{s['key']} {s['name']}" for s in get("/skills"))
    found = [w for w, t in (("workflow", node_text), ("agents", agent_text), ("skills", skill_text)) if re.search(r"\bverif(y|ier|ication)\b", t, re.I)]
    assert found, f"{workflow}: the PDF says a verifier checks every step, but no verifier agent, skill or step exists on the platform"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-VER-002")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_every_finished_phase_records_what_was_checked(get, projects, workflow):
    """Evidence of checking: each completed agent phase stores measurable signals (counts, a verdict) and no phase was accepted with zero attempts."""
    problems = []
    for p, run in need_run(get, projects, workflow):
        nodes = {n["id"]: n for n in run["graph"]["nodes"]}
        for st in run["steps"]:
            n = nodes.get(st["node_id"], {})
            if n.get("type") == "step" and st["status"] == "done":
                if not st["signals"]:
                    problems.append(f"{run['title'][:30]!r}: phase '{n['label']}' recorded no check results")
                if st["attempts"] < 1:
                    problems.append(f"phase '{n['label']}' is done with 0 attempts")
    assert not problems, "; ".join(problems[:6])


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-INT-001")
@pytest.mark.parametrize("skill,connector,why", [
    ("requirements", "atlassian", "PRD and user stories are drafted in Jira/Confluence"),
    ("sprint-planning", "atlassian", "sprint tasks become Jira tickets"),
    ("ux-design", "figma", "UI/UX designs are made in Figma"),
])
def test_phases_that_need_atlassian_or_figma_declare_them(get, skill, connector, why):
    """PDF p.1: 'using Atlassian and Figma where the phase needs them'."""
    s = next((x for x in get("/skills") if x["key"] == skill), None)
    assert s, f"skill {skill} does not exist"
    connectors = {t["connector"] for t in s["tools"]}
    assert connector in connectors, f"skill '{skill}' does not use {connector} ({why}); it uses {sorted(connectors)}"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-INT-002")
def test_projects_that_run_workflows_have_atlassian_and_figma_connected(get, projects):
    """A project that has started real runs must have the connectors those phases use, or the phase output is empty."""
    bad = []
    for p in projects:
        runs = [r for r in get(f"/projects/{p['id']}/runs") if r["status"] != "cancelled"]
        if not runs:
            continue
        con = {c["key"]: c["status"] for c in get(f"/projects/{p['id']}/connectors")}
        for need in ("atlassian", "figma"):
            if con.get(need) != "connected":
                bad.append(f"{p['key']}: {need} is '{con.get(need)}' but {len(runs)} run(s) exist")
    assert not bad, "; ".join(bad)


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-RUN-001")
def test_finished_runs_report_no_connector_or_agent_errors(get, projects):
    problems = []
    for p, run in finished_runs(get, projects):
        for st in run["steps"]:
            text = (st.get("summary") or "")
            if CONNECTOR_FAILURE.search(text):
                problems.append(f"{p['key']} '{run['title'][:28]}' phase {st['node_id']}: {CONNECTOR_FAILURE.search(text).group(0)!r} in its summary")
        errors = [e for e in get(f"/runs/{run['id']}/events") if e["kind"] == "error"]
        if errors:
            problems.append(f"{p['key']} '{run['title'][:28]}': {len(errors)} error event(s), first: {errors[0]['message'][:110]}")
    assert not problems, "a run was marked succeeded although it hit errors: " + " | ".join(problems[:4])


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-RUN-002")
def test_succeeded_run_does_not_contradict_its_release_verdict(get, projects):
    problems = []
    for p, run in finished_runs(get, projects):
        nodes = {n["id"]: n for n in run["graph"]["nodes"]}
        for st in run["steps"]:
            n = nodes.get(st["node_id"], {})
            if n.get("deploy") and FAKE_DONE.search(st.get("summary") or ""):
                problems.append(f"{p['key']} '{run['title'][:30]}': status is 'succeeded' but the release says: {(st['summary'] or '')[:120]!r}")
    assert not problems, " | ".join(problems)


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-OUT-001")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
@pytest.mark.parametrize("what,skills", [("requirements / PRD", {"requirements"}),
                                         ("architecture / design document", {"architecture"}),
                                         ("sprint plan", {"sprint-planning"})])
def test_org_b_run_shows_the_phase_document(get, projects, workflow, what, skills):
    """PDF p.3: Org B shows each finished phase's output such as the PRD and the architecture document."""
    for p, run in need_run(get, projects, workflow):
        nodes = {n["id"]: n for n in run["graph"]["nodes"]}
        wanted = [n["id"] for n in nodes.values() if n.get("skill_key") in skills]
        if not wanted:
            pytest.skip(f"{workflow} has no {what} phase")
        have = {a["node_id"] for a in run["artifacts"]}
        assert any(w in have for w in wanted), f"'{run['title'][:40]}' has no {what} output document (phases: {wanted})"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-OUT-002")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_org_b_run_shows_figma_designs(get, projects, workflow):
    """PDF p.3: the Figma designs are shown from the finished UI/UX phase."""
    problems = []
    for p, run in need_run(get, projects, workflow):
        nodes = {n["id"]: n for n in run["graph"]["nodes"]}
        ux = [st for st in run["steps"] if nodes.get(st["node_id"], {}).get("skill_key") == "ux-design"]
        if not ux or ux[0]["status"] != "done":
            problems.append(f"'{run['title'][:30]}': the UI/UX phase was not run, so there are no Figma designs to show")
            continue
        blob = json.dumps(ux[0]["signals"]).lower() + (ux[0].get("summary") or "").lower()
        if "figma.com" not in blob and "figma" not in json.dumps(ux[0]["signals"]).lower():
            problems.append(f"'{run['title'][:30]}': the UI/UX phase has no Figma file or link in its result")
    assert not problems, " | ".join(problems)


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-OUT-003")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_org_b_run_shows_jira_tickets(get, projects, workflow):
    """PDF p.3: the Jira tickets are shown from the finished sprint-planning phase."""
    problems = []
    for p, run in need_run(get, projects, workflow):
        nodes = {n["id"]: n for n in run["graph"]["nodes"]}
        created = 0
        for st in run["steps"]:
            if nodes.get(st["node_id"], {}).get("skill_key") in ("sprint-planning", "requirements"):
                sig = st["signals"] or {}
                created += int(sig.get("jira_issues_created") or sig.get("jira_tickets_created") or sig.get("tickets_created") or 0)
        if not created:
            problems.append(f"'{run['title'][:34]}': no Jira ticket was created (jira_issues_created = 0)")
    assert not problems, " | ".join(problems)


@pytest.mark.p2
@pytest.mark.performance
@pytest.mark.tc("TC-STU-TIME-001")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_no_phase_in_a_finished_run_took_longer_than_the_limit(get, projects, workflow):
    """PDF p.3: 'agents can take several minutes on a phase'. Several minutes is fine; hours are not (limit STUDIO_PHASE_MAX_MIN, default 30)."""
    slow, longest = [], (0, "")
    for p, run in need_run(get, projects, workflow):
        for st in run["steps"]:
            a, b = iso(st.get("started_at")), iso(st.get("finished_at"))
            if a and b:
                mins = (b - a).total_seconds() / 60
                longest = max(longest, (mins, st["node_id"]))
                if mins > PHASE_MAX_MIN:
                    slow.append(f"{st['node_id']} {mins:.0f} min")
    assert not slow, f"phases slower than {PHASE_MAX_MIN:.0f} min: {slow} (longest {longest[0]:.1f} min)"


# =================================================================================================== Part 2: roles
def need_roles(role_tokens, roles_needed):
    missing = [r for r in roles_needed if r not in role_tokens]
    if missing:
        pytest.skip("no account for role(s) " + ", ".join(missing) + ": add STUDIO_ROLE_<ROLE>_EMAIL / _PASSWORD to .env (one person per role)")


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ROLE-001")
@pytest.mark.parametrize("role", list(PROJECT_ROLES))
def test_each_role_account_can_log_in_and_holds_its_role(role_tokens, projects, role):
    need_roles(role_tokens, [role])
    status, me, _ = call("GET", "/auth/me", role_tokens[role])
    assert status == 200
    held = {r for m in me["memberships"] for r in m["roles"]}
    assert role in held, f"{me['email']} signed in but holds no '{role}' role in any project (has {sorted(held)})"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ROLE-002")
@pytest.mark.parametrize("role", list(PROJECT_ROLES))
def test_role_account_sees_only_its_own_projects(role_tokens, projects, role):
    need_roles(role_tokens, [role])
    _, me, _ = call("GET", "/auth/me", role_tokens[role])
    status, visible, _ = call("GET", "/projects", role_tokens[role])
    assert status == 200
    mine = {m["project_id"] for m in me["memberships"]}
    if not me["is_admin"]:
        assert {p["id"] for p in visible} <= mine, "this account can see projects it is not a member of"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ROLE-003")
@pytest.mark.skipif(os.getenv("STUDIO_E2E_WRITE") != "1", reason="tries a forbidden approval; if the platform is wrong it would really approve. Set STUDIO_E2E_WRITE=1")
def test_a_person_without_the_gate_role_cannot_approve(role_tokens, get):
    need_roles(role_tokens, ["qa"])
    pending = [a for a in get("/approvals") if a.get("status") in (None, "pending", "open", "waiting") and "qa" not in a["roles"]]
    if not pending:
        pytest.skip("no pending approval without the QA role to try")
    status, data, _ = call("POST", f"/approvals/{pending[0]['id']}/decision", role_tokens["qa"], body={"decision": "approve", "comment": "QA automation: must be refused"})
    assert status in (401, 403), f"a QA person approved a gate that needs {pending[0]['roles']} (HTTP {status})"


# ==================================================================================================== Part 3: Org B
@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-ORG-001")
def test_the_two_organisations_cannot_see_each_others_data(get, projects, orgb_token):
    s, b_projects, _ = call("GET", "/projects", orgb_token)
    assert s == 200 and b_projects, "Org B admin sees no projects"
    a_ids, b_ids = {p["id"] for p in projects}, {p["id"] for p in b_projects}
    assert not a_ids & b_ids, f"projects visible to both organisations: {sorted(a_ids & b_ids)[:3]}"
    s, _, _ = call("GET", f"/projects/{next(iter(b_ids))}", __import__("studio_helpers").login()[1]["access_token"])
    assert s in (403, 404), f"Org A admin opened an Org B project (HTTP {s})"
    s, _, _ = call("GET", f"/projects/{next(iter(a_ids))}", orgb_token)
    assert s in (403, 404), f"Org B admin opened an Org A project (HTTP {s})"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-ORG-002")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_org_b_has_both_workflows_finished_with_all_approvals(orgb_token, workflow):
    """PDF p.3: the showcase. Read-only: finished run, every output, every approval and who approved it."""
    key = WORKFLOWS[workflow][0]
    _, projs, _ = call("GET", "/projects", orgb_token)
    runs = [(p, r) for p in projs for r in call("GET", f"/projects/{p['id']}/runs", orgb_token)[1] if r["playbook_key"] == key and r["status"] == "succeeded"]
    assert runs, f"Org B has no finished '{workflow}' run"
    run = call("GET", f"/runs/{runs[0][1]['id']}", orgb_token)[1]
    open_gates = [a["question"] for a in run["approvals"] if a["status"] != "approved"]
    assert not open_gates, f"Org B run has gates that are not approved: {open_gates}"
    assert run["artifacts"], "Org B run has no output documents"
    nodes = {n["id"]: n for n in run["graph"]["nodes"]}
    with_output = {a["node_id"] for a in run["artifacts"]}
    empty = [nodes[s["node_id"]]["label"] for s in run["steps"]
             if nodes.get(s["node_id"], {}).get("type") == "step" and s["status"] == "done" and not nodes[s["node_id"]].get("deploy") and s["node_id"] not in with_output]
    assert not empty, f"Org B phases without an output document to show: {empty}"
    nobody = [a["question"] for a in run["approvals"] if not (a.get("votes") or a.get("decisions") or a.get("approvers"))]
    assert not nobody, f"Org B gates that do not show who approved them: {nobody}"


@pytest.mark.p3
@pytest.mark.functional
@pytest.mark.tc("TC-STU-ORG-003")
def test_user_can_switch_between_organisations_in_the_ui(page: Page):
    """PDF p.3: 'we switch to Org B ... and back to Org A'. Org B is only a place to show finished data, so a second login in another
    browser window is an acceptable way to do it; a switcher in the UI is nice to have (hence P3)."""
    if not os.getenv("STUDIO_ORGB_EMAIL"):
        pytest.skip("Org B is not configured in .env")
    need_credentials()
    from studio_helpers import EMAIL, LOGIN_BUTTON, LOGIN_URL, PASSWORD
    page.goto(LOGIN_URL, wait_until="networkidle")
    page.locator('input[type="email"]').fill(EMAIL)
    page.locator('input[type="password"]').fill(PASSWORD)
    page.get_by_role("button", name=LOGIN_BUTTON).click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=20000)
    switcher = page.get_by_role("button", name=re.compile(r"organi[sz]ation|org\b|workspace|tenant", re.I))
    expect(switcher.first, "no organisation switcher in the header or sidebar").to_be_visible(timeout=8000)


# ================================================================================================= Part 4: journeys
write_ok = pytest.mark.skipif(os.getenv("STUDIO_E2E_WRITE") != "1", reason="creates an organisation / account: set STUDIO_E2E_WRITE=1")


@write_ok
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-JNY-001")
def test_admin_onboards_an_organisation_and_invites_members(page: Page):
    """PDF p.1 step 1. Fill the onboarding page with a domain, a type and invite e-mails. Selectors follow the PDF wording."""
    stamp = time.strftime("%m%d%H%M")
    page.goto(BASE + "/onboarding", wait_until="networkidle")
    assert "not found" not in page.inner_text("body").lower(), "the onboarding page does not exist yet"
    page.get_by_label(re.compile(r"domain", re.I)).fill(f"qa-{stamp}.example.com")
    type_box = page.get_by_label(re.compile(r"(organi[sz]ation )?type", re.I))
    if type_box.evaluate("e => e.tagName") == "SELECT":
        type_box.select_option(index=1)
    else:
        type_box.fill("Software")
    page.get_by_label(re.compile(r"invite|e-?mail", re.I)).first.fill(f"qa.member.{stamp}@example.com")
    page.get_by_role("button", name=re.compile(r"create|continue|next|invite|finish", re.I)).first.click()
    page.wait_for_load_state("networkidle")
    expect(page.locator("body")).to_contain_text(re.compile(r"invited|invitation sent|welcome|dashboard", re.I), timeout=15000)


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-JNY-002")
@pytest.mark.skipif(not (os.getenv("STUDIO_INVITE_LINK") and os.getenv("STUDIO_INVITE_PASSWORD")),
                    reason="open the invite e-mail, copy its link into STUDIO_INVITE_LINK and choose STUDIO_INVITE_PASSWORD in .env")
def test_invited_member_signs_up_and_lands_on_an_empty_dashboard(page: Page):
    """PDF p.1 step 2: a member opens the invite e-mail, signs up and lands on an empty dashboard."""
    page.goto(os.environ["STUDIO_INVITE_LINK"], wait_until="networkidle")
    assert "not found" not in page.inner_text("body").lower(), "the invite link opens a 'Not Found' page"
    for box in page.locator('input[type="password"]').all():
        box.fill(os.environ["STUDIO_INVITE_PASSWORD"])
    name = page.get_by_label(re.compile(r"name", re.I))
    if name.count():
        name.first.fill("QA Member")
    page.get_by_role("button", name=re.compile(r"sign ?up|create|join|accept|continue", re.I)).first.click()
    page.wait_for_url(lambda u: "/login" not in u and "invite" not in u, timeout=20000)
    body = page.inner_text("body").lower()
    assert re.search(r"no projects|nothing here|get started|empty|not a member|waiting", body), "the new member does not land on an empty dashboard"


# =============================================================================================== Part 5: full run
full = pytest.mark.skipif(os.getenv("STUDIO_E2E_FULL") != "1", reason="starts a REAL run (AI cost, writes data). Set STUDIO_E2E_FULL=1, STUDIO_E2E_PROJECT_KEY and the role accounts in .env")
REQUIREMENTS = {
    "New product build": "Build a new vendor onboarding portal from scratch where suppliers register, upload documents and track approval status",
    "Feature enhancement": "Add a download-as-PDF button to the existing invoice screen of the finance app",
}
PHASE_TIMEOUT_MIN = float(os.getenv("STUDIO_PHASE_TIMEOUT_MIN", "20"))
RUN_TIMEOUT_MIN = float(os.getenv("STUDIO_RUN_TIMEOUT_MIN", "150"))


def approve_pending(admin, role_tokens, run_id, log):
    """Approve every pending gate of this run as the named role(s). Returns the number of decisions made."""
    done = 0
    for a in call("GET", "/approvals", admin)[1]:
        if a["run_id"] != run_id or a.get("status") not in (None, "pending", "open", "waiting"):
            continue
        q = a.get("quorum") or {}
        needed = list(q.get("of") or a["roles"])[: q.get("k") or 1]
        for role in needed:
            assert role in role_tokens, f"gate '{a['question']}' needs the '{role}' role but there is no account for it in .env"
            st, data, _ = call("POST", f"/approvals/{a['id']}/decision", role_tokens[role],
                               body={"decision": "approve", "comment": "QA automation: approved as " + role, "as_role": role})
            assert st in (200, 201), f"approving '{a['question']}' as {role} returned HTTP {st}: {str(data)[:150]}"
            log.append((a["question"], role))
            done += 1
    return done


@full
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-E2E-010")
@pytest.mark.parametrize("workflow", list(WORKFLOWS), ids=WF_IDS)
def test_full_run_from_requirement_to_health_check(get, projects, role_tokens, token, workflow):
    """The whole demo for one workflow: requirement, suggested workflow, kick off, every phase, every gate approved by its role, release, health check."""
    key, spec = WORKFLOWS[workflow]
    need_roles(role_tokens, sorted({r for _, gates in spec for roles_, _ in gates for r in roles_}))
    pkey = os.getenv("STUDIO_E2E_PROJECT_KEY")
    assert pkey, "set STUDIO_E2E_PROJECT_KEY to the demo project key (a project you are happy to add runs to)"
    project = next(p for p in projects if p["key"] == pkey)
    text = REQUIREMENTS[workflow]

    st, intake, _ = call("POST", f"/projects/{project['id']}/intake", token, body={"text": text})
    assert st in (200, 201), f"intake returned HTTP {st}: {str(intake)[:160]}"
    assert intake.get("recommended") == key, f"for this requirement the platform recommends '{intake.get('recommended')}', the demo expects '{key}'"

    st, run, _ = call("POST", f"/projects/{project['id']}/runs", token,
                      body={"title": f"QA demo - {workflow} - {time.strftime('%d %b %H:%M')}", "request": text, "playbook_key": key, "intake_id": intake["id"]})
    assert st in (200, 201), f"kick off returned HTTP {st}: {str(run)[:160]}"

    log, started, last_move, last_state = [], time.time(), time.time(), ""
    while True:
        cur = get(f"/runs/{run['id']}")
        sig = f"{cur['status']}|{cur['current_node_id']}|{len(cur['approvals'])}|{sum(1 for s in cur['steps'] if s['status'] == 'done')}"
        if sig != last_state:
            last_state, last_move = sig, time.time()
        if cur["status"] in ("succeeded", "failed", "cancelled"):
            break
        if cur["status"] == "waiting_approval" and approve_pending(token, role_tokens, run["id"], log):
            last_move = time.time()
        assert time.time() - last_move < PHASE_TIMEOUT_MIN * 60, f"no progress for {PHASE_TIMEOUT_MIN:.0f} min at '{cur['current_node_id']}' ({cur['status']})"
        assert time.time() - started < RUN_TIMEOUT_MIN * 60, f"the run did not finish within {RUN_TIMEOUT_MIN:.0f} min"
        time.sleep(10)

    assert cur["status"] == "succeeded", f"the run ended as '{cur['status']}' at '{cur['current_node_id']}': {cur.get('error')}"
    roles_used = {q for _, q in log}
    assert roles_used, "no gate was approved: the run never waited for a person"
    nodes = {n["id"]: n for n in cur["graph"]["nodes"]}
    executed = [s for s in cur["steps"] if nodes.get(s["node_id"], {}).get("type") == "step" and s["status"] == "done"]
    assert len(executed) == len(spec), f"{len(executed)} phases finished, the PDF has {len(spec)}"
    with_output = {a["node_id"] for a in cur["artifacts"]}
    missing = [nodes[s["node_id"]]["label"] for s in executed if s["node_id"] not in with_output and not nodes[s["node_id"]].get("deploy")]
    assert not missing, f"phases without an output document: {missing}"
    assert all(a["status"] == "approved" for a in cur["approvals"]), "a gate is not approved at the end"
    errors = [e["message"][:100] for e in get(f"/runs/{run['id']}/events") if e["kind"] == "error"]
    assert not errors, f"error events during the run: {errors[:2]}"
    health = [n for n in cur["graph"]["nodes"] if n["type"] == "gate" and n["kind"] != "H"][-1]
    assert any(s["node_id"] == health["id"] and s["status"] in ("done", "approved", "passed") for s in cur["steps"]), "the automatic health check did not pass"
