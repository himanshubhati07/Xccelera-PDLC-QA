"""Module-by-module checks, written against page objects (see pages/).

READ-ONLY and write-guarded: the `guard` fixture aborts every POST/PUT/PATCH/DELETE and the test fails if one is
attempted. Nothing presses Kick off / Send / Save / Reset demo / Simulate event / mode toggles.
Expected values that depend on staging data (names, counts) are read from the API at test time.
"""
import re

import pytest
from playwright.sync_api import expect

from pages.app_shell import AppShell
from pages.dialogs import AppsDialog, DeveloperAccessDialog, ProjectSettingsDialog
from pages.module_pages import (AgentsPage, ConnectorsPage, ContextPage, InboxPage, PlaybookDetailPage, PlaybooksPage,
                                ProjectPage, SkillsPage, SteeringPage, TeamPage, ValuePage)
from pages.platform_pages import AuditPage, CostsPage, ModelsPage, NewProjectPage, TracesPage


def j(api, path):
    r = api.get(path, timeout=40000)
    assert r.ok, f"GET {path} -> HTTP {r.status}"
    return r.json()


# ================================================================== Inbox
@pytest.mark.regression
def test_inbox_tabs_and_actions(guard):
    page, blocked, _ = guard
    inbox = InboxPage(page).open_route()
    expect(inbox.heading("Inbox")).to_be_visible()
    expect(inbox.needs_you_tab).to_be_visible()
    expect(inbox.all_tab).to_be_visible()
    # "Mark all as done" only appears when there are notifications, so it is not asserted
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_inbox_all_tab_lists_notifications(guard):
    page, blocked, _ = guard
    inbox = InboxPage(page).open_route()
    inbox.all_tab.click()
    expect(inbox.notification()).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Value
@pytest.mark.regression
@pytest.mark.parametrize("metric", ValuePage.METRICS)
def test_value_dashboard_metrics(guard, metric):
    page, blocked, _ = guard
    value = ValuePage(page).open_route()
    expect(value.heading("Value")).to_be_visible()
    expect(value.metric(metric)).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Work & production
@pytest.mark.regression
def test_project_overview_regulations_and_live_services(guard, api):
    page, blocked, _ = guard
    title = j(api, "/api/projects/lms")["title"]
    project = ProjectPage(page).open_route()
    expect(project.heading(title)).to_be_visible()
    for tag in ProjectPage.REGULATIONS + ProjectPage.SERVICES:
        expect(project.tag(tag)).to_be_visible()
    for tab in ("In progress", "Finished", "All"):
        expect(project.list_tab(tab)).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_project_triggers_are_listed_not_fired(guard):
    page, blocked, _ = guard
    project = ProjectPage(page).open_route()
    expect(page.get_by_text("Triggers")).to_be_visible()
    expect(project.simulate_event_buttons).to_have_count(2)       # visible only: never clicked
    expect(project.run_now_buttons).to_have_count(1)
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_project_settings_dialog_opens_and_closes_without_saving(guard):
    page, blocked, _ = guard
    dlg = ProjectPage(page).open_route().open_settings()
    for industry in ProjectSettingsDialog.INDUSTRIES:
        expect(dlg.industry(industry)).to_be_visible()
    expect(dlg.connector("GitHub")).to_be_checked()
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Team
@pytest.mark.regression
def test_team_permissions_and_members(guard):
    page, blocked, _ = guard
    team = TeamPage(page).open_route()
    expect(team.heading("Team & access")).to_be_visible()
    for perm in TeamPage.PERMISSIONS:
        expect(page.get_by_text(perm, exact=True).first).to_be_visible()
    expect(team.add_member_button).to_be_visible()
    expect(team.people_count).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_team_search_filters_members(guard, api):
    page, blocked, _ = guard
    member_id = next(iter(j(api, "/api/projects/lms")["members"]))               # a real member of the project
    name = j(api, "/api/bootstrap")["users"][member_id]["name"]
    team = TeamPage(page).open_route()
    team.search(name.split()[0])
    expect(team.filtered_counter).to_be_visible()
    expect(page.get_by_text(name, exact=True).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Steering
@pytest.mark.regression
def test_steering_precedence_and_guardrails(guard, api):
    page, blocked, _ = guard
    s = j(api, "/api/projects/lms/steering")
    steering = SteeringPage(page).open_route()
    expect(steering.heading("Steering document")).to_be_visible()
    for g in s["guardrails"]:
        expect(page.get_by_text(g["text"])).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
@pytest.mark.parametrize("fname", SteeringPage.FILES)
def test_steering_files_open(guard, fname):
    page, blocked, _ = guard
    steering = SteeringPage(page).open_route()
    btn = steering.file_button(fname)
    btn.click()
    expect(btn).to_have_attribute("aria-pressed", "true")
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_steering_design_decisions_tab(guard):
    page, blocked, _ = guard
    steering = SteeringPage(page).open_route()
    steering.design_decisions_tab.click()
    expect(page.get_by_text(re.compile(r"D1 · "))).to_be_visible()
    expect(page.get_by_text("Agent pick").first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Context graph
@pytest.mark.regression
@pytest.mark.parametrize("tab", ContextPage.TABS)
def test_context_graph_tabs(guard, tab):
    page, blocked, _ = guard
    graph = ContextPage(page).open_route()
    graph.graph_tab(tab).click()
    expect(graph.size_text).to_be_visible()
    expect(graph.control("Zoom in")).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Playbooks
@pytest.mark.regression
def test_playbooks_list_and_search(guard, api):
    page, blocked, _ = guard
    mine = [p for p in j(api, "/api/playbooks")["playbooks"] if not p.get("org")]
    word = mine[0]["name"].split()[0]
    playbooks = PlaybooksPage(page).open_route()
    expect(playbooks.heading("Playbooks")).to_be_visible()
    assert playbooks.cards.count() == len(mine) >= 5
    playbooks.search(word)
    expect(playbooks.cards.first).to_contain_text(word)
    assert 1 <= playbooks.cards.count() <= len(mine)
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_playbook_detail_tabs(guard, api):
    page, blocked, _ = guard
    pb = next(p for p in j(api, "/api/playbooks")["playbooks"] if p["id"] == "release-readiness")
    detail = PlaybookDetailPage(page).open_route()
    expect(detail.heading(pb["name"])).to_be_visible()
    for prefix in ("Flow", "Skills", "Evaluation"):
        expect(detail.tab_named(prefix)).to_be_visible()
    detail.tab_named("Skills").click()
    expect(detail.tab_named("Skills")).to_have_attribute("aria-selected", "true")
    expect(detail.evaluate_button).to_be_visible()           # never clicked
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
@pytest.mark.xfail(reason="KNOWN BUG (guide 9.1): Flow diagram grid collapses to 0px near ~1026px viewport",
                   strict=False)
def test_playbook_flow_diagram_renders_on_medium_screen(guard):
    page, _, _ = guard
    page.set_viewport_size({"width": 1026, "height": 800})
    flow = PlaybookDetailPage(page).open_route().flow_image
    expect(flow).to_be_visible()
    box = flow.bounding_box()
    assert box and box["width"] > 50


# ================================================================== Skills
@pytest.mark.regression
def test_skill_library_lists_skills(guard):
    page, blocked, _ = guard
    skills = SkillsPage(page).open_route()
    expect(skills.heading("Skill library")).to_be_visible()
    expect(skills.cards.first).to_be_visible()
    assert skills.cards.count() >= 10
    expect(skills.add_skill_button).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_skill_detail_dialog(guard):
    page, blocked, _ = guard
    dlg = SkillsPage(page).open_route().open_skill("Task & sprint planning")
    for text in ("Prompt", "Org guardrails", "promptfoo"):
        expect(dlg.root.get_by_text(text).first).to_be_visible()
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Agents
@pytest.mark.regression
def test_agents_table_has_effort_controls(guard):
    page, blocked, _ = guard
    agents = AgentsPage(page).open_route()
    expect(agents.heading("Agents")).to_be_visible()
    assert agents.rows.count() >= 6
    expect(agents.agent_row("Orchestrator").get_by_role("button", name="High")).to_be_visible()   # never clicked
    expect(agents.add_external_agent).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Connectors
@pytest.mark.regression
def test_connectors_search_and_filters(guard, api):
    page, blocked, _ = guard
    connectors = j(api, "/api/platform")["connectors"]
    name = connectors[0]["name"]
    page_ = ConnectorsPage(page).open_route()
    expect(page_.heading("Connectors")).to_be_visible()
    assert page_.shown_total() == (len(connectors), len(connectors))
    page_.search(name)
    shown, total = page_.shown_total()
    assert 1 <= shown <= total == len(connectors)
    page_.search("zzzz-no-such-connector")
    assert page_.shown_total()[0] == 0
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_developer_access_dialog(guard):
    page, blocked, _ = guard
    dlg = ConnectorsPage(page).open_route().open_developer_access()
    expect(dlg.root.get_by_text("https://apix.xccelera.ai:8001/mcp").first).to_be_visible()
    for ide in DeveloperAccessDialog.IDES:
        expect(dlg.button(ide)).to_be_visible()
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Model gateway / Cost / Traces / Audit
@pytest.mark.regression
def test_model_gateway_tiers_and_routing(guard, api):
    page, blocked, _ = guard
    tiers = j(api, "/api/gateway")["tiers"]
    models = ModelsPage(page).open_route()
    expect(models.heading("Model gateway")).to_be_visible()
    expect(models.model_selects).to_have_count(len(tiers))
    for cls in ModelsPage.ROUTING_CLASSES:
        expect(models.routing_cell(cls)).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_cost_and_savings_page(guard):
    page, blocked, _ = guard
    costs = CostsPage(page).open_route()
    expect(costs.heading("Cost & savings")).to_be_visible()
    for text in CostsPage.SECTIONS:
        expect(page.get_by_text(text).first).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_traces_page_filters(guard):
    page, blocked, _ = guard
    traces = TracesPage(page).open_route()
    expect(traces.heading("Traces")).to_be_visible()
    for tab in ("All", "Model calls", "Tool calls"):
        expect(traces.filter_tab(tab)).to_be_visible()
    expect(traces.column("Cost")).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_audit_log_table(guard):
    page, blocked, _ = guard
    audit = AuditPage(page).open_route()
    expect(audit.heading("Audit log")).to_be_visible()
    for col in AuditPage.COLUMNS:
        expect(audit.column(col)).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ================================================================== Top bar / sidebar
@pytest.mark.smoke
def test_project_switcher_lists_the_organisations_projects(guard, api):
    page, blocked, _ = guard
    bs = j(api, "/api/bootstrap")
    expected = [p["title"] for p in bs["projects"] if not p.get("org")]
    shell = AppShell(page).open_route("")
    names = shell.project_names()
    assert len(names) == len(expected)
    for title in expected:
        assert any(title in n for n in names), f"project {title} missing from the switcher"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_organisation_switcher_lists_every_organisation(guard, api):
    page, blocked, _ = guard
    orgs = j(api, "/api/bootstrap")["orgs"]
    shell = AppShell(page).open_route("")
    expect(shell.org_select.locator("option")).to_have_count(len(orgs))
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_apps_popup_offers_jira_and_ide(guard):
    page, blocked, _ = guard
    AppShell(page).open_route("")
    dlg = AppsDialog(page)
    AppShell(page).open_apps()
    expect(dlg.app("Jira")).to_be_visible()
    expect(dlg.app("IDE")).to_be_visible()
    dlg.close()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_persona_switch_changes_inbox_owner(guard):
    page, blocked, _ = guard
    shell = AppShell(page).open_route("")
    shell.user_select.select_option(index=2)
    page.goto("/#/inbox")
    expect(page.get_by_text(re.compile("alerts for (?!Priya)"))).to_be_visible()
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.regression
def test_new_project_wizard_requires_name(guard):
    page, blocked, _ = guard
    wizard = NewProjectPage(page).open_route()
    expect(wizard.heading("Name the project")).to_be_visible()
    expect(wizard.next_button).to_be_disabled()                     # empty-field validation
    wizard.name_box.fill("QA temp - not saved")
    expect(wizard.next_button).to_be_enabled()                      # never clicked
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


@pytest.mark.ai_e2e   # chip click = POST /api/intake (AI classification): free in the demo, may be paid on a real backend
def test_suggestion_chip_fills_work_box(home):
    chip = home.page.get_by_role("button", name=re.compile("^Show the EMI breakdown"))
    chip.click()
    expect(home.page.get_by_text(re.compile("looks like|This looks like")).first.or_(home.work_input)).to_be_visible()


# ================================================================== Personas ("Viewing as" users)
MAX_PERSONAS = 20     # upper bound; indexes beyond the real number of users are skipped, so no number is hard-coded


@pytest.mark.regression
@pytest.mark.parametrize("idx", range(MAX_PERSONAS))
def test_every_persona_can_open_inbox_and_team(guard, idx):
    """Every 'Viewing as' person can open the Inbox and the Team page without errors."""
    page, blocked, errors = guard
    shell = AppShell(page).open_route("")
    options = shell.user_select.locator("option")
    if idx >= options.count():
        pytest.skip(f"only {options.count()} people to view as")
    shell.user_select.select_option(index=idx)
    name = options.nth(idx).inner_text().split("·")[0].strip()
    inbox = InboxPage(page)
    page.goto("/#/inbox")
    expect(inbox.heading("Inbox")).to_be_visible()
    expect(page.get_by_text(re.compile(rf"alerts for {re.escape(name)}"))).to_be_visible()
    expect(inbox.needs_you_tab).to_be_visible()
    page.goto("/#/p/lms/team")
    expect(TeamPage(page).heading("Team & access")).to_be_visible()
    assert not blocked and not errors, f"writes stopped by the safety net: {blocked}; uncaught JS errors: {errors}"
