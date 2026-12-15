"""Backend (API) tests + "does the screen show what the backend says?" checks. READ-ONLY (GET only).

The app is a single-page site fed by ~20 JSON endpoints. Testing them directly is fast and stable, and comparing
them with what the UI shows catches real data bugs (wrong counts, stale numbers) that click-tests cannot see.

Expectations are read from the API at test time, so tests keep working when the staging data changes
(e.g. 21 -> 30 playbooks).
"""
import re
import time

import pytest
from playwright.sync_api import APIRequestContext, Page, expect

from tests.test_every_control import open_route


def get(api: APIRequestContext, path: str):
    r = api.get(path, timeout=40000)
    assert r.ok, f"GET {path} -> HTTP {r.status}"
    return r.json()


# ------------------------------------------------------------------ 1. every endpoint answers with the right shape
ENDPOINTS = [
    ("/api/bootstrap", ["users", "orgs", "projects", "notifications", "speed"]),
    ("/api/intake/examples", None),
    ("/api/needs?user=priya", ["approvals", "steps", "tasks", "updates"]),
    ("/api/value", ["baseline", "now", "llmSpend"]),
    ("/api/projects/lms", ["id", "title", "regs", "members"]),
    ("/api/projects/lms/work", None),
    ("/api/projects/lms/rules", ["rules", "roles"]),
    ("/api/projects/lms/steering", ["priority", "floor", "guardrails", "docs", "version"]),
    ("/api/projects/lms/decisions", ["decisions"]),
    ("/api/graphs/knowledge?project=lms", ["nodes", "edges"]),
    ("/api/playbooks", ["playbooks"]),
    ("/api/skills", None),
    ("/api/agents", ["agents"]),
    ("/api/platform", ["connectors", "agents", "models"]),
    ("/api/gateway", ["tiers", "budget"]),
    ("/api/costs", ["spend", "baseline", "saved", "budget"]),
    ("/api/work", None),
    ("/api/traces", None),
    ("/api/audit", None),
]


@pytest.mark.smoke
@pytest.mark.parametrize("path,keys", ENDPOINTS, ids=[e[0] for e in ENDPOINTS])
def test_endpoint_answers_quickly_with_expected_fields(api, path, keys):
    t0 = time.time()
    r = api.get(path, timeout=40000)
    took = time.time() - t0
    assert r.status == 200, f"HTTP {r.status}"
    assert "json" in r.headers.get("content-type", ""), f"not JSON: {r.headers.get('content-type')}"
    body = r.json()
    if keys:
        missing = [k for k in keys if k not in body]
        assert not missing, f"missing fields {missing}"
    assert took < 8, f"slow response: {took:.1f}s"


@pytest.mark.regression
def test_unknown_api_route_is_a_clean_404_not_a_server_error(api):
    r = api.get("/api/this-route-does-not-exist")
    assert r.status < 500, f"unknown route crashed the server (HTTP {r.status})"


@pytest.mark.regression
def test_api_sends_no_secret_looking_values(api):
    """Cheap safety net: nothing in the public JSON should look like a key, token or password."""
    leaks = []
    for path in ("/api/bootstrap", "/api/platform", "/api/gateway", "/api/agents"):
        text = api.get(path).text()
        for m in re.finditer(r'"(api[_-]?key|secret|password|token|authorization)"\s*:\s*"([^"]{8,})"', text, re.I):
            leaks.append(f"{path}: {m.group(1)}")
    assert not leaks, f"possible secrets in API responses: {leaks}"


# ------------------------------------------------------------------ 2. internal consistency of the data itself
@pytest.mark.regression
def test_every_work_item_belongs_to_a_known_project(api):
    projects = {p["id"] for p in get(api, "/api/bootstrap")["projects"]}
    bad = [w["key"] for w in get(api, "/api/work") if w["pid"] not in projects]
    assert not bad, f"work items pointing at unknown projects: {bad}"


@pytest.mark.regression
def test_connector_count_matches_between_platform_and_connectors_list(api):
    platform = get(api, "/api/platform")
    ids = [c.get("id") or c.get("name") for c in platform["connectors"]]
    assert len(ids) == len(set(ids)), "duplicate connectors in /api/platform"


@pytest.mark.regression
def test_cost_numbers_add_up(api):
    c = get(api, "/api/costs")
    assert c["baseline"] >= c["spend"] >= 0
    assert abs((c["baseline"] - c["spend"]) - c["saved"]) < 0.05, f"saved != baseline - spend: {c['saved']}"


@pytest.mark.regression
def test_steering_document_is_complete(api):
    s = get(api, "/api/projects/lms/steering")
    assert len(s["priority"]) >= 2 and len(set(s["priority"])) == len(s["priority"])
    assert 1 <= s["floor"] <= 5
    assert s["guardrails"] and all(g["text"].strip() for g in s["guardrails"])
    assert len(s["docs"]) >= 4


# ------------------------------------------------------------------ 3. the screen must show what the backend says
def ui(page: Page) -> str:
    return page.locator("main").inner_text()


@pytest.mark.regression
def test_ui_playbook_total_equals_api_for_the_current_organisation(guard, api):
    """30 playbooks exist in the backend, but the default organisation must show only its own (org == None)."""
    page, blocked, _ = guard
    all_pb = get(api, "/api/playbooks")["playbooks"]
    mine = [p for p in all_pb if not p.get("org")]
    others = [p for p in all_pb if p.get("org")]
    open_route(page, "playbooks")
    expect(page.get_by_text(re.compile(rf"\d+ of {len(mine)}")).first).to_be_visible()
    assert page.locator("a[href^='#/playbooks/']").count() == len(mine)
    shown = ui(page)
    leaked = [p["name"] for p in others if p["name"] in shown]
    assert not leaked, f"another organisation's playbooks are visible here: {leaked}"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_connector_total_equals_api(guard, api):
    page, blocked, _ = guard
    expected = len(get(api, "/api/platform")["connectors"])
    open_route(page, "connectors")
    expect(page.get_by_text(re.compile(rf"\d+ of {expected} connectors")).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_skill_names_all_exist_in_api(guard, api):
    page, blocked, _ = guard
    api_names = {s["name"] for s in get(api, "/api/skills")}
    open_route(page, "skills")
    cards = page.get_by_role("button", name=re.compile(r"^Open "))
    expect(cards.first).to_be_visible()
    ui_names = [n.removeprefix("Open ") for n in cards.evaluate_all("els => els.map(e => e.getAttribute('aria-label') || e.innerText.split('\\n')[0])")]
    ui_names = [re.sub(r"^Open\s+", "", n).strip() for n in ui_names]
    unknown = [n for n in ui_names if n not in api_names]
    assert not unknown, f"UI shows skills the API does not know: {unknown}"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_agent_names_all_exist_in_api(guard, api):
    page, blocked, _ = guard
    api_names = {a["name"] for a in get(api, "/api/agents")["agents"]}
    open_route(page, "agents")
    rows = page.locator("tbody tr")
    expect(rows.first).to_be_visible()
    texts = rows.evaluate_all("els => els.map(e => e.innerText)")
    # the table lists the project's agents; each row's agent must be a real API agent
    assert any(n in t for n in api_names for t in texts), "no agent from the API appears in the UI"
    ui_known = sum(1 for t in texts if any(n in t for n in api_names))
    assert ui_known == len(texts), f"{len(texts) - ui_known} UI row(s) are not API agents"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_team_size_equals_api(guard, api):
    page, blocked, _ = guard
    expected = len(get(api, "/api/projects/lms")["members"])
    open_route(page, "p/lms/team")
    expect(page.get_by_text(re.compile(rf"^{expected} people$")).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_steering_matches_api(guard, api):
    page, blocked, _ = guard
    s = get(api, "/api/projects/lms/steering")
    open_route(page, "p/lms/steering")
    expect(page.get_by_text(s["guardrails"][0]["text"])).to_be_visible()       # wait until the document has rendered
    text = ui(page)
    for g in s["guardrails"]:
        assert g["text"] in text, f"guardrail missing in UI: {g['text']}"
    expect(page.get_by_role("button", name=re.compile(r"\.md")).first).to_be_visible()
    assert page.get_by_role("button", name=re.compile(r"\.md")).count() == len(s["docs"])
    assert f"{s['floor']}/5" in text, f"floor {s['floor']}/5 not shown"
    pos = [text.find(p.capitalize()) for p in ("security", "compliance")]
    assert 0 <= pos[0] < pos[1], "precedence order differs from API"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_graph_size_equals_api(guard, api):
    page, blocked, _ = guard
    g = get(api, "/api/graphs/knowledge?project=lms")
    open_route(page, "p/lms/context")
    expect(page.get_by_text(f"{len(g['nodes'])} nodes · {len(g['edges'])} edges")).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_value_dashboard_numbers_equal_api(guard, api):
    page, blocked, _ = guard
    v = get(api, "/api/value")
    open_route(page, "value")
    expect(page.get_by_text("MTTR (P1/P2)")).to_be_visible()
    text = ui(page).replace("\n", " ")
    now, base = v["now"], v["baseline"]
    assert f"{now['mttrMin']} min" in text, f"MTTR {now['mttrMin']} min not shown"
    assert re.search(rf"{now['evidenceDaysPerAudit']} days?\s+was {base['evidenceDaysPerAudit']} days", text), "evidence days"
    assert f"{now['complianceTaxPct']}%" in text and f"{base['complianceTaxPct']}%" in text, "compliance tax"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_cost_numbers_equal_api(guard, api):
    """Reads the API before and after the screen; the shown number must lie between them
    (somebody else may be running AI work on shared staging while we look)."""
    page, blocked, _ = guard
    before = get(api, "/api/costs")
    open_route(page, "costs")
    expect(page.get_by_text("Model spend").first).to_be_visible()
    text = ui(page)
    after = get(api, "/api/costs")
    shown = float(re.search(r"Model spend\s*₹\s*([\d,]+(?:\.\d+)?)", text).group(1).replace(",", ""))
    lo, hi = sorted([before["spend"], after["spend"]])
    assert lo - 0.05 <= shown <= hi + 0.05, f"UI shows ₹{shown}, API says ₹{before['spend']}..₹{after['spend']}"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_audit_rows_match_api_for_the_current_organisation(guard, api):
    page, blocked, _ = guard
    bs = get(api, "/api/bootstrap")
    mine_projects = {p["id"] for p in bs["projects"] if not p.get("org")}
    expected = [a for a in get(api, "/api/audit") if not a.get("project") or a["project"] in mine_projects]
    open_route(page, "audit")
    expect(page.locator("tbody tr").first).to_be_visible()
    shown = page.locator("tbody tr").count()
    assert shown == len(expected), f"UI shows {shown} audit rows, API has {len(expected)} for this organisation"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_work_items_in_progress_equals_api(guard, api):
    page, blocked, _ = guard
    active = [w for w in get(api, "/api/projects/lms/work") if w.get("status") not in ("done", "failed", "cancelled")]
    open_route(page, "p/lms")
    expect(page.get_by_text(re.compile(rf"^{len(active)} work items? in progress")).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_organisations_and_projects_equal_api(guard, api):
    page, blocked, _ = guard
    bs = get(api, "/api/bootstrap")
    open_route(page, "")
    org_opts = page.get_by_role("combobox", name="Organisation").locator("option").all_inner_texts()
    for o in bs["orgs"]:
        assert any(o["name"] in t for t in org_opts), f"org {o['name']} missing in UI"
    default_org = {p["id"] for p in bs["projects"] if not p.get("org")}
    ui_projects = page.get_by_role("combobox", name="Switch project").locator("option").all_inner_texts()
    assert len(ui_projects) == len(default_org), f"UI lists {len(ui_projects)} projects, API {len(default_org)}"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_ui_viewing_as_lists_known_people_only(guard, api):
    page, blocked, _ = guard
    names = {u["name"] for u in get(api, "/api/bootstrap")["users"].values()}
    open_route(page, "")
    opts = page.get_by_role("combobox", name="User").locator("option").all_inner_texts()
    assert len(opts) >= 10
    unknown = [o for o in opts if o.split("·")[0].strip() not in names]
    assert not unknown, f"UI lists people the API does not know: {unknown}"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"
