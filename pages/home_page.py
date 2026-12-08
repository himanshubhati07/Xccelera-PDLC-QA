from playwright.sync_api import Page, expect

from pages.base_page import BasePage


class HomePage(BasePage):
    """Landing dashboard ('New work'). Locators real page se inspect kiye gaye."""

    def __init__(self, page: Page):
        super().__init__(page)
        self.heading = page.get_by_role("heading", level=1)
        self.main_nav = page.get_by_role("navigation", name="Main")
        self.user_switcher = page.get_by_role("combobox", name="User")
        self.project_switcher = page.get_by_role("combobox", name="Switch project")
        self.work_input = page.get_by_role("textbox", name="Describe the work")
        self.send_button = page.get_by_role("button", name="Send")

    def load(self):
        self.open()
        expect(self.heading).to_contain_text("What needs doing on", timeout=15000)

    def nav_link(self, name: str):
        return self.main_nav.get_by_role("link", name=name).first

    def go_to(self, name: str):
        self.log.info("Navigating via sidebar: %s", name)
        self.nav_link(name).click()
