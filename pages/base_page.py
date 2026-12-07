from playwright.sync_api import Page

from utils.logger import get_logger


class BasePage:
    def __init__(self, page: Page):
        self.page = page
        self.log = get_logger(type(self).__name__)

    def open(self, route: str = ""):
        self.log.info("Opening /%s", route)
        self.page.goto("/" + route)
