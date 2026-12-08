import re

from playwright.sync_api import Locator, Page, expect

from utils.logger import get_logger


class BasePage:
    """Shared behaviour for every page object.

    A page object owns the LOCATORS and ACTIONS of one screen, so tests read like the product
    ("team.filter_by_role('Developer')") and a site change is fixed in one place.
    """

    route = ""          # hash route of the screen, e.g. "inbox" -> #/inbox

    def __init__(self, page: Page):
        self.page = page
        self.log = get_logger(type(self).__name__)

    # ------------------------------------------------------------ navigation
    def open(self, route: str = ""):
        """Plain URL open (kept for the home page)."""
        self.log.info("Opening /%s", route)
        self.page.goto("/" + route)
        return self

    def open_route(self, route: str | None = None):
        """Open a hash route fresh (reload) and wait until the app shell is ready."""
        r = self.route if route is None else route
        self.log.info("Opening #/%s", r)
        self.page.goto(f"/#/{r}")
        self._settle()                       # let the first load finish, or the reload cuts requests in half
        self.page.reload()
        expect(self.main).to_be_visible()
        expect(self.page.get_by_role("button", name="Collapse sidebar")).to_be_visible()
        return self

    def _settle(self):
        try:
            self.page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass                             # a page that keeps polling never goes idle; carry on

    # ------------------------------------------------------------ common locators
    @property
    def main(self) -> Locator:
        return self.page.locator("main")

    def heading(self, name: str, level: int = 1) -> Locator:
        return self.page.get_by_role("heading", name=name, level=level, exact=True).first

    def text(self) -> str:
        return self.main.inner_text()

    def button(self, name, exact: bool = True) -> Locator:
        return self.page.get_by_role("button", name=name, exact=exact if isinstance(name, str) else False)

    def tab(self, name) -> Locator:
        return self.page.get_by_role("tab", name=name)

    def link(self, name, exact: bool = True) -> Locator:
        return self.page.get_by_role("link", name=name, exact=exact)

    def select(self, label: str, scope: str = "main") -> Locator:
        return self.page.locator(scope).get_by_label(label, exact=True)

    # ------------------------------------------------------------ dialogs
    def dialog(self, name=None) -> Locator:
        return self.page.get_by_role("dialog", name=name) if name else self.page.get_by_role("dialog")

    def dismiss_dialogs(self):
        for _ in range(3):
            dlg = self.page.locator("[role=dialog]")
            if dlg.count() == 0:
                return
            dlg.get_by_role("button", name=re.compile(r"^(Close|Cancel)$")).first.click()
            expect(dlg).to_have_count(0)

    # ------------------------------------------------------------ small helpers
    def stable_count(self, locator: Locator, tries: int = 24) -> int:
        """Count only after the list stops changing (a re-render can show a transient 0)."""
        prev = -1
        n = 0
        for _ in range(tries):
            n = locator.count()
            if n == prev and n > 0:
                return n
            prev = n
            self.page.wait_for_timeout(250)
        return locator.count()
