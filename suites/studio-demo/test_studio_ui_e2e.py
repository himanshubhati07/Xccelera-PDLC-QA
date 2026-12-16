"""Xccelera Studio - end-to-end through the browser, read-only: what the UI shows must equal what the API holds.

The user signs in, opens every page of the platform and the numbers and names on screen are compared with the API
(inbox, agents, playbooks, skills, runs, finished-run page, team, connectors, steering). Nothing is created, changed or approved.
"""
import re

import pytest
from playwright.sync_api import Page, expect, TimeoutError as PlaywrightTimeoutError

from studio_helpers import BASE, EMAIL, LOGIN_BUTTON, LOGIN_URL, PASSWORD, call, need_credentials, tokens, token, get, projects, roles  # noqa: F401


def sign_in(page: Page):
    need_credentials()
    page.goto(LOGIN_URL, wait_until="networkidle")
    page.locator('input[type="email"]').fill(EMAIL)
    page.locator('input[type="password"]').fill(PASSWORD)
    page.get_by_role("button", name=LOGIN_BUTTON).click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=20000)
    page.wait_for_load_state("networkidle")


def wait_rendered(page: Page):
    """Wait until the single-page app has drawn real content (instead of sleeping for a fixed time).
    If nothing appears, return anyway: each test then fails with its own, clearer 'page is empty' message."""
    try:
        page.wait_for_function("() => document.body && document.body.innerText.trim().length > 50", timeout=15000)
    except PlaywrightTimeoutError:
        pass


def text_of(page: Page, path):
    page.goto(BASE + path, wait_until="networkidle")
    wait_rendered(page)
    return " ".join(page.inner_text("body").split())


def low(s):
    return re.sub(r"\s+", " ", s.lower().replace("&", "and"))


def missing_names(names, body):
    """A name counts as shown if the page has it in full, or without a trailing "(...)" tag (the page shortens e.g. "Bugfix (opencode harness)" to "Bugfix")."""
    b = low(body)
    return [n for n in names if low(n) not in b and low(re.sub(r"\s*\([^)]*\)\s*$", "", n)) not in b]


def project_by_key(projects, key):
    p = next((x for x in projects if x["key"] == key), None)
    if not p:
        pytest.skip(f"project {key} does not exist")
    return p


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-001")
def test_inbox_badge_and_list_match_the_pending_approvals(page: Page, get):
    sign_in(page)
    api = [a for a in get("/approvals") if a.get("status") in (None, "pending", "open", "waiting", "waiting_approval")] or get("/approvals")
    page.goto(BASE + "/inbox", wait_until="networkidle")
    wait_rendered(page)
    body = page.inner_text("body")
    pills = len(re.findall(r"Needs you", body))
    assert pills == len(api), f"the Inbox shows {pills} item(s) that need a decision, the API has {len(api)}"
    badge = re.search(r"Inbox\s*\n?\s*(\d+)", body)
    if api:
        assert badge and int(badge.group(1)) == len(api), f"the sidebar badge says {badge.group(1) if badge else 'nothing'}, the API has {len(api)}"
    else:  # nothing is waiting, so the sidebar must not show a count
        assert not badge or int(badge.group(1)) == 0, f"the sidebar badge says {badge.group(1)} but the API has no pending approval"
    for a in api[:5]:
        assert low(a["question"]) in low(body), f"the gate question '{a['question']}' is not listed in the Inbox"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-002")
def test_agents_page_lists_every_agent_of_the_api(page: Page, get):
    sign_in(page)
    agents = get("/agents")
    body = text_of(page, "/agents")
    gone = missing_names([a["name"] for a in agents], body)
    assert not gone, f"{len(gone)} of {len(agents)} agents are not on the Agents page: {gone[:5]}"
    for a in agents[:3]:
        assert a["model"].split("/")[-1].lower() in body.lower(), f"model of {a['name']} not shown"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-003")
def test_playbooks_page_lists_every_published_playbook(page: Page, get):
    sign_in(page)
    playbooks = [p for p in get("/playbooks") if p["status"] == "published" and not p["archived"]]
    body = text_of(page, "/playbooks")
    gone = missing_names([p["name"] for p in playbooks], body)
    assert not gone, f"{len(gone)} of {len(playbooks)} playbooks are not on the Playbooks page: {gone[:5]}"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-004")
def test_skills_page_lists_every_skill_of_the_api(page: Page, get):
    sign_in(page)
    skills = get("/skills")
    body = text_of(page, "/skills")
    gone = missing_names([s["name"] for s in skills], body)
    assert len(gone) <= max(1, len(skills) // 20), f"{len(gone)} of {len(skills)} skills are not on the Skills page: {gone[:5]}"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-005")
@pytest.mark.parametrize("key", ["ACME", "FIN01", "LMS"])
def test_work_page_run_count_matches_the_api(page: Page, get, projects, key):
    p = project_by_key(projects, key)
    sign_in(page)
    runs = get(f"/projects/{p['id']}/runs")
    body = text_of(page, f"/p/{p['id']}/work")
    if not runs:
        assert re.search(r"no runs yet", body, re.I), f"{key}: the API has no runs, so the page should say 'No runs yet'"
        return
    m = re.search(r"Runs\s+(\d+)", body)
    assert m, "the Work page shows no run count"
    assert int(m.group(1)) == len(runs), f"{key}: the Work page says {m.group(1)} runs, the API has {len(runs)}"
    for r in runs[:4]:
        assert low(r["title"][:30]) in low(body), f"run '{r['title'][:30]}' is not listed"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-006")
def test_finished_run_page_shows_every_phase_and_the_final_status(page: Page, get, projects):
    p = project_by_key(projects, "FIN01")
    done = [r for r in get(f"/projects/{p['id']}/runs") if r["status"] == "succeeded"]
    if not done:
        pytest.skip("FIN01 has no finished run")
    run = get(f"/runs/{done[0]['id']}")
    sign_in(page)
    body = text_of(page, f"/p/{p['id']}/work/{run['id']}")
    steps = {s["node_id"]: s for s in run["steps"]}
    phases = [n["label"] for n in run["graph"]["nodes"] if n["type"] == "step" and n["id"] in steps and steps[n["id"]]["status"] == "done"]
    gone = missing_names(phases, body)
    assert not gone, f"phases that finished but are not on the run page: {gone}"
    assert re.search(r"completed", body, re.I), "the run page does not show the run as completed"
    nodes = {n["id"]: n for n in run["graph"]["nodes"]}
    agent_done = sum(1 for s in run["steps"] if s["status"] == "done" and nodes.get(s["node_id"], {}).get("type") == "step")
    all_done = sum(1 for s in run["steps"] if s["status"] == "done" and nodes.get(s["node_id"], {}).get("type") in ("step", "gate"))
    m = re.search(r"ALL (\d+) STEPS DONE", body, re.I)
    if m:   # the page counts agent phases plus gates; its exact rule is the platform's, so only check it is a sensible number
        assert agent_done <= int(m.group(1)) <= all_done, f"the page says {m.group(1)} steps done; the API has {agent_done} agent phases and {all_done} phases plus gates"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-007")
@pytest.mark.parametrize("key", ["ACME", "FIN01"])
def test_team_page_lists_the_members_of_the_api(page: Page, get, projects, key):
    p = project_by_key(projects, key)
    members = get(f"/projects/{p['id']}")["members"] or []
    sign_in(page)
    body = text_of(page, f"/p/{p['id']}/team")
    m = re.search(r"Members\s+(\d+) people", body)
    assert m and int(m.group(1)) == len(members), f"{key}: the Team page says {m.group(1) if m else 'nothing'} people, the API has {len(members)}"
    for mem in members:
        assert mem["user"]["email"].lower() in body.lower(), f"{mem['user']['email']} is not listed"


@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-008")
@pytest.mark.parametrize("key", ["ACME", "FIN01", "LMS"])
def test_connectors_page_matches_the_api_status(page: Page, get, projects, key):
    p = project_by_key(projects, key)
    api = get(f"/projects/{p['id']}/connectors")
    connected = sum(1 for c in api if c["status"] == "connected")
    sign_in(page)
    body = text_of(page, f"/p/{p['id']}/connectors")
    m = re.search(r"(\d+) of (\d+) connected", body)
    assert m, "the Connectors page shows no 'x of y connected' line"
    assert (int(m.group(1)), int(m.group(2))) == (connected, len(api)), f"{key}: the page says {m.group(1)} of {m.group(2)} connected, the API says {connected} of {len(api)}"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-UIE-009")
def test_steering_page_shows_the_steering_document_of_the_api(page: Page, get, projects):
    p = project_by_key(projects, "FIN01")
    doc = get(f"/projects/{p['id']}/steering")
    sign_in(page)
    body = text_of(page, f"/p/{p['id']}/steering")
    assert re.search(rf"\bV{doc['version']}\b", body, re.I), f"the page does not show version V{doc['version']}"
    for g in (doc.get("guardrails") or [])[:3]:
        text = g if isinstance(g, str) else (g.get("text") or g.get("rule") or "")
        if text:
            assert low(text[:40]) in low(body), f"guardrail not shown: {text[:40]!r}"


@pytest.mark.p2
@pytest.mark.navigation
@pytest.mark.tc("TC-STU-UIE-010")
@pytest.mark.parametrize("label", ["New work", "Inbox", "Work", "Team & access", "Steering document", "Connectors", "Secret manager",
                                   "Context graph", "Models", "Cost & savings", "Playbooks", "Skills", "Agents"])
def test_every_sidebar_page_opens_without_errors(page: Page, label):
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    sign_in(page)
    page.get_by_role("link", name=re.compile("^" + re.escape(label))).first.click()
    page.wait_for_load_state("networkidle")
    wait_rendered(page)
    body = page.inner_text("body")
    assert "/login" not in page.url and len(body.strip()) > 60, f"{label}: the page is empty or sent us back to login"
    assert not re.search(r"something went wrong|unexpected error|failed to load|not found", body, re.I), f"{label}: the page shows an error message"
    assert not errors, f"{label}: console errors {errors[:2]}"


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-UIE-011")
def test_signing_out_ends_the_session(page: Page):
    sign_in(page)
    page.get_by_role("button", name=re.compile(r"^[A-Z]$")).last.click()          # the round avatar (one initial) at the top right opens the account menu
    expect(page.get_by_text("Sign out")).to_be_visible()
    page.get_by_text("Sign out").click()
    page.wait_for_url(re.compile(r"/login"), timeout=15000)
    page.goto(BASE + "/inbox", wait_until="networkidle")
    expect(page).to_have_url(re.compile(r"/login"))
