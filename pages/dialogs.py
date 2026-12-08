"""Popups. Each class wraps one dialog. Dialogs are only opened and closed by tests, never submitted
(no Save / Add / Register / Run security check)."""
import re

from playwright.sync_api import Locator, Page, expect


class Dialog:
    name = None

    def __init__(self, page: Page):
        self.page = page
        self.root: Locator = page.get_by_role("dialog", name=self.name)

    def expect_open(self):
        expect(self.root).to_be_visible()
        return self

    def close(self):
        self.root.get_by_role("button", name=re.compile(r"^(Close|Cancel)$")).first.click()
        expect(self.root).to_be_hidden()

    def button(self, name, exact: bool = True) -> Locator:
        return self.root.get_by_role("button", name=name, exact=exact if isinstance(name, str) else False)


class ProjectSettingsDialog(Dialog):
    name = "Project settings"

    INDUSTRIES = ["Banking", "Healthcare", "Product", "Enterprise", "Defense", "Custom"]

    def industry(self, name: str) -> Locator:
        return self.button(name)

    def connector(self, name: str) -> Locator:
        return self.root.get_by_role("checkbox", name=name, exact=True)


class AddMemberDialog(Dialog):
    name = "Add member"

    @property
    def person(self) -> Locator:
        return self.root.get_by_role("combobox", name="Person")

    @property
    def add_button(self) -> Locator:      # never clicked
        return self.button("Add")

    def role(self, name: str) -> Locator:
        return self.button(name)


class AddSkillDialog(Dialog):
    name = "Add a skill"

    @property
    def security_check_button(self) -> Locator:     # never clicked
        return self.button("Run security check")

    def fill_required(self, name="test skill", what="test", output="test output", prompt="test prompt", data="INTERNAL"):
        self.root.get_by_placeholder("e.g. API contract review").fill(name)
        self.root.get_by_placeholder("One line shown in the library").fill(what)
        self.root.get_by_placeholder("e.g. Review checklist (item, finding, severity)").fill(output)
        self.button(data).click()
        self.root.locator("textarea").fill(prompt)
        return self


class RegisterConnectorDialog(Dialog):
    name = "Register a connector"

    @property
    def register_button(self) -> Locator:           # never clicked
        return self.button("Register")


class DeveloperAccessDialog(Dialog):
    name = "Developer access"

    IDES = ["Claude Code", "Codex CLI", "Gemini CLI", "VS Code", "Cursor", "Windsurf"]


class SkillDetailDialog(Dialog):
    def __init__(self, page: Page, skill: str):
        self.name = skill
        super().__init__(page)

    def close(self):                                 # this dialog has two Close buttons
        self.root.get_by_role("button", name="Close").first.click()
        expect(self.root).to_be_hidden()


class AgentModelsDialog(Dialog):
    def __init__(self, page: Page, agent: str):
        self.name = re.compile(agent)
        super().__init__(page)

    def tier_select(self, tier: str) -> Locator:
        return self.root.get_by_role("combobox", name=f"{tier} model")


class AppsDialog(Dialog):
    name = "Apps"

    def app(self, name: str) -> Locator:
        return self.button(re.compile(f"^{name}"))
