"""Page objects for Model gateway, Cost & savings, Traces, Audit, New project and the work item page."""
import re

from playwright.sync_api import Locator, expect

from pages.base_page import BasePage


class ModelsPage(BasePage):
    route = "models"
    ROUTING_CLASSES = ["Public", "Internal", "Confidential", "PII", "PHI", "Classified"]

    @property
    def model_selects(self) -> Locator:
        return self.page.get_by_role("combobox", name="Model")

    def routing_cell(self, name: str) -> Locator:
        return self.page.get_by_role("cell", name=name, exact=True)


class CostsPage(BasePage):
    route = "costs"
    SECTIONS = ["Saved by model routing", "Model spend", "Monthly budget", "Spend by tier"]

    def model_spend(self) -> float:
        expect(self.page.get_by_text("Model spend").first).to_be_visible()
        m = re.search(r"Model spend\s*₹\s*([\d,]+(?:\.\d+)?)", self.text())
        return float(m.group(1).replace(",", ""))


class TracesPage(BasePage):
    route = "traces"

    @property
    def rows(self) -> Locator:
        return self.page.locator("tbody tr")

    def filter_tab(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    @property
    def run_filter(self) -> Locator:
        return self.page.get_by_role("combobox", name="Filter by run")

    def column(self, name: str) -> Locator:
        return self.page.get_by_role("columnheader", name=name)

    def open_first_row(self) -> Locator:
        self.rows.first.click()
        dlg = self.dialog()
        expect(dlg).to_be_visible()
        return dlg


class AuditPage(BasePage):
    route = "audit"
    COLUMNS = ["When", "Who", "Role", "Action", "On"]

    @property
    def rows(self) -> Locator:
        return self.page.locator("tbody tr")

    def column(self, name: str) -> Locator:
        return self.page.get_by_role("columnheader", name=name, exact=True)


class NewProjectPage(BasePage):
    route = "projects/new"

    @property
    def name_box(self) -> Locator:
        return self.page.get_by_role("textbox", name=re.compile("Core banking"))

    @property
    def first_textbox(self) -> Locator:
        return self.page.get_by_role("textbox").first

    @property
    def next_button(self) -> Locator:               # tests may check it is enabled, never click Create
        return self.page.get_by_role("button", name="Next")


class WorkItemPage(BasePage):
    """A finished work item (read-only screen). The id is chosen from the API at test time."""

    def __init__(self, page, project: str, work_id: str):
        super().__init__(page)
        self.route = f"p/{project}/w/{work_id}"

    @property
    def steps_done(self) -> Locator:
        return self.page.get_by_text(re.compile(r"steps? done"))

    @property
    def artifacts(self) -> Locator:
        return self.page.get_by_role("button", name=re.compile(r"click to open"))
