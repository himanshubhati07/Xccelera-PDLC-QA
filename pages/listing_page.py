import re

from playwright.sync_api import expect

from pages.base_page import BasePage


class ListingPage(BasePage):
    """A screen that lists things and offers search / filters / sort / group and a counter ('N of M').

    Filters in this product COMBINE (Category=Assure + Regulation=RBI -> 0 results), so tests that exercise one
    filter should open the page fresh each time.
    """

    noun = ""                 # e.g. " connectors" when the counter reads "23 of 23 connectors"
    search_label = ""         # accessible name of the search box
    filter_scope = "main"     # where the <select> filters live

    def counter(self):
        return self.page.get_by_text(re.compile(rf"\d+ of \d+{self.noun}")).first

    def shown_total(self) -> tuple[int, int]:
        expect(self.counter()).to_be_visible()
        m = re.search(rf"(\d+) of (\d+){self.noun}", self.main.inner_text())
        return int(m.group(1)), int(m.group(2))

    def pick(self, label: str, option_text: str):
        cb = self.select(label, self.filter_scope)
        value = cb.locator("option").filter(has_text=option_text).first.get_attribute("value")
        cb.select_option(value=value if value is not None else option_text)
        return self

    def search(self, text: str):
        box = self.page.get_by_role("textbox", name=self.search_label)
        box.fill(text)
        return box
