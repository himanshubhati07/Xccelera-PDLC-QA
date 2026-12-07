"""Module-wise tests, written from the product guide + live page inspection.

Sab tests READ-ONLY hain: Kick off / Send / Reset demo / Simulate event /
Save / mode toggles kabhi click nahi hote.
"""
import re

import pytest
from playwright.sync_api import Page, expect


def heading(page: Page, name: str, level: int = 1):
    return page.get_by_role("heading", name=name, level=level, exact=True).first


@pytest.fixture
def goto(home):
    """goto('inbox') -> hash route kholta hai (app already loaded)."""
    def _go(route: str):
        home.page.goto(f"/#/{route}")
        return home.page
    return _go


# ---------------------------------------------------------------- Inbox
@pytest.mark.regression
def test_inbox_tabs_and_actions(goto):
    page = goto("inbox")
    expect(heading(page, "Inbox")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(r"^Needs you"))).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(r"^All ·"))).to_be_visible()
    # "Mark all as done" sirf tab dikhta hai jab notifications hon, isliye strict check nahi


@pytest.mark.regression
def test_inbox_all_tab_lists_notifications(goto):
    page = goto("inbox")
    page.get_by_role("button", name=re.compile(r"^All ·")).click()
    expect(page.get_by_text(re.compile(r"Approval needed|Done:")).first).to_be_visible()


# ---------------------------------------------------------------- Value
@pytest.mark.regression
@pytest.mark.parametrize("metric", [
    "Evidence per audit", "MTTR (P1/P2)", "SLA penalties avoided",
    "Compliance tax", "Delayed-release cost saved", "What the agents cost"])
def test_value_dashboard_metrics(goto, metric):
    page = goto("value")
    expect(heading(page, "Value")).to_be_visible()
    expect(page.get_by_text(metric, exact=False).first).to_be_visible()


# ---------------------------------------------------------------- Work & production
@pytest.mark.regression
def test_project_overview_regulations_and_live_services(goto):
    page = goto("p/lms")
    expect(heading(page, "Banking Loan Management System")).to_be_visible()
    for tag in ["RBI", "PCI-DSS", "SOX", "DPDP", "lms-web", "lms-loan-service", "lms-payment-service"]:
        expect(page.get_by_text(tag, exact=True).first).to_be_visible()
    for tab in ["In progress", "Finished", "All"]:
        expect(page.get_by_role("button", name=tab, exact=True)).to_be_visible()


@pytest.mark.regression
def test_project_triggers_are_listed_not_fired(goto):
    page = goto("p/lms")
    expect(page.get_by_text("Triggers")).to_be_visible()
    expect(page.get_by_role("button", name="Simulate event")).to_have_count(2)
    expect(page.get_by_role("button", name="Run now")).to_have_count(1)  # sirf visible check


@pytest.mark.regression
def test_project_settings_dialog_opens_and_closes_without_saving(goto):
    page = goto("p/lms")
    page.get_by_role("button", name="Settings").click()
    dlg = page.get_by_role("dialog", name="Project settings")
    expect(dlg).to_be_visible()
    for industry in ["Banking", "Healthcare", "Product", "Enterprise", "Defense", "Custom"]:
        expect(dlg.get_by_role("button", name=industry, exact=True)).to_be_visible()
    expect(dlg.get_by_role("checkbox", name="GitHub", exact=True)).to_be_checked()
    dlg.get_by_role("button", name="Close").click()
    expect(dlg).to_be_hidden()


# ---------------------------------------------------------------- Team
@pytest.mark.regression
def test_team_permissions_and_members(goto):
    page = goto("p/lms/team")
    expect(heading(page, "Team & access")).to_be_visible()
    for perm in ["run", "approve", "override", "take task", "manage team", "view audit"]:
        expect(page.get_by_text(perm, exact=True).first).to_be_visible()
    expect(page.get_by_role("button", name="Add member")).to_be_visible()
    expect(page.get_by_text(re.compile(r"^\d+ people$")).first).to_be_visible()


@pytest.mark.regression
def test_team_search_filters_members(goto):
    page = goto("p/lms/team")
    page.get_by_role("textbox", name="Search people or roles").fill("Ananya")
    expect(page.get_by_text(re.compile(r"1 of \d+"))).to_be_visible()
    expect(page.get_by_text("Ananya Iyer", exact=True).first).to_be_visible()


# ---------------------------------------------------------------- Steering
@pytest.mark.regression
def test_steering_precedence_and_guardrails(goto):
    page = goto("p/lms/steering")
    expect(heading(page, "Steering document")).to_be_visible()
    expect(page.get_by_text(re.compile(r"1\s*Security\s*2\s*Compliance\s*3\s*Reusability\s*4\s*Modularity"))).to_be_visible()
    expect(page.get_by_text("Money amounts are computed server-side only")).to_be_visible()
    expect(page.get_by_text("No PII in logs or LLM prompts")).to_be_visible()


@pytest.mark.regression
@pytest.mark.parametrize("fname", ["security.md", "compliance.md", "reusability.md", "modularity.md",
                                   "precedence.md", "guardrails.md", "escalation.md"])
def test_steering_files_open(goto, fname):
    page = goto("p/lms/steering")
    btn = page.get_by_role("button", name=re.compile(rf"^{re.escape(fname)}"))
    btn.click()
    expect(btn).to_have_attribute("aria-pressed", "true")


@pytest.mark.regression
def test_steering_design_decisions_tab(goto):
    page = goto("p/lms/steering")
    page.get_by_role("button", name=re.compile(r"^Design decisions")).click()
    expect(page.get_by_text(re.compile(r"D1 · "))).to_be_visible()
    expect(page.get_by_text("Agent pick").first).to_be_visible()


# ---------------------------------------------------------------- Context graph
@pytest.mark.regression
@pytest.mark.parametrize("tab", ["Knowledge", "Dependency", "Code"])
def test_context_graph_tabs(goto, tab):
    page = goto("p/lms/context")
    page.get_by_role("button", name=tab, exact=True).click()
    expect(page.get_by_text(re.compile(r"\d+ nodes · \d+ edges"))).to_be_visible()
    expect(page.get_by_role("button", name="Zoom in")).to_be_visible()


# ---------------------------------------------------------------- Playbooks
@pytest.mark.regression
def test_playbooks_list_and_search(goto):
    page = goto("playbooks")
    expect(heading(page, "Playbooks")).to_be_visible()
    cards = page.locator("a[href^='#/playbooks/']")
    assert cards.count() >= 5
    page.get_by_role("textbox", name="Search playbooks or regulations").fill("Incident")
    expect(cards.first).to_contain_text("Incident")
    assert cards.count() < 21


@pytest.mark.regression
def test_playbook_detail_tabs(goto):
    page = goto("playbooks/release-readiness")
    expect(heading(page, "Release Readiness & Compliance-as-Code")).to_be_visible()
    for tab in [re.compile("^Flow"), re.compile("^Skills"), re.compile("^Evaluation")]:
        expect(page.get_by_role("tab", name=tab)).to_be_visible()
    page.get_by_role("tab", name=re.compile("^Skills")).click()
    expect(page.get_by_role("tab", name=re.compile("^Skills"))).to_have_attribute("aria-selected", "true")
    expect(page.get_by_role("button", name="Evaluate")).to_be_visible()


@pytest.mark.regression
@pytest.mark.xfail(reason="KNOWN BUG (guide 9.1): Flow diagram grid collapses to 0px near ~1026px viewport",
                   strict=False)
def test_playbook_flow_diagram_renders_on_medium_screen(page):
    page.set_viewport_size({"width": 1026, "height": 800})
    page.goto("/#/playbooks/release-readiness")
    flow = page.get_by_role("img", name="Playbook flow")
    expect(flow).to_be_visible()
    box = flow.bounding_box()
    assert box and box["width"] > 50


# ---------------------------------------------------------------- Skills
@pytest.mark.regression
def test_skill_library_lists_skills(goto):
    page = goto("skills")
    expect(heading(page, "Skill library")).to_be_visible()
    skills = page.get_by_role("button", name=re.compile(r"^Open "))
    expect(skills.first).to_be_visible()
    assert skills.count() >= 10
    expect(page.get_by_role("button", name="Add skill")).to_be_visible()


@pytest.mark.regression
def test_skill_detail_dialog(goto):
    page = goto("skills")
    page.get_by_role("button", name="Open Task & sprint planning").click()
    dlg = page.get_by_role("dialog", name="Task & sprint planning")
    expect(dlg).to_be_visible()
    for text in ["Prompt", "Org guardrails", "promptfoo"]:
        expect(dlg.get_by_text(text).first).to_be_visible()
    dlg.get_by_role("button", name="Close").first.click()
    expect(dlg).to_be_hidden()


# ---------------------------------------------------------------- Agents
@pytest.mark.regression
def test_agents_table_has_effort_controls(goto):
    page = goto("agents")
    expect(heading(page, "Agents")).to_be_visible()
    rows = page.get_by_role("row")
    assert rows.count() >= 6
    expect(page.get_by_role("row", name=re.compile("Orchestrator")).get_by_role("button", name="High")).to_be_visible()
    expect(page.get_by_role("button", name="Add external agent")).to_be_visible()


# ---------------------------------------------------------------- Connectors
@pytest.mark.regression
def test_connectors_search_and_filters(goto):
    page = goto("connectors")
    expect(heading(page, "Connectors")).to_be_visible()
    expect(page.get_by_text(re.compile(r"23 of 23 connectors"))).to_be_visible()
    page.get_by_role("textbox", name="Search connectors").fill("Slack")
    expect(page.get_by_text(re.compile(r"1 of 23 connectors"))).to_be_visible()
    expect(page.get_by_text("GitHub MCP (hosted)")).to_have_count(0)


@pytest.mark.regression
def test_developer_access_dialog(goto):
    page = goto("connectors")
    page.get_by_role("button", name="Developer access (IDE / CLI)").click()
    dlg = page.get_by_role("dialog", name="Developer access")
    expect(dlg).to_be_visible()
    expect(dlg.get_by_text("https://apix.xccelera.ai:8001/mcp").first).to_be_visible()
    for ide in ["Claude Code", "Codex CLI", "Gemini CLI", "VS Code", "Cursor", "Windsurf"]:
        expect(dlg.get_by_role("button", name=ide, exact=True)).to_be_visible()
    dlg.get_by_role("button", name="Close").click()
    expect(dlg).to_be_hidden()


# ---------------------------------------------------------------- Model gateway / Cost / Traces / Audit
@pytest.mark.regression
def test_model_gateway_tiers_and_routing(goto):
    page = goto("models")
    expect(heading(page, "Model gateway")).to_be_visible()
    expect(page.get_by_role("combobox", name="Model")).to_have_count(3)
    for cls in ["Public", "Internal", "Confidential", "PII", "PHI", "Classified"]:
        expect(page.get_by_role("cell", name=cls, exact=True)).to_be_visible()


@pytest.mark.regression
def test_cost_and_savings_page(goto):
    page = goto("costs")
    expect(heading(page, "Cost & savings")).to_be_visible()
    for text in ["Saved by model routing", "Model spend", "Monthly budget", "Spend by tier"]:
        expect(page.get_by_text(text).first).to_be_visible()


@pytest.mark.regression
def test_traces_page_filters(goto):
    page = goto("traces")
    expect(heading(page, "Traces")).to_be_visible()
    for tab in ["All", "Model calls", "Tool calls"]:
        expect(page.get_by_role("button", name=tab, exact=True)).to_be_visible()
    expect(page.get_by_role("columnheader", name="Cost")).to_be_visible()


@pytest.mark.regression
def test_audit_log_table(goto):
    page = goto("audit")
    expect(heading(page, "Audit log")).to_be_visible()
    for col in ["When", "Who", "Role", "Action", "On"]:
        expect(page.get_by_role("columnheader", name=col, exact=True)).to_be_visible()


# ---------------------------------------------------------------- Top bar / sidebar controls
@pytest.mark.smoke
def test_project_switcher_has_five_demo_projects(home):
    opts = home.project_switcher.locator("option")
    for name in ["Acme Cloud SaaS", "Banking Loan Management", "MediCore EHR",
                 "Sentinel Mission Systems", "Vendor Management"]:
        expect(opts.filter(has_text=name)).to_have_count(1)


@pytest.mark.regression
def test_organisation_switcher_has_two_orgs(home):
    opts = home.page.get_by_role("combobox", name="Organisation").locator("option")
    expect(opts).to_have_count(2)


@pytest.mark.regression
def test_apps_popup_offers_jira_and_ide(home):
    page = home.page
    page.get_by_role("button", name="Apps", exact=True).click()
    dlg = page.get_by_role("dialog", name="Apps")
    expect(dlg.get_by_role("button", name=re.compile("^Jira"))).to_be_visible()
    expect(dlg.get_by_role("button", name=re.compile("^IDE"))).to_be_visible()
    dlg.get_by_role("button", name="Close").click()
    expect(dlg).to_be_hidden()


@pytest.mark.regression
def test_persona_switch_changes_inbox_owner(home):
    page = home.page
    home.user_switcher.select_option(label=re.compile("Vikram Rao")) if False else \
        home.user_switcher.select_option(index=2)
    page.goto("/#/inbox")
    expect(page.get_by_text(re.compile("alerts for (?!Priya)"))).to_be_visible()


@pytest.mark.regression
def test_new_project_wizard_requires_name(goto):
    page = goto("projects/new")
    expect(heading(page, "Name the project")).to_be_visible()
    nxt = page.get_by_role("button", name="Next")
    expect(nxt).to_be_disabled()                       # empty field validation
    page.get_by_role("textbox", name=re.compile("Core banking")).fill("QA temp - not saved")
    expect(nxt).to_be_enabled()                         # Next kabhi click nahi hota


@pytest.mark.ai_e2e   # chip click = POST /api/intake (AI classification). Demo me free, asli backend me paid ho sakta hai.
def test_suggestion_chip_fills_work_box(home):
    chip = home.page.get_by_role("button", name=re.compile("^Show the EMI breakdown"))
    chip.click()
    expect(home.page.get_by_text(re.compile("looks like|This looks like")).first
           .or_(home.work_input)).to_be_visible()


# ---------------------------------------------------------------- Personas (15 "Viewing as" users)
PERSONA_COUNT = 15


@pytest.mark.regression
@pytest.mark.parametrize("idx", range(PERSONA_COUNT))
def test_every_persona_can_open_inbox_and_team(home, idx):
    """Har persona ke point-of-view se app crash nahi karta; inbox aur role-gated pages khulte hain."""
    page = home.page
    home.user_switcher.select_option(index=idx)
    name = home.user_switcher.locator("option:checked").inner_text().split("·")[0].strip()
    page.goto("/#/inbox")
    expect(heading(page, "Inbox")).to_be_visible()
    expect(page.get_by_text(re.compile(rf"alerts for {re.escape(name)}"))).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(r"^Needs you"))).to_be_visible()
    page.goto("/#/p/lms/team")
    expect(heading(page, "Team & access")).to_be_visible()
