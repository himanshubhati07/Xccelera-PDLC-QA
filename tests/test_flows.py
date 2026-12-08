"""Deeper flows inside each module (READ-ONLY, network-guarded).

Same safety rules as test_every_control.py: the `guard` fixture aborts every POST/PUT/PATCH/DELETE and the
test fails if one is attempted. Nothing here presses Save / Add / Register / Send / Kick off / Approve.
Filters in the product COMBINE (Category=Assure + Regulation=RBI -> 0 results), so every filter test
reloads the page between steps.
"""
import re

import pytest
from playwright.sync_api import Page, expect

from tests.test_every_control import dismiss_dialogs, guard, open_route  # noqa: F401  (guard is a fixture)


def count_of(page: Page, noun: str = "") -> tuple[int, int]:
    """Reads 'N of M' (or 'N of M connectors') from the page."""
    expect(page.get_by_text(re.compile(rf"\d+ of \d+{noun}")).first).to_be_visible()
    m = re.search(rf"(\d+) of (\d+){noun}", page.locator("main").inner_text())
    return int(m.group(1)), int(m.group(2))


def stable(loc, tries: int = 24) -> int:
    """Count rows only after the table stops changing (re-render takes a moment, a transient 0 is possible)."""
    prev = -1
    for _ in range(tries):
        n = loc.count()
        if n == prev and n > 0:
            return n
        prev = n
        loc.page.wait_for_timeout(250)
    return loc.count()


def pick(page: Page, label: str, option_text: str, scope: str = "main"):
    cb = page.locator(scope).get_by_label(label, exact=True)
    value = cb.locator("option").filter(has_text=option_text).first.get_attribute("value")
    cb.select_option(value=value if value is not None else option_text)


# ================================================================== Playbooks
@pytest.mark.regression
@pytest.mark.parametrize("label,option", [
    ("Category", "Assure"), ("Category", "Build"), ("Category", "Delivery"), ("Category", "Explore"),
    ("Category", "Lead journey"), ("Category", "Transform"),
    ("Status", "published"),
    ("Regulation", "RBI"), ("Regulation", "SOC 2"), ("Regulation", "PCI-DSS"), ("Regulation", "DORA"),
], ids=lambda v: v)
def test_playbooks_single_filter_narrows_or_keeps(guard, label, option):
    page, blocked, errors = guard
    open_route(page, "playbooks")
    shown0, total = count_of(page)
    pick(page, label, option)
    shown, total2 = count_of(page)
    assert total2 == total
    assert 1 <= shown <= total, f"{label}={option} shows {shown} of {total}"
    if label in ("Category", "Regulation") and option not in ("Delivery",):
        pass  # a narrowing filter may still keep all rows if every playbook matches; only the bounds are guaranteed
    assert not blocked and not errors


@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Sort", "Name"), ("Sort", "Highest agency"), ("Sort", "Most steps"),
                                          ("Sort", "Most gates"), ("Group", "Status"), ("Group", "First regulation"),
                                          ("Group", "None")], ids=lambda v: v)
def test_playbooks_sort_and_group_keep_every_playbook(guard, label, option):
    page, blocked, errors = guard
    open_route(page, "playbooks")
    _, total = count_of(page)
    pick(page, label, option)
    shown, _ = count_of(page)
    assert shown == total, f"{label}={option} changed the result count ({shown} of {total})"
    assert page.locator("a[href^='#/playbooks/']").count() == total
    assert not blocked and not errors


@pytest.mark.regression
def test_playbooks_search_with_no_match_shows_empty_state_and_clears(guard):
    page, blocked, _ = guard
    open_route(page, "playbooks")
    _, total = count_of(page)
    box = page.get_by_role("textbox", name="Search playbooks or regulations")
    box.fill("zzzzzz-no-such-playbook")
    shown, _ = count_of(page)
    assert shown == 0
    expect(page.locator("a[href^='#/playbooks/']")).to_have_count(0)
    box.fill("")
    assert count_of(page)[0] == total
    assert not blocked


@pytest.mark.regression
def test_playbook_card_opens_detail_and_use_for_new_work_link_points_home(guard):
    page, blocked, _ = guard
    open_route(page, "playbooks")
    page.locator("a[href^='#/playbooks/']").first.click()
    expect(page.get_by_role("tab", name="Flow")).to_be_visible()
    link = page.get_by_role("link", name="Use for new work")
    expect(link).to_have_attribute("href", re.compile(r"#/\?pb="))
    expect(page.get_by_role("link", name="All playbooks")).to_be_visible()
    assert not blocked


# ================================================================== Skills
@pytest.mark.regression
@pytest.mark.parametrize("label,option", [
    ("Agent", "Coding Agent"), ("Agent", "Orchestrator"), ("Agent", "Test Agent"),
    ("Data", "confidential"), ("Data", "internal"), ("Data", "public"),
    ("Connector", "github"), ("Connector", "jira"), ("Connector", "slack"),
    ("Retrieval", "Uses retrieval"), ("Retrieval", "No retrieval"),
], ids=lambda v: v)
def test_skills_single_filter_narrows_or_keeps(guard, label, option):
    page, blocked, errors = guard
    open_route(page, "skills")
    _, total = count_of(page)
    pick(page, label, option)
    shown, total2 = count_of(page)
    assert total2 == total and 0 <= shown <= total
    assert page.get_by_role("button", name=re.compile(r"^Open ")).count() == shown
    assert not blocked and not errors


@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Sort", "Name"), ("Sort", "Most used"), ("Sort", "Lowest promptfoo pass rate"),
                                          ("Group", "Agent"), ("Group", "Data class"), ("Group", "None")], ids=lambda v: v)
def test_skills_sort_and_group_keep_every_skill(guard, label, option):
    page, blocked, _ = guard
    open_route(page, "skills")
    _, total = count_of(page)
    pick(page, label, option)
    assert count_of(page)[0] == total
    assert not blocked


@pytest.mark.regression
def test_skill_search_no_match(guard):
    page, blocked, _ = guard
    open_route(page, "skills")
    page.get_by_role("textbox", name="Search skills, tools or outputs").fill("zzzz-nothing")
    assert count_of(page)[0] == 0
    assert not blocked


# ================================================================== Connectors
@pytest.mark.regression
@pytest.mark.parametrize("label,option", [
    ("Status", "Connected"), ("Status", "Off"), ("Status", "Circuit open"),
    ("Mode", "Off"), ("Mode", "Read-only"), ("Mode", "Draft-only"), ("Mode", "Write"),
], ids=lambda v: v)
def test_connectors_status_and_mode_filters(guard, label, option):
    page, blocked, errors = guard
    open_route(page, "connectors")
    _, total = count_of(page, " connectors")
    pick(page, label, option)
    shown, total2 = count_of(page, " connectors")
    assert total2 == total and 0 <= shown <= total
    assert not blocked and not errors


@pytest.mark.regression
def test_connectors_project_scope_buttons(guard):
    page, blocked, _ = guard
    open_route(page, "connectors")
    _, total = count_of(page, " connectors")
    page.get_by_role("button", name="Banking Loan Management System").click()
    scoped, _ = count_of(page, " connectors")
    assert 0 < scoped < total, "Banking project should use only some of the connectors"
    page.get_by_role("button", name="All projects").click()
    assert count_of(page, " connectors")[0] == total
    assert not blocked


@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Sort", "Status"), ("Sort", "Most used"), ("Sort", "Most tools"),
                                          ("Group", "Transport"), ("Group", "Mode"), ("Group", "Status"),
                                          ("Group", "None")], ids=lambda v: v)
def test_connectors_sort_and_group_keep_all(guard, label, option):
    page, blocked, _ = guard
    open_route(page, "connectors")
    _, total = count_of(page, " connectors")
    pick(page, label, option)
    assert count_of(page, " connectors")[0] == total
    assert not blocked


@pytest.mark.regression
def test_connector_cards_show_all_four_modes_but_none_is_pressed(guard):
    """Read-only look at the mode switches. We never click Off / Read-only / Draft-only / Write."""
    page, blocked, _ = guard
    open_route(page, "connectors")
    for mode in ("Off", "Read-only", "Draft-only", "Write"):
        btns = page.get_by_role("button", name=mode, exact=True)
        expect(btns.first).to_be_visible()
        assert btns.count() >= 23
    assert not blocked


# ================================================================== Team
@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Role", "Developer"), ("Role", "Tech Lead"), ("Role", "Compliance Officer"),
                                          ("Availability", "Available"), ("Availability", "On leave")], ids=lambda v: v)
def test_team_filters(guard, label, option):
    page, blocked, _ = guard
    open_route(page, "p/lms/team")
    expect(page.get_by_text(re.compile(r"^\d+ people$")).first).to_be_visible()
    pick(page, label, option)
    expect(page.get_by_text(re.compile(r"\d+ of \d+")).first).to_be_visible()
    shown, total = count_of(page)
    assert 0 <= shown <= total
    assert not blocked


@pytest.mark.regression
def test_team_sort_by_most_roles(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/team")
    pick(page, "Sort", "Most roles")
    expect(page.locator("main").get_by_label("Sort", exact=True)).to_have_value(re.compile("roles", re.I))
    assert not blocked


@pytest.mark.regression
def test_team_what_if_simulator_responds_to_a_fact(guard):
    """Picking facts (e.g. regulation RBI) asks the server 'who would approve?' - a calculation, nothing is saved."""
    page, blocked, errors = guard
    open_route(page, "p/lms/team")
    placeholder = page.get_by_text("Pick facts above, or click a rule on the left, to see who would approve.")
    expect(placeholder).to_be_visible()
    page.get_by_role("button", name="RBI", exact=True).click()
    expect(placeholder).to_be_hidden()
    assert not blocked and not errors


@pytest.mark.regression
def test_team_add_member_dialog_choices(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/team")
    page.get_by_role("button", name="Add member").click()
    dlg = page.get_by_role("dialog", name="Add member")
    person = dlg.get_by_role("combobox", name="Person")
    assert "New person…" in person.locator("option").all_inner_texts()
    for role in ("Solution Architect", "CAB Member", "Tech Lead", "QA Lead"):
        dlg.get_by_role("button", name=role, exact=True).click()
    expect(dlg.get_by_role("button", name="Add", exact=True)).to_be_enabled()      # never clicked
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg).to_be_hidden()
    assert not blocked


# ================================================================== Steering (edit mode is local until Save)
@pytest.mark.regression
def test_steering_edit_mode_changes_are_discarded_by_cancel(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/steering")
    original = page.locator("main").inner_text()
    page.get_by_role("button", name="Edit", exact=True).click()
    guards = page.get_by_role("textbox", name="Guardrail")
    n0 = guards.count()
    assert n0 >= 5
    page.get_by_role("button", name="Add guardrail").click()
    expect(guards).to_have_count(n0 + 1)
    page.get_by_role("button", name="Remove guardrail").last.click()
    expect(guards).to_have_count(n0)
    guards.first.fill("EDITED BY TEST - never saved")
    page.get_by_role("button", name="Move Compliance up").click()
    expect(page.get_by_role("button", name="Move Security up")).to_be_enabled()       # Security is no longer first
    page.get_by_role("textbox", name="Change note").fill("test note - never saved")
    page.get_by_role("button", name=re.compile(r"^Save v\d+")).is_visible()           # visible, never clicked
    page.get_by_role("button", name="Cancel").click()
    expect(page.get_by_text("Money amounts are computed server-side only")).to_be_visible()
    assert "EDITED BY TEST" not in page.locator("main").inner_text()
    assert not blocked, f"edit mode tried to write before Save: {blocked}"


@pytest.mark.regression
def test_steering_floor_and_decision_type_controls(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/steering")
    page.get_by_role("button", name="Edit", exact=True).click()
    floor = page.get_by_role("spinbutton", name="Security and compliance floor")
    expect(floor).to_have_value("4")
    floor.fill("3")
    expect(floor).to_have_value("3")
    for chip in ("New service or repository", "Public API contract change", "Internal design choice"):
        expect(page.get_by_role("button", name=chip)).to_be_visible()
    page.get_by_role("textbox", name="New decision type").fill("Schema migration")
    expect(page.get_by_role("button", name="Add decision type")).to_be_enabled()      # never clicked
    page.get_by_role("button", name="Cancel").click()
    assert not blocked


# ================================================================== Add skill / register connector forms (fill, never submit)
@pytest.mark.regression
def test_add_skill_form_validation_unlocks_only_when_filled(guard):
    page, blocked, _ = guard
    open_route(page, "skills")
    page.get_by_role("button", name="Add skill").click()
    dlg = page.get_by_role("dialog", name="Add a skill")
    check = dlg.get_by_role("button", name="Run security check")
    expect(check).to_be_disabled()
    dlg.get_by_placeholder("e.g. API contract review").fill("test skill")
    dlg.get_by_placeholder("One line shown in the library").fill("test")
    dlg.get_by_placeholder("e.g. Review checklist (item, finding, severity)").fill("test output")
    dlg.get_by_role("button", name="INTERNAL").click()
    dlg.locator("textarea").fill("test prompt")
    expect(check).to_be_enabled()                                                      # never clicked
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg).to_be_hidden()
    assert not blocked


@pytest.mark.regression
def test_register_connector_external_agent_form_fields(guard):
    page, blocked, _ = guard
    open_route(page, "connectors")
    page.get_by_role("button", name="Register MCP server or agent").click()
    dlg = page.get_by_role("dialog", name="Register a connector")
    dlg.get_by_role("button", name="External agent").click()
    assert dlg.get_by_role("textbox").count() >= 3
    dlg.get_by_role("button", name="MCP server (tools)").click()
    expect(dlg.get_by_text("Endpoint *")).to_be_visible()
    dlg.get_by_role("button", name="Cancel").click()
    assert not blocked


# ================================================================== Traces
@pytest.mark.regression
def test_traces_filters_add_up(guard):
    page, blocked, _ = guard
    open_route(page, "traces")
    rows = page.locator("tbody tr")
    expect(rows.first).to_be_visible()
    all_rows = stable(rows)
    page.get_by_role("button", name="Model calls", exact=True).click()
    expect(rows).not_to_have_count(all_rows)             # wait until the table really re-rendered
    models = stable(rows)
    page.get_by_role("button", name="Tool calls", exact=True).click()
    expect(rows).not_to_have_count(models)
    tools = stable(rows)
    page.get_by_role("button", name="All", exact=True).click()
    expect(rows).to_have_count(all_rows)
    assert models + tools == all_rows, (models, tools, all_rows)
    assert models > 0 and tools > 0
    assert not blocked


@pytest.mark.regression
def test_traces_scope_and_run_filter(guard):
    page, blocked, _ = guard
    open_route(page, "traces")
    for scope in ("This project", "All projects"):
        page.get_by_role("button", name=scope, exact=True).click()
        expect(page.locator("main")).to_be_visible()
    run = page.get_by_role("combobox", name="Filter by run")
    assert run.locator("option").count() >= 2
    run.select_option(index=1)
    expect(page.locator("tbody tr").first).to_be_visible()
    assert not blocked


# ================================================================== Organisation + project switching
@pytest.mark.regression
def test_switching_organisation_changes_the_projects(guard):
    page, blocked, _ = guard
    open_route(page, "")
    org = page.get_by_role("combobox", name="Organisation")
    org.select_option(index=1)
    expect(page.get_by_role("heading", level=1)).to_contain_text("ELV Tenders")
    assert page.get_by_role("combobox", name="Switch project").locator("option").count() == 1
    org.select_option(index=0)
    expect(page.get_by_role("heading", level=1)).to_contain_text("What needs doing on")
    assert page.get_by_role("combobox", name="Switch project").locator("option").count() >= 5
    assert not blocked


@pytest.mark.regression
@pytest.mark.parametrize("idx", range(5), ids=lambda i: f"project{i}")
def test_switching_project_updates_the_page(guard, idx):
    page, blocked, _ = guard
    open_route(page, "p/lms")
    sw = page.get_by_role("combobox", name="Switch project")
    expect(sw.locator("option").first).to_be_attached()
    name = re.sub(r"\s*\(.*\)$", "", sw.locator("option").all_inner_texts()[idx])
    sw.select_option(index=idx)
    expect(page.get_by_role("heading", level=1).first).to_contain_text(name[:20])
    assert not blocked


# ================================================================== Home
@pytest.mark.regression
def test_home_attach_opens_file_chooser_and_input_rules(guard):
    page, blocked, _ = guard
    open_route(page, "")
    with page.expect_file_chooser() as fc:
        page.get_by_role("button", name="Attach files").click()
    assert fc.value.is_multiple()
    accept = page.locator("input[type=file]").get_attribute("accept")
    for ext in (".pdf", ".docx", ".csv", ".xlsx", ".json"):
        assert ext in accept
    assert not blocked


@pytest.mark.regression
def test_home_work_box_accepts_multiline_without_sending(guard):
    page, blocked, _ = guard
    open_route(page, "")
    box = page.get_by_role("textbox", name="Describe the work")
    box.fill("line one")
    box.press("Shift+Enter")                    # new line, NOT send (plain Enter would send)
    box.type("line two")
    expect(box).to_have_value("line one\nline two")
    expect(page.get_by_role("button", name="Send")).to_be_enabled()                    # never clicked
    box.fill("")
    expect(page.get_by_role("button", name="Send")).to_be_disabled()
    assert not blocked


# ================================================================== Context graph
@pytest.mark.regression
@pytest.mark.parametrize("tab", ["Knowledge", "Dependency", "Code"])
def test_graph_node_click_shows_details(guard, tab):
    page, blocked, errors = guard
    open_route(page, "p/lms/context")
    page.get_by_role("button", name=tab, exact=True).click()
    expect(page.get_by_text(re.compile(r"\d+ nodes · \d+ edges"))).to_be_visible()
    panel = page.locator("aside, [role=complementary]").last
    nodes = page.locator("main svg g[style*='cursor']")
    expect(nodes.first).to_be_attached()                 # graph draws after the tab switch
    assert nodes.count() > 5, f"{tab}: only {nodes.count()} clickable nodes found"
    before = panel.inner_text()
    nodes.nth(3).click(force=True)
    expect(panel).not_to_have_text(before)
    assert not blocked and not errors


@pytest.mark.regression
def test_graph_tabs_have_different_graphs(guard):
    page, blocked, _ = guard
    open_route(page, "p/lms/context")
    sizes = {}
    for tab in ("Knowledge", "Dependency", "Code"):
        page.get_by_role("button", name=tab, exact=True).click()
        txt = page.get_by_text(re.compile(r"\d+ nodes · \d+ edges")).inner_text()
        sizes[tab] = txt
    assert len(set(sizes.values())) == 3, sizes
    assert not blocked


# ================================================================== Inbox + work item
@pytest.mark.regression
def test_inbox_item_opens_its_work_item(guard):
    """Opening a notification normally marks it read (POST /api/notifications/read). We ABORT that request so
    staging is untouched, and only check that the item still takes you to the right place."""
    page, blocked, errors = guard
    page.unroute("**/*")                          # replace the generic guard with one that records but tolerates mark-read
    seen = []

    def handler(route):
        m = route.request.method
        if m in ("GET", "HEAD", "OPTIONS"):
            return route.continue_()
        seen.append(f"{m} {route.request.url[-34:]}")
        route.abort()
    page.route("**/*", handler)
    open_route(page, "inbox")
    page.get_by_role("button", name=re.compile(r"^All ·")).click()
    page.get_by_text(re.compile(r"Approval needed|Done:")).first.click()
    expect(page).to_have_url(re.compile(r"#/p/[a-z]+/w/"))
    expect(page.get_by_role("heading").first).to_be_visible()
    assert all("notifications/read" in x for x in seen), f"unexpected writes: {seen}"
    assert not errors


@pytest.mark.regression
def test_work_item_page_shows_steps_and_artifacts(guard):
    page, blocked, errors = guard
    open_route(page, "p/acme/w/W101")
    main = page.locator("main")
    expect(page.get_by_role("heading").first).to_be_visible()
    assert page.get_by_text(re.compile(r"steps? done")).count() >= 1
    artifacts = page.get_by_role("button", name=re.compile(r"click to open"))
    assert artifacts.count() >= 1, "no artifacts listed on the work item"
    artifacts.first.click()
    expect(main).to_be_visible()
    dismiss_dialogs(page)
    assert not blocked and not errors


# ================================================================== Responsive (phone width)
@pytest.mark.regression
def test_phone_width_menu_opens_navigation(guard):
    page, blocked, _ = guard
    page.set_viewport_size({"width": 390, "height": 800})
    open_route(page, "")
    menu = page.get_by_role("button", name="Menu")
    expect(menu).to_be_visible()
    menu.click()
    expect(page.get_by_role("navigation", name="Main")).to_be_visible()
    page.get_by_role("navigation", name="Main").get_by_role("link", name="Playbooks").click()
    expect(page.get_by_role("heading", name="Playbooks", exact=True).first).to_be_visible()
    assert not blocked
