"""Page objects for the product modules (one class per screen).

Locators were taken from the real pages (roles / labels / visible text). Actions never press anything that
changes data; the paid or mutating controls are deliberately NOT exposed here as clickable helpers.
"""
import re

from playwright.sync_api import Locator, expect

from pages.base_page import BasePage
from pages.dialogs import (AddMemberDialog, AddSkillDialog, AgentModelsDialog, DeveloperAccessDialog,
                           ProjectSettingsDialog, RegisterConnectorDialog, SkillDetailDialog)
from pages.listing_page import ListingPage


# ------------------------------------------------------------------ Inbox / Value
class InboxPage(BasePage):
    route = "inbox"

    @property
    def needs_you_tab(self) -> Locator:
        return self.page.get_by_role("button", name=re.compile(r"^Needs you"))

    @property
    def all_tab(self) -> Locator:
        return self.page.get_by_role("button", name=re.compile(r"^All ·"))

    def notification(self) -> Locator:
        return self.page.get_by_text(re.compile(r"Approval needed|Done:")).first

    def open_first_notification(self):
        """Opening a notification marks it read (POST /api/notifications/read) - tests must abort that request."""
        self.all_tab.click()
        self.notification().click()


class ValuePage(BasePage):
    route = "value"
    METRICS = ["Evidence per audit", "MTTR (P1/P2)", "SLA penalties avoided", "Compliance tax",
               "Delayed-release cost saved", "What the agents cost"]

    def metric(self, text: str) -> Locator:
        return self.page.get_by_text(text, exact=False).first


# ------------------------------------------------------------------ Work & production (project overview)
class ProjectPage(BasePage):
    route = "p/lms"
    REGULATIONS = ["RBI", "PCI-DSS", "SOX", "DPDP"]
    SERVICES = ["lms-web", "lms-loan-service", "lms-payment-service"]

    @property
    def settings_button(self) -> Locator:
        return self.page.get_by_role("button", name="Settings")

    def tag(self, text: str) -> Locator:
        return self.page.get_by_text(text, exact=True).first

    def list_tab(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    @property
    def simulate_event_buttons(self) -> Locator:     # never clicked
        return self.page.get_by_role("button", name="Simulate event")

    @property
    def run_now_buttons(self) -> Locator:            # never clicked
        return self.page.get_by_role("button", name="Run now")

    def work_items_in_progress(self, n: int) -> Locator:
        return self.page.get_by_text(re.compile(rf"^{n} work items? in progress")).first

    def open_settings(self) -> ProjectSettingsDialog:
        self.settings_button.click()
        return ProjectSettingsDialog(self.page).expect_open()


# ------------------------------------------------------------------ Team & access
class TeamPage(ListingPage):
    route = "p/lms/team"
    search_label = "Search people or roles"

    PERMISSIONS = ["run", "approve", "override", "take task", "manage team", "view audit"]
    SIM_PLACEHOLDER = "Pick facts above, or click a rule on the left, to see who would approve."

    @property
    def people_count(self) -> Locator:
        return self.page.get_by_text(re.compile(r"^\d+ people$")).first

    def people_text(self, n: int) -> Locator:
        return self.page.get_by_text(re.compile(rf"^{n} people$")).first

    @property
    def filtered_counter(self) -> Locator:
        return self.page.get_by_text(re.compile(r"\d+ of \d+")).first

    @property
    def add_member_button(self) -> Locator:
        return self.page.get_by_role("button", name="Add member")

    def open_add_member(self) -> AddMemberDialog:
        self.add_member_button.click()
        return AddMemberDialog(self.page).expect_open()

    @property
    def role_edit_buttons(self) -> Locator:
        return self.page.get_by_role("button", name="Edit", exact=True)

    @property
    def rule_edit_buttons(self) -> Locator:
        return self.page.get_by_role("button", name="Edit rule")

    def simulator_fact(self, name: str) -> Locator:
        """A chip in the 'who would approve?' what-if panel (a calculation: POST /rules/simulate, nothing saved)."""
        return self.page.get_by_role("button", name=name, exact=True)

    @property
    def simulator_placeholder(self) -> Locator:
        return self.page.get_by_text(self.SIM_PLACEHOLDER)


# ------------------------------------------------------------------ Steering document
class SteeringPage(BasePage):
    route = "p/lms/steering"
    FILES = ["security.md", "compliance.md", "reusability.md", "modularity.md",
             "precedence.md", "guardrails.md", "escalation.md"]

    def file_button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=re.compile(rf"^{re.escape(name)}"))

    @property
    def design_decisions_tab(self) -> Locator:
        return self.page.get_by_role("button", name=re.compile(r"^Design decisions"))

    @property
    def edit_button(self) -> Locator:
        return self.page.get_by_role("button", name="Edit", exact=True)

    def md_files(self) -> Locator:
        return self.page.get_by_role("button", name=re.compile(r"\.md"))

    # ---- edit mode (changes stay local until Save; tests only press Cancel)
    def enter_edit(self):
        self.edit_button.click()
        expect(self.change_note).to_be_visible()
        return self

    def cancel(self):
        self.page.get_by_role("button", name="Cancel").click()
        expect(self.edit_button).to_be_visible()

    @property
    def change_note(self) -> Locator:
        return self.page.get_by_role("textbox", name="Change note")

    @property
    def guardrails(self) -> Locator:
        return self.page.get_by_role("textbox", name="Guardrail")

    @property
    def add_guardrail(self) -> Locator:
        return self.page.get_by_role("button", name="Add guardrail")

    @property
    def remove_guardrail(self) -> Locator:
        return self.page.get_by_role("button", name="Remove guardrail")

    def move(self, value: str, direction: str) -> Locator:
        return self.page.get_by_role("button", name=f"Move {value} {direction}")

    @property
    def floor(self) -> Locator:
        return self.page.get_by_role("spinbutton", name="Security and compliance floor")

    @property
    def save_button(self) -> Locator:                # never clicked
        return self.page.get_by_role("button", name=re.compile(r"^Save v\d+"))

    @property
    def new_value_box(self) -> Locator:
        return self.page.get_by_role("textbox", name="New value")

    @property
    def add_value_button(self) -> Locator:           # never clicked
        return self.page.get_by_role("button", name="Add value")

    @property
    def new_decision_type_box(self) -> Locator:
        return self.page.get_by_role("textbox", name="New decision type")

    @property
    def add_decision_type_button(self) -> Locator:   # never clicked
        return self.page.get_by_role("button", name="Add decision type")

    def decision_chip(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name)


# ------------------------------------------------------------------ Context graph
class ContextPage(BasePage):
    route = "p/lms/context"
    TABS = ["Knowledge", "Dependency", "Code"]

    def graph_tab(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    @property
    def size_text(self) -> Locator:
        return self.page.get_by_text(re.compile(r"\d+ nodes · \d+ edges"))

    @property
    def nodes(self) -> Locator:
        return self.page.locator("main svg g[style*='cursor']")

    @property
    def side_panel(self) -> Locator:
        return self.page.locator("aside, [role=complementary]").last

    @property
    def search_box(self) -> Locator:
        return self.page.get_by_role("textbox", name="Search nodes")

    def control(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name)


# ------------------------------------------------------------------ Playbooks
class PlaybooksPage(ListingPage):
    route = "playbooks"
    search_label = "Search playbooks or regulations"

    @property
    def cards(self) -> Locator:
        return self.page.locator("a[href^='#/playbooks/']")


class PlaybookDetailPage(BasePage):
    def __init__(self, page, playbook_id: str = "release-readiness"):
        super().__init__(page)
        self.route = f"playbooks/{playbook_id}"

    def tab_named(self, prefix: str) -> Locator:
        return self.page.get_by_role("tab", name=re.compile(f"^{prefix}"))

    @property
    def use_for_new_work(self) -> Locator:
        return self.page.get_by_role("link", name="Use for new work")

    @property
    def all_playbooks_link(self) -> Locator:
        return self.page.get_by_role("link", name="All playbooks")

    @property
    def evaluate_button(self) -> Locator:           # never clicked
        return self.page.get_by_role("button", name="Evaluate").first

    @property
    def flow_image(self) -> Locator:
        return self.page.get_by_role("img", name="Playbook flow")


# ------------------------------------------------------------------ Skills
class SkillsPage(ListingPage):
    route = "skills"
    search_label = "Search skills, tools or outputs"

    @property
    def cards(self) -> Locator:
        return self.page.get_by_role("button", name=re.compile(r"^Open "))

    def open_skill(self, name: str) -> SkillDetailDialog:
        self.page.get_by_role("button", name=f"Open {name}").click()
        return SkillDetailDialog(self.page, name).expect_open()

    @property
    def add_skill_button(self) -> Locator:
        return self.page.get_by_role("button", name="Add skill")

    def open_add_skill(self) -> AddSkillDialog:
        self.add_skill_button.click()
        return AddSkillDialog(self.page).expect_open()


# ------------------------------------------------------------------ Agents
class AgentsPage(BasePage):
    route = "agents"

    @property
    def rows(self) -> Locator:
        return self.page.get_by_role("row")

    @property
    def table_rows(self) -> Locator:
        return self.page.locator("tbody tr")

    def agent_row(self, name: str) -> Locator:
        return self.page.get_by_role("row", name=re.compile(name))

    def open_models(self, agent_button_prefix: str = "O Orchestrator", agent: str = "Orchestrator") -> AgentModelsDialog:
        self.page.get_by_role("button", name=re.compile(f"^{agent_button_prefix}")).click()
        return AgentModelsDialog(self.page, agent).expect_open()

    @property
    def add_external_agent(self) -> Locator:
        return self.page.get_by_role("button", name="Add external agent")


# ------------------------------------------------------------------ Connectors
class ConnectorsPage(ListingPage):
    route = "connectors"
    noun = " connectors"
    search_label = "Search connectors"
    MODES = ["Off", "Read-only", "Draft-only", "Write"]

    def scope_button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name)

    def mode_buttons(self, mode: str) -> Locator:   # visible on every card; NEVER clicked
        return self.page.get_by_role("button", name=mode, exact=True)

    def open_developer_access(self) -> DeveloperAccessDialog:
        self.page.get_by_role("button", name="Developer access (IDE / CLI)").click()
        return DeveloperAccessDialog(self.page).expect_open()

    def open_register(self) -> RegisterConnectorDialog:
        self.page.get_by_role("button", name="Register MCP server or agent").click()
        return RegisterConnectorDialog(self.page).expect_open()
