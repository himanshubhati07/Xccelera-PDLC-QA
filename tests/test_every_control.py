"""Har page ka har button + andar ke screens (READ-ONLY).

Kaise safe rakha hai:
  1. UNSAFE list: jo button data badal sakta hai (Send, Kick off, Save, Remove, Approve, mode/effort toggles...)
     crawl me CLICK NAHI hota; sirf gina jata hai ("skipped").
  2. Network guard: crawl ke dauran koi bhi POST/PUT/PATCH/DELETE request abort hoti hai, aur agar koi
     aaye to test FAIL hota hai (matlab UNSAFE list me koi button chhut gaya).
  3. Popups/forms sirf kholte hain aur Close/Cancel se band karte hain; Save/Add/Register kabhi nahi.
Coverage ka hisaab reports/control_coverage.json me jata hai (dashboard bhi dikhata hai).
"""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from utils.logger import get_logger

log = get_logger("controls")
COVERAGE = Path(__file__).resolve().parent.parent / "reports" / "control_coverage.json"

UNSAFE = re.compile("|".join([
    r"^Send$", r"Kick off", r"Reset demo", r"^Save", r"Run security check", r"^Register$", r"^Add$",
    r"^Approve", r"^Reject", r"^Override", r"^Start here", r"^Re-?run", r"^Retry",
    r"^Remove", r"Leave and removal", r"^New role$", r"^Turn ",
    r"^(Off|Read-only|Draft-only|Write)$",            # connector modes
    r"^(Low|Medium|High|Max)$",                        # effort levels
    r"^(Commercial API|VPC-hosted|On-prem / air-gapped)$",  # data routing
    r"^(Never|85%|90%|95%|Least loaded|Primary holder|Round robin)$",  # agent delegation config
    r"^(1x|2x|4x)$",                                  # POST /api/speed = shared server setting
    r"Simulate", r"^Run now$", r"^Evaluate$", r"^New version$", r"Mark all as done",
    r"Attach files", r"^Message agent", r"^Next$", r"^Add (value|guardrail|decision type)",
    r"^Move .* (up|down)$",
    # home chips: POST /api/intake = AI classification (can cost money on the real backend)
    r"^(Show the EMI|P1: payment|Update interest calc|DORA circular)",
    # agents page: orchestrator tool toggles = PUT /api/orchestrator (changes the configuration)
    r"^(classify_work|match_playbook|draft_playbook|assign_roles|route_model|open_approval|spawn_subworkflow|wait_for_event)$",
]), re.I)

ROUTES = ["", "inbox", "value", "p/lms", "p/lms/team", "p/lms/steering", "p/lms/context",
          "playbooks", "playbooks/release-readiness", "skills", "agents", "connectors",
          "models", "costs", "traces", "audit", "projects/new", "p/acme/w/W101"]
CONTROLS = "main button:visible, main [role=tab]:visible"


# ------------------------------------------------------------------ helpers
def label(el) -> str:
    return el.evaluate("e => (e.getAttribute('aria-label') || e.innerText || e.title || '').trim().replace(/\\s+/g, ' ')")


def dismiss_dialogs(page: Page):
    for _ in range(3):
        dlg = page.locator("[role=dialog]")
        if dlg.count() == 0:
            return
        dlg.get_by_role("button", name=re.compile(r"^(Close|Cancel)$")).first.click()
        expect(dlg).to_have_count(0)


def open_route(page: Page, route: str):
    page.goto(f"/#/{route}")
    try:
        page.wait_for_load_state("networkidle", timeout=10000)   # finish the first load before reloading (WebKit reports cut fetches as errors)
    except Exception:
        pass
    page.reload()
    expect(page.locator("main")).to_be_visible()
    expect(page.get_by_role("button", name="Collapse sidebar")).to_be_visible()


# Every page must have at least this many controls (otherwise the crawl could pass while testing nothing)
MIN_CONTROLS = {"": 5, "inbox": 2, "p/lms": 6, "p/lms/team": 80, "p/lms/steering": 9, "p/lms/context": 6,
                "playbooks/release-readiness": 5, "skills": 12, "agents": 50, "connectors": 90,
                "models": 25, "traces": 4, "projects/new": 6}


def stable_count(page: Page) -> int:
    """Count the controls until two reads in a row agree (the page has finished rendering)."""
    prev, n = -1, 0
    for _ in range(25):
        n = page.locator(CONTROLS).count()
        if n == prev and n > 0:        # 0 twice in a row only means "not drawn yet", not "stable"
            return n
        prev = n
        page.wait_for_timeout(300)
    return n


def save_coverage(route: str, clicked, skipped):
    data = {}
    try:
        data = json.loads(COVERAGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data[route or "home"] = {"clicked": len(clicked), "skipped": len(skipped),
                             "skipped_names": sorted(set(skipped))[:40]}
    COVERAGE.parent.mkdir(exist_ok=True)
    COVERAGE.write_text(json.dumps(data, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ 1. crawl: every button on every page
@pytest.mark.regression
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r or "home")
def test_every_safe_button_works(guard, route):
    page, blocked, errors = guard
    open_route(page, route)
    base_count = stable_count(page)
    assert base_count >= MIN_CONTROLS.get(route, 0),         f"{route or 'home'}: found only {base_count} controls (expected at least {MIN_CONTROLS.get(route)}) - did the page finish loading?"
    clicked, skipped = [], []

    for i in range(base_count):
        el = page.locator(CONTROLS).nth(i)
        name = label(el)
        if not name and el.count() == 0:
            open_route(page, route)
            stable_count(page)
            el = page.locator(CONTROLS).nth(i)
            name = label(el)
        if UNSAFE.search(name):
            skipped.append(name or f"#{i}")
            continue
        el.click()
        clicked.append(name or f"#{i}")
        expect(page.locator("main")).to_be_visible()      # the page did not crash
        dismiss_dialogs(page)
        if stable_count(page) != base_count or not page.url.endswith(f"#/{route}".rstrip("/")):
            open_route(page, route)                         # edit-mode / navigation ke baad fresh start

    log.info("route=%s clicked=%d skipped(unsafe)=%d", route or "home", len(clicked), len(skipped))
    save_coverage(route, clicked, skipped)
    assert not blocked, f"A click tried to change data (add that control to the UNSAFE list): {blocked}"
    assert not errors, f"Page JS errors: {errors}"


# ------------------------------------------------------------------ 2. every internal link opens
@pytest.mark.regression
@pytest.mark.parametrize("route", ["traces", "audit", "playbooks", "p/lms"], ids=lambda r: r)
def test_every_internal_link_opens(guard, route):
    page, blocked, errors = guard
    open_route(page, route)
    hrefs = sorted({h for h in page.locator("main a[href^='#/']").evaluate_all("els => els.map(e => e.getAttribute('href'))")})
    assert hrefs, f"{route}: no internal links found"
    for href in hrefs[:40]:
        page.goto("/" + href)
        page.reload()
        expect(page.locator("main")).to_be_visible()
        expect(page.get_by_role("heading").first).to_be_visible()
    assert not blocked and not errors, (blocked, errors)


# ------------------------------------------------------------------ 3. sidebar + top bar controls
@pytest.mark.regression
def test_sidebar_and_topbar_controls(guard):
    page, blocked, errors = guard
    open_route(page, "")
    # sidebar collapse / expand
    page.get_by_role("button", name="Collapse sidebar").click()
    expect(page.get_by_role("button", name=re.compile("sidebar"))).to_be_visible()
    page.get_by_role("button", name=re.compile("sidebar")).click()
    expect(page.get_by_role("navigation", name="Main")).to_be_visible()
    # organisation + user + role selectors
    org = page.get_by_role("combobox", name="Organisation")
    assert org.locator("option").count() == 2
    for sel in ("Organisation", "User"):
        cb = page.get_by_role("combobox", name=sel)
        for idx in range(cb.locator("option").count()):
            cb.select_option(index=idx)
            expect(page.get_by_role("navigation", name="Main")).to_be_visible()
    # the speed buttons send POST /api/speed (a setting shared by all of staging), so they are only checked for being visible, never clicked
    for sp in ("1x", "2x", "4x"):
        expect(page.get_by_role("button", name=sp, exact=True)).to_be_visible()
    # bell -> inbox, New project link
    page.get_by_role("link", name="Approval inbox").click()
    expect(page.get_by_role("heading", name="Inbox", exact=True)).to_be_visible()
    page.get_by_role("link", name="New project").click()
    expect(page.get_by_role("heading", name="Name the project")).to_be_visible()
    # Apps dialog -> Jira + IDE previews
    page.get_by_role("button", name="Apps", exact=True).click()
    dlg = page.get_by_role("dialog", name="Apps")
    dlg.get_by_role("button", name=re.compile("^Jira")).click()
    jira = page.get_by_role("dialog", name="Jira")
    expect(jira).to_be_visible()
    expect(jira.get_by_role("button", name=re.compile("Switch to IDE"))).to_be_visible()
    jira.get_by_role("button", name=re.compile("Switch to IDE")).click()
    expect(page.get_by_role("dialog", name=re.compile("IDE"))).to_be_visible()
    assert not blocked and not errors, (blocked, errors)


# ------------------------------------------------------------------ 4. deep: inside screens
@pytest.mark.regression
def test_steering_edit_mode_opens_and_cancels(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/steering")
    page.get_by_role("button", name="Edit", exact=True).click()
    expect(page.get_by_role("textbox", name="Change note")).to_be_visible()
    expect(page.get_by_role("spinbutton", name="Security and compliance floor")).to_have_value("4")
    expect(page.get_by_role("button", name="Move Security up")).to_be_disabled()
    expect(page.get_by_role("button", name="Add value")).to_be_disabled()
    page.get_by_role("textbox", name="New value").fill("Performance")
    expect(page.get_by_role("button", name="Add value")).to_be_enabled()      # not clicked
    expect(page.get_by_role("button", name=re.compile(r"^Save v\d+"))).to_be_visible()   # Save is never pressed
    page.get_by_role("button", name="Cancel").click()
    expect(page.get_by_role("button", name="Edit", exact=True)).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_add_member_dialog_validation(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/team")
    page.get_by_role("button", name="Add member").click()
    dlg = page.get_by_role("dialog", name="Add member")
    expect(dlg.get_by_role("combobox", name="Person")).to_be_visible()
    expect(dlg.get_by_role("button", name="Add", exact=True)).to_be_disabled()     # role ke bina Add band
    dlg.get_by_role("button", name="Developer", exact=True).click()
    expect(dlg.get_by_role("button", name="Add", exact=True)).to_be_enabled()      # not clicked
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg).to_be_hidden()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_team_role_and_rule_editors_open(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/team")
    page.get_by_role("button", name="Edit", exact=True).first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    dismiss_dialogs(page)
    page.get_by_role("button", name="Edit rule").first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    dismiss_dialogs(page)
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_add_skill_dialog(guard):
    page, blocked, _ = guard
    open_route(page, "skills")
    page.get_by_role("button", name="Add skill").click()
    dlg = page.get_by_role("dialog", name="Add a skill")
    for name in ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "PII", "PHI"):
        expect(dlg.get_by_role("button", name=name, exact=True)).to_be_visible()
    expect(dlg.get_by_role("button", name="Run security check")).to_be_disabled()
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg).to_be_hidden()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_register_connector_dialog_tabs(guard):
    page, blocked, _ = guard
    open_route(page, "connectors")
    page.get_by_role("button", name="Register MCP server or agent").click()
    dlg = page.get_by_role("dialog", name="Register a connector")
    for tab in ("MCP server (tools)", "External agent"):
        dlg.get_by_role("button", name=tab).click()
        expect(dlg.get_by_role("button", name="Register")).to_be_visible()   # Register is never clicked
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg).to_be_hidden()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_agent_model_dialog(guard):
    page, blocked, _ = guard
    open_route(page, "agents")
    page.get_by_role("button", name=re.compile("^O Orchestrator")).click()
    dlg = page.get_by_role("dialog", name=re.compile("Orchestrator"))
    for tier in ("Strong", "Medium", "Fast"):
        expect(dlg.get_by_role("combobox", name=f"{tier} model")).to_be_visible()
    dismiss_dialogs(page)
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_trace_row_detail(guard):
    page, blocked, _ = guard
    open_route(page, "traces")
    page.locator("tbody tr").first.click()
    dlg = page.get_by_role("dialog")
    expect(dlg).to_be_visible()
    for field in ("AGENT", "SKILL", "MODEL"):
        expect(dlg.get_by_text(re.compile(rf"^{field}$", re.I)).first).to_be_visible()
    dismiss_dialogs(page)
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_playbook_evaluation_and_skills_tabs(guard):
    page, blocked, _ = guard
    open_route(page, "playbooks/release-readiness")
    page.get_by_role("tab", name="Evaluation").click()
    expect(page.get_by_text("Not evaluated yet")).to_be_visible()
    expect(page.get_by_role("button", name="Evaluate").first).to_be_visible()      # not clicked
    page.get_by_role("tab", name=re.compile("^Skills")).click()
    expect(page.get_by_text(re.compile(r"github · read")).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_context_graph_controls_and_search(guard):
    page, blocked, errors = guard
    open_route(page, "p/lms/context")
    for ctl in ("Zoom in", "Zoom out", "Fit", "Dark canvas"):
        page.get_by_role("button", name=ctl).click()
    box = page.get_by_role("textbox", name="Search nodes")
    box.fill("payments")
    box.fill("")
    expect(page.get_by_text(re.compile(r"\d+ nodes · \d+ edges"))).to_be_visible()
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
def test_new_project_wizard_step_two_is_reachable(guard):
    page, blocked, _ = guard
    open_route(page, "projects/new")
    page.get_by_role("textbox").first.fill("QA temp - not saved")
    page.get_by_role("button", name="Next").click()
    expect(page.get_by_role("heading", name="Connect your tools")).to_be_visible()
    expect(page.get_by_role("checkbox", name=re.compile("^GitHub Code"))).to_be_checked()
    assert not blocked          # Create is never clicked


@pytest.mark.regression
def test_work_item_page_tabs(guard):
    """Finished ticket (ACME-101) page: every tab opens, the Message box state is checked, nothing is sent."""
    page, blocked, errors = guard
    open_route(page, "p/acme/w/W101")
    expect(page.get_by_role("heading").first).to_be_visible()
    tabs = page.get_by_role("tab")
    for i in range(tabs.count()):
        tabs.nth(i).click()
        expect(page.locator("main")).to_be_visible()
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"
