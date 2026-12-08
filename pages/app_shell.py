import re

from playwright.sync_api import expect

from pages.base_page import BasePage


class AppShell(BasePage):
    """The sidebar and top bar that wrap every screen."""

    @property
    def nav(self):
        return self.page.get_by_role("navigation", name="Main")

    def nav_link(self, name: str):
        return self.nav.get_by_role("link", name=name).first

    @property
    def collapse_button(self):
        return self.page.get_by_role("button", name="Collapse sidebar")

    @property
    def expand_button(self):
        return self.page.get_by_role("button", name=re.compile("sidebar"))

    @property
    def org_select(self):
        return self.page.get_by_role("combobox", name="Organisation")

    @property
    def user_select(self):
        return self.page.get_by_role("combobox", name="User")

    @property
    def project_switch(self):
        return self.page.get_by_role("combobox", name="Switch project")

    @property
    def apps_button(self):
        return self.page.get_by_role("button", name="Apps", exact=True)

    @property
    def menu_button(self):
        return self.page.get_by_role("button", name="Menu")

    def speed_button(self, name: str):
        """1x / 2x / 4x. NEVER click: it sends POST /api/speed, a server-wide setting."""
        return self.page.get_by_role("button", name=name, exact=True)

    def collapse_and_expand(self):
        self.collapse_button.click()
        expect(self.expand_button).to_be_visible()
        self.expand_button.click()
        expect(self.nav).to_be_visible()

    def open_apps(self):
        self.apps_button.click()
        return self.dialog("Apps")

    def user_names(self) -> list[str]:
        return self.user_select.locator("option").all_inner_texts()

    def project_names(self) -> list[str]:
        return self.project_switch.locator("option").all_inner_texts()
