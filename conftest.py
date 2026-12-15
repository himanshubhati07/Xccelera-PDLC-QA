import os
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect

from pages.home_page import HomePage
from utils import config as env_config

pytest_plugins = ["utils.studio_plugin", "utils.test_catalog"]

# The staging site is sometimes slow (a long run once missed a page by a few seconds), so every expect() waits
# up to 10 s instead of Playwright's default 5 s. Real bugs still fail, just a little later.
expect.set_options(timeout=10_000)

AUTH_DIR = Path(__file__).parent / "reports" / ".auth"
STATE_FILE = AUTH_DIR / "state.json"


def pytest_configure(config: pytest.Config):
    # Default browser comes from .env; an explicit --browser on the command line wins
    if not config.getoption("browser"):
        config.option.browser = [os.getenv("BROWSER", "chromium")]


def pytest_collection_modifyitems(config, items):
    """Paid AI tests are off by default: they run only when RUN_AI_E2E=1."""
    if os.getenv("RUN_AI_E2E") == "1":
        return
    ai = [i for i in items if i.get_closest_marker("ai_e2e")]
    if ai:
        items[:] = [i for i in items if i not in ai]
        config.hook.pytest_deselected(items=ai)


@pytest.fixture(scope="session")
def base_url(pytestconfig):
    return pytestconfig.getoption("base_url") or env_config.BASE_URL


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args, pytestconfig, browser_name):
    # Headed mode: either the --headed flag or HEADLESS=false in .env
    headed = pytestconfig.getoption("headed") or not env_config.HEADLESS
    args = {**browser_type_launch_args, "headless": not headed}
    if browser_name == "chromium":      # /dev/shm is small inside Docker
        extra = ["--disable-dev-shm-usage"]
        if os.getenv("LOW_MEMORY") == "1":      # Render free (512 MB)
            extra += ["--disable-gpu", "--disable-extensions", "--mute-audio"]
        args["args"] = [*args.get("args", []), *extra]
    return args


@pytest.fixture(scope="session")
def storage_state_file(browser: Browser, base_url) -> str:
    """Create one session, save it as storage_state, and let every test reuse it.
    The site has no login yet, so the state is saved once the app is ready.
    When a login is added, put the login steps here."""
    if os.getenv("TARGET_PROJECT", "pdlc") != "pdlc":
        return None   # Other QA Testing projects (auto-generated tests) have no PDLC home/login step
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(base_url=base_url)
    HomePage(ctx.new_page()).load()
    ctx.storage_state(path=str(STATE_FILE))
    ctx.close()
    return str(STATE_FILE)


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, storage_state_file):
    args = {**browser_context_args, "viewport": {"width": 1440, "height": 900}}
    if storage_state_file:
        args["storage_state"] = storage_state_file
    return args


@pytest.fixture
def home(page) -> HomePage:
    hp = HomePage(page)
    hp.load()
    return hp


# ---------------------------------------------------------------------------------------------------
# Shared safety + data fixtures (used by every read-only test)
# ---------------------------------------------------------------------------------------------------
# This POST only calculates "who would approve?" (Team page what-if); nothing is saved.
READONLY_POSTS = ("/rules/simulate",)


@pytest.fixture
def guard(home):
    """Safety net: aborts every POST/PUT/PATCH/DELETE and records it; also records uncaught JS errors.
    Tests assert `not blocked`, so a click that tries to change staging data fails loudly."""
    page = home.page
    blocked, errors = [], []

    def handler(route):
        req = route.request
        if req.method not in ("GET", "HEAD", "OPTIONS") and not any(x in req.url for x in READONLY_POSTS):
            blocked.append(f"{req.method} {req.url[:100]}")
            return route.abort()
        route.continue_()

    page.route("**/*", handler)
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    yield page, blocked, errors
    page.unroute("**/*", handler)


@pytest.fixture(scope="session")
def api(playwright, base_url):
    """GET-only API client for the backend behind the screens."""
    ctx = playwright.request.new_context(base_url=base_url.rstrip("/"), extra_http_headers={"Accept": "application/json"})
    yield ctx
    ctx.dispose()


@pytest.fixture(scope="session")
def done_item(api):
    """(project id, work id) of a FINISHED work item on staging, so tests do not hard-code one."""
    for w in api.get("/api/work", timeout=40000).json():
        if w.get("status") == "done":
            return w["pid"], w["id"]
    pytest.skip("no finished work item exists on staging right now")
