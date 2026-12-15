"""Deeper flows inside each module, written against page objects (see pages/). READ-ONLY and write-guarded.

The `guard` fixture (conftest.py) aborts every POST/PUT/PATCH/DELETE and the test fails if one is attempted.
Nothing here presses Save / Add / Register / Send / Kick off / Approve.

Filters in the product COMBINE (Category=Assure + Regulation=RBI -> 0 results), so every filter test opens the page
fresh. A filter option that no longer exists on staging makes the test SKIP instead of failing.
"""
import re

import pytest
from playwright.sync_api import expect

from pages.app_shell import AppShell
from pages.module_pages import (ConnectorsPage, ContextPage, InboxPage, PlaybookDetailPage, PlaybooksPage, SkillsPage,
                                SteeringPage, TeamPage)
from pages.platform_pages import TracesPage, WorkItemPage


def j(api, path):
    r = api.get(path, timeout=40000)
    assert r.ok, f"GET {path} -> HTTP {r.status}"
    return r.json()


def pick_or_skip(listing, label: str, option: str):
    options = listing.select(label, listing.filter_scope).locator("option").all_inner_texts()
    if not any(option in o for o in options):
        pytest.skip(f"'{label}' has no option '{option}' on staging right now")
    listing.pick(label, option)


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
    pb = PlaybooksPage(page).open_route()
    _, total = pb.shown_total()
    pick_or_skip(pb, label, option)
    shown, total2 = pb.shown_total()
    assert total2 == total and 1 <= shown <= total, f"{label}={option} shows {shown} of {total}"
    assert pb.cards.count() == shown
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Sort", "Name"), ("Sort", "Highest agency"), ("Sort", "Most steps"),
                                          ("Sort", "Most gates"), ("Group", "Status"), ("Group", "First regulation"),
                                          ("Group", "None")], ids=lambda v: v)
def test_playbooks_sort_and_group_keep_every_playbook(guard, label, option):
    page, blocked, errors = guard
    pb = PlaybooksPage(page).open_route()
    _, total = pb.shown_total()
    pick_or_skip(pb, label, option)
    shown, _ = pb.shown_total()
    assert shown == total, f"{label}={option} changed the result count ({shown} of {total})"
    assert pb.cards.count() == total
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
def test_playbooks_search_with_no_match_shows_empty_state_and_clears(guard):
    page, blocked, _ = guard
    pb = PlaybooksPage(page).open_route()
    _, total = pb.shown_total()
    box = pb.search("zzzzzz-no-such-playbook")
    assert pb.shown_total()[0] == 0
    expect(pb.cards).to_have_count(0)
    box.fill("")
    assert pb.shown_total()[0] == total
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_playbook_card_opens_detail_and_use_for_new_work_link_points_home(guard):
    page, blocked, _ = guard
    PlaybooksPage(page).open_route().cards.first.click()
    detail = PlaybookDetailPage(page)
    expect(detail.tab_named("Flow")).to_be_visible()
    expect(detail.use_for_new_work).to_have_attribute("href", re.compile(r"#/\?pb="))
    expect(detail.all_playbooks_link).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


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
    skills = SkillsPage(page).open_route()
    _, total = skills.shown_total()
    pick_or_skip(skills, label, option)
    shown, total2 = skills.shown_total()
    assert total2 == total and 0 <= shown <= total
    assert skills.cards.count() == shown
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Sort", "Name"), ("Sort", "Most used"), ("Sort", "Lowest promptfoo pass rate"),
                                          ("Group", "Agent"), ("Group", "Data class"), ("Group", "None")], ids=lambda v: v)
def test_skills_sort_and_group_keep_every_skill(guard, label, option):
    page, blocked, _ = guard
    skills = SkillsPage(page).open_route()
    _, total = skills.shown_total()
    pick_or_skip(skills, label, option)
    assert skills.shown_total()[0] == total
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_skill_search_no_match(guard):
    page, blocked, _ = guard
    skills = SkillsPage(page).open_route()
    skills.search("zzzz-nothing")
    assert skills.shown_total()[0] == 0
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Connectors
@pytest.mark.regression
@pytest.mark.parametrize("label,option", [
    ("Status", "Connected"), ("Status", "Off"), ("Status", "Circuit open"),
    ("Mode", "Off"), ("Mode", "Read-only"), ("Mode", "Draft-only"), ("Mode", "Write"),
], ids=lambda v: v)
def test_connectors_status_and_mode_filters(guard, label, option):
    page, blocked, errors = guard
    c = ConnectorsPage(page).open_route()
    _, total = c.shown_total()
    pick_or_skip(c, label, option)
    shown, total2 = c.shown_total()
    assert total2 == total and 0 <= shown <= total
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
def test_connectors_project_scope_buttons(guard, api):
    page, blocked, _ = guard
    title = j(api, "/api/projects/lms")["title"]
    c = ConnectorsPage(page).open_route()
    _, total = c.shown_total()
    c.scope_button(title).click()
    scoped, _ = c.shown_total()
    assert 0 < scoped < total, "the project should use only some of the connectors"
    c.scope_button("All projects").click()
    assert c.shown_total()[0] == total
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Sort", "Status"), ("Sort", "Most used"), ("Sort", "Most tools"),
                                          ("Group", "Transport"), ("Group", "Mode"), ("Group", "Status"),
                                          ("Group", "None")], ids=lambda v: v)
def test_connectors_sort_and_group_keep_all(guard, label, option):
    page, blocked, _ = guard
    c = ConnectorsPage(page).open_route()
    _, total = c.shown_total()
    pick_or_skip(c, label, option)
    assert c.shown_total()[0] == total
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_every_connector_card_offers_the_four_modes_but_none_is_clicked(guard, api):
    page, blocked, _ = guard
    n = len(j(api, "/api/platform")["connectors"])
    c = ConnectorsPage(page).open_route()
    for mode in ConnectorsPage.MODES:
        btns = c.mode_buttons(mode)
        expect(btns.first).to_be_visible()
        assert btns.count() >= n, f"{mode}: {btns.count()} buttons for {n} connectors"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Team
@pytest.mark.regression
@pytest.mark.parametrize("label,option", [("Role", "Developer"), ("Role", "Tech Lead"), ("Role", "Compliance Officer"),
                                          ("Availability", "Available"), ("Availability", "On leave")], ids=lambda v: v)
def test_team_filters(guard, label, option):
    page, blocked, _ = guard
    team = TeamPage(page).open_route()
    expect(team.people_count).to_be_visible()
    pick_or_skip(team, label, option)
    shown, total = team.shown_total()
    assert 0 <= shown <= total
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_team_sort_by_most_roles(guard):
    page, blocked, _ = guard
    team = TeamPage(page).open_route()
    pick_or_skip(team, "Sort", "Most roles")
    expect(team.select("Sort")).to_have_value(re.compile("roles", re.I))
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_team_what_if_simulator_responds_to_a_fact(guard):
    """Picking a fact (e.g. regulation RBI) asks the server 'who would approve?': a calculation, nothing is saved."""
    page, blocked, errors = guard
    team = TeamPage(page).open_route()
    expect(team.simulator_placeholder).to_be_visible()
    team.simulator_fact("RBI").click()
    expect(team.simulator_placeholder).to_be_hidden()
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
def test_team_add_member_dialog_choices(guard):
    page, blocked, _ = guard
    dlg = TeamPage(page).open_route().open_add_member()
    assert "New person…" in dlg.person.locator("option").all_inner_texts()
    expect(dlg.add_button).to_be_disabled()                          # no role chosen yet
    for role in ("Solution Architect", "CAB Member", "Tech Lead", "QA Lead"):
        dlg.role(role).click()
    expect(dlg.add_button).to_be_enabled()                           # never clicked
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Steering (edit mode is local until Save)
@pytest.mark.regression
def test_steering_edit_mode_changes_are_discarded_by_cancel(guard):
    page, blocked, _ = guard
    st = SteeringPage(page).open_route()
    st.enter_edit()
    n0 = st.guardrails.count()
    assert n0 >= 1
    st.add_guardrail.click()
    expect(st.guardrails).to_have_count(n0 + 1)
    st.remove_guardrail.last.click()
    expect(st.guardrails).to_have_count(n0)
    st.guardrails.first.fill("EDITED BY TEST - never saved")
    st.move("Compliance", "up").click()
    expect(st.move("Security", "up")).to_be_enabled()                # Security is no longer first
    st.change_note.fill("test note - never saved")
    expect(st.save_button).to_be_visible()                           # visible, never clicked
    st.cancel()
    assert "EDITED BY TEST" not in st.text()
    expect(st.guardrails).to_have_count(0)                           # back in read mode
    assert not blocked, f"edit mode tried to write before Save: {blocked}"


@pytest.mark.regression
def test_steering_floor_and_decision_type_controls(guard):
    page, blocked, _ = guard
    st = SteeringPage(page).open_route().enter_edit()
    st.floor.fill("3")
    expect(st.floor).to_have_value("3")
    for chip in ("New service or repository", "Public API contract change", "Internal design choice"):
        expect(st.decision_chip(chip)).to_be_visible()
    st.new_decision_type_box.fill("Schema migration")
    expect(st.add_decision_type_button).to_be_enabled()              # never clicked
    st.cancel()
    expect(st.guardrails).to_have_count(0)
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Add skill / register connector forms (fill, never submit)
@pytest.mark.regression
def test_add_skill_form_validation_unlocks_only_when_filled(guard):
    page, blocked, _ = guard
    dlg = SkillsPage(page).open_route().open_add_skill()
    expect(dlg.security_check_button).to_be_disabled()
    dlg.fill_required()
    expect(dlg.security_check_button).to_be_enabled()                # never clicked
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_register_connector_external_agent_form_fields(guard):
    page, blocked, _ = guard
    dlg = ConnectorsPage(page).open_route().open_register()
    dlg.button("External agent").click()
    assert dlg.root.get_by_role("textbox").count() >= 3
    dlg.button("MCP server (tools)").click()
    expect(dlg.root.get_by_text("Endpoint *")).to_be_visible()
    expect(dlg.register_button).to_be_visible()                      # never clicked
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Traces
@pytest.mark.regression
def test_traces_filters_add_up(guard):
    page, blocked, _ = guard
    tr = TracesPage(page).open_route()
    expect(tr.rows.first).to_be_visible()
    all_rows = tr.stable_count(tr.rows)
    tr.filter_tab("Model calls").click()
    expect(tr.rows).not_to_have_count(all_rows)                      # wait until the table really re-rendered
    models = tr.stable_count(tr.rows)
    tr.filter_tab("Tool calls").click()
    expect(tr.rows).not_to_have_count(models)
    tools = tr.stable_count(tr.rows)
    tr.filter_tab("All").click()
    expect(tr.rows).to_have_count(all_rows)
    assert models + tools == all_rows, (models, tools, all_rows)
    assert models > 0 and tools > 0
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_traces_scope_and_run_filter(guard):
    page, blocked, _ = guard
    tr = TracesPage(page).open_route()
    for scope in ("This project", "All projects"):
        tr.filter_tab(scope).click()
        expect(tr.main).to_be_visible()
    assert tr.run_filter.locator("option").count() >= 2
    tr.run_filter.select_option(index=1)
    expect(tr.rows.first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Organisation + project switching
@pytest.mark.regression
def test_switching_organisation_changes_the_projects(guard, api):
    page, blocked, _ = guard
    bs = j(api, "/api/bootstrap")
    if len(bs["orgs"]) < 2:
        pytest.skip("only one organisation on staging")
    other = bs["orgs"][1]["id"]
    other_titles = [p["title"] for p in bs["projects"] if p.get("org") == other]
    shell = AppShell(page).open_route("")
    shell.org_select.select_option(index=1)
    expect(page.get_by_role("heading", level=1).first).to_contain_text(other_titles[0][:18])
    assert len(shell.project_names()) == len(other_titles)
    shell.org_select.select_option(index=0)
    expect(page.get_by_role("heading", level=1).first).to_contain_text("What needs doing on")
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
@pytest.mark.parametrize("idx", range(8), ids=lambda i: f"project{i}")
def test_switching_project_updates_the_page(guard, idx):
    page, blocked, _ = guard
    shell = AppShell(page).open_route("p/lms")
    names = shell.project_names()
    if idx >= len(names):
        pytest.skip(f"only {len(names)} projects in this organisation")
    name = re.sub(r"\s*\(.*\)$", "", names[idx])
    shell.project_switch.select_option(index=idx)
    expect(page.get_by_role("heading", level=1).first).to_contain_text(name[:20])
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Home
@pytest.mark.regression
def test_home_attach_opens_file_chooser_and_input_rules(guard):
    page, blocked, _ = guard
    AppShell(page).open_route("")
    with page.expect_file_chooser() as fc:
        page.get_by_role("button", name="Attach files").click()
    assert fc.value.is_multiple()
    accept = page.locator("input[type=file]").get_attribute("accept")
    for ext in (".pdf", ".docx", ".csv", ".xlsx", ".json"):
        assert ext in accept
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_home_work_box_accepts_multiline_without_sending(guard):
    page, blocked, _ = guard
    AppShell(page).open_route("")
    box = page.get_by_role("textbox", name="Describe the work")
    send = page.get_by_role("button", name="Send")
    box.fill("line one")
    box.press("Shift+Enter")                    # new line, NOT send (a plain Enter would send)
    box.type("line two")
    expect(box).to_have_value("line one\nline two")
    expect(send).to_be_enabled()                                     # never clicked
    box.fill("")
    expect(send).to_be_disabled()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Context graph
@pytest.mark.regression
@pytest.mark.parametrize("tab", ContextPage.TABS)
def test_graph_node_click_shows_details(guard, tab):
    page, blocked, errors = guard
    graph = ContextPage(page).open_route()
    graph.graph_tab(tab).click()
    expect(graph.size_text).to_be_visible()
    expect(graph.nodes.first).to_be_attached()                       # the graph draws after the tab switch
    assert graph.nodes.count() > 5, f"{tab}: only {graph.nodes.count()} clickable nodes found"
    before = graph.side_panel.inner_text()
    graph.nodes.nth(3).click(force=True)
    expect(graph.side_panel).not_to_have_text(before)
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


@pytest.mark.regression
def test_graph_tabs_have_different_graphs(guard):
    page, blocked, _ = guard
    graph = ContextPage(page).open_route()
    sizes, previous = {}, None
    for tab in ContextPage.TABS:
        graph.graph_tab(tab).click()
        if previous is not None:
            expect(graph.size_text).not_to_have_text(previous)       # wait until the new graph replaced the old one
        previous = sizes[tab] = graph.size_text.inner_text()
    assert len(set(sizes.values())) == len(ContextPage.TABS), sizes
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Inbox + work item
@pytest.mark.regression
def test_inbox_item_opens_its_work_item(guard):
    """Opening a notification normally marks it read (POST /api/notifications/read). We ABORT that request so
    staging stays untouched, and only check that the item still takes you to the right place."""
    page, blocked, errors = guard
    page.unroute("**/*")                          # replace the generic guard with one that tolerates mark-read
    seen = []

    def handler(route):
        if route.request.method in ("GET", "HEAD", "OPTIONS"):
            return route.continue_()
        seen.append(f"{route.request.method} {route.request.url[-34:]}")
        route.abort()
    page.route("**/*", handler)
    InboxPage(page).open_route().open_first_notification()
    expect(page).to_have_url(re.compile(r"#/p/[a-z]+/w/"))
    expect(page.get_by_role("heading").first).to_be_visible()
    assert all("notifications/read" in x for x in seen), f"unexpected writes: {seen}"
    # The site sometimes throws "Failed to fetch" when WE abort the mark-read request above. That is caused by
    # the test's own safety net, not a bug, so it is ignored (any other JS error still fails the test).
    own_abort = bool(seen)
    unexpected = [e for e in errors if not (own_abort and "Failed to fetch" in e)]
    assert not unexpected, f"JS errors on the page: {unexpected}"


@pytest.mark.regression
def test_work_item_page_shows_steps_and_artifacts(guard, done_item):
    page, blocked, errors = guard
    item = WorkItemPage(page, *done_item).open_route()
    expect(page.get_by_role("heading").first).to_be_visible()
    assert item.steps_done.count() >= 1
    assert item.artifacts.count() >= 1, "no artifacts listed on the work item"
    item.artifacts.first.click()
    expect(item.main).to_be_visible()
    item.dismiss_dialogs()
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"


# ================================================================== Responsive (phone width)
@pytest.mark.regression
def test_phone_width_menu_opens_navigation(guard):
    page, blocked, _ = guard
    page.set_viewport_size({"width": 390, "height": 800})
    shell = AppShell(page).open_route("")
    expect(shell.menu_button).to_be_visible()
    shell.menu_button.click()
    expect(shell.nav).to_be_visible()
    shell.nav_link("Playbooks").click()
    expect(page.get_by_role("heading", name="Playbooks", exact=True).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"
